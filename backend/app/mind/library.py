"""Market Mind's strategy library: ten kinds of trading, written in the Strategy Lab's building blocks.

Each strategy is plain rule JSON that rules.validate() checks, so nothing here (or anything the AI writes)
is ever run as code. Every strategy is tried in a few settings ("configurations"). No strategy is assumed
to work: the evidence engine measures each one, market type by market type, after costs.

To add a strategy, add a Template to BUILT_IN (bump its version when its rules change), or add one from a
Strategy Lab test on the Market Mind page (saved in mind_strategies)."""
from __future__ import annotations

from dataclasses import dataclass, field

from app.strategy import rules as R


def ind(name: str, **kw) -> dict:
    return {"ind": name, **kw}


def val(v: float) -> dict:
    return {"value": v}


def cond(left: dict, op: str, right: dict) -> dict:
    return {"left": left, "op": op, "right": right}


@dataclass(frozen=True)
class Template:
    key: str
    family: str
    name: str
    version: int
    idea: str                       # what it tries to do, in plain words
    designed_for: tuple[str, ...]   # the market types it was designed for: a guess the evidence must confirm
    rules: dict = field(hash=False)


FAMILIES = {
    "trend": "Trend following", "momentum": "Momentum", "breakout": "Breakout", "pullback": "Pullback",
    "range": "Range trading", "mean_reversion": "Mean reversion", "reversal": "Reversal",
    "support_resistance": "Support and resistance", "price_action": "Price action", "volatility": "Volatility",
    "custom": "Your own (from the Strategy Lab)",
}

