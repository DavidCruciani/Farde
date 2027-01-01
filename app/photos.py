"""One short-lived, upload-only LAN listener per editor dialog."""
import secrets
import socket
import threading
import time
from datetime import timedelta
from ipaddress import IPv4Interface, IPv4Network, ip_address

import psutil
import qrcode
from flask import Blueprint, Flask, abort, current_app, render_template, request
from flask_login import current_user, login_required
from werkzeug.exceptions import HTTPException
from werkzeug.serving import WSGIRequestHandler, get_interface_ip, make_server

from . import db
from .images import MAX_BYTES, clean_image, upload_batch
from .models import PhotoTransfer, PhotoTransferImage, User, now

photos = Blueprint("photos", __name__, url_prefix="/photos")
LIFETIME = 300
MAX_PHOTOS = 20
PRIVATE = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def lan_interface():
    try:
        host = current_app.config["PHOTO_HOST"] or get_interface_ip(socket.AF_INET)
        for addresses in psutil.net_if_addrs().values():
            for addr in addresses:
                if addr.family == socket.AF_INET and addr.address == host and addr.netmask:
                    interface = IPv4Interface(f"{host}/{addr.netmask}")
                    if any(interface.network.subnet_of(block) for block in PRIVATE):
                        return interface
    except (OSError, ValueError):
        pass
    abort(503, "No private network found. Connect to Wi-Fi or set FARDE_PHOTO_HOST to the server’s LAN address.")


def pending(transfer_id, session_id):
    return PhotoTransfer.query.filter(
        PhotoTransfer.id == transfer_id, ~PhotoTransfer.images.any(),
        PhotoTransfer.expires > now(),
        PhotoTransfer.user_id.in_(db.select(User.id).where(User.session_id == session_id, User.enabled)),
    )


def receive_photos(app, transfer_id, session_id):
    with app.app_context():
        if not pending(transfer_id, session_id).first():
            abort(410, "Transfer closed. Start again in the editor.")

    # Keep accepting a single raw photo from the camera. Multipart preserves picker order.
    files = request.files.getlist("photo") if request.mimetype == "multipart/form-data" else [request.stream]
    if not 1 <= len(files) <= MAX_PHOTOS:
        abort(400, f"Choose between 1 and {MAX_PHOTOS} photos.")
    cleaned = []
    for index, file in enumerate(files, 1):
        try:
            cleaned.append(clean_image(file))
        except HTTPException as error:
            if len(files) > 1:
                error.description = f"Photo {index}: {error.description}"
            raise

    with app.app_context(), upload_batch() as add:
        transfer = pending(transfer_id, session_id).first()
        if not transfer:
            abort(410, "Transfer closed. Start again in the editor.")
        for position, (data, mime) in enumerate(cleaned):
            image = add(data, mime, transfer.user_id)
            db.session.add(PhotoTransferImage(transfer_id=transfer_id, position=position, image_id=image.id))


def phone_app(app, interface, transfer_id, session_id, token):
    # This listener has no Farde routes, session key or login cookies.
    phone = Flask(__name__, template_folder="phone", static_folder="phone", static_url_path="/assets")
    phone.config.update(MAX_CONTENT_LENGTH=MAX_PHOTOS * MAX_BYTES + 1024 * 1024, MAX_FORM_PARTS=MAX_PHOTOS)
    uploading = threading.Lock()

    @phone.before_request
    def local_only():
        if ip_address(request.remote_addr) not in interface.network:
            abort(403)

    @phone.after_request
    def headers(response):
        response.headers.update({
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": (
                "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; "
                "base-uri 'none'; object-src 'none'; form-action 'none'"
            ),
        })
        return response

    @phone.errorhandler(HTTPException)
    def error_response(error):
        return {"error": error.description}, error.code

    @phone.get("/")
    def camera():
        return render_template("index.html", max_photos=MAX_PHOTOS)

    @phone.get("/farde.svg")
    def logo():
        return app.send_static_file("farde.svg")

    @phone.post("/photo")
    def receive():
        supplied = request.headers.get("X-Photo-Token", "")
        if not secrets.compare_digest(supplied.encode(), token.encode()):
            abort(403, "Scan the QR code again.")
        if not uploading.acquire(blocking=False):
            abort(409, "A transfer is already in progress.")
        try:
            receive_photos(app, transfer_id, session_id)
        finally:
            uploading.release()
        return {"sent": True}, 201

    return phone


class PhoneHandler(WSGIRequestHandler):
    timeout = 15


def serve(server, app, transfer_id, session_id):
    # The editor may poll or cancel through a different WSGI worker.
    deadline = time.monotonic() + LIFETIME
    with server:
        server.timeout = 0.5
        while time.monotonic() < deadline:
            with app.app_context():
                if not pending(transfer_id, session_id).first():
                    break
            server.handle_request()


@photos.post("")
@login_required
def start():
    interface = lan_interface()
    peer = ip_address(request.remote_addr)
    if not peer.is_loopback and peer not in interface.network:
        abort(403, "Open Farde on the server or its local network.")
    PhotoTransfer.query.filter(PhotoTransfer.expires <= now()).delete()
    if PhotoTransfer.query.filter_by(user_id=current_user.id).filter(~PhotoTransfer.images.any()).count() >= 3:
        abort(429, "Close another photo dialog or wait five minutes.")
    transfer = PhotoTransfer(user_id=current_user.id, expires=now() + timedelta(seconds=LIFETIME))
    db.session.add(transfer)
    db.session.flush()
    app = current_app._get_current_object()
    token = secrets.token_urlsafe(32)
    phone = phone_app(app, interface, transfer.id, current_user.session_id, token)
    try:
        server = make_server(str(interface.ip), 0, phone, threaded=True, request_handler=PhoneHandler)
    except (OSError, SystemExit):  # Werkzeug exits on bind failure.
        abort(503, "Could not open a temporary port on the local network.")
    try:
        # Keep the upload secret out of HTTP URLs and access logs.
        qr = qrcode.QRCode()
        qr.add_data(f"http://{interface.ip}:{server.port}/#{token}")
        matrix = qr.get_matrix()
        args = (server, app, transfer.id, current_user.session_id)
        db.session.commit()
        threading.Thread(target=serve, args=args, daemon=True).start()
    except Exception:
        server.server_close()
        raise
    return {"id": transfer.id, "qr": matrix, "host": str(interface.ip), "seconds": LIFETIME}, 201


@photos.get("/<transfer_id>")
@login_required
def status(transfer_id):
    transfer = PhotoTransfer.query.filter_by(id=transfer_id, user_id=current_user.id).first_or_404()
    if transfer.images:
        urls = [f"/images/{item.image_id}" for item in transfer.images]
        return {"urls": urls} if len(urls) > 1 else {"url": urls[0]}
    if transfer.expires <= now():
        abort(410, "QR code expired. Start a new transfer.")
    return {"url": None}


@photos.delete("/<transfer_id>")
@login_required
def cancel(transfer_id):
    PhotoTransfer.query.filter_by(id=transfer_id, user_id=current_user.id).delete()
    db.session.commit()
    return {}, 200
