"""Tested strategies that the user switched on: check the latest closed candle for an entry signal and
turn it into a trade idea. Ideas still go through the risk engine and (unless Fully Autonomous on a
paper/demo account) wait for the user's approval."""
from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import BacktestRun, ConnectedAccount, StrategyActivation, StrategySpec, User
from app.risk import markets
from app.strategy import costs, data, engine as E, indicators
from app.strategy.service import latest_lab, latest_rules
from app.trading import journal
from app.trading.service import TradingError, propose, settings_of, utcnow

CHECK_EVERY = {"1h": timedelta(minutes=15), "4h": timedelta(minutes=30), "1day": timedelta(hours=2)}
DEFAULT_TARGET_R = 2.0


def can_activate(db: Session, spec: StrategySpec, acct: ConnectedAccount) -> tuple[bool, str, BacktestRun | None]:
    lab = latest_lab(db, spec)
    if not lab:
        return False, "Test it in the Strategy Lab first.", None
    if lab["stale"]:
        return False, "The rules changed after the last test. Test again first.", None
    ok_verdicts = ("passed", "mixed") if acct.provider == "paper" else ("passed",)
    if lab["verdict"] not in ok_verdicts:
        return False, ("Only strategies that PASSED the Lab can trade on demo or real accounts."
                       if acct.provider != "paper" else "Only Passed or Mixed strategies can paper-trade."), None
    run = db.get(BacktestRun, uuid.UUID(lab["run_id"]))
    if run.timeframe not in CHECK_EVERY or run.data_symbol.startswith("csv:"):
        return False, "This test used your own price file or a timeframe that can't run live. Test it on live market prices first.", None
    ok, note = markets.allowed(run.symbol, acct.provider, acct.environment)
    if not ok:
        return False, note, None
    return True, "Ready.", run


def activate(db: Session, user: User, spec_id, account_id, risk_pct: float | None) -> StrategyActivation:
    spec = db.scalar(select(StrategySpec).where(StrategySpec.id == spec_id, StrategySpec.user_id == user.id))
    acct = db.scalar(select(ConnectedAccount).where(ConnectedAccount.id == account_id, ConnectedAccount.user_id == user.id))
    if not spec or not acct:
        raise TradingError("Not found.", 404)
    ok, note, run = can_activate(db, spec, acct)
    if not ok:
        raise TradingError(note)
    st = settings_of(db, user.id)
    risk = min(float(risk_pct or st.risk_per_trade_pct), st.risk_per_trade_pct)
    act = db.scalar(select(StrategyActivation).where(StrategyActivation.spec_id == spec.id, StrategyActivation.account_id == acct.id,
                                                     StrategyActivation.symbol == run.symbol, StrategyActivation.timeframe == run.timeframe))
    if act:
        act.enabled, act.risk_pct = True, risk
    else:
        act = StrategyActivation(user_id=user.id, spec_id=spec.id, account_id=acct.id, symbol=run.symbol, timeframe=run.timeframe,
                                 risk_pct=risk)
        db.add(act)
    journal.write(db, user.id, "strategy_on", f"Strategy '{spec.name}' switched on for {run.symbol} ({run.timeframe}) on {acct.label}, "
                  f"risk {risk:g}% per trade.", acct.id)
    return act


def scan(db: Session, user: User, force: bool = False) -> list[dict]:
    st = settings_of(db, user.id)
    out = []
    for act in db.scalars(select(StrategyActivation).where(StrategyActivation.user_id == user.id, StrategyActivation.enabled.is_(True))).all():
        if not force and act.last_checked_at and utcnow() - act.last_checked_at < CHECK_EVERY.get(act.timeframe, timedelta(hours=1)):
            continue
        act.last_checked_at = utcnow()
        spec, acct = db.get(StrategySpec, act.spec_id), db.get(ConnectedAccount, act.account_id)
        ok, note, _ = can_activate(db, spec, acct)
        if not ok:
            act.enabled = False
            journal.write(db, user.id, "strategy_off", f"Strategy '{spec.name}' switched off: {note}", acct.id)
            out.append({"strategy": spec.name, "result": "switched off", "note": note})
            continue
        rl = latest_rules(db, spec.id)
        if not rl or not rl.rules or not rl.confirmed_at:
            continue
        try:
            for _ in range(4):
                r = data.fetch_step(db, act.symbol, act.timeframe, {})
                if r.get("done"):
                    break
        except Exception as e:  # no data right now: try again next time
            out.append({"strategy": spec.name, "result": "no data", "note": str(e)[:120]})
            continue
        candles = data.closed_only(data.load(db, act.symbol, act.timeframe)[-800:], act.timeframe)
        if len(candles) < 50:
            continue
        sig = E.latest_signal(indicators.Book(candles), rl.rules, costs.pip_size(act.symbol))
        if not sig or sig["time"] == act.last_signal_time:
            out.append({"strategy": spec.name, "result": "no new signal"})
            continue
        act.last_signal_time = sig["time"]
        dist = sig["stop_distance"]
        target = sig["target"] if sig["target"] is not None else sig["price"] + (dist * DEFAULT_TARGET_R) * (1 if sig["side"] == "buy" else -1)
        try:
            prop = propose(db, user, acct.id, act.symbol, sig["side"], sig["stop"], target, act.risk_pct, "strategy",
                           reason=f"Strategy '{spec.name}' signal on the {act.timeframe} candle closed at {sig['time']}.",
                           strategy_spec_id=spec.id, automatic=st.operating_mode == "autonomous",
                           idempotency_key=f"sig-{act.id}-{sig['time']}")
            out.append({"strategy": spec.name, "result": prop.status, "proposal_id": str(prop.id)})
        except TradingError as e:
            out.append({"strategy": spec.name, "result": "not made", "note": e.message})
    return out
