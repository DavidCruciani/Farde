"""Build a portable Markdown ZIP from the caller's visible, current documents."""
import re
from tempfile import SpooledTemporaryFile
import unicodedata
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from flask import abort, current_app, send_file

from . import db
from .images import image_ids
from .models import Document, Image

MAX_DOCUMENTS = 500
MAX_BYTES = 128 * 1024 * 1024
EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
LINK = re.compile(
    r"(\]\(\s*<?|^[ \t]{0,3}\[[^\]\n]+\]:[ \t]*<?)"
    r"(/images/[0-9a-f]{32}|/static/summit\.svg)(?=[\s)>]|$)", re.M
)


def component(text):
    name = unicodedata.normalize("NFC", text)
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', "_", name).strip(" .")
    name = name.encode("utf-8")[:180].decode("utf-8", "ignore").rstrip(" .") or "Untitled"
    if re.match(r"^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", name, re.I):
        name = "_" + name
    return name


def unique_name(used, prefix, name, suffix=""):
    stem = prefix + component(name)
    candidate = stem + suffix
    index = 2
    while candidate.casefold() in used:
        candidate = f"{stem} ({index}){suffix}"
        index += 1
    used.add(candidate.casefold())
    return candidate


def write_archive(archive, query, include_images):
    used = set()
    folders = {(): ""}
    total = 0

    def write(path, data, compression=ZIP_DEFLATED):
        nonlocal total
        total += len(data)
        if total > MAX_BYTES:
            abort(413, "Export exceeds 128 MB. Select fewer documents or omit images.")
        archive.writestr(path, data, compress_type=compression)

    for doc in query.yield_per(10):
        parts = doc.category.split(" / ") if doc.category else []
        prefix = ""
        for depth, part in enumerate(parts, 1):
            key = tuple(parts[:depth])
            if key not in folders:
                folders[key] = unique_name(used, prefix, part) + "/"
            prefix = folders[key]
        title = re.sub(r"\.(md|markdown)$", "", doc.title, flags=re.I)
        path = unique_name(used, prefix, title, ".md")
        content = doc.content
        if include_images:
            destinations = {match[2] for match in LINK.finditer(content)}
            links = {}
            ids = image_ids(content)
            folder = None

            def attach(source, name, data):
                nonlocal folder
                if folder is None:
                    folder = unique_name(used, prefix, "assets-" + doc.id[:10]) + "/"
                write(folder + name, data, ZIP_STORED)
                links[source] = folder[len(prefix):] + name

            if ids:
                images = Image.query.filter(
                    Image.document_id == doc.id, Image.id.in_(ids)
                ).options(db.undefer(Image.data))
                for image in images.yield_per(1):
                    url = "/images/" + image.id
                    if url in destinations:
                        attach(url, image.id + "." + EXTENSIONS[image.mime], image.data)
            if "/static/summit.svg" in destinations:
                with current_app.open_resource("static/summit.svg") as asset:
                    attach("/static/summit.svg", "summit.svg", asset.read())
            content = LINK.sub(lambda m: m[1] + links.get(m[2], m[2]), content)
        write(path, content.encode("utf-8"))


def export_documents(documents, data):
    ids = data.get("ids")
    include_images = data.get("include_images", True)
    if (not isinstance(ids, list) or not 1 <= len(ids) <= MAX_DOCUMENTS
            or not all(isinstance(value, str) and re.fullmatch("[0-9a-f]{32}", value) for value in ids)
            or not isinstance(include_images, bool)):
        abort(400, "Choose between 1 and 500 documents and a valid image option.")
    selected = documents.filter(Document.id.in_(ids)).with_entities(
        Document.id, Document.title, Document.category, Document.content
    ).order_by(Document.category, Document.title, Document.id)
    if selected.count() != len(set(ids)):
        abort(404, "A selected document is unavailable. Refresh the list and try again.")
    output = SpooledTemporaryFile(max_size=4 * 1024 * 1024, mode="w+b")
    try:
        with ZipFile(output, "w") as archive:
            write_archive(archive, selected, include_images)
        output.seek(0)
        return send_file(output, mimetype="application/zip", as_attachment=True, download_name="farde.zip")
    except Exception:
        output.close()
        raise
