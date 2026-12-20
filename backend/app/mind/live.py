"""Market Mind, live: on every closed candle it re-reads the market type, looks up the newest study's choice for
that type and decides: a trade idea from the chosen strategy, or NO TRADE with the reason.

Safety:
- Ideas come only from a study whose verdict is "proven", at most MAX_AGE old. Otherwise: NO TRADE.
- Abnormal/news-driven or unclear readings → NO TRADE. A reading that is only fairly sure → half the normal risk.
- Every idea goes through the same risk engine and approval as any other idea. Market Mind can only ask for
  LESS risk than your limit, never more, and it can't change any limit, the mode, or the emergency stop.
- An open trade keeps its stop-loss and target. If the market type changes, Market Mind says so and stops new
  trades from that strategy; it does not close trades early on a hunch (that was never tested).
- Every candle's decision is saved and can't be edited."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.market.universe import UNIVERSE_BY_SYMBOL
from app.market.sources import SourceError
from app.mind import choose, evidence, regime
from app.models import ConnectedAccount, MarketCache, MindActivation, MindDecision, MindRun, TradePosition, TradeProposal, User
from app.strategy import indicators
from app.trading import journal, markets, signals
from app.trading import service as T

MAX_AGE = timedelta(days=30)
NEWS_BEFORE = timedelta(hours=4)
NEWS_AFTER = timedelta(hours=1)
CANDLES_NEEDED = 420
MAX_ACTIVE = 6


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def latest_run(db: Session, user_id, symbol: str, tf: str) -> MindRun | None:
    return db.scalar(select(MindRun).where(MindRun.user_id == user_id, MindRun.symbol == symbol, MindRun.timeframe == tf,
                                           MindRun.status == "done").order_by(MindRun.finished_at.desc()).limit(1))


def usable(run: MindRun | None, now: datetime | None = None) -> tuple[bool, str]:
    now = now or utcnow()
    if run is None:
        return False, "No study has been run for this market and timeframe yet."
    if run.verdict != "proven" or not run.live_allowed:
        return False, "The newest study did not prove an edge: " + evidence.VERDICTS.get(run.verdict or "", "no verdict").rstrip(".") + "."
    if run.finished_at and now - run.finished_at > MAX_AGE:
        return False, f"The newest study is more than {MAX_AGE.days} days old. Update it first."
    return True, "The newest study is proven on unseen data."


def config_rules(run: MindRun) -> dict[str, dict]:
    lib = evidence.library_for(run.symbol, run.settings["library"])
    return {c["key"]: {**c, "strategy_name": s["name"], "family": s["family"]} for s in lib for c in s["configs"]}


def news_now(db: Session, symbol: str, now: datetime) -> list[str]:
    m = UNIVERSE_BY_SYMBOL[symbol]
    if m["asset_class"] == "crypto":
        return []
    try:
        from app.intelligence.calendar import events_for, get_events
        evs = events_for(m, get_events(db)["events"], now - NEWS_AFTER, days=1)
    except Exception:
        return []
    out = []
    for e in evs:
        t = datetime.fromisoformat(e["time"])
        if now - NEWS_AFTER <= t <= now + NEWS_BEFORE:
            out.append(f"{e['currency']} {e.get('title') or e.get('event') or 'event'} at {t.strftime('%H:%M')} UTC")
    return out


def assess(db: Session, user: User, symbol: str, tf: str, candles: list[dict], now: datetime | None = None) -> dict:
    """The full reading for the newest closed candle: market type, the study's choice and the decision."""
    now = now or utcnow()
    book = indicators.Book(candles)
    i = len(book) - 1
    reading = regime.Detector(book).at(i, detail=True) if i >= 0 else {"regime": None}
    out = {"symbol": symbol, "market": UNIVERSE_BY_SYMBOL[symbol]["name"], "timeframe": tf,
           "candle": book.time[i] if i >= 0 else None, "close": book.close[i] if i >= 0 else None,
           "reading": reading, "news": news_now(db, symbol, now)}
    run = latest_run(db, user.id, symbol, tf)
    ok, why = usable(run, now)
    out["study"] = None if run is None else {"id": str(run.id), "verdict": run.verdict, "verdict_text": evidence.VERDICTS.get(run.verdict or ""),
                                              "finished_at": run.finished_at.isoformat() if run.finished_at else None,
                                              "usable": ok, "why": why}
    reg = reading.get("regime")
    conf = reading.get("confidence") or 0.0
    if reg and out["news"]:
        reading["news_override"] = True
        reg = "abnormal"
        reading["label_live"] = regime.LABELS["abnormal"]
        reading["reason_live"] = "Big news is due or just happened: " + "; ".join(out["news"][:3]) + "."
    out["regime"] = reg
    cell = ((run.results or {}).get("model") or {}).get(reg or "", {}) if run else {}
    out["candidates"] = [{"key": c["key"], "name": c.get("name", c["key"]), "ok": c["ok"],
                          "suitability": choose.suitability(c["stats"]) if c.get("stats") else c["suitability"],
                          "reasons": c["reasons"], "trades": c["stats"].get("trades", 0), "mean_r": c["stats"].get("mean_r"),
                          "profit_factor": c["stats"].get("profit_factor")} for c in cell.get("candidates", [])]
    out["candidates"].sort(key=lambda c: (c["ok"], c["suitability"]), reverse=True)
    pick = cell.get("pick")
    out["pick"] = pick
    out["pick_name"] = next((c["name"] for c in out["candidates"] if c["key"] == pick), None)
    factor = choose.size_factor(conf)
    out["size_factor"] = factor

    def decide(code: str, text: str) -> dict:
        out["decision"], out["decision_text"] = code, text
        return out

    if reg is None:
        return decide("no_trade", "NO TRADE: not enough recent candles to read the market.")
    if reg == "abnormal":
        return decide("no_trade", "NO TRADE: the market is abnormal or news-driven. " + (reading.get("reason_live") or reading.get("reason", "")))
    if reg == regime.UNCLEAR or factor == 0:
        return decide("no_trade", "NO TRADE: the market type is unclear, so no strategy can be matched to it with confidence.")
    if run is None:
        return decide("no_trade", "NO TRADE: " + why)
    if not pick:
        return decide("no_trade", f"NO TRADE: no strategy has a proven edge when the market is \"{regime.LABELS[reg].lower()}\" here.")
    rules = config_rules(run).get(pick)
    if not rules:
        return decide("no_trade", "NO TRADE: the chosen strategy is no longer in the study's library.")
    sig = signals.signal(rules["rules"], candles)
    out["signal"] = sig.get("entry") if sig.get("enough") else None
    if not ok:
        return decide("no_trade", f"NO TRADE: {why} (It would have used {out['pick_name']}"
                      + (f", which gives a {out['signal'].upper()} signal now" if out.get("signal") else "") + ".)")
    if not sig.get("enough"):
        return decide("no_trade", "NO TRADE: not enough recent candles for the chosen strategy.")
    if not sig["entry"]:
        return decide("no_signal", f"Waiting: {out['pick_name']} is the choice for this market type, but it gives no signal on this candle.")
    size = "the normal risk" if factor >= 1 else "half the normal risk, because the market type reading is only fairly sure"
    return decide("idea", f"{sig['entry'].upper()} idea from {out['pick_name']}, using {size}.")


