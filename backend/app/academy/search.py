"""Finding passages in the user's library: by meaning (pgvector) and by words
(Postgres full-text search), merged so either one alone still works."""
import re
import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.academy import gemini

RRF_K = 60


def _vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.7f}" for x in v) + "]"


def _or_query(q: str) -> str | None:
    words = [w for w in re.findall(r"[A-Za-z0-9]{2,}", q.lower())][:12]
    return " | ".join(words) if words else None


def search(db: Session, user_id: uuid.UUID, query: str, limit: int = 8, source_id: uuid.UUID | None = None) -> dict:
    query = (query or "").strip()[:500]
    if not query:
        return {"results": [], "mode": "none"}
    limit = max(1, min(limit, 20))
    where = "c.user_id = :u" + (" AND c.source_id = :s" if source_id else "")
    params: dict = {"u": user_id, "s": source_id, "q": query}
    ranks: dict[int, float] = {}
    how: dict[int, set] = {}

    vec = gemini.embed_query(query)
    if vec is not None:
        rows = db.execute(text(f"SELECT c.id FROM academy_chunks c WHERE {where} AND c.embedding IS NOT NULL "
                               "ORDER BY c.embedding <=> CAST(:v AS vector) LIMIT 25"), {**params, "v": _vec(vec)}).all()
        for i, r in enumerate(rows):
            ranks[r.id] = ranks.get(r.id, 0) + 1 / (RRF_K + i)
            how.setdefault(r.id, set()).add("meaning")

    rows = db.execute(text(f"SELECT c.id FROM academy_chunks c, websearch_to_tsquery('english', :q) q WHERE {where} AND c.tsv @@ q "
                           "ORDER BY ts_rank_cd(c.tsv, q) DESC LIMIT 25"), params).all()
    if not rows and (oq := _or_query(query)):
        rows = db.execute(text(f"SELECT c.id FROM academy_chunks c, to_tsquery('english', :oq) q WHERE {where} AND c.tsv @@ q "
                               "ORDER BY ts_rank_cd(c.tsv, q) DESC LIMIT 25"), {**params, "oq": oq}).all()
    for i, r in enumerate(rows):
        ranks[r.id] = ranks.get(r.id, 0) + 1 / (RRF_K + i)
        how.setdefault(r.id, set()).add("words")

    top = sorted(ranks, key=lambda k: -ranks[k])[:limit]
    if not top:
        return {"results": [], "mode": "meaning and words" if vec is not None else "words only"}
    rows = db.execute(text(
        "SELECT c.id, c.content, c.location, c.seconds, c.page, s.id AS source_id, s.title, s.kind, s.url, s.author "
        "FROM academy_chunks c JOIN academy_sources s ON s.id = c.source_id WHERE c.id = ANY(:ids) AND c.user_id = :u"),
        {"ids": top, "u": user_id}).all()
    by_id = {r.id: r for r in rows}
    results = []
    for cid in top:
        r = by_id.get(cid)
        if not r:
            continue
        link = None
        if r.kind == "youtube" and r.url:
            from app.academy.extract import youtube_id
            vid = youtube_id(r.url)
            link = f"https://www.youtube.com/watch?v={vid}" + (f"&t={r.seconds}s" if r.seconds is not None else "") if vid else None
        results.append({"source_id": str(r.source_id), "source_title": r.title, "source_kind": r.kind, "author": r.author,
                        "location": r.location, "page": r.page, "seconds": r.seconds, "link": link,
                        "excerpt": r.content[:1600], "matched_by": sorted(how.get(cid, []))})
    return {"results": results, "mode": "meaning and words" if vec is not None else "words only (the AI isn't connected)"}
