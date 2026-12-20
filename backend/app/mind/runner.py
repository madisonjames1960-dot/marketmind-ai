"""Works through one Market Mind study in small steps, like the Strategy Lab does.

queued → loading (download/save past prices, one piece per call) → testing → done | failed
The page calls POST /api/mind/runs/{id}/process again and again; each call does at most one download or the
study itself (well under a second of work for ~5,000 candles), so it stays inside the website's limits."""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.mind import evidence
from app.mind import library as L
from app.models import MindRun, MindStrategy
from app.strategy import costs, data, engine, indicators

LEASE_S = 115
TERMINAL = ("done", "failed")
STEP_BUDGET_S = 25.0
START_MONEY = 300.0
MIN_CANDLES = 800


def templates_for(db: Session, user_id: uuid.UUID) -> list[dict]:
    """The library a new study uses: the ten built-in strategies plus the user's own active additions."""
    out = [{"key": t.key, "name": t.name, "family": t.family, "version": t.version, "rules": t.rules,
            "designed_for": list(t.designed_for), "idea": t.idea} for t in L.BUILT_IN]
    for s in db.scalars(select(MindStrategy).where(MindStrategy.user_id == user_id, MindStrategy.active.is_(True))
                        .order_by(MindStrategy.created_at)):
        out.append({"key": f"custom_{s.id.hex[:10]}", "name": s.name, "family": "custom", "version": 1, "rules": s.rules,
                    "designed_for": [], "idea": "Your own strategy, added from a Strategy Lab test."})
    return out


# Raised when the way studies are made changes (version 2: weekend-break candles left out for forex, gold and shares).
# A study made the old way can be redone at once; otherwise a market is studied at most about once a day.
METHOD_VERSION = 2


def new_settings(db: Session, user, symbol: str) -> dict:
    st = user.settings
    c = costs.default_costs(symbol)
    return {"start_money": START_MONEY, "risk_pct": st.risk_per_trade_pct, **c, "min_size": costs.min_size(symbol),
            "long_only": evidence.long_only(symbol), "library": templates_for(db, user.id), "method": METHOD_VERSION}


def take_lease(db: Session, run_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    until = (datetime.now(timezone.utc) + timedelta(seconds=LEASE_S)).isoformat()
    row = db.execute(text(
        "UPDATE mind_runs SET meta = jsonb_set(meta, '{lease_until}', to_jsonb(CAST(:until AS text))) "
        "WHERE id = :id AND user_id = :uid AND COALESCE((meta->>'lease_until')::timestamptz, 'epoch') < now() RETURNING id"),
        {"until": until, "id": run_id, "uid": user_id}).first()
    db.commit()
    return row is not None


def release_lease(run: MindRun) -> None:
    m = dict(run.meta)
    m.pop("lease_until", None)
    run.meta = m
    flag_modified(run, "meta")


def _set(run: MindRun, status: str | None = None, step: str | None = None, progress: int | None = None) -> None:
    if status:
        run.status = status
    if step is not None:
        run.step = step[:120]
    if progress is not None:
        run.progress = max(run.progress or 0, min(100, progress))


def jobs_for(run: MindRun) -> list[list]:
    jobs = [["price", run.symbol, run.timeframe]]
    pair = costs.conversion_pair(run.symbol)
    if pair:
        jobs.append(["price", pair[0], "1day"])
    return jobs


def setup_for(db: Session, run: MindRun, book: indicators.Book) -> engine.Setup:
    s = run.settings
    q2usd, _note = data.usd_rates(db, run.symbol, book)
    # min size 0: the study measures the strategies' edge; whether YOUR account could place each trade is reported apart.
    return engine.Setup(start_money=s["start_money"], risk_pct=s["risk_pct"], spread_pct=s["spread_pct"], fee_pct=s["fee_pct"],
                        slippage_pct=s["slippage_pct"], overnight_pct=s.get("overnight_pct", 0.0), min_kind="money",
                        min_value=0.0, pip=costs.pip_size(run.symbol), max_leverage=1000.0, q2usd=q2usd)


def step(db: Session, run: MindRun) -> dict:
    t0 = time.perf_counter()
    w = dict(run.meta.get("work") or {"jobs": jobs_for(run), "k": 0, "sub": {}})

    def save_work():
        run.meta = {**run.meta, "work": w}
        flag_modified(run, "meta")

    if run.status in ("queued", "loading"):
        _set(run, "loading", "Getting past prices…", 5)
        jobs = w["jobs"]
        while w["k"] < len(jobs):
            job = jobs[w["k"]]
            r = data.fetch_step(db, job[1], job[2], w["sub"])
            if not r["done"]:
                _set(run, step=r.get("note") or "Getting past prices…", progress=10 + 50 * w["k"] // len(jobs))
                save_work()
                return {"wait_seconds": r.get("wait_seconds", 0)}
            w["k"] += 1
            w["sub"] = {}
            _set(run, step=r.get("note"), progress=15 + 50 * w["k"] // len(jobs))
            save_work()
            if time.perf_counter() - t0 > STEP_BUDGET_S or r.get("note", "").startswith(("Downloaded", "Built")):
                return {"wait_seconds": 0}
        _set(run, "testing", "Studying every strategy in every market type…", 75)
        return {"wait_seconds": 0}

    if run.status == "testing":
        s = run.settings
        candles = data.load(db, run.symbol, run.timeframe)
        if len(candles) < MIN_CANDLES:
            raise ValueError(f"Only {len(candles)} candles of past prices are available. Market Mind needs at least {MIN_CANDLES}.")
        book = indicators.Book(candles)
        setup = setup_for(db, run, book)
        lib = evidence.library_for(run.symbol, s["library"])
        res = evidence.study(book, run.symbol, setup, lib, s["risk_pct"], s["start_money"])
        res["library"] = [{"key": x["key"], "name": x["name"], "family": x["family"], "version": x["version"],
                           "configs": [{"key": c["key"], "label": c["label"]} for c in x["configs"]]} for x in lib]
        run.results, run.verdict = res, res["verdict"]["code"]
        run.live_allowed = bool(res["live_allowed"])
        run.finished_at = datetime.now(timezone.utc)
        _set(run, "done", "Finished", 100)
        meta = dict(run.meta)
        meta.pop("work", None)
        run.meta = meta
        flag_modified(run, "meta")
    return {"wait_seconds": 0}