def now_cached(db: Session, user: User, symbol: str, tf: str, now: datetime | None = None) -> dict:
    """For the page: the reading, re-worked out once per candle at most (each fresh read costs one price call).
    A newer finished study always forces a fresh reading, so the decision never shows an old study."""
    now = now or utcnow()
    key = f"now:{user.id}:{symbol}:{tf}"
    row = db.get(MarketCache, ("mind", key))
    span = signals.TF_SPAN[tf]
    run = latest_run(db, user.id, symbol, tf)
    run_id = str(run.id) if run else None
    if row and row.payload.get("candle") and ((row.payload.get("study") or {}).get("id")) == run_id:
        last = datetime.fromisoformat(row.payload["candle"].replace("Z", "+00:00"))
        if now < last + span + span + signals.SETTLE and now - row.fetched_at < span:
            return {**row.payload, "cached": True}
    candles = signals.recent_candles(db, symbol, tf, CANDLES_NEEDED, now)
    res = assess(db, user, symbol, tf, candles, now)
    if row:
        row.payload, row.fetched_at = res, now
    else:
        db.add(MarketCache(kind="mind", key=key, payload=res, fetched_at=now))
    return {**res, "cached": False}


# ------------------------------------------------------------------ switching on and off

def activate(db: Session, user: User, acct: ConnectedAccount, symbol: str, tf: str) -> MindActivation:
    if symbol not in UNIVERSE_BY_SYMBOL or tf not in signals.TF_SPAN:
        raise T.TradingError("Unknown market or timeframe.")
    side_ok, why = markets.can_trade(acct.provider, symbol, "buy")
    if not side_ok:
        raise T.TradingError(why)
    active = db.scalars(select(MindActivation).where(MindActivation.user_id == user.id, MindActivation.active.is_(True))).all()
    if len(active) >= MAX_ACTIVE:
        raise T.TradingError(f"Market Mind can watch at most {MAX_ACTIVE} markets at once.")
    if any(a.symbol == symbol and a.timeframe == tf and a.account_id == acct.id for a in active):
        raise T.TradingError("Market Mind is already watching this market and timeframe for this account.")
    a = MindActivation(user_id=user.id, account_id=acct.id, symbol=symbol, timeframe=tf, active=True)
    db.add(a)
    db.flush()
    ok, why = usable(latest_run(db, user.id, symbol, tf))
    journal.write(db, user.id, "strategy_on", f"Market Mind switched on for {UNIVERSE_BY_SYMBOL[symbol]['name']} ({tf}) on {acct.label}. "
                  + ("It may suggest trades; each still passes the safety checks." if ok else f"It will record its decisions but say NO TRADE until a study proves an edge ({why})"),
                  account_id=acct.id, money=markets.money_kind(acct.provider, acct.environment))
    return a


