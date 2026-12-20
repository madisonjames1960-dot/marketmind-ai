"""Indicators for the Strategy Lab. Plain Python, same input → same output.

Every function takes lists that run oldest → newest and returns a list of the same
length. A value is None until there is enough history (the "warm-up"). Each value
uses only that bar and earlier bars, so nothing can peek at the future."""
from __future__ import annotations

from datetime import datetime

Series = list  # list[float | None]


def sma(x: list, n: int) -> Series:
    out: Series = [None] * len(x)
    total, count = 0.0, 0
    for i, v in enumerate(x):
        total += v
        count += 1
        if count > n:
            total -= x[i - n]
            count = n
        if count == n:
            out[i] = total / n
    return out


def ema(x: list, n: int) -> Series:
    """Starts from the simple average of the first n values (the usual way)."""
    out: Series = [None] * len(x)
    if len(x) < n:
        return out
    k = 2 / (n + 1)
    prev = sum(x[:n]) / n
    out[n - 1] = prev
    for i in range(n, len(x)):
        prev = x[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def _ema_of_optional(x: Series, n: int) -> Series:
    """EMA of a series that starts with None values (used for the MACD signal line)."""
    start = next((i for i, v in enumerate(x) if v is not None), None)
    out: Series = [None] * len(x)
    if start is None:
        return out
    tail = ema([v for v in x[start:]], n)
    out[start:] = tail
    return out


def wilder(x: list, n: int) -> Series:
    """Wilder's smoothing (used by RSI, ATR and ADX)."""
    out: Series = [None] * len(x)
    if len(x) < n:
        return out
    prev = sum(x[:n]) / n
    out[n - 1] = prev
    for i in range(n, len(x)):
        prev = (prev * (n - 1) + x[i]) / n
        out[i] = prev
    return out


def rsi(close: list, n: int) -> Series:
    out: Series = [None] * len(close)
    if len(close) <= n:
        return out
    gains = [max(close[i] - close[i - 1], 0.0) for i in range(1, len(close))]
    losses = [max(close[i - 1] - close[i], 0.0) for i in range(1, len(close))]
    ag, al = wilder(gains, n), wilder(losses, n)
    for i in range(len(gains)):
        if ag[i] is None:
            continue
        out[i + 1] = 100.0 if al[i] == 0 else 100 - 100 / (1 + ag[i] / al[i])
    return out


def true_range(high: list, low: list, close: list) -> list:
    tr = [high[0] - low[0]]
    for i in range(1, len(close)):
        tr.append(max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1])))
    return tr


def atr(high: list, low: list, close: list, n: int) -> Series:
    return wilder(true_range(high, low, close), n)


def macd(close: list, fast: int, slow: int, signal: int) -> tuple[Series, Series, Series]:
    ef, es = ema(close, fast), ema(close, slow)
    line: Series = [a - b if a is not None and b is not None else None for a, b in zip(ef, es)]
    sig = _ema_of_optional(line, signal)
    hist: Series = [a - b if a is not None and b is not None else None for a, b in zip(line, sig)]
    return line, sig, hist


def bollinger(close: list, n: int, mult: float) -> tuple[Series, Series, Series]:
    mid = sma(close, n)
    up: Series = [None] * len(close)
    lo: Series = [None] * len(close)
    for i in range(n - 1, len(close)):
        w = close[i - n + 1:i + 1]
        m = mid[i]
        sd = (sum((v - m) ** 2 for v in w) / n) ** 0.5
        up[i], lo[i] = m + mult * sd, m - mult * sd
    return up, mid, lo


def highest(x: list, n: int) -> Series:
    out: Series = [None] * len(x)
    for i in range(n - 1, len(x)):
        out[i] = max(x[i - n + 1:i + 1])
    return out


def lowest(x: list, n: int) -> Series:
    out: Series = [None] * len(x)
    for i in range(n - 1, len(x)):
        out[i] = min(x[i - n + 1:i + 1])
    return out


def stochastic(high: list, low: list, close: list, n: int, smooth: int) -> tuple[Series, Series]:
    k: Series = [None] * len(close)
    for i in range(n - 1, len(close)):
        hh, ll = max(high[i - n + 1:i + 1]), min(low[i - n + 1:i + 1])
        k[i] = 50.0 if hh == ll else (close[i] - ll) / (hh - ll) * 100
    d: Series = [None] * len(close)
    for i in range(len(close)):
        w = k[max(0, i - smooth + 1):i + 1]
        if len(w) == smooth and all(v is not None for v in w):
            d[i] = sum(w) / smooth
    return k, d


