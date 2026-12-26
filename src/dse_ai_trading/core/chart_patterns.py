"""Descriptive rules for one visible OST window. Never score the forming bar."""

from __future__ import annotations

import math
from itertools import pairwise
from statistics import mean
from typing import NamedTuple


class Bar(NamedTuple):
    time: int
    open: float
    high: float
    low: float
    close: float
    volume: float


def candles(bars: list[Bar]) -> list[str]:
    if len(bars) < 3:
        return []
    a, b, c = bars[-3:]
    body = abs(c.close - c.open)
    span = c.high - c.low
    upper = c.high - max(c.open, c.close)
    lower = min(c.open, c.close) - c.low
    if not span or not c.volume:
        return []
    names = []
    if body <= span * 0.1:
        names.append("doji")
    elif lower >= 2 * body and upper <= body * 0.5:
        names.append("hammer shape")
    elif upper >= 2 * body and lower <= body * 0.5:
        names.append("shooting star shape")
    if c.close >= b.open > b.close >= c.open:
        names.append("bullish engulfing")
    if c.close <= b.open < b.close <= c.open:
        names.append("bearish engulfing")
    if abs(b.open - b.close) < abs(a.open - a.close) * 0.4:
        mid = (a.open + a.close) / 2
        if a.open > a.close >= max(b.open, b.close) and c.close > mid > c.open:
            names.append("morning star candidate")
        if a.open < a.close <= min(b.open, b.close) and c.close < mid < c.open:
            names.append("evening star candidate")
    return names


def fibonacci(bars: list[Bar]) -> dict:
    """Anchor the largest visible high/low span in chronological order."""
    low = min(bars, key=lambda b: b.low)
    high = max(bars, key=lambda b: b.high)
    if low.time == high.time or high.high == low.low:
        return {}
    start, end = sorted([(low.time, low.low), (high.time, high.high)])
    delta = end[1] - start[1]
    return {
        "start": start,
        "end": end,
        "retracement": {str(r): round(end[1] - delta * r, 3) for r in (0.236, 0.382, 0.5, 0.618, 0.786)},
        "extension": {
            str(r): round(start[1] + delta * r, 3) for r in (1.272, 1.618) if start[1] + delta * r > 0
        },
    }


def breakout(bars: list[Bar]) -> dict:
    """Track a break against a fixed prior ceiling for up to seven later candles."""
    if len(bars) < 21:
        return {"state": "insufficient history"}
    width = min(55, max(20, len(bars) - 8))
    for i in range(max(width, len(bars) - 8), len(bars)):
        prior = bars[i - width : i]
        pivot = max(b.high for b in prior)
        bar = bars[i]
        avg = mean(b.volume for b in prior[-20:])
        ratio = bar.volume / avg if avg else None
        event = {
            "pivot": pivot,
            "time": bar.time,
            "base_bars": width,
            "relative_volume": round(ratio, 2) if ratio is not None else None,
        }
        if bar.close <= pivot * 1.005:
            if i != len(bars) - 1:
                continue
            if bar.high > pivot:
                state = "breakout attempt"
            elif bar.close >= pivot * 0.98:
                state = "approaching resistance"
            else:
                state = "below resistance"
        else:
            state = "close above resistance"
            strong = ratio is not None and ratio >= 1.5
            if strong:
                state = "volume breakout"
            for j, later in enumerate(bars[i + 1 :], 1):
                if later.close < pivot:
                    state = "failed breakout"
                    break
                if not strong or later.volume == 0:
                    continue
                if state == "volume breakout":
                    if j == 1 and later.close > pivot:
                        state = "confirmed breakout"
                elif state == "successful retest" and later.close > bar.high:
                    state = "continuation after retest"
                elif later.low <= pivot * 1.02:
                    recovered = later.close > max(pivot, later.open)
                    state = "successful retest" if recovered else "retest in progress"
            if state == "failed breakout" and bars[-1].close > pivot:
                state = "reclaim after failure"
        return {**event, "state": state}
    raise ValueError("Missing breakout window")


def analyze_window(rows: list[Bar]) -> dict:
    if any(
        not all(math.isfinite(x) for x in b)
        or b.volume < 0
        or not (0 < b.low <= min(b.open, b.close) <= max(b.open, b.close) <= b.high)
        for b in rows
    ) or any(b.time >= c.time for b, c in pairwise(rows)):
        raise ValueError("Invalid or unordered chart candles")
    bars = rows[:-1]
    if len(bars) < 3:
        raise ValueError("Too few candles")
    current = bars[-1]
    window = bars[-21:]
    obv = 0.0
    ad = 0.0
    for prev, bar in pairwise(window):
        if bar.close != prev.close:
            obv += bar.volume if bar.close > prev.close else -bar.volume
        if bar.high > bar.low:
            ad += bar.volume * (2 * bar.close - bar.high - bar.low) / (bar.high - bar.low)
    flow = "mixed"
    if ad > 0 and obv > 0:
        flow = "possible accumulation"
    if ad < 0 and obv < 0:
        flow = "possible distribution"
    trend = "insufficient history"
    pullback = False
    if len(bars) >= 20:
        fast = mean(b.close for b in bars[-5:])
        slow = mean(b.close for b in bars[-20:])
        trend = "up" if fast > slow else "down" if fast < slow else "flat"
        pullback = fast > slow and slow * 0.98 <= current.close < fast
    prior = bars[-91:-1]
    support = min(b.low for b in prior)
    resistance = max(b.high for b in prior)
    return {
        "through": current.time,
        "excluded_latest": rows[-1].time,
        "close": current.close,
        "candles": candles(bars),
        "recent_patterns": [
            {"time": bars[i].time, "patterns": patterns}
            for i in range(max(2, len(bars) - 20), len(bars))
            if (patterns := candles(bars[i - 2 : i + 1]))
        ],
        "fibonacci": fibonacci(bars),
        "trend": trend,
        "support": support,
        "resistance": resistance,
        "pullback": pullback,
        "breakout": breakout(bars),
        "flow": flow,
        "obv_change": round(obv, 2),
        "ad_change": round(ad, 2),
        "flow_bars": len(window) - 1,
    }
