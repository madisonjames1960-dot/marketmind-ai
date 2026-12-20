"""Phase 7: the risk engine on its own (plain code, no database, no internet)."""
from dataclasses import replace

from app.trading.risk import RiskInput, check


def base(**kw) -> RiskInput:
    i = RiskInput(symbol="EURUSD", asset_class="forex", side="buy", entry=1.1000, stop=1.0950, target=1.1100,
                  risk_pct=0.25, round_trip_cost_pct=0.02, provider="paper", money="paper", access_mode="paper",
                  live_unlocked=False, account_connected=True, account_data_fresh=True, currency="USD", equity=10_000,
                  mode="paper", quote_age_minutes=1, min_units=1000)
    return replace(i, **kw)


def failed(r) -> set[str]:
    return {c["key"] for c in r["checks"] if not c["ok"]}


def test_good_paper_trade_passes_and_is_sized_from_risk():
    r = check(base())
    assert r["passed"], r["failed"]
    # 0.25% of 10,000 = 25 USD; per unit loss = 0.005 + cost 0.00022 → about 4,788 units
    assert r["size"]["risk_amount"] == 25.0
    assert 4700 < r["size"]["units"] < 4800
    assert r["engine"].startswith("risk-engine")


def test_research_mode_blocks_everything():
    assert "mode" in failed(check(base(mode="research")))


def test_paper_mode_blocks_demo_and_real_accounts():
    r = check(base(mode="paper", money="demo", provider="mt5", access_mode="demo_trading"))
    assert "mode" in failed(r)


def test_emergency_stop_blocks():
    assert "emergency_stop" in failed(check(base(emergency_stop=True)))


def test_stop_on_wrong_side_blocks():
    assert "stop_side" in failed(check(base(stop=1.1050)))
    assert "stop_side" in failed(check(base(side="sell")))  # sell with stop below price


def test_target_must_be_one_and_a_half_times_risk_after_costs():
    r = check(base(target=1.1060))  # reward 0.006 vs risk 0.005 → 1.2×
    assert "reward_risk" in failed(r)


def test_far_stop_blocked():
    assert "stop_distance" in failed(check(base(stop=0.80, target=1.80)))


def test_stop_inside_costs_blocked():
    r = check(base(entry=100, stop=99.95, target=101, round_trip_cost_pct=0.9, asset_class="crypto", symbol="BTC-USD"))
    assert "stop_distance" in failed(r)


def test_old_price_and_closed_market_block():
    assert "price_fresh" in failed(check(base(quote_age_minutes=45)))
    assert "price_fresh" in failed(check(base(quote_age_minutes=None, quote_problem="No price.")))
    assert "market_open" in failed(check(base(market_open=False)))
    # crypto needs a fresher price
    assert "price_fresh" in failed(check(base(asset_class="crypto", quote_age_minutes=8)))


def test_position_limits_and_duplicates():
    assert "max_positions" in failed(check(base(open_positions=2, max_positions=2)))
    assert "one_per_market" in failed(check(base(same_market_open=True)))
    assert "duplicate" in failed(check(base(duplicate_waiting=True)))


def test_news_blocks():
    assert "news" in failed(check(base(events_soon=["USD inflation at 13:30 UTC"])))


def test_daily_limit_reached_blocks_and_partial_room_shrinks_size():
    r = check(base(day_pl=-100.0))  # 1% of 10,100 start = 101 → only 1 left
    assert r["passed"] is False or r["size"]["risk_amount"] <= 1.0
    r = check(base(day_pl=-120.0))
    assert "daily_loss" in failed(r)
    r = check(base(day_pl=-90.0, min_units=0))
    assert r["passed"] and r["size"]["risk_amount"] < 25 and any("today" in n for n in r["notes"])


def test_weekly_limit_blocks():
    assert "weekly_loss" in failed(check(base(week_pl=-250.0)))


def test_risk_never_above_user_limit():
    r = check(base(risk_pct=3.0))
    assert r["size"]["risk_amount"] == 25.0
    assert any("lowered" in n for n in r["notes"])


def test_no_leverage_caps_size_to_account():
    # very tight stop would need a huge position: it's capped at the account's size
    r = check(base(entry=100.0, stop=99.0, target=103.0, round_trip_cost_pct=0.05, asset_class="stock", symbol="AAPL",
                   equity=1000, risk_pct=0.25, min_units=0, min_money=1))
    assert r["passed"], r["failed"]
    assert r["size"]["notional"] <= 1000


def test_too_small_blocks():
    # $300 account at 0.25% = $0.75 risk on a 50-pip stop: far below 1,000 units
    r = check(base(equity=300))
    assert "size" in failed(r)
    assert "Too small" in next(c["detail"] for c in r["checks"] if c["key"] == "size")


def test_mt5_lots_check_uses_minimum_trade():
    r = check(base(provider="mt5", money="demo", access_mode="demo_trading", mode="approval", sizing="lots", equity=300))
    assert "size" in failed(r)
    r = check(base(provider="mt5", money="demo", access_mode="demo_trading", mode="approval", sizing="lots", equity=50_000))
    assert r["passed"], r["failed"]
    assert r["size"]["units"] is None and r["size"]["risk_amount"] == 125.0


def test_real_money_needs_unlock_watcher_and_caps():
    real = base(provider="binance", money="real", access_mode="live_trading", live_unlocked=True, mode="approval",
                asset_class="crypto", symbol="BTC-USD", entry=50_000, stop=49_000, target=53_000, round_trip_cost_pct=0.25,
                currency="USDT", equity=300, min_units=0, min_money=5, risk_pct=0.25, watcher_needed=True, watcher_online=True)
    r = check(real)
    assert r["passed"], r["failed"]
    assert r["size"]["risk_amount"] <= 2.0
    assert "account" in failed(check(replace(real, live_unlocked=False)))
    assert "account" in failed(check(replace(real, access_mode="read_only")))
    assert "watcher" in failed(check(replace(real, watcher_online=False)))
    assert "real_caps" in failed(check(replace(real, real_day_pl_usd=-5.0)))
    assert "real_caps" in failed(check(replace(real, currency="EUR")))
    big = check(replace(real, equity=100_000))
    assert big["size"]["risk_amount"] == 2.0 and any("real-money cap" in n for n in big["notes"])


def test_demo_needs_trading_switched_on():
    r = check(base(provider="okx", money="demo", access_mode="read_only", mode="approval"))
    assert "account" in failed(r)


def test_market_not_allowed_blocks():
    assert "market" in failed(check(base(market_allowed=False, market_reason="Crypto only.")))


def test_same_input_same_answer():
    assert check(base()) == check(base())
