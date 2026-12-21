"""Dec 21: signals for placing by hand (only from the owner's proven Market Mind study), sizes, answers,
results, alerts, and the chat's "I want to trade today" (prepares a trade; only the user's tap places it)."""
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.ai.tools import ToolContext, run_tool
from app.core import notify
from app.core.db import SessionLocal, engine as db_engine
from app.models import Notification, PushSubscription, Signal, SignalResponse, TradeProposal, User
from app.signals import engine
from app.trading import signals as S
from tests.conftest import register
from tests.test_mind import NOW, fake_reading, fake_study, market, me, paper, walk  # noqa: F401 (market is a fixture)

PASSWORD = "StrongPass123"


@pytest.fixture(autouse=True)
def clean():
    yield
    with db_engine.begin() as c:
        c.execute(text("TRUNCATE connected_accounts, market_cache, backtest_runs, price_history, signals, push_subscriptions CASCADE"))


@pytest.fixture
def prices_feed(monkeypatch):
    """Candles the engine sees; the last one closed exactly at NOW. Tests add more. Counts each download."""
    feed = {"candles": walk(31, 420, end=NOW), "calls": 0, "entry": "buy"}

    def recent(db, symbol, tf, need, now=None):
        feed["calls"] += 1
        return list(feed["candles"])
    monkeypatch.setattr(S, "recent_candles", recent)
    real = S.signal

    def sig(rules, cs):
        out = real(rules, cs)
        if cs and cs[-1]["time"] == feed["candles"][419]["time"]:
            out["entry"] = feed["entry"]  # the strategy fires on the candle that closed at NOW
        return out
    monkeypatch.setattr(S, "signal", sig)
    return feed


@pytest.fixture
def pushes(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "push_ready", lambda: True)
    monkeypatch.setattr(notify, "_sender", lambda sub, payload: sent.append((str(sub.user_id), payload)) or 201)
    return sent


def people(client):
    """Owner (ilias@) signed up first; friend@ approved; waiting@ not approved. Client ends signed in as the owner."""
    register(client)
    register(client, email="friend@example.com", password=PASSWORD, name="Ade Friend")
    client.cookies.clear()
    client.post("/api/auth/register", json={"full_name": "Wait Er", "email": "waiting@example.com", "password": PASSWORD})
    client.post("/api/auth/login", json={"email": "ilias@example.com", "password": PASSWORD})


def as_user(client, email):
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200


def run(now=NOW + timedelta(minutes=3), force=False):
    with SessionLocal() as db:
        return engine.run(db, now, force=force)


def test_no_proven_study_means_no_signal_and_no_price_data_spent(client, market, prices_feed, monkeypatch):
    people(client)
    fake_study(verdict="not_better")
    fake_reading(monkeypatch)
    out = run()
    assert out["new"] == 0 and prices_feed["calls"] == 0
    r = client.get("/api/signals").json()
    assert r["current"] == [] and r["markets"][0]["proven"] is False and r["markets"][0]["now"].startswith("NO TRADE")


def test_proven_study_makes_one_signal_for_every_approved_user(client, market, prices_feed, monkeypatch, pushes):
    people(client)
    fake_study()
    fake_reading(monkeypatch, conf=0.8)
    with SessionLocal() as db:
        friend = db.scalar(select(User).where(User.email == "friend@example.com"))
        db.add(PushSubscription(user_id=friend.id, endpoint="https://push.example.com/abc", p256dh="k" * 20, auth="a" * 10))
        db.commit()
    assert run()["new"] == 1
    assert run(NOW + timedelta(minutes=10))["new"] == 0  # same candle: nothing new, no new download
    with SessionLocal() as db:
        s = db.scalar(select(Signal))
        assert s.side == "buy" and s.entry == 1.1 and s.stop_loss < 1.1 < s.take_profit
        assert s.take_by == NOW + timedelta(hours=4) and s.proof["this_type"]["trades"] == 40
        assert engine.check_levels("EURUSD", "buy", s.entry, s.stop_loss, s.take_profit) == []
        kinds = {u.email: [n.kind for n in db.scalars(select(Notification).where(Notification.user_id == u.id))]
                 for u in db.scalars(select(User))}
        assert "signal" in kinds["ilias@example.com"] and "signal" in kinds["friend@example.com"]
        assert "signal" not in kinds["waiting@example.com"]  # not approved yet
        # a signal's prices can never be changed
        s.stop_loss = 1.0
        with pytest.raises(DBAPIError):
            db.flush()
        db.rollback()
    assert len(pushes) == 1 and '"Signal: BUY EUR/USD"' in pushes[0][1]


