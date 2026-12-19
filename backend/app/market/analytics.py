"""Deterministic measurements from price history. Same input → same output.
No AI here. These are measurements, not scores (scoring is Phase 3)."""
import math
from statistics import pstdev

# Trading days per year for annualising volatility.
PERIODS_PER_YEAR = {"crypto": 365, "forex": 260, "commodity": 260, "stock": 252, "etf": 252}


def _ret(closes: list[float], n: int) -> float | None:
    if len(closes) <= n or closes[-1 - n] in (0, None):
        return None
    return round((closes[-1] / closes[-1 - n] - 1) * 100, 2)


def _sma(closes: list[float], n: int) -> float | None:
    return sum(closes[-n:]) / n if len(closes) >= n else None


def measure(candles: list[dict], asset_class: str) -> dict:
    """candles: oldest first, each with close/high/low."""
    closes = [c["close"] for c in candles if c.get("close")]
    if len(closes) < 8:
        return {"enough_data": False, "candles": len(closes), "note": "Not enough price history to measure."}

    # Rolling returns in trading sessions. Crypto trades every day, so 7 sessions = 7 days;
    # for forex/stocks 5 sessions ≈ 1 calendar week, 21 ≈ 1 month, 63 ≈ 3 months.
    daily = asset_class == "crypto"
    week, month, quarter = (7, 30, 90) if daily else (5, 21, 63)

    log_rets = [math.log(b / a) for a, b in zip(closes[:-1], closes[1:]) if a and b]
    recent = log_rets[-30:]
    ppy = PERIODS_PER_YEAR.get(asset_class, 252)
    vol_ann = round(pstdev(recent) * math.sqrt(ppy) * 100, 2) if len(recent) >= 10 else None

    # Average true range (14) as % of price — how much it typically moves in a day.
    trs = []
    for prev, cur in zip(candles[:-1], candles[1:]):
        if cur.get("high") and cur.get("low") and prev.get("close"):
            trs.append(max(cur["high"] - cur["low"], abs(cur["high"] - prev["close"]), abs(cur["low"] - prev["close"])))
    atr_pct = round(sum(trs[-14:]) / len(trs[-14:]) / closes[-1] * 100, 3) if len(trs) >= 14 else None

    sma20, sma50 = _sma(closes, 20), _sma(closes, 50)
    last = closes[-1]
    if sma20 and sma50:
        if last > sma20 > sma50:
            trend = "up"
        elif last < sma20 < sma50:
            trend = "down"
        else:
            trend = "mixed"
    else:
        trend = None

    window = closes[-month - 1:] if len(closes) > month else closes
    hi, lo = max(window), min(window)
    position = round((last - lo) / (hi - lo) * 100, 1) if hi > lo else None

    return {
        "enough_data": True, "candles": len(closes), "last_close": last, "last_date": candles[-1].get("time"),
        "return_1w_pct": _ret(closes, week), "return_1m_pct": _ret(closes, month), "return_3m_pct": _ret(closes, quarter),
        "return_window_note": "Rolling returns over the last 7/30/90 days" if daily else
                              "Rolling returns over the last 5/21/63 trading days (≈1 week / 1 month / 3 months)",
        "volatility_annual_pct": vol_ann, "avg_daily_range_pct": atr_pct,
        "sma20": round(sma20, 6) if sma20 else None, "sma50": round(sma50, 6) if sma50 else None, "trend": trend,
        "trend_rule": "up = price > 20-day avg > 50-day avg; down = the reverse; otherwise mixed",
        "position_in_1m_range_pct": position,
    }


def pick_main_pair(pairs: list[dict]) -> dict:
    """The most actively traded pair, not the one claiming the most liquidity:
    fake or bridged pairs can report huge liquidity with no real trading."""
    traded = [p for p in pairs if (p.get("volume_24h_usd") or 0) > 0]
    pool = traded or pairs
    return max(pool, key=lambda p: ((p.get("volume_24h_usd") or 0), (p.get("liquidity_usd") or 0)))


def meme_risk_flags(pair: dict, security: dict | None) -> dict:
    """Plain rules. Never call a token 'safe' — only list what was checked."""
    flags, notes = [], []
    liq = pair.get("liquidity_usd") or 0
    if liq < 50_000:
        flags.append(f"Low liquidity (${liq:,.0f}). Hard to sell without moving the price.")
    vol = pair.get("volume_24h_usd") or 0
    if liq > 1_000_000 and vol == 0:
        flags.append("Reports high liquidity but had no trading in 24h — the liquidity figure may not be real.")
    if liq and vol > liq * 20:
        flags.append("Trading volume is very high compared with liquidity — possible wash trading or a pump.")
    if pair.get("pair_created"):
        from datetime import datetime, timezone
        age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(pair["pair_created"])).total_seconds() / 3600
        if age_h < 72:
            flags.append(f"Very new: trading started {age_h:.0f} hours ago.")
    buys, sells = pair.get("buys_24h") or 0, pair.get("sells_24h") or 0
    if buys > 20 and sells == 0:
        flags.append("Many buys but no sells in 24h — a classic honeypot sign.")

    if security:
        def yes(k):
            return str(security.get(k, "")) == "1"
        if yes("is_honeypot"):
            flags.append("Contract check: flagged as a HONEYPOT (you may not be able to sell).")
        for k, msg in (("is_mintable", "Owner can create new tokens (mintable)."),
                       ("owner_change_balance", "Owner can change wallet balances."),
                       ("can_take_back_ownership", "Ownership can be taken back."),
                       ("hidden_owner", "Has a hidden owner."), ("selfdestruct", "Contract can self-destruct."),
                       ("transfer_pausable", "Transfers can be paused."), ("is_blacklisted", "Has a blacklist function."),
                       ("cannot_sell_all", "Holders cannot sell their full balance.")):
            if yes(k):
                flags.append(f"Contract check: {msg}")
        for k, label in (("buy_tax", "Buy tax"), ("sell_tax", "Sell tax")):
            try:
                tax = float(security.get(k) or 0)
                if tax > 0.1:
                    flags.append(f"{label} is {tax * 100:.0f}%.")
            except (TypeError, ValueError):
                pass
        holders = security.get("holders") or []
        try:
            # Leave out contracts and locked wallets (liquidity pools, bridges, lockers) — they are not people who can dump.
            people = [h for h in holders if str(h.get("is_contract")) != "1" and str(h.get("is_locked")) != "1"]
            top10 = sum(float(h.get("percent", 0)) for h in people[:10])
            if top10 > 0.5:
                flags.append(f"Top 10 personal wallets hold {top10 * 100:.0f}% of supply — high concentration.")
            elif holders and not people:
                notes.append("Largest holders are contracts (pools/bridges/lockers), so personal-wallet concentration could not be measured.")
        except (TypeError, ValueError):
            pass
        # Solana format differs: mintable/freezable are objects with a "status" field.
        for k, msg in (("mintable", "Owner can still mint new tokens."), ("freezable", "Owner can freeze wallets.")):
            v = security.get(k)
            if isinstance(v, dict) and str(v.get("status")) == "1":
                flags.append(f"Contract check: {msg}")
    else:
        notes.append("Contract safety checks were not available, so contract risks are UNKNOWN.")

    level = "high" if len(flags) >= 3 or any("HONEYPOT" in f for f in flags) else "elevated" if flags else "no major flags found"
    notes.append("No check can prove a token is safe. Meme coins can lose most of their value quickly.")
    return {"risk_level": level, "red_flags": flags, "notes": notes}
