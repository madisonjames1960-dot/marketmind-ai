"""Builds the weekly intelligence report from code-calculated numbers.

It scans the WHOLE researchable market list — independent of any broker
account (Rule 1). It never creates trades. A high score only makes a market
worth researching; any trade must still pass strategy and risk checks later.
"""
import logging
from datetime import date, datetime, timedelta, timezone
from statistics import mean
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.intelligence import calendar as cal
from app.intelligence import scoring
from app.intelligence.sentiment import market_mood
from app.market import service
from app.market.analytics import measure
from app.market.sources import SourceError
from app.market.universe import ASSET_CLASSES, UNIVERSE
from app.models import MarketScore, Notification, User, UserSettings, WeeklyReport
from app.research import sources as research

log = logging.getLogger("marketmind.intelligence")

OPPORTUNITY_THRESHOLD = 60.0  # minimum score (of 100) before a market can be a "top opportunity"
NO_OPPORTUNITY_TEXT = ("No sufficiently attractive opportunity identified. "
                       "Remaining unallocated is preferable under the current strategy rules.")
HISTORY_FRESH = timedelta(hours=20)


def scored_markets() -> list[dict]:
    return [m for m in UNIVERSE if m["can_research"] and m.get("history_source")]


def owner_timezone(db: Session) -> str:
    tz = db.scalar(select(UserSettings.timezone).join(User, User.id == UserSettings.user_id)
                   .where(User.is_active.is_(True)).order_by(User.created_at).limit(1))
    return tz or "Africa/Lagos"


def kind_for_today(tz: str, now: datetime | None = None) -> str:
    local = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(tz))
    return {6: "weekly", 0: "refresh"}.get(local.weekday(), "daily")


def week_start_for(tz: str, now: datetime | None = None) -> date:
    local = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(tz)).date()
    if local.weekday() == 6:  # Sunday prepares the coming week
        return local + timedelta(days=1)
    return local - timedelta(days=local.weekday())


def _headlines(db: Session) -> tuple[list[dict], str | None]:
    cached = service._cache_get(db, "news", "digest", timedelta(hours=1))
    if cached:
        return cached["items"], cached.get("note")
    items, notes = [], []
    for cat in ("general", "forex", "crypto"):
        try:
            got = research.finnhub_news(service.HTTP_TRANSPORT, category=cat, limit=40)
            items += got
        except SourceError as e:
            notes.append(str(e))
    seen, uniq = set(), []
    for it in items:
        if it["url"] not in seen:
            seen.add(it["url"])
            uniq.append(it)
    note = "; ".join(sorted(set(notes))) or None
    if uniq:
        research.save_sources(db, uniq, "news")
        service._cache_put(db, "news", "digest", {"items": uniq, "note": note})
        db.commit()
    return uniq, note


def _candles(db: Session, symbol: str) -> list[dict] | None:
    row = service._cache_get(db, "daily", symbol, None)
    return row["candles"] if row else None


def history_status(db: Session) -> dict:
    fresh, stale, missing = [], [], []
    now = datetime.now(timezone.utc)
    from app.models import MarketCache
    rows = {r.key: r.fetched_at for r in db.scalars(select(MarketCache).where(MarketCache.kind == "daily"))}
    for m in scored_markets():
        t = rows.get(m["symbol"])
        (missing if not t else fresh if now - t <= HISTORY_FRESH else stale).append(m["symbol"])
    return {"fresh": fresh, "stale": stale, "missing": missing, "total": len(scored_markets())}


