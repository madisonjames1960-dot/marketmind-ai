"""Strategy ideas: a Strategy Lab strategy with verdict 'Passed', switched on for one account and market.

After each candle closes, the same building-block rules the Lab tested are checked on the newest closed
candle. A signal becomes a trade IDEA (never an order): it goes through the risk engine and then waits for
approval. In Fully Autonomous mode, on a paper or demo account only, a strategy may approve its own idea.
The strategy's exit signal and time limit are followed too. Trailing stops are not used live yet, so a
strategy that needs one can't be switched on."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.market import service as market
from app.market import sources
from app.market.sources import SourceError
from app.market.universe import UNIVERSE_BY_SYMBOL
from app.models import BacktestRun, ConnectedAccount, StrategyActivation, TradePosition, TradeProposal, User
from app.strategy import costs as C
from app.strategy import data as history
from app.strategy import engine, indicators
from app.strategy import rules as R
from app.trading import journal, markets
from app.trading import service as T

TF_SPAN = {"1h": timedelta(hours=1), "4h": timedelta(hours=4), "1day": timedelta(days=1)}
SETTLE = timedelta(minutes=2)  # wait a little after a candle closes so the data source has it
MAX_ACTIVE = 5
HTTP_TRANSPORT = None


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def can_activate(run: BacktestRun) -> tuple[bool, str]:
    s = run.settings or {}
    rules = s.get("rules")
    if run.verdict != "passed":
        return False, "Only a strategy whose Strategy Lab verdict is Passed can suggest trades."
    if not rules:
        return False, "This test has no rules."
    if run.symbol not in UNIVERSE_BY_SYMBOL or str(run.data_symbol).startswith("csv:"):
        return False, "Only tests on a listed market (not your own price file) can be switched on."
    if run.timeframe not in TF_SPAN:
        return False, "Unknown timeframe."
    if rules.get("trailing"):
        return False, "Strategies with a trailing stop can't be switched on yet (the trailing stop isn't used live)."
    if (rules.get("target") or {}).get("type", "none") == "none":
        return False, "The strategy needs a take-profit target to trade."
    return True, ""


def activate(db: Session, user: User, run: BacktestRun, acct: ConnectedAccount) -> StrategyActivation:
    ok, why = can_activate(run)
    if not ok:
        raise T.TradingError(why)
    allowed, reason = markets.can_trade(acct.provider, run.symbol, "buy")
    if not allowed:
        raise T.TradingError(reason)
    active = db.scalars(select(StrategyActivation).where(StrategyActivation.user_id == user.id, StrategyActivation.active.is_(True))).all()
    if len(active) >= MAX_ACTIVE:
        raise T.TradingError(f"At most {MAX_ACTIVE} strategies can be switched on at once.")
    if any(a.run_id == run.id and a.account_id == acct.id for a in active):
        raise T.TradingError("This strategy is already switched on for this account.")
    a = StrategyActivation(user_id=user.id, run_id=run.id, account_id=acct.id, strategy_name=run.strategy_name, symbol=run.symbol,
                           timeframe=run.timeframe, rules=run.settings["rules"], active=True)
    db.add(a)
    db.flush()
    note = " Crypto exchange accounts are buy-only, so its sell signals are skipped." if acct.provider in markets.CRYPTO_EXCHANGES \
        and run.settings["rules"].get("entry_short") else ""
    journal.write(db, user.id, "strategy_on", f"Strategy \"{run.strategy_name}\" switched on for {UNIVERSE_BY_SYMBOL[run.symbol]['name']} "
                  f"({run.timeframe}) on {acct.label}. It suggests trades; each still passes the safety checks.{note}",
                  account_id=acct.id, money=markets.money_kind(acct.provider, acct.environment))
    return a


def deactivate(db: Session, user: User, a: StrategyActivation) -> None:
    a.active, a.stopped_at = False, utcnow()
    journal.write(db, user.id, "strategy_off", f"Strategy \"{a.strategy_name}\" switched off. Its open trades keep their stop-losses.",
                  account_id=a.account_id)


# ------------------------------------------------------------------ candles

def _twelve(m: dict, tf: str, n: int) -> list[dict]:
    with sources._client(HTTP_TRANSPORT) as c:
        try:
            r = c.get(f"{sources.TWELVE}/time_series", params={"symbol": m["data_symbol"], "interval": tf, "outputsize": n,
                                                               "timezone": "UTC", "apikey": sources._twelve_key()})
            sources._twelve_http(r)
        except httpx.HTTPError as e:
            raise SourceError(f"Twelve Data unavailable ({type(e).__name__}).") from e
    data = r.json()
    sources._twelve_error(data)
    out = []
    for v in data.get("values") or []:
        raw = str(v.get("datetime", ""))
        try:
            t = datetime.fromisoformat(raw if len(raw) > 10 else raw + "T00:00:00").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        out.append({"t": t, "open": float(v["open"]), "high": float(v["high"]), "low": float(v["low"]), "close": float(v["close"])})
    return out


def _coinbase(m: dict, gran: int, pages: int, now: datetime) -> list[dict]:
    rows: dict[int, list] = {}
    end = now
    with sources._client(HTTP_TRANSPORT) as c:
        for _ in range(pages):
            start = end - timedelta(seconds=gran * 300)
            try:
                r = c.get(f"{sources.COINBASE}/{m['data_symbol']}/candles", params={"granularity": gran, "start": start.isoformat(),
                                                                                    "end": end.isoformat()})
                r.raise_for_status()
            except httpx.HTTPError as e:
                raise SourceError(f"Coinbase unavailable ({type(e).__name__}).") from e
            for x in r.json() if isinstance(r.json(), list) else []:
                rows[int(x[0])] = x
            end = start
    return [{"t": datetime.fromtimestamp(k, timezone.utc), "low": float(x[1]), "high": float(x[2]), "open": float(x[3]),
             "close": float(x[4])} for k, x in sorted(rows.items())]


def recent_candles(db: Session, symbol: str, tf: str, need: int, now: datetime | None = None) -> list[dict]:
    """Closed candles only, oldest first, in the Lab's format."""
    now = now or utcnow()
    m = UNIVERSE_BY_SYMBOL[symbol]
    if m.get("history_source") == "coinbase" or m["data_source"] == "coinbase":
        if tf == "4h":
            hours = _coinbase(m, 3600, min(6, math.ceil(need * 4 / 300) + 1), now)
            buckets: dict[datetime, list] = {}
            for c in hours:
                start = c["t"].replace(hour=c["t"].hour - c["t"].hour % 4, minute=0, second=0, microsecond=0)
                buckets.setdefault(start, []).append(c)
            candles = [{"t": k, "open": v[0]["open"], "high": max(x["high"] for x in v), "low": min(x["low"] for x in v),
                        "close": v[-1]["close"]} for k, v in sorted(buckets.items()) if len(v) == 4]
        else:
            candles = _coinbase(m, 3600 if tf == "1h" else 86400, min(4, math.ceil(need / 300) + 1), now)
    else:
        if market.take_twelve_credits(db, 1) < 1:
            raise SourceError("The free price limit for this minute is used up.")
        candles = history.drop_weekend(sorted(_twelve(m, tf, min(5000, need + 10)), key=lambda c: c["t"]), symbol, tf)
    closed = [c for c in candles if c["t"] + TF_SPAN[tf] <= now]
    return [{"time": _iso(c["t"]), "open": c["open"], "high": c["high"], "low": c["low"], "close": c["close"]} for c in closed]


