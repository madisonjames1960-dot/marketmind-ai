import hmac
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai.router import get_provider
from app.auth.deps import require_owner, client_ip, get_current_user
from app.core import audit
from app.core.config import get_settings
from app.core.db import get_db
from app.intelligence import jobs, report as rep
from app.intelligence.calendar import get_events
from app.market.sources import SourceError
from app.models import MarketScore, Notification, User, WeeklyReport

router = APIRouter(tags=["intelligence"])


def _out(r: WeeklyReport) -> dict:
    return {"id": str(r.id), "kind": r.kind, "week_start": r.week_start, "timezone": r.timezone, "generated_at": r.generated_at.isoformat(),
            "opportunity_found": r.opportunity_found, "coverage_pct": r.coverage_pct, "narrative": r.narrative,
            "narrative_source": r.narrative_source, **r.payload}


@router.get("/outlook/latest")
def latest(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    r = db.scalar(select(WeeklyReport).order_by(WeeklyReport.generated_at.desc()).limit(1))
    st = rep.history_status(db)
    return {"report": _out(r) if r else None, "data_ready": len(st["fresh"]), "data_total": st["total"]}


@router.get("/outlook/history")
def history(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(WeeklyReport).order_by(WeeklyReport.generated_at.desc()).limit(30))
    return [{"id": str(r.id), "kind": r.kind, "week_start": r.week_start, "generated_at": r.generated_at.isoformat(),
             "opportunity_found": r.opportunity_found} for r in rows]


@router.get("/outlook/report/{report_id}")
def one(report_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        r = db.get(WeeklyReport, report_id)
    except Exception:
        r = None
    if not r:
        raise HTTPException(404, "Report not found.")
    return _out(r)


@router.get("/outlook/score/{symbol}")
def score_detail(symbol: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(MarketScore).join(WeeklyReport, WeeklyReport.id == MarketScore.report_id)
                    .where(MarketScore.symbol == symbol.upper()).order_by(WeeklyReport.generated_at.desc()).limit(1))
    if not row:
        raise HTTPException(404, "No score for this market yet.")
    return {"symbol": row.symbol, "total": row.total, "coverage_pct": row.coverage_pct, "bias": row.bias, "regime": row.regime,
            "components": row.components, "inputs": row.inputs, "data_time": row.data_time}


@router.post("/outlook/run")
def run_now(request: Request, user: User = Depends(require_owner), db: Session = Depends(get_db), provider=Depends(get_provider)):
    """Builds step by step: each call loads what the free limits allow (~45s), then builds when data is ready."""
    recent = db.scalar(select(WeeklyReport).where(WeeklyReport.generated_at > datetime.now(timezone.utc) - timedelta(minutes=10))
                       .order_by(WeeklyReport.generated_at.desc()).limit(1))
    if recent:
        return {"built": False, "message": "A report was built less than 10 minutes ago.", "latest_report_id": str(recent.id)}
    result = jobs.run(db, seconds=45, kind="manual", provider=provider)
    audit.record(db, "outlook.run", "intelligence", user.id, {"built": result["built"]}, client_ip(request))
    db.commit()
    return result


@router.get("/cron/intelligence")
def cron(request: Request, final: int = 0, db: Session = Depends(get_db), provider=Depends(get_provider)):
    """Called by the Vercel schedule. 'final=1' builds even if some history couldn't be refreshed."""
    secret = get_settings().cron_secret
    auth = request.headers.get("authorization", "")
    if not secret or not hmac.compare_digest(auth, f"Bearer {secret}"):
        raise HTTPException(401, "Not allowed.")
    return jobs.run(db, seconds=240, force_build=bool(final), provider=provider)


@router.get("/calendar")
def calendar(days: int = 7, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        c = get_events(db)
    except SourceError as e:
        return {"available": False, "note": str(e), "events": []}
    now = datetime.now(timezone.utc)
    end = now + timedelta(days=max(1, min(days, 14)))
    ev = [e for e in c["events"] if now - timedelta(hours=12) <= datetime.fromisoformat(e["time"]) <= end]
    return {"available": True, "source": c["source"], "retrieved_at": c.get("retrieved_at"), "events": ev}


@router.get("/notifications")
def notifications(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Notification).where(Notification.user_id == user.id).order_by(Notification.created_at.desc()).limit(30)).all()
    return {"unread": sum(1 for n in rows if not n.read_at),
            "items": [{"id": str(n.id), "kind": n.kind, "title": n.title, "body": n.body, "link": n.link,
                       "created_at": n.created_at.isoformat(), "read": bool(n.read_at)} for n in rows]}


@router.post("/notifications/read-all", status_code=204)
def read_all(response: Response, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.execute(update(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))
               .values(read_at=datetime.now(timezone.utc)))
    db.commit()
    response.status_code = 204
    return response
