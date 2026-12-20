"""The Strategy Lab's test engine. Plain Python, no AI, same input → same output.

How a test works (no peeking at the future):
- Signals are checked when a candle closes. A trade starts at the NEXT candle's open.
- Stop-loss and take-profit are checked against each candle's high and low. If both
  could have been hit inside the same candle, we assume the stop-loss came first.
- If price jumps past the stop between candles (a gap), the trade closes at the worse
  opening price, not at the stop.
- Exit signals and time limits close the trade at the next candle's open.
- Every trade pays the spread, fees and slippage, plus an overnight fee if one is set.
- Each trade risks a set % of the account at the stop-loss. A trade that is smaller
  than the broker's smallest size is skipped and counted. No leverage unless allowed.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from statistics import median
from typing import Callable

from app.strategy import indicators, rules as R

MIN_TRADES = 30          # fewer than this is too few to judge
PROFIT_FACTOR_MIN = 1.2  # wins must be at least 1.2× losses (money)
OOS_SHARE = 0.30         # the last 30% of the data is kept unseen
OOS_MIN_TRADES = 10
WF_BLOCKS = 8            # walk-forward: the data is cut into 8 pieces; pieces 3–8 are tested
WF_PASS_WINDOWS = 4      # must make money in at least 4 of the 6 tested pieces
WF_TRAIN_MIN_TRADES = 5
MC_RUNS = 1000
CURVE_POINTS = 400


@dataclass
class Setup:
    start_money: float
    risk_pct: float
    spread_pct: float
    fee_pct: float
    slippage_pct: float
    overnight_pct: float
    min_kind: str            # "units" | "money"
    min_value: float
    pip: float
    max_leverage: float = 1.0
    q2usd: Callable[[int], float] = field(default=lambda i: 1.0)  # quote currency → USD at bar i

    @property
    def round_trip_pct(self) -> float:
        return self.spread_pct + self.fee_pct + 2 * self.slippage_pct


# ------------------------------------------------------------ conditions

def _compile_side(book: indicators.Book, o: dict):
    key = R.operand_key(o)
    if key is None:
        v = float(o["value"])
        return lambda i: v
    s, sh = book.series(key), o.get("shift", 0)

    def get(i: int):
        j = i - sh
        return s[j] if 0 <= j < len(s) else None
    return get


def _compile_condition(book: indicators.Book, c: dict):
    left, right, op = _compile_side(book, c["left"]), _compile_side(book, c["right"]), c["op"]

    def test(i: int) -> bool:
        a, b = left(i), right(i)
        if a is None or b is None:
            return False
        if op == "gt":
            return a > b
        if op == "lt":
            return a < b
        if op == "gte":
            return a >= b
        if op == "lte":
            return a <= b
        pa, pb = left(i - 1), right(i - 1)
        if pa is None or pb is None:
            return False
        if op == "crosses_above":
            return a > b and pa <= pb
        return a < b and pa >= pb  # crosses_below
    return test


def _compile_group(book: indicators.Book, g: dict | None):
    if not g:
        return None
    alls = [_compile_condition(book, c) for c in g["all"]]
    anys = [_compile_condition(book, c) for c in g["any"]]
    return lambda i: all(t(i) for t in alls) and (not anys or any(t(i) for t in anys))


def _distance(book: indicators.Book, spec: dict, i: int, price: float, pip: float, side: int) -> float | None:
    """Price distance for a stop, target or trailing stop, using values known at bar i."""
    t = spec["type"]
    if t == "atr":
        a = book.series(("atr", spec["period"]))[i]
        return None if a is None else a * spec["mult"]
    if t == "percent":
        return price * spec["value"] / 100
    if t == "pips":
        return spec["value"] * pip
    if t == "swing":
        n = spec["lookback"]
        if i - n + 1 < 0:
            return None
        level = min(book.low[i - n + 1:i + 1]) if side > 0 else max(book.high[i - n + 1:i + 1])
        d = (price - level) * side
        return d if d > 0 else -1.0  # -1: the swing level is on the wrong side
    return None


# ------------------------------------------------------------ simulation

def simulate(book: indicators.Book, rules: dict, setup: Setup, start: int | None = None) -> dict:
    n = len(book)
    first = max(start if start is not None else R.warmup(rules), 1)
    entry_long = _compile_group(book, rules.get("entry_long"))
    entry_short = _compile_group(book, rules.get("entry_short"))
    exit_long = _compile_group(book, rules.get("exit_long"))
    exit_short = _compile_group(book, rules.get("exit_short"))
    stop_spec, target_spec, trail_spec = rules["stop"], rules["target"], rules.get("trailing")
    max_bars = rules.get("max_bars")
    times = book.time
    dts = book.datetimes()

    equity = setup.start_money
    trades: list[dict] = []
    skipped = {"too_small": 0, "bad_stop": 0, "both_signals": 0, "no_indicator": 0}
    pos: dict | None = None
    pending_entry: tuple[int, int] | None = None  # (side, signal bar)
    pending_exit: str | None = None
    ruined = False

    def close_trade(i: int, price: float, reason: str) -> None:
        nonlocal pos, equity, ruined
        p = pos
        side = p["side"]
        nights = max(0, (dts[i].date() - dts[p["i"]].date()).days)
        cost_price = p["entry"] * (setup.round_trip_pct + setup.overnight_pct * nights) / 100
        gross_r = (price - p["entry"]) * side / p["dist"]
        cost_r = cost_price / p["dist"]
        net_r = gross_r - cost_r
        pnl = net_r * p["risk_money"]
        equity += pnl
        trades.append({"i": p["i"], "exit_i": i, "entry_time": times[p["i"]], "exit_time": times[i],
                       "side": "buy" if side > 0 else "sell", "entry": p["entry"], "exit": price, "stop": p["stop0"],
                       "target": p["target"], "units": p["units"], "risk_pct": round(p["risk_money"] / p["equity_before"] * 100, 4),
                       "gross_r": gross_r, "cost_r": cost_r, "net_r": net_r, "pnl": pnl, "equity": equity,
                       "reason": reason, "bars": i - p["i"] + 1, "nights": nights})
        pos = None
        if equity <= 0:
            ruined = True

    for i in range(first, n):
        o, h, lo, c = book.open[i], book.high[i], book.low[i], book.close[i]
        # a) an exit decided at the last close happens at this open
        if pos and pending_exit:
            close_trade(i, o, pending_exit)
            pending_exit = None
        if ruined:
            break
        # b) an entry decided at the last close happens at this open
        if pending_entry and not pos:
            side, sig = pending_entry
            pending_entry = None
            dist = _distance(book, stop_spec, sig, o, setup.pip, side)
            if dist is None:
                skipped["no_indicator"] += 1
            elif dist <= 0:
                skipped["bad_stop"] += 1
            else:
                q = setup.q2usd(i)
                risk_money = equity * setup.risk_pct / 100
                units = risk_money / (dist * q)
                cap = equity * setup.max_leverage / (o * q)
                if units > cap:
                    units = cap
                    risk_money = units * dist * q
                ok = units >= setup.min_value if setup.min_kind == "units" else units * o * q >= setup.min_value
                if not ok:
                    skipped["too_small"] += 1
                else:
                    stop = o - side * dist
                    target = None
                    if target_spec["type"] == "r_multiple":
                        target = o + side * dist * target_spec["value"]
                    elif target_spec["type"] != "none":
                        td = _distance(book, target_spec, sig, o, setup.pip, side)
                        target = o + side * td if td and td > 0 else None
                    pos = {"side": side, "i": i, "entry": o, "dist": dist, "stop": stop, "stop0": stop, "target": target,
                           "units": units, "risk_money": risk_money * 1.0, "equity_before": equity}
        # c) stop-loss and take-profit inside this candle (stop first if both)
        if pos:
            side, stop, target = pos["side"], pos["stop"], pos["target"]
            later = i > pos["i"]
            if side > 0:
                if later and o <= stop:
                    close_trade(i, o, "stop-loss (price gapped past it)")
                elif lo <= stop:
                    close_trade(i, stop, "stop-loss" if stop == pos["stop0"] else "trailing stop")
                elif target is not None and later and o >= target:
                    close_trade(i, o, "take-profit")
                elif target is not None and h >= target:
                    close_trade(i, target, "take-profit")
            else:
                if later and o >= stop:
                    close_trade(i, o, "stop-loss (price gapped past it)")
                elif h >= stop:
                    close_trade(i, stop, "stop-loss" if stop == pos["stop0"] else "trailing stop")
                elif target is not None and later and o <= target:
                    close_trade(i, o, "take-profit")
                elif target is not None and lo <= target:
                    close_trade(i, target, "take-profit")
            if ruined:
                break
        # d) at this close: time limit, exit signal, trailing stop
        if pos and i < n - 1:
            side = pos["side"]
            if max_bars and i - pos["i"] + 1 >= max_bars:
                pending_exit = "time limit"
            elif side > 0 and exit_long and exit_long(i):
                pending_exit = "exit signal"
            elif side < 0 and exit_short and exit_short(i):
                pending_exit = "exit signal"
            if trail_spec and not pending_exit:
                td = _distance(book, trail_spec, i, c, setup.pip, side)
                if td and td > 0:
                    new = c - side * td
                    if (new - pos["stop"]) * side > 0:
                        pos["stop"] = new
        # e) a new entry signal at this close
        if not pos and not pending_entry and i < n - 1:
            buy = bool(entry_long and entry_long(i))
            sell = bool(entry_short and entry_short(i))
            if buy and sell:
                skipped["both_signals"] += 1
            elif buy or sell:
                pending_entry = (1 if buy else -1, i)
    if pos and not ruined:
        close_trade(n - 1, book.close[n - 1], "still open at the end of the data")
    return {"trades": trades, "skipped": skipped, "ruined": ruined, "first_bar": first}


# --------------------------------------------------------------- results

def _replay(trades: list[dict], start_money: float, cost_mult: float = 1.0, use_gross: bool = False) -> list[float]:
    """Money after each trade when the trades are taken in order from start_money,
    each risking the same % it risked in the full test."""
    eq, out = start_money, []
    for t in trades:
        r = t["gross_r"] if use_gross else t["gross_r"] - t["cost_r"] * cost_mult
        eq = eq * (1 + t["risk_pct"] / 100 * r)
        out.append(eq)
        if eq <= 0:
            break
    return out


def _drawdown(curve: list[float], start: float) -> float:
    peak, worst = start, 0.0
    for v in curve:
        peak = max(peak, v)
        worst = max(worst, (peak - v) / peak * 100 if peak > 0 else 100.0)
    return worst


def summary(trades: list[dict], start_money: float) -> dict:
    """Numbers for a list of trades, started from start_money."""
    n = len(trades)
    if n == 0:
        return {"trades": 0, "net_profit": 0.0, "return_pct": 0.0, "win_rate_pct": None, "profit_factor": None,
                "expectancy_r": None, "avg_win_r": None, "avg_loss_r": None, "max_drawdown_pct": 0.0,
                "longest_losing_streak": 0, "avg_bars_held": None, "return_without_costs_pct": 0.0, "costs_paid": 0.0,
                "wins": 0, "losses": 0}
    curve = _replay(trades, start_money)
    gross_curve = _replay(trades, start_money, use_gross=True)
    eq, won, lost, costs = start_money, 0.0, 0.0, 0.0
    for t in trades:
        risk_money = eq * t["risk_pct"] / 100
        pnl = risk_money * t["net_r"]
        costs += risk_money * t["cost_r"]
        if pnl > 0:
            won += pnl
        else:
            lost -= pnl
        eq += pnl
    wins = [t["net_r"] for t in trades if t["net_r"] > 0]
    losses = [t["net_r"] for t in trades if t["net_r"] <= 0]
    streak = best = 0
    for t in trades:
        streak = streak + 1 if t["net_r"] <= 0 else 0
        best = max(best, streak)
    final = curve[-1] if curve else start_money
    return {
        "trades": n, "wins": len(wins), "losses": len(losses),
        "net_profit": round(final - start_money, 2),
        "return_pct": round((final / start_money - 1) * 100, 2),
        "win_rate_pct": round(len(wins) / n * 100, 1),
        "profit_factor": round(won / lost, 2) if lost > 0 else (None if won == 0 else 99.0),
        "expectancy_r": round(sum(t["net_r"] for t in trades) / n, 3),
        "avg_win_r": round(sum(wins) / len(wins), 2) if wins else None,
        "avg_loss_r": round(sum(losses) / len(losses), 2) if losses else None,
        "max_drawdown_pct": round(_drawdown(curve, start_money), 2),
        "longest_losing_streak": best,
        "avg_bars_held": round(sum(t["bars"] for t in trades) / n, 1),
        "return_without_costs_pct": round(((gross_curve[-1] if gross_curve else start_money) / start_money - 1) * 100, 2),
        "costs_paid": round(costs, 2),
    }


def _curve_points(book: indicators.Book, trades: list[dict], start_money: float) -> list[dict]:
    pts = [{"t": book.time[trades[0]["i"]] if trades else book.time[0], "v": round(start_money, 2)}]
    eq = _replay(trades, start_money)
    pts += [{"t": t["exit_time"], "v": round(v, 2)} for t, v in zip(trades, eq)]
    if len(pts) > CURVE_POINTS:
        step = len(pts) / CURVE_POINTS
        keep = sorted({int(k * step) for k in range(CURVE_POINTS)} | {len(pts) - 1})
        pts = [pts[k] for k in keep]
    return pts


def walk_forward(book: indicators.Book, rules: dict, setup: Setup, first: int) -> dict:
    """Cuts the data into 8 pieces. For each of the last 6 pieces it picks, from up to 9 nearby
    settings, the one that did best on ALL the data BEFORE that piece, then tests it on the piece.
    The pieces it is tested on were never used to choose the settings."""
    n = len(book)
    variants = R.variants(rules)
    runs = [(label, simulate(book, r, setup, start=first)["trades"]) for r, label in variants]
    size = (n - first) / WF_BLOCKS
    windows, joined = [], []
    for b in range(2, WF_BLOCKS):
        lo_i, hi_i = first + int(b * size), (first + int((b + 1) * size)) if b < WF_BLOCKS - 1 else n
        best_k, best_score = 0, None
        for k, (_, trs) in enumerate(runs):
            train = [t for t in trs if t["exit_i"] < lo_i]  # only trades already FINISHED before the piece starts
            if len(train) < WF_TRAIN_MIN_TRADES:
                continue
            score = sum(t["net_r"] for t in train)
            if best_score is None or score > best_score + 1e-9:
                best_k, best_score = k, score
        test = [t for t in runs[best_k][1] if lo_i <= t["i"] < hi_i]
        s = summary(test, setup.start_money)
        windows.append({"piece": b + 1, "from": book.time[lo_i], "to": book.time[hi_i - 1], "settings": runs[best_k][0] or {"as written": True},
                        "trades": s["trades"], "return_pct": s["return_pct"], "net_r": round(sum(t["net_r"] for t in test), 2),
                        "profitable": s["net_profit"] > 0})
        joined += test
    total = summary(joined, setup.start_money)
    good = sum(1 for w in windows if w["profitable"])
    return {"windows": windows, "combined": total, "profitable_windows": good, "settings_tried": len(variants),
            "tuned": [f"{R.label_for(name)} {old:g}" for name, old in R.tunable(rules)],
            "passed": total["net_profit"] > 0 and good >= WF_PASS_WINDOWS}


def monte_carlo(trades: list[dict], start_money: float, seed: int, runs: int = MC_RUNS) -> dict | None:
    """Draws the same number of trades at random from the real trades (some twice, some not at all),
    1,000 times. Shows how different the results could have been with a different run of luck."""
    if len(trades) < 5:
        return None
    rng = random.Random(seed)
    pairs = [(t["risk_pct"] / 100, t["net_r"]) for t in trades]
    rets, dds, streaks = [], [], []
    for _ in range(runs):
        eq, peak, dd, streak, worst = start_money, start_money, 0.0, 0, 0
        for _ in range(len(pairs)):
            frac, r = pairs[rng.randrange(len(pairs))]
            eq *= 1 + frac * r
            if eq <= 0:
                eq, dd = 0.0, 100.0
                break
            peak = max(peak, eq)
            dd = max(dd, (peak - eq) / peak * 100)
            streak = streak + 1 if r <= 0 else 0
            worst = max(worst, streak)
        rets.append((eq / start_money - 1) * 100)
        dds.append(dd)
        streaks.append(worst)
    rets.sort(), dds.sort(), streaks.sort()

    def pct(xs, p):
        return round(xs[min(len(xs) - 1, int(p / 100 * len(xs)))], 2)
    lo, hi = rets[0], rets[-1]
    bins = 20
    width = (hi - lo) / bins if hi > lo else 1.0
    hist = [0] * bins
    for v in rets:
        hist[min(bins - 1, int((v - lo) / width))] += 1
    return {"runs": runs, "return_pct": {"worst_5": pct(rets, 5), "middle": round(median(rets), 2), "best_5": pct(rets, 95)},
            "max_drawdown_pct": {"middle": round(median(dds), 2), "bad_5": pct(dds, 95)},
            "losing_streak": {"middle": int(median(streaks)), "bad_5": int(pct(streaks, 95))},
            "chance_of_loss_pct": round(sum(1 for v in rets if v < 0) / runs * 100, 1),
            "chance_drop_5_pct": round(sum(1 for v in dds if v >= 5) / runs * 100, 1),
            "chance_drop_10_pct": round(sum(1 for v in dds if v >= 10) / runs * 100, 1),
            "histogram": {"from": round(lo, 2), "width": round(width, 4), "counts": hist}}


def gates(full: dict, oos: dict, wf: dict, double_cost_return: float, costs_ok: bool) -> dict:
    """The four Lab checks, decided by code. These fill checks 2–5 on the strategy form."""
    out = {}
    n, pf = full["trades"], full["profit_factor"]
    if n < MIN_TRADES:
        out["backtest"] = {"status": "not_passed", "note": f"Only {n} trades. At least {MIN_TRADES} are needed to judge a strategy."}
    elif full["net_profit"] <= 0:
        out["backtest"] = {"status": "not_passed", "note": f"Lost money over {n} trades after costs ({full['return_pct']:+.2f}%)."}
    elif pf is None or pf < PROFIT_FACTOR_MIN:
        out["backtest"] = {"status": "not_passed", "note": f"Made {full['return_pct']:+.2f}% but won only ${pf or 0:.2f} for every $1 lost (needs ${PROFIT_FACTOR_MIN:.2f})."}
    else:
        out["backtest"] = {"status": "passed", "note": f"{n} trades, {full['return_pct']:+.2f}% after costs, ${pf:.2f} won for every $1 lost."}
    if not costs_ok:
        out["costs"] = {"status": "not_passed", "note": "Costs were set lower than normal for this market, so this check can't pass."}
    elif n == 0:
        out["costs"] = {"status": "not_passed", "note": "No trades, so costs couldn't be checked."}
    elif full["net_profit"] <= 0:
        out["costs"] = {"status": "not_passed", "note": f"Loses money once normal costs are paid. Before costs: {full['return_without_costs_pct']:+.2f}%; after: {full['return_pct']:+.2f}%."}
    else:
        out["costs"] = {"status": "passed", "note": f"Still in profit after normal costs ({full['return_pct']:+.2f}%). With double costs: {double_cost_return:+.2f}%."}
    if oos["trades"] < OOS_MIN_TRADES:
        out["out_of_sample"] = {"status": "not_passed", "note": f"Only {oos['trades']} trades in the unseen last 30% (needs {OOS_MIN_TRADES})."}
    elif oos["net_profit"] <= 0:
        out["out_of_sample"] = {"status": "not_passed", "note": f"Lost money on the unseen last 30% of the data ({oos['return_pct']:+.2f}%)."}
    else:
        out["out_of_sample"] = {"status": "passed", "note": f"Made money on the unseen last 30%: {oos['trades']} trades, {oos['return_pct']:+.2f}%."}
    c = wf["combined"]
    if wf["passed"]:
        out["walk_forward"] = {"status": "passed", "note": f"Made money in {wf['profitable_windows']} of 6 unseen pieces, {c['return_pct']:+.2f}% overall."}
    else:
        why = "lost money overall" if c["net_profit"] <= 0 else f"made money in only {wf['profitable_windows']} of 6 pieces (needs {WF_PASS_WINDOWS})"
        out["walk_forward"] = {"status": "not_passed", "note": f"Walk-forward {why} ({c['trades']} trades, {c['return_pct']:+.2f}%)."}
    return out


def verdict(g: dict, full: dict, mc: dict | None) -> dict:
    passed = [k for k, v in g.items() if v["status"] == "passed"]
    if full["trades"] < MIN_TRADES:
        code, text = "too_few_trades", (f"Too few trades to judge ({full['trades']} of the {MIN_TRADES} needed). "
                                        "Try more history, a shorter timeframe, or another market.")
    elif len(passed) == 4:
        code, text = "passed", ("Passed all four lab checks. That is a good sign, not a promise: "
                                "the next step is paper trading with fake money (Phase 7).")
    elif g["backtest"]["status"] != "passed":
        code, text = "failed", "Failed: over the whole test it did not make enough money after costs."
    else:
        code, text = "mixed", (f"Mixed: it passed {len(passed)} of 4 checks. "
                               "It made money on past data, but not in a way that held up on data it hadn't seen.")
    if mc and mc["chance_of_loss_pct"] >= 25 and code in ("passed", "mixed"):
        text += f" Warning: in {mc['chance_of_loss_pct']:.0f}% of the 1,000 random re-runs it lost money."
    return {"code": code, "text": text}


def run_all(book: indicators.Book, rules: dict, setup: Setup, seed: int, costs_ok: bool, trades_cap: int = 3000) -> dict:
    """Every test for one strategy on one market and timeframe."""
    first = R.warmup(rules)
    if len(book) < first + 60:
        raise ValueError(f"Not enough price history: {len(book)} candles, and the rules need about {first + 60}.")
    main = simulate(book, rules, setup, start=first)
    trades = main["trades"]
    full = summary(trades, setup.start_money)
    split = first + int((len(book) - first) * (1 - OOS_SHARE))
    ins, outs = [t for t in trades if t["i"] < split], [t for t in trades if t["i"] >= split]
    full_is, oos = summary(ins, setup.start_money), summary(outs, setup.start_money)
    dbl = _replay(trades, setup.start_money, cost_mult=2.0)
    double_ret = round(((dbl[-1] if dbl else setup.start_money) / setup.start_money - 1) * 100, 2)
    wf = walk_forward(book, rules, setup, first)
    mc = monte_carlo(trades, setup.start_money, seed)
    g = gates(full, oos, wf, double_ret, costs_ok)
    years = max((book.datetimes()[-1] - book.datetimes()[first]).days / 365.25, 1 / 365)
    hold = (book.close[-1] / book.open[first] - 1) * 100
    reasons: dict[str, int] = {}
    for t in trades:
        reasons[t["reason"]] = reasons.get(t["reason"], 0) + 1
    public = [{k: (round(v, 6) if isinstance(v, float) else v) for k, v in t.items() if k not in ("i", "exit_i")} for t in trades[-trades_cap:]]
    warnings = []
    sk = main["skipped"]
    tried = len(trades) + sk["too_small"]
    if sk["too_small"] and tried and sk["too_small"] / tried >= 0.5:
        warnings.append(f"{sk['too_small']} of {tried} trades were skipped because they were smaller than the broker's smallest "
                        "trade at this account size. Try a larger starting amount to judge the strategy itself.")
    elif sk["too_small"]:
        warnings.append(f"{sk['too_small']} trades were skipped as too small for this account size.")
    if sk["bad_stop"]:
        warnings.append(f"{sk['bad_stop']} signals were skipped because the stop-loss level was on the wrong side of the price.")
    if main["ruined"]:
        warnings.append("The account ran out of money during the test.")
    if full["trades"] and full["trades"] / years < 6:
        warnings.append(f"Only about {full['trades'] / years:.1f} trades a year, so results move a lot with each trade.")
    return {
        "summary": full, "in_sample": full_is, "out_of_sample": oos,
        "out_of_sample_from": book.time[split] if split < len(book) else None,
        "double_cost_return_pct": double_ret, "buy_and_hold_pct": round(hold, 2),
        "trades_per_year": round(full["trades"] / years, 1), "years": round(years, 2),
        "exit_reasons": reasons, "skipped": sk, "walk_forward": wf, "monte_carlo": mc,
        "gates": g, "verdict": verdict(g, full, mc), "warnings": warnings,
        "equity_curve": _curve_points(book, trades, setup.start_money), "trades": public,
        "trades_total": len(trades), "data": {"candles": len(book), "from": book.time[0], "to": book.time[-1],
                                              "tested_from": book.time[first], "warmup_candles": first},
    }


def latest_signal(book: indicators.Book, rules: dict, pip: float) -> dict | None:
    """Live use (Phase 7): does the LAST closed candle give an entry signal? Same rules as the test engine:
    the stop and target are measured from that candle's close."""
    i = len(book) - 1
    if i < R.warmup(rules):
        return None
    el, es = _compile_group(book, rules.get("entry_long")), _compile_group(book, rules.get("entry_short"))
    buy, sell = bool(el and el(i)), bool(es and es(i))
    if buy == sell:
        return None
    side = 1 if buy else -1
    price = book.close[i]
    dist = _distance(book, rules["stop"], i, price, pip, side)
    if not dist or dist <= 0:
        return None
    t = rules["target"]
    if t["type"] == "r_multiple":
        target = price + side * dist * t["value"]
    elif t["type"] == "none":
        target = None
    else:
        td = _distance(book, t, i, price, pip, side)
        target = price + side * td if td and td > 0 else None
    return {"side": "buy" if side > 0 else "sell", "time": book.time[i], "price": price, "stop": price - side * dist,
            "target": target, "stop_distance": dist}
