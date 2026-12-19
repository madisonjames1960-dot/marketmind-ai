"""100-point market opportunity score. Pure Python, no AI, same inputs → same score.

Parts and maximum points (configurable in WEIGHTS):
  momentum 20 · liquidity & execution 20 · technical 15 · fundamental & macro 15
  news & social sentiment 10 · volatility suitability 10 · risk & event exposure 10

A part with no real data is marked "not measured" and left OUT — it is never
guessed. The total is then scaled to 100 over the parts that were measured,
and the coverage % says how much of the 100 points had data.
"""
import math
from datetime import datetime

WEIGHTS = {"momentum": 20, "liquidity": 20, "technical": 15, "macro": 15, "sentiment": 10, "volatility": 10, "event_risk": 10}
LABELS = {"momentum": "Market momentum", "liquidity": "Liquidity & execution", "technical": "Technical opportunity",
          "macro": "Fundamental & macro", "sentiment": "News & social sentiment", "volatility": "Volatility suitability",
          "event_risk": "Risk & event exposure"}

# Typical daily range (% of price) that suits a small account with tight risk, per asset class.
VOL_SWEET_SPOT = {"forex": (0.3, 1.0), "commodity": (0.7, 2.0), "crypto": (2.0, 5.0), "stock": (1.0, 3.0), "etf": (0.6, 1.8)}

# Execution quality from market structure (tier), adjusted by measured spread where we have it.
def _liquidity_tier(m: dict) -> tuple[float, str]:
    sym, cls, sub = m["symbol"], m["asset_class"], m.get("sub_class")
    if cls == "forex":
        if sym == "USDNGN":
            return 3, "exotic pair with very wide spreads"
        return {"major": (18, "major pair, deepest forex liquidity"), "minor": (14, "minor pair, good liquidity"),
                "exotic": (7, "exotic pair, wider spreads")}[sub]
    if sym == "XAUUSD":
        return 17, "spot gold, very liquid"
    if cls == "commodity":
        return 15, "large exchange-traded fund"
    if cls == "crypto":
        if sym in ("BTC-USD", "ETH-USD"):
            return 18, "largest crypto markets"
        return (9, "listed meme coin") if sub == "meme" else (13, "liquid altcoin")
    if cls == "etf":
        return (19, "largest index fund") if sub == "index" else (16, "large fund")
    if cls == "stock":
        return 17, "mega-cap US stock"
    return 0, "no data"


