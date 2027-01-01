from datetime import timedelta
from io import BytesIO

import pytest
from PIL import Image as Raster

from app import create_app, db
from app.models import Image, now
from conftest import create


def upload(client, fmt="PNG"):
    buf = BytesIO()
    Raster.new("RGB", (4, 3), "navy").save(buf, fmt)
    buf.seek(0)
    response = client.post("/images", data={"image": (buf, "picture.png")})
    assert response.status_code == 201, response.text
    return response.json["url"]


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP"])
def test_image_permissions_follow_document(app, owner, member, fmt, tmp_path):
    image = upload(member, fmt)
    suffix = "jpg" if fmt == "JPEG" else fmt.lower()
    file = tmp_path / "images" / f"{image.split('/')[-1]}.{suffix}"
    assert file.read_bytes() == member.get(image).data
    assert not file.stat().st_mode & 0o077
    assert owner.get(image).status_code == 404
    assert app.test_client().get(image).status_code == 401
    assert member.get(image).mimetype == "image/" + fmt.lower()
    body = {"title": "Report", "content": f"![Diagram]({image})", "shared": True}
    assert owner.post("/documents", json=body).status_code == 400
    path = create(member, **body)
    assert owner.get(image).status_code == 200
    assert member.post("/documents", json=body).status_code == 400
    assert member.put(path, json=dict(body, version=1, shared=False)).status_code == 200
    assert owner.get(image).status_code == 404
    assert member.get(image).status_code == 200
    assert member.delete(path, json={"version": 2}).status_code == 200
    assert not file.exists()
    assert member.get(image).status_code == 404


def test_remove_and_cleanup(app, owner, tmp_path):
    image = upload(owner)
    path = create(owner, content=f"![]({image})")
    pending = upload(owner)
    with app.app_context():
        Image.query.update({"created": now() - timedelta(days=2)})
        db.session.commit()
    upload(owner)
    assert owner.get(pending).status_code == 404
    assert not (tmp_path / (pending[1:] + ".png")).exists()
    assert owner.get(image).status_code == 200
    assert owner.put(path, json={"title": "Without image", "version": 1}).status_code == 200
    assert owner.get(image).status_code == 404
    assert not (tmp_path / (image[1:] + ".png")).exists()
    archived = tmp_path / "image-history" / (image.split("/")[-1] + ".png")
    assert archived.read_bytes() == owner.get(image + "?version=1").data
    assert owner.delete(path, json={"version": 2}).status_code == 200
    assert not archived.exists()


def test_reject_invalid_images(owner):
    for content in [b"not an image", b"<svg></svg>"]:
        response = owner.post("/images", data={"image": (BytesIO(content), "photo.png")})
        assert response.status_code == 400


def test_migration_preserves_files_and_retries_safely(app, owner, tmp_path):
    url = upload(owner, "JPEG")
    path = tmp_path / (url[1:] + ".jpg")
    original = path.read_bytes()
    create(owner, content=f"![]({url})")
    pending = upload(owner)
    pending_file = tmp_path / (pending[1:] + ".png")
    pending_data = pending_file.read_bytes()
    with app.app_context(), db.engine.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE image ADD COLUMN data BLOB NOT NULL DEFAULT X''")
        for file in (path, pending_file):
            conn.exec_driver_sql("UPDATE image SET data = ? WHERE id = ?", (file.read_bytes(), file.stem))

    path.write_bytes(b"conflict")
    settings = {"TESTING": True, "SECRET_KEY": "test-key",
                "SQLALCHEMY_DATABASE_URI": app.config["SQLALCHEMY_DATABASE_URI"]}
    with pytest.raises(RuntimeError, match="File differs"):
        create_app(settings)
    assert path.read_bytes() == b"conflict"
    with app.app_context(), db.engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT data FROM image WHERE id = ?", (path.stem,)).scalar() == original

    path.unlink()
    for _ in range(2):
        reopened = create_app(settings)
        with reopened.app_context(), db.engine.connect() as conn:
            assert "data" not in {row.name for row in conn.exec_driver_sql("PRAGMA table_info(image)")}
            assert not conn.exec_driver_sql("PRAGMA foreign_key_check").all()
        assert path.read_bytes() == owner.get(url).data == original
        assert pending_file.read_bytes() == owner.get(pending).data == pending_data


def test_failed_batch_keeps_expired_files_and_discards_new_ones(app, owner, tmp_path, monkeypatch):
    from app import images
    from werkzeug.exceptions import ServiceUnavailable

    pending = upload(owner)
    path = tmp_path / (pending[1:] + ".png")
    data = path.read_bytes()

    def disk_full(*args):
        raise OSError("Disk full")

    with app.app_context():
        image = Image.query.one()
        image.created = now() - timedelta(days=2)
        uploader_id = image.uploader_id
        db.session.commit()
        with pytest.raises(ServiceUnavailable), images.upload_batch() as add:
            add(data, "image/png", uploader_id)
            monkeypatch.setattr(images, "write_image", disk_full)
            add(data, "image/png", uploader_id)
        assert Image.query.one().id == path.stem
    assert list(path.parent.iterdir()) == [path]
    assert owner.get(pending).data == data


def test_save_discards_only_unused_uploads_from_this_draft(app, owner, member, tmp_path):
    unused, kept, other_draft, attached = [upload(owner) for _ in range(4)]
    create(owner, content=f"![]({attached})")
    foreign = upload(member)
    path = create(owner, content=f"![]({kept})", uploads=[unused, kept, foreign, attached])
    assert owner.get(unused).status_code == 404
    assert not (tmp_path / (unused[1:] + ".png")).exists()
    for url in (kept, other_draft, attached):
        assert owner.get(url).status_code == 200
    assert member.get(foreign).status_code == 200
    body = dict(version=1, title="Notes", content=f"![]({kept})", uploads=[other_draft])
    assert owner.put(path, json=body).status_code == 200
    assert owner.get(other_draft).status_code == 404
    with app.app_context():
        assert Image.query.count() == 3


