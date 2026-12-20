"""Past prices for the Strategy Lab.

Downloads candles once and saves them in the database (price_history), so a repeat
test costs nothing and gives the same answer. Sources:
- Twelve Data (forex, gold, US stocks and funds): one request = 1 free credit, up to 5,000 candles.
- Coinbase public data (crypto, no key): 300 candles per request, paged backwards.
- The user's own CSV file from the Academy.
Times are stored in UTC."""
from __future__ import annotations

import csv
import io
import re
import statistics
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.market import service, sources
from app.market.sources import RateLimited, SourceError
from app.market.universe import UNIVERSE, UNIVERSE_BY_SYMBOL
from app.models import PriceHistory

FRESH = timedelta(hours=20)       # downloaded history is reused for this long
TWELVE_OUTPUT = 5000              # Twelve Data's most candles per request
TWELVE_INTERVAL = {"1h": "1h", "4h": "4h", "1day": "1day"}
COINBASE_GRAN = {"1h": 3600, "1day": 86400}
TF_SPAN = {"1h": timedelta(hours=1), "4h": timedelta(hours=4), "1day": timedelta(days=1)}
COINBASE_TARGET = {"1h": 10_000, "1day": 3_000}  # about 14 months of hours, about 8 years of days
COINBASE_PAGE = 300
COINBASE_CALLS_PER_STEP = 8
CSV_MAX_ROWS = 100_000
MAX_TEST_CANDLES = 20_000


def testable_markets() -> list[dict]:
    """Markets with a free source of past prices."""
    return [m for m in UNIVERSE if m.get("can_research") and m.get("history_source") in ("twelvedata", "coinbase")]


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _cache_key(symbol: str, tf: str) -> str:
    return f"{symbol}:{tf}"


def is_fresh(db: Session, symbol: str, tf: str) -> bool:
    return service._cache_get(db, "lab_history", _cache_key(symbol, tf), FRESH) is not None


def _mark(db: Session, symbol: str, tf: str, source: str, note: str | None = None) -> None:
    n = db.scalar(select(func.count()).select_from(PriceHistory).where(PriceHistory.symbol == symbol, PriceHistory.timeframe == tf))
    service._cache_put(db, "lab_history", _cache_key(symbol, tf), {"source": source, "candles": n, "note": note})


def save(db: Session, symbol: str, tf: str, candles: list[dict]) -> int:
    rows = []
    for c in candles:
        try:
            o, h, lo, cl = float(c["open"]), float(c["high"]), float(c["low"]), float(c["close"])
        except (TypeError, ValueError, KeyError):
            continue
        if min(o, h, lo, cl) <= 0 or h < lo:
            continue
        rows.append({"symbol": symbol, "timeframe": tf, "t": c["t"], "open": o, "high": max(h, o, cl), "low": min(lo, o, cl),
                     "close": cl, "volume": c.get("volume")})
    for k in range(0, len(rows), 1000):
        stmt = insert(PriceHistory).values(rows[k:k + 1000])
        db.execute(stmt.on_conflict_do_update(index_elements=["symbol", "timeframe", "t"],
                                              set_={"open": stmt.excluded.open, "high": stmt.excluded.high, "low": stmt.excluded.low,
                                                    "close": stmt.excluded.close, "volume": stmt.excluded.volume}))
    return len(rows)


def load(db: Session, symbol: str, tf: str, date_from: str | None = None, date_to: str | None = None) -> list[dict]:
    q = select(PriceHistory).where(PriceHistory.symbol == symbol, PriceHistory.timeframe == tf)
    if tf in TF_SPAN:  # leave out a candle saved before it finished
        q = q.where(PriceHistory.t <= datetime.now(timezone.utc) - TF_SPAN[tf])
    if date_from:
        q = q.where(PriceHistory.t >= datetime.fromisoformat(date_from).replace(tzinfo=timezone.utc))
    if date_to:
        q = q.where(PriceHistory.t < datetime.fromisoformat(date_to).replace(tzinfo=timezone.utc) + timedelta(days=1))
    rows = db.scalars(q.order_by(PriceHistory.t.desc()).limit(MAX_TEST_CANDLES)).all()
    weekends = tf in TF_SPAN and closes_at_weekends(symbol)
    return [{"time": _iso(r.t), "open": r.open, "high": r.high, "low": r.low, "close": r.close} for r in reversed(rows)
            if not (weekends and in_weekend_break(r.t, tf))]


def closes_at_weekends(symbol: str) -> bool:
    """Forex, gold and US shares stop trading over the weekend; crypto doesn't."""
    m = UNIVERSE_BY_SYMBOL.get(symbol)
    return bool(m) and m.get("asset_class") != "crypto"