# Estimated round-trip cost as % of price (spread + fees). Crypto uses the measured spread.
def round_trip_cost_pct(m: dict, spread_pct: float | None) -> float:
    cls, sub, sym = m["asset_class"], m.get("sub_class"), m["symbol"]
    if cls == "crypto":
        return round((spread_pct or 0.05) + 0.8, 3)  # spread + ~0.4% taker fee each way on Coinbase
    if cls == "forex":
        return 0.6 if sym == "USDNGN" else {"major": 0.02, "minor": 0.04, "exotic": 0.2}[sub]
    if sym == "XAUUSD":
        return 0.05
    return 0.05 if cls in ("stock", "commodity") else 0.03


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def regime(candles: list[dict], meas: dict, events_48h: int) -> dict:
    """Market mood from the market's own history, checked in this order:
    event-driven → breakout → strong trend → high/low volatility → sideways."""
    closes = [c["close"] for c in candles if c.get("close")]
    trs = []
    for prev, cur in zip(candles[:-1], candles[1:]):
        if cur.get("high") and cur.get("low") and prev.get("close"):
            trs.append(max(cur["high"] - cur["low"], abs(cur["high"] - prev["close"]), abs(cur["low"] - prev["close"])))
    if len(closes) < 60 or len(trs) < 60:
        return {"regime": None, "reason": "not enough history"}
    atr5, atr20 = sum(trs[-5:]) / 5, sum(trs[-20:]) / 20
    # Where today's 20-day ATR sits within the last ~90 days of 20-day ATRs
    rolling = [sum(trs[i - 20:i]) / 20 for i in range(20, len(trs) + 1)][-90:]
    pct_rank = sum(1 for x in rolling if x <= atr20) / len(rolling) * 100
    r1m = meas.get("return_1m_pct") or 0
    noise = (meas.get("avg_daily_range_pct") or 1) * math.sqrt(21)
    trend_strength = r1m / noise if noise else 0
    hi20, lo20 = max(closes[-21:-1]), min(closes[-21:-1])
    last = closes[-1]
    detail = {"atr5_vs_atr20": round(atr5 / atr20, 2) if atr20 else None, "atr_percentile_90d": round(pct_rank),
              "trend_strength": round(trend_strength, 2)}
    if events_48h:
        return {"regime": "event_driven", "reason": f"{events_48h} high-impact event(s) in the next 48 hours", **detail}
    if (last > hi20 or last < lo20) and atr20 and atr5 / atr20 >= 1.3:
        return {"regime": "breakout", "reason": "closed outside its 20-day range with expanding daily moves", **detail}
    if trend_strength >= 1.0 and meas.get("trend") == "up":
        return {"regime": "strong_bullish", "reason": "1-month rise is large versus normal noise, price above both averages", **detail}
    if trend_strength <= -1.0 and meas.get("trend") == "down":
        return {"regime": "strong_bearish", "reason": "1-month fall is large versus normal noise, price below both averages", **detail}
    if pct_rank >= 80:
        return {"regime": "high_volatility", "reason": "daily moves are larger than 80% of the last 90 days", **detail}
    if pct_rank <= 20:
        return {"regime": "low_volatility", "reason": "daily moves are smaller than 80% of the last 90 days", **detail}
    return {"regime": "sideways", "reason": "no strong trend and normal volatility", **detail}


REGIME_LABELS = {"strong_bullish": "Strong bullish trend", "strong_bearish": "Strong bearish trend", "sideways": "Sideways",
                 "high_volatility": "High volatility", "low_volatility": "Low volatility", "breakout": "Breakout",
                 "event_driven": "Event-driven / unstable"}


