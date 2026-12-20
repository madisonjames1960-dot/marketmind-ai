"""Works through one Strategy Lab test in small steps, like the Academy does.

queued → loading (download/save past prices, one piece per call) → testing → done | failed

The Lab page calls POST /api/lab/runs/{id}/process again and again. Each call does at
most one download (or the test itself), so it finishes well inside the website's limits."""
from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.academy import blob
from app.academy.extract import decode_text
from app.models import AcademySource, BacktestRun, PriceHistory
from app.strategy import costs, data, engine, indicators

log = logging.getLogger("marketmind.lab")

LEASE_S = 115
TERMINAL = ("done", "failed")
STEP_BUDGET_S = 25.0


def take_lease(db: Session, run_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    until = (datetime.now(timezone.utc) + timedelta(seconds=LEASE_S)).isoformat()
    row = db.execute(text(
        "UPDATE backtest_runs SET meta = jsonb_set(meta, '{lease_until}', to_jsonb(CAST(:until AS text))) "
        "WHERE id = :id AND user_id = :uid AND COALESCE((meta->>'lease_until')::timestamptz, 'epoch') < now() RETURNING id"),
        {"until": until, "id": run_id, "uid": user_id}).first()
    db.commit()
    return row is not None


def release_lease(run: BacktestRun) -> None:
    m = dict(run.meta)
    m.pop("lease_until", None)
    run.meta = m
    flag_modified(run, "meta")


def _set(run: BacktestRun, status: str | None = None, step: str | None = None, progress: int | None = None) -> None:
    if status:
        run.status = status
    if step is not None:
        run.step = step[:120]
    if progress is not None:
        run.progress = max(run.progress or 0, min(100, progress))


def jobs_for(run: BacktestRun) -> list[list]:
    jobs: list[list] = []
    if run.data_symbol.startswith("csv:"):
        jobs.append(["csv", run.data_symbol[4:]])
    else:
        jobs.append(["price", run.symbol, run.timeframe])
    pair = costs.conversion_pair(run.symbol)
    if pair:
        jobs.append(["price", pair[0], "1day"])
    return jobs


def _load_csv(db: Session, run: BacktestRun, source_id: str) -> str:
    sym = f"csv:{source_id}"
    if data.count(db, sym, "file"):
        return "Your file's prices were already saved."
    src = db.scalar(select(AcademySource).where(AcademySource.id == uuid.UUID(source_id), AcademySource.user_id == run.user_id))
    if not src:
        raise ValueError("The CSV file was deleted from the Academy.")
    if not src.blob_url:
        raise ValueError("The original CSV file wasn't kept, so the Lab can't read all of its rows. Add the file to the Academy again.")
    raw = blob.get(src.blob_url, 30 * 1024 * 1024)
    candles, info = data.parse_csv(decode_text(raw))
    data.save(db, sym, "file", candles)
    run.settings = {**run.settings, "csv": info}
    flag_modified(run, "settings")
    db.commit()
    return f"Read {info['rows']:,} rows from your file ({info['timeframe']} candles)."


def _setup(db: Session, run: BacktestRun, book: indicators.Book) -> tuple[engine.Setup, str | None]:
    s = run.settings
    q2usd, note = data.usd_rates(db, run.symbol, book)
    return engine.Setup(start_money=s["start_money"], risk_pct=s["risk_pct"], spread_pct=s["spread_pct"], fee_pct=s["fee_pct"],
                        slippage_pct=s["slippage_pct"], overnight_pct=s["overnight_pct"], min_kind=s["min_kind"],
                        min_value=s["min_value"], pip=costs.pip_size(run.symbol), max_leverage=s.get("max_leverage", 1.0),
                        q2usd=q2usd), note


def step(db: Session, run: BacktestRun) -> dict:
    t0 = time.perf_counter()
    meta = dict(run.meta)
    w = dict(meta.get("work") or {"jobs": jobs_for(run), "k": 0, "sub": {}})

    def save_work():
        run.meta = {**run.meta, "work": w}
        flag_modified(run, "meta")

    if run.status in ("queued", "loading"):
        _set(run, "loading", "Getting past prices…", 5)
        jobs = w["jobs"]
        while w["k"] < len(jobs):
            job = jobs[w["k"]]
            if job[0] == "csv":
                note = _load_csv(db, run, job[1])
                w["k"] += 1
                w["sub"] = {}
                _set(run, step=note, progress=15 + 50 * w["k"] // len(jobs))
                save_work()
                return {"wait_seconds": 0}
            r = data.fetch_step(db, job[1], job[2], w["sub"])
            if not r["done"]:
                _set(run, step=r.get("note") or "Getting past prices…", progress=10 + 50 * w["k"] // len(jobs) + min(20, w["sub"].get("got", 0) // 500))
                save_work()
                return {"wait_seconds": r.get("wait_seconds", 0)}
            w["k"] += 1
            w["sub"] = {}
            _set(run, step=r.get("note"), progress=15 + 50 * w["k"] // len(jobs))
            save_work()
            if time.perf_counter() - t0 > STEP_BUDGET_S or r.get("note", "").startswith(("Downloaded", "Built")):
                return {"wait_seconds": 0}
        _set(run, "testing", "Running the tests…", 75)
        return {"wait_seconds": 0}

    if run.status == "testing":
        s = run.settings
        tf = "file" if run.data_symbol.startswith("csv:") else run.timeframe
        candles = data.load(db, run.data_symbol, tf, s.get("date_from"), s.get("date_to"))
        if len(candles) < 200:
            raise ValueError(f"Only {len(candles)} candles of past prices are available for this choice. The Lab needs at least 200.")
        book = indicators.Book(candles)
        setup, rate_note = _setup(db, run, book)
        res = engine.run_all(book, s["rules"], setup, seed=run.id.int % (2 ** 31), costs_ok=s.get("costs_ok", True))
        if rate_note:
            res["warnings"].append(rate_note)
        if s.get("untestable"):
            res["warnings"].insert(0, "Tested without: " + "; ".join((u["text"] or u["why"] or u["part"]).rstrip(". ") for u in s["untestable"])[:500] + ".")
        if run.symbol in {m["symbol"] for m in data.testable_markets() if m["asset_class"] in ("crypto", "stock", "etf", "commodity")} \
                and run.symbol != "XAUUSD" and s["rules"]["direction"] in ("short", "both"):
            res["warnings"].append("Sell (short) trades here assume a broker that allows short selling. Coinbase spot and most share apps don't.")
        run.results, run.gates, run.verdict = res, res["gates"], res["verdict"]["code"]
        run.finished_at = datetime.now(timezone.utc)
        _set(run, "done", "Finished", 100)
        meta = dict(run.meta)
        meta.pop("work", None)
        run.meta = meta
        flag_modified(run, "meta")
        return {"wait_seconds": 0}
    return {"wait_seconds": 0}


def candle_count(db: Session, symbol: str, tf: str) -> int:
    return data.count(db, symbol, tf)


__all__ = ["step", "take_lease", "release_lease", "TERMINAL", "PriceHistory"]
