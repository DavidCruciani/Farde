from contextlib import closing
from email.message import Message
from io import BytesIO
from pathlib import PurePosixPath
from unittest.mock import Mock
from zipfile import ZipFile

from PIL import Image as Raster
import pytest

from app import archive, hedgedoc
from app.models import Document, Revision
from conftest import PASSWORD, create, csrf


def test_import_batch_creates_private_pages_and_histories(app, owner, member):
    original = create(owner, title="Agenda", content="Keep me", locked=True, shared=True)
    items = [{"title": "Agenda", "content": "# Notes\r\n\nCafé"}, {"title": "Agenda", "content": ""}]
    response = member.post("/import", json={
        "documents": items, "category": "Work/Team", "tags": ["One", "one"], "shared": True,
    })
    assert response.status_code == 201
    assert len(set(response.json["ids"])) == 2
    for uid, item in zip(response.json["ids"], items):
        url = f"/documents/{uid}"
        assert member.get(url + "/markdown").text == item["content"]
        assert owner.get(url).status_code == 404
        assert "Created document" in member.get(url + "/history").text
        with app.app_context():
            doc = Document.query.filter_by(id=uid).one()
            rev = Revision.query.filter_by(document_id=uid).one()
            assert doc.category == "Work / Team" and doc.tags == ["one"]
            assert rev.version == 1 and rev.actor_id == doc.owner_id and rev.content == item["content"]
    assert owner.get(original + "/markdown").text == "Keep me"


def test_invalid_import_is_atomic(app, owner):
    good = {"title": "Valid", "content": "Text"}
    for items in ([], [good] * 51, [good, None], [good, {"title": "Empty"}],
                  [good, dict(good, content="bad\x00text")], [good, dict(good, content="/images/" + "a"*32)]):
        assert owner.post("/import", json={"documents": items}).status_code == 400
    assert owner.post("/import", json={"documents": [dict(good, content="x"*1_000_001)]}).status_code == 413
    with app.app_context():
        assert Document.query.count() == Revision.query.count() == 0


def test_remote_image_paths_survive_import_without_local_attachments(app, owner):
    source = f"![Photo](https://pad.example.org/images/{'f' * 32})"
    result = owner.post("/import", json={"documents": [{"title": "Photos", "content": source}]})
    assert result.status_code == 201
    with app.app_context():
        assert Revision.query.one().image_ids == []
    with ZipFile(BytesIO(owner.post("/export", json={"ids": result.json["ids"]}).data)) as z:
        assert z.namelist() == ["Photos.md"]
        assert z.read("Photos.md").decode() == source


@pytest.mark.parametrize(("link", "target"), [
    ("https://pad.example.org/demo?edit#part", "/demo/download"),
    ("https://pad.example.org/s/short-id/?view", "/s/short-id/download"),
    ("https://pad.example.org/p/short-id", "/s/short-id/download"),
    ("https://pad.example.org/notes/alias/download", "/notes/alias/download"),
    ("https://pad.example.org/sub/site/r%C3%A9sum%C3%A9", "/sub/site/r%C3%A9sum%C3%A9/download"),
])
def test_hedgedoc_normalization(app, link, target):
    with app.app_context():
        assert hedgedoc.download_target(link) == ("pad.example.org", 443, True, False, target)


def mock_server(monkeypatch, body, mime="text/markdown", status=200):
    stream = BytesIO(body)
    response = Mock(status=status, headers=Message(), length=None, read1=stream.read1)
    response.headers["Content-Type"] = mime
    connection = Mock()
    connection.getresponse.return_value = closing(response)
    connect = Mock(return_value=connection)
    monkeypatch.setattr(hedgedoc, "connect", connect)
    return connect, connection


def test_hedgedoc_preview_does_not_save_or_send_account_credentials(app, member, monkeypatch):
    app.config["HEDGEDOC_ORIGINS"] = {"http://notes.internal:3000"}
    connect, connection = mock_server(monkeypatch, b"\xef\xbb\xbf# Demo\n\nExample\n")
    result = member.post("/import/hedgedoc", json={"url": "http://notes.internal:3000/s/example?view"})
    assert result.json == {"content": "# Demo\n\nExample\n"}
    connect.assert_called_once_with("notes.internal", 3000, False, True)
    args, kwargs = connection.request.call_args
    assert args == ("GET", "/s/example/download")
    assert set(kwargs["headers"]) == {"Accept", "Connection"}
    connection.close.assert_called_once()
    with app.app_context():
        assert Document.query.count() == 0


@pytest.mark.parametrize(("status", "mime", "body", "code"), [
    (200, "text/html", b"<html>Sign in", 422),
    (200, "text/plain", b"<!doctype html>", 422),
    (200, "text/markdown", b"\xff", 422),
    (200, "application/octet-stream", b"a\x00b", 422),
    (200, "text/markdown", b"large content", 413),
    (302, "text/markdown", b"redirect", 422),
    (401, "text/markdown", b"forbidden", 422),
])
def test_failed_downloads(owner, monkeypatch, status, mime, body, code):
    mock_server(monkeypatch, body, mime, status)
    if code == 413:
        monkeypatch.setattr(hedgedoc, "MAX_BYTES", 10)
    response = owner.post("/import/hedgedoc", json={"url": "https://pad.example.org/note"})
    assert response.status_code == code and response.json["error"]


