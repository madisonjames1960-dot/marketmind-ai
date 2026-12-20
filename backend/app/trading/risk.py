"""The risk engine: the safety guard every trade must pass before it can reach any account.

Plain Python, no AI, no internet, no database. The same input always gives the same answer, so it keeps
working when the AI is down, and it can be tested line by line. The service layer collects the facts
(prices, balances, open trades, news) and this file decides.

A trade is blocked if ANY check fails. Sizes are worked out here too, from the user's risk % and the
distance to the stop-loss, and they are only ever made smaller (never larger) by the caps."""
from __future__ import annotations

from dataclasses import dataclass, field

MIN_REWARD_RISK = 1.5        # target must be at least 1.5× the risk, after costs
MAX_STOP_DISTANCE_PCT = 20.0  # a stop further than this from the price is almost certainly a typo
NEWS_BLOCK_MINUTES = 60       # no new trade this close before a high-impact event for the market's currencies
MAX_QUOTE_AGE = {"crypto": 5.0, "other": 20.0}  # minutes


@dataclass
class RiskInput:
    # the idea
    symbol: str
    asset_class: str
    side: str                    # buy | sell
    entry: float                 # live price now
    stop: float
    target: float
    risk_pct: float              # what the idea asks for (capped by the user's limit)
    round_trip_cost_pct: float   # spread + fees + slippage, in and out
    # the account
    provider: str
    money: str                   # paper | demo | real
    access_mode: str             # read_only | paper | demo_trading | live_trading
    live_unlocked: bool
    account_connected: bool
    account_data_fresh: bool
    currency: str
    equity: float | None
    spendable: float | None = None  # cash free to buy with (crypto spot); None = same as equity
    quote_to_usd: float = 1.0    # 1 unit of the market's quote currency in US dollars
    market_allowed: bool = True
    market_reason: str = ""
    sizing: str = "units"        # units (worked out here) | lots (worked out on the MT5 PC)
    min_units: float = 0.0       # smallest trade, in units (forex 1,000 = 0.01 lot) — 0 when money-based
    min_money: float = 0.0       # smallest trade, in money (crypto, shares)
    # the user's settings
    mode: str = "research"       # research | paper | approval | autonomous
    max_risk_pct: float = 0.25
    daily_loss_limit_pct: float = 1.0
    weekly_loss_limit_pct: float = 2.0
    max_positions: int = 2
    leverage_enabled: bool = False
    live_max_risk_usd: float = 2.0
    live_daily_loss_usd: float = 5.0
    emergency_stop: bool = False
    # the situation right now
    quote_age_minutes: float | None = None
    quote_problem: str | None = None
    market_open: bool = True
    day_pl: float = 0.0          # this account, today (closed + open), in the account currency
    week_pl: float = 0.0
    real_day_pl_usd: float = 0.0  # all real-money MarketMind trades today, in US dollars
    open_positions: int = 0      # MarketMind's open trades on this account
    same_market_open: bool = False
    duplicate_waiting: bool = False
    events_soon: list[str] = field(default_factory=list)
    watcher_online: bool = False
    watcher_needed: bool = False
    # added with Market Mind (Dec 20): limits that can only make trading safer
    max_drawdown_pct: float = 100.0   # stop new trades when the account is this far below its peak
    peak_equity: float | None = None  # highest equity seen for this account (None = current equity)
    max_losing_streak: int = 0        # 0 = off; after this many losses in a row, pause new trades
    losing_streak: int = 0            # losses in a row (MarketMind's own closed trades on this account)
    streak_pause_left_hours: float = 0.0  # > 0 while the pause after a losing streak is running
    max_open_risk_pct: float | None = None  # all open trades' risk together; None = risk limit × max positions
    open_risk_money: float = 0.0      # money at risk in MarketMind's open trades on this account


def _fmt(v: float) -> str:
    return f"{v:,.2f}"