def in_weekend_break(t: datetime, tf: str) -> bool:
    """True for a candle that lies wholly inside the weekend break (Friday 22:00 to Sunday 21:00 UTC).
    Some price feeds send flat or thin candles for those hours; they aren't real trading and
    would make the market look calmer than it is, so they are left out."""
    t = t.astimezone(timezone.utc)
    wd = t.weekday()
    if tf == "1day":
        return wd >= 5
    ends = t.hour + TF_SPAN[tf].total_seconds() / 3600
    return wd == 5 or (wd == 6 and ends <= 21) or (wd == 4 and t.hour >= 22)


def drop_weekend(candles: list[dict], symbol: str, tf: str) -> list[dict]:
    """Leaves out weekend-break candles for markets that close at weekends (works on 't' or 'time')."""
    if tf not in TF_SPAN or not closes_at_weekends(symbol):
        return candles
    out = []
    for c in candles:
        t = c.get("t") or datetime.fromisoformat(str(c["time"]).replace("Z", "+00:00"))
        if not in_weekend_break(t, tf):
            out.append(c)
    return out


def count(db: Session, symbol: str, tf: str) -> int:
    return db.scalar(select(func.count()).select_from(PriceHistory).where(PriceHistory.symbol == symbol, PriceHistory.timeframe == tf)) or 0


# ------------------------------------------------------------------ Twelve Data

def closed_only(candles: list[dict], tf: str, now: datetime | None = None) -> list[dict]:
    """Drops candles that haven't finished yet (today's daily candle, this hour's candle),
    so a test never uses a price that could still change."""
    now = now or datetime.now(timezone.utc)
    return [c for c in candles if c["t"] + TF_SPAN[tf] <= now]


def twelvedata_series(data_symbol: str, tf: str, transport=None) -> list[dict]:
    key = sources._twelve_key()
    try:
        with httpx.Client(timeout=40, transport=transport, headers={"user-agent": "MarketMindAI/0.5"}) as c:
            r = c.get(f"{sources.TWELVE}/time_series", params={"symbol": data_symbol, "interval": TWELVE_INTERVAL[tf],
                                                               "outputsize": TWELVE_OUTPUT, "timezone": "UTC", "apikey": key})
            sources._twelve_http(r)
    except httpx.HTTPError as e:
        raise SourceError(f"Twelve Data history unavailable ({type(e).__name__}).") from e
    data = r.json()
    sources._twelve_error(data)
    out = []
    for v in data.get("values") or []:
        raw = str(v.get("datetime", ""))
        try:
            t = datetime.fromisoformat(raw if len(raw) > 10 else raw + "T00:00:00").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        out.append({"t": t, "open": v.get("open"), "high": v.get("high"), "low": v.get("low"), "close": v.get("close"),
                    "volume": sources._f(v.get("volume"))})
    return closed_only(out, tf)


# --------------------------------------------------------------------- Coinbase

def coinbase_page(product: str, gran: int, end: datetime, transport=None) -> list[dict]:
    start = end - timedelta(seconds=gran * COINBASE_PAGE)
    try:
        with sources._client(transport) as c:
            r = c.get(f"{sources.COINBASE}/{product}/candles",
                      params={"granularity": gran, "start": start.isoformat(), "end": end.isoformat()})
            if r.status_code == 429:
                raise RateLimited("Coinbase asked us to slow down. Trying again shortly.")
            r.raise_for_status()
    except httpx.HTTPError as e:
        raise SourceError(f"Coinbase history unavailable ({type(e).__name__}).") from e
    rows = r.json()
    if not isinstance(rows, list):
        raise SourceError("Coinbase returned no history.")
    out = [{"t": datetime.fromtimestamp(row[0], timezone.utc), "low": row[1], "high": row[2], "open": row[3], "close": row[4],
            "volume": row[5]} for row in rows if isinstance(row, list) and len(row) >= 6]
    return closed_only(out, "1day" if gran == 86400 else "1h")