def build_report(db: Session, kind: str, provider=None, now: datetime | None = None) -> WeeklyReport:
    now = now or datetime.now(timezone.utc)
    tz = owner_timezone(db)
    week_start = week_start_for(tz, now)
    limitations: list[str] = []

    try:
        calendar = cal.get_events(db)
        events = calendar["events"]
        if calendar.get("stale"):
            limitations.append("Economic calendar could not be refreshed; using the last copy.")
    except SourceError as e:
        calendar, events = {"events": [], "source": cal.SOURCE}, []
        limitations.append(f"Economic calendar unavailable ({e}). Event risk may be understated.")

    if not any(datetime.fromisoformat(e["time"]) > now for e in events):
        limitations.append("The economic calendar shows no upcoming events yet (the feed may not have switched to the new week). "
                           "Event risk may be understated — check again later.")

    news, news_note = _headlines(db)
    if news_note:
        limitations.append(f"News: {news_note}")
    headlines = [n["title"] for n in news]

    rows: list[dict] = []
    skipped: list[dict] = []
    for m in scored_markets():
        candles = _candles(db, m["symbol"])
        if not candles:
            skipped.append({"symbol": m["symbol"], "name": m["name"], "reason": "price history not loaded yet"})
            continue
        meas = measure(candles, m["asset_class"])
        if not meas.get("enough_data"):
            skipped.append({"symbol": m["symbol"], "name": m["name"], "reason": "not enough price history"})
            continue
        quote = service._cache_get(db, "quote", m["symbol"], None)
        ev7 = cal.events_for(m, events, now, 7)
        ev48 = len(cal.events_for(m, events, now, 2))
        mood = market_mood(m, headlines) if news else None
        sc = scoring.score_market(m, meas, quote, ev7, ev48, mood)
        reg = scoring.regime(candles, meas, ev48)
        rows.append({"market": m, "meas": meas, "quote": quote, "score": sc, "regime": reg, "events_7d": ev7, "events_48h": ev48,
                     "mood": mood, "calendar_week_pct": scoring.calendar_week_return(candles, week_start.isoformat()
                                                                                    if kind != "weekly" else (week_start - timedelta(days=7)).isoformat()),
                     "data_time": candles[-1]["time"]})

    rows.sort(key=lambda r: r["score"]["total"] or 0, reverse=True)

    # ---- Top 3 opportunities: score ≥ threshold, clear bias, no event in 48h, after-cost reward/risk ≥ 1.5
    top = []
    for r in rows:
        if len(top) == 3:
            break
        sc = r["score"]
        if (sc["total"] or 0) < OPPORTUNITY_THRESHOLD or sc["bias"] == "neutral" or r["events_48h"]:
            continue
        if r["market"].get("sub_class") in ("meme", "exotic"):
            continue
        setup = scoring.trade_setup(r["market"], r["meas"], r["quote"], sc["bias"])
        if setup["risk_reward_after_costs"] < 1.5:
            continue
        conflicts = scoring.conflicts_for(sc, r["meas"], r["events_7d"], r["regime"])
        conf = scoring.confidence(sc, setup, r["events_48h"], conflicts)
        evidence = [f"{v['label']}: {v['points']}/{v['max']} — {v['why']}" for k, v in sc["components"].items() if v["points"] is not None]
        top.append({"symbol": r["market"]["symbol"], "name": r["market"]["name"], "market": ASSET_CLASSES[r["market"]["asset_class"]],
                    "instrument": r["market"]["symbol"], "bias": sc["bias"], "score": sc["total"], **setup,
                    "supporting_evidence": evidence, "conflicting_evidence": conflicts, "confidence": conf,
                    "regime": scoring.REGIME_LABELS.get(r["regime"].get("regime"), "unknown"),
                    "data_timestamp": r["data_time"], "can_trade_now": r["market"]["can_trade"],
                    "next_step": "Research only. A strategy for it must pass the Strategy Lab, then paper trading and the risk engine, before any trade."})

    # ---- Markets to avoid
    avoid = []
    for r in rows:
        reasons = []
        if (r["score"]["total"] or 0) < 40:
            reasons.append(f"low score ({r['score']['total']})")
        if r["regime"].get("regime") in ("event_driven", "high_volatility"):
            reasons.append(scoring.REGIME_LABELS[r["regime"]["regime"]].lower())
        if r["market"].get("sub_class") == "meme":
            reasons.append("meme coin — very high risk")
        if r["market"]["symbol"] == "USDNGN":
            reasons.append("very wide spreads")
        if reasons:
            avoid.append({"symbol": r["market"]["symbol"], "name": r["market"]["name"], "reasons": reasons})
    avoid += [{"symbol": s["symbol"], "name": s["name"], "reasons": [s["reason"]]} for s in skipped]

    # ---- Categories
    categories = []
    for cls, label in ASSET_CLASSES.items():
        rs = [r for r in rows if r["market"]["asset_class"] == cls and r["score"]["total"] is not None]
        if rs:
            categories.append({"asset_class": cls, "label": label, "markets": len(rs),
                               "avg_score": round(mean(r["score"]["total"] for r in rs), 1),
                               "avg_1w_pct": round(mean(r["meas"]["return_1w_pct"] or 0 for r in rs), 2),
                               "best": rs[0]["market"]["name"]})
    categories.sort(key=lambda c: c["avg_score"], reverse=True)

    # ---- Momentum shifts: weekly pace vs 1-month weekly-average pace (in units of normal daily range)
    def accel(r):
        w, mo, atr = r["meas"].get("return_1w_pct"), r["meas"].get("return_1m_pct"), r["meas"].get("avg_daily_range_pct")
        if w is None or mo is None or not atr:
            return None
        return round((w - mo / 4.3) / atr, 2)
    with_acc = [(accel(r), r) for r in rows if accel(r) is not None]
    gaining = [{"symbol": r["market"]["symbol"], "name": r["market"]["name"], "acceleration": a, "return_1w_pct": r["meas"]["return_1w_pct"]}
               for a, r in sorted(with_acc, key=lambda x: -abs(x[0])) if a > 0.8 and (r["meas"]["return_1w_pct"] or 0) * (r["meas"]["return_1m_pct"] or 0) >= 0][:6]
    losing = [{"symbol": r["market"]["symbol"], "name": r["market"]["name"], "return_1w_pct": r["meas"]["return_1w_pct"],
               "return_1m_pct": r["meas"]["return_1m_pct"]}
              for a, r in with_acc if (r["meas"]["return_1m_pct"] or 0) and (r["meas"]["return_1w_pct"] or 0) * (r["meas"]["return_1m_pct"] or 0) < 0][:6]

    # ---- Events (high + medium impact, next 7 days)
    end = now + timedelta(days=7)
    upcoming = [e for e in events if e["impact"] in ("High", "Medium") and now <= datetime.fromisoformat(e["time"]) <= end]

    # ---- Previous report: rank changes + invalidated ideas
    prev = db.scalar(select(WeeklyReport).order_by(WeeklyReport.generated_at.desc()).limit(1))
    invalidated, changes = [], []
    if prev:
        by_sym = {r["market"]["symbol"]: r for r in rows}
        for idea in prev.payload.get("top_opportunities", []):
            cur = by_sym.get(idea["symbol"])
            if not cur:
                continue
            last = cur["meas"]["last_close"]
            hit = last <= idea["stop_area"] if idea["bias"] == "long" else last >= idea["stop_area"]
            if hit:
                invalidated.append({"symbol": idea["symbol"], "name": idea["name"], "bias": idea["bias"],
                                    "stop_area": idea["stop_area"], "last": last, "reason": "price reached the stop area"})
            elif cur["score"]["bias"] != idea["bias"]:
                invalidated.append({"symbol": idea["symbol"], "name": idea["name"], "bias": idea["bias"],
                                    "reason": f"bias changed to {cur['score']['bias']}"})
        prev_rank = {s["symbol"]: i for i, s in enumerate(prev.payload.get("scores", []))}
        for i, r in enumerate(rows[:15]):
            p = prev_rank.get(r["market"]["symbol"])
            if p is not None and abs(p - i) >= 5:
                changes.append({"symbol": r["market"]["symbol"], "name": r["market"]["name"], "from_rank": p + 1, "to_rank": i + 1})

    # ---- Overall conditions (numbers only)
    reg_counts: dict[str, int] = {}
    for r in rows:
        k = r["regime"].get("regime")
        if k:
            reg_counts[scoring.REGIME_LABELS[k]] = reg_counts.get(scoring.REGIME_LABELS[k], 0) + 1
    up = sum(1 for r in rows if (r["meas"]["return_1w_pct"] or 0) > 0)
    overall = {"markets_scored": len(rows), "markets_up_1w": up, "markets_down_1w": len(rows) - up,
               "regimes": reg_counts, "high_impact_events_7d": sum(1 for e in upcoming if e["impact"] == "High"),
               "average_score": round(mean(r["score"]["total"] for r in rows), 1) if rows else None}

    found = bool(top)
    coverage = round(mean(r["score"]["coverage_pct"] for r in rows), 1) if rows else 0.0
    limitations += [
        "Fundamental & macro part (15 points) is not measured yet: no rates/growth/inflation data source is connected. Scores are scaled over the measured parts.",
        "Social sentiment is not connected (Reddit keys not added; X is paid). Sentiment uses headline word counts only — a rough signal.",
        "Liquidity uses market-structure tiers plus measured spreads where available; real broker spreads arrive in Phase 6.",
        "Setups are research ideas from fixed rules (1.5× and 3× average daily range). These setups themselves are not backtested; test your strategies in the Strategy Lab.",
        "Free data plans: prices may be delayed; forex/stock history refreshes once a day.",
    ]
    if skipped:
        limitations.append(f"{len(skipped)} market(s) not scored this time because their price history wasn't loaded.")
    report_conf = "low" if coverage < 70 or len(rows) < 25 else ("medium" if coverage < 90 else "high")

    max_risk = 0.25
    risk_alloc = ({"per_idea_pct": max_risk, "max_open_ideas": 2, "total_pct": round(max_risk * min(2, len(top)), 2),
                   "note": "From your risk limits. Ideas are research only until strategy and risk checks exist."}
                  if found else {"per_idea_pct": 0, "max_open_ideas": 0, "total_pct": 0, "note": NO_OPPORTUNITY_TEXT})

    sources = [{"name": "Coinbase Exchange public data", "used_for": "crypto prices and history"},
               {"name": "Twelve Data", "used_for": "forex, gold, stock/ETF history"},
               {"name": "Finnhub", "used_for": "stock/ETF quotes, news headlines"},
               {"name": calendar.get("source", cal.SOURCE), "used_for": "economic calendar", "retrieved_at": calendar.get("retrieved_at")}]
    news_used = [{"title": n["title"], "url": n["url"], "publisher": n["publisher"], "age": n["age"],
                  "reliability": research.CATEGORY_LABELS.get(n["category"], "Unverified")} for n in news[:12]]

    priorities = [f"Research {t['name']}: confirm the {t['bias']} setup — {t['entry_conditions'].lower()}." for t in top]
    priorities += [f"Watch {e['currency']} {e['title']} ({e['time'][:16].replace('T', ' ')} UTC)." for e in upcoming if e["impact"] == "High"][:3]
    if not priorities:
        priorities = ["No market met the bar. Keep watching the highest-scoring markets for a cleaner setup."]

    scores_payload = [{"symbol": r["market"]["symbol"], "name": r["market"]["name"], "asset_class": r["market"]["asset_class"],
                       "total": r["score"]["total"], "coverage_pct": r["score"]["coverage_pct"], "bias": r["score"]["bias"],
                       "regime": scoring.REGIME_LABELS.get(r["regime"].get("regime")) if r["regime"].get("regime") else None,
                       "return_1w_pct": r["meas"]["return_1w_pct"], "calendar_week_pct": r["calendar_week_pct"],
                       "return_1m_pct": r["meas"]["return_1m_pct"], "last": r["meas"]["last_close"], "data_time": r["data_time"],
                       "components": {k: {"points": v["points"], "max": v["max"]} for k, v in r["score"]["components"].items()}}
                      for r in rows]

    payload = {
        "overall_conditions": overall,
        "best_categories": categories,
        "momentum_increasing": gaining,
        "momentum_losing": losing,
        "upcoming_events": upcoming[:40],
        "news_summary": news_used,
        "social_sentiment": {"available": False, "note": "Reddit is not connected yet and X's API is paid. Nothing is inferred."},
        "scores": scores_payload,
        "top_opportunities": top,
        "no_opportunity_message": None if found else NO_OPPORTUNITY_TEXT,
        "markets_to_avoid": avoid,
        "research_priorities": priorities,
        "risk_allocation": risk_alloc,
        "conflicting_evidence": [{"symbol": t["symbol"], "points": t["conflicting_evidence"]} for t in top],
        "sources": sources,
        "confidence": {"level": report_conf, "coverage_pct": coverage},
        "limitations": limitations,
        "invalidated_ideas": invalidated,
        "rank_changes": changes,
        "scoring_method": {"weights": scoring.WEIGHTS, "threshold": OPPORTUNITY_THRESHOLD,
                           "note": "All numbers are calculated by code from measured data. The AI only writes the summary text."},
        "returns_note": "1W = rolling last 7 days (crypto) or 5 trading days; 'This week' = calendar week so far.",
    }

    report = WeeklyReport(kind=kind, week_start=week_start.isoformat(), timezone=tz, generated_at=now,
                          opportunity_found=found, coverage_pct=coverage, payload=payload)
    report.narrative, report.narrative_source = _narrative(payload, provider)
    db.add(report)
    db.flush()
    for r in rows:
        db.add(MarketScore(report_id=report.id, symbol=r["market"]["symbol"], asset_class=r["market"]["asset_class"],
                           total=r["score"]["total"], coverage_pct=r["score"]["coverage_pct"], bias=r["score"]["bias"],
                           regime=r["regime"].get("regime"), components=r["score"]["components"],
                           inputs={"measurements": r["meas"], "regime": r["regime"], "mood": r["mood"],
                                   "events_7d": [f"{e['currency']} {e['title']} {e['time']}" for e in r["events_7d"]],
                                   "spread_pct": (r["quote"] or {}).get("spread_pct")},
                           data_time=r["data_time"]))
    _notify(db, report, prev)
    db.commit()
    return report


