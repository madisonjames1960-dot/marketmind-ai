def test_default_settings_are_safe(logged_in):
    s = logged_in.get("/api/settings").json()
    assert s["operating_mode"] == "research"
    assert s["risk_per_trade_pct"] == 0.25
    assert s["daily_loss_limit_pct"] == 1.0
    assert s["weekly_loss_limit_pct"] == 2.0
    assert s["monthly_review_pct"] == 5.0
    assert s["max_positions"] == 2
    assert s["leverage_enabled"] is False
    assert s["timezone"] == "Africa/Lagos"
    assert s["answer_style"] == "simple"


def test_update_settings(logged_in):
    r = logged_in.patch("/api/settings", json={"timezone": "Europe/London", "base_currency": "NGN", "answer_style": "detailed", "full_name": "A. Ilyas"})
    assert r.status_code == 200
    s = r.json()
    assert s["timezone"] == "Europe/London" and s["base_currency"] == "NGN" and s["answer_style"] == "detailed" and s["full_name"] == "A. Ilyas"


def test_bad_timezone_rejected(logged_in):
    assert logged_in.patch("/api/settings", json={"timezone": "Mars/Base"}).status_code == 422


def test_trading_modes(logged_in):
    # Phase 7: paper and approval modes are open; Fully Autonomous needs 5 finished practice trades first.
    assert logged_in.get("/api/settings").json()["operating_mode"] == "research"
    for mode in ("paper", "approval"):
        assert logged_in.patch("/api/settings", json={"operating_mode": mode}).status_code == 200
    r = logged_in.patch("/api/settings", json={"operating_mode": "autonomous"})
    assert r.status_code == 403 and "practice" in r.json()["detail"].lower() or "finished" in r.json()["detail"]
    assert logged_in.get("/api/settings").json()["operating_mode"] == "approval"


def test_settings_need_login(client):
    assert client.get("/api/settings").status_code == 401


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["database"] == "ok"


def test_dashboard_shows_honest_empty_values(logged_in):
    d = logged_in.get("/api/dashboard").json()
    assert d["accounts"]["connected"] == 0 and d["accounts"]["equity"] is None
    assert d["operating_mode"]["key"] == "research"
    assert d["system"]["ai_connected"] is False
    assert any(m["key"] == "analyst" for m in d["modules"])
    assert d["recent_activity"][0]["action"] == "user.registered"


def test_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