def aggregate_4h(db: Session, symbol: str) -> int:
    """Builds 4-hour candles (00:00, 04:00 … UTC) from saved 1-hour candles. The newest,
    unfinished 4-hour candle is left out."""
    rows = db.scalars(select(PriceHistory).where(PriceHistory.symbol == symbol, PriceHistory.timeframe == "1h")
                      .order_by(PriceHistory.t)).all()
    buckets: dict[datetime, list] = {}
    for r in rows:
        b = r.t.astimezone(timezone.utc).replace(hour=r.t.astimezone(timezone.utc).hour // 4 * 4, minute=0, second=0, microsecond=0)
        buckets.setdefault(b, []).append(r)
    keys = sorted(buckets)
    if keys and len(buckets[keys[-1]]) < 4:
        keys = keys[:-1]
    out = [{"t": k, "open": buckets[k][0].open, "high": max(x.high for x in buckets[k]), "low": min(x.low for x in buckets[k]),
            "close": buckets[k][-1].close, "volume": sum(x.volume or 0 for x in buckets[k])} for k in keys]
    db.execute(delete(PriceHistory).where(PriceHistory.symbol == symbol, PriceHistory.timeframe == "4h"))
    return save(db, symbol, "4h", out)


# ------------------------------------------------------------------ one step

def fetch_step(db: Session, symbol: str, tf: str, work: dict) -> dict:
    """Does one piece of downloading for (symbol, timeframe). work is saved between calls.
    Returns {"done": bool, "wait_seconds": int, "note": str}."""
    if is_fresh(db, symbol, tf):
        return {"done": True, "note": "Saved prices are recent; no download needed."}
    m = UNIVERSE_BY_SYMBOL[symbol]
    src = m.get("history_source")
    if src == "twelvedata":
        if service.take_twelve_credits(db, 1) < 1:
            return {"done": False, "wait_seconds": 30, "note": "Waiting for the free data limit (8 downloads a minute)…"}
        try:
            candles = twelvedata_series(m["data_symbol"], tf, service.HTTP_TRANSPORT)
        except RateLimited:
            return {"done": False, "wait_seconds": 60, "note": "Twelve Data's free limit is busy. Waiting a minute…"}
        if not candles:
            raise SourceError(f"Twelve Data has no {tf} history for {m['name']}.")
        save(db, symbol, tf, candles)
        _mark(db, symbol, tf, "Twelve Data")
        db.commit()
        return {"done": True, "note": f"Downloaded {len(candles):,} candles from Twelve Data."}
    if src == "coinbase":
        if tf == "4h":  # Coinbase has no 4-hour candles: build them from 1-hour candles
            sub = work.setdefault("sub_1h", {})
            r = fetch_step(db, symbol, "1h", sub)
            if not r["done"]:
                return r
            n = aggregate_4h(db, symbol)
            _mark(db, symbol, "4h", "Coinbase (built from 1-hour candles)")
            db.commit()
            return {"done": True, "note": f"Built {n:,} four-hour candles from Coinbase hourly prices."}
        gran = COINBASE_GRAN[tf]
        end = datetime.fromisoformat(work["end"]) if work.get("end") else datetime.now(timezone.utc).replace(second=0, microsecond=0)
        got = work.get("got", 0)
        for _ in range(COINBASE_CALLS_PER_STEP):
            try:
                page = coinbase_page(m["data_symbol"], gran, end, service.HTTP_TRANSPORT)
            except RateLimited:
                work.update(end=_iso(end), got=got)
                return {"done": False, "wait_seconds": 3, "note": "Coinbase asked us to slow down…"}
            if not page:
                work["finished"] = True
                break
            got += save(db, symbol, tf, page)
            end = min(c["t"] for c in page) - timedelta(seconds=1)
            if got >= COINBASE_TARGET[tf]:
                work["finished"] = True
                break
        work.update(end=_iso(end), got=got)
        db.commit()
        if work.get("finished"):
            _mark(db, symbol, tf, "Coinbase Exchange public data")
            db.commit()
            return {"done": True, "note": f"Downloaded {got:,} candles from Coinbase."}
        return {"done": False, "wait_seconds": 0, "note": f"Downloaded {got:,} of about {COINBASE_TARGET[tf]:,} candles from Coinbase…"}
    raise SourceError(f"{m['name']} has no free source of past prices.")


# ---------------------------------------------------------------------- CSV files

TIME_NAMES = ("datetime", "timestamp", "time", "date", "date_time", "gmt time", "local time", "open time", "opentime")
FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y.%m.%d %H:%M:%S", "%Y.%m.%d %H:%M", "%Y-%m-%d", "%Y.%m.%d",
           "%d.%m.%Y %H:%M:%S.%f", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%m/%d/%Y %H:%M",
           "%m/%d/%Y", "%Y%m%d %H:%M:%S", "%Y%m%d")


class CsvError(ValueError):
    pass


def _clean(h: str) -> str:
    return re.sub(r"[<>\"']", "", h).strip().lower()


def _parse_time(raw: str, fmt_hint: list) -> datetime | None:
    raw = raw.strip()
    if not raw:
        return None
    if re.fullmatch(r"\d{9,13}(\.\d+)?", raw):  # Unix seconds or milliseconds
        v = float(raw)
        return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, timezone.utc)
    if fmt_hint:
        try:
            return datetime.strptime(raw, fmt_hint[0]).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    try:
        d = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        fmt_hint[:] = []
        return d.astimezone(timezone.utc) if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    for f in FORMATS:
        try:
            d = datetime.strptime(raw, f).replace(tzinfo=timezone.utc)
            fmt_hint[:] = [f]
            return d
        except ValueError:
            continue
    return None


