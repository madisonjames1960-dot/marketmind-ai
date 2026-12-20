"""Runs the intelligence job: load fresh daily history (within free limits), then build the report."""
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.intelligence import report as rep
from app.market import service
from app.market.sources import SourceError, SourceNotConfigured
from app.market.universe import UNIVERSE_BY_SYMBOL
from app.models import WeeklyReport

# Tests set this to a no-op so they never really wait.
SLEEP = time.sleep


def warm_histories(db: Session, seconds: float) -> dict:
    """Fetch daily history for markets whose copy is older than 20h. Coinbase has no tight
    limit; Twelve Data gets at most 8 per minute through the shared counter."""
    deadline = time.monotonic() + seconds
    st = rep.history_status(db)
    todo = [UNIVERSE_BY_SYMBOL[s] for s in st["missing"] + st["stale"]]
    errors: dict[str, str] = {}
    # Crypto first (free, fast)
    for m in [m for m in todo if m["history_source"] == "coinbase"]:
        try:
            _refresh(db, m)
        except SourceError as e:
            errors[m["symbol"]] = str(e)
    queue = [m for m in todo if m["history_source"] == "twelvedata"]
    while queue and time.monotonic() < deadline - 5:
        grant = service.take_twelve_credits(db, min(len(queue), service.TWELVE_PER_MINUTE))
        if grant == 0:
            wait = 61 - datetime.now(timezone.utc).second
            if time.monotonic() + wait > deadline - 5:
                break
            SLEEP(wait)
            continue
        for _ in range(grant):
            m = queue.pop(0)
            try:
                _refresh(db, m, credit_taken=True)
            except SourceNotConfigured as e:
                errors[m["symbol"]] = str(e)
                queue = [q for q in queue if q["history_source"] != "twelvedata"]  # no key: stop trying
                break
            except SourceError as e:
                errors[m["symbol"]] = str(e)
            if not queue:
                break
    after = rep.history_status(db)
    return {"ready": len(after["fresh"]), "total": after["total"], "waiting": len(after["missing"]) + len(after["stale"]),
            "errors": errors}


def _refresh(db: Session, m: dict, credit_taken: bool = False) -> None:
    from app.market import sources
    if m["history_source"] == "coinbase":
        candles = sources.coinbase_daily(m["data_symbol"], service.HTTP_TRANSPORT)
    else:
        candles = sources.twelvedata_daily(m["data_symbol"], service.HTTP_TRANSPORT)
    service._cache_put(db, "daily", m["symbol"], {"candles": candles, "source": m["history_source"]})
    db.commit()


SCHEDULED_GAP = timedelta(hours=6)


def run(db: Session, seconds: float, kind: str | None = None, force_build: bool = False, provider=None) -> dict:
    if kind is None:  # a scheduled run: build at most one report per morning
        today_kind = rep.kind_for_today(rep.owner_timezone(db))
        done = db.scalar(select(WeeklyReport).where(WeeklyReport.kind == today_kind,
                                                    WeeklyReport.generated_at >= datetime.now(timezone.utc) - SCHEDULED_GAP)
                         .order_by(WeeklyReport.generated_at.desc()).limit(1))
        if done is not None:
            # Vercel's free plan can start both morning jobs at almost the same time; the second one stops here.
            return {"built": False, "already_built": True, "latest_report_id": str(done.id)}
    warm = warm_histories(db, seconds)
    complete = warm["waiting"] == 0 or all(s in warm["errors"] for s in rep.history_status(db)["missing"])
    latest = db.scalar(select(WeeklyReport).order_by(WeeklyReport.generated_at.desc()).limit(1))
    if not (complete or force_build):
        return {"built": False, "progress": warm, "latest_report_id": str(latest.id) if latest else None}
    kind = kind or rep.kind_for_today(rep.owner_timezone(db))
    report = rep.build_report(db, kind, provider=provider)
    return {"built": True, "report_id": str(report.id), "kind": kind, "progress": warm}
