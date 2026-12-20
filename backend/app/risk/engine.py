"""MarketMind risk engine.

Plain, deterministic Python. It imports no AI code and calls no AI model, so it keeps working when the AI is
down. Every trade idea passes through `check()`; if any check fails the trade is blocked. The same inputs
always give the same answer. Numbers are in US dollars unless a name says otherwise."""
from __future__ import annotations

from dataclasses import dataclass, field

MIN_REWARD_RISK = 1.5
MAX_STOP_DISTANCE_PCT = 20.0
MAX_PRICE_DRIFT_PCT = 0.5
MAX_ACCOUNT_DATA_AGE_S = 300
MAX_WATCHDOG_AGE_S = 180
EVENT_BLOCK_MINUTES = 30
DUPLICATE_MINUTES = 10


@dataclass(frozen=True)
class Limits:
    risk_per_trade_pct: float
    daily_loss_limit_pct: float
    weekly_loss_limit_pct: float
    max_positions: int
    leverage_enabled: bool
    live_max_risk_usd: float
    live_daily_loss_usd: float


@dataclass(frozen=True)
class Account:
    provider: str
    environment: str          # demo | live
    access_mode: str          # read_only | paper | demo_trading | live_trading
    equity_usd: float | None
    data_age_s: float | None  # seconds since the broker last reported (None = never)
    open_positions: int
    key_can_trade: bool       # what the broker says (paper: True)

    @property
    def is_live(self) -> bool:
        return self.access_mode == "live_trading"


@dataclass(frozen=True)
class Idea:
    symbol: str
    side: str                 # buy | sell
    entry: float
    stop: float
    target: float
    risk_pct: float
    market_allowed: bool
    market_note: str
    notional_usd: float | None   # None when it is worked out at the broker (MT5 lots)
    risk_usd: float | None


@dataclass(frozen=True)
class Context:
    operating_mode: str       # research | paper | approval | autonomous
    trading_paused: bool
    paused_reason: str | None
    watchdog_age_s: float | None
    loss_today_usd: float     # realised + open losses today (positive number = loss)
    loss_week_usd: float
    live_loss_today_usd: float
    price_now: float | None
    duplicate_recent: bool
    event_soon: str | None    # name of a high-impact event within EVENT_BLOCK_MINUTES
    automatic: bool = False   # True when this idea would be sent without a person approving it


@dataclass
class Decision:
    approved: bool
    needs_user_approval: bool
    checks: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"approved": self.approved, "needs_user_approval": self.needs_user_approval, "checks": self.checks,
                "failed": [c["label"] for c in self.checks if not c["passed"]]}


def _pct(a: float, b: float) -> float:
    return abs(a - b) / b * 100 if b else 0.0


