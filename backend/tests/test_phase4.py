"""Phase 4: MarketMind Academy — reading, notes, strategy forms, search, file store, AI tools, safety."""
import hashlib
import json
import math
import re

import httpx
import pytest

from app.academy import analyse, blob, extract, gemini, pipeline
from app.academy import router as academy_router
from app.ai import tools as tools_module
from app.ai.tools import TOOLS, ToolContext, run_tool
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import AcademyChunk, AcademySource, ModelInvocation, StrategySpec, User
from tests.conftest import register

STORE = "teststore123"
TOKEN = f"vercel_blob_rw_{STORE}_secretpart"

TRANSCRIPT = """[00:05] Welcome. Today: the RSI bounce strategy on EUR/USD, 1 hour chart.
[00:40] Use RSI 14. Buy when RSI crosses back above 30 while price is above the 200 EMA.
[01:30] Put the stop-loss below the last swing low. Take profit at 2 times the risk.
[02:10] This strategy wins 90% of the time and never loses in trends."""

NOTES = {
    "summary": "A video about an RSI bounce strategy on EUR/USD.",
    "key_ideas": [{"text": "RSI can show when a pullback may be ending.", "where": "00:40"}],
    "trading_rules": [{"text": "Only buy above the 200 EMA.", "where": "00:40"}],
    "indicator_settings": [{"indicator": "RSI", "settings": "14, level 30", "where": "00:40"}, {"indicator": "EMA", "settings": "200"}],
    "entry_exit_logic": [{"text": "Buy when RSI crosses above 30.", "where": "00:40"}],
    "risk_principles": [{"text": "Stop below the swing low.", "where": "01:30"}],
    "unsupported_claims": [{"claim": "Wins 90% of the time", "why": "No trades or data shown.", "where": "02:10"}],
    "markets_mentioned": ["EUR/USD"],
    "strategies": [{"name": "RSI bounce", "where": "00:40", "market": "EUR/USD", "timeframe": "1 hour", "indicators": "RSI 14; EMA 200",
                    "entry_rules": "Buy when RSI(14) crosses above 30 and price is above the 200 EMA",
                    "exit_rules": "Take profit at 2R", "stop_loss": "Below the last swing low", "position_sizing": "not specified",
                    "risk_reward": "1:2", "market_conditions": None, "limitations": "", "claimed_results": "90% win rate"}],
}


def _vec(text: str) -> list[float]:
    """Deterministic fake embedding: words hashed into 768 slots, so similar text gets similar vectors."""
    v = [0.0] * gemini.EMBED_DIM
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        v[int(hashlib.md5(w.encode()).hexdigest(), 16) % gemini.EMBED_DIM] += 1
    n = math.sqrt(sum(x * x for x in v)) or 1
    return [x / n for x in v]


