"""Offline pattern cards and closed-bar TA-Lib recognition for EcoSoft evidence."""

from __future__ import annotations

import math
import re
from functools import cache
from pathlib import Path
from typing import NamedTuple

import numpy as np

from .core.chart_patterns import Bar


class Card(NamedTuple):
    topic: str
    name: str
    setting: str
    response: str
    trap: str


@cache
def catalog() -> dict[str, Card]:
    cards = {}
    for path in sorted(Path(__file__).with_name("guide").glob("*.md")):
        if path.name == "names.md":
            continue
        for line in path.read_text(encoding="utf8").splitlines():
            if not line.startswith("| ") or line.startswith(("| ID |", "| ---")):
                continue
            code, *fields = (cell.strip() for cell in line.strip("|").split("|"))
            if (
                code in cards
                or not re.fullmatch("[A-Z][A-Z0-9_]*", code)
                or len(fields) != 4
                or not all(fields)
            ):
                raise ValueError(f"Invalid pattern guide entry {code} in {path.name}")
            cards[code] = Card(path.stem, *fields)
    if not cards:
        raise ValueError("Missing packaged pattern guide")
    return cards


@cache
def published_names() -> dict[str, str]:
    names: dict[str, str] = {}
    path = Path(__file__).with_name("guide") / "names.md"
    for line in path.read_text(encoding="utf8").splitlines():
        if not line.startswith("| ") or line.startswith(("| Published name |", "| ---")):
            continue
        name, code = (part.strip() for part in line.strip("|").split("|"))
        key = re.sub(r"\bP\s*&\s*F\b", "P&F", name.upper())
        if not key or code not in catalog() or (key in names and names[key] != code):
            raise ValueError(f"Invalid guide mapping for {name}")
        names[key] = code
    return names


def _matches(words: list[str], text: str) -> bool:
    # Keep single letters specific enough to distinguish Wyckoff phases A through E.
    tokens = re.findall(r"P&F|[A-Z0-9]+", text)
    return bool(words) and all(word in (tokens if len(word) == 1 else text) for word in words)


def lookup(query: str) -> str:
    cards = catalog()
    query = query.strip().upper()
    if not query:
        return "\n".join(f"{card.topic}  {code}  {card.name}" for code, card in cards.items())
    query = re.sub(r"\bP\s*&\s*F\b", "P&F", query)
    words = re.findall(r"P&F|[A-Z0-9]+", query)
    if query in cards:
        matches = [query]
    elif query in published_names():
        matches = [published_names()[query]]
    else:
        matches = [
            code
            for code, card in cards.items()
            if _matches(words, f"{code} {card.name} {card.topic}".upper())
        ]
        for name, code in published_names().items():
            if code not in matches and _matches(words, name):
                matches.append(code)
    if not matches:
        raise ValueError("Unknown pattern. Leave unresolved and use patterns without arguments for the index.")
    return "\n\n".join(
        f"{code}  {cards[code].name}\n"
        f"{'TA-Lib candidate, check context' if cards[code].topic == 'candles' else 'Review rule, verify on the chart and prices'}\n"
        f"Setting and implication — {cards[code].setting}\n"
        f"Confirmation and response — {cards[code].response}\nFailure or trap — {cards[code].trap}"
        for code in matches
    )


@cache
def _detectors():
    import talib
    from talib import abstract

    names = sorted(talib.get_function_groups()["Pattern Recognition"])
    if set(names) != {k for k, v in catalog().items() if v.topic == "candles"}:
        raise ValueError("TA-Lib detector list differs from pattern guide")
    return talib.__version__, [(name, abstract.Function(name).lookback, getattr(talib, name)) for name in names]


def _price(item: dict, key: str) -> float:
    value = item.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"Expected positive {key} price")
    return value


def _check_confirmation(item: dict, bars: dict[int, Bar], event: Bar) -> dict:
    trigger, stop = _price(item, "trigger"), _price(item, "invalidation")
    direction = item.get("direction")
    if direction not in ("up", "down") or type(item.get("confirmation_time")) is not int:
        raise ValueError("Confirmation requires direction and a later completed bar")
    later = bars.get(item["confirmation_time"])
    if not later or later.time <= event.time or not later.volume or later.high == later.low:
        raise ValueError("Confirmation requires a later traded, completed bar")
    sign = 1 if direction == "up" else -1
    if sign * (later.close - trigger) <= 0 or sign * (trigger - stop) <= 0:
        raise ValueError("Close did not clear the trigger or invalidation is on the wrong side")
    if any(sign * (b.close - stop) <= 0 for b in bars.values() if b.time >= event.time):
        raise ValueError("Setup invalidated by a subsequent close")
    before = [b for b in bars.values() if b.time < later.time][-20:]
    total = sum(b.volume for b in before)
    return {
        "direction": direction,
        "confirmation_rvol_20": round(20 * later.volume / total, 3) if len(before) == 20 and total else None,
        "trigger": trigger,
        "invalidation": stop,
        "confirmation_time": later.time,
        "confirmation_close": later.close,
        "confirmation_volume": later.volume,
    }