def adx(high: list, low: list, close: list, n: int) -> Series:
    size = len(close)
    out: Series = [None] * size
    if size <= 2 * n:
        return out
    plus_dm, minus_dm = [0.0], [0.0]
    for i in range(1, size):
        up, down = high[i] - high[i - 1], low[i - 1] - low[i]
        plus_dm.append(up if up > down and up > 0 else 0.0)
        minus_dm.append(down if down > up and down > 0 else 0.0)
    tr = true_range(high, low, close)
    # Wilder sums (not averages) over n bars, from bar 1
    atr_s = wilder(tr[1:], n)
    p_s = wilder(plus_dm[1:], n)
    m_s = wilder(minus_dm[1:], n)
    dx: list = []
    idx: list = []
    for j in range(len(atr_s)):
        if atr_s[j] is None or atr_s[j] == 0:
            continue
        pdi, mdi = 100 * p_s[j] / atr_s[j], 100 * m_s[j] / atr_s[j]
        dx.append(0.0 if pdi + mdi == 0 else 100 * abs(pdi - mdi) / (pdi + mdi))
        idx.append(j + 1)
    smoothed = wilder(dx, n)
    for v, i in zip(smoothed, idx):
        if v is not None:
            out[i] = v
    return out


# ---------------------------------------------------------- added for Market Mind (Dec 2026)

def directional(high: list, low: list, close: list, n: int) -> tuple[Series, Series]:
    """+DI and -DI (which side is pushing harder), the same way ADX works them out."""
    size = len(close)
    pdi: Series = [None] * size
    mdi: Series = [None] * size
    if size <= n + 1:
        return pdi, mdi
    plus_dm, minus_dm = [0.0], [0.0]
    for i in range(1, size):
        up, down = high[i] - high[i - 1], low[i - 1] - low[i]
        plus_dm.append(up if up > down and up > 0 else 0.0)
        minus_dm.append(down if down > up and down > 0 else 0.0)
    tr = true_range(high, low, close)
    atr_s, p_s, m_s = wilder(tr[1:], n), wilder(plus_dm[1:], n), wilder(minus_dm[1:], n)
    for j in range(len(atr_s)):
        if atr_s[j]:
            pdi[j + 1], mdi[j + 1] = 100 * p_s[j] / atr_s[j], 100 * m_s[j] / atr_s[j]
    return pdi, mdi


def bb_width(close: list, n: int, mult: float) -> Series:
    """Bollinger Band width as % of the middle line. Small = quiet, squeezed market."""
    up, mid, lo = bollinger(close, n, mult)
    return [None if u is None or not m else (u - lw) / m * 100 for u, m, lw in zip(up, mid, lo)]


def atr_pct(high: list, low: list, close: list, n: int) -> Series:
    a = atr(high, low, close, n)
    return [None if v is None or not c else v / c * 100 for v, c in zip(a, close)]


def roc(close: list, n: int) -> Series:
    """% change of the close over the last n candles."""
    out: Series = [None] * len(close)
    for i in range(n, len(close)):
        if close[i - n]:
            out[i] = (close[i] / close[i - n] - 1) * 100
    return out


def range_pos(high: list, low: list, close: list, n: int) -> Series:
    """Where the close sits inside the last n candles' high-low range: 0 = at the low, 100 = at the high."""
    out: Series = [None] * len(close)
    for i in range(n - 1, len(close)):
        hh, ll = max(high[i - n + 1:i + 1]), min(low[i - n + 1:i + 1])
        out[i] = 50.0 if hh == ll else (close[i] - ll) / (hh - ll) * 100
    return out


def zscore(close: list, n: int) -> Series:
    """How many standard deviations the close is from its n-candle average."""
    mid = sma(close, n)
    out: Series = [None] * len(close)
    for i in range(n - 1, len(close)):
        w = close[i - n + 1:i + 1]
        sd = (sum((v - mid[i]) ** 2 for v in w) / n) ** 0.5
        out[i] = 0.0 if sd == 0 else (close[i] - mid[i]) / sd
    return out


