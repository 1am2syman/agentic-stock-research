"""Compare candle conventions on one saved EcoSoft JSON window. Never score the latest bar."""

import argparse
import json
import random
from pathlib import Path

from dse_ai_trading.core.chart_patterns import Bar, analyze_window
from dse_ai_trading.pattern_guide import scan


def strict_side(a: Bar, b: Bar) -> str:
    if b.close > a.open > a.close > b.open:
        return "U"
    if b.close < a.open < a.close < b.open:
        return "D"
    return "N"


def compare(rows: list[Bar]) -> tuple[dict, dict]:
    analyze_window(rows)
    bars = rows[:-1]
    hits = {}
    for end in range(20, len(bars) + 20, 20):
        result = scan(bars[:end])
        if result["status"] == "unavailable":
            raise RuntimeError(result["reason"])
        for hit in result["hits"]:
            hits[hit["time"], hit["id"]] = hit["value"]
    counts = {
        key: {"both": 0, "library_only": 0, "rule_only": 0, "neither": 0}
        for key in ("U", "D", "doji", "marubozu")
    }
    sample = {key: [] for key in "UDN"}
    for i in range(10, len(bars)):
        a, b = bars[i - 1], bars[i]
        if b.volume <= 0 or b.high == b.low:
            continue
        side = strict_side(a, b)
        if a.volume and (a.close - a.open) * (b.close - b.open) < 0:
            sample[side].append(i)
        engulf = hits.get((b.time, "CDLENGULFING"), 0)
        rules = {
            "U": (side == "U", engulf > 0),
            "D": (side == "D", engulf < 0),
            "doji": (b.open == b.close, (b.time, "CDLDOJI") in hits),
            "marubozu": (abs(b.close - b.open) == b.high - b.low, (b.time, "CDLMARUBOZU") in hits),
        }
        for key, (strict, lib) in rules.items():
            group = ("both" if strict else "library_only") if lib else ("rule_only" if strict else "neither")
            counts[key][group] += 1
    return counts, sample


def draw(rows: list[Bar], indices: list[int]) -> str:
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="960">']
    for j, i in enumerate(indices):
        candles = rows[i - 7 : i + 1]
        low = min(b.low for b in candles)
        scale = 132 / (max(b.high for b in candles) - low)
        svg.append(f'<g transform="translate({240 * (j % 6)} {240 * (j // 6)})">')
        svg.append('<rect width="240" height="240" fill="white" stroke="#ccd"/>')
        svg.append(f'<text x="8" y="20" font-size="16">{j + 1}</text>')
        for k, bar in enumerate(candles):
            x = 20 + 28 * k
            color = "#058277" if bar.close > bar.open else "#d73c34"
            high, top, bottom, tail = [
                190 - (v - low) * scale
                for v in (bar.high, max(bar.close, bar.open), min(bar.close, bar.open), bar.low)
            ]
            svg.append(f'<path d="M{x} {high:.2f} V{tail:.2f}" stroke="{color}"/>')
            svg.append(
                f'<rect fill="{color}" x="{x - 9}" y="{top:.2f}" width="18" height="{max(1, bottom - top):.2f}"/>'
            )
        svg.append("</g>")
    return "".join(svg) + "</svg>"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--sheet", type=Path)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--guesses")
    args = parser.parse_args()
    try:
        rows = [Bar(*r) for r in json.loads(args.file.read_text())]
        counts, sample = compare(rows)
    except (OSError, ValueError, TypeError, RuntimeError) as exc:
        parser.error(str(exc))
    print(json.dumps(counts, indent=2))
    if args.sheet:
        if min(map(len, sample.values())) < 8:
            parser.error("Need eight available examples of each class for the sheet")
        rng = random.Random(args.seed)
        indices = [i for group in sample.values() for i in rng.sample(group, 8)]
        rng.shuffle(indices)
        args.sheet.write_text(draw(rows, indices))
        if args.guesses:
            truth = "".join(strict_side(rows[i - 1], rows[i]) for i in indices)
            guesses = "".join(args.guesses.upper().split())
            if len(guesses) != len(truth) or set(guesses) - set(sample):
                parser.error("Supply 24 U/D/N guesses")
            print("Key", truth)
            print("Correct", sum(x == y for x, y in zip(truth, guesses, strict=True)), "of", len(truth))