def check(i: RiskInput) -> dict:
    checks: list[dict] = []

    def add(key: str, label: str, ok: bool, detail: str) -> None:
        checks.append({"key": key, "label": label, "ok": bool(ok), "detail": detail})

    # 1. Emergency stop and operating mode
    add("emergency_stop", "Emergency stop is off", not i.emergency_stop,
        "The emergency stop is on, so no new trades can start." if i.emergency_stop else "Off.")
    mode_ok = i.mode != "research" and not (i.mode == "paper" and i.money != "paper")
    mode_text = {"research": "Your mode is Research Only, which places no trades. Change it in Settings.",
                 "paper": "Your mode is Paper Trading, so only the paper account can trade."}.get(i.mode, "")
    add("mode", "Your mode allows this account", mode_ok, "Allowed." if mode_ok else mode_text)

    # 2. The account
    acct_ok = i.account_connected and (
        (i.money == "paper" and i.access_mode == "paper") or
        (i.money == "demo" and i.access_mode == "demo_trading") or
        (i.money == "real" and i.access_mode == "live_trading" and i.live_unlocked))
    if not i.account_connected:
        acct_text = "The account isn't connected right now."
    elif i.money == "demo" and i.access_mode != "demo_trading":
        acct_text = "Trading isn't switched on for this demo account. Switch it on on the Connections page."
    elif i.money == "real" and not (i.access_mode == "live_trading" and i.live_unlocked):
        acct_text = "Real-money trading is locked for this account. Unlock it on the Trading page after the checklist passes."
    else:
        acct_text = "Ready."
    add("account", "Account can trade", acct_ok, acct_text if not acct_ok else "Ready.")
    add("account_fresh", "Account balance is up to date", i.account_data_fresh and i.equity is not None and i.equity > 0,
        "Balance read recently." if i.account_data_fresh and i.equity else
        "The account's balance is missing or old. Sync it (or start the MT5 connector) first.")
    add("market", "This account can trade this market", i.market_allowed, i.market_reason or "Yes.")

    # 3. The watcher (MT5 connector on the PC). Needed for real money and for autonomous demo trading.
    if i.watcher_needed:
        add("watcher", "Safety watcher on your PC is online", i.watcher_online,
            "Online." if i.watcher_online else
            "The MT5 connector on your PC hasn't checked in for over 3 minutes, so real-money and automatic trading are paused.")

    # 4. Prices and market hours
    limit = MAX_QUOTE_AGE["crypto" if i.asset_class == "crypto" else "other"]
    fresh = i.quote_problem is None and i.quote_age_minutes is not None and i.quote_age_minutes <= limit
    add("price_fresh", "Live price is fresh", fresh,
        f"Price is {i.quote_age_minutes:.0f} min old." if fresh else
        (i.quote_problem or f"The price is older than {limit:.0f} minutes, so the trade can't be checked safely."))
    add("market_open", "Market is open", i.market_open, "Open." if i.market_open else "This market is closed right now.")

    # 5. The trade's own shape
    long = i.side == "buy"
    shape_ok = (i.stop < i.entry < i.target) if long else (i.target < i.entry < i.stop)
    add("stop_side", "Stop-loss and target are on the right sides", shape_ok,
        "Yes." if shape_ok else ("For a buy, the stop-loss must be below the price and the target above it." if long else
                                 "For a sell, the stop-loss must be above the price and the target below it."))
    dist = abs(i.entry - i.stop)
    cost = i.entry * i.round_trip_cost_pct / 100
    dist_pct = dist / i.entry * 100 if i.entry else 0
    stop_ok = shape_ok and 0 < dist_pct <= MAX_STOP_DISTANCE_PCT and dist > cost
    add("stop_distance", "Stop-loss distance makes sense", stop_ok,
        f"{dist_pct:.2f}% from the price." if stop_ok else
        ("The stop is closer than the trading costs, so the trade would lose even at the stop's best case."
         if shape_ok and dist <= cost else f"The stop is {dist_pct:.1f}% away; the most allowed is {MAX_STOP_DISTANCE_PCT:.0f}%."))
    rr = ((abs(i.target - i.entry) - cost) / (dist + cost)) if shape_ok and dist > 0 else 0.0
    add("reward_risk", f"Target is at least {MIN_REWARD_RISK}× the risk after costs", rr >= MIN_REWARD_RISK,
        f"{rr:.2f}× after costs.")

    # 6. Open trades
    add("max_positions", "Room for another open trade", i.open_positions < i.max_positions,
        f"{i.open_positions} of {i.max_positions} open.")
    add("one_per_market", "No other open trade on this market", not i.same_market_open,
        "None." if not i.same_market_open else "MarketMind already has an open trade on this market in this account.")
    add("duplicate", "Not the same idea twice", not i.duplicate_waiting,
        "New idea." if not i.duplicate_waiting else "The same trade is already waiting for approval.")

    # 7. News
    add("news", "No big news in the next hour", not i.events_soon,
        "None." if not i.events_soon else "Big news soon: " + "; ".join(i.events_soon[:3]) + ".")

    # 8. Loss limits (this account)
    eq = i.equity or 0.0
    day_start = eq - i.day_pl
    week_start = eq - i.week_pl
    day_room = day_start * i.daily_loss_limit_pct / 100 + min(0.0, i.day_pl)  # money left before the daily limit
    week_room = week_start * i.weekly_loss_limit_pct / 100 + min(0.0, i.week_pl)
    add("daily_loss", f"Daily loss limit ({i.daily_loss_limit_pct}%) not reached", day_room > 0,
        f"{_fmt(max(day_room, 0))} {i.currency} left today." if day_room > 0 else "Today's loss limit is reached. Trading resumes tomorrow.")
    add("weekly_loss", f"Weekly loss limit ({i.weekly_loss_limit_pct}%) not reached", week_room > 0,
        f"{_fmt(max(week_room, 0))} {i.currency} left this week." if week_room > 0 else "This week's loss limit is reached.")

    # 8b. Drawdown from the account's peak, and a pause after a losing streak
    peak = max(i.peak_equity or 0.0, eq)
    dd = (peak - eq) / peak * 100 if peak > 0 else 0.0
    add("drawdown", f"Drop from the account's peak is under {i.max_drawdown_pct:g}%", dd < i.max_drawdown_pct,
        f"{dd:.2f}% below the peak." if dd < i.max_drawdown_pct else
        f"The account is {dd:.2f}% below its peak, past your {i.max_drawdown_pct:g}% limit. New trades stop until it recovers "
        "or you change the limit in the Risk Centre.")
    if i.max_losing_streak:
        paused = i.losing_streak >= i.max_losing_streak and i.streak_pause_left_hours > 0
        add("losing_streak", f"Not paused after {i.max_losing_streak} losses in a row", not paused,
            f"{i.losing_streak} loss{'es' if i.losing_streak != 1 else ''} in a row." if not paused else
            f"{i.losing_streak} losses in a row, so new trades are paused for another {i.streak_pause_left_hours:.1f} hours.")

    # 9. Size: risk %, then every cap can only make it smaller
    risk_pct = min(i.risk_pct, i.max_risk_pct)
    risk_money = eq * risk_pct / 100
    notes = []
    if i.risk_pct > i.max_risk_pct:
        notes.append(f"Risk lowered from {i.risk_pct}% to your limit of {i.max_risk_pct}%.")
    if risk_money > max(day_room, 0):
        risk_money = max(day_room, 0)
        notes.append("Risk lowered to what's left of today's loss limit.")
    if risk_money > max(week_room, 0):
        risk_money = max(week_room, 0)
        notes.append("Risk lowered to what's left of this week's loss limit.")
    real_ok = True
    if i.money == "real":
        usd_like = i.currency.upper() in ("USD", "USDT", "USDC")
        real_room = i.live_daily_loss_usd + min(0.0, i.real_day_pl_usd)
        real_ok = usd_like and real_room > 0
        add("real_caps", f"Real-money caps (${_fmt(i.live_max_risk_usd)} a trade, ${_fmt(i.live_daily_loss_usd)} a day)", real_ok,
            (f"${_fmt(real_room)} left today." if real_ok else
             "Today's real-money loss cap is reached." if usd_like else
             "Real-money caps are in US dollars, so this account must be in USD."))
        if real_ok and risk_money > i.live_max_risk_usd:
            risk_money = i.live_max_risk_usd
            notes.append(f"Risk lowered to the real-money cap of ${_fmt(i.live_max_risk_usd)}.")
        if real_ok and risk_money > real_room:
            risk_money = real_room
            notes.append("Risk lowered to what's left of today's real-money cap.")

    open_cap_pct = i.max_open_risk_pct if i.max_open_risk_pct is not None else i.max_risk_pct * i.max_positions
    open_room = eq * open_cap_pct / 100 - i.open_risk_money
    add("open_risk", f"All open trades together risk at most {open_cap_pct:g}%", open_room > 0,
        f"{_fmt(max(open_room, 0))} {i.currency} of room left." if open_room > 0 else
        f"Open trades already risk {_fmt(i.open_risk_money)} {i.currency}, your {open_cap_pct:g}% limit for all open trades together.")
    if open_room > 0 and risk_money > open_room:
        risk_money = open_room
        notes.append(f"Risk lowered to what's left of your {open_cap_pct:g}% limit for all open trades together.")

    units = None
    notional = None
    size_ok = risk_money > 0 and dist > 0
    size_text = ""
    if size_ok:
        per_unit = (dist + cost) * i.quote_to_usd  # money lost per unit at the stop, costs included
        if i.sizing == "units":
            units = risk_money / per_unit
            notional = units * i.entry * i.quote_to_usd
            cap = eq if i.spendable is None else min(eq, i.spendable)
            if not i.leverage_enabled and notional > cap:  # never spend more than the account holds
                units = cap / (i.entry * i.quote_to_usd)
                notional = cap
                risk_money = units * per_unit
                notes.append("Size lowered so the trade is not bigger than the account (no leverage).")
            if i.min_units and units < i.min_units:
                size_ok = False
                size_text = (f"Too small: the risk allowed ({_fmt(risk_money)} {i.currency}) buys {units:,.0f} units, "
                             f"but the smallest trade is {i.min_units:,.0f} units.")
            elif i.min_money and notional < i.min_money:
                size_ok = False
                size_text = f"Too small: this trade would be {_fmt(notional)} {i.currency}; the smallest order is {_fmt(i.min_money)}."
        else:  # MT5: lots are worked out on the PC from the broker's own contract sizes; we check the usual minimum here
            min_risk = i.min_units * per_unit if i.min_units else 0.0
            if min_risk and risk_money < min_risk:
                size_ok = False
                size_text = (f"Too small: the smallest MT5 trade (0.01 lot) would risk about {_fmt(min_risk)} {i.currency}, "
                             f"more than the {_fmt(risk_money)} allowed.")
    elif risk_money <= 0:
        size_text = "No risk is allowed right now (a loss limit is used up)."
    add("size", "Trade size fits your limits", size_ok,
        size_text or (f"Risks {_fmt(risk_money)} {i.currency} ({risk_money / eq * 100:.2f}% of the account)." if eq else "Sized."))

    passed = all(c["ok"] for c in checks)
    failed = [c["label"] for c in checks if not c["ok"]]
    return {
        "passed": passed,
        "checks": checks,
        "failed": failed,
        "notes": notes,
        "size": {"risk_amount": round(risk_money, 2) if size_ok else None, "units": units if size_ok else None,
                 "notional": round(notional, 2) if size_ok and notional is not None else None, "currency": i.currency,
                 "risk_pct_of_account": round(risk_money / eq * 100, 3) if size_ok and eq else None,
                 "reward_risk": round(rr, 2)},
        "engine": "risk-engine v1 (plain code, no AI)",
    }
