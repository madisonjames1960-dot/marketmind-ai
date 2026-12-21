"""Dec 21: sign-ups wait for the owner's approval, the Admin page, daily limits, real money for other users,
and proof that one user can never see or change another user's data."""
import re
import uuid

from sqlalchemy import select, text

from app.core.db import SessionLocal, engine
from app.main import app
from app.models import Notification, User
from tests.conftest import register

PASSWORD = "StrongPass123"
PUBLIC = {("POST", "/api/auth/register"), ("POST", "/api/auth/login"), ("GET", "/api/health"),
          ("POST", "/api/connector/mt5/push"), ("GET", "/api/cron/trading-tick"),
          ("POST", "/api/connector/mt5/orders/{order_id}/result")}


def signup(client, email, name="Ade Friend"):
    return client.post("/api/auth/register", json={"full_name": name, "email": email, "password": PASSWORD})


def login(client, email):
    client.cookies.clear()
    return client.post("/api/auth/login", json={"email": email, "password": PASSWORD})


def owner_and_member(client):
    """Owner signed up first; a member signed up and was approved by the owner. Client ends signed in as owner."""
    assert register(client, email="owner@example.com", password=PASSWORD).status_code == 201
    client.cookies.clear()
    assert signup(client, "friend@example.com").json()["status"] == "pending"
    login(client, "owner@example.com")
    mid = next(u["id"] for u in client.get("/api/admin/users").json()["users"] if u["email"] == "friend@example.com")
    assert client.post(f"/api/admin/users/{mid}/approve").json()["status"] == "approved"
    return mid


# ---------------------------------------------------------------- sign-up and approval

def test_first_account_is_the_owner_and_later_ones_wait(client):
    r = register(client, email="owner@example.com", password=PASSWORD)
    assert r.status_code == 201 and r.json()["is_owner"] and r.json()["status"] == "approved"
    client.cookies.clear()
    r = signup(client, "friend@example.com")
    assert r.status_code == 201 and r.json() == {"status": "pending", "message": r.json()["message"]}
    assert "mm_session" not in client.cookies
    r = login(client, "friend@example.com")
    assert r.status_code == 403 and "waiting" in r.json()["detail"]
    assert client.get("/api/auth/me").status_code == 401
    with SessionLocal() as db:
        owner = db.scalar(select(User).where(User.email == "owner@example.com"))
        n = db.scalar(select(Notification).where(Notification.user_id == owner.id, Notification.kind == "signup"))
        assert n and "Ade Friend" in n.title and n.link == "/app/admin"


def test_owner_approves_then_member_can_log_in(client):
    mid = owner_and_member(client)
    r = login(client, "friend@example.com")
    assert r.status_code == 200 and r.json()["role"] == "member" and not r.json()["is_owner"]
    assert client.get("/api/auth/me").json()["id"] == mid
    assert any(n["kind"] == "welcome" for n in client.get("/api/notifications").json()["items"])


def test_a_waiting_account_with_a_session_still_cannot_get_in(client):
    register(client, email="owner@example.com", password=PASSWORD)
    client.cookies.clear()
    signup(client, "friend@example.com")
    # even if a session row existed for a waiting account (it never should), it is refused
    from app.core.security import hash_token
    with engine.begin() as c:
        uid = c.execute(text("SELECT id FROM users WHERE email='friend@example.com'")).scalar()
        c.execute(text("INSERT INTO sessions (id, user_id, token_hash, expires_at) VALUES (:i, :u, :h, now() + interval '1 day')"),
                  {"i": uuid.uuid4(), "u": uid, "h": hash_token("forged")})
    client.cookies.set("mm_session", "forged")
    assert client.get("/api/auth/me").status_code == 401


