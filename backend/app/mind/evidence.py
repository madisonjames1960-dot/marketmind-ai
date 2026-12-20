"""The evidence engine: what Market Mind has learned, and whether choosing by market type really helps.

For one market and timeframe:
1. Every candle gets a market type (regime.py), using only earlier candles.
2. Every strategy setting in the library is tested over the whole history with the Strategy Lab's own engine
   (same costs, next-candle entries, stop-first rule). Each trade is tagged with the market type at the
   candle that gave the signal.
3. Walk-forward test: the history is cut into WF_BLOCKS pieces. For each of the last WF_TESTED pieces, the
   choice table (choose.table) is built ONLY from trades that had finished before that piece started, and
   then used, unchanged, to trade that piece: on every signal, the market type at that candle decides which
   strategy may trade; one trade at a time; NO TRADE when nothing qualifies.
4. The same pieces are traded by simple baselines: each strategy on its own, the one strategy that looked best
   before each piece (a fair rival), buying and holding, and not trading.
5. A verdict: the adaptive engine counts as proven only if it made money after costs, held up with double
   costs, made money in most pieces, and beat the fair rival. Otherwise live trading from it stays off.
The final choice table, used live, is built from all finished trades."""
from __future__ import annotations

import math
from datetime import datetime

from app.market.universe import UNIVERSE_BY_SYMBOL
from app.mind import choose, regime
from app.strategy import costs, engine, indicators, rules as R

WF_BLOCKS = 8
WF_TESTED = 6
MIN_TEST_TRADES = 20
MIN_GOOD_PIECES = 4
PROFIT_FACTOR_MIN = 1.2
VERDICTS = {
    "proven": "Proven on unseen data: choosing by market type beat the fair rival after costs.",
    "not_better": "Made money on unseen data, but not clearly better than simply using the best single strategy.",
    "no_edge": "No edge on unseen data after costs.",
    "too_few_trades": "Too few trades on unseen data to judge.",
}


def long_only(symbol: str) -> bool:
    """Markets that the user's accounts can only buy (crypto exchanges; shares and funds in most apps)."""
    m = UNIVERSE_BY_SYMBOL[symbol]
    return m["asset_class"] in ("crypto", "stock", "etf") or (m["asset_class"] == "commodity" and symbol != "XAUUSD")


# ---------------------------------------------------------------- one trade per signal (for the walk-forward replay)

def signal_outcomes(book: indicators.Book, rules: dict, setup: engine.Setup, first: int) -> list[dict]:
    """The result of a trade started from EVERY entry signal, each on its own (the strategy's own open trade
    doesn't matter). Same mechanics as engine.simulate: enter at the next open, stop before target in the same
    candle, gaps fill at the open, exit signals and time limits at the next open, costs on every trade."""
    n = len(book)
    el, es = engine._compile_group(book, rules.get("entry_long")), engine._compile_group(book, rules.get("entry_short"))
    xl, xs = engine._compile_group(book, rules.get("exit_long")), engine._compile_group(book, rules.get("exit_short"))
    stop_spec, target_spec, trail_spec, max_bars = rules["stop"], rules["target"], rules.get("trailing"), rules.get("max_bars")
    dts = book.datetimes()
    out = []
    for sig in range(max(first, 1), n - 1):
        buy, sell = bool(el and el(sig)), bool(es and es(sig))
        if buy == sell:
            continue
        side = 1 if buy else -1
        i = sig + 1
        o = book.open[i]
        dist = engine._distance(book, stop_spec, sig, o, setup.pip, side)
        if not dist or dist <= 0:
            continue
        stop0 = stop = o - side * dist
        if target_spec["type"] == "r_multiple":
            target = o + side * dist * target_spec["value"]
        elif target_spec["type"] == "none":
            target = None
        else:
            td = engine._distance(book, target_spec, sig, o, setup.pip, side)
            target = o + side * td if td and td > 0 else None
        exit_i, exit_p, reason, pending = None, None, None, None
        for j in range(i, n):
            jo, jh, jl, jc = book.open[j], book.high[j], book.low[j], book.close[j]
            if pending:
                exit_i, exit_p, reason = j, jo, pending
                break
            later = j > i
            if side > 0:
                if later and jo <= stop:
                    exit_i, exit_p, reason = j, jo, "stop-loss (gap)"
                elif jl <= stop:
                    exit_i, exit_p, reason = j, stop, "stop-loss"
                elif target is not None and later and jo >= target:
                    exit_i, exit_p, reason = j, jo, "take-profit"
                elif target is not None and jh >= target:
                    exit_i, exit_p, reason = j, target, "take-profit"
            else:
                if later and jo >= stop:
                    exit_i, exit_p, reason = j, jo, "stop-loss (gap)"
                elif jh >= stop:
                    exit_i, exit_p, reason = j, stop, "stop-loss"
                elif target is not None and later and jo <= target:
                    exit_i, exit_p, reason = j, jo, "take-profit"
                elif target is not None and jl <= target:
                    exit_i, exit_p, reason = j, target, "take-profit"
            if exit_i is not None:
                break
            if j < n - 1:
                if max_bars and j - i + 1 >= max_bars:
                    pending = "time limit"
                elif side > 0 and xl and xl(j):
                    pending = "exit signal"
                elif side < 0 and xs and xs(j):
                    pending = "exit signal"
                if trail_spec and not pending:
                    td = engine._distance(book, trail_spec, j, jc, setup.pip, side)
                    if td and td > 0:
                        new = jc - side * td
                        if (new - stop) * side > 0:
                            stop = new
        if exit_i is None:  # still open at the end of the data: not a finished trade, leave it out
            continue
        nights = max(0, (dts[exit_i].date() - dts[i].date()).days)
        cost_r = o * (setup.round_trip_pct + setup.overnight_pct * nights) / 100 / dist
        gross_r = (exit_p - o) * side / dist
        out.append({"i": i, "exit_i": exit_i, "side": side, "entry": o, "stop": stop0, "gross_r": gross_r, "cost_r": cost_r,
                    "net_r": gross_r - cost_r, "reason": reason})
    return out


