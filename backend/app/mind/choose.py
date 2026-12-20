"""How Market Mind decides which strategy suits a market type, from evidence only.

For one market type, each strategy setting is judged on the trades it took when the market was in that type
(trades that had already finished at the time of the decision, so nothing from the future is used):
- at least MIN_TRADES trades, so the result isn't luck from a handful;
- average result after costs of at least MIN_EXPECTANCY_R (R = the amount risked);
- wins at least PROFIT_FACTOR_MIN × losses;
- a cautious estimate of the average (the 95% lower bound) still above zero;
- not falling apart lately (its last RECENT trades are not, on average, losing).
The strategy with the best cautious estimate is chosen. When none passes: NO TRADE."""
from __future__ import annotations

import math

MIN_TRADES = 20
MIN_EXPECTANCY_R = 0.05
PROFIT_FACTOR_MIN = 1.2
Z_LOWER = 1.6449          # one-sided 95%
RECENT = 10
MIN_CONFIDENCE = 0.25      # market type readings below this count as unclear
FULL_SIZE_CONFIDENCE = 0.6  # between MIN_CONFIDENCE and this, trades risk half the normal amount


def stats(rs: list[float], costs: list[float] | None = None) -> dict:
    n = len(rs)
    if n == 0:
        return {"trades": 0}
    mean = sum(rs) / n
    sd = math.sqrt(sum((r - mean) ** 2 for r in rs) / (n - 1)) if n > 1 else 0.0
    won = sum(r for r in rs if r > 0)
    lost = -sum(r for r in rs if r <= 0)
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    peak = cum = dd = 0.0
    for r in rs:
        cum += r
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    recent = rs[-RECENT:]
    out = {"trades": n, "mean_r": round(mean, 3), "sd_r": round(sd, 3), "total_r": round(sum(rs), 2),
           "profit_factor": round(won / lost, 2) if lost > 0 else (99.0 if won > 0 else None),
           "win_rate_pct": round(len(wins) / n * 100, 1),
           "avg_win_r": round(sum(wins) / len(wins), 2) if wins else None,
           "avg_loss_r": round(sum(losses) / len(losses), 2) if losses else None,
           "lower_r": round(mean - Z_LOWER * sd / math.sqrt(n), 3) if n > 1 else None,
           "max_drawdown_r": round(dd, 2), "recent_mean_r": round(sum(recent) / len(recent), 3)}
    if costs:
        out["avg_cost_r"] = round(sum(costs) / len(costs), 3)
    return out


def judge(s: dict) -> tuple[bool, list[str]]:
    """(passes, plain reasons). Reasons say why it was rejected, or why it qualifies."""
    n = s.get("trades", 0)
    if n < MIN_TRADES:
        return False, [f"Only {n} past trade{'s' if n != 1 else ''} in this market type; at least {MIN_TRADES} are needed."]
    bad = []
    if s["mean_r"] < MIN_EXPECTANCY_R:
        bad.append(f"Average result {s['mean_r']:+.2f}R after costs is below +{MIN_EXPECTANCY_R}R.")
    pf = s.get("profit_factor")
    if pf is None or pf < PROFIT_FACTOR_MIN:
        bad.append(f"Wins are {pf if pf is not None else 0:.2f}× losses; at least {PROFIT_FACTOR_MIN}× is needed.")
    if s.get("lower_r") is None or s["lower_r"] <= 0:
        bad.append("The result could easily be luck: the cautious estimate of its average is not above zero.")
    if n >= MIN_TRADES + RECENT and s["recent_mean_r"] < 0:
        bad.append(f"Losing lately: its last {RECENT} trades averaged {s['recent_mean_r']:+.2f}R.")
    if bad:
        return False, bad
    wins = "no losing trades" if pf >= 99 else f"wins {pf:.2f}× losses"
    return True, [f"{n} past trades here, average {s['mean_r']:+.2f}R after costs, {wins}, "
                  f"cautious estimate {s['lower_r']:+.3f}R per trade."]


def suitability(s: dict) -> float:
    """0-100 for the page: how strong the evidence is (cautious estimate, scaled). Not a promise."""
    if not s.get("trades") or s.get("lower_r") is None:
        return 0.0
    lo = s["lower_r"]
    base = min(100.0, 50 + 100 * lo) if lo > 0 else max(0.0, 50 + 100 * lo)
    n = s["trades"]
    # few trades can't earn a high score however good they look: below the minimum the score is cut hard
    weight = 0.6 + 0.4 * min(1.0, n / (3 * MIN_TRADES)) if n >= MIN_TRADES else 0.5 * n / MIN_TRADES
    return round(max(0.0, min(100.0, base * weight)), 1)


def table(trades: dict[str, list[dict]], regimes: list[str], cutoff: int | None = None, keep: int = 6) -> dict:
    """{regime: {"pick": config key or None, "candidates": [...best first]}} from trades that finished
    before bar `cutoff` (None = all of them)."""
    by_cell: dict[tuple[str, str], list[dict]] = {}
    for key, ts in trades.items():
        for t in ts:
            if cutoff is not None and t["exit_i"] >= cutoff:
                continue
            by_cell.setdefault((t["regime"], key), []).append(t)
    out = {}
    for reg in regimes:
        cands = []
        for key in trades:
            ts = by_cell.get((reg, key), [])
            s = stats([t["net_r"] for t in ts], [t["cost_r"] for t in ts])
            ok, reasons = judge(s)
            cands.append({"key": key, "ok": ok, "reasons": reasons, "stats": s, "suitability": suitability(s)})
        cands.sort(key=lambda c: (c["ok"], c["stats"].get("lower_r") if c["stats"].get("lower_r") is not None else -9,
                                  c["stats"].get("trades", 0)), reverse=True)
        pick = cands[0]["key"] if cands and cands[0]["ok"] else None
        out[reg] = {"pick": pick, "candidates": cands[:keep], "with_trades": sum(1 for c in cands if c["stats"].get("trades"))}
    return out


def size_factor(confidence: float) -> float:
    """How much of the normal risk a trade may use, from how sure the market type reading is. Never above 1."""
    if confidence < MIN_CONFIDENCE:
        return 0.0
    return 1.0 if confidence >= FULL_SIZE_CONFIDENCE else 0.5
