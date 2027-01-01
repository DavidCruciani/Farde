import io
import re
from contextlib import contextmanager
from datetime import timedelta

from flask import Blueprint, Response, abort, request
from flask_login import current_user, login_required
from PIL import Image as Raster, ImageOps, UnidentifiedImageError

from . import db
from .image_store import HISTORY_LIFETIME, image_path, read_image, remove_files, write_image
from .models import Document, Image, Revision, now

images = Blueprint("images", __name__)
MAX_BYTES = 8 * 1024 * 1024
# Imported Markdown can reference another host's /images/ path. Only track
# root-relative Farde URLs as local attachments.
IMAGE_URL = re.compile(r"(?<![\w./:-])/images/([0-9a-f]{32})(?![\w./-])")


def clean_image(file):
    raw = file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        abort(413, "Images must be at most 8 MB.")
    try:
        with Raster.open(io.BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as img:
            if img.width * img.height > 20_000_000 or getattr(img, "is_animated", False):
                abort(400, "Choose a still image up to 20 megapixels.")
            fmt = img.format
            img = ImageOps.exif_transpose(img)
            img = img.convert("RGB" if fmt == "JPEG" else "RGBA")
            img.info.clear()
            out = io.BytesIO()
            img.save(out, format=fmt, quality=91)
            if out.tell() > MAX_BYTES:
                abort(413, "The processed image exceeds 8 MB. Resize it and try again.")
            return out.getvalue(), Raster.MIME[fmt]
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Raster.DecompressionBombError):
        abort(400, "Choose a valid PNG, JPEG or WebP image.")


@contextmanager
def upload_batch():
    """Commit a whole upload together, including any phone transfer links."""
    # DELETE obtains the SQLite write lock before a phone transfer is rechecked.
    expired = db.session.execute(db.delete(Image).where(
        Image.document_id.is_(None), Image.created < now() - timedelta(days=1)
    ).returning(Image.id, Image.mime))
    obsolete = [image_path(row) for row in expired]
    written = []

    def add(data, mime, uploader_id):
        image = Image(mime=mime, uploader_id=uploader_id)
        db.session.add(image)
        db.session.flush()
        path = image_path(image)
        try:
            write_image(path, data)
        except OSError:
            abort(503, "Unable to save the image to disk.")
        written.append(path)
        return image

    try:
        yield add
        db.session.commit()
    except Exception:
        db.session.rollback()
        remove_files(written)
        raise
    remove_files(obsolete)


@images.post("/images")
@login_required
def upload():
    file = request.files.get("image")
    if not file:
        abort(400, "Select an image.")
    data, mime = clean_image(file)
    with upload_batch() as add:
        image = add(data, mime, current_user.id)
    return {"url": f"/images/{image.id}"}, 201


def image_ids(content):
    return set(IMAGE_URL.findall(content))


def revision_images(revision):
    """Keep the original diff intact, but preview and restore without dead links."""
    if not revision.image_ids:
        return revision.content, None, False
    available = dict(db.session.execute(db.select(Image.id, Image.archived_at).where(
        Image.document_id == revision.document_id, Image.id.in_(revision.image_ids)
    )).all())
    deadline = min((stamp + HISTORY_LIFETIME for stamp in available.values() if stamp), default=None)
    missing = set(revision.image_ids) - available.keys()
    content = revision.content
    if missing:
        content = IMAGE_URL.sub(
            lambda match: "/static/expired-image.svg" if match[1] in missing else match[0], content
        )
    return content, deadline, bool(missing)


def discard_uploads(urls, actor_id, content):
    """Only clean up unclaimed uploads from this editor, never another draft."""
    if not isinstance(urls, list) or not all(isinstance(url, str) and IMAGE_URL.fullmatch(url) for url in urls):
        abort(400, "Invalid upload list.")
    if not urls:
        return []
    discarded = {url.removeprefix("/images/") for url in urls} - image_ids(content)
    if not discarded:
        return []
    rows = db.session.execute(db.delete(Image).where(
        Image.document_id.is_(None), Image.uploader_id == actor_id, Image.id.in_(discarded)
    ).returning(Image.id, Image.mime))
    return [image_path(row) for row in rows]


@images.get("/images/<image_id>")
@login_required
def view(image_id):
    image = db.get_or_404(Image, image_id)
    if image.document_id is None:
        if image.uploader_id != current_user.id or "version" in request.args:
            abort(404)
    else:
        # Read only the image list, never the entire Markdown for each image.
        number = Document.version
        if "version" in request.args:
            number = request.args.get("version", type=int)
            if number is None or not 1 <= number <= 2**63 - 1:
                abort(404)
        refs = Revision.visible(image.document_id, current_user.id).filter(
            Revision.version == number
        ).with_entities(Revision.image_ids).first_or_404()
        if image.id not in refs.image_ids:
            abort(404)
    return Response(read_image(image), mimetype=image.mime)


def sync_images(doc, actor_id, wanted):
    """Keep archived files, and only accept references this editor could read."""
    if len(wanted) > 250:
        abort(400, "Use up to 250 images per document.")
    # Start the clock only on removal of the final reference. Further edits
    # must not extend the lifetime of pictures already in history.
    db.session.execute(db.update(Image).where(
        Image.document_id == doc.id, Image.archived_at.is_(None), Image.id.not_in(wanted)
    ).values(archived_at=doc.updated, version=Image.version + 1))
    if not wanted:
        return
    attached = Image.query.filter(Image.document_id == doc.id, Image.id.in_(wanted))
    if actor_id != doc.owner_id:
        # A member cannot republish an owner-only upload by guessing its ID.
        refs = db.func.json_each(Revision.image_ids).table_valued("value")
        visible_ids = db.select(refs.c.value).select_from(Revision).join(refs, db.true()).where(
            Revision.document_id == doc.id, Revision.shared.is_(True)
        )
        attached = attached.filter(Image.id.in_(visible_ids))
    for image in attached:
        image.archived_at = None
        wanted.remove(image.id)
    if wanted:
        pending = Image.query.filter(
            Image.id.in_(wanted), Image.uploader_id == actor_id, Image.document_id.is_(None)
        ).all()
        if len(pending) != len(wanted):
            abort(400, "An image is unavailable. Upload it again for this document.")
        for image in pending:
            image.document_id = doc.id