# ------------------------------------------------------------------ checking a strategy

def signal(rules: dict, candles: list[dict]) -> dict:
    """What the rules say on the newest closed candle: entry side (buy/sell/None), exit flags, stop distance."""
    book = indicators.Book(candles)
    i = len(book) - 1
    if i < max(R.warmup(rules), 1):
        return {"enough": False}
    out = {"enough": True, "candle": book.time[i], "close": book.close[i], "entry": None, "exit_long": False, "exit_short": False}
    el, es = engine._compile_group(book, rules.get("entry_long")), engine._compile_group(book, rules.get("entry_short"))
    long_, short_ = bool(el and el(i)), bool(es and es(i))
    if long_ and not short_:
        out["entry"] = "buy"
    elif short_ and not long_:
        out["entry"] = "sell"
    xl, xs = engine._compile_group(book, rules.get("exit_long")), engine._compile_group(book, rules.get("exit_short"))
    out["exit_long"], out["exit_short"] = bool(xl and xl(i)), bool(xs and xs(i))
    out["book"], out["i"] = book, i
    return out


def levels(rules: dict, sig: dict, symbol: str, price: float) -> tuple[float, float] | None:
    side = 1 if sig["entry"] == "buy" else -1
    pip = C.pip_size(symbol)
    dist = engine._distance(sig["book"], rules["stop"], sig["i"], price, pip, side)
    if not dist or dist <= 0:
        return None
    t = rules["target"]
    if t["type"] == "r_multiple":
        td = dist * t["value"]
    else:
        td = engine._distance(sig["book"], t, sig["i"], price, pip, side)
    if not td or td <= 0:
        return None
    return price - side * dist, price + side * td


