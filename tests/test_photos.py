from datetime import timedelta
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from PIL import Image as Raster

from app import db, photos
from app.models import Image, PhotoTransfer, User, now
from conftest import create


@pytest.fixture
def network(app, monkeypatch):
    app.config["PHOTO_HOST"] = "192.168.10.5"
    address = SimpleNamespace(family=photos.socket.AF_INET, address="192.168.10.5", netmask="255.255.255.0")
    monkeypatch.setattr(photos.psutil, "net_if_addrs", lambda: {"wifi": [address]})
    listener = SimpleNamespace(port=45211)

    def bind(host, port, receiver, **options):
        assert host == "192.168.10.5" and port == 0
        listener.phone = receiver.test_client()
        listener.phone.environ_base["REMOTE_ADDR"] = "192.168.10.9"
        return listener

    add_data = photos.qrcode.QRCode.add_data

    def capture(qr, data):
        listener.url = urlsplit(data)
        add_data(qr, data)

    monkeypatch.setattr(photos.qrcode.QRCode, "add_data", capture)
    monkeypatch.setattr(photos, "make_server", bind)
    monkeypatch.setattr(photos, "serve", lambda *args: None)
    return listener


@pytest.fixture
def transfer(network, owner):
    response = owner.post("/photos", json={})
    assert response.status_code == 201
    assert response.json["qr"] and response.json["seconds"] == 300
    assert network.url.netloc == "192.168.10.5:45211"
    assert network.url.path == "/" and not network.url.query and network.url.fragment
    network.path = "/photos/" + response.json["id"]
    network.headers = {"X-Photo-Token": network.url.fragment}
    return network


def photo():
    buf = BytesIO()
    Raster.new("RGB", (4, 3), "navy").save(buf, "JPEG", exif=b"Exif\x00\x00")
    return buf.getvalue()


def test_single_photo_into_private_draft(app, transfer, owner, member):
    phone = transfer.phone
    assert owner.get(transfer.path).json == {"url": None}
    assert member.get(transfer.path).status_code == 404
    member.delete(transfer.path)
    assert app.test_client().get(transfer.path).status_code == 401
    assert phone.get("/").status_code == 200
    assert phone.get("/assets/phone.js").status_code == 200
    assert phone.get("/farde.svg").status_code == 200
    assert phone.get("/account/login").status_code == 404
    assert phone.get(transfer.path).status_code == 404
    assert phone.post("/photo", headers=transfer.headers, data=photo()).json == {"sent": True}
    assert phone.post("/photo", headers=transfer.headers, data=photo()).status_code == 410
    url = owner.get(transfer.path).json["url"]
    owner.delete(transfer.path)
    assert owner.get(transfer.path).status_code == 404
    assert phone.get(url).status_code == 404
    assert member.get(url).status_code == 404
    assert owner.get(url).mimetype == "image/jpeg"
    create(owner, content=f"![Photo]({url})", shared=True)
    assert member.get(url).status_code == 200
    with app.app_context():
        assert Image.query.count() == 1


def test_token_local_network_and_image_validation(transfer, owner):
    phone = transfer.phone
    assert phone.post("/photo", data=photo()).status_code == 403
    assert phone.post("/photo", headers={"X-Photo-Token": "wrong"}, data=photo()).status_code == 403
    assert phone.post("/photo", headers=transfer.headers, data=photo(),
                      environ_overrides={"REMOTE_ADDR": "192.168.11.9"}).status_code == 403
    assert phone.post("/photo", headers=transfer.headers, data=b"invalid").status_code == 400
    assert phone.post("/photo", headers=transfer.headers, data=b"x" * (photos.MAX_BYTES + 1)).status_code == 413
    assert owner.get(transfer.path).json["url"] is None
    assert phone.post("/photo", headers=transfer.headers, data=photo()).status_code == 201


@pytest.mark.parametrize("reason", ["cancel", "expire", "disable"])
def test_closed_transfers(app, owner, transfer, reason):
    if reason == "cancel":
        assert owner.delete(transfer.path).status_code == 200
    else:
        with app.app_context():
            if reason == "expire":
                PhotoTransfer.query.one().expires = now() - timedelta(seconds=1)
            else:
                User.query.one().enabled = False
            db.session.commit()
    assert owner.get(transfer.path).status_code == {"expire": 410, "cancel": 404, "disable": 401}[reason]
    assert transfer.phone.post("/photo", headers=transfer.headers, data=photo()).status_code == 410
    with app.app_context():
        assert Image.query.count() == 0


def test_cancel_during_upload(app, monkeypatch, owner, transfer):
    clean = photos.clean_image

    def cancel_during_decode(stream):
        owner.delete(transfer.path)
        return clean(stream)

    monkeypatch.setattr(photos, "clean_image", cancel_during_decode)
    assert transfer.phone.post("/photo", headers=transfer.headers, data=photo()).status_code == 410
    with app.app_context():
        assert Image.query.count() == 0


def test_local_start_only(app, owner, network):
    assert app.test_client().post("/photos", json={}).status_code == 400
    assert owner.post("/photos", json={}, environ_overrides={"REMOTE_ADDR": "203.0.113.1"}).status_code == 403
    app.config["PHOTO_HOST"] = "0.0.0.0"
    assert owner.post("/photos", json={}).status_code == 503


def test_separate_drafts_and_one_time_codes(transfer, owner):
    first = transfer.phone
    second_path = "/photos/" + owner.post("/photos", json={}).json["id"]
    second = transfer.phone
    assert second.post("/photo", headers=transfer.headers, data=photo()).status_code == 403
    assert first.post("/photo", headers=transfer.headers, data=photo()).status_code == 201
    assert owner.get(transfer.path).json["url"]
    assert owner.get(second_path).json["url"] is None


def batch(*images):
    return {"photo": [(BytesIO(data), f"photo-{index}.jpg") for index, data in enumerate(images)]}


def test_ordered_batch_is_private_until_saved(app, transfer, owner, member):
    images = []
    for width in [7, 3, 5]:
        buf = BytesIO()
        Raster.new("RGB", (width, 4), "green").save(buf, "JPEG")
        images.append(buf.getvalue())
    phone = transfer.phone
    assert phone.post("/photo", headers=transfer.headers, data=batch(*images)).status_code == 201
    urls = owner.get(transfer.path).json["urls"]
    assert len(set(urls)) == 3
    assert [Raster.open(BytesIO(owner.get(url).data)).width for url in urls] == [7, 3, 5]
    assert all(member.get(url).status_code == 404 for url in urls)
    assert phone.post("/photo", headers=transfer.headers, data=batch(*images)).status_code == 410
    owner.delete(transfer.path)
    create(owner, content="\n\n".join(f"![Photo]({url})" for url in urls), shared=True)
    assert all(member.get(url).status_code == 200 for url in urls)
    with app.app_context():
        assert Image.query.count() == 3


def test_bad_batch_is_atomic_and_retryable(app, transfer, owner):
    phone = transfer.phone
    response = phone.post("/photo", headers=transfer.headers, data=batch(photo(), b"broken", photo()))
    assert response.status_code == 400
    assert "Photo 2" in response.json["error"]
    too_many = batch(*([photo()] * (photos.MAX_PHOTOS + 1)))
    assert phone.post("/photo", headers=transfer.headers, data=too_many).status_code == 413
    assert owner.get(transfer.path).json["url"] is None
    with app.app_context():
        assert Image.query.count() == 0
    assert phone.post("/photo", headers=transfer.headers, data=batch(photo(), photo())).status_code == 201
    assert len(owner.get(transfer.path).json["urls"]) == 2
