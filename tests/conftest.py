import re
from urllib.parse import urlsplit

import pytest

from app import create_app


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("FARDE_INSTANCE", str(tmp_path))
    return create_app({
        "TESTING": True,
        "SECRET_KEY": "test-key",
        "SQLALCHEMY_DATABASE_URI": "sqlite:///" + str(tmp_path / "test.sqlite"),
    })


PASSWORD = "for-test-use-only"


def csrf(client, path="/"):
    html = client.get(path, follow_redirects=True).text
    return re.search(r'name="csrf-token" content="([^"]+)"', html)[1]


@pytest.fixture
def owner(app):
    client = app.test_client()
    response = client.post("/account/setup", data={
        "name": "First Writer", "email": "owner@example.org",
        "password": PASSWORD, "csrf_token": csrf(client, "/account/setup"),
    })
    assert response.status_code == 302
    client.environ_base["HTTP_X_CSRFTOKEN"] = csrf(client)
    return client


def invite(owner, email):
    response = owner.post("/account/members", data={"email": email})
    assert response.status_code == 200
    return urlsplit(re.search(r'id="invite"[^>]+value="([^"]+)"', response.text)[1]).path


@pytest.fixture
def member(app, owner):
    link = invite(owner, "member@example.org")
    client = app.test_client()
    response = client.post(link, data={"csrf_token": csrf(client, link), "name": "Reader", "password": PASSWORD})
    assert response.status_code == 302
    assert client.get(link).status_code == 410
    client.environ_base["HTTP_X_CSRFTOKEN"] = csrf(client)
    return client


def create(client, **fields):
    response = client.post("/documents", json={"title": "Notes", "content": "## Text", **fields})
    assert response.status_code == 201, response.text
    return response.json["url"]
