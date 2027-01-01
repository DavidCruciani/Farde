"""Private image files. SQLite keeps ownership, permissions and revision links."""
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from flask import abort, current_app

from . import db

EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


def image_path(image):
    if not re.fullmatch(r"[0-9a-f]{32}", image.id) or image.mime not in EXTENSIONS:
        raise ValueError("Invalid stored image ID or format")
    return Path(current_app.instance_path) / "images" / f"{image.id}.{EXTENSIONS[image.mime]}"


def read_image(image):
    path = image_path(image)
    try:
        return path.read_bytes()
    except FileNotFoundError:
        abort(404, "An uploaded image is missing from storage.")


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
        columns = conn.exec_driver_sql("PRAGMA table_info(image)")
        if "data" not in {column.name for column in columns}:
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