def test_hedgedoc_transport_restrictions(owner, monkeypatch):
    answers = [(None, None, None, None, (addr, 443)) for addr in ["8.8.8.8", "127.0.0.1"]]
    monkeypatch.setattr(hedgedoc.socket, "getaddrinfo", lambda *args, **kwargs: answers)
    dial = Mock()
    monkeypatch.setattr(hedgedoc.socket, "create_connection", dial)
    for url in [
        "file:///example", "http://example.org/note", "https://user:pw@example.org/note",
        "https://example.org/", "https://example.org/../note", "https://example.org/note",
    ]:
        assert owner.post("/import/hedgedoc", json={"url": url}).status_code == 400
    dial.assert_not_called()


def test_export_filters_and_visibility(owner, member):
    private = create(owner, title="Personal", content="Private")
    shared = create(owner, title="Shared page", content="Team", shared=True, locked=True)
    assert 'Personal' not in member.get("/export").text
    assert 'Shared page' in member.get("/export?q=Team").text
    assert 'Shared page' not in member.get("/export?scope=private").text
    ids = [url.rsplit("/", 1)[1] for url in (private, shared)]
    assert member.post("/export", json={"ids": ids}).status_code == 404
    assert member.post("/export", json={"ids": []}).status_code == 400
    assert member.post("/export", json={"ids": ids * 251}).status_code == 400
    result = member.post("/export", json={"ids": ids[1:]})
    assert result.mimetype == "application/zip" and "no-store" in result.headers["Cache-Control"]
    assert "farde.zip" in result.headers["Content-Disposition"]
    with ZipFile(BytesIO(result.data)) as z:
        assert z.namelist() == ["Shared page.md"] and z.read("Shared page.md") == b"Team"


def test_export_all_pages_and_unique_portable_paths(owner):
    names = ["../Agenda", "Résumé", "RÉSUMÉ", "A:1", "A/1", "con", "Notes.md"] + ["Page"] * 21
    result = owner.post("/import", json={
        "category": "../Work/Equipe", "documents": [{"title": name, "content": str(i)} for i, name in enumerate(names)]
    })
    assert result.status_code == 201
    assert owner.get("/export").text.count('class="export-row"') == len(names)
    data = owner.post("/export", json={"ids":result.json["ids"]}).data
    with ZipFile(BytesIO(data)) as z:
        assert len({name.casefold() for name in z.namelist()}) == len(names)
        for name in z.namelist():
            assert not PurePosixPath(name).is_absolute()
            assert ".." not in PurePosixPath(name).parts and "\\" not in name
            assert name.endswith(".md") and "/Work/Equipe/" in name
        assert any(name.endswith("/Notes.md") for name in z.namelist())
        assert sorted(int(z.read(n)) for n in z.namelist()) == list(range(len(names)))


def test_portable_images_exclude_archived_uploads(owner, member, monkeypatch):
    urls = []
    for color in ("navy", "gray"):
        data = BytesIO()
        Raster.new("RGB", (4, 3), color).save(data, "PNG")
        data.seek(0)
        urls.append(owner.post("/images", data={"image": (data, "demo.png")}).json["url"])
    path = create(owner, title="Old", content=f"![old]({urls[0]})")
    source = f"![new]({urls[1]})\n\n[photo]: {urls[1]}\n"
    assert owner.put(path, json=dict(version=1, title="Now", category="Work", shared=True, content=source)).status_code == 200
    ids = [path.split("/")[-1]]
    data = member.post("/export", json={"ids":ids}).data
    with ZipFile(BytesIO(data)) as z:
        assert len(z.namelist()) == 2
        asset = next(n for n in z.namelist() if n.endswith(".png"))
        assert z.read(asset) == owner.get(urls[1]).data
        assert z.read("Work/Now.md").decode() == source.replace(urls[1], asset.removeprefix("Work/"))
    raw = member.post("/export", json={"ids":ids, "include_images": False})
    with ZipFile(BytesIO(raw.data)) as z:
        assert z.namelist() == ["Work/Now.md"] and z.read("Work/Now.md").decode() == source
    monkeypatch.setattr(archive, "MAX_BYTES", 8)
    assert member.post("/export", json={"ids":ids}).status_code == 413


def test_login_and_csrf(app, owner):
    anonymous = app.test_client()
    for path in ["/import", "/export"]:
        assert anonymous.get(path).status_code == 302
    for path in ["/import", "/import/hedgedoc", "/export"]:
        assert owner.post(path, json={}, headers={"X-CSRFToken": "invalid"}).status_code == 400


@pytest.mark.parametrize("target", ["/import", "/export?scope=private"])
def test_resume_transfer_after_sign_in(app, owner, target):
    client = app.test_client()
    login = client.get(target).location
    result = client.post(login, data={
        "email": "owner@example.org", "password": PASSWORD, "csrf_token": csrf(client, login),
    })
    assert result.location == target
