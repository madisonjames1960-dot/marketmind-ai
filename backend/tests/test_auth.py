from sqlalchemy import text

from app.core.db import engine
from tests.conftest import register


def test_register_sets_secure_cookie_and_me_works(client):
    r = register(client)
    assert r.status_code == 201
    cookie = r.headers["set-cookie"]
    assert "mm_session=" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie
    me = client.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["email"] == "ilias@example.com"


def test_password_is_hashed_not_stored(client):
    register(client)
    with engine.connect() as c:
        h = c.execute(text("select password_hash from users")).scalar()
    assert h.startswith("$argon2") and "StrongPass123" not in h


def test_session_token_is_stored_as_hash(client):
    r = register(client)
    token = client.cookies.get("mm_session")
    with engine.connect() as c:
        stored = c.execute(text("select token_hash from sessions")).scalar()
    assert token and stored != token and len(stored) == 64


def test_duplicate_email_case_insensitive(client):
    register(client)
    client.cookies.clear()
    r = register(client, email="ILIAS@Example.com")
    assert r.status_code == 409


def test_weak_password_rejected(client):
    r = register(client, password="short")
    assert r.status_code == 422 and "10 characters" in r.json()["detail"]


def test_bad_email_rejected(client):
    r = register(client, email="not-an-email")
    assert r.status_code == 422 and "valid email" in r.json()["detail"]


def test_login_logout_flow(client):
    register(client)
    client.cookies.clear()
    assert client.get("/api/auth/me").status_code == 401
    bad = client.post("/api/auth/login", json={"email": "ilias@example.com", "password": "WrongPass123"})
    assert bad.status_code == 401 and bad.json()["detail"] == "Email or password is not correct."
    ok = client.post("/api/auth/login", json={"email": "Ilias@example.com", "password": "StrongPass123"})
    assert ok.status_code == 200
    assert client.get("/api/auth/me").status_code == 200
    assert client.post("/api/auth/logout").status_code == 204
    # The old token is revoked on the server, not just deleted from the browser.
    assert client.get("/api/auth/me").status_code == 401


def test_revoked_token_cannot_be_reused(client):
    register(client)
    token = client.cookies.get("mm_session")
    client.post("/api/auth/logout")
    client.cookies.set("mm_session", token)
    assert client.get("/api/auth/me").status_code == 401


def test_unknown_email_gives_same_message(client):
    r = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "Whatever123"})
    assert r.status_code == 401 and r.json()["detail"] == "Email or password is not correct."


def test_lockout_after_five_failures(client):
    register(client)
    client.cookies.clear()
    for _ in range(5):
        assert client.post("/api/auth/login", json={"email": "ilias@example.com", "password": "WrongPass123"}).status_code == 401
    r = client.post("/api/auth/login", json={"email": "ilias@example.com", "password": "StrongPass123"})
    assert r.status_code == 429


def test_change_password_logs_out_other_devices(client):
    from fastapi.testclient import TestClient

    from app.main import app

    register(client)
    other = TestClient(app)
    other.headers.update({"x-mm-client": "web"})
    other.post("/api/auth/login", json={"email": "ilias@example.com", "password": "StrongPass123"})
    assert other.get("/api/auth/me").status_code == 200
    r = client.post("/api/auth/change-password", json={"current_password": "StrongPass123", "new_password": "NewStrong4567"})
    assert r.status_code == 204
    assert client.get("/api/auth/me").status_code == 200
    assert other.get("/api/auth/me").status_code == 401


def test_csrf_header_required_for_changes(client):
    client.headers.pop("x-mm-client")
    r = register(client)
    assert r.status_code == 403


def test_audit_log_cannot_be_edited_or_deleted(client):
    register(client)
    import pytest
    from sqlalchemy.exc import DBAPIError

    with pytest.raises(DBAPIError):
        with engine.begin() as c:
            c.execute(text("update audit_events set action='x'"))
    with pytest.raises(DBAPIError):
        with engine.begin() as c:
            c.execute(text("delete from audit_events"))
    with engine.connect() as c:
        assert c.execute(text("select count(*) from audit_events where action='user.registered'")).scalar() == 1
