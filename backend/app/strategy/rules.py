"""The Strategy Lab's rule language: a fixed set of building blocks.

A written strategy is turned into these blocks (the AI suggests, code checks, the user
confirms). Only these blocks can ever run: nothing the AI writes is run as code.

Rule set shape (JSON):
{
  "direction": "long" | "short" | "both",
  "entry_long":  {"all": [condition, ...], "any": [condition, ...]} | null,
  "entry_short": {...} | null,
  "exit_long":   {...} | null,   # optional exit on a signal (checked when a candle closes)
  "exit_short":  {...} | null,
  "stop":     {"type": "atr", "period": 14, "mult": 1.5} | {"type": "percent", "value": 2}
              | {"type": "pips", "value": 30} | {"type": "swing", "lookback": 10},
  "target":   {"type": "r_multiple", "value": 2} | {"type": "atr", "period": 14, "mult": 3}
              | {"type": "percent", "value": 4} | {"type": "pips", "value": 60} | {"type": "none"},
  "trailing": null | {"type": "atr", "period": 14, "mult": 2} | {"type": "percent", "value": 1},
  "max_bars": null | int
}
condition = {"left": operand, "op": "gt|lt|gte|lte|crosses_above|crosses_below", "right": operand}
operand   = {"ind": name, ...settings, "shift": bars_ago} or {"value": number}
"""
from __future__ import annotations

import copy
import math

OPS = {"gt": "is above", "lt": "is below", "gte": "is at or above", "lte": "is at or below",
       "crosses_above": "crosses above", "crosses_below": "crosses below"}

# name → (settings with (min, max, default), label)
OPERANDS: dict[str, tuple[dict, str]] = {
    "close": ({}, "closing price"), "open": ({}, "opening price"), "high": ({}, "high"), "low": ({}, "low"),
    "sma": ({"period": (2, 400, 20), "of": None}, "simple moving average"),
    "ema": ({"period": (2, 400, 20), "of": None}, "exponential moving average"),
    "rsi": ({"period": (2, 100, 14)}, "RSI"),
    "atr": ({"period": (2, 100, 14)}, "ATR (average range)"),
    "adx": ({"period": (2, 100, 14)}, "ADX (trend strength)"),
    "macd": ({"fast": (2, 100, 12), "slow": (3, 200, 26), "signal": (2, 100, 9)}, "MACD line"),
    "macd_signal": ({"fast": (2, 100, 12), "slow": (3, 200, 26), "signal": (2, 100, 9)}, "MACD signal line"),
    "macd_hist": ({"fast": (2, 100, 12), "slow": (3, 200, 26), "signal": (2, 100, 9)}, "MACD histogram"),
    "bb_upper": ({"period": (2, 200, 20), "mult": (0.5, 5.0, 2.0)}, "upper Bollinger Band"),
    "bb_middle": ({"period": (2, 200, 20), "mult": (0.5, 5.0, 2.0)}, "middle Bollinger Band"),
    "bb_lower": ({"period": (2, 200, 20), "mult": (0.5, 5.0, 2.0)}, "lower Bollinger Band"),
    "highest": ({"period": (2, 400, 20), "of": None}, "highest"),
    "lowest": ({"period": (2, 400, 20), "of": None}, "lowest"),
    "stoch_k": ({"period": (2, 100, 14), "smooth": (1, 20, 3)}, "Stochastic %K"),
    "stoch_d": ({"period": (2, 100, 14), "smooth": (1, 20, 3)}, "Stochastic %D"),
    "plus_di": ({"period": (2, 100, 14)}, "+DI (buying pressure)"),
    "minus_di": ({"period": (2, 100, 14)}, "-DI (selling pressure)"),
    "bb_width": ({"period": (2, 200, 20), "mult": (0.5, 5.0, 2.0)}, "Bollinger Band width (%)"),
    "atr_pct": ({"period": (2, 100, 14)}, "ATR as % of price"),
    "roc": ({"period": (1, 400, 10)}, "% change over the last candles"),
    "range_pos": ({"period": (2, 400, 20)}, "position in the recent range (0 = low, 100 = high)"),
    "zscore": ({"period": (2, 200, 20)}, "distance from the average in standard deviations"),
    "atr_rank": ({"period": (2, 100, 14), "lookback": (20, 500, 100)}, "volatility rank (0-100)"),
    "bbw_rank": ({"period": (2, 200, 20), "lookback": (20, 500, 120)}, "squeeze rank (0-100, low = tight)"),
    "hour": ({}, "hour of the day (UTC)"),
    "weekday": ({}, "day of the week (0 = Monday)"),
}
OF_DEFAULT = {"sma": "close", "ema": "close", "highest": "high", "lowest": "low"}
PRICE_FIELDS = ("open", "high", "low", "close")
MAX_SHIFT = 50
MAX_CONDITIONS = 8