def validate_findings(note: dict, view: dict, rows: list[Bar]) -> dict:
    """Require explicit abstention or timestamped evidence. Only price confirmation is mechanical."""
    status = note.get("assessment")
    claims = note.get("findings")
    if (
        status not in ("none", "unresolved", "assessed")
        or not isinstance(claims, list)
        or bool(claims) != (status == "assessed")
    ):
        raise ValueError("Choose none or unresolved with [], or assessed with findings")
    bars = {b.time: b for b in rows[:-1]}
    scan_data = view.get("analysis", {}).get("ta_lib", {})
    hits = {(h["id"], h["time"]) for h in scan_data.get("hits", [])}
    findings: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for item in claims:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item["id"] not in catalog():
            raise ValueError("Unknown pattern ID")
        code = item["id"]
        if type(item.get("time")) is not int or item["time"] not in bars:
            raise ValueError("Use a completed setup bar from this view")
        event = bars[item["time"]]
        if (code, event.time) in seen:
            raise ValueError("Duplicate setup in one view")
        seen.add((code, event.time))
        state = item.get("state")
        if state not in ("candidate", "rejected", "price_confirmed"):
            raise ValueError("Invalid pattern state")
        result: dict = {
            "id": code,
            "time": event.time,
            "state": state,
            "source": "TA-Lib" if (code, event.time) in hits else "visual",
        }
        for field in ("context", "volume", "countercase", "plan"):
            if not isinstance(item.get(field), str) or not item[field].strip():
                raise ValueError(f"Missing pattern field {field}")
            result[field] = item[field].strip()
        if state == "price_confirmed":
            if code.startswith("CDL") and (code, event.time) not in hits:
                raise ValueError(
                    "Unmatched candlestick. Keep as visual candidate pending detector verification"
                )
            if any(f["time"] == event.time and f["state"] == "price_confirmed" for f in findings):
                raise ValueError(
                    "Use one confirmed reading per bar and record competing interpretations separately"
                )
            if view["status"] != "complete" or not event.volume or event.high == event.low:
                raise ValueError("Cannot confirm a partial view or inactive bar")
            result.update(_check_confirmation(item, bars, event))
        findings.append(result)
    return {"assessment": status, "findings": findings}


def view_guide(key: str, bars: list[Bar], analysis: dict) -> str:
    """Small independent reading unit with one row per timestamp, even when signals overlap."""
    ta = analysis["ta_lib"]
    events: dict[int, list[str]] = {}
    for hit in ta["hits"]:
        events.setdefault(hit["time"], []).append(f"{hit['id']} ({hit['value']})")
    lines = [
        f"# {key} pattern evidence",
        "",
        f"TA-Lib ran {ta.get('detectors', 0)} detectors. Last scored time {analysis['through']}. Excluded {analysis['excluded_latest']}.",
        ta.get("reason", "")
        or (
            "Insufficient history for " + ", ".join(ta["insufficient_history"])
            if ta.get("insufficient_history")
            else ""
        ),
        f"Trend {analysis['trend']}. Flow {analysis['flow']}. Breakout assessment {analysis['breakout']['state']}.",
        f"Support {analysis['support']:.3f}. Resistance {analysis['resistance']:.3f}.",
        "",
        "One row per completed bar. Tags on one row overlap. Values are detector codes.",
        "RVOL uses the prior 20 bars and needs a separate time-of-day check intraday.",
        "",
        "| Widget time | Open | High | Low | Close | Volume | RVOL | Candidates |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for i in range(max(0, len(bars) - 20), len(bars)):
        b = bars[i]
        prior = sum(row.volume for row in bars[i - 20 : i]) if i >= 20 else 0
        rvol = f"{20 * b.volume / prior:.2f}" if prior else "unknown"
        tags = ", ".join(events.get(b.time, [])) or "—"
        lines.append(
            f"| {b.time} | {b.open:g} | {b.high:g} | {b.low:g} | {b.close:g} | {b.volume} | {rvol} | {tags} |"
        )
    for code in dict.fromkeys(hit["id"] for hit in ta["hits"]):
        lines.extend(["", "## " + lookup(code).replace("\n", "\n\n")])
    return "\n".join(lines) + "\n"


def scan(bars: list[Bar]) -> dict:
    """Only completed input bars. Integer outputs are library codes, never probabilities."""
    try:
        version, detectors = _detectors()
    except (ImportError, OSError, ValueError):
        return {"status": "unavailable", "reason": "Check charts extra, TA-Lib version and guide", "hits": []}
    prices = tuple(np.array([row[field] for row in bars], dtype=np.float64) for field in range(1, 5))
    skipped = []
    hits = []
    for code, lookback, detect in detectors:
        if len(bars) <= lookback:
            skipped.append(code)
            continue
        results = detect(*prices)
        for i in range(max(lookback, len(bars) - 20), len(bars)):
            if results[i] and bars[i].volume > 0 and bars[i].high > bars[i].low:
                hits.append({"id": code, "time": bars[i].time, "value": int(results[i])})
    return {
        "status": "partial" if skipped else "scanned",
        "version": version,
        "detectors": len(detectors) - len(skipped),
        "insufficient_history": skipped,
        "hits": sorted(hits, key=lambda h: h["time"], reverse=True),
    }
