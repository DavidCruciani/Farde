import json
import re
from io import BytesIO

from PIL import Image as Raster

from app import create_app, db
from app.models import Document, Image, Revision, User
from conftest import create


def upload(client):
    buf = BytesIO()
    Raster.new("RGB", (4, 3), "navy").save(buf, "PNG")
    buf.seek(0)
    return client.post("/images", data={"image": (buf, "picture.png")}).json["url"]


def source(html, element):
    return json.loads(re.search(f'id="{element}">(.*?)</script>', html, re.S)[1])


def test_author_changes_and_any_pair(app, owner, member):
    path = create(owner, title="Original", category="Work", tags=["base"], shared=True)
    assert "Created document" in member.get(path + "/history").text
    update = dict(title="Second", content="## Body", tags=["edited"], category="Work / Reports")
    assert member.put(path, json=dict(update, version=1)).status_code == 200
    assert owner.put(path, json=dict(update, version=2, content="## Third")).status_code == 200
    html = owner.get(path + "/history").text
    assert "Reader" in html and "First Writer" in html and "<vt-diff" in html
    assert source(html, "original") == "## Body"
    assert source(html, "modified") == "## Third"
    html = member.get(path + "/history?version=1&compare=3").text
    assert source(html, "original") == "## Text"
    assert source(html, "modified") == "## Third"
    assert "Original" in html and "Second" in html and "Work / Reports" in html
    assert member.get(path + "/history?version=2&compare=2").status_code == 400
    assert member.get(path + "/history?version=99").status_code == 404
    assert member.get(path + "/history?compare=99").status_code == 404
    with app.app_context():
        edit = Revision.query.filter_by(version=2).one()
        assert edit.actor_id == User.query.filter_by(name="Reader").one().id
        assert edit.changes == ["title", "content", "category", "tags"]
        assert edit.saved_at is not None
        User.query.filter_by(name="Reader").update({"name": "New Name"})
        db.session.commit()
    assert "Reader" in owner.get(path + "/history").text


def test_restore_shared_image_and_undo(app, owner, member):
    image = upload(member)
    initial = dict(title="Images", category="Old / Path", tags=["first"], content=f"![]({image})")
    path = create(member, shared=True, **initial)
    assert owner.put(path, json={"version": 1, "title": "New", "content": "Later"}).status_code == 200
    assert owner.get(image).status_code == 404
    assert owner.get(image + "?version=1").status_code == 200
    assert owner.get(image + "?version=2").status_code == 404
    assert owner.post(path + "/history/1/restore", json={"version": 2}).status_code == 200
    assert owner.get(image).status_code == 200
    with app.app_context():
        doc = Document.query.one()
        assert doc.shared and not doc.locked
        assert doc.title == "Images" and doc.tags == ["first"] and doc.category == "Old / Path"
        assert doc.content == initial["content"]
        assert doc.editor_id != doc.owner_id
        restored = Revision.query.filter_by(version=3).one()
        assert restored.restored_from == 1 and restored.actor_name == "First Writer"
        assert Image.query.count() == 1
    assert member.post(path + "/history/2/restore", json={"version": 3}).status_code == 200
    assert member.get(path + "/markdown").text == "Later"
    assert member.get(image).status_code == 404
    assert member.get(image + "?version=3").status_code == 200
    assert member.delete(path, json={"version": 4}).status_code == 200
    assert member.get(path + "/history").status_code == 404
    with app.app_context():
        assert Image.query.count() == Revision.query.count() == 0


