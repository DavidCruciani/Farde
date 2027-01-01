"""Private image files. SQLite keeps ownership, permissions and revision links."""
import os
from datetime import timedelta
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from flask import abort, current_app

from . import db
from .models import Document, Image, Revision, now

HISTORY_LIFETIME = timedelta(days=30)

EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


def image_path(image, *, archived=False):
    if not re.fullmatch(r"[0-9a-f]{32}", image.id) or image.mime not in EXTENSIONS:
        raise ValueError("Invalid stored image ID or format")
    folder = "image-history" if archived else "images"
    return Path(current_app.instance_path) / folder / f"{image.id}.{EXTENSIONS[image.mime]}"


def read_image(image):
    # Access is checked against the requested revision before looking up the file.
    for archived in (False, True):
        try:
            return image_path(image, archived=archived).read_bytes()
        except FileNotFoundError:
            continue
    abort(404, "An uploaded image is missing from storage.")


def history_only():
    """Only allow expiry when a known current revision excludes this image."""
    return db.select(Revision.document_id).join(
        Document, (Revision.document_id == Document.id) & (Revision.version == Document.version)
    ).where(
        Revision.document_id == Image.document_id, db.func.instr(Revision.image_ids, Image.id) == 0
    ).exists()


def organize_images(doc_id=None):
    """Reconcile files with the latest committed version, also on startup."""
    query = db.select(Image.id, Image.mime, Image.archived_at).where(Image.document_id.is_not(None))
    if doc_id is not None:
        query = query.where(Image.document_id == doc_id)
    with db.engine.connect() as conn:
        # Serialize moves with concurrent saves, restores and document deletions.
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        if doc_id is None:
            # Give pre-upgrade history a full retention period. Only consider
            # documents with a known current revision, never pending uploads.
            conn.execute(db.update(Image).where(
                Image.archived_at.is_(None), Image.document_id.is_not(None), history_only()
            ).values(archived_at=now()))
        for image in conn.execute(query):
            archived = image.archived_at is not None
            source = image_path(image, archived=not archived)
            if not source.is_file():
                continue
            target = image_path(image, archived=archived)
            try:
                target.parent.mkdir(mode=0o700, exist_ok=True)
                if target.exists():
                    current_app.logger.error("Conflicting image file %s", target)
                    continue
                source.rename(target)
            except OSError:
                # The document is already saved. Reads work in either location.
                current_app.logger.exception("Could not move image %s", source)
        conn.commit()


def purge_history_images():
    """Use the archive timestamp index, taking a write lock only when due."""
    due = db.select(Image.id, Image.mime).where(
        Image.archived_at <= now() - HISTORY_LIFETIME, history_only()
    )
    with db.engine.connect() as conn:
        if conn.execute(due.limit(1)).first() is None:
            return
        # Recheck under the write lock so a concurrent restore wins if it
        # already committed. Leave failed unlinks eligible for a later retry.
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        for image in conn.execute(due).all():
            try:
                for archived in (False, True):
                    image_path(image, archived=archived).unlink(missing_ok=True)
            except OSError:
                current_app.logger.exception("Could not expire image %s", image.id)
                continue
            conn.execute(db.delete(Image).where(Image.id == image.id))
        conn.commit()


def write_image(path, data):
    """Publish a complete file without overwriting an existing image."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent) as temp:
        temp.write(data)
        temp.flush()
        os.fsync(temp.fileno())
        os.link(temp.name, path)


def sync_directory(folder):
    """Persist new directory entries before dropping the only database copy."""
    if hasattr(os, "O_DIRECTORY"):
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def remove_files(paths):
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            current_app.logger.exception("Could not remove image %s", path)


def migrate_images():
    """Only retire the legacy BLOB column after verifying every file."""
    with db.engine.connect() as conn:
        # Serialize upgrades across workers, including the schema check.
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        columns = {row.name for row in conn.exec_driver_sql("PRAGMA table_info(image)")}
        if "archived_at" not in columns:
            conn.exec_driver_sql("ALTER TABLE image ADD COLUMN archived_at DATETIME")
            conn.exec_driver_sql("CREATE INDEX ix_image_archived_at ON image(archived_at)")
        if "data" not in columns:
            conn.commit()
            return

        rows = conn.exec_driver_sql("SELECT id, mime, data FROM image")
        for image in rows:
            path = image_path(image)
            try:
                write_image(path, image.data)
            except FileExistsError:
                # A previous attempt may have stopped before the schema change.
                pass
            if path.is_symlink() or path.read_bytes() != image.data:
                raise RuntimeError(f"Image migration stopped. File differs from database: {path}")

        folder = Path(current_app.instance_path)
        if (folder / "images").is_dir():
            sync_directory(folder / "images")
            sync_directory(folder)
        conn.exec_driver_sql("ALTER TABLE image DROP COLUMN data")
        conn.commit()
