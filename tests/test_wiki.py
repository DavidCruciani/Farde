import re
import pytest

from app import db
from app.models import Document
from conftest import create


def rows(response):
    assert response.status_code == 200
    return re.findall(r'<article class="result">.*?<h2><a [^>]+>(.*?)</a>', response.text, re.S)


def test_private_including_against_admin(app, member, owner):
    path = create(member, title="Personal", content="Orchid", category="Home/Trips", tags=["weekend"])
    assert "Personal" in member.get(path).text
    for url in (path, path + "/edit", path + "/markdown"):
        assert owner.get(url).status_code == 404
    assert owner.put(path, json={"version": 1, "title": "Changed"}).status_code == 404
    assert owner.post(path + "/star", json={"starred": True}).status_code == 404
    assert owner.delete(path, json={"version": 1}).status_code == 404
    assert not rows(owner.get("/?q=Orchid"))
    listing = owner.get("/").text
    for hidden in ("Personal", "Orchid", "Home", "weekend"):
        assert hidden not in listing
    anonymous = app.test_client()
    assert anonymous.get(path).status_code == 302
    assert anonymous.get(path + "/markdown").status_code == 302
    assert "no-store" in member.get(path).headers["Cache-Control"]


def test_collaboration_locking_and_stale_edits(owner, member):
    path = create(owner, shared=True)
    assert member.get(path + "/edit").status_code == 200
    for change in ({"locked": True}, {"shared": False}):
        assert member.put(path, json={"version": 1, "title": "Edited", **change}).status_code == 403
    assert member.put(path, json={"version": 1, "title": "Edited", "content": "## New"}).status_code == 200
    assert owner.put(path, json={"version": 1, "title": "Old"}).status_code == 409
    assert owner.delete(path, json={"version": 1}).status_code == 409
    access = path + "/access"
    assert member.post(access, json={"version": 2, "locked": True}).status_code == 403
    assert owner.post(access, json={"version": 2, "locked": True}).status_code == 200
    for client in (member, owner):
        assert client.get(path).status_code == 200
        assert client.get(path + "/edit").status_code == 423
        assert client.put(path, json={"version": 3, "title": "edit"}).status_code == 423
    assert member.post(access, json={"version": 3, "locked": False}).status_code == 403
    assert owner.delete(path, json={"version": 3}).status_code == 423
    assert owner.post(access, json={"version": 3, "locked": False}).status_code == 200
    assert member.delete(path, json={"version": 4}).status_code == 403
    assert owner.get(path + "/markdown").data == b"## New"
    assert owner.delete(path, json={"version": 4}).status_code == 200
    assert owner.get(path).status_code == 404


def test_filters_snippets_and_nested_paths(owner, member):
    path = create(owner, title="Équipe", content="100% Ready", category="Work / A / B",
                  tags=["Note", "note", "Review"], shared=True)
    create(owner, title="Ready for 100", content="Équipe", category="Workshop", tags=["noteworthy"])
    create(owner, title="Specs", category="Work / AB")
    assert rows(owner.get("/?q=éQUIPE&field=title")) == ["Équipe"]
    assert rows(owner.get("/?q=éQUIPE&field=content")) == ["Ready for 100"]
    assert rows(owner.get("/?q=ready")) == ["Ready for 100", "Équipe"]
    assert rows(owner.get("/?q=100%25")) == ["Équipe"]
    assert rows(owner.get("/?tag=note")) == ["Équipe"]
    assert set(rows(owner.get("/?category=Work"))) == {"Équipe", "Specs"}
    assert rows(owner.get("/?category=Work+%2F+A")) == ["Équipe"]
    assert rows(member.get("/?scope=shared")) == ["Équipe"]
    assert len(rows(owner.get("/?scope=private"))) == 2
    assert member.post(path + "/star", json={"starred": True}).status_code == 200
    assert rows(member.get("/?scope=starred")) == ["Équipe"]
    assert rows(owner.get("/?scope=starred")) == []
    assert owner.put(path, json={"version": 1, "title": "Personal", "shared": False}).status_code == 200
    assert rows(member.get("/?scope=starred")) == []
    assert "review" not in member.get("/").text


def test_render_and_round_trip_markdown(owner):
    content = '## Header\n\n**bold**\n\n</script><div>example</div>\n'
    path = create(owner, title="Special <title>", content=content)
    html = owner.get(path).text
    assert "</script><div>example" not in html
    assert "Special &lt;title&gt;" in html
    download = owner.get(path + "/markdown")
    assert download.text == content
    assert download.headers["Content-Disposition"].endswith('.md"')


@pytest.mark.parametrize("invalid", [
    {"title": ""}, {"shared": "false"}, {"locked": 1}, {"category": "Work//Team"},
    {"tags": ["a" * 41]}, {"tags": None}, {"content": []},
])
def test_bad_input(app, owner, invalid):
    assert owner.post("/documents", json={"title": "Valid", **invalid}).status_code == 400
    with app.app_context():
        assert db.session.query(Document).count() == 0