def rank(x: Series, lookback: int) -> Series:
    """Percentile (0-100) of each value against its own last `lookback` values (itself included).
    Uses only that bar and earlier bars."""
    out: Series = [None] * len(x)
    for i in range(len(x)):
        v = x[i]
        if v is None or i - lookback + 1 < 0:
            continue
        w = [u for u in x[i - lookback + 1:i + 1] if u is not None]
        if len(w) < lookback:
            continue
        out[i] = sum(1 for u in w if u <= v) / len(w) * 100
    return out


class Book:
    """Price data for one market plus a cache of every indicator already worked out.

    Several tests on the same prices (for example the walk-forward settings) share
    one Book, so each indicator is calculated only once."""

    def __init__(self, candles: list[dict]):
        self.candles = candles
        self.time = [c["time"] for c in candles]
        self.open = [float(c["open"]) for c in candles]
        self.high = [float(c["high"]) for c in candles]
        self.low = [float(c["low"]) for c in candles]
        self.close = [float(c["close"]) for c in candles]
        self._cache: dict = {}
        self._dt: list[datetime] | None = None

    def __len__(self) -> int:
        return len(self.close)

    def field(self, name: str) -> list:
        return {"open": self.open, "high": self.high, "low": self.low, "close": self.close}[name]

    def datetimes(self) -> list[datetime]:
        if self._dt is None:
            self._dt = [datetime.fromisoformat(str(t).replace("Z", "+00:00")) for t in self.time]
        return self._dt

    def series(self, key: tuple) -> Series:
        """key = (indicator, *settings). See rules.OPERANDS for the list."""
        if key in self._cache:
            return self._cache[key]
        ind = key[0]
        if ind in ("open", "high", "low", "close"):
            s = self.field(ind)
        elif ind == "sma":
            s = sma(self.field(key[2]), key[1])
        elif ind == "ema":
            s = ema(self.field(key[2]), key[1])
        elif ind == "rsi":
            s = rsi(self.close, key[1])
        elif ind == "atr":
            s = atr(self.high, self.low, self.close, key[1])
        elif ind == "adx":
            s = adx(self.high, self.low, self.close, key[1])
        elif ind in ("macd", "macd_signal", "macd_hist"):
            line, sig, hist = macd(self.close, key[1], key[2], key[3])
            self._cache[("macd", *key[1:])], self._cache[("macd_signal", *key[1:])] = line, sig
            self._cache[("macd_hist", *key[1:])] = hist
            return self._cache[key]
        elif ind in ("bb_upper", "bb_middle", "bb_lower"):
            up, mid, lo = bollinger(self.close, key[1], key[2])
            self._cache[("bb_upper", *key[1:])], self._cache[("bb_middle", *key[1:])] = up, mid
            self._cache[("bb_lower", *key[1:])] = lo
            return self._cache[key]
        elif ind == "highest":
            s = highest(self.field(key[2]), key[1])
        elif ind == "lowest":
            s = lowest(self.field(key[2]), key[1])
        elif ind in ("stoch_k", "stoch_d"):
            k, d = stochastic(self.high, self.low, self.close, key[1], key[2])
            self._cache[("stoch_k", *key[1:])], self._cache[("stoch_d", *key[1:])] = k, d
            return self._cache[key]
        elif ind in ("plus_di", "minus_di"):
            p, m = directional(self.high, self.low, self.close, key[1])
            self._cache[("plus_di", key[1])], self._cache[("minus_di", key[1])] = p, m
            return self._cache[key]
        elif ind == "bb_width":
            s = bb_width(self.close, key[1], key[2])
        elif ind == "atr_pct":
            s = atr_pct(self.high, self.low, self.close, key[1])
        elif ind == "roc":
            s = roc(self.close, key[1])
        elif ind == "range_pos":
            s = range_pos(self.high, self.low, self.close, key[1])
        elif ind == "zscore":
            s = zscore(self.close, key[1])
        elif ind == "atr_rank":
            s = rank(self.series(("atr", key[1])), key[2])
        elif ind == "bbw_rank":
            s = rank(self.series(("bb_width", key[1], 2.0)), key[2])
        elif ind == "hour":
            s = [float(d.hour) for d in self.datetimes()]
        elif ind == "weekday":
            s = [float(d.weekday()) for d in self.datetimes()]
        else:  # pragma: no cover - rules.validate stops unknown names first
            raise ValueError(f"unknown indicator {ind}")
        self._cache[key] = s
        return s