def deactivate(db: Session, user: User, a: MindActivation) -> None:
    a.active, a.stopped_at = False, utcnow()
    journal.write(db, user.id, "strategy_off", f"Market Mind switched off for {UNIVERSE_BY_SYMBOL[a.symbol]['name']} ({a.timeframe}). "
                  "Its open trades keep their stop-losses.", account_id=a.account_id)


# ------------------------------------------------------------------ every candle

def _record(db: Session, a: MindActivation, res: dict, decision: str, summary: str, run: MindRun | None = None,
            proposal_id=None, config_key: str | None = None, extra: dict | None = None) -> MindDecision:
    rd = res.get("reading") or {}
    d = MindDecision(user_id=a.user_id, activation_id=a.id, run_id=run.id if run else None, proposal_id=proposal_id,
                     symbol=a.symbol, timeframe=a.timeframe, candle=res.get("candle"), regime=res.get("regime"),
                     confidence=rd.get("confidence"), decision=decision, config_key=config_key or res.get("pick"), summary=summary[:2000],
                     data={"reading": {k: rd.get(k) for k in ("label", "direction", "volatility", "reason", "reason_live", "runner_up", "top_score")},
                           "scores": dict(list((rd.get("scores") or {}).items())[:4]), "news": res.get("news") or [],
                           "pick": res.get("pick"), "pick_name": res.get("pick_name"), "size_factor": res.get("size_factor"),
                           "candidates": [{k: c[k] for k in ("name", "ok", "suitability", "reasons")} for c in (res.get("candidates") or [])[:5]],
                           "study": res.get("study"), **(extra or {})})
    db.add(d)
    return d


def _open_position(db: Session, a: MindActivation) -> tuple[TradePosition | None, MindDecision | None]:
    pos = db.scalar(select(TradePosition).join(TradeProposal, TradeProposal.id == TradePosition.proposal_id).where(
        TradeProposal.mind_activation_id == a.id, TradePosition.status.in_(("opening", "open", "closing"))))
    if not pos:
        return None, None
    d = db.scalar(select(MindDecision).where(MindDecision.proposal_id == pos.proposal_id).limit(1))
    return pos, d