def check(idea: Idea, acct: Account, limits: Limits, ctx: Context) -> Decision:
    checks: list[dict] = []

    def add(key: str, label: str, passed: bool, detail: str) -> None:
        checks.append({"key": key, "label": label, "passed": bool(passed), "detail": detail})

    live = acct.is_live
    add("emergency_stop", "Emergency stop is off", not ctx.trading_paused,
        "Trading is on." if not ctx.trading_paused else f"Trading is stopped: {ctx.paused_reason or 'emergency stop'}.")

    mode_ok = {"research": False, "paper": acct.access_mode == "paper",
               "approval": True, "autonomous": True}.get(ctx.operating_mode, False)
    add("mode", "Your mode allows this", mode_ok,
        {"research": "Research Only mode places no trades. Change the mode in Settings.",
         "paper": "Paper mode only trades the paper account." if not mode_ok else "Paper mode, paper account.",
         }.get(ctx.operating_mode, f"{ctx.operating_mode.title()} mode."))

    acct_ok = acct.access_mode in ("paper", "demo_trading", "live_trading") and acct.key_can_trade
    add("account", "Trading is switched on for this account", acct_ok,
        "Yes." if acct_ok else ("This account is read-only. Switch on trading in the Risk Centre."
                                if acct.access_mode == "read_only" else "The broker key or terminal does not allow trading."))

    add("market", "Market can be traded on this account", idea.market_allowed, idea.market_note)

    buy = idea.side == "buy"
    stop_side = idea.stop < idea.entry if buy else idea.stop > idea.entry
    dist = abs(idea.entry - idea.stop)
    stop_ok = stop_side and dist > 0 and _pct(idea.stop, idea.entry) <= MAX_STOP_DISTANCE_PCT
    add("stop_loss", "Stop-loss is set and sensible", stop_ok,
        f"Stop {idea.stop:g} is {_pct(idea.stop, idea.entry):.2f}% away." if stop_ok else
        ("The stop-loss must be below the price for a buy and above it for a sell." if not stop_side else
         f"The stop-loss is more than {MAX_STOP_DISTANCE_PCT:g}% away."))

    target_side = idea.target > idea.entry if buy else idea.target < idea.entry
    rr = abs(idea.target - idea.entry) / dist if dist else 0.0
    add("reward_risk", f"Target is at least {MIN_REWARD_RISK}× the risk", target_side and rr >= MIN_REWARD_RISK,
        f"Reward is {rr:.2f}× the risk." if target_side else "The target is on the wrong side of the price.")

    add("risk_pct", "Risk per trade is within your limit", 0 < idea.risk_pct <= limits.risk_per_trade_pct,
        f"{idea.risk_pct:g}% of the account (limit {limits.risk_per_trade_pct:g}%).")

    if idea.risk_usd is not None and acct.equity_usd:
        add("risk_money", "Money at risk matches the limit", idea.risk_usd <= acct.equity_usd * limits.risk_per_trade_pct / 100 * 1.001,
            f"${idea.risk_usd:,.2f} at risk.")
    if live:
        ok = idea.risk_usd is not None and idea.risk_usd <= limits.live_max_risk_usd
        add("live_risk_cap", "Real-money risk cap", ok,
            f"${idea.risk_usd or 0:,.2f} at risk (real-money cap ${limits.live_max_risk_usd:g})." if idea.risk_usd is not None
            else "The money at risk is unknown, so a real-money trade is blocked.")

    if not limits.leverage_enabled:
        if idea.notional_usd is None:
            add("no_leverage", "No leverage", True, "Size is worked out on your PC, which refuses trades bigger than the account.")
        else:
            ok = acct.equity_usd is not None and idea.notional_usd <= acct.equity_usd
            add("no_leverage", "No leverage", ok,
                f"Trade size ${idea.notional_usd:,.2f} vs account ${acct.equity_usd or 0:,.2f}.")

    add("max_positions", "Open positions below your limit", acct.open_positions < limits.max_positions,
        f"{acct.open_positions} open (limit {limits.max_positions}).")

    eq = acct.equity_usd or 0.0
    day_cap = eq * limits.daily_loss_limit_pct / 100
    add("daily_loss", "Daily loss limit not reached", eq > 0 and ctx.loss_today_usd < day_cap,
        f"Lost ${ctx.loss_today_usd:,.2f} today (limit ${day_cap:,.2f})." if eq > 0 else "Account value unknown.")
    week_cap = eq * limits.weekly_loss_limit_pct / 100
    add("weekly_loss", "Weekly loss limit not reached", eq > 0 and ctx.loss_week_usd < week_cap,
        f"Lost ${ctx.loss_week_usd:,.2f} this week (limit ${week_cap:,.2f}).")
    if live:
        add("live_daily_cap", "Real-money daily loss cap not reached", ctx.live_loss_today_usd < limits.live_daily_loss_usd,
            f"Real-money loss today ${ctx.live_loss_today_usd:,.2f} (cap ${limits.live_daily_loss_usd:g}).")

    drift_ok = ctx.price_now is not None and _pct(idea.entry, ctx.price_now) <= MAX_PRICE_DRIFT_PCT
    add("price_fresh", "Price has not moved away", drift_ok,
        "No live price right now." if ctx.price_now is None else
        f"Idea price {idea.entry:g}, now {ctx.price_now:g} ({_pct(idea.entry, ctx.price_now):.2f}% apart, max {MAX_PRICE_DRIFT_PCT}%).")

    if acct.provider != "paper":
        fresh = acct.data_age_s is not None and acct.data_age_s <= MAX_ACCOUNT_DATA_AGE_S
        add("account_fresh", "Account data is up to date", fresh,
            "Updated recently." if fresh else "The broker has not reported in the last 5 minutes.")

    if live or ctx.automatic:
        ok = ctx.watchdog_age_s is not None and ctx.watchdog_age_s <= MAX_WATCHDOG_AGE_S
        add("watchdog", "Safety watcher on your PC is online", ok,
            "Checked in recently." if ok else "The PC connector has not checked in for 3 minutes. Real-money and automatic trading wait.")

    add("duplicate", "Not a repeat of a recent trade", not ctx.duplicate_recent,
        "No repeat." if not ctx.duplicate_recent else f"The same trade was sent in the last {DUPLICATE_MINUTES} minutes.")
    add("news", "No big news in the next 30 minutes", ctx.event_soon is None,
        "Clear." if ctx.event_soon is None else f"High-impact event soon: {ctx.event_soon}.")

    approved = all(c["passed"] for c in checks)
    needs_user = live or not (ctx.operating_mode == "autonomous" and ctx.automatic)
    return Decision(approved=approved, needs_user_approval=needs_user, checks=checks)