def parse_csv(text: str) -> tuple[list[dict], dict]:
    """Reads candles from a CSV price file (for example an MT5 or TradingView export).
    Needs a date/time column (or separate date and time columns) and open, high, low, close."""
    sample = text[:20000]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    try:
        header = [_clean(h) for h in next(reader)]
    except StopIteration:
        raise CsvError("This CSV file is empty.") from None
    idx = {h: i for i, h in enumerate(header)}

    def col(*names):
        for nm in names:
            if nm in idx:
                return idx[nm]
        return None
    o, h, lo, c = col("open", "o"), col("high", "h"), col("low", "l"), col("close", "c", "price", "last")
    if None in (o, h, lo, c):
        raise CsvError("The file needs columns named open, high, low and close.")
    d_col, t_col = col("date", "day"), col("time", "hour")
    joint = col(*[n for n in TIME_NAMES if n not in ("date", "time")])
    if joint is None and d_col is None and t_col is not None:
        joint, t_col = t_col, None
    if joint is None and d_col is None:
        raise CsvError("The file needs a date or time column.")
    vol = col("volume", "vol", "tickvol", "tick volume", "tick_volume")
    hint: list = []
    candles, bad = [], 0
    for row in reader:
        if len(candles) >= CSV_MAX_ROWS:
            break
        if not row or all(not x.strip() for x in row):
            continue
        try:
            raw = row[joint] if joint is not None else (row[d_col] + (" " + row[t_col] if t_col is not None else ""))
            t = _parse_time(raw, hint)
            vals = [float(row[k].replace(",", "")) for k in (o, h, lo, c)]
        except (IndexError, ValueError):
            bad += 1
            continue
        if t is None:
            bad += 1
            continue
        v = None
        if vol is not None:
            try:
                v = float(row[vol])
            except (ValueError, IndexError):
                v = None
        candles.append({"t": t, "open": vals[0], "high": vals[1], "low": vals[2], "close": vals[3], "volume": v})
    if len(candles) < 100:
        raise CsvError(f"Only {len(candles)} usable price rows were found. The Lab needs at least 100.")
    candles.sort(key=lambda x: x["t"])
    dedup = {c["t"]: c for c in candles}
    candles = [dedup[k] for k in sorted(dedup)]
    gaps = [(b["t"] - a["t"]).total_seconds() for a, b in zip(candles[:-1], candles[1:]) if b["t"] > a["t"]]
    step = statistics.median(gaps) if gaps else 0
    return candles, {"rows": len(candles), "bad_rows": bad, "timeframe": timeframe_label(step),
                     "from": _iso(candles[0]["t"]), "to": _iso(candles[-1]["t"])}


def timeframe_label(seconds: float) -> str:
    if seconds <= 0:
        return "unknown"
    names = [(60, "1 minute"), (300, "5 minutes"), (900, "15 minutes"), (1800, "30 minutes"), (3600, "1 hour"),
             (14400, "4 hours"), (86400, "1 day"), (604800, "1 week")]
    best = min(names, key=lambda x: abs(x[0] - seconds))
    return best[1] if abs(best[0] - seconds) / best[0] < 0.2 else f"about {seconds / 3600:.1f} hours"


# ------------------------------------------------------------- currency to USD

def usd_rates(db: Session, symbol: str, book) -> tuple:
    """Returns (rate function, note). The function gives, for a candle, the rate that turns the
    market's second currency into US dollars. Crosses use the conversion pair's close from the
    day BEFORE the candle, so no future price is used."""
    import bisect

    from app.strategy import costs
    if costs.quote_currency(symbol) == "USD":
        return (lambda i: 1.0), None
    if symbol.startswith("USD"):  # USD/JPY etc.: the pair's own price at the trade's opening does it
        return (lambda i: 1.0 / book.open[i]), None
    pair = costs.conversion_pair(symbol)
    if not pair:
        return (lambda i: 1.0), f"No conversion rate for {costs.quote_currency(symbol)}; sizes assume 1 to 1 with USD."
    conv, invert = pair
    rows = db.execute(select(PriceHistory.t, PriceHistory.close).where(PriceHistory.symbol == conv, PriceHistory.timeframe == "1day")
                      .order_by(PriceHistory.t)).all()
    if not rows:
        return (lambda i: 1.0), f"The {conv} rate couldn't be loaded; sizes assume 1 to 1 with USD."
    days = [r[0].date() for r in rows]
    vals = [(1 / r[1] if invert else r[1]) for r in rows]
    rates = []
    for dt in book.datetimes():
        k = bisect.bisect_left(days, dt.date()) - 1
        rates.append(vals[max(k, 0)])
    return (lambda i: rates[i]), None