def scan(db: Session, a: MindActivation, now: datetime | None = None) -> str:
    now = now or utcnow()
    span = signals.TF_SPAN[a.timeframe]
    if a.last_candle:
        last = datetime.fromisoformat(a.last_candle.replace("Z", "+00:00"))
        if now < last + span + span + signals.SETTLE:
            return "not due"
    user = db.get(User, a.user_id)
    acct = db.get(ConnectedAccount, a.account_id)
    if not acct or not user:
        return "no account"
    try:
        candles = signals.recent_candles(db, a.symbol, a.timeframe, CANDLES_NEEDED, now)
    except SourceError as e:
        a.last_note, a.last_scan_at = f"Couldn't load prices: {e}"[:300], now
        return "no data"
    a.last_scan_at = now
    if not candles or candles[-1]["time"] == a.last_candle:
        return "same candle"
    res = assess(db, user, a.symbol, a.timeframe, candles, now)
    a.last_candle = res["candle"]
    run = latest_run(db, user.id, a.symbol, a.timeframe)

    # an open trade from Market Mind: follow its own strategy's exit rules
    pos, opened_by = _open_position(db, a)
    if pos:
        rules = None
        if opened_by and opened_by.run_id and opened_by.config_key:
            orun = db.get(MindRun, opened_by.run_id)
            rules = config_rules(orun).get(opened_by.config_key) if orun else None
        note = ""
        if rules:
            sig = signals.signal(rules["rules"], candles)
            bars = int((now - pos.opened_at) / span) if pos.opened_at else 0
            want = (pos.side == "buy" and sig.get("exit_long")) or (pos.side == "sell" and sig.get("exit_short"))
            too_long = bool(rules["rules"].get("max_bars")) and bars >= rules["rules"]["max_bars"]
            if (want or too_long) and pos.status == "open":
                try:
                    T.close_position(db, user, pos, "strategy_exit" if want else "time_limit", now)
                    note = "Closed its trade: " + ("the strategy's exit signal." if want else "the strategy's time limit.")
                    _record(db, a, res, "closed", note, run, config_key=opened_by.config_key)
                    a.last_note = note
                    return "closed"
                except T.TradingError as e:
                    note = f"Wanted to close its trade but couldn't: {e.message}"
        changed = opened_by and res.get("regime") != opened_by.regime
        text = note or ("Holding its open trade with its stop-loss and target."
                        + (f" The market type changed from \"{regime.LABELS.get(opened_by.regime or '', opened_by.regime)}\" to "
                           f"\"{regime.LABELS.get(res.get('regime') or '', res.get('regime'))}\"; no new trades until this one ends." if changed else ""))
        _record(db, a, res, "holding", text, run, config_key=opened_by.config_key if opened_by else None)
        a.last_note = text[:300]
        return "holding"

    if res["decision"] != "idea":
        _record(db, a, res, res["decision"], res["decision_text"], run)
        a.last_note = res["decision_text"][:300]
        return res["decision"]
    side = res["signal"]
    if acct.provider in markets.CRYPTO_EXCHANGES and side == "sell":
        text = "NO TRADE: sell signal skipped (exchange accounts are buy-only)."
        _record(db, a, res, "no_trade", text, run)
        a.last_note = text
        return "no_trade"
    rules = config_rules(run)[res["pick"]]
    sig = signals.signal(rules["rules"], candles)
    from app.trading import prices
    q = prices.fresh_quote(db, a.symbol, now)
    price = q.get("price") or sig["close"]
    lv = signals.levels(rules["rules"], sig, a.symbol, price)
    if not lv:
        text = "NO TRADE: the stop-loss couldn't be worked out for this signal."
        _record(db, a, res, "no_trade", text, run)
        a.last_note = text
        return "no_trade"
    stop, target = lv
    st = T.settings_of(db, user)
    risk_pct = round(st.risk_per_trade_pct * res["size_factor"], 4)
    reason = (f"Market Mind: market type \"{regime.LABELS[res['regime']].lower()}\" ({res['reading']['confidence'] * 100:.0f}% sure). "
              f"The newest proven study chose {res['pick_name']} for it. Signal on the {a.timeframe} candle that closed at {res['candle']}.")
    try:
        p = T.create_proposal(db, user, account_id=acct.id, symbol=a.symbol, side=side, stop_loss=round(stop, 8),
                              take_profit=round(target, 8), source="mind", reason=reason, risk_pct=risk_pct,
                              mind_activation_id=a.id, idempotency=f"mind:{a.id}:{res['candle']}", now=now)
    except T.TradingError as e:
        text = f"Signal, but the idea couldn't be saved: {e.message}"
        _record(db, a, res, "no_trade", text, run)
        a.last_note = text[:300]
        return "error"
    if p.status != "waiting":
        text = res["decision_text"] + " The safety checks blocked it: " + ", ".join(p.risk_check.get("failed", []))
        _record(db, a, res, "blocked", text, run, proposal_id=p.id, extra={"failed": p.risk_check.get("failed", [])})
        a.last_note = text[:300]
        return "blocked"
    text = res["decision_text"] + " It passed the safety checks and waits for approval."
    money = markets.money_kind(acct.provider, acct.environment)
    if st.operating_mode == "autonomous" and money in ("paper", "demo"):
        try:
            T.approve(db, user, p, by="autonomous", now=now)
            text = res["decision_text"] + f" Placed automatically (Fully Autonomous, {money})."
        except T.TradingError as e:
            text = res["decision_text"] + f" It wasn't placed: {e.message}"
    _record(db, a, res, "idea", text, run, proposal_id=p.id)
    a.last_note = text[:300]
    return "idea"