def size_units(risk_usd: float, entry: float, stop: float, quote_to_usd: float = 1.0) -> float:
    """Units of the market so that hitting the stop loses `risk_usd`."""
    dist = abs(entry - stop) * quote_to_usd
    return risk_usd / dist if dist > 0 else 0.0


# Fixed scenarios. They run in the test suite and again before real money can be switched on.
def self_test() -> list[dict]:
    L = Limits(0.5, 1.0, 2.0, 2, False, 2.0, 5.0)
    A = Account("paper", "demo", "paper", 1000.0, 0, 0, True)
    LIVE = Account("binance", "live", "live_trading", 200.0, 30, 0, True)
    I = Idea("BTC-USD", "buy", 100.0, 98.0, 104.0, 0.5, True, "ok", 250.0, 5.0)
    C = Context("approval", False, None, 30, 0.0, 0.0, 0.0, 100.0, False, None)
    cases = [
        ("good paper trade passes", check(I, A, L, C).approved is True),
        ("stop on wrong side is blocked", check(Idea("BTC-USD", "buy", 100, 101, 104, 0.5, True, "", 250, 5), A, L, C).approved is False),
        ("small reward is blocked", check(Idea("BTC-USD", "buy", 100, 98, 101, 0.5, True, "", 250, 5), A, L, C).approved is False),
        ("risk above limit is blocked", check(Idea("BTC-USD", "buy", 100, 98, 104, 1.0, True, "", 250, 10), A, L, C).approved is False),
        ("emergency stop blocks", check(I, A, L, Context("approval", True, "test", 30, 0, 0, 0, 100, False, None)).approved is False),
        ("daily loss limit blocks", check(I, A, L, Context("approval", False, None, 30, 10.0, 10.0, 0, 100, False, None)).approved is False),
        ("research mode blocks", check(I, A, L, Context("research", False, None, 30, 0, 0, 0, 100, False, None)).approved is False),
        ("leverage blocked", check(Idea("BTC-USD", "buy", 100, 98, 104, 0.5, True, "", 5000, 5), A, L, C).approved is False),
        ("real money over cap blocked", check(Idea("BTC-USD", "buy", 100, 98, 104, 0.5, True, "", 100, 3.0), LIVE, L, C).approved is False),
        ("real money without watcher blocked", check(Idea("BTC-USD", "buy", 100, 98, 104, 0.5, True, "", 100, 1.0), LIVE, L,
                                                      Context("approval", False, None, None, 0, 0, 0, 100, False, None)).approved is False),
        ("real money always needs a person", check(Idea("BTC-USD", "buy", 100, 98, 104, 0.5, True, "", 100, 1.0), LIVE, L,
                                                    Context("autonomous", False, None, 30, 0, 0, 0, 100, False, None, automatic=True)).needs_user_approval is True),
        ("stale price blocked", check(I, A, L, Context("approval", False, None, 30, 0, 0, 0, 103.0, False, None)).approved is False),
        ("news blocks", check(I, A, L, Context("approval", False, None, 30, 0, 0, 0, 100, False, "US CPI")).approved is False),
        ("duplicate blocks", check(I, A, L, Context("approval", False, None, 30, 0, 0, 0, 100, True, None)).approved is False),
        ("too many positions blocks", check(I, Account("paper", "demo", "paper", 1000, 0, 2, True), L, C).approved is False),
        ("read-only account blocks", check(I, Account("bybit", "live", "read_only", 1000, 30, 0, True), L, C).approved is False),
    ]
    return [{"case": name, "passed": bool(ok)} for name, ok in cases]
