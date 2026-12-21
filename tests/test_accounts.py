from datetime import timedelta

from app import create_app, db
from app.models import User, now
from conftest import PASSWORD, create, csrf, invite


def test_farde_uses_new_instance_setting_and_names(tmp_path, monkeypatch):
    monkeypatch.setenv("FOLIO_INSTANCE", str(tmp_path / "old"))
    monkeypatch.setenv("FARDE_INSTANCE", str(tmp_path / "new"))
    app = create_app({"TESTING": True})
    assert (tmp_path / "new" / "farde.sqlite").is_file()
    assert not (tmp_path / "old").exists()
    assert app.config["SESSION_COOKIE_NAME"] == "farde_session"
    setup = app.test_client().get("/account/setup").text
    assert "Create your workspace · Farde" in setup and "Folio" not in setup


def test_farde_logo_and_favicons(app, owner):
    guest = app.test_client()
    for page in [guest.get("/account/login"), owner.get("/")]:
        assert '<img src="/static/farde.svg"' in page.text
        assert 'rel="icon" href="/static/farde.svg"' in page.text
        assert 'rel="icon" href="/static/favicon-32.png"' in page.text
    for name, mime in [("farde.svg", "image/svg+xml"), ("favicon-32.png", "image/png")]:
        with guest.get("/static/" + name) as asset:
            assert asset.status_code == 200 and asset.mimetype == mime


def test_existing_library_and_session_survive_rename(tmp_path, monkeypatch):
    monkeypatch.delenv("FARDE_INSTANCE", raising=False)
    monkeypatch.setenv("FOLIO_INSTANCE", str(tmp_path))
    old = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///folio.sqlite",
        "SESSION_COOKIE_NAME": "folio_session",
    })
    client = old.test_client()
    client.post("/account/setup", data={
        "name": "Writer", "email": "writer@example.org", "password": PASSWORD,
        "csrf_token": csrf(client, "/account/setup"),
    })
    client.environ_base["HTTP_X_CSRFTOKEN"] = csrf(client)
    path = create(client, title="Original title", content="Original content")
    upgraded = create_app({"TESTING": True}).test_client()
    upgraded.set_cookie("folio_session", client.get_cookie("folio_session").value)
    assert "Original title · Farde" in upgraded.get(path).text
    assert upgraded.get(path + "/markdown").text == "Original content"
    assert "Created document" in upgraded.get(path + "/history").text
    assert not (tmp_path / "farde.sqlite").exists()


def test_setup_is_local_and_csrf_protected(app):
    client = app.test_client()
    assert client.get("/account/setup", environ_overrides={"REMOTE_ADDR": "192.0.2.1"}).status_code == 403
    assert client.post("/account/setup", data={}).status_code == 400
    data = {"csrf_token": csrf(client), "name": "New", "email": "me@example.org", "password": "short"}
    assert "12 to 256" in client.post("/account/setup", data=data).text
    response = client.post("/account/setup", data=dict(data, guide="on", password=PASSWORD), follow_redirects=True)
    assert "Getting started with Farde" in response.text
    assert "Private" in response.text
    assert client.get("/account/setup").status_code == 302
    assert client.post("/documents", json={"title": "Missing token"}).status_code == 400


def test_invites_are_single_use_rotatable_and_time_limited(app, owner, member):
    assert member.get("/account/members").status_code == 403
    assert member.post("/account/members", data={"email": "x@example.org"}).status_code == 403
    first = invite(owner, "new@example.org")
    second = invite(owner, "new@example.org")
    assert first != second
    assert owner.get(first).status_code == 410
    with app.app_context():
        user = User.query.filter_by(email="new@example.org").one()
        user.invite_expires = now() - timedelta(seconds=1)
        db.session.commit()
    assert owner.get(second).status_code == 410


def test_disabled_member_loses_session(owner, member):
    assert member.get("/").status_code == 200
    toggle = {"action": "toggle", "email": "member@example.org"}
    assert owner.post("/account/members", data=toggle).status_code == 302
    assert member.get("/").status_code == 302
    owner.post("/account/members", data=toggle)
    assert member.get("/").status_code == 302


def test_profile_login_logout_and_old_sessions(app, owner):
    client = app.test_client()
    login = {"email": "OWNER@example.org", "password": PASSWORD}
    assert client.post("/account/login", data=dict(login, csrf_token=csrf(client))).status_code == 302
    profile = {"current": PASSWORD, "password": "my-updated-password", "name": "New Name"}
    assert owner.post("/account/profile", data=profile).status_code == 302
    assert client.get("/").status_code == 302
    assert "New Name" in owner.get("/").text
    assert owner.post("/account/logout", data={"csrf_token": csrf(owner)}).status_code == 302
    assert "Invalid email" in client.post("/account/login", data=dict(login, csrf_token=csrf(client))).text
    assert client.post("/account/login", data=dict(login, csrf_token=csrf(client), password=profile["password"])).status_code == 302
