"""Make a shuffled, numbered image sheet. Keep the seed hidden until guesses are recorded."""

import argparse
import random
from itertools import pairwise
from pathlib import Path

# These are generating templates, not detection rules. N is an unconstrained random walk.
TEMPLATES = {
    "T": [0, 3, 8, 4, 8, 3, 1],
    "B": [8, 5, 0, 4, 0, 5, 7],
    "H": [0, 6, 3, 9, 3, 6, 0],
    "I": [9, 3, 6, 0, 6, 3, 9],
    "A": [0, 8, 2, 8, 4, 8, 6, 10],
    "N": [],
}


def panel(rng: random.Random, label: str, noise: float) -> str:
    anchors = TEMPLATES[label]
    prices = [0.0]
    for i in range(1, 61):
        if anchors:
            step = i * (len(anchors) - 1) / 60
            j = min(int(step), len(anchors) - 2)
            price = anchors[j] + (step - j) * (anchors[j + 1] - anchors[j])
            prices.append(price + rng.gauss(0, noise))
        else:
            prices.append(prices[-1] + rng.gauss(0, 1))
    if anchors:
        prices[0] = anchors[0]
    low = min(prices)
    scale = 122 / (max(prices) - low)
    y = [144 - (v - low) * scale for v in prices]
    parts = []
    for i, (a, b) in enumerate(pairwise(y)):
        color = "#058277" if b < a else "#d73c34"
        top, bottom = sorted((a, b))
        x = 12 + 5 * i
        parts.append(
            f'<path stroke="{color}" d="M{x} {top - rng.random() * 6:.1f} V{bottom + rng.random() * 6:.1f}"/>'
        )
        parts.append(
            f'<rect fill="{color}" x="{x - 2}" y="{top:.1f}" width="4" height="{max(1, bottom - top):.1f}"/>'
        )
    return "".join(parts)


def sheet(seed: int) -> tuple[str, str]:
    rng = random.Random(seed)
    cases = [(label, noise) for label in TEMPLATES for noise in (0.2, 0.4, 0.7, 1.0, 1.4)]
    rng.shuffle(cases)
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="960">']
    for i, (label, noise) in enumerate(cases):
        svg.append(f'<g transform="translate({320 * (i % 5)} {160 * (i // 5)})">')
        svg.append('<rect width="320" height="160" stroke="#ccd" fill="white"/>')
        svg.append(f'<text x="7" y="17" font-size="15">{i + 1}</text>')
        svg.append(panel(rng, label, noise) + "</g>")
    return "".join(svg) + "</svg>", "".join(label for label, _ in cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=int)
    parser.add_argument("output", type=Path)
    parser.add_argument("--guesses")
    args = parser.parse_args()
    svg, truth = sheet(args.seed)
    args.output.write_text(svg)
    if args.guesses:
        guesses = "".join(args.guesses.upper().split())
        if len(guesses) != len(truth) or set(guesses) - set(TEMPLATES):
            parser.error("Supply one T/B/H/I/A/N per panel")
        print("Key", truth)
        for label in TEMPLATES:
            print(
                label,
                "correct",
                sum(a == b == label for a, b in zip(guesses, truth, strict=True)),
                "predicted",
                guesses.count(label),
                "actual",
                truth.count(label),
            )
        print("Correct", sum(a == b for a, b in zip(guesses, truth, strict=True)), "of", len(truth))