def test_signups_closed_full_and_too_many_from_one_place(client):
    register(client, email="owner@example.com", password=PASSWORD)
    p = client.get("/api/admin/platform").json()
    assert p["signups_open"] and p["max_users"] == 50 and not p["others_real_money"]
    client.put("/api/admin/platform", json={**{k: p[k] for k in ("signals_on", "limit_ai", "limit_academy", "limit_lab", "limit_mind",
                                                                   "others_real_money")}, "signups_open": False, "max_users": 50})
    client.cookies.clear()
    r = signup(client, "a@example.com")
    assert r.status_code == 403 and "closed" in r.json()["detail"]
    login(client, "owner@example.com")
    client.put("/api/admin/platform", json={**{k: p[k] for k in ("signals_on", "limit_ai", "limit_academy", "limit_lab", "limit_mind",
                                                                   "others_real_money")}, "signups_open": True, "max_users": 2})
    client.cookies.clear()
    assert signup(client, "a@example.com").status_code == 201
    r = signup(client, "b@example.com")
    assert r.status_code == 403 and "full" in r.json()["detail"]
    login(client, "owner@example.com")
    client.put("/api/admin/platform", json={**{k: p[k] for k in ("signals_on", "limit_ai", "limit_academy", "limit_lab", "limit_mind",
                                                                   "others_real_money")}, "signups_open": True, "max_users": 100})
    client.cookies.clear()
    for i in range(3):  # the owner and "a" signed up from here too: 5 in an hour is the most
        assert signup(client, f"c{i}@example.com").status_code == 201
    r = signup(client, "c9@example.com")
    assert r.status_code == 429


def test_members_cannot_use_owner_only_things(client):
    owner_and_member(client)
    login(client, "friend@example.com")
    assert client.get("/api/admin/users").status_code == 403
    assert client.get("/api/admin/platform").status_code == 403
    assert client.put("/api/admin/platform", json={}).status_code in (403, 422)
    assert client.post("/api/outlook/run").status_code == 403
    assert client.get("/api/connections/gateway-check").status_code == 403
    me = client.get("/api/auth/me").json()
    with SessionLocal() as db:
        owner = db.scalar(select(User).where(User.email == "owner@example.com"))
    assert client.post(f"/api/admin/users/{owner.id}/active", json={"active": False}).status_code == 403
    assert me["role"] == "member"


def test_owner_cannot_be_blocked_and_blocking_signs_out_and_stops_trading(client):
    mid = owner_and_member(client)
    with SessionLocal() as db:
        owner = db.scalar(select(User).where(User.email == "owner@example.com"))
    assert client.post(f"/api/admin/users/{owner.id}/active", json={"active": False}).status_code == 409
    other = client.__class__(app)
    other.headers.update({"x-mm-client": "web"})
    assert login(other, "friend@example.com").status_code == 200
    assert client.post(f"/api/admin/users/{mid}/active", json={"active": False}).json()["status"] == "blocked"
    assert other.get("/api/auth/me").status_code == 401
    assert login(other, "friend@example.com").status_code == 401
    with SessionLocal() as db:
        from app.models import UserSettings
        assert db.get(UserSettings, uuid.UUID(mid)).emergency_stop is True
    assert client.post(f"/api/admin/users/{mid}/approve").status_code == 409
    assert client.post(f"/api/admin/users/{mid}/active", json={"active": True}).json()["status"] == "approved"
    assert login(other, "friend@example.com").status_code == 200


# ---------------------------------------------------------------- daily limits

def test_members_have_daily_limits_and_the_owner_has_none(client):
    owner_and_member(client)
    p = client.get("/api/admin/platform").json()
    client.put("/api/admin/platform", json={**{k: p[k] for k in ("signups_open", "max_users", "signals_on", "others_real_money",
                                                                   "limit_lab", "limit_mind")}, "limit_ai": 2, "limit_academy": 0})
    for _ in range(3):  # the owner is never limited
        assert client.post("/api/ai/chat", json={"message": "hello"}).status_code == 200
    login(client, "friend@example.com")
    for _ in range(2):
        assert client.post("/api/ai/chat", json={"message": "hello"}).status_code == 200
    r = client.post("/api/ai/chat", json={"message": "hello"})
    assert r.status_code == 429 and "2 AI questions" in r.json()["detail"]
    assert client.post("/api/ai/chat/stream", json={"message": "hello"}).status_code == 429
    r = client.post("/api/academy/sources/text", json={"title": "Notes", "text": "x" * 200})
    assert r.status_code == 429 and "switched off" in r.json()["detail"]
    lim = client.get("/api/me/limits").json()
    assert lim["ai"] == {"label": "AI questions", "limit": 2, "used": 2}