def scan(db: Session, a: StrategyActivation, now: datetime | None = None) -> str:
    """Checks one switched-on strategy if a new candle has closed since last time."""
    now = now or utcnow()
    span = TF_SPAN[a.timeframe]
    if a.last_candle:
        last = datetime.fromisoformat(a.last_candle.replace("Z", "+00:00"))
        if now < last + span + span + SETTLE:  # the next candle hasn't closed yet
            return "not due"
    user = db.get(User, a.user_id)
    acct = db.get(ConnectedAccount, a.account_id)
    if not acct:
        return "no account"
    need = R.warmup(a.rules) + 30
    try:
        candles = recent_candles(db, a.symbol, a.timeframe, need, now)
    except SourceError as e:
        a.last_note, a.last_scan_at = f"Couldn't load prices: {e}"[:300], now
        return "no data"
    sig = signal(a.rules, candles)
    a.last_scan_at = now
    if not sig.get("enough"):
        a.last_note = "Not enough recent candles yet."
        return "not enough"
    if sig["candle"] == a.last_candle:
        return "same candle"
    a.last_candle = sig["candle"]
    # exits for this strategy's open trade
    pos = db.scalar(select(TradePosition).join(TradeProposal, TradeProposal.id == TradePosition.proposal_id).where(
        TradeProposal.activation_id == a.id, TradePosition.status == "open"))
    if pos:
        bars = 0
        if pos.opened_at:
            bars = int((now - pos.opened_at) / span)
        want_exit = (pos.side == "buy" and sig["exit_long"]) or (pos.side == "sell" and sig["exit_short"])
        too_long = bool(a.rules.get("max_bars")) and bars >= a.rules["max_bars"]
        if want_exit or too_long:
            try:
                T.close_position(db, user, pos, "strategy_exit" if want_exit else "time_limit", now)
                a.last_note = "Closed its trade: " + ("exit signal." if want_exit else "time limit reached.")
            except T.TradingError as e:
                a.last_note = f"Wanted to close its trade but couldn't: {e.message}"[:300]
        else:
            a.last_note = "Holding its open trade."
        return "managed"
    if not sig["entry"]:
        a.last_note = f"No signal on the {a.timeframe} candle that closed at {sig['candle']}."
        return "no signal"
    if acct.provider in markets.CRYPTO_EXCHANGES and sig["entry"] == "sell":
        a.last_note = "Sell signal skipped (exchange accounts are buy-only)."
        return "skipped"
    from app.trading import prices
    q = prices.fresh_quote(db, a.symbol, now)
    price = q.get("price") or sig["close"]
    lv = levels(a.rules, sig, a.symbol, price)
    if not lv:
        a.last_note = "Signal, but the stop-loss couldn't be worked out."
        return "no levels"
    stop, target = lv
    try:
        p = T.create_proposal(db, user, account_id=acct.id, symbol=a.symbol, side=sig["entry"], stop_loss=round(stop, 8),
                              take_profit=round(target, 8), source="strategy", activation_id=a.id,
                              reason=f"\"{a.strategy_name}\" signal on the {a.timeframe} candle that closed at {sig['candle']}.",
                              idempotency=f"act:{a.id}:{sig['candle']}", now=now)
    except T.TradingError as e:
        a.last_note = f"Signal, but the idea couldn't be saved: {e.message}"[:300]
        return "error"
    a.last_note = ("Signal: idea passed the safety checks." if p.status == "waiting" else
                   "Signal, but the safety checks blocked it: " + ", ".join(p.risk_check.get("failed", []))[:200])
    st = T.settings_of(db, user)
    money = markets.money_kind(acct.provider, acct.environment)
    if p.status == "waiting" and st.operating_mode == "autonomous" and money in ("paper", "demo"):
        try:
            T.approve(db, user, p, by="autonomous", now=now)
            a.last_note = "Signal: trade placed automatically (Fully Autonomous, " + money + ")."
        except T.TradingError as e:
            a.last_note = f"Signal, but it wasn't placed: {e.message}"[:300]
    return "idea"
