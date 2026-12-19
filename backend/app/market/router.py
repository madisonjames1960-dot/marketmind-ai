from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.auth.deps import get_current_user
from app.core.config import get_settings
from app.core.db import get_db
from app.market import service
from app.market.analytics import measure, meme_risk_flags, pick_main_pair
from app.market.sources import SourceError, dexscreener_search, goplus_token_security
from app.market.universe import ASSET_CLASSES, UNIVERSE, UNIVERSE_BY_SYMBOL
from app.models import User
from app.research import sources as research

router = APIRouter(tags=["markets"])


def _status() -> dict:
    s = get_settings()
    return {"coinbase": True, "dexscreener": True, "twelvedata": bool(s.twelvedata_api_key), "finnhub": bool(s.finnhub_api_key),
            "tavily": bool(s.tavily_api_key), "reddit": bool(s.reddit_client_id and s.reddit_client_secret)}


@router.get("/markets")
def markets(user: User = Depends(get_current_user)):
    return {"asset_classes": ASSET_CLASSES, "markets": service.universe_summary(), "sources": _status()}


@router.get("/markets/quotes")
def quotes(asset_class: str = Query(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if asset_class not in ASSET_CLASSES:
        raise HTTPException(422, "Unknown market group.")
    syms = [m["symbol"] for m in UNIVERSE if m["asset_class"] == asset_class]
    return {"asset_class": asset_class, "quotes": service.get_quotes(db, syms)}


@router.get("/markets/detail/{symbol}")
def detail(symbol: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = UNIVERSE_BY_SYMBOL.get(symbol.upper())
    if not m:
        raise HTTPException(404, "Market not found.")
    out: dict = {"market": {k: v for k, v in m.items() if k != "history_source"}}
    try:
        out["quote"] = service.get_quote(db, m["symbol"])
    except SourceError as e:
        out["quote"] = {"error": str(e)}
    try:
        candles = service.get_daily(db, m["symbol"])
        out["measurements"] = measure(candles, m["asset_class"])
        out["candles"] = [{"t": c["time"], "c": c["close"]} for c in candles[-120:]]
    except SourceError as e:
        out["measurements"] = {"error": str(e)}
        out["candles"] = []
    return out


@router.get("/research/news")
def news(category: str = "general", symbol: str | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if category not in ("general", "forex", "crypto", "merger"):
        category = "general"
    try:
        items = research.finnhub_news(symbol=symbol.upper()[:10] if symbol else None, category=category)
    except SourceError as e:
        return {"available": False, "note": str(e), "items": []}
    research.save_sources(db, items, "news", [symbol.upper()] if symbol else None)
    db.commit()
    return {"available": True, "items": research.label(items)}


@router.get("/research/meme")
def meme(q: str = Query(..., min_length=2, max_length=120), user: User = Depends(get_current_user)):
    try:
        pairs = dexscreener_search(q)
    except SourceError as e:
        raise HTTPException(502, str(e))
    if not pairs:
        return {"found": False}
    best = pick_main_pair(pairs)
    security = None
    try:
        if best.get("token_address"):
            security = goplus_token_security(best["chain"], best["token_address"])
    except SourceError:
        pass
    chains = sorted({p["chain"] for p in pairs if p.get("chain")})
    same = {p.get("token_address") for p in pairs if (p.get("symbol") or "").upper() == (best.get("symbol") or "").upper()}
    note = None
    if len(same) > 1:
        note = (f"{len(same)} different tokens use the symbol {best.get('symbol')} (on {', '.join(chains)}). "
                "Showing the most actively traded one. Paste a contract address to check a specific token.")
    return {"found": True, "token": best, "risk": meme_risk_flags(best, security), "other_pairs": len(pairs) - 1, "match_note": note}
