"""Reading material into plain text, and cutting it into small searchable pieces.
All of this is plain Python: same input, same output."""
import csv
import io
import re
import statistics
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

import httpx

# Tests set this to a fake transport.
HTTP_TRANSPORT: httpx.BaseTransport | None = None

MAX_TEXT_CHARS = 2_000_000  # about 1,000 book pages
MAX_PASTE_CHARS = 300_000

_YT_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


# ---------------------------------------------------------------- YouTube

def youtube_id(url: str) -> str | None:
    """Accepts normal, short, shorts, live and embed links. Returns the 11-character video id."""
    url = (url or "").strip()
    if not url:
        return None
    if not re.match(r"^https?://", url):
        url = "https://" + url
    try:
        u = urlparse(url)
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    vid = None
    if host in ("youtu.be", "www.youtu.be"):
        vid = u.path.strip("/").split("/")[0]
    elif host in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"):
        if u.path == "/watch":
            vid = (parse_qs(u.query).get("v") or [""])[0]
        else:
            m = re.match(r"^/(shorts|live|embed|v)/([^/?#]+)", u.path)
            vid = m.group(2) if m else None
    return vid if vid and _YT_ID.match(vid) else None


def youtube_details(video_id: str) -> dict:
    """Public title and channel from YouTube's own oEmbed service (no key).
    A 401/403/404 means the video is private, removed or can't be embedded."""
    try:
        with httpx.Client(timeout=15.0, transport=HTTP_TRANSPORT) as c:
            r = c.get("https://www.youtube.com/oembed", params={"url": f"https://www.youtube.com/watch?v={video_id}", "format": "json"})
    except httpx.HTTPError:
        return {"ok": None, "note": "Couldn't reach YouTube to check the video. It will still be tried."}
    if r.status_code in (401, 403, 404):
        return {"ok": False, "note": "YouTube says this video is private, removed or not allowed to be shared."}
    if r.status_code != 200:
        return {"ok": None, "note": f"YouTube returned status {r.status_code}."}
    d = r.json()
    return {"ok": True, "title": str(d.get("title") or "")[:300], "author": str(d.get("author_name") or "")[:200]}