BUILT_IN: list[Template] = [
    Template("trend_ema", "trend", "Trend following: average cross with a 200 filter", 1,
             "Buys when the 20-candle average crosses above the 50 while price is above the 200-candle average "
             "and the trend is strong (ADX above 20). Sells the opposite way.",
             ("strong_bullish", "strong_bearish", "weak_trend"), {
                 "direction": "both",
                 "entry_long": {"all": [cond(ind("ema", period=20), "crosses_above", ind("ema", period=50)),
                                        cond(ind("close"), "gt", ind("ema", period=200)),
                                        cond(ind("adx", period=14), "gt", val(20))]},
                 "entry_short": {"all": [cond(ind("ema", period=20), "crosses_below", ind("ema", period=50)),
                                         cond(ind("close"), "lt", ind("ema", period=200)),
                                         cond(ind("adx", period=14), "gt", val(20))]},
                 "stop": {"type": "atr", "period": 14, "mult": 2.0}, "target": {"type": "r_multiple", "value": 2.5},
                 "max_bars": 60}),
    Template("momentum_macd", "momentum", "Momentum: MACD turn with strong trend", 1,
             "Buys when the MACD histogram turns positive, price rose over the last 10 candles, ADX is above 25 and "
             "price is above the 100-candle average. Sells the opposite way.",
             ("strong_bullish", "strong_bearish"), {
                 "direction": "both",
                 "entry_long": {"all": [cond(ind("macd_hist", fast=12, slow=26, signal=9), "crosses_above", val(0)),
                                        cond(ind("roc", period=10), "gt", val(0)),
                                        cond(ind("adx", period=14), "gt", val(25)),
                                        cond(ind("close"), "gt", ind("ema", period=100))]},
                 "entry_short": {"all": [cond(ind("macd_hist", fast=12, slow=26, signal=9), "crosses_below", val(0)),
                                         cond(ind("roc", period=10), "lt", val(0)),
                                         cond(ind("adx", period=14), "gt", val(25)),
                                         cond(ind("close"), "lt", ind("ema", period=100))]},
                 "stop": {"type": "atr", "period": 14, "mult": 1.5}, "target": {"type": "r_multiple", "value": 2.0},
                 "max_bars": 30}),
    Template("breakout_donchian", "breakout", "Breakout: close beyond the 20-candle high or low", 1,
             "Buys when a candle closes above the highest high of the previous 20 candles with ADX above 20. "
             "Sells when it closes below the lowest low.",
             ("breakout_potential", "weak_trend", "strong_bullish", "strong_bearish"), {
                 "direction": "both",
                 "entry_long": {"all": [cond(ind("close"), "crosses_above", ind("highest", period=20, of="high", shift=1)),
                                        cond(ind("adx", period=14), "gt", val(20))]},
                 "entry_short": {"all": [cond(ind("close"), "crosses_below", ind("lowest", period=20, of="low", shift=1)),
                                         cond(ind("adx", period=14), "gt", val(20))]},
                 "stop": {"type": "atr", "period": 14, "mult": 1.5}, "target": {"type": "r_multiple", "value": 2.0},
                 "max_bars": 30}),
    Template("pullback_rsi", "pullback", "Pullback: RSI recovers inside an uptrend or downtrend", 1,
             "In an uptrend (50 above the 200-candle average, price above the 200) it buys when RSI climbs back above 40 "
             "after a dip. In a downtrend it sells when RSI falls back below 60.",
             ("weak_trend", "strong_bullish", "strong_bearish"), {
                 "direction": "both",
                 "entry_long": {"all": [cond(ind("ema", period=50), "gt", ind("ema", period=200)),
                                        cond(ind("close"), "gt", ind("ema", period=200)),
                                        cond(ind("rsi", period=14), "crosses_above", val(40))]},
                 "entry_short": {"all": [cond(ind("ema", period=50), "lt", ind("ema", period=200)),
                                         cond(ind("close"), "lt", ind("ema", period=200)),
                                         cond(ind("rsi", period=14), "crosses_below", val(60))]},
                 "stop": {"type": "swing", "lookback": 10}, "target": {"type": "r_multiple", "value": 2.0},
                 "max_bars": 40}),
    Template("range_rsi", "range", "Range trading: RSI 30/70 when there is no trend", 1,
             "When ADX is below 20 (no trend) it buys as RSI climbs back above 30 and sells as it falls back below 70. "
             "It leaves the trade when price gets back to the middle Bollinger Band.",
             ("ranging", "low_volatility", "consolidation"), {
                 "direction": "both",
                 "entry_long": {"all": [cond(ind("adx", period=14), "lt", val(20)),
                                        cond(ind("rsi", period=14), "crosses_above", val(30))]},
                 "entry_short": {"all": [cond(ind("adx", period=14), "lt", val(20)),
                                         cond(ind("rsi", period=14), "crosses_below", val(70))]},
                 "exit_long": {"all": [cond(ind("close"), "crosses_above", ind("bb_middle", period=20, mult=2.0))]},
                 "exit_short": {"all": [cond(ind("close"), "crosses_below", ind("bb_middle", period=20, mult=2.0))]},
                 "stop": {"type": "atr", "period": 14, "mult": 1.5}, "target": {"type": "r_multiple", "value": 2.0},
                 "max_bars": 30}),
    Template("meanrev_bollinger", "mean_reversion", "Mean reversion: back inside the Bollinger Band", 1,
             "After price closes more than 2 standard deviations below its 20-candle average, it buys when price closes "
             "back inside the lower band, and leaves at the average. Sells the opposite way.",
             ("ranging", "high_volatility"), {
                 "direction": "both",
                 "entry_long": {"all": [cond(ind("zscore", period=20, shift=1), "lt", val(-2)),
                                        cond(ind("close"), "crosses_above", ind("bb_lower", period=20, mult=2.0))]},
                 "entry_short": {"all": [cond(ind("zscore", period=20, shift=1), "gt", val(2)),
                                         cond(ind("close"), "crosses_below", ind("bb_upper", period=20, mult=2.0))]},
                 "exit_long": {"all": [cond(ind("close"), "gt", ind("sma", period=20))]},
                 "exit_short": {"all": [cond(ind("close"), "lt", ind("sma", period=20))]},
                 "stop": {"type": "atr", "period": 14, "mult": 1.5}, "target": {"type": "r_multiple", "value": 2.0},
                 "max_bars": 20}),
    Template("reversal_exhaustion", "reversal", "Reversal: a stretched move turns", 1,
             "After RSI was below 25 and price sat near the bottom of its 50-candle range, it buys when a candle closes "
             "above the previous candle's high. Sells the opposite way after a stretched rise.",
             ("reversal_potential",), {
                 "direction": "both",
                 "entry_long": {"all": [cond(ind("rsi", period=14, shift=1), "lt", val(25)),
                                        cond(ind("range_pos", period=50, shift=1), "lt", val(15)),
                                        cond(ind("close"), "gt", ind("high", shift=1))]},
                 "entry_short": {"all": [cond(ind("rsi", period=14, shift=1), "gt", val(75)),
                                         cond(ind("range_pos", period=50, shift=1), "gt", val(85)),
                                         cond(ind("close"), "lt", ind("low", shift=1))]},
                 "stop": {"type": "swing", "lookback": 5}, "target": {"type": "r_multiple", "value": 2.0},
                 "max_bars": 30}),
    Template("sr_false_break", "support_resistance", "Support and resistance: false break and close back", 1,
             "Buys when price dips below the lowest low of the last 50 candles (support) but closes back above it on a "
             "rising candle. Sells when price pokes above the 50-candle high (resistance) and closes back below it.",
             ("ranging", "reversal_potential", "consolidation"), {
                 "direction": "both",
                 "entry_long": {"all": [cond(ind("low"), "lt", ind("lowest", period=50, of="low", shift=1)),
                                        cond(ind("close"), "gt", ind("lowest", period=50, of="low", shift=1)),
                                        cond(ind("close"), "gt", ind("open"))]},
                 "entry_short": {"all": [cond(ind("high"), "gt", ind("highest", period=50, of="high", shift=1)),
                                         cond(ind("close"), "lt", ind("highest", period=50, of="high", shift=1)),
                                         cond(ind("close"), "lt", ind("open"))]},
                 "stop": {"type": "swing", "lookback": 3}, "target": {"type": "r_multiple", "value": 2.0},
                 "max_bars": 40}),
    Template("pa_engulfing", "price_action", "Price action: engulfing candle with the trend", 1,
             "Above the 50-candle average, buys after a rising candle fully covers the body of a falling one "
             "(bullish engulfing). Below it, sells after a bearish engulfing candle.",
             ("strong_bullish", "strong_bearish", "weak_trend"), {
                 "direction": "both",
                 "entry_long": {"all": [cond(ind("close"), "gt", ind("ema", period=50)),
                                        cond(ind("close", shift=1), "lt", ind("open", shift=1)),
                                        cond(ind("close"), "gt", ind("open")),
                                        cond(ind("close"), "gte", ind("open", shift=1)),
                                        cond(ind("open"), "lte", ind("close", shift=1))]},
                 "entry_short": {"all": [cond(ind("close"), "lt", ind("ema", period=50)),
                                         cond(ind("close", shift=1), "gt", ind("open", shift=1)),
                                         cond(ind("close"), "lt", ind("open")),
                                         cond(ind("close"), "lte", ind("open", shift=1)),
                                         cond(ind("open"), "gte", ind("close", shift=1))]},
                 "stop": {"type": "swing", "lookback": 3}, "target": {"type": "r_multiple", "value": 2.0},
                 "max_bars": 30}),
    Template("vol_squeeze", "volatility", "Volatility: squeeze, then breakout", 1,
             "When the Bollinger Bands were tighter than 80% of the last 120 candles, it buys when price closes above "
             "the upper band and sells when it closes below the lower band.",
             ("consolidation", "low_volatility", "breakout_potential"), {
                 "direction": "both",
                 "entry_long": {"all": [cond(ind("bbw_rank", period=20, lookback=120, shift=1), "lt", val(20)),
                                        cond(ind("close"), "crosses_above", ind("bb_upper", period=20, mult=2.0))]},
                 "entry_short": {"all": [cond(ind("bbw_rank", period=20, lookback=120, shift=1), "lt", val(20)),
                                         cond(ind("close"), "crosses_below", ind("bb_lower", period=20, mult=2.0))]},
                 "stop": {"type": "atr", "period": 14, "mult": 2.0}, "target": {"type": "r_multiple", "value": 2.0},
                 "max_bars": 30}),
]

BY_KEY = {t.key: t for t in BUILT_IN}


def configurations(key: str, rules: dict, long_only: bool = False) -> list[dict]:
    """The settings each strategy is tried with: as written, and its main length at 75% and 125%.
    Kept to three so that picking the best one doesn't turn into curve fitting."""
    base = R.validate(_long_only(rules) if long_only else rules)
    out = []
    for i, (r, label) in enumerate(R.variants(base, limit=1)):
        name = "as written" if i == 0 else ", ".join(f"{k} → {v:g}" for k, v in label.items())
        out.append({"key": f"{key}#{i}", "strategy": key, "config": i, "label": name, "rules": r})
    return out


def _long_only(rules: dict) -> dict:
    r = dict(rules)
    r["direction"] = "long"
    r["entry_short"] = r["exit_short"] = None
    return r


def check_all() -> list[str]:
    """Problems with the built-in rules (should always be empty; a test checks it)."""
    problems = []
    for t in BUILT_IN:
        try:
            R.validate(t.rules)
        except R.RuleError as e:
            problems.append(f"{t.key}: {e}")
    return problems