def test_last_reference_archives_restore_cancels_and_new_removal_restarts_clock(app, owner, tmp_path):
    url = upload(owner)
    path = create(owner, content=f"![]({url}) ![]({url})")
    file = tmp_path / (url[1:] + ".png")
    archived = tmp_path / "image-history" / file.name
    original = file.read_bytes()
    assert owner.put(path, json=dict(title="One left", version=1, content=f"![]({url})")).status_code == 200
    assert file.read_bytes() == original and not archived.exists()
    assert owner.put(path, json=dict(title="Gone", version=2)).status_code == 200
    assert not file.exists() and archived.read_bytes() == original
    with app.app_context():
        stamp = now() - timedelta(days=29)
        Image.query.one().archived_at = stamp
        db.session.commit()
    assert owner.put(path, json=dict(title="Still gone", version=3)).status_code == 200
    with app.app_context():
        assert Image.query.one().archived_at == stamp
    assert "expire after 30 days" in owner.get(path + "/history?version=1").text
    assert owner.post(path + "/history/1/restore", json={"version": 4}).status_code == 200
    assert not archived.exists() and file.read_bytes() == original
    with app.app_context():
        assert Image.query.one().archived_at is None
    assert owner.put(path, json=dict(title="Removed again", version=5)).status_code == 200
    with app.app_context():
        assert Image.query.one().archived_at > stamp


def test_expiry_preserves_live_images_and_allows_text_restore(app, owner, tmp_path, monkeypatch):
    from app import image_store
    from app.models import Revision
    from zipfile import ZipFile

    gone, kept = upload(owner), upload(owner)
    old = f"Text ![old]({gone}) ![kept]({kept})"
    path = create(owner, content=old)
    assert owner.put(path, json=dict(title="Next", version=1, content=f"![]({kept})")).status_code == 200
    with app.app_context():
        cutoff = Image.query.filter(Image.archived_at.is_not(None)).one().archived_at + timedelta(days=30)
    monkeypatch.setattr(image_store, "now", lambda: cutoff - timedelta(seconds=1))
    assert owner.get(gone + "?version=1").status_code == 200
    monkeypatch.setattr(image_store, "now", lambda: cutoff)
    assert owner.get(gone + "?version=1").status_code == 404
    assert owner.get(kept).status_code == 200
    assert not list((tmp_path / "image-history").iterdir())
    preview = owner.get(path + "/history?version=1&view=preview").text
    assert "Some images have expired" in preview and "/static/expired-image.svg" in preview
    assert owner.post(path + "/history/1/restore", json={"version": 2}).status_code == 200
    assert owner.get(path + "/markdown").text == old.replace(gone, "/static/expired-image.svg")
    with app.app_context():
        assert Image.query.one().id == kept.split("/")[-1]
        assert Revision.query.filter_by(version=1).one().content == old
    exported = owner.post("/export", json={"ids": [path.split("/")[-1]]})
    with ZipFile(BytesIO(exported.data)) as archive:
        assert any(name.endswith("/expired-image.svg") for name in archive.namelist())


def test_upgrade_moves_only_history_and_preserves_deadline(app, owner, tmp_path):
    gone, kept, pending = upload(owner), upload(owner), upload(owner)
    path = create(owner, content=f"![]({gone}) ![]({kept})")
    owner.put(path, json=dict(title="Next", version=1, content=f"![]({kept})"))
    file = tmp_path / (gone[1:] + ".png")
    archived = tmp_path / "image-history" / file.name
    archived.rename(file)
    with app.app_context(), db.engine.begin() as conn:
        conn.exec_driver_sql("DROP INDEX ix_image_archived_at")
        conn.exec_driver_sql("ALTER TABLE image DROP COLUMN archived_at")
    settings = {"TESTING": True, "SECRET_KEY": "test-key",
                "SQLALCHEMY_DATABASE_URI": app.config["SQLALCHEMY_DATABASE_URI"]}
    before = now()
    reopened = create_app(settings)
    assert not file.exists() and archived.is_file()
    with reopened.app_context():
        stamp = Image.query.filter(Image.archived_at.is_not(None)).one().archived_at
        assert stamp >= before
    restarted = create_app(settings)
    with restarted.app_context():
        assert Image.query.filter(Image.archived_at.is_not(None)).one().archived_at == stamp
    for url in (kept, pending):
        assert (tmp_path / (url[1:] + ".png")).is_file()


def test_expiry_retries_failed_file_deletion_and_protects_live_reference(app, owner, tmp_path, monkeypatch):
    from pathlib import Path

    gone, kept = upload(owner), upload(owner)
    path = create(owner, content=f"![]({gone}) ![]({kept})")
    owner.put(path, json=dict(title="Next", version=1, content=f"![]({kept})"))
    file = tmp_path / "image-history" / (gone.split("/")[-1] + ".png")
    with app.app_context():
        # Simulate a stale timestamp even on the still-referenced image.
        Image.query.update({"archived_at": now() - timedelta(days=31)})
        db.session.commit()

    unlink = Path.unlink

    def fail_once(target, **kwargs):
        if target == file:
            raise PermissionError("Read-only directory")
        return unlink(target, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", fail_once)
        assert owner.get(path).status_code == 200
        assert file.is_file()
        with app.app_context():
            assert Image.query.count() == 2
    assert owner.get(kept).status_code == 200
    assert not file.exists()
    with app.app_context():
        assert Image.query.one().id == kept.split("/")[-1]
