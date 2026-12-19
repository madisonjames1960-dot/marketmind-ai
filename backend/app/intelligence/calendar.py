"""Economic calendar from the public Forex Factory feed (Fair Economy). No key.
Events are cached for 2 hours and linked to the markets they can move."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.orm import Session

from app.market import service
from app.market.sources import SourceError

FEEDS = {"this_week": "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
         "next_week": "https://nfs.faireconomy.media/ff_calendar_nextweek.json"}
SOURCE = "Forex Factory public calendar feed (Fair Economy)"
NY = ZoneInfo("America/New_York")


def _parse_time(v: str | None) -> datetime | None:
    if not v:
        return None
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:  # feed times without an offset are New York time
        dt = dt.replace(tzinfo=NY)
    return dt.astimezone(timezone.utc)


def _fetch(transport=None) -> list[dict]:
    events: list[dict] = []
    errors = []
    with httpx.Client(timeout=15, transport=transport, headers={"user-agent": "MarketMindAI/0.3"}) as c:
        for name, url in FEEDS.items():
            try:
                r = c.get(url)
                if r.status_code == 404 and name == "next_week":
                    continue  # next week's file isn't always published yet
                r.raise_for_status()
                rows = r.json()
            except (httpx.HTTPError, ValueError) as e:
                errors.append(f"{name}: {type(e).__name__}")
                continue
            for e in rows if isinstance(rows, list) else []:
                t = _parse_time(e.get("date"))
                if not t:
                    continue
                events.append({"title": (e.get("title") or "")[:160], "currency": (e.get("country") or "").upper()[:5],
                               "time": t.isoformat(), "impact": (e.get("impact") or "").title(),
                               "forecast": e.get("forecast") or None, "previous": e.get("previous") or None,
                               "actual": e.get("actual") or None})
    if not events and errors:
        raise SourceError("Economic calendar unavailable (" + "; ".join(errors) + ").")
    uniq = {(e["title"], e["currency"], e["time"]): e for e in events}
    return sorted(uniq.values(), key=lambda e: e["time"])


def get_events(db: Session, transport=None) -> dict:
    cached = service._cache_get(db, "calendar", "ff", timedelta(hours=2))
    now = datetime.now(timezone.utc)
    if cached and any(datetime.fromisoformat(e["time"]) > now for e in cached["events"]):
        return cached
    if cached:  # every saved event is in the past: the feed has rolled to a new week, refetch (at most every 15 min)
        recent = service._cache_get(db, "calendar", "ff", timedelta(minutes=15))
        if recent and recent.get("checked_empty"):
            return recent
    try:
        events = _fetch(transport or service.HTTP_TRANSPORT)
    except SourceError:
        old = service._cache_get(db, "calendar", "ff", None)
        if old:
            return {**old, "stale": True}
        raise
    payload = {"events": events, "source": SOURCE, "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "checked_empty": not any(datetime.fromisoformat(e["time"]) > now for e in events)}
    service._cache_put(db, "calendar", "ff", payload)
    db.commit()
    return payload


def currencies_for(m: dict) -> list[str]:
    """Which currencies' economic news can move this market."""
    if m["asset_class"] == "forex":
        d = m["data_symbol"]
        return [d[:3], d[4:7]]
    if m["symbol"] == "EFA":
        return ["USD", "EUR", "JPY", "GBP"]
    if m["symbol"] == "EEM":
        return ["USD", "CNY"]
    return ["USD"]


def events_for(m: dict, events: list[dict], now: datetime, days: int = 7, impacts=("High",)) -> list[dict]:
    cur = set(currencies_for(m))
    end = now + timedelta(days=days)
    out = []
    for e in events:
        t = datetime.fromisoformat(e["time"])
        if e["currency"] in cur and e["impact"] in impacts and now <= t <= end:
            out.append(e)
    return out
