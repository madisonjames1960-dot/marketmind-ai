"""How big a signal's trade is for one user: from their own signal balance and risk limit (Settings).
Risk money = balance x risk % (halved when the market type reading is only fairly sure). The size is the
amount whose loss at the stop-loss equals that risk money."""
from __future__ import annotations

import math

from sqlalchemy.orm import Session

from app.market.universe import UNIVERSE_BY_SYMBOL
from app.models import Signal, UserSettings

LOT_UNITS = {"forex": 100_000.0, "XAUUSD": 100.0}


def _floor(x: float, step: float) -> float:
    return math.floor(x / step + 1e-9) * step


def size_for(db: Session, st: UserSettings, s: Signal) -> dict:
    from app.trading.service import _usd_rate
    if not st.signal_balance or st.signal_balance <= 0:
        return {"ready": False, "text": "Add your trading balance on this page to see your size."}
    m = UNIVERSE_BY_SYMBOL.get(s.symbol, {})
    risk_pct = round(st.risk_per_trade_pct * (s.size_factor or 1.0), 4)
    risk_usd = st.signal_balance * risk_pct / 100
    rate = _usd_rate(db, s.symbol, s.entry)
    dist = abs(s.entry - s.stop_loss)
    if not rate or dist <= 0:
        return {"ready": False, "text": "No exchange rate to US dollars right now, so the size can't be worked out."}
    units = risk_usd / (dist * rate)
    out = {"ready": True, "risk_pct": risk_pct, "risk_usd": round(risk_usd, 2), "balance": st.signal_balance}
    lot_units = LOT_UNITS.get(s.symbol) or (LOT_UNITS["forex"] if m.get("asset_class") == "forex" else None)
    if lot_units:
        lots = _floor(units / lot_units, 0.01)
        min_risk = 0.01 * lot_units * dist * rate
        if lots < 0.01:
            return {**out, "ready": False, "too_small": True, "text": (
                f"Too small for your balance: the smallest trade (0.01 lot) would risk ${min_risk:,.2f}, "
                f"more than your ${risk_usd:,.2f} ({risk_pct:g}%). Skip this one, or use a cent account.")}
        real_risk = lots * lot_units * dist * rate
        value = lots * lot_units * s.entry * rate
        return {**out, "lots": round(lots, 2), "units": round(lots * lot_units, 2), "risk_usd": round(real_risk, 2),
                "trade_value_usd": round(value, 2),
                "text": f"{lots:.2f} lot. If the stop-loss is hit you lose about ${real_risk:,.2f} ({real_risk / st.signal_balance * 100:.2f}%)."}
    value = units * s.entry * rate
    capped = False
    if value > st.signal_balance:  # no borrowing: never more than the balance
        units, value, capped = st.signal_balance / (s.entry * rate), st.signal_balance, True
    if value < 1:
        return {**out, "ready": False, "too_small": True, "text": "Too small: under $1, below most apps' smallest order."}
    real_risk = units * dist * rate
    what = "coins" if m.get("asset_class") == "crypto" else "shares"
    return {**out, "units": round(units, 8), "trade_value_usd": round(value, 2), "risk_usd": round(real_risk, 2), "capped": capped,
            "text": f"Buy about ${value:,.2f} worth ({units:.6g} {what})." + (" That's your whole balance, so the risk is smaller than your limit."
                                                                          if capped else "")
            + f" If the stop-loss is hit you lose about ${real_risk:,.2f}."}