def test_signals_switched_off_and_a_members_own_study_makes_none(client, market, prices_feed, monkeypatch):
    people(client)
    fake_reading(monkeypatch)
    as_user(client, "friend@example.com")
    with SessionLocal() as db:  # a proven study that belongs to the member, not the owner
        from app.models import MindRun
        fake_study()
        r = db.scalar(select(MindRun))
        r.user_id = db.scalar(select(User.id).where(User.email == "friend@example.com"))
        db.commit()
    assert run()["new"] == 0
    with SessionLocal() as db:
        db.execute(text("UPDATE mind_runs SET user_id = (SELECT id FROM users WHERE email='ilias@example.com')"))
        from app.core.platform import platform
        platform(db).signals_on = False
        db.commit()
    assert run()["new"] == 0


def test_sizes_answers_and_the_window_to_take_it(client, market, prices_feed, monkeypatch):
    people(client)
    fake_study()
    fake_reading(monkeypatch)
    run()
    as_user(client, "friend@example.com")
    sig = client.get("/api/signals").json()["current"][0]
    assert sig["my_size"]["ready"] is False and "balance" in sig["my_size"]["text"]
    assert client.patch("/api/signals/settings", json={"balance": 300, "alerts": True}).status_code == 200
    small = client.get("/api/signals").json()["current"][0]["my_size"]
    assert small["ready"] is False and small["too_small"] and "0.01 lot" in small["text"]  # $0.75 risk can't buy 0.01 lot
    client.patch("/api/signals/settings", json={"balance": 50_000, "alerts": False})
    size = client.get("/api/signals").json()["current"][0]["my_size"]
    dist = sig["entry"] - sig["stop_loss"]
    assert size["ready"] and size["lots"] == pytest.approx(int(125 / (dist * 100_000) * 100) / 100, abs=0.01)
    assert size["risk_usd"] <= 125.0
    r = client.post(f"/api/signals/{sig['id']}/answer", json={"action": "took"}).json()
    assert r["my_answer"] == "took" and r["my_size"]["lots"] == size["lots"]
    # the owner's settings and answers are separate
    as_user(client, "ilias@example.com")
    mine = client.get("/api/signals").json()
    assert mine["balance"] is None and mine["current"][0]["my_answer"] is None
    # after the window, taking it is refused
    with SessionLocal() as db:
        db.execute(text("ALTER TABLE signals DISABLE TRIGGER signals_keep_record"))
        db.execute(text("UPDATE signals SET take_by = now() - interval '1 minute'"))
        db.execute(text("ALTER TABLE signals ENABLE TRIGGER signals_keep_record"))
        db.commit()
    assert client.post(f"/api/signals/{sig['id']}/answer", json={"action": "took"}).status_code == 409
    assert client.post(f"/api/signals/{sig['id']}/answer", json={"action": "skipped"}).status_code == 200


def test_results_are_followed_and_kept(client, market, prices_feed, monkeypatch, pushes):
    people(client)
    fake_study()
    fake_reading(monkeypatch)
    run()
    as_user(client, "friend@example.com")
    sid = client.get("/api/signals").json()["current"][0]["id"]
    client.post(f"/api/signals/{sid}/answer", json={"action": "took"})
    with SessionLocal() as db:
        s = db.get(Signal, __import__("uuid").UUID(sid))
        stop, entry = s.stop_loss, s.entry
    last = prices_feed["candles"][-1]
    t = (engine._t(last["time"]) + timedelta(hours=4)).strftime("%Y-%m-%dT%H:%M:%SZ")
    prices_feed["candles"].append({"time": t, "open": entry, "high": entry * 1.0005, "low": stop * 0.999, "close": stop})
    run(NOW + timedelta(hours=8, minutes=3))
    with SessionLocal() as db:
        s = db.get(Signal, __import__("uuid").UUID(sid))
        assert s.status == "stop" and s.result_r == -1.0 and s.exit_price == stop
        s.status = "target"  # a finished signal can't be rewritten
        with pytest.raises(DBAPIError):
            db.flush()
        db.rollback()
        with pytest.raises(DBAPIError):
            db.execute(text("DELETE FROM signals"))
        db.rollback()
    r = client.get("/api/signals").json()
    assert r["record"] == {"signals": 1, "finished": 1, "open": 0, "wins": 0, "losses": 1, "hit_rate_pct": 0.0, "total_r": -1.0, "avg_r": -1.0}
    assert r["my_record"]["losses"] == 1 and r["recent"][0]["status_text"] == "Stop-loss hit"