def test_private_revisions_and_images_stay_private_when_sharing(app, member, owner):
    image = upload(member)
    path = create(member, title="Private notes", content=f"Private draft ![]({image})", tags=["secret"])
    history = path + "/history"
    assert owner.get(history).status_code == 404
    assert app.test_client().get(history).status_code == 302
    published = {"version": 1, "shared": True, "title": "Public notes", "content": "Public text"}
    assert member.put(path, json=published).status_code == 200
    html = owner.get(history).text
    assert "Private draft" not in html and "Private notes" not in html and "secret" not in html
    assert image not in html
    for args in ("version=1", "version=1&view=preview", "compare=1"):
        assert owner.get(history + "?" + args).status_code == 404
    assert owner.get(image).status_code == 404
    assert owner.get(image + "?version=1").status_code == 404
    assert member.get(image + "?version=1").status_code == 200
    assert owner.put(path, json={"title": "Other", "version": 2, "content": image}).status_code == 400
    assert owner.post(history + "/1/restore", json={"version": 2, "confirm_sharing": True}).status_code == 404
    assert member.post(history + "/1/restore", json={"version": 2}).status_code == 400
    assert member.post(history + "/1/restore", json={"version": 2, "confirm_sharing": True}).status_code == 200
    assert owner.get(image).status_code == 200
    assert owner.get(image + "?version=1").status_code == 404
    assert member.put(path, json=dict(published, version=3, shared=False)).status_code == 200
    assert owner.get(history + "?version=3").status_code == 404
    assert owner.get(image + "?version=3").status_code == 404
    assert owner.post(history + "/3/restore", json={"version": 4}).status_code == 404
    assert member.post(history + "/3/restore", json={"version": 4}).status_code == 200
    assert owner.get(path).status_code == 404


def test_locks_stale_and_metadata_only(app, owner, member):
    path = create(owner, shared=True)
    assert member.put(path, json={"title": "Changed", "version": 1, "content": "## Text"}).status_code == 200
    assert owner.post(path + "/access", json={"version": 2, "locked": True}).status_code == 200
    html = member.get(path + "/history").text
    assert "Locked document" in html and "Markdown is unchanged" in html
    for actor in (owner, member):
        assert 'id="restore"' not in actor.get(path + "/history?version=1").text
        assert actor.post(path + "/history/1/restore", json={"version": 3}).status_code == 423
    assert owner.post(path + "/access", json={"version": 3, "locked": False}).status_code == 200
    assert member.post(path + "/history/1/restore", json={"version": 2}).status_code == 409
    assert owner.post(path + "/history/4/restore", json={"version": 4}).status_code == 400
    assert member.post(path + "/history/3/restore", json={"version": 4}).status_code == 200
    with app.app_context():
        assert not Document.query.one().locked
        assert Revision.query.count() == 5
        assert Revision.query.filter_by(version=3).one().actor_name == "First Writer"


def test_invalid_or_no_change_does_not_write_history(app, owner):
    path = create(owner)
    assert owner.put(path, json={"version": 1, "title": "Notes", "content": "## Text"}).status_code == 200
    missing = f"/images/{'0' * 32}"
    assert owner.put(path, json={"version": 1, "title": "No image", "content": missing}).status_code == 400
    with app.app_context():
        assert Document.query.one().version == Revision.query.count() == 1
        assert Document.query.one().title == "Notes"


def test_upgrade_only_snapshots_existing_current_state(app, owner):
    path = create(owner)
    owner.put(path, json={"version": 1, "title": "Existing", "content": "Saved copy"})
    # Simulate the old schema in the fixture's isolated database.
    with app.app_context():
        Revision.__table__.drop(db.engine)
    for _ in range(2):
        reopened = create_app({
            "TESTING": True, "SECRET_KEY": "test-key",
            "SQLALCHEMY_DATABASE_URI": app.config["SQLALCHEMY_DATABASE_URI"],
        })
        with reopened.app_context():
            row = Revision.query.one()
            assert row.action == "baseline" and row.version == 2
            assert row.content == "Saved copy" and row.actor_name == "First Writer"
            assert row.saved_at == Document.query.one().updated
    assert "Initial snapshot" in owner.get(path + "/history").text
    assert owner.put(path, json={"version": 2, "title": "Next"}).status_code == 200
    assert owner.post(path + "/history/2/restore", json={"version": 3}).status_code == 200
    assert owner.get(path + "/markdown").text == "Saved copy"
