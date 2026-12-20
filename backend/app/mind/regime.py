"""Market type detector. Plain code, no AI, same input → same output.

For every candle it scores ten market types from several measurements (trend strength, the order of the
moving averages and their slope, volatility rank, squeeze rank, range width and position, RSI, how stretched
price is, and sudden shocks). The highest score wins. Confidence is high only when the winner is clearly
ahead of the next one; when no type scores well enough the answer is "unclear".

Every value at candle i uses only candle i and earlier ones, so history can be labelled without peeking
(a test proves it). History has no news archive, so in the past "abnormal" means a price shock only; live,
big news on the calendar also counts."""
from __future__ import annotations

from app.strategy import indicators

TYPES: dict[str, str] = {
    "strong_bullish": "Strong uptrend",
    "strong_bearish": "Strong downtrend",
    "weak_trend": "Weak or developing trend",
    "ranging": "Sideways range",
    "high_volatility": "High volatility",
    "low_volatility": "Low volatility",
    "consolidation": "Tight consolidation",
    "breakout_potential": "Possible breakout",
    "reversal_potential": "Possible reversal",
    "abnormal": "Abnormal or news-driven",
}
UNCLEAR = "unclear"
LABELS = {**TYPES, UNCLEAR: "Unclear (no type stands out)"}
WARMUP = 215          # EMA 200 plus the squeeze rank's 120 + 20 candles need this much history
MIN_SCORE = 0.35      # below this nothing stands out → unclear
NO_TRADE_TYPES = ("abnormal", UNCLEAR)


def _ramp(x: float | None, a: float, b: float) -> float:
    """0 at a, 1 at b, straight line between (works for a > b too)."""
    if x is None:
        return 0.0
    if a == b:
        return 1.0 if x >= b else 0.0
    t = (x - a) / (b - a)
    return 0.0 if t < 0 else 1.0 if t > 1 else t