def fmt_time(seconds: int) -> str:
    h, rem = divmod(max(0, int(seconds)), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def parse_time(t: str) -> int | None:
    parts = t.strip().strip("[]()").split(":")
    if not 2 <= len(parts) <= 3 or not all(p.isdigit() for p in parts):
        return None
    nums = [int(p) for p in parts]
    if any(n >= 60 for n in nums[1:]):
        return None
    return nums[0] * 3600 + nums[1] * 60 + nums[2] if len(nums) == 3 else nums[0] * 60 + nums[1]


_TS_LINE = re.compile(r"^\s*[\[(]?(\d{1,2}(?::\d{2}){1,2})[\])]?\s*[-–:]?\s*(.*)$")


def transcript_lines(text: str) -> list[tuple[int | None, str]]:
    """Splits a transcript into (seconds, text) lines. Lines without a time keep the last time seen."""
    out: list[tuple[int | None, str]] = []
    last: int | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = _TS_LINE.match(line)
        if m and parse_time(m.group(1)) is not None:
            last = parse_time(m.group(1))
            line = m.group(2).strip()
            if not line:
                continue
        out.append((last, line))
    return out


def normalise_transcript(text: str) -> str:
    """Writes every line as "[MM:SS] words" so notes can point to a time."""
    lines = transcript_lines(text)
    return "\n".join(f"[{fmt_time(s)}] {t}" if s is not None else t for s, t in lines)


# ---------------------------------------------------------------- files

class ExtractError(Exception):
    pass


def sniff_kind(filename: str, data: bytes) -> str:
    """Decides the file type from its first bytes, not just its name."""
    name = (filename or "").lower()
    if data[:5] == b"%PDF-":
        return "pdf"
    if name.endswith(".pdf"):
        raise ExtractError("This file is named .pdf but is not a real PDF.")
    if b"\x00" in data[:4096]:
        raise ExtractError("This file type isn't supported. Use PDF, TXT, MD or CSV.")
    if name.endswith(".csv"):
        return "csv"
    if name.endswith((".txt", ".md", ".markdown", ".text")):
        return "text"
    raise ExtractError("This file type isn't supported. Use PDF, TXT, MD or CSV.")


def decode_text(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - latin-1 always decodes
        raise ExtractError("Couldn't read the text in this file.")
    text = text.replace("\r\n", "\n").replace("\x00", "")
    if len(text) > MAX_TEXT_CHARS:
        raise ExtractError("This file has too much text (over about 1,000 pages).")
    return text


def pdf_pages(data: bytes) -> list[str]:
    """Text of each page. Scanned pages (pictures) come back empty."""
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as e:
                raise ExtractError("This PDF is password-protected. Please remove the password and upload it again.") from e
        pages = []
        total = 0
        for p in reader.pages:
            try:
                t = p.extract_text() or ""
            except Exception:
                t = ""
            t = re.sub(r"[ \t]+", " ", t).strip()
            total += len(t)
            if total > MAX_TEXT_CHARS:
                raise ExtractError("This PDF has too much text (over about 1,000 pages).")
            pages.append(t)
        return pages
    except PdfReadError as e:
        raise ExtractError("This PDF looks damaged and couldn't be read.") from e


def pages_to_text(pages: list[str]) -> str:
    return "\n\n".join(f"[Page {i}]\n{t}" for i, t in enumerate(pages, 1) if t)


def has_real_text(pages: list[str]) -> bool:
    """A PDF counts as text if it averages at least 80 letters a page."""
    letters = sum(len(re.findall(r"[A-Za-z]", p)) for p in pages)
    return bool(pages) and letters / len(pages) >= 80


# ---------------------------------------------------------------- CSV

def _num(v: str) -> float | None:
    v = v.strip().replace(",", "")
    try:
        return float(v)
    except ValueError:
        return None


def csv_profile(text: str, max_rows: int = 200_000) -> dict:
    """Counts, column types, ranges and averages, worked out by code. Rows beyond max_rows are not read."""
    sample = text[:20000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    try:
        header = [h.strip()[:80] for h in next(reader)]
    except StopIteration as e:
        raise ExtractError("This CSV file is empty.") from e
    if not header or len(header) > 200:
        raise ExtractError("This CSV file has no usable header row.")
    cols: list[list[str]] = [[] for _ in header]
    rows = 0
    truncated = False
    for row in reader:
        if not any(c.strip() for c in row):
            continue
        rows += 1
        if rows > max_rows:
            truncated = True
            break
        for i in range(len(header)):
            cols[i].append(row[i].strip() if i < len(row) else "")
    if rows == 0:
        raise ExtractError("This CSV file has a header but no rows.")
    out_cols = []
    for name, vals in zip(header, cols):
        filled = [v for v in vals if v]
        nums = [n for n in (_num(v) for v in filled) if n is not None]
        info: dict = {"name": name or "(no name)", "filled": len(filled), "empty": len(vals) - len(filled)}
        if filled and len(nums) >= 0.9 * len(filled):
            info.update(type="number", min=min(nums), max=max(nums), mean=round(statistics.fmean(nums), 6))
        elif filled and sum(1 for v in filled[:200] if re.match(r"^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}", v)) >= 0.9 * min(200, len(filled)):
            info.update(type="date", first=filled[0][:25], last=filled[-1][:25])
        else:
            info.update(type="text", distinct=len(set(filled[:5000])), examples=list(dict.fromkeys(filled))[:3])
        out_cols.append(info)
    return {"rows": min(rows, max_rows), "columns": out_cols, "truncated": truncated,
            "sample_rows": [[c[i] for c in cols][:12] for i in range(min(5, len(cols[0]) if cols else 0))]}


def csv_profile_text(p: dict) -> str:
    lines = [f"Data file with {p['rows']:,} rows and {len(p['columns'])} columns" + (" (only the first rows were read)." if p["truncated"] else ".")]
    for c in p["columns"]:
        if c["type"] == "number":
            lines.append(f"- {c['name']}: numbers from {c['min']:g} to {c['max']:g}, average {c['mean']:g} ({c['empty']} empty)")
        elif c["type"] == "date":
            lines.append(f"- {c['name']}: dates from {c['first']} to {c['last']} ({c['empty']} empty)")
        else:
            lines.append(f"- {c['name']}: text, {c['distinct']} different values, e.g. {', '.join(c['examples'])}")
    return "\n".join(lines)


# ---------------------------------------------------------------- chunks

@dataclass
class Chunk:
    content: str
    location: str | None
    seconds: int | None = None
    page: int | None = None


def _pack(units: list[tuple[str, str | None, int | None, int | None]], size: int, overlap_units: int) -> list[Chunk]:
    chunks: list[Chunk] = []
    i = 0
    while i < len(units):
        buf, j = [], i
        while j < len(units) and (not buf or sum(len(u[0]) + 1 for u in buf) + len(units[j][0]) <= size):
            buf.append(units[j])
            j += 1
        first = buf[0]
        chunks.append(Chunk("\n".join(u[0] for u in buf).strip(), first[1], first[2], first[3]))
        if j >= len(units):
            break
        i = max(i + 1, j - overlap_units)
    return [c for c in chunks if c.content]


def _split_long(text: str, size: int) -> list[str]:
    if len(text) <= size:
        return [text]
    parts, cur = [], ""
    for sent in re.split(r"(?<=[.!?])\s+", text):
        while len(sent) > size:
            parts.append(sent[:size])
            sent = sent[size:]
        if len(cur) + len(sent) + 1 > size and cur:
            parts.append(cur)
            cur = ""
        cur = f"{cur} {sent}".strip()
    if cur:
        parts.append(cur)
    return parts


def chunk_text(text: str, kind: str, size: int = 1400) -> list[Chunk]:
    """Pieces of about 1,400 characters that keep their page number or video time."""
    units: list[tuple[str, str | None, int | None, int | None]] = []
    if kind == "youtube" or (kind in ("note", "text") and sum(1 for s, _ in transcript_lines(text) if s is not None) >= 3):
        for s, t in transcript_lines(text):
            for piece in _split_long(t, size):
                units.append((f"[{fmt_time(s)}] {piece}" if s is not None else piece, fmt_time(s) if s is not None else None, s, None))
    elif kind == "pdf":
        page = None
        for block in re.split(r"\n{2,}", text):
            m = re.match(r"^\[Page (\d+)\]\n?", block)
            if m:
                page = int(m.group(1))
                block = block[m.end():]
            for para in re.split(r"\n(?=\S)", block) if len(block) > size else [block]:
                for piece in _split_long(para.strip(), size):
                    if piece:
                        units.append((piece, f"page {page}" if page else None, None, page))
    else:
        for para in re.split(r"\n{2,}", text):
            for piece in _split_long(para.strip(), size):
                if piece:
                    units.append((piece, None, None, None))
    return _pack(units, size, overlap_units=1)
