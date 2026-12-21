"""Read a HedgeDoc Markdown download without forwarding any user credentials."""
import http.client
from ipaddress import ip_address
import re
import socket
import ssl
from time import monotonic
from urllib.parse import quote, unquote, urlsplit

from flask import abort, current_app

MAX_BYTES = 4_000_000
TIMEOUT = 12
MARKDOWN_TYPES = {
    "text/markdown", "text/x-markdown", "text/plain", "application/octet-stream",
    "application/markdown", "application/x-markdown",
}
MANUAL = "If the note requires sign-in, download its Markdown in HedgeDoc and import the file."


def download_target(url):
    if not isinstance(url, str) or not url or len(url) > 2048 or re.search(r"[\s\\\x00-\x1f]", url):
        abort(400, "Paste a complete HedgeDoc note URL.")
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").encode("idna").decode("ascii").lower()
        port = parts.port
        path = unquote(parts.path, errors="strict").strip("/")
    except (ValueError, UnicodeError):
        abort(400, "Invalid HedgeDoc URL.")
    if (parts.scheme not in {"https", "http"} or not host or parts.username is not None
            or not re.fullmatch(r"[a-z0-9.:-]+", host) or port == 0):
        abort(400, "Use a HedgeDoc URL without embedded credentials.")
    tls = parts.scheme == "https"
    default = 443 if tls else 80
    port = port or default
    authority = f"[{host}]" if ":" in host else host
    if port != default:
        authority += f":{port}"
    origin = f"{parts.scheme}://{authority}"
    trusted = origin in current_app.config["HEDGEDOC_ORIGINS"]
    if not trusted and (not tls or port != 443):
        abort(400, "Use public HTTPS or configure this HedgeDoc origin on the Farde server.")
    segments = path.split("/")
    if segments[-1] in {"download", "publish", "slide"} and len(segments) > 1:
        segments.pop()
    if not all(re.fullmatch(r"[\w.@~+-]{1,256}", s) and s not in {".", ".."} for s in segments):
        abort(400, "The URL must point to a HedgeDoc note.")
    if len(segments) > 1 and segments[-2] == "p":
        segments[-2] = "s"
    target = "/" + quote("/".join(segments), safe="/@~+-") + "/download"
    return host, port, tls, trusted, target


def connect(host, port, tls, trusted):
    # Check every DNS answer and connect to a checked literal address. Preserve
    # the original hostname for the HTTP Host header, TLS SNI and verification.
    addresses = list(dict.fromkeys(
        ip_address(info[4][0]) for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ))
    if not addresses:
        abort(502, "Cannot resolve the HedgeDoc server.")
    for addr in addresses:
        ip = getattr(addr, "ipv4_mapped", None) or addr
        if ip.is_multicast or ip.is_unspecified or (not trusted and not ip.is_global):
            abort(400, "A private HedgeDoc server must be configured in FARDE_HEDGEDOC_ORIGINS.")
    context = ssl.create_default_context() if tls else None
    if tls:
        conn = http.client.HTTPSConnection(host, port, timeout=TIMEOUT, context=context)
    else:
        conn = http.client.HTTPConnection(host, port, timeout=TIMEOUT)
    conn.auto_open = False
    end = monotonic() + TIMEOUT
    for addr in addresses:
        remaining = end - monotonic()
        if remaining <= 0:
            raise TimeoutError
        try:
            sock = socket.create_connection((str(addr), port), timeout=min(remaining, 5))
        except OSError:
            if addr == addresses[-1]:
                raise
            continue
        try:
            sock.settimeout(max(0.1, end - monotonic()))
            conn.sock = context.wrap_socket(sock, server_hostname=host) if tls else sock
        except Exception:
            sock.close()
            raise
        return conn
    raise TimeoutError


def read_note(response):
    if response.status in {401, 403} or 300 <= response.status < 400:
        abort(422, "HedgeDoc requested sign-in or redirected the download. " + MANUAL)
    if response.status != 200:
        abort(422, "HedgeDoc could not provide this note. Check the URL and permissions.")
    if response.headers.get_content_type() not in MARKDOWN_TYPES:
        abort(422, "The server did not return Markdown. " + MANUAL)
    if response.length is not None and response.length > MAX_BYTES:
        abort(413, "This note exceeds the Markdown size limit.")
    raw = bytearray()
    end = monotonic() + TIMEOUT
    while chunk := response.read1(65536):
        if monotonic() > end:
            raise TimeoutError
        raw.extend(chunk)
        if len(raw) > MAX_BYTES:
            abort(413, "This note exceeds the Markdown size limit.")
    if response.length:
        abort(502, "Incomplete download. Please retry.")
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        abort(422, "Expected UTF-8 Markdown.")
    if "\x00" in content or re.match(r"\s*<(?:!doctype\s+html|html\b|head\b|body\b)", content, re.I):
        abort(422, "The response is not a Markdown note. " + MANUAL)
    if len(content) > 1_000_000:
        abort(413, "Use up to one million characters of Markdown per document.")
    return content


def fetch_note(url):
    host, port, tls, trusted, path = download_target(url)
    try:
        conn = connect(host, port, tls, trusted)
        try:
            conn.request("GET", path, headers={
                "Accept": "text/markdown, text/plain, application/octet-stream",
                "Connection": "close",
            })
            with conn.getresponse() as response:
                return read_note(response)
        finally:
            conn.close()
    except TimeoutError:
        abort(504, "The HedgeDoc server took too long to respond.")
    except (OSError, http.client.HTTPException):
        abort(502, "Could not connect to HedgeDoc. Check the URL or import a downloaded file.")