STOP_TYPES = {"atr": {"period": (2, 100, 14), "mult": (0.2, 10.0, 1.5)}, "percent": {"value": (0.05, 50.0, 2.0)},
              "pips": {"value": (1, 5000, 30)}, "swing": {"lookback": (2, 200, 10)}}
TARGET_TYPES = {"r_multiple": {"value": (0.2, 20.0, 2.0)}, "atr": {"period": (2, 100, 14), "mult": (0.2, 20.0, 3.0)},
                "percent": {"value": (0.05, 200.0, 4.0)}, "pips": {"value": (1, 10000, 60)}, "none": {}}
TRAIL_TYPES = {"atr": {"period": (2, 100, 14), "mult": (0.2, 10.0, 2.0)}, "percent": {"value": (0.05, 50.0, 1.0)}}
TIMEFRAMES = {"1h": "1 hour", "4h": "4 hours", "1day": "1 day"}


class RuleError(ValueError):
    pass


def _num(v, lo, hi, name: str, integer: bool) -> float | int:
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise RuleError(f"{name} must be a number.") from None
    if math.isnan(f) or f < lo or f > hi:
        raise RuleError(f"{name} must be between {lo:g} and {hi:g}.")
    if integer:
        if abs(f - round(f)) > 1e-9:
            raise RuleError(f"{name} must be a whole number.")
        return int(round(f))
    return round(f, 6)


def _operand(o) -> dict:
    if not isinstance(o, dict):
        raise RuleError("Each side of a condition must be an indicator or a number.")
    if "value" in o and "ind" not in o:
        return {"value": _num(o["value"], -1e12, 1e12, "Number", False)}
    ind = o.get("ind")
    if ind not in OPERANDS:
        raise RuleError(f"The Lab has no building block called '{str(ind)[:40]}'.")
    spec, _ = OPERANDS[ind]
    out: dict = {"ind": ind}
    for k, rng in spec.items():
        if k == "of":
            of = o.get("of") or OF_DEFAULT[ind]
            if of not in PRICE_FIELDS:
                raise RuleError(f"'{of}' isn't a price (use open, high, low or close).")
            out["of"] = of
        else:
            lo, hi, default = rng
            out[k] = _num(o.get(k, default), lo, hi, f"{OPERANDS[ind][1]} {k}", isinstance(default, int))
    if ind.startswith("macd") and out["fast"] >= out["slow"]:
        raise RuleError("For MACD the fast setting must be smaller than the slow setting.")
    shift = o.get("shift", 0) or 0
    out["shift"] = _num(shift, 0, MAX_SHIFT, "Bars ago", True)
    return out


def _condition(c) -> dict:
    if not isinstance(c, dict):
        raise RuleError("A condition is broken.")
    op = c.get("op")
    if op not in OPS:
        raise RuleError(f"'{str(op)[:20]}' isn't a comparison the Lab knows.")
    left, right = _operand(c.get("left")), _operand(c.get("right"))
    if "value" in left and "value" in right:
        raise RuleError("A condition can't compare two fixed numbers.")
    if op.startswith("crosses") and ("ind" in left and left["ind"] in ("hour", "weekday")):
        raise RuleError("Time of day can't 'cross'. Use above or below.")
    return {"left": left, "op": op, "right": right}


def _group(g) -> dict | None:
    if g in (None, {}, []):
        return None
    if isinstance(g, list):
        g = {"all": g}
    if not isinstance(g, dict):
        raise RuleError("A set of conditions is broken.")
    all_ = [_condition(c) for c in (g.get("all") or [])]
    any_ = [_condition(c) for c in (g.get("any") or [])]
    if len(all_) + len(any_) > MAX_CONDITIONS:
        raise RuleError(f"At most {MAX_CONDITIONS} conditions per set.")
    if not all_ and not any_:
        return None
    return {"all": all_, "any": any_}


def _typed(d, types: dict, what: str, required: bool) -> dict | None:
    if d in (None, {}):
        if required:
            raise RuleError(f"The {what} is missing.")
        return None
    if not isinstance(d, dict) or d.get("type") not in types:
        raise RuleError(f"The {what} type isn't one the Lab knows.")
    out = {"type": d["type"]}
    for k, (lo, hi, default) in types[d["type"]].items():
        out[k] = _num(d.get(k, default), lo, hi, f"{what} {k}", isinstance(default, int))
    return out