class Detector:
    def __init__(self, book: indicators.Book):
        self.b = book
        s = book.series
        self.adx = s(("adx", 14))
        self.pdi, self.mdi = s(("plus_di", 14)), s(("minus_di", 14))
        self.e20, self.e50, self.e200 = s(("ema", 20, "close")), s(("ema", 50, "close")), s(("ema", 200, "close"))
        self.atr = s(("atr", 14))
        self.atr_rank = s(("atr_rank", 14, 100))
        self.bbw_rank = s(("bbw_rank", 20, 120))
        self.rp20, self.rp50 = s(("range_pos", 20)), s(("range_pos", 50))
        self.rsi = s(("rsi", 14))
        self.hi20, self.lo20 = s(("highest", 20, "high")), s(("lowest", 20, "low"))
        self.tr = indicators.true_range(book.high, book.low, book.close)

    def features(self, i: int) -> dict | None:
        b = self.b
        need = (self.adx[i], self.e200[i], self.atr[i], self.atr_rank[i], self.bbw_rank[i], self.rp50[i], self.rsi[i])
        if i < 10 or any(v is None for v in need) or self.e50[i - 10] is None or not self.atr[i]:
            return None
        a = self.atr[i]
        prev_atr = [self.atr[j] for j in range(i - 3, i) if self.atr[j]]
        shock = max((self.tr[j] / self.atr[j - 1]) for j in range(i - 2, i + 1) if self.atr[j - 1]) if prev_atr else 0.0
        gap = max(abs(b.open[j] - b.close[j - 1]) / self.atr[j - 1] for j in range(i - 2, i + 1) if self.atr[j - 1]) if prev_atr else 0.0
        adx5 = self.adx[i - 5]
        bbw5 = [self.bbw_rank[j] for j in range(i - 5, i + 1) if self.bbw_rank[j] is not None]
        return {
            "adx": self.adx[i], "adx_change_5": None if adx5 is None else self.adx[i] - adx5,
            "plus_di": self.pdi[i], "minus_di": self.mdi[i],
            "slope50_atr": (self.e50[i] - self.e50[i - 10]) / a,          # how far the 50 average moved in 10 candles, in ATRs
            "stretch_atr": (b.close[i] - self.e50[i]) / a,                # how far price is from the 50 average, in ATRs
            "align_up": b.close[i] > self.e50[i] > self.e200[i], "align_down": b.close[i] < self.e50[i] < self.e200[i],
            "fast_up": self.e20[i] is not None and self.e20[i] > self.e50[i],
            "fast_down": self.e20[i] is not None and self.e20[i] < self.e50[i],
            "atr_rank": self.atr_rank[i], "squeeze_rank": self.bbw_rank[i], "squeeze_rank_min5": min(bbw5) if bbw5 else None,
            "range20_atr": (self.hi20[i] - self.lo20[i]) / a if self.hi20[i] is not None else None,
            "range_pos20": self.rp20[i], "range_pos50": self.rp50[i], "rsi": self.rsi[i],
            "shock": shock, "gap": gap, "atr_pct": a / b.close[i] * 100 if b.close[i] else None,
        }

    @staticmethod
    def scores(f: dict) -> dict[str, float]:
        adx, slope, stretch = f["adx"], f["slope50_atr"], f["stretch_atr"]
        rising = (f["adx_change_5"] or 0) > 0
        up_align = 1.0 if f["align_up"] and f["fast_up"] else 0.5 if f["align_up"] else 0.0
        dn_align = 1.0 if f["align_down"] and f["fast_down"] else 0.5 if f["align_down"] else 0.0
        strength = _ramp(adx, 20, 35)
        s = {
            "abnormal": max(_ramp(f["shock"], 2.5, 4.0), _ramp(f["gap"], 1.5, 3.0)),
            "strong_bullish": up_align * strength * _ramp(slope, 0.2, 1.0),
            "strong_bearish": dn_align * strength * _ramp(-slope, 0.2, 1.0),
        }
        partial = max(up_align, dn_align, 0.5 if (f["fast_up"] or f["fast_down"]) else 0.0)
        developing = _ramp(adx, 14, 20) * (1 - _ramp(adx, 26, 34)) * max(_ramp(abs(slope), 0.1, 0.5), 0.6 if rising else 0.0)
        s["weak_trend"] = partial * developing
        s["ranging"] = (1 - _ramp(adx, 18, 26)) * (1 - _ramp(abs(slope), 0.15, 0.6)) * (1 - _ramp(f["atr_rank"], 75, 92)) \
            * _ramp(f["range20_atr"], 2.0, 3.5) * (1 - _ramp(f["squeeze_rank"], 15, 5))
        s["consolidation"] = (1 - _ramp(f["squeeze_rank"], 15, 35)) * (1 - _ramp(adx, 20, 28)) * (1 - _ramp(f["range20_atr"], 4.0, 6.0))
        edge = max(f["range_pos20"] or 50, 100 - (f["range_pos20"] or 50))
        s["breakout_potential"] = (1 - _ramp(f["squeeze_rank_min5"], 20, 40)) * _ramp(edge, 75, 95) * (1.0 if rising else 0.6)
        ext_up = _ramp(stretch, 2.5, 4.0) * _ramp(f["rsi"], 68, 80)
        ext_dn = _ramp(-stretch, 2.5, 4.0) * _ramp(f["rsi"], 32, 20)
        s["reversal_potential"] = max(ext_up, ext_dn) * (1.0 if not rising else 0.7)
        trendish = max(s["strong_bullish"], s["strong_bearish"])
        s["high_volatility"] = 0.9 * _ramp(f["atr_rank"], 75, 95) * (1 - 0.5 * trendish)
        s["low_volatility"] = 0.85 * (1 - _ramp(f["atr_rank"], 8, 25))
        return s

    def at(self, i: int, detail: bool = False) -> dict:
        f = self.features(i)
        if f is None:
            return {"regime": None, "confidence": 0.0, "reason": "not enough history"}
        sc = self.scores(f)
        ranked = sorted(sc.items(), key=lambda kv: kv[1], reverse=True)
        (top, s1), (_, s2) = ranked[0], ranked[1]
        conf = s1 * (0.5 + 0.5 * min(1.0, (s1 - s2) / 0.3))
        label = top if s1 >= MIN_SCORE else UNCLEAR
        out = {"regime": label, "confidence": round(conf if label != UNCLEAR else 0.0, 3)}
        if detail:
            slope = f["slope50_atr"]
            direction = "up" if (f["align_up"] or slope > 0.3) and slope > 0 else "down" if (f["align_down"] or slope < -0.3) and slope < 0 else "flat"
            out.update({
                "label": LABELS[label], "direction": direction,
                "volatility": "high" if f["atr_rank"] >= 75 else "low" if f["atr_rank"] <= 25 else "normal",
                "scores": {k: round(v, 3) for k, v in ranked}, "runner_up": ranked[1][0], "top_score": round(s1, 3),
                "features": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in f.items()},
                "reason": explain(label, f),
            })
        return out

    def series(self) -> list[tuple[str | None, float]]:
        return [(r["regime"], r["confidence"]) for r in (self.at(i) for i in range(len(self.b)))]