# ---------------------------------------------------------------- helpers

def _placeable(t: dict, symbol: str, setup: engine.Setup, money: float, risk_pct: float) -> bool:
    """Could the user's account (money, risk %) place this trade at the broker's smallest size?"""
    ms = costs.min_size(symbol)
    dist = abs(t["entry"] - t["stop"])
    if dist <= 0:
        return False
    q = setup.q2usd(t["i"])
    units = money * risk_pct / 100 / (dist * q)
    return units >= ms["value"] if ms["kind"] == "units" else units * t["entry"] * q >= ms["value"]


def _tag(ts: list[dict], labels: list[tuple[str | None, float]]) -> None:
    for t in ts:
        reg, conf = labels[t["i"] - 1]
        t["regime"], t["conf"] = reg or regime.UNCLEAR, conf


def summarize(rs: list[float], cost_rs: list[float], risk_pct: float, start_money: float) -> dict:
    s = choose.stats(rs, cost_rs)
    eq = start_money
    for r in rs:
        eq *= 1 + risk_pct / 100 * r
    s["return_pct"] = round((eq / start_money - 1) * 100, 2)
    s["total_r_double_costs"] = round(sum(r - c for r, c in zip(rs, cost_rs)), 2) if rs else 0.0
    return s


# ---------------------------------------------------------------- the whole study