def validate(raw: dict) -> dict:
    """Checks a rule set and returns a clean copy. Raises RuleError with a plain message."""
    if not isinstance(raw, dict):
        raise RuleError("The rules are not in the right shape.")
    direction = raw.get("direction")
    if direction not in ("long", "short", "both"):
        raise RuleError("Direction must be buy only (long), sell only (short) or both.")
    out: dict = {"direction": direction}
    for k in ("entry_long", "entry_short", "exit_long", "exit_short"):
        out[k] = _group(raw.get(k))
    if direction in ("long", "both") and not out["entry_long"]:
        raise RuleError("There is no rule for when to buy.")
    if direction in ("short", "both") and not out["entry_short"]:
        raise RuleError("There is no rule for when to sell short.")
    if direction == "long":
        out["entry_short"] = out["exit_short"] = None
    if direction == "short":
        out["entry_long"] = out["exit_long"] = None
    out["stop"] = _typed(raw.get("stop"), STOP_TYPES, "stop-loss", True)
    tgt = raw.get("target") or {"type": "none"}
    out["target"] = _typed(tgt, TARGET_TYPES, "take-profit", True)
    out["trailing"] = _typed(raw.get("trailing"), TRAIL_TYPES, "trailing stop", False)
    mb = raw.get("max_bars")
    out["max_bars"] = _num(mb, 1, 5000, "Most candles to hold", True) if mb not in (None, "", 0) else None
    has_exit = out["target"]["type"] != "none" or out["exit_long"] or out["exit_short"] or out["trailing"] or out["max_bars"]
    if not has_exit:
        raise RuleError("There is no way to take profit (no target, exit signal, trailing stop or time limit).")
    return out


def operand_key(o: dict) -> tuple | None:
    """Cache key for indicators.Book.series, or None for a fixed number."""
    if "value" in o:
        return None
    ind = o["ind"]
    spec, _ = OPERANDS[ind]
    if ind in ("sma", "ema", "highest", "lowest"):
        return (ind, o["period"], o["of"])
    return (ind, *[o[k] for k in spec])


def warmup(rules: dict) -> int:
    """Roughly how many candles the indicators need before they have values."""
    need = 1
    for cond in conditions(rules):
        for o in (cond["left"], cond["right"]):
            if "ind" in o:
                vals = [v for k, v in o.items() if k in ("period", "slow", "fast") and isinstance(v, int)]
                if "lookback" in o:
                    vals = [max(vals or [1]) + o["lookback"]]
                extra = o.get("signal", 0) if o["ind"].startswith("macd") else 0
                mult = 2 if o["ind"] == "adx" else 1
                need = max(need, (max(vals) if vals else 1) * mult + extra + o.get("shift", 0) + 2)
    for part in ("stop", "target", "trailing"):
        p = rules.get(part) or {}
        need = max(need, (p.get("period") or p.get("lookback") or 0) + 2)
    return need


def conditions(rules: dict) -> list[dict]:
    out = []
    for k in ("entry_long", "entry_short", "exit_long", "exit_short"):
        g = rules.get(k)
        if g:
            out += g["all"] + g["any"]
    return out


# ------------------------------------------------------------ plain words

def _o(o: dict) -> str:
    if "value" in o:
        return f"{o['value']:g}"
    ind = o["ind"]
    label = OPERANDS[ind][1]
    if ind in PRICE_FIELDS:
        s = f"the {label}"
    elif ind in ("sma", "ema"):
        s = f"the {o['period']}-candle {label}" + (f" of the {o['of']}" if o["of"] != "close" else "")
    elif ind in ("highest", "lowest"):
        s = f"the {label} {o['of']} of the last {o['period']} candles"
    elif ind in ("rsi", "atr", "adx"):
        s = f"{label} ({o['period']})"
    elif ind.startswith("macd"):
        s = f"the {label} ({o['fast']}, {o['slow']}, {o['signal']})"
    elif ind.startswith("bb_"):
        s = f"the {label} ({o['period']}, {o['mult']:g})"
    elif ind in ("plus_di", "minus_di", "atr_pct", "zscore"):
        s = f"{label} ({o['period']})"
    elif ind == "roc":
        s = f"the % change over the last {o['period']} candles"
    elif ind == "range_pos":
        s = f"the position in the last {o['period']} candles' range (0 = low, 100 = high)"
    elif ind == "bb_width":
        s = f"the {label} ({o['period']}, {o['mult']:g})"
    elif ind in ("atr_rank", "bbw_rank"):
        s = f"the {label} ({o['period']}, over {o['lookback']} candles)"
    elif ind.startswith("stoch"):
        s = f"{label} ({o['period']}, {o['smooth']})"
    else:
        s = f"the {label}"
    sh = o.get("shift", 0)
    if sh:
        s += f" {sh} candle{'s' if sh > 1 else ''} ago"
    return s


def describe_condition(c: dict) -> str:
    return f"{_o(c['left'])} {OPS[c['op']]} {_o(c['right'])}"


