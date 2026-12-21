"""Academy API. Every query is limited to the signed-in user's own sources."""
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.academy import analyse, blob, extract, gemini, pipeline
from app.academy.search import search
from app.auth.deps import client_ip, get_current_user
from app.core import audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.logging import log
from app.models import AcademySource, StrategySpec, User
from app.core.platform import check_limit
from app.core.db import SessionLocal

router = APIRouter(prefix="/academy", tags=["academy"])

DIRECT_UPLOAD_MAX = 4 * 1024 * 1024  # the website's proxy accepts about 4.5 MB per request
CONTENT_TYPES = {"pdf": "application/pdf", "csv": "text/csv", "text": "text/plain"}
DETAIL_TEXT_MAX = 300_000


def _uid(raw: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw)
    except ValueError:
        raise HTTPException(404, "Not found.") from None


def _get(db: Session, user: User, source_id: str) -> AcademySource:
    src = db.scalar(select(AcademySource).where(AcademySource.id == _uid(source_id), AcademySource.user_id == user.id))
    if not src:
        raise HTTPException(404, "This source doesn't exist or was deleted.")
    return src


def _summary(s: AcademySource) -> dict:
    return {"id": str(s.id), "kind": s.kind, "title": s.title, "url": s.url, "author": s.author, "filename": s.filename,
            "size_bytes": s.size_bytes, "status": s.status, "step": s.step, "progress": s.progress, "error": s.error,
            "created_at": s.created_at.isoformat(), "has_notes": bool(s.notes), "strategies": s.meta.get("strategies", 0),
            "chunks": s.meta.get("chunks", 0), "original_kept": bool(s.blob_url)}


def _spec_out(sp: StrategySpec, source: AcademySource | None = None, db: Session | None = None) -> dict:
    from app.strategy.service import latest_lab
    f = sp.fields
    lab = latest_lab(db, sp) if db is not None else None
    return {"id": str(sp.id), "source_id": str(sp.source_id), "source_title": source.title if source else f.get("source"),
            "name": sp.name, "fields": {k: f.get(k) for k in analyse.SPEC_KEYS}, "where": f.get("where"),
            "claimed_results": f.get("claimed_results"), "edited_fields": sp.edited_fields,
            "completeness_pct": sp.completeness_pct, "missing": analyse.missing(f), "gates": analyse.gates(f, lab),
            "status": sp.status, "can_trade": False,
            "status_note": "Research only, so it can't trade. It must pass every check below first.",
            "updated_at": sp.updated_at.isoformat()}


def _new(db: Session, user: User, request: Request, **kw) -> AcademySource:
    src = AcademySource(user_id=user.id, status="queued", step="Waiting to start", progress=0, meta={}, **kw)
    db.add(src)
    db.flush()
    audit.record(db, "academy.add", "academy", user.id, {"source": str(src.id), "kind": src.kind}, client_ip(request))
    db.commit()
    return src


@router.get("/status")
def status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    count, used = db.execute(select(func.count(), func.coalesce(func.sum(AcademySource.size_bytes), 0))
                             .where(AcademySource.user_id == user.id)).one()
    return {"ai_connected": gemini.configured(), "file_store_connected": blob.configured(),
            "max_file_mb": get_settings().academy_max_file_mb, "direct_upload_mb": 4, "sources": count,
            "file_bytes_used": int(used), "file_store_free_bytes": 1024 ** 3}


@router.get("/sources")
def list_sources(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(AcademySource).where(AcademySource.user_id == user.id).order_by(AcademySource.created_at.desc()).limit(200))
    return [_summary(s) for s in rows]


class YoutubeIn(BaseModel):
    url: str = Field(min_length=5, max_length=500)


