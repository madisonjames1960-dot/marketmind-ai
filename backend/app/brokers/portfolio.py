"""The combined portfolio view. Totals are shown in US dollars; stablecoins count as dollars.
Accounts in another currency are converted with a live forex rate when one is available,
otherwise they are listed but left out of the total (and we say so)."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.brokers.service import PROVIDER_NAMES, USD_LIKE, freshness, key_warnings, latest_snapshot
from app.models import ConnectedAccount


def usd_rate(db: Session, currency: str) -> float | None:
    cur = (currency or "").upper()
    if cur in USD_LIKE:
        return 1.0
    from app.market import service as market
    from app.market.universe import UNIVERSE_BY_SYMBOL
    for sym, invert in ((f"{cur}USD", False), (f"USD{cur}", True)):
        if sym in UNIVERSE_BY_SYMBOL:
            try:
                px = market.get_quote(db, sym).get("price")
            except Exception:
                return None
            if px:
                return 1 / px if invert else px
    return None


def account_view(db: Session, acct: ConnectedAccount, snap=None, with_detail: bool = False) -> dict:
    snap = snap if snap is not None else latest_snapshot(db, acct.id)
    v = {"id": str(acct.id), "provider": acct.provider, "provider_name": PROVIDER_NAMES[acct.provider], "label": acct.label,
         "environment": acct.environment, "access_mode": acct.access_mode, "status": acct.status,
         "account_ref": acct.account_ref_masked, "currency": acct.base_currency, "permissions": acct.permissions or {},
         "server": (acct.capabilities or {}).get("server"), "last_sync_at": acct.last_sync_at.isoformat() if acct.last_sync_at else None,
         "last_error": acct.last_error, "warnings": key_warnings(acct), **freshness(acct), "summary": None}
    if snap:
        v["summary"] = {"equity": snap.equity, "available": snap.available, "margin_used": snap.margin_used,
                        "unrealized_pl": snap.unrealized_pl, "positions": len(snap.positions), "open_orders": len(snap.open_orders),
                        "issues": (snap.checks or {}).get("issues", []), "taken_at": snap.taken_at.isoformat()}
        if with_detail:
            v["balances"], v["positions"], v["open_orders"] = snap.balances, snap.positions, snap.open_orders
            v["checks"] = snap.checks
    return v


def build(db: Session, user_id) -> dict:
    accounts = db.scalars(select(ConnectedAccount).where(ConnectedAccount.user_id == user_id)
                          .order_by(ConnectedAccount.created_at)).all()
    totals = {"equity": 0.0, "available": 0.0, "unrealized_pl": 0.0, "margin_used": 0.0}
    left_out, views, positions, exposure = [], [], [], {}
    real_total = paper_total = 0.0
    for a in accounts:
        snap = latest_snapshot(db, a.id)
        view = account_view(db, a, snap, with_detail=True)
        views.append(view)
        if not snap or a.status == "disabled":
            continue
        rate = usd_rate(db, snap.currency)
        if rate is None:
            left_out.append(f"{a.label} ({snap.currency}) — no live {snap.currency}/USD rate right now")
            continue
        for k in totals:
            totals[k] += (getattr(snap, k) or 0.0) * rate
        if a.provider == "paper":
            paper_total += (snap.equity or 0.0) * rate
        elif a.environment == "live":
            real_total += (snap.equity or 0.0) * rate
        for p in snap.positions:
            notional = abs((p.get("mark_price") or p.get("entry_price") or 0) * (p.get("quantity") or 0)) * rate \
                if a.provider != "mt5" else None  # MT5 lots need contract sizes; shown per position instead
            positions.append({**p, "account": a.label, "account_id": str(a.id), "environment": a.environment,
                              "currency": snap.currency, "notional_usd": round(notional, 2) if notional else None})
        for b in snap.balances:
            if b.get("value") and b.get("wallet") not in ("paper", "mt5"):
                exposure[b["asset"]] = exposure.get(b["asset"], 0.0) + b["value"] * rate
    issues = [f"{v['label']}: {i}" for v in views for i in ((v.get("checks") or {}).get("issues") or [])]
    issues += [f"{v['label']}: data is old (last update {v['age_minutes']} min ago)." for v in views if v["stale"] and v["summary"]]
    total_exp = sum(exposure.values()) or 1.0
    return {
        "currency": "USD",
        "totals": {k: round(v, 2) for k, v in totals.items()},
        "real_money_equity": round(real_total, 2), "paper_equity": round(paper_total, 2),
        "demo_equity": round(totals["equity"] - real_total - paper_total, 2),
        "accounts": views, "positions": positions,
        "exposure": sorted(({"asset": k, "value_usd": round(v, 2), "share_pct": round(100 * v / total_exp, 1)}
                            for k, v in exposure.items()), key=lambda x: -x["value_usd"])[:15],
        "left_out_of_total": left_out, "issues": issues,
        "note": "Totals mix demo, paper and real accounts — the split is shown separately. Broker figures are the source of truth.",
    }