def _template_summary(p: dict) -> str:
    o = p["overall_conditions"]
    parts = [f"{o['markets_scored']} markets scored: {o['markets_up_1w']} rose and {o['markets_down_1w']} fell over the last week."]
    if p["best_categories"]:
        b = p["best_categories"][0]
        parts.append(f"Strongest group: {b['label']} (average score {b['avg_score']}).")
    if o["high_impact_events_7d"]:
        parts.append(f"{o['high_impact_events_7d']} high-impact economic events are due in the next 7 days.")
    if p["top_opportunities"]:
        parts.append("Top research ideas: " + "; ".join(f"{t['name']} ({t['bias']}, score {t['score']})" for t in p["top_opportunities"]) + ".")
    else:
        parts.append(NO_OPPORTUNITY_TEXT)
    return " ".join(parts)


def _narrative(payload: dict, provider) -> tuple[str, str]:
    base = _template_summary(payload)
    if provider is None:
        return base, "template"
    digest = {k: payload[k] for k in ("overall_conditions", "best_categories", "momentum_increasing", "momentum_losing",
                                      "top_opportunities", "no_opportunity_message", "markets_to_avoid", "limitations")}
    digest["upcoming_high_impact"] = [e for e in payload["upcoming_events"] if e["impact"] == "High"][:10]
    system = ("You write the summary of a weekly market report for a beginner trader, in simple everyday words. "
              "Use ONLY the numbers and facts in the JSON you are given. Do not add any number, price, date, event or claim that is not in it. "
              "Do not give personal financial advice or promise profits. 2 short paragraphs, under 170 words. "
              "If top_opportunities is empty, say clearly that no opportunity met the bar and staying out is preferable.")
    try:
        import json
        res = provider.run(system, [{"role": "user", "content": json.dumps(digest, default=str)[:24000]}], [], lambda n, a: {})
        text = (res.text or "").strip()
        if text:
            return text, f"{res.provider}:{res.model}"
    except Exception as e:  # the report must never depend on the AI being up
        log.warning("narrative failed", extra={"extra_fields": {"error": str(e)[:200]}})
    return base, "template"


