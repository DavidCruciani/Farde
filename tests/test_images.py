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
    assert (tmp_path / (image[1:] + ".png")).is_file()  # Still in history.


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