def score_market(m: dict, meas: dict, quote: dict | None, events_7d: list[dict], events_48h: int, mood: dict | None) -> dict:
    comps: dict[str, dict] = {}
    r1w, r1m, r3m = meas.get("return_1w_pct"), meas.get("return_1m_pct"), meas.get("return_3m_pct")
    atr = meas.get("avg_daily_range_pct")
    direction = 0 if not r1m else (1 if r1m > 0 else -1)

    # 1. Momentum (20): 1-month move versus normal noise (12) + 1-week and 3-month agreeing (4 + 4)
    if r1m is not None and atr:
        z = abs(r1m) / (atr * math.sqrt(21))
        pts = _clamp(z / 1.5, 0, 1) * 12
        if z >= 0.5:  # agreement only counts when there is a real move, not noise
            pts += 4 if r1w is not None and direction and (r1w > 0) == (direction > 0) and r1w != 0 else 0
            pts += 4 if r3m is not None and direction and (r3m > 0) == (direction > 0) and r3m != 0 else 0
        comps["momentum"] = {"points": round(pts, 1), "why": f"1-month move {r1m:+.2f}% = {z:.2f}× normal monthly noise; "
                             f"1-week {r1w:+.2f}% and 3-month {r3m if r3m is not None else 'n/a'}% checked for agreement"}

    # 2. Liquidity & execution (20)
    tier, why = _liquidity_tier(m)
    spread = (quote or {}).get("spread_pct")
    adj = 0
    if spread is not None:
        adj = 2 if spread <= 0.02 else (-6 if spread > 0.2 else (-2 if spread > 0.08 else 0))
        why += f"; measured spread {spread:.3f}%"
    comps["liquidity"] = {"points": round(_clamp(tier + adj, 0, 20), 1), "why": why}

    # 3. Technical (15): trend agrees with momentum (8) + not over-stretched (4) + near its 20-day average (3)
    trend, pos = meas.get("trend"), meas.get("position_in_1m_range_pct")
    if trend:
        pts = 8 if (trend == "up" and direction > 0) or (trend == "down" and direction < 0) else (3 if trend == "mixed" else 0)
        stretched = False
        if pos is not None:
            if direction > 0:
                stretched = pos > 95
                pts += 4 if 35 <= pos <= 90 else (1 if stretched else 2)
            elif direction < 0:
                stretched = pos < 5
                pts += 4 if 10 <= pos <= 65 else (1 if stretched else 2)
        last, sma20 = meas.get("last_close"), meas.get("sma20")
        if last and sma20 and atr:
            dist_atr = abs(last - sma20) / (last * atr / 100)
            pts += 3 if dist_atr <= 2 else 0
        comps["technical"] = {"points": round(pts, 1), "why": f"trend {trend}, {pos}% of 1-month range"
                              + (" — stretched, chasing risk" if stretched else "")}

    # 4. Fundamental & macro (15): no macro data source connected yet → not measured (never guessed)
    comps["macro"] = {"points": None, "why": "Not measured: no macro data source (rates, growth, inflation) is connected yet."}

    # 5. News & social sentiment (10): neutral 5; headline tone agreeing with the move adds, disagreeing subtracts
    if mood is not None:
        net, hits = mood["net_tone"], mood["headlines_matched"]
        if hits == 0:
            pts, why = 5, "no relevant headlines (neutral)"
        else:
            aligned = net * (direction or 1)
            pts = _clamp(5 + aligned * 1.5, 0, 10)
            why = f"{hits} relevant headline(s), net tone {net:+d} ({'agrees' if aligned > 0 else 'disagrees' if aligned < 0 else 'neutral'} with the move)"
        comps["sentiment"] = {"points": round(pts, 1), "why": why + "; social media not connected"}

    # 6. Volatility suitability (10)
    band = VOL_SWEET_SPOT.get(m["asset_class"])
    if atr and band:
        lo, hi = band
        if lo <= atr <= hi:
            pts = 10
        else:
            gap = (lo - atr) / lo if atr < lo else (atr - hi) / hi
            pts = _clamp(10 * (1 - gap), 0, 10)
        comps["volatility"] = {"points": round(pts, 1), "why": f"average daily range {atr}% vs suitable {lo}–{hi}% for this class"}

    # 7. Risk & event exposure (10)
    pts, notes = 10.0, []
    if events_7d:
        pts -= min(6, 2 * len(events_7d))
        notes.append(f"{len(events_7d)} high-impact event(s) this week")
    if events_48h:
        pts -= 3
        notes.append("one within 48 hours")
    if m.get("sub_class") == "meme":
        pts -= 4
        notes.append("meme coin")
    if m.get("sub_class") == "exotic":
        pts -= 3
        notes.append("exotic currency")
    comps["event_risk"] = {"points": round(_clamp(pts, 0, 10), 1), "why": ", ".join(notes) or "no high-impact events found this week"}

    measured = {k: v for k, v in comps.items() if v["points"] is not None}
    max_measured = sum(WEIGHTS[k] for k in measured)
    total = round(sum(v["points"] for v in measured.values()) / max_measured * 100, 1) if max_measured else None
    for k, v in comps.items():
        v["max"] = WEIGHTS[k]
        v["label"] = LABELS[k]
    bias = "neutral"
    z_ok = r1m is not None and atr and abs(r1m) / (atr * math.sqrt(21)) >= 0.75  # a clear move, not drift
    if total is not None and direction and z_ok and comps.get("momentum", {}).get("points", 0) >= 10 and trend in ("up", "down"):
        if (trend == "up") == (direction > 0):
            bias = "long" if direction > 0 else "short"
    return {"total": total, "coverage_pct": max_measured, "components": comps, "bias": bias}