def _notify(db: Session, report: WeeklyReport, prev: WeeklyReport | None) -> None:
    p = report.payload
    users = db.scalars(select(User.id).where(User.is_active.is_(True), User.approved_at.is_not(None))).all()
    msgs = []
    if report.kind in ("weekly", "refresh", "manual"):
        title = {"weekly": "Weekly outlook ready", "refresh": "Weekly outlook refreshed", "manual": "Outlook updated"}[report.kind]
        body = ("Top ideas: " + ", ".join(t["name"] for t in p["top_opportunities"])) if p["top_opportunities"] else NO_OPPORTUNITY_TEXT
        msgs.append(("report", title, body))
    else:
        prev_top = {t["symbol"] for t in (prev.payload.get("top_opportunities", []) if prev else [])}
        new = [t["name"] for t in p["top_opportunities"] if t["symbol"] not in prev_top]
        if new:
            msgs.append(("new_idea", "New research idea", "Now in the top list: " + ", ".join(new)))
    for inv in p["invalidated_ideas"]:
        msgs.append(("invalidated", f"Idea no longer valid: {inv['name']}", f"{inv['bias']} idea — {inv['reason']}."))
    top_syms = {t["symbol"] for t in p["top_opportunities"]}
    soon = [s for s in p["scores"] if s["symbol"] in top_syms]
    if soon and p["upcoming_events"]:
        nxt = [e for e in p["upcoming_events"] if e["impact"] == "High"
               and datetime.fromisoformat(e["time"]) <= report.generated_at + timedelta(hours=24)]
        if nxt:
            msgs.append(("event", "High-impact event within 24h", "; ".join(f"{e['currency']} {e['title']}" for e in nxt[:3])))
    for uid in users:
        for kind, title, body in msgs:
            db.add(Notification(user_id=uid, kind=kind, title=title[:200], body=body[:1000], link="/app/outlook"))
