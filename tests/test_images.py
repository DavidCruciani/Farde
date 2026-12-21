from datetime import timedelta
from io import BytesIO

import pytest
from PIL import Image as Raster

from app import db
from app.images import purge_pending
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
def test_image_permissions_follow_document(app, owner, member, fmt):
    image = upload(member, fmt)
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
    assert member.get(image).status_code == 404


def test_remove_and_cleanup(app, owner):
    image = upload(owner)
    path = create(owner, content=f"![]({image})")
    pending = upload(owner)
    with app.app_context():
        Image.query.update({"created": now() - timedelta(days=2)})
        db.session.commit()
        assert purge_pending() == 1
        db.session.commit()
    assert owner.get(pending).status_code == 404
    assert owner.get(image).status_code == 200
    assert owner.put(path, json={"title": "Without image", "version": 1}).status_code == 200
    assert owner.get(image).status_code == 404


def test_reject_invalid_images(owner):
    for content in [b"not an image", b"<svg></svg>"]:
        response = owner.post("/images", data={"image": (BytesIO(content), "photo.png")})
        assert response.status_code == 400