def trade_setup(m: dict, meas: dict, quote: dict | None, bias: str) -> dict:
    """A research setup — levels from code. It is NOT a trade: it must still pass
    strategy validation (Phase 5) and the risk engine (Phase 7)."""
    last, atr_pct, sma20, sma50 = meas["last_close"], meas["avg_daily_range_pct"], meas.get("sma20"), meas.get("sma50")
    atr = last * atr_pct / 100
    sign = 1 if bias == "long" else -1
    stop = last - sign * 1.5 * atr
    target = last + sign * 3.0 * atr
    cost_pct = round_trip_cost_pct(m, (quote or {}).get("spread_pct"))
    risk_pct, reward_pct = 1.5 * atr_pct, 3.0 * atr_pct
    net_rr = round((reward_pct - cost_pct) / (risk_pct + cost_pct), 2)

    def r(v):
        return float(f"{v:.6g}")
    entry = (f"Daily close stays {'above' if sign > 0 else 'below'} the 20-day average ({r(sma20)}); "
             f"best on a pullback towards it rather than chasing") if sma20 else "Wait for a pullback"
    invalidation = (f"Daily close {'below' if sign > 0 else 'above'} the 50-day average ({r(sma50)}) or the stop area"
                    if sma50 else "Close beyond the stop area")
    return {"timeframe": "Swing: a few days to 2 weeks (daily chart)", "reference_price": r(last),
            "entry_conditions": entry, "invalidation": invalidation,
            "stop_area": r(stop), "target_area": r(target),
            "stop_rule": "1.5 × average daily range from the reference price", "target_rule": "3 × average daily range",
            "expected_cost_pct": cost_pct, "risk_reward_gross": 2.0, "risk_reward_after_costs": net_rr,
            "cost_note": "Estimated spread + fees; actual broker costs replace this in Phase 6."}


def confidence(score: dict, setup: dict, events_48h: int, conflicts: list[str]) -> dict:
    c = score["components"]
    strong = sum(1 for k in ("momentum", "technical") if c.get(k, {}).get("points") is not None
                 and c[k]["points"] >= 0.7 * c[k]["max"])
    level = "medium"
    if score["coverage_pct"] >= 85 and strong == 2 and not events_48h and len(conflicts) <= 1 and setup["risk_reward_after_costs"] >= 1.6:
        level = "high"
    if strong == 0 or len(conflicts) >= 3 or setup["risk_reward_after_costs"] < 1.2:
        level = "low"
    return {"level": level, "reason": f"{strong}/2 core parts strong, {len(conflicts)} conflicting point(s), "
                                      f"{score['coverage_pct']}% of score measured, after-cost reward/risk {setup['risk_reward_after_costs']}"}


def conflicts_for(score: dict, meas: dict, events_7d: list[dict], regime_info: dict) -> list[str]:
    out, c = [], score["components"]
    if c.get("sentiment", {}).get("points") is not None and c["sentiment"]["points"] < 4:
        out.append("Headline tone disagrees with the price move.")
    if "stretched" in c.get("technical", {}).get("why", ""):
        out.append("Price is stretched near the edge of its 1-month range — risk of a pullback.")
    if events_7d:
        out.append("High-impact events this week: " + ", ".join(f"{e['currency']} {e['title']}" for e in events_7d[:3]) + ".")
    if c.get("volatility", {}).get("points") is not None and c["volatility"]["points"] < 6:
        out.append("Volatility is outside the range that suits a small account.")
    r1w, r1m = meas.get("return_1w_pct"), meas.get("return_1m_pct")
    if r1w is not None and r1m and (r1w > 0) != (r1m > 0):
        out.append(f"Last week ({r1w:+.2f}%) moved against the 1-month direction ({r1m:+.2f}%).")
    if regime_info.get("regime") in ("high_volatility", "event_driven"):
        out.append(f"Market mood: {REGIME_LABELS[regime_info['regime']]}.")
    return out


def calendar_week_return(candles: list[dict], week_monday: str) -> float | None:
    """Return from the last close BEFORE this calendar week to the latest close."""
    before = [c for c in candles if c["time"] < week_monday and c.get("close")]
    if not before or not candles[-1].get("close") or candles[-1]["time"] < week_monday:
        return None
    return round((candles[-1]["close"] / before[-1]["close"] - 1) * 100, 2)


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")