def explain(label: str, f: dict) -> str:
    adx = f["adx"]
    return {
        "strong_bullish": f"Averages line up upward (price above the 50 and 200), the 50 is rising and ADX is {adx:.0f} (strong).",
        "strong_bearish": f"Averages line up downward (price below the 50 and 200), the 50 is falling and ADX is {adx:.0f} (strong).",
        "weak_trend": f"A trend is starting or fading: ADX is {adx:.0f} and the averages only partly line up.",
        "ranging": f"ADX is {adx:.0f} (no trend), the 50 average is flat and price moves inside a normal-width range.",
        "high_volatility": f"Candles are bigger than {f['atr_rank']:.0f}% of the last 100.",
        "low_volatility": f"Candles are smaller than {100 - f['atr_rank']:.0f}% of the last 100.",
        "consolidation": f"The Bollinger Bands are tighter than {100 - f['squeeze_rank']:.0f}% of the last 120 candles and ADX is {adx:.0f}.",
        "breakout_potential": "The market was squeezed tight and price is now pressing on the edge of its 20-candle range.",
        "reversal_potential": f"Price is stretched {abs(f['stretch_atr']):.1f} ATRs from the 50 average with RSI at {f['rsi']:.0f}.",
        "abnormal": f"A sudden move: a recent candle or gap was {max(f['shock'], f['gap']):.1f}× the normal size.",
        UNCLEAR: "No market type stands out clearly, so the reading is uncertain.",
    }[label]


def label_history(book: indicators.Book) -> list[tuple[str | None, float]]:
    return Detector(book).series()


def check_labels(book: indicators.Book, labels: list[tuple[str | None, float]], horizon: int = 10) -> dict:
    """Honest check that the labels mean something: what price did over the NEXT `horizon` candles after each
    label (how big the range was, as % of price, and how often a trend label was followed by a move its way).
    Shown on the page, never used to trade."""
    det = Detector(book)
    acc: dict[str, dict] = {}
    n = len(book)
    for i, (lab, _c) in enumerate(labels):
        if lab is None or i + horizon >= n or not det.atr[i]:
            continue
        move = book.close[i + horizon] - book.close[i]
        size = (max(book.high[i + 1:i + horizon + 1]) - min(book.low[i + 1:i + horizon + 1])) / book.close[i] * 100
        a = acc.setdefault(lab, {"count": 0, "size": 0.0, "with": 0, "dir_count": 0})
        a["count"] += 1
        a["size"] += size
        if lab in ("strong_bullish", "strong_bearish"):
            a["dir_count"] += 1
            if (move > 0) == (lab == "strong_bullish"):
                a["with"] += 1
    total = sum(a["count"] for a in acc.values()) or 1
    return {k: {"share_pct": round(a["count"] / total * 100, 1), "candles": a["count"],
                "next_range_pct": round(a["size"] / a["count"], 3),
                "went_with_trend_pct": round(a["with"] / a["dir_count"] * 100, 1) if a["dir_count"] else None}
            for k, a in sorted(acc.items(), key=lambda kv: -kv[1]["count"])}
