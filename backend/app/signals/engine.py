"""Signals for placing by hand.

Where they come from: the OWNER's newest Market Mind study for a market and timeframe. A signal is made only
when Market Mind's own live decision is an idea, which needs all of this (see app/mind/live.py):
- the study's verdict is "proven" on unseen data and it is less than 30 days old,
- the market type right now is clear (not unclear, abnormal or around big news),
- a strategy has proven itself for that market type, and it gives an entry on the candle that just closed.
Then the same safety checks a trade gets without an account: a real stop-loss, the stop not absurdly far,
and the target at least 1.5x the risk after costs. NO TRADE means no signal.

Each approved user gets the same signal; their own size comes from their own balance and risk limit.
The result is followed on every new candle (stop first if one candle touches both, like the Lab), so the
record of hits and misses is honest. Signals are kept for good: a finished signal can't be changed or deleted."""
from __future__ import annotations

import logging
import time as _time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import notify
from app.core.platform import owner, platform
from app.market.sources import SourceError
from app.market.universe import UNIVERSE_BY_SYMBOL
from app.mind import evidence, live, regime
from app.models import MarketCache, MindRun, Signal, SignalResponse, User, UserSettings
from app.strategy import costs as C
from app.trading import risk
from app.trading import signals as S

log = logging.getLogger("signals")
CANDLES_NEEDED = live.CANDLES_NEEDED
DRIFT_OF_RISK = 0.3  # don't enter if the price already moved 30% of the stop distance past the signal price


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _t(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def watched(db: Session, own: User) -> list[MindRun]:
    """The owner's newest finished study for every market + timeframe."""
    rows = db.scalars(select(MindRun).where(MindRun.user_id == own.id, MindRun.status == "done")
                      .order_by(MindRun.finished_at.desc())).all()
    seen, out = set(), []
    for r in rows:
        if (r.symbol, r.timeframe) not in seen:
            seen.add((r.symbol, r.timeframe))
            out.append(r)
    return out


def _cache(db: Session, key: str) -> MarketCache:
    row = db.get(MarketCache, ("signals", key))
    if row is None:
        row = MarketCache(kind="signals", key=key, payload={}, fetched_at=utcnow())
        db.add(row)
    return row


def _proof(run: MindRun, reg: str, key: str) -> dict:
    res = run.results or {}
    cell = (res.get("model") or {}).get(reg) or {}
    pick = next((c for c in cell.get("candidates", []) if c.get("key") == key), {})
    st = pick.get("stats") or {}
    a = res.get("adaptive") or {}
    return {"study_id": str(run.id), "verdict": run.verdict, "studied_at": run.finished_at.isoformat() if run.finished_at else None,
            "this_type": {k: st.get(k) for k in ("trades", "win_rate_pct", "mean_r", "profit_factor")},
            "overall": {k: a.get(k) for k in ("trades", "total_r", "mean_r", "win_rate_pct")}}


def _rr_after_costs(symbol: str, entry: float, stop: float, target: float) -> float:
    c = C.default_costs(symbol)
    cost = entry * (c["spread_pct"] + c["fee_pct"] + 2 * c["slippage_pct"]) / 100
    risk_ = abs(entry - stop) + cost
    reward = abs(target - entry) - cost
    return reward / risk_ if risk_ > 0 else 0.0


def check_levels(symbol: str, side: str, entry: float, stop: float, target: float) -> list[str]:
    """The account-free part of the risk engine. Empty list = passed."""
    problems = []
    if side == "buy" and not (stop < entry < target) or side == "sell" and not (target < entry < stop):
        problems.append("the stop-loss or target is on the wrong side of the price")
        return problems
    if abs(entry - stop) / entry * 100 > risk.MAX_STOP_DISTANCE_PCT:
        problems.append("the stop-loss is too far from the price")
    rr = _rr_after_costs(symbol, entry, stop, target)
    if rr < risk.MIN_REWARD_RISK:
        problems.append(f"the target is only {rr:.2f}x the risk after costs (needs {risk.MIN_REWARD_RISK}x)")
    return problems


def _receivers(db: Session) -> list[tuple[User, UserSettings]]:
    return list(db.execute(select(User, UserSettings).join(UserSettings, UserSettings.user_id == User.id)
                           .where(User.is_active.is_(True), User.approved_at.is_not(None))).all())


def short_name(symbol: str) -> str:
    m = UNIVERSE_BY_SYMBOL.get(symbol, {})
    if m.get("asset_class") == "forex" or symbol == "XAUUSD":
        return m.get("data_symbol") or symbol
    return m.get("name", symbol)


def _announce(db: Session, sig: Signal) -> None:
    name = short_name(sig.symbol)
    title = f"Signal: {sig.side.upper()} {name}"
    body = (f"Entry about {fmt(sig.entry)}, stop-loss {fmt(sig.stop_loss)}, take-profit {fmt(sig.take_profit)}. "
            f"Valid until {sig.take_by.strftime('%d %b %H:%M')} UTC. Open MarketMind for your size.")
    for u, st in _receivers(db):
        notify.alert(db, u.id, "signal", title, body, "/app/signals", phone=bool(st.signal_alerts), tag=f"signal-{sig.id}")


def fmt(v: float) -> str:
    return f"{v:,.5f}".rstrip("0").rstrip(".") if abs(v) < 10 else f"{v:,.2f}"


def make_signal(db: Session, run: MindRun, candles: list[dict], now: datetime) -> tuple[Signal | None, dict]:
    """Market Mind's decision on the newest closed candle. Returns the new signal (or None) and the reading."""
    own = db.get(User, run.user_id)
    res = live.assess(db, own, run.symbol, run.timeframe, candles, now)
    if res.get("decision") != "idea":
        return None, res
    rules = live.config_rules(run).get(res["pick"])
    sig = S.signal(rules["rules"], candles)
    side = sig.get("entry")
    if not side:
        return None, {**res, "decision": "no_signal"}
    from app.trading import prices
    q = prices.fresh_quote(db, run.symbol, now)
    price = q.get("price") or sig["close"]
    lv = S.levels(rules["rules"], sig, run.symbol, price)
    if not lv:
        return None, {**res, "decision": "no_trade", "decision_text": "NO TRADE: the stop-loss couldn't be worked out for this signal."}
    stop, target = round(lv[0], 8), round(lv[1], 8)
    problems = check_levels(run.symbol, side, price, stop, target)
    if problems:
        return None, {**res, "decision": "blocked", "decision_text": "Signal blocked by the safety checks: " + "; ".join(problems) + "."}
    existing = db.scalar(select(Signal).where(Signal.symbol == run.symbol, Signal.timeframe == run.timeframe, Signal.candle == res["candle"]))
    if existing:
        return existing, res
    span = S.TF_SPAN[run.timeframe]
    reading = res["reading"]
    reason = (f"The market type is \"{regime.LABELS[res['regime']].lower()}\" ({(reading.get('confidence') or 0) * 100:.0f}% sure). "
              f"For this type, the newest proven study picked {res['pick_name']}, and it gave a {side.upper()} signal on the "
              f"{run.timeframe} candle that just closed."
              + (" The market type reading is only fairly sure, so the size is half the normal risk." if res["size_factor"] < 1 else ""))
    s = Signal(symbol=run.symbol, timeframe=run.timeframe, candle=res["candle"], side=side, entry=float(price), stop_loss=stop,
               take_profit=target, size_factor=res["size_factor"], regime=res["regime"], confidence=reading.get("confidence"),
               run_id=run.id, config_key=res["pick"], strategy_name=(res["pick_name"] or "")[:120],
               max_bars=rules["rules"].get("max_bars"), reason=reason, proof=_proof(run, res["regime"], res["pick"]),
               created_at=now, take_by=_t(res["candle"]) + span + span)
    db.add(s)
    db.flush()
    _announce(db, s)
    return s, res


def _r(s: Signal, price: float) -> float:
    one_r = abs(s.entry - s.stop_loss)
    move = (price - s.entry) if s.side == "buy" else (s.entry - price)
    return round(move / one_r, 2) if one_r else 0.0


def follow(db: Session, s: Signal, candles: list[dict], now: datetime) -> str | None:
    """Moves the signal's result forward over candles that closed after it. Returns the new status, if any."""
    after = [c for c in candles if c["time"] > (s.last_checked_candle or s.candle)]
    if not after:
        return None
    rules = None
    if s.run_id and s.config_key:
        run = db.get(MindRun, s.run_id)
        rules = live.config_rules(run).get(s.config_key, {}).get("rules") if run else None
    bars_before = sum(1 for c in candles if s.candle < c["time"] <= (s.last_checked_candle or s.candle))
    status, exit_price = None, None
    for n, c in enumerate(after, start=bars_before + 1):
        hit_stop = c["low"] <= s.stop_loss if s.side == "buy" else c["high"] >= s.stop_loss
        hit_target = c["high"] >= s.take_profit if s.side == "buy" else c["low"] <= s.take_profit
        if hit_stop:  # stop first when one candle touches both, like the Lab
            status, exit_price = "stop", s.stop_loss
        elif hit_target:
            status, exit_price = "target", s.take_profit
        elif rules:
            upto = [x for x in candles if x["time"] <= c["time"]]
            sg = S.signal(rules, upto)
            if sg.get("enough") and ((s.side == "buy" and sg.get("exit_long")) or (s.side == "sell" and sg.get("exit_short"))):
                status, exit_price = "strategy_exit", c["close"]
        if not status and s.max_bars and n >= s.max_bars:
            status, exit_price = "time_limit", c["close"]
        s.last_checked_candle = c["time"]
        if status:
            break
    if status:
        s.status, s.exit_price, s.result_r, s.closed_at = status, float(exit_price), _r(s, float(exit_price)), now
        name = short_name(s.symbol)
        text = {"target": f"Take-profit reached ({s.result_r:+.2f}R).", "stop": f"Stop-loss reached ({s.result_r:+.2f}R).",
                "strategy_exit": f"The strategy says close it now, at about {fmt(s.exit_price)} ({s.result_r:+.2f}R).",
                "time_limit": f"The strategy's time limit is up: close it now, at about {fmt(s.exit_price)} ({s.result_r:+.2f}R)."}[status]
        took = set(db.scalars(select(SignalResponse.user_id).where(SignalResponse.signal_id == s.id, SignalResponse.action == "took")))
        for u, st in _receivers(db):
            urgent = u.id in took and status in ("strategy_exit", "time_limit")
            notify.alert(db, u.id, "signal_result", (f"Close your {name} trade" if urgent else f"Signal result: {name}"), text,
                         "/app/signals", phone=bool(st.signal_alerts) and u.id in took, tag=f"signal-{s.id}")
    return status


def run(db: Session, now: datetime | None = None, seconds: float = 30.0, force: bool = False) -> dict:
    """One round: follow open signals, then look for new ones. Uses free price data only when a market has a
    proven, usable study (or an open signal to follow), and only once per new candle."""
    now = now or utcnow()
    started = _time.monotonic()
    out = {"new": 0, "closed": 0, "checked": 0, "skipped": []}
    p = platform(db)
    own = owner(db)
    if own is None:
        return out
    loaded: dict[tuple[str, str], list[dict]] = {}

    def candles_for(symbol: str, tf: str) -> list[dict] | None:
        if (symbol, tf) not in loaded:
            try:
                loaded[(symbol, tf)] = S.recent_candles(db, symbol, tf, CANDLES_NEEDED, now)
            except SourceError as e:
                out["skipped"].append(f"{symbol} {tf}: {e}")
                return None
        return loaded[(symbol, tf)]

    for s in db.scalars(select(Signal).where(Signal.status == "open").order_by(Signal.created_at)).all():
        if _time.monotonic() - started > seconds:
            out["skipped"].append("time")
            break
        last = _t(s.last_checked_candle or s.candle)
        if not force and now < last + S.TF_SPAN[s.timeframe] * 2 + S.SETTLE:
            continue
        cs = candles_for(s.symbol, s.timeframe)
        if cs and follow(db, s, cs, now):
            out["closed"] += 1
        db.commit()

    if not p.signals_on:
        return out
    for r in watched(db, own):
        if _time.monotonic() - started > seconds:
            out["skipped"].append("time")
            break
        if r.timeframe not in S.TF_SPAN or r.symbol not in UNIVERSE_BY_SYMBOL:
            continue
        key = f"{r.symbol}:{r.timeframe}"
        cache = _cache(db, key)
        ok, why = live.usable(r, now)
        if not ok:  # no price data is spent on a market without a proven study
            cache.payload, cache.fetched_at = {"decision": "no_trade", "text": "NO TRADE: " + why, "at": now.isoformat(),
                                               "study_id": str(r.id)}, now
            db.commit()
            continue
        last = cache.payload.get("candle")
        if not force and last and now < _t(last) + S.TF_SPAN[r.timeframe] * 2 + S.SETTLE:
            continue
        cs = candles_for(r.symbol, r.timeframe)
        if not cs:
            continue
        if cs[-1]["time"] == last:
            continue
        out["checked"] += 1
        try:
            sig, res = make_signal(db, r, cs, now)
        except Exception:
            db.rollback()
            log.exception("signal check failed")
            out["skipped"].append(f"{r.symbol} {r.timeframe}: error")
            continue
        cache = _cache(db, key)
        cache.payload = {"decision": res.get("decision"), "text": res.get("decision_text"), "candle": cs[-1]["time"],
                         "at": now.isoformat(), "study_id": str(r.id), "signal_id": str(sig.id) if sig else None,
                         "regime": res.get("regime")}
        cache.fetched_at = now
        if sig and sig.created_at == now:
            out["new"] += 1
        db.commit()
    return out


def markets_view(db: Session, now: datetime | None = None) -> list[dict]:
    """What Market Mind says right now for each market the signals watch (no private data)."""
    now = now or utcnow()
    own = owner(db)
    if own is None:
        return []
    out = []
    for r in watched(db, own):
        ok, why = live.usable(r, now)
        c = db.get(MarketCache, ("signals", f"{r.symbol}:{r.timeframe}"))
        pl = (c.payload if c else {}) or {}
        out.append({"symbol": r.symbol, "market": UNIVERSE_BY_SYMBOL.get(r.symbol, {}).get("name", r.symbol), "timeframe": r.timeframe,
                    "proven": ok, "verdict": r.verdict, "verdict_text": evidence.VERDICTS.get(r.verdict or ""),
                    "studied_at": r.finished_at.isoformat() if r.finished_at else None,
                    "now": pl.get("text") if pl.get("study_id") == str(r.id) else ("NO TRADE: " + why if not ok else "Waiting for the next candle."),
                    "checked_at": pl.get("at")})
    out.sort(key=lambda m: (not m["proven"], m["market"], m["timeframe"]))
    return out


def take_window_left(s: Signal, now: datetime) -> bool:
    return s.status == "open" and s.take_by > now