def test_chat_prepares_a_trade_and_only_the_users_tap_places_it(client, market, prices_feed, monkeypatch):
    people(client)
    as_user(client, "friend@example.com")
    acct = paper(client)
    client.patch("/api/settings", json={"operating_mode": "approval"})
    fake_reading(monkeypatch)
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.email == "friend@example.com"))
        r = run_tool(ToolContext(db=db, user=u), "find_trade_now", {})
        assert r["trade_found"] is False and r["decision"] == "NO TRADE"
    with SessionLocal() as db:  # the owner's proven study
        from app.models import MindRun
        fake_study()
        db.execute(text("UPDATE mind_runs SET user_id = (SELECT id FROM users WHERE email='ilias@example.com')"))
        db.commit()
    from app.trading import service as T
    monkeypatch.setattr(engine, "utcnow", lambda: NOW + timedelta(minutes=3))
    monkeypatch.setattr(T, "utcnow", lambda: NOW + timedelta(minutes=3))
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.email == "friend@example.com"))
        engine.run(db, NOW + timedelta(minutes=3))
        sig = db.scalar(select(Signal))
        # the window is open at NOW + 3 minutes; the tool checks against the real clock, so give the signal room
        db.execute(text("ALTER TABLE signals DISABLE TRIGGER signals_keep_record"))
        db.execute(text("UPDATE signals SET take_by = now() + interval '1 hour'"))
        db.execute(text("ALTER TABLE signals ENABLE TRIGGER signals_keep_record"))
        db.commit()
        r = run_tool(ToolContext(db=db, user=u), "find_trade_now", {})
        assert r["trade_found"] and r["idea_status"] == "waiting_for_user_approval", r
        assert r["stop_loss"] == sig.stop_loss and r["take_profit"] == sig.take_profit and r["account"] == "Practice"
        p = db.scalar(select(TradeProposal))
        assert p.signal_id == sig.id and p.source == "mind" and p.status == "waiting" and p.decided_by is None
        pid = str(p.id)
        # asking again doesn't make a second idea
        run_tool(ToolContext(db=db, user=u), "find_trade_now", {})
        assert db.scalar(select(func.count()).select_from(TradeProposal)) == 1
    from app.ai.providers import _summarise_call
    assert _summarise_call("find_trade_now", {}, {"proposal_id": pid})["proposal_id"] == pid
    r = client.post(f"/api/trading/proposals/{pid}/approve").json()
    assert r["position"]["status"] == "open" and r["proposal"]["decided_by"] == "you"
    with SessionLocal() as db:
        resp = db.scalar(select(SignalResponse))
        assert resp.action == "took" and resp.user_id == db.scalar(select(User.id).where(User.email == "friend@example.com"))
    assert acct


def test_a_real_push_is_encrypted_and_signed(client, monkeypatch):
    """Runs the real Web Push code (no fake sender) against a small local server."""
    import base64
    import os
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    from app.core import vapid
    from app.core.config import get_settings
    got = {}

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            got["auth"] = self.headers.get("Authorization", "")
            got["encoding"] = self.headers.get("Content-Encoding", "")
            got["body"] = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(201)
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.handle_request, daemon=True).start()
    pub, priv = vapid.generate()
    s = get_settings()
    monkeypatch.setattr(s, "vapid_public_key", pub)
    monkeypatch.setattr(s, "vapid_private_key", priv)
    browser = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()  # noqa: E731
    sub = PushSubscription(endpoint=f"http://127.0.0.1:{srv.server_port}/push/x", p256dh=b64(browser), auth=b64(os.urandom(16)))
    assert notify.push_ready() and notify._send(sub, '{"title":"Signal: BUY EUR/USD"}') == 201
    assert got["auth"].startswith("vapid t=") and got["encoding"] == "aes128gcm" and b"EUR/USD" not in got["body"]


def test_waiting_or_blocked_accounts_get_no_new_ideas_from_the_tick(client, market, monkeypatch):
    """An account that isn't approved (or was blocked) keeps its open trades looked after but gets no new ideas."""
    from app.trading import tick
    from tests.test_mind import fake_signal, switch_on
    register(client)
    acct = paper(client)
    client.patch("/api/settings", json={"operating_mode": "approval"})
    fake_study()
    fake_reading(monkeypatch)
    fake_signal(monkeypatch)
    switch_on(client, acct)
    with SessionLocal() as db:
        db.execute(text("UPDATE users SET approved_at = NULL"))
        db.commit()
        assert tick.run(db, None, now=NOW)["mind"] == 0
        db.execute(text("UPDATE users SET approved_at = now()"))
        db.commit()
        assert tick.run(db, None, now=NOW)["mind"] == 1