def _group_text(g: dict | None) -> list[str]:
    if not g:
        return []
    lines = [describe_condition(c) for c in g["all"]]
    if g["any"]:
        lines.append("at least one of: " + "; or ".join(describe_condition(c) for c in g["any"]))
    return lines


def _stop_text(s: dict) -> str:
    return {"atr": lambda: f"{s.get('mult', 0):g} × ATR ({s.get('period')}) away from the entry price",
            "percent": lambda: f"{s.get('value', 0):g}% away from the entry price",
            "pips": lambda: f"{s.get('value', 0):g} pips away from the entry price",
            "swing": lambda: f"beyond the lowest low (for buys) or highest high (for sells) of the last {s.get('lookback')} candles"}[s["type"]]()


def _target_text(t: dict) -> str:
    return {"r_multiple": lambda: f"{t['value']:g} times the stop-loss distance (reward to risk {t['value']:g} : 1)",
            "atr": lambda: f"{t['mult']:g} × ATR ({t['period']}) away from the entry price",
            "percent": lambda: f"{t['value']:g}% away from the entry price",
            "pips": lambda: f"{t['value']:g} pips away from the entry price",
            "none": lambda: "no fixed target"}[t["type"]]()


def describe(rules: dict) -> dict:
    """The rule set in plain sentences, for the page and for the AI tools."""
    d = rules["direction"]
    out = {"direction": {"long": "Buy only", "short": "Sell (short) only", "both": "Buy and sell (short)"}[d],
           "buy_when": _group_text(rules.get("entry_long")), "sell_short_when": _group_text(rules.get("entry_short")),
           "exit_buy_when": _group_text(rules.get("exit_long")), "exit_short_when": _group_text(rules.get("exit_short")),
           "stop_loss": "Stop-loss " + _stop_text(rules["stop"]) + ".",
           "take_profit": "Take profit at " + _target_text(rules["target"]) + ".",
           "trailing": ("Trailing stop " + _stop_text(rules["trailing"]) + ", moving only in your favour.") if rules.get("trailing") else None,
           "time_limit": f"Close after {rules['max_bars']} candles if still open." if rules.get("max_bars") else None,
           "timing": "Signals are checked when a candle closes; trades start at the next candle's opening price."}
    return out


# ------------------------------------------------------- settings to tune

def tunable(rules: dict, limit: int = 2) -> list[tuple[str, float]]:
    """The settings the walk-forward test may adjust: first the indicator lengths used in
    entry rules (each distinct value once), then the stop and target sizes."""
    found: list[tuple[str, float]] = []
    for k in ("entry_long", "entry_short"):
        g = rules.get(k)
        for c in (g["all"] + g["any"]) if g else []:
            for o in (c["left"], c["right"]):
                if "ind" in o:
                    for f in ("period",):
                        if f in o and ("period", o[f]) not in found:
                            found.append(("period", o[f]))
    for part, field in (("stop", "mult"), ("stop", "value"), ("target", "value"), ("target", "mult")):
        p = rules.get(part) or {}
        if field in p and (f"{part}.{field}", p[field]) not in found:
            found.append((f"{part}.{field}", p[field]))
    return found[:limit]


def label_for(name: str) -> str:
    """Plain name of a setting the walk-forward test may adjust."""
    return {"period": "length", "stop.mult": "stop size (× ATR)", "stop.value": "stop size", "target.value": "target size",
            "target.mult": "target size (× ATR)"}.get(name, name)


def _scaled(v: float, f: float, integer: bool) -> float:
    return max(2, int(round(v * f))) if integer else round(v * f, 4)


def variants(rules: dict, limit: int = 2) -> list[tuple[dict, dict]]:
    """Up to 9 versions of the rules: each tuned setting at 75%, 100% and 125%.
    Returns (rules, {setting: value}) with the original first."""
    params = tunable(rules, limit)
    combos: list[dict] = [{}]
    for name, val in params:
        integer = name == "period"
        vals = []
        for f in (1.0, 0.75, 1.25):
            nv = _scaled(val, f, integer)
            if nv not in vals:
                vals.append(nv)
        combos = [{**c, (name, val): nv} for c in combos for nv in vals]
    out = []
    for combo in combos:
        r = copy.deepcopy(rules)
        for (name, old), new in combo.items():
            if name == "period":
                for c in conditions(r):
                    for o in (c["left"], c["right"]):
                        if o.get("period") == old:
                            o["period"] = new
            else:
                part, field = name.split(".")
                r[part][field] = new
        try:
            r = validate(r)
        except RuleError:
            continue
        label = {f"{label_for(n)} {old:g}": new for (n, old), new in combo.items()}
        out.append((r, label))
    return out