@router.post("/sources/youtube", status_code=201)
def add_youtube(body: YoutubeIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    check_limit(db, user, "academy")
    vid = extract.youtube_id(body.url)
    if not vid:
        raise HTTPException(422, "That doesn't look like a YouTube video link. Copy the link from the video's Share button.")
    dup = db.scalar(select(AcademySource).where(AcademySource.user_id == user.id, AcademySource.kind == "youtube",
                                                AcademySource.url == f"https://www.youtube.com/watch?v={vid}"))
    if dup:
        raise HTTPException(409, "This video is already in your library.")
    info = extract.youtube_details(vid)
    if info.get("ok") is False:
        raise HTTPException(422, info["note"])
    src = _new(db, user, request, kind="youtube", title=info.get("title") or f"YouTube video {vid}", author=info.get("author") or None,
               url=f"https://www.youtube.com/watch?v={vid}")
    return _summary(src)


class TextIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=20, max_length=extract.MAX_PASTE_CHARS)


@router.post("/sources/text", status_code=201)
def add_text(body: TextIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    check_limit(db, user, "academy")
    content = body.text.replace("\r\n", "\n").replace("\x00", "").strip()
    src = _new(db, user, request, kind="note", title=body.title.strip(), text=content, text_source="pasted", size_bytes=len(content.encode()))
    return _summary(src)


def _add_file(db: Session, user: User, request: Request, filename: str, data: bytes, blob_url: str | None) -> AcademySource:
    max_bytes = get_settings().academy_max_file_mb * 1024 * 1024
    if len(data) > max_bytes:
        raise HTTPException(413, f"This file is bigger than {get_settings().academy_max_file_mb} MB.")
    if not data:
        raise HTTPException(422, "This file is empty.")
    try:
        kind = extract.sniff_kind(filename, data)
        text_, text_source, meta = None, None, {}
        if kind == "pdf":
            pages = extract.pdf_pages(data)
            meta["pages"] = len(pages)
            if extract.has_real_text(pages):
                text_, text_source = extract.pages_to_text(pages), "pdf_text"
            elif not blob_url and not blob.configured():
                raise extract.ExtractError("This PDF is made of pictures (scanned). Reading it needs the private file store, which isn't connected yet.")
        else:
            text_ = extract.decode_text(data)
            text_source = "file"
            if kind == "csv":
                meta["csv_profile"] = extract.csv_profile(text_)
                text_ = extract.csv_profile_text(meta["csv_profile"]) + "\n\nFirst lines of the file:\n" + "\n".join(text_.splitlines()[:30])
            elif len(text_.strip()) < 20:
                raise extract.ExtractError("This file has almost no text.")
    except extract.ExtractError as e:
        if blob_url:
            try:
                blob.delete([blob_url])
            except blob.BlobError:
                pass
        raise HTTPException(422, str(e)) from None
    if not blob_url and blob.configured():
        try:
            blob_url = blob.put(f"{blob.user_prefix(user.id)}{filename}", data, CONTENT_TYPES[kind])
        except blob.BlobError as e:  # the text is still saved; only the original copy is missing
            log.warning("blob put failed", extra={"extra_fields": {"error": str(e)}})
            meta["original_note"] = "The original file couldn't be stored, but its text was saved."
    title = filename.rsplit(".", 1)[0].replace("_", " ").strip()[:300] or filename
    src = _new(db, user, request, kind=kind, title=title, filename=filename[:255], size_bytes=len(data), blob_url=blob_url,
               text=text_, text_source=text_source)
    src.meta = meta
    db.commit()
    return src


def _safe_name(name: str) -> str:
    name = (name or "file").replace("\\", "/").split("/")[-1].strip()
    return "".join(ch for ch in name if ch.isprintable())[:200] or "file"


@router.post("/upload", status_code=201)
async def upload_small(request: Request, filename: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    check_limit(db, user, "academy")
    """Files up to 4 MB come straight here. Bigger files go to the private file store first (see /sources/file)."""
    data = bytearray()
    async for part in request.stream():
        data.extend(part)
        if len(data) > DIRECT_UPLOAD_MAX:
            raise HTTPException(413, "Files over 4 MB are sent through the file store.")
    return _summary(_add_file(db, user, request, _safe_name(filename), bytes(data), None))


class ClientTokenIn(BaseModel):
    type: str
    payload: dict


@router.post("/client-token")
def client_token(body: ClientTokenIn, user: User = Depends(get_current_user)):
    """The browser asks here before putting a big file (over 4 MB) straight into the private file store.
    The permission only covers this user's own folder, PDF/text/CSV files, and the size limit."""
    with SessionLocal() as db:
        check_limit(db, user, "academy")
    if not blob.configured():
        raise HTTPException(503, "The private file store isn't connected yet, so only files up to 4 MB work.")
    if body.type != "blob.generate-client-token":
        raise HTTPException(400, "Unsupported request.")
    pathname = str(body.payload.get("pathname") or "")
    if not pathname.startswith(blob.user_prefix(user.id)) or ".." in pathname or len(pathname) > 300 or "//" in pathname:
        raise HTTPException(403, "This file can't be stored there.")
    max_bytes = get_settings().academy_max_file_mb * 1024 * 1024
    return {"type": "blob.generate-client-token", "clientToken": blob.client_token(pathname, max_bytes)}


class StoredFileIn(BaseModel):
    blob_url: str = Field(max_length=1000)
    filename: str = Field(min_length=1, max_length=255)


@router.post("/sources/file", status_code=201)
def add_stored_file(body: StoredFileIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    check_limit(db, user, "academy")
    """A big file the browser already put in the private file store. We check it is ours, then read it."""
    if not blob.configured():
        raise HTTPException(503, "The private file store isn't connected yet.")
    if not blob.is_ours(body.blob_url, user.id):
        raise HTTPException(422, "That file isn't in your private file store.")
    try:
        data = blob.get(body.blob_url, get_settings().academy_max_file_mb * 1024 * 1024)
    except blob.BlobError as e:
        raise HTTPException(422, f"Couldn't open the uploaded file: {e}") from None
    return _summary(_add_file(db, user, request, _safe_name(body.filename), data, body.blob_url))


@router.post("/sources/{source_id}/process")
def process(source_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Does the next piece of work. The page calls this again until the source is ready."""
    src = _get(db, user, source_id)
    if src.status in pipeline.TERMINAL:
        return {**_summary(src), "wait_seconds": 0}
    if not pipeline.take_lease(db, src.id, user.id):
        db.refresh(src)
        return {**_summary(src), "wait_seconds": 3, "busy": True}
    db.refresh(src)
    try:
        out = pipeline.step(db, src)
        pipeline.release_lease(db, src)
        db.commit()
    except Exception as e:  # never leave a source stuck half-way
        log.exception("academy step failed")
        db.rollback()
        src = _get(db, user, source_id)
        src.status, src.step = "failed", "Something went wrong"
        src.error = f"Something went wrong while working on this source ({type(e).__name__}). You can try again."
        pipeline.release_lease(db, src)
        db.commit()
        out = {}
    return {**_summary(src), "wait_seconds": out.get("wait_seconds", 0)}


class TranscriptIn(BaseModel):
    text: str = Field(min_length=50, max_length=extract.MAX_PASTE_CHARS)


@router.post("/sources/{source_id}/transcript")
def paste_transcript(source_id: str, body: TranscriptIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    src = _get(db, user, source_id)
    if src.kind != "youtube":
        raise HTTPException(422, "Only videos take a pasted transcript.")
    src.text = extract.normalise_transcript(body.text.replace("\x00", ""))
    src.text_source = "pasted_transcript"
    src.error = None
    src.status, src.progress = "reading", 30
    pipeline._finish_reading(db, src)
    audit.record(db, "academy.transcript", "academy", user.id, {"source": str(src.id)}, client_ip(request))
    db.commit()
    return _summary(src)


@router.post("/sources/{source_id}/retry")
def retry(source_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Starts a source again. Text already read is kept, so only the failed part is redone."""
    src = _get(db, user, source_id)
    if src.status not in ("failed", "ready", "needs_transcript"):
        raise HTTPException(409, "This source is still being worked on.")
    src.meta = {k: v for k, v in src.meta.items() if k in ("pages", "csv_profile", "original_note")}
    src.error, src.progress = None, 0
    if src.text:  # the text was read before: redo the notes and search only
        src.status = "reading"
        pipeline._finish_reading(db, src)
    else:
        src.status, src.step = "queued", "Starting again…"
    audit.record(db, "academy.retry", "academy", user.id, {"source": str(src.id)}, client_ip(request))
    db.commit()
    return _summary(src)


@router.get("/sources/{source_id}")
def detail(source_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    src = _get(db, user, source_id)
    specs = db.scalars(select(StrategySpec).where(StrategySpec.source_id == src.id).order_by(StrategySpec.completeness_pct.desc()))
    text_ = src.text or ""
    return {**_summary(src), "notes": src.notes, "notes_by": src.notes_by, "notes_error": src.meta.get("notes_error"),
            "embed_error": src.meta.get("embed_error"), "partial_reason": src.meta.get("partial_reason"),
            "original_note": src.meta.get("original_note"), "pages": src.meta.get("pages"),
            "text_source": src.text_source, "text": text_[:DETAIL_TEXT_MAX], "text_truncated": len(text_) > DETAIL_TEXT_MAX,
            "text_chars": len(text_), "strategy_specs": [_spec_out(s, src, db) for s in specs]}


@router.delete("/sources/{source_id}", status_code=204)
def remove(source_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    src = _get(db, user, source_id)
    if src.blob_url:
        try:
            blob.delete([src.blob_url])
        except blob.BlobError as e:
            raise HTTPException(502, f"Couldn't delete the stored file, so nothing was deleted. Please try again. ({e})") from None
    audit.record(db, "academy.delete", "academy", user.id, {"source": str(src.id), "kind": src.kind}, client_ip(request))
    db.delete(src)
    db.commit()


@router.get("/strategies")
def strategies(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(StrategySpec, AcademySource).join(AcademySource, AcademySource.id == StrategySpec.source_id)
                      .where(StrategySpec.user_id == user.id).order_by(StrategySpec.updated_at.desc()).limit(300)).all()
    return [_spec_out(sp, src, db) for sp, src in rows]


class SpecPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    fields: dict[str, str | None] = Field(default_factory=dict)


@router.patch("/strategies/{spec_id}")
def edit_spec(spec_id: str, body: SpecPatch, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The user fills in or corrects parts of a strategy. Status stays research only."""
    sp = db.scalar(select(StrategySpec).where(StrategySpec.id == _uid(spec_id), StrategySpec.user_id == user.id))
    if not sp:
        raise HTTPException(404, "This strategy doesn't exist or was deleted.")
    unknown = set(body.fields) - set(analyse.SPEC_KEYS)
    if unknown:
        raise HTTPException(422, f"Unknown part: {', '.join(sorted(unknown))}.")
    fields = dict(sp.fields)
    changed = []
    for k, v in body.fields.items():
        v = (v or "").strip()[:1500] or None
        if fields.get(k) != v:
            fields[k] = v
            changed.append(k)
    if body.name and body.name.strip() != sp.name:
        sp.name = body.name.strip()
        changed.append("name")
    sp.fields = fields
    sp.edited_fields = sorted(set(sp.edited_fields) | set(changed))
    sp.completeness_pct = analyse.completeness(fields)
    audit.record(db, "academy.strategy_edit", "academy", user.id, {"strategy": str(sp.id), "changed": changed}, client_ip(request))
    db.commit()
    return _spec_out(sp, db.get(AcademySource, sp.source_id), db)


@router.get("/search")
def search_library(q: str, source_id: str | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    sid = _uid(source_id) if source_id else None
    return search(db, user.id, q, limit=10, source_id=sid)
