"""Check the catalogue crosswalk and the scope of the two reproducible exercises."""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from dse_ai_trading.pattern_guide import catalog, lookup, published_names

ROOT = Path(__file__).resolve().parents[1]


def test_every_source_name_resolves_to_its_guide_family():
    names = ROOT / "src/dse_ai_trading/guide/names.md"
    counts: Counter[str] = Counter()
    section = ""
    for line in names.read_text().splitlines():
        if line.startswith("## "):
            section = line[3:]
        elif line.startswith("| ") and not line.startswith(("| Published name", "| ---")):
            term, code = line.strip("| ").split(" | ")
            assert lookup(term.lower()).startswith(code + "  "), term
            counts[section] += 1
    assert counts == {
        "CandleScanner": 103,
        "ChartSchool candles": 32,
        "ChartSchool price patterns": 21,
        "ChartSchool point and figure": 23,
    }
    assert len(published_names()) == 160
    assert len(catalog()) == 234
    assert len(lookup("P&F").split("\n\n")) == 11


@pytest.mark.parametrize(
    ("name", "code"),
    [
        ("Wyckoff phase C", "WY_C"),
        ("Alternate Bat", "ALT_BAT"),
        ("bearish meeting lines", "CDLCOUNTERATTACK"),
        ("P & F double top breakout", "PF_DOUBLE"),
        ("Double Top Reversal", "DOUBLE_TOP"),
        ("One-candle shooting star", "SINGLE_STAR"),
        ("Shooting Star", "CDLSHOOTINGSTAR"),
        ("Matching High", "MATCH_HIGH"),
    ],
)
def test_ambiguous_conventions_are_distinguished(name, code):
    card = lookup(name)
    assert card.startswith(code + "  ") and "\n\n" not in card
    assert ("TA-Lib candidate" in card) == code.startswith("CDL")


def test_candle_comparison_counts_once_and_excludes_latest(tmp_path):
    rows = [[i, 10, 11, 9, 10, 50] for i in range(30)]
    rows[12:14] = [[12, 11, 12, 8, 9, 50], [13, 8, 13, 7, 12, 50]]
    rows[19:21] = [[19, 9, 12, 8, 11, 50], [20, 11, 12, 7, 8, 50]]
    rows[21][5] = 0
    rows[22] = [22, 10, 10, 10, 10, 50]
    rows[-1] = [29, 9, 12, 9, 12, 50]
    data = tmp_path / "bars.json"
    data.write_text(json.dumps(rows))
    raw = subprocess.check_output(
        [sys.executable, str(ROOT / "benchmarks/dse_candles.py"), str(data)], text=True
    )
    totals = json.loads(raw)
    assert all(sum(row.values()) == 17 for row in totals.values())
    assert totals["U"]["both"] == 1
    # Bar 12 covers a zero-body candle and bar 20 ties the preceding close on opening.
    assert totals["D"]["library_only"] == 2
    assert totals["marubozu"]["both"] == 0
    assert totals["doji"]["both"] == 13


def test_shape_scoring_hides_answers_until_guesses(tmp_path):
    sheet = tmp_path / "shapes.svg"
    command = [sys.executable, str(ROOT / "benchmarks/chart_shapes.py"), "73", str(sheet)]
    assert subprocess.check_output(command) == b""
    original = sheet.read_bytes()
    assert original.count(b"<text ") == 30
    output = subprocess.check_output([*command, "--guesses", "T" * 30], text=True)
    assert "Correct 5 of 30" in output and original == sheet.read_bytes()