def study(book: indicators.Book, symbol: str, setup: engine.Setup, library: list[dict], risk_pct: float,
          start_money: float) -> dict:
    """library: [{"key", "strategy", "name", "family", "configs": [{"key", "label", "rules"}...]}]."""
    n = len(book)
    labels = regime.label_history(book)
    configs = [c for s in library for c in s["configs"]]
    first = max(regime.WARMUP, max(R.warmup(c["rules"]) for c in configs) + 1)
    if n - first < 400:
        raise ValueError(f"Only {max(0, n - first)} usable candles after the warm-up; Market Mind needs at least 400.")
    trades: dict[str, list[dict]] = {}
    signals: dict[str, list[dict]] = {}
    for c in configs:
        res = engine.simulate(book, c["rules"], setup, start=first)
        ts = [{"i": t["i"], "exit_i": t["exit_i"], "net_r": t["net_r"], "gross_r": t["gross_r"], "cost_r": t["cost_r"],
               "entry": t["entry"], "stop": t["stop"]} for t in res["trades"] if t["reason"] != "still open at the end of the data"]
        _tag(ts, labels)
        trades[c["key"]] = ts
        so = signal_outcomes(book, c["rules"], setup, first)
        _tag(so, labels)
        signals[c["key"]] = so
    regimes = list(regime.TYPES)

    # walk-forward
    size = (n - first) // WF_BLOCKS
    bounds = [(first + k * size, first + (k + 1) * size if k < WF_BLOCKS - 1 else n) for k in range(WF_BLOCKS)]
    tested = bounds[WF_BLOCKS - WF_TESTED:]
    adaptive: list[dict] = []
    fair: list[dict] = []
    pieces = []
    for (s0, s1) in tested:
        tab = choose.table(trades, regimes, cutoff=s0, keep=1)
        picks = {r: v["pick"] for r, v in tab.items() if v["pick"] and r not in regime.NO_TRADE_TYPES}
        busy_until, taken, skipped = -1, [], {"unclear": 0, "no_pick": 0}
        events = sorted((o["i"], k, o) for k, os_ in signals.items() for o in os_ if s0 <= o["i"] < s1)
        seen_bar = set()
        for i, key, o in events:
            if i <= busy_until:
                continue
            reg, conf = o["regime"], o["conf"]
            f = choose.size_factor(conf)
            if reg in regime.NO_TRADE_TYPES or f == 0:
                if i not in seen_bar:
                    skipped["unclear"] += 1
                seen_bar.add(i)
                continue
            if picks.get(reg) != key:
                continue
            taken.append({**o, "weight": f, "key": key})
            busy_until = o["exit_i"]
        # the fair rival: the one setting with the best record (all market types together) before this piece
        best_key, best_lower = None, None
        for key, ts in trades.items():
            st = choose.stats([t["net_r"] for t in ts if t["exit_i"] < s0])
            if st["trades"] >= choose.MIN_TRADES and (best_lower is None or st["lower_r"] > best_lower):
                best_key, best_lower = key, st["lower_r"]
        rival = [t for t in trades.get(best_key, []) if s0 <= t["i"] < s1] if best_key else []
        adaptive += taken
        fair += rival
        a_r = sum(t["net_r"] * t["weight"] for t in taken)
        pieces.append({"from": book.time[s0], "to": book.time[s1 - 1], "trades": len(taken), "total_r": round(a_r, 2),
                       "picks": picks, "rival": best_key, "rival_trades": len(rival),
                       "rival_total_r": round(sum(t["net_r"] for t in rival), 2)})

    t0, t1 = tested[0][0], n
    a_rs = [t["net_r"] * t["weight"] for t in adaptive]
    a_cs = [t["cost_r"] * t["weight"] for t in adaptive]
    result_adaptive = summarize(a_rs, a_cs, risk_pct, start_money)
    result_adaptive["good_pieces"] = sum(1 for p in pieces if p["total_r"] > 0)
    result_adaptive["placeable_pct"] = round(sum(1 for t in adaptive if _placeable(t, symbol, setup, start_money, risk_pct))
                                             / len(adaptive) * 100, 1) if adaptive else None
    result_adaptive["half_size_trades"] = sum(1 for t in adaptive if t["weight"] < 1)
    baselines = [{"key": "fair_rival", "name": "Best single strategy so far (fair rival)",
                  "note": "Before each piece, the one setting with the best record so far trades the whole piece.",
                  **summarize([t["net_r"] for t in fair], [t["cost_r"] for t in fair], risk_pct, start_money)}]
    by_strategy = []
    for s in library:
        c0 = s["configs"][0]["key"]
        ts = [t for t in trades[c0] if t0 <= t["i"] < t1]
        by_strategy.append({"key": s["key"], "name": s["name"], "family": s["family"],
                            **summarize([t["net_r"] for t in ts], [t["cost_r"] for t in ts], risk_pct, start_money)})
    hold = (book.close[n - 1] / book.open[t0] - 1) * 100 - setup.round_trip_pct
    baselines.append({"key": "buy_hold", "name": "Buy and hold", "note": "Price change over the same time, one trade's costs taken off. "
                      "Not risk-matched: it puts the whole account in the market.", "return_pct": round(hold, 2)})
    baselines.append({"key": "no_trade", "name": "No trading", "note": "Keeping the money.", "return_pct": 0.0, "total_r": 0.0, "trades": 0})
    best_single = max(by_strategy, key=lambda b: b.get("total_r", 0) or 0)
    v = verdict(result_adaptive, baselines[0])

    final = choose.table(trades, regimes)
    model = {}
    names = {c["key"]: c for c in configs}
    for reg, cell in final.items():
        model[reg] = {"pick": cell["pick"], "with_trades": cell["with_trades"],
                      "candidates": [{**c, "name": _config_name(names, library, c["key"])} for c in cell["candidates"]]}
        if reg in regime.NO_TRADE_TYPES:
            model[reg]["pick"] = None
    for reg in regime.NO_TRADE_TYPES:
        model[reg] = {"pick": None, "with_trades": 0, "candidates": [],
                      "always_no_trade": "Market Mind never trades when the market type is " + regime.LABELS[reg].lower() + "."}

    matrix = []
    for s in library:
        row = {"key": s["key"], "name": s["name"], "family": s["family"], "cells": {}}
        for reg in regimes:
            best = None
            for c in s["configs"]:
                ts = [t for t in trades[c["key"]] if t["regime"] == reg]
                st = choose.stats([t["net_r"] for t in ts])
                if st["trades"] and (best is None or (st.get("lower_r") or -9) > (best.get("lower_r") or -9)):
                    best = {**st, "config": c["label"]}
            row["cells"][reg] = best or {"trades": 0}
        matrix.append(row)

    counts: dict[str, int] = {}
    for lab, _c in labels[first:]:
        counts[lab or regime.UNCLEAR] = counts.get(lab or regime.UNCLEAR, 0) + 1
    return {
        "candles": n, "first_candle": book.time[0], "last_candle": book.time[n - 1], "usable_from": book.time[first],
        "test_from": book.time[t0], "configs": len(configs), "strategies": len(library),
        "adaptive": result_adaptive, "baselines": baselines, "by_strategy": by_strategy,
        "hindsight_best": {"key": best_single["key"], "name": best_single["name"], "total_r": best_single.get("total_r"),
                           "note": "Picked after seeing the results, so it is not a fair test. Shown only for comparison."},
        "pieces": pieces, "verdict": v, "model": model, "matrix": matrix,
        "regime_share": {k: round(c / max(1, n - first) * 100, 1) for k, c in sorted(counts.items(), key=lambda kv: -kv[1])},
        "regime_recent": _recent_share(labels, 100), "regime_check": regime.check_labels(book, labels),
        "trade_counts": {k: len(v) for k, v in trades.items()},
        "live_allowed": v["code"] == "proven",
    }