# ---------------------------------------------------------------- real money for other users

def test_real_money_is_off_for_members_until_the_owner_allows_it(client):
    owner_and_member(client)
    login(client, "friend@example.com")
    acct = client.post("/api/connections", json={"provider": "paper"}).json()["account"]
    with SessionLocal() as db:
        from app.models import ConnectedAccount
        from app.trading import service as T
        u = db.scalar(select(User).where(User.email == "friend@example.com"))
        a = db.get(ConnectedAccount, uuid.UUID(acct["id"]))
        items = T.live_checklist(db, u, a)
        assert items[0] == {"key": "owner_allows", "label": "The owner allows real money for your account", "ok": False}
        o = db.scalar(select(User).where(User.email == "owner@example.com"))
        assert T.real_money_allowed(db, o) and not T.real_money_allowed(db, u)
        from app.core.platform import platform
        platform(db).others_real_money = True
        db.flush()
        assert T.real_money_allowed(db, u) and all(i["key"] != "owner_allows" for i in T.live_checklist(db, u, a))
        db.rollback()


# ---------------------------------------------------------------- privacy

def test_every_private_route_needs_a_signed_in_approved_user(client):
    seen = 0
    for path, ops in app.openapi()["paths"].items():
        p = re.sub(r"\{[^}]+\}", "00000000-0000-0000-0000-000000000000", path)
        for m in ops:
            seen += 1
            r = client.request(m.upper(), p, json={})
            assert (m.upper(), path) in PUBLIC or r.status_code == 401, (m, path, r.status_code)
    assert seen > 100


def test_one_user_never_sees_another_users_data(client):
    """The member makes private things; the owner then tries every page and every id. Nothing of the member's
    may come back. Then the other way round."""
    owner_and_member(client)

    def make_things(email, marker):
        login(client, email)
        conv = client.post("/api/ai/chat", json={"message": f"{marker} my private question"}).json()["conversation"]["id"]
        src = client.post("/api/academy/sources/text", json={"title": f"{marker} notes", "text": f"{marker} " * 50}).json()["id"]
        acct = client.post("/api/connections", json={"provider": "paper"}).json()["account"]["id"]
        return {"ids": [conv, src, acct], "marker": marker}

    mine = make_things("owner@example.com", "OWNERSECRET")
    theirs = make_things("friend@example.com", "FRIENDSECRET")
    for viewer, other in (("owner@example.com", theirs), ("friend@example.com", mine)):
        login(client, viewer)
        for path, ops in app.openapi()["paths"].items():
            if "get" not in ops or ("GET", path) in PUBLIC:
                continue
            params = re.findall(r"\{[^}]+\}", path)
            tries = [path] if not params else [re.sub(r"\{[^}]+\}", i, path) for i in other["ids"]]
            for t in tries:
                r = client.get(t, params={"q": other["marker"]} if "search" in t else None)
                body = r.text
                assert other["marker"] not in body, (viewer, t)
                for i in other["ids"]:
                    assert i not in body or r.status_code >= 400, (viewer, t)
        for i in other["ids"]:  # and can't change or delete it either
            assert client.delete(f"/api/ai/conversations/{i}").status_code == 404
            assert client.delete(f"/api/academy/sources/{i}").status_code in (404, 405)
            assert client.delete(f"/api/connections/{i}").status_code == 404