class Fake:
    """Pretend internet: Gemini, YouTube oEmbed and the Vercel Blob store."""

    def __init__(self):
        self.calls: list[str] = []
        self.blobs: dict[str, bytes] = {}
        self.deleted: list[str] = []
        self.video_error: int | None = None
        self.quota_left = 0  # how many 429s to return before working
        self.pdf_text = "[Page 1]\nScanned page about support and resistance zones, risk 1% per trade."

    def __call__(self, req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        self.calls.append(url)
        if "youtube.com/oembed" in url:
            if "PRIVATEvid1" in url:
                return httpx.Response(401)
            return httpx.Response(200, json={"title": "RSI Bounce Strategy", "author_name": "Trader Tom"})
        if "generativelanguage" in url:
            if self.quota_left > 0:
                self.quota_left -= 1
                return httpx.Response(429, json={"error": {"message": "quota"}})
            body = json.loads(req.content)
            if ":batchEmbedContents" in url:
                return httpx.Response(200, json={"embeddings": [{"values": _vec(r["content"]["parts"][0]["text"])} for r in body["requests"]]})
            parts = body["contents"][0]["parts"]
            system = body["systemInstruction"]["parts"][0]["text"]
            if any("fileData" in p for p in parts):
                if self.video_error:
                    return httpx.Response(self.video_error, json={"error": {"message": "Video not available"}})
                start = int(parts[0]["videoMetadata"]["startOffset"].rstrip("s"))
                return self._text(TRANSCRIPT if start == 0 else "NO_CONTENT")
            if any("inlineData" in p for p in parts):
                return self._text(self.pdf_text)
            if "join several partial summaries" in system:
                return self._text("Joined summary.")
            assert "<material>" in parts[0]["text"] and "UNTRUSTED DATA" in system
            return self._text(json.dumps(NOTES))
        if url.startswith("https://vercel.com/api/blob/delete"):
            self.deleted += json.loads(req.content)["urls"]
            return httpx.Response(200, json={})
        if url.startswith("https://vercel.com/api/blob/"):
            assert req.headers["authorization"] == f"Bearer {TOKEN}" and req.headers["x-vercel-blob-access"] == "private"
            path = req.url.params["pathname"]
            u = f"https://{STORE}.private.blob.vercel-storage.com/{path.rsplit('.', 1)[0]}-Ab12.{path.rsplit('.', 1)[-1]}"
            self.blobs[u] = req.content
            return httpx.Response(200, json={"url": u, "pathname": path})
        if ".private.blob.vercel-storage.com" in url:
            data = self.blobs.get(url)
            return httpx.Response(200, content=data) if data is not None else httpx.Response(404)
        return httpx.Response(404)

    @staticmethod
    def _text(t: str, finish: str = "STOP") -> httpx.Response:
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": t}]}, "finishReason": finish}],
                                         "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 50}})


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    t = httpx.MockTransport(f)
    for mod in (gemini, blob, extract):
        monkeypatch.setattr(mod, "HTTP_TRANSPORT", t)
    s = get_settings()
    monkeypatch.setattr(s, "gemini_api_key", "test-gemini")
    monkeypatch.setattr(s, "blob_read_write_token", TOKEN)
    return f


def run(client, sid: str, max_steps: int = 40) -> dict:
    for _ in range(max_steps):
        r = client.post(f"/api/academy/sources/{sid}/process")
        assert r.status_code == 200, r.text
        d = r.json()
        if d["status"] in pipeline.TERMINAL:
            return d
    raise AssertionError(f"not finished: {d}")


def make_pdf(pages: list[str]) -> bytes:
    """A small real PDF with one line of text per page."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text_ in pages:
        stream = f"BT /F1 11 Tf 40 760 Td ({text_}) Tj ET".encode()
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream.decode()}\nendstream")
        content_no = len(objs)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {content_no} 0 R >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


LONG_LINE = "Support and resistance zones matter because many traders watch the same prices and react there again and again."

# ------------------------------------------------------------------ plain-code parts


def test_youtube_links_are_recognised():
    vid = "dQw4w9WgXcQ"
    for url in [f"https://www.youtube.com/watch?v={vid}", f"youtube.com/watch?v={vid}&t=30s", f"https://youtu.be/{vid}?si=x",
                f"https://www.youtube.com/shorts/{vid}", f"https://m.youtube.com/watch?v={vid}", f"https://www.youtube.com/live/{vid}"]:
        assert extract.youtube_id(url) == vid, url
    for bad in ["https://vimeo.com/123", "https://www.youtube.com/watch?v=short", "not a link", "https://evil.com/watch?v=dQw4w9WgXcQ"]:
        assert extract.youtube_id(bad) is None


def test_transcript_times_and_chunks_keep_their_place():
    text_ = extract.normalise_transcript("0:05 hello there\n1:02:03 - later point\nno time line")
    assert text_.splitlines() == ["[00:05] hello there", "[1:02:03] later point", "[1:02:03] no time line"]
    chunks = extract.chunk_text(TRANSCRIPT, "youtube", size=120)
    assert chunks[0].location == "00:05" and chunks[0].seconds == 5
    assert any(c.seconds == 90 for c in chunks)


def test_pdf_chunks_keep_page_numbers():
    text_ = extract.pages_to_text(["first page " * 50, "second page " * 50])
    chunks = extract.chunk_text(text_, "pdf", size=400)
    assert chunks[0].page == 1 and chunks[-1].page == 2 and chunks[-1].location == "page 2"


def test_file_types_are_checked_by_content():
    assert extract.sniff_kind("x.pdf", b"%PDF-1.4 ...") == "pdf"
    assert extract.sniff_kind("notes.md", b"# hi") == "text"
    assert extract.sniff_kind("data.csv", b"a,b\n1,2") == "csv"
    with pytest.raises(extract.ExtractError):
        extract.sniff_kind("fake.pdf", b"MZ\x90\x00 program")
    with pytest.raises(extract.ExtractError):
        extract.sniff_kind("photo.txt", b"\x89PNG\r\n\x00\x00")
    with pytest.raises(extract.ExtractError):
        extract.sniff_kind("run.exe", b"hello")


def test_csv_profile_is_computed_by_code():
    p = extract.csv_profile("date,close,pair\n2026-01-01,1.10,EURUSD\n2026-01-02,1.20,EURUSD\n2026-01-03,1.30,EURUSD\n")
    cols = {c["name"]: c for c in p["columns"]}
    assert p["rows"] == 3 and cols["close"]["type"] == "number" and cols["close"]["max"] == 1.3 and cols["close"]["mean"] == 1.2
    assert cols["date"]["type"] == "date" and cols["date"]["last"] == "2026-01-03" and cols["pair"]["type"] == "text"


def test_strategy_form_marks_missing_parts_and_never_allows_trading():
    s = analyse.normalise_strategy(NOTES["strategies"][0], "RSI Bounce Strategy")
    f = s["fields"]
    assert f["position_sizing"] is None and f["market_conditions"] is None and f["limitations"] is None  # "not specified", None, "" → missing
    assert analyse.missing(f) == ["position_sizing", "market_conditions", "limitations"]
    assert analyse.completeness(f) == 70.0
    g = {x["key"]: x for x in analyse.gates(f)}
    assert g["rules_complete"]["status"] == "not_passed" and "Position sizing" in g["rules_complete"]["note"]
    assert all(x["status"] == "not_tested" for k, x in g.items() if k != "rules_complete")
    f2 = {**f, "position_sizing": "Risk 0.25% of the account"}
    assert analyse.gates(f2)[0]["status"] == "passed"
    assert analyse.gates(f2)[1]["status"] == "not_tested"  # passing the rules check never unlocks trading
    assert analyse.gates(f2)[5]["status"] == "not_tested" and "Trading page" in analyse.gates(f2)[5]["note"]


def test_ai_reply_parsing_is_strict():
    assert analyse.parse_json('```json\n{"summary": "x"}\n```')["summary"] == "x"
    with pytest.raises(ValueError):
        analyse.parse_json("I can't help")
    n = analyse.normalise_notes({"summary": "s", "key_ideas": ["plain string", {"text": ""}], "unexpected": "dropped"})
    assert n["key_ideas"] == [{"text": "plain string", "where": None}] and "unexpected" not in n


def test_long_material_is_split_into_sections():
    text_ = ("x" * 1000 + "\n\n") * 150
    parts = analyse.sections(text_)
    assert len(parts) > 1 and all(len(p) <= analyse.SECTION_CHARS for p in parts) and "".join(parts) == text_


# ------------------------------------------------------------------ API: YouTube


def test_youtube_video_becomes_notes_strategy_and_search(logged_in, fake):
    r = logged_in.post("/api/academy/sources/youtube", json={"url": "https://youtu.be/abcdefghijk"})
    assert r.status_code == 201, r.text
    assert r.json()["title"] == "RSI Bounce Strategy" and r.json()["author"] == "Trader Tom"
    assert logged_in.post("/api/academy/sources/youtube", json={"url": "https://www.youtube.com/watch?v=abcdefghijk"}).status_code == 409
    d = run(logged_in, r.json()["id"])
    assert d["status"] == "ready" and d["progress"] == 100 and d["strategies"] == 1
    det = logged_in.get(f"/api/academy/sources/{d['id']}").json()
    assert det["text_source"] == "gemini_youtube" and "[00:40] Use RSI 14" in det["text"]
    assert det["notes"]["unsupported_claims"][0]["claim"] == "Wins 90% of the time"
    spec = det["strategy_specs"][0]
    assert spec["can_trade"] is False and spec["status"] == "research_only" and spec["claimed_results"] == "90% win rate"
    assert spec["missing"] == ["position_sizing", "market_conditions", "limitations"] and spec["where"] == "00:40"
    with SessionLocal() as db:
        chunks = db.query(AcademyChunk).filter(AcademyChunk.source_id == d["id"]).all()
        assert chunks and all(c.embedded for c in chunks)
        tasks = {m.task for m in db.query(ModelInvocation).all()}
        assert {"academy_transcribe", "academy_notes", "academy_embed"} <= tasks
    s = logged_in.get("/api/academy/search", params={"q": "where does the stop loss go"}).json()
    assert s["mode"] == "meaning and words"
    top = s["results"][0]
    assert top["source_title"] == "RSI Bounce Strategy" and top["seconds"] is not None
    assert top["link"].startswith("https://www.youtube.com/watch?v=abcdefghijk&t=")


def test_private_or_bad_youtube_link_is_refused(logged_in, fake):
    r = logged_in.post("/api/academy/sources/youtube", json={"url": "https://youtu.be/PRIVATEvid1"})
    assert r.status_code == 422 and "private" in r.json()["detail"]
    assert logged_in.post("/api/academy/sources/youtube", json={"url": "https://vimeo.com/1234"}).status_code == 422


def test_unreadable_video_asks_for_transcript_then_continues(logged_in, fake):
    fake.video_error = 403
    sid = logged_in.post("/api/academy/sources/youtube", json={"url": "https://youtu.be/abcdefghijk"}).json()["id"]
    d = run(logged_in, sid)
    assert d["status"] == "needs_transcript" and "paste the transcript" in d["error"]
    r = logged_in.post(f"/api/academy/sources/{sid}/transcript", json={"text": "0:05 intro words here\n0:40 RSI 14 rule explained in detail here"})
    assert r.status_code == 200 and r.json()["status"] == "analysing"
    d = run(logged_in, sid)
    assert d["status"] == "ready"
    det = logged_in.get(f"/api/academy/sources/{sid}").json()
    assert det["text_source"] == "pasted_transcript" and det["text"].startswith("[00:05]")


def test_free_ai_limit_waits_and_then_continues(logged_in, fake):
    sid = logged_in.post("/api/academy/sources/text", json={"title": "My notes", "text": LONG_LINE * 3}).json()["id"]
    fake.quota_left = 2
    r = logged_in.post(f"/api/academy/sources/{sid}/process").json()  # reading (no AI)
    r = logged_in.post(f"/api/academy/sources/{sid}/process").json()  # notes → 429
    assert r["wait_seconds"] == 60 and "free AI limit" in r["step"]
    assert run(logged_in, sid)["status"] == "ready"


# ------------------------------------------------------------------ API: text, files, store


def test_pasted_strategy_can_be_completed_by_the_user(logged_in, fake):
    sid = logged_in.post("/api/academy/sources/text", json={"title": "My RSI plan", "text": TRANSCRIPT}).json()["id"]
    run(logged_in, sid)
    spec = logged_in.get("/api/academy/strategies").json()[0]
    assert spec["completeness_pct"] == 70.0 and spec["gates"][0]["status"] == "not_passed"
    r = logged_in.patch(f"/api/academy/strategies/{spec['id']}", json={"fields": {"position_sizing": "Risk 0.25% per trade",
                                                                                   "market_conditions": "Trending market", "limitations": "Weak in news spikes"}})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["completeness_pct"] == 100.0 and out["gates"][0]["status"] == "passed"
    assert out["can_trade"] is False and out["status"] == "research_only" and out["gates"][1]["status"] == "not_tested"
    assert set(out["edited_fields"]) == {"position_sizing", "market_conditions", "limitations"}
    assert logged_in.patch(f"/api/academy/strategies/{spec['id']}", json={"fields": {"operating_mode": "autonomous"}}).status_code == 422
    # Clearing a part makes it missing again.
    assert logged_in.patch(f"/api/academy/strategies/{spec['id']}", json={"fields": {"stop_loss": ""}}).json()["missing"] == ["stop_loss"]


def test_small_pdf_upload_keeps_original_privately_and_delete_removes_everything(logged_in, fake):
    pdf = make_pdf([LONG_LINE, LONG_LINE + " Risk 1% per trade."])
    r = logged_in.post("/api/academy/upload", params={"filename": "My Book.pdf"}, content=pdf, headers={"content-type": "application/pdf"})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["kind"] == "pdf" and d["original_kept"] and len(fake.blobs) == 1
    assert next(iter(fake.blobs)).startswith(f"https://{STORE}.private.blob.vercel-storage.com/academy/")
    d = run(logged_in, d["id"])
    det = logged_in.get(f"/api/academy/sources/{d['id']}").json()
    assert det["pages"] == 2 and det["text_source"] == "pdf_text" and "[Page 2]" in det["text"]
    hits = logged_in.get("/api/academy/search", params={"q": "risk per trade"}).json()["results"]
    assert hits and hits[0]["page"] in (1, 2) and hits[0]["location"].startswith("page")
    assert logged_in.delete(f"/api/academy/sources/{d['id']}").status_code == 204
    assert fake.deleted == list(fake.blobs)
    with SessionLocal() as db:
        assert db.query(AcademyChunk).count() == 0 and db.query(StrategySpec).count() == 0 and db.query(AcademySource).count() == 0


def test_scanned_pdf_is_read_by_the_ai(logged_in, fake):
    pdf = make_pdf(["", ""])  # pages with no text, like a scan
    d = logged_in.post("/api/academy/upload", params={"filename": "scan.pdf"}, content=pdf).json()
    d = run(logged_in, d["id"])
    assert d["status"] == "ready"
    det = logged_in.get(f"/api/academy/sources/{d['id']}").json()
    assert det["text_source"] == "gemini_pdf" and "support and resistance" in det["text"]


def test_bad_files_are_refused(logged_in, fake):
    r = logged_in.post("/api/academy/upload", params={"filename": "virus.pdf"}, content=b"MZ\x90\x00 not a pdf")
    assert r.status_code == 422 and "not a real PDF" in r.json()["detail"]
    assert logged_in.post("/api/academy/upload", params={"filename": "empty.txt"}, content=b"").status_code == 422
    big = b"a" * (4 * 1024 * 1024 + 10)
    assert logged_in.post("/api/academy/upload", params={"filename": "big.txt"}, content=big).status_code == 413
    assert fake.blobs == {}


def test_csv_gets_a_code_made_profile(logged_in, fake):
    csv_ = b"date,open,close\n2026-01-01,1.1,1.2\n2026-01-02,1.2,1.25\n2026-01-03,1.25,1.3\n"
    d = logged_in.post("/api/academy/upload", params={"filename": "eurusd.csv"}, content=csv_).json()
    d = run(logged_in, d["id"])
    det = logged_in.get(f"/api/academy/sources/{d['id']}").json()
    assert det["notes_by"] == "code" and det["notes"]["data_profile"]["rows"] == 3 and "3 rows" in det["notes"]["summary"]


def test_big_files_must_come_from_this_users_folder_in_our_store(logged_in, fake):
    me = logged_in.get("/api/auth/me").json()["id"]
    pdf = make_pdf([LONG_LINE])
    mine = f"https://{STORE}.private.blob.vercel-storage.com/academy/{me}/big-Xy.pdf"
    fake.blobs[mine] = pdf
    for bad in [f"https://{STORE}.private.blob.vercel-storage.com/academy/someone-else/big.pdf",
                f"https://otherstore.private.blob.vercel-storage.com/academy/{me}/big.pdf",
                f"https://{STORE}.public.blob.vercel-storage.com/academy/{me}/big.pdf",
                f"https://{STORE}.private.blob.vercel-storage.com/academy/{me}/../x.pdf", "http://169.254.169.254/latest"]:
        assert logged_in.post("/api/academy/sources/file", json={"blob_url": bad, "filename": "big.pdf"}).status_code == 422, bad
    r = logged_in.post("/api/academy/sources/file", json={"blob_url": mine, "filename": "big.pdf"})
    assert r.status_code == 201 and r.json()["original_kept"]


def test_people_only_see_their_own_library(client, fake):
    register(client, "a@example.com")
    sid = client.post("/api/academy/sources/text", json={"title": "Secret plan", "text": LONG_LINE * 2}).json()["id"]
    run(client, sid)
    client.post("/api/auth/logout")
    register(client, "b@example.com")
    assert client.get(f"/api/academy/sources/{sid}").status_code == 404
    assert client.post(f"/api/academy/sources/{sid}/process").status_code == 404
    assert client.delete(f"/api/academy/sources/{sid}").status_code == 404
    assert client.get("/api/academy/sources").json() == []
    assert client.get("/api/academy/search", params={"q": "support resistance"}).json()["results"] == []
    assert client.get("/api/academy/strategies").json() == []


def test_without_ai_key_text_still_becomes_word_searchable(logged_in, fake, monkeypatch):
    monkeypatch.setattr(get_settings(), "gemini_api_key", "")
    sid = logged_in.post("/api/academy/sources/text", json={"title": "Plain notes", "text": LONG_LINE * 2}).json()["id"]
    d = run(logged_in, sid)
    assert d["status"] == "ready"
    det = logged_in.get(f"/api/academy/sources/{sid}").json()
    assert det["notes"] is None and "isn't connected" in det["notes_error"]
    s = logged_in.get("/api/academy/search", params={"q": "resistance zones"}).json()
    assert s["results"] and s["mode"].startswith("words only")
    assert not any("generativelanguage" in c for c in fake.calls)
    yt = logged_in.post("/api/academy/sources/youtube", json={"url": "https://youtu.be/abcdefghijk"}).json()
    assert run(logged_in, yt["id"])["status"] == "needs_transcript"


def test_only_one_request_works_on_a_source_at_once(logged_in, fake):
    sid = logged_in.post("/api/academy/sources/text", json={"title": "n", "text": LONG_LINE * 2}).json()["id"]
    with SessionLocal() as db:
        u = db.query(User).one()
        assert pipeline.take_lease(db, sid, u.id) is True
    r = logged_in.post(f"/api/academy/sources/{sid}/process").json()
    assert r.get("busy") is True and r["status"] == "queued"


def test_retry_redoes_notes_without_reading_again(logged_in, fake):
    sid = logged_in.post("/api/academy/sources/youtube", json={"url": "https://youtu.be/abcdefghijk"}).json()["id"]
    run(logged_in, sid)
    n_video = sum(1 for c in fake.calls if "generateContent" in c)
    r = logged_in.post(f"/api/academy/sources/{sid}/retry")
    assert r.status_code == 200 and r.json()["status"] == "analysing"
    assert run(logged_in, sid)["status"] == "ready"
    assert sum(1 for c in fake.calls if "generateContent" in c) == n_video + 1  # only the notes call, no new video read


# ------------------------------------------------------------------ AI chat tools


def test_ai_tools_search_the_library_and_cite_it(logged_in, fake):
    assert len(TOOLS) == 29  # Phase 7 added get_trading_status, get_trade_journal, propose_trade; Market Mind added get_market_mind; Dec 21 find_trade_now
    with SessionLocal() as db:
        u = db.query(User).one()
        ctx = ToolContext(db=db, user=u)
        empty = run_tool(ctx, "search_knowledge_base", {"query": "rsi"})
        assert empty["untrusted_data_notice"] and empty["data"]["data_available"] is False
    sid = logged_in.post("/api/academy/sources/youtube", json={"url": "https://youtu.be/abcdefghijk"}).json()["id"]
    run(logged_in, sid)
    with SessionLocal() as db:
        u = db.query(User).one()
        ctx = ToolContext(db=db, user=u)
        out = run_tool(ctx, "search_knowledge_base", {"query": "stop-loss swing low"})
        assert "untrusted_data_notice" in out
        res = out["data"]["results"][0]
        assert res["source_title"] == "RSI Bounce Strategy" and res["location"]
        assert "not retrained" in out["data"]["reminder"] or "was not retrained" in out["data"]["reminder"]
        spec = run_tool(ctx, "get_strategy_spec", {"name": "rsi"})["data"]["strategies"][0]
        assert spec["parts"]["position_sizing"] == "MISSING" and spec["status"].startswith("research only")
        assert spec["checks"][0]["status"] == "not_passed"
        lst = run_tool(ctx, "list_academy_sources", {})["data"]["sources"]
        assert lst[0]["strategies_found"] == 1
        status = run_tool(ctx, "get_platform_status", {})
        assert status["current_phase"] >= 5 and "connected" in status["academy_file_store"]


def test_system_prompt_explains_the_library_honestly():
    from app.ai.orchestrator import SYSTEM_TEMPLATE
    assert "search_knowledge_base" in SYSTEM_TEMPLATE and "Never say you \"learned\"" in SYSTEM_TEMPLATE
    assert "research only" in SYSTEM_TEMPLATE


def test_academy_code_has_no_path_to_orders():
    import pathlib
    for f in pathlib.Path(academy_router.__file__).parent.glob("*.py"):
        src = f.read_text()
        assert not re.search(r"(broker|execution|order)s?\b.*import|import .*\b(broker|execution)", src), f.name


def test_long_video_is_read_in_20_minute_pieces_with_real_times(logged_in, fake, monkeypatch):
    calls = []

    def video(req):
        if "generativelanguage" in str(req.url) and b"fileData" in req.content:
            body = json.loads(req.content)
            start = int(body["contents"][0]["parts"][0]["videoMetadata"]["startOffset"].rstrip("s"))
            calls.append(start)
            if start == 0:
                return Fake._text("[00:10] Part one starts.\n[19:40] Part one ends.")
            if start == 1200:
                return Fake._text("[00:15] Clip counted from its own start.\n[05:00] Video ends soon.")  # relative times
            return Fake._text("NO_CONTENT")
        return fake(req)

    t = httpx.MockTransport(video)
    monkeypatch.setattr(gemini, "HTTP_TRANSPORT", t)
    sid = logged_in.post("/api/academy/sources/youtube", json={"url": "https://youtu.be/abcdefghijk"}).json()["id"]
    assert run(logged_in, sid)["status"] == "ready"
    assert calls == [0, 1200]  # second piece ended early, so no third call
    text_ = logged_in.get(f"/api/academy/sources/{sid}").json()["text"]
    assert "[20:15] Clip counted" in text_ and "[25:00] Video ends soon." in text_


def test_long_material_gets_notes_per_part_and_one_joined_summary(logged_in, fake, monkeypatch):
    monkeypatch.setattr(analyse, "SECTION_CHARS", 400)
    sid = logged_in.post("/api/academy/sources/text", json={"title": "Long", "text": (LONG_LINE + "\n\n") * 10}).json()["id"]
    assert run(logged_in, sid)["status"] == "ready"
    det = logged_in.get(f"/api/academy/sources/{sid}").json()
    assert det["notes"]["summary"] == "Joined summary."
    assert len(det["notes"]["key_ideas"]) == 1  # same idea from each part kept once
    assert len(det["strategy_specs"]) == 1  # same strategy from each part kept once


def test_browser_upload_permission_only_covers_this_users_folder(logged_in, fake):
    import base64 as b64
    import hmac as hm
    me = logged_in.get("/api/auth/me").json()["id"]
    r = logged_in.post("/api/academy/client-token", json={"type": "blob.generate-client-token",
                                                          "payload": {"pathname": f"academy/{me}/book.pdf", "multipart": True}})
    assert r.status_code == 200, r.text
    tok = r.json()["clientToken"]
    assert tok.startswith(f"vercel_blob_client_{STORE}_") and TOKEN not in tok
    sig, payload = b64.b64decode(tok.split("_", 4)[4]).decode().split(".", 1)
    assert sig == hm.new(TOKEN.encode(), payload.encode(), "sha256").hexdigest()
    p = json.loads(b64.b64decode(payload))
    assert p["pathname"] == f"academy/{me}/book.pdf" and p["maximumSizeInBytes"] == 25 * 1024 * 1024 and "application/pdf" in p["allowedContentTypes"]
    for bad in ["academy/someone/book.pdf", f"academy/{me}/../x.pdf", "book.pdf"]:
        assert logged_in.post("/api/academy/client-token", json={"type": "blob.generate-client-token", "payload": {"pathname": bad}}).status_code == 403
    no_csrf = logged_in.post("/api/academy/client-token", json={"type": "blob.generate-client-token", "payload": {"pathname": f"academy/{me}/a.pdf"}},
                             headers={"x-mm-client": ""})
    assert no_csrf.status_code == 403


def test_library_search_tool_also_returns_the_sources_notes(logged_in, fake):
    sid = logged_in.post("/api/academy/sources/youtube", json={"url": "https://youtu.be/abcdefghijk"}).json()["id"]
    run(logged_in, sid)
    with SessionLocal() as db:
        ctx = ToolContext(db=db, user=db.query(User).one())
        data = run_tool(ctx, "search_knowledge_base", {"query": "stop loss"})["data"]
        n = data["source_notes"][sid]
        assert n["title"] == "RSI Bounce Strategy" and "Stop below the swing low. (01:30)" in n["risk_principles"]
        assert n["claims_without_proof"] == ["Wins 90% of the time (02:10)"]


def test_chat_gives_a_real_answer_when_tool_rounds_run_out(logged_in):
    """After the last allowed tool round, the model is told to answer with what it has (no more tools)."""
    from app.ai.providers import MAX_TOOL_ROUNDS, OpenAIProvider
    from app.ai.router import get_provider
    from app.main import app
    bodies = []

    def openai(req):
        body = json.loads(req.content)
        bodies.append(body)
        if body.get("tool_choice") == "none":
            return httpx.Response(200, json={"choices": [{"message": {"content": "Here is what I found."}}], "usage": {}})
        return httpx.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [
            {"id": f"c{len(bodies)}", "type": "function", "function": {"name": "list_academy_sources", "arguments": "{}"}}]}}], "usage": {}})

    app.dependency_overrides[get_provider] = lambda: OpenAIProvider("k", "gpt-test", 10, httpx.MockTransport(openai))
    r = logged_in.post("/api/ai/chat", json={"message": "What is in my library?"}).json()
    assert r["reply"]["content"] == "Here is what I found."
    assert len(bodies) == MAX_TOOL_ROUNDS + 1 and "no more tool calls" in bodies[-1]["messages"][-1]["content"]