def _recent_share(labels: list, last: int) -> dict:
    tail = [lab or regime.UNCLEAR for lab, _ in labels[-last:]]
    return {k: round(tail.count(k) / len(tail) * 100, 1) for k in sorted(set(tail), key=lambda x: -tail.count(x))} if tail else {}


def _config_name(names: dict, library: list[dict], key: str) -> str:
    c = names.get(key)
    if not c:
        return key
    s = next((x for x in library if x["key"] == c["strategy"]), None)
    return f"{s['name'] if s else c['strategy']} ({c['label']})"


def verdict(a: dict, rival: dict) -> dict:
    if a.get("trades", 0) < MIN_TEST_TRADES:
        code = "too_few_trades"
    elif (a["total_r"] > 0 and (a.get("profit_factor") or 0) >= PROFIT_FACTOR_MIN and a["total_r_double_costs"] > 0
          and a["good_pieces"] >= MIN_GOOD_PIECES and a["total_r"] > (rival.get("total_r") or 0)
          and (a.get("lower_r") or 0) > 0):
        code = "proven"
    elif a["total_r"] > 0:
        code = "not_better"
    else:
        code = "no_edge"
    checks = [
        {"label": f"At least {MIN_TEST_TRADES} trades on unseen data", "ok": a.get("trades", 0) >= MIN_TEST_TRADES,
         "detail": f"{a.get('trades', 0)} trades."},
        {"label": "Made money after costs", "ok": (a.get("total_r") or 0) > 0, "detail": f"{a.get('total_r', 0):+.2f}R in total."},
        {"label": f"Wins at least {PROFIT_FACTOR_MIN}× losses", "ok": (a.get("profit_factor") or 0) >= PROFIT_FACTOR_MIN,
         "detail": "no losing trades." if (a.get("profit_factor") or 0) >= 99 else f"{a.get('profit_factor') or 0:.2f}×."},
        {"label": "Still made money with double costs", "ok": (a.get("total_r_double_costs") or 0) > 0,
         "detail": f"{a.get('total_r_double_costs', 0):+.2f}R."},
        {"label": f"Made money in at least {MIN_GOOD_PIECES} of {WF_TESTED} pieces", "ok": a.get("good_pieces", 0) >= MIN_GOOD_PIECES,
         "detail": f"{a.get('good_pieces', 0)} of {WF_TESTED}."},
        {"label": "Unlikely to be luck (cautious estimate of the average above zero)", "ok": (a.get("lower_r") or 0) > 0,
         "detail": f"{a.get('lower_r') or 0:+.3f}R per trade."},
        {"label": "Beat the best single strategy (fair rival)", "ok": (a.get("total_r") or 0) > (rival.get("total_r") or 0),
         "detail": f"{a.get('total_r', 0):+.2f}R vs {rival.get('total_r') or 0:+.2f}R."},
    ]
    return {"code": code, "text": VERDICTS[code], "checks": checks}


def library_for(symbol: str, templates: list[dict]) -> list[dict]:
    """templates: [{"key", "name", "family", "rules", "version"}] → with their configurations."""
    from app.mind.library import configurations
    lo = long_only(symbol)
    out = []
    for t in templates:
        try:
            cfgs = configurations(t["key"], t["rules"], long_only=lo)
        except R.RuleError:
            continue
        if lo and not cfgs[0]["rules"].get("entry_long"):
            continue
        out.append({**t, "configs": cfgs})
    return out


def utc(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


__all__ = ["study", "verdict", "signal_outcomes", "library_for", "long_only", "math"]
