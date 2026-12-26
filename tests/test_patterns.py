import json
import re
from contextlib import nullcontext
from pathlib import Path

import pytest
import talib

from dse_ai_trading import chart_runs, pattern_guide
from dse_ai_trading.cli import main
from dse_ai_trading.core.chart_patterns import Bar
from dse_ai_trading.storage.memory import MemoryStore


def series():
    return [Bar(i, 100, 101, 99, 100, 1000) for i in range(25)] + [
        Bar(25, 102, 103, 98, 99, 1000),
        Bar(26, 98.8, 103, 98, 102.5, 1000),
        Bar(27, 102.5, 104, 102, 103.4, 1600),
        Bar(28, 103, 104, 91, 92, 2000),
    ]


def claim():
    return {
        "id": "CDLENGULFING",
        "time": 26,
        "state": "price_confirmed",
        "trigger": 103,
        "invalidation": 98,
        "direction": "up",
        "confirmation_time": 27,
        "context": "prior decline into 98",
        "volume": "1600 on the higher close",
        "countercase": "supply at 104",
        "plan": "wait for room",
    }


def test_guide_covers_the_library_and_visual_families(capsys):
    cards = pattern_guide.catalog()
    ids = {k for k, v in cards.items() if v.topic == "candles"}
    assert ids == set(talib.get_function_groups()["Pattern Recognition"]) and len(ids) == 61
    assert {
        "SHOULDERS",
        "ASC_TRI",
        "FIB_RETRACE",
        "BOS",
        "SPRING",
        "UTAD",
        "RSI",
        "VCP",
        "RENKO",
        "TRAP",
    } <= cards.keys()
    for code, card in cards.items():
        assert min(len(card.setting), len(card.response), len(card.trap)) > 20, code
        assert pattern_guide.lookup(code).startswith(code + "  ")
    assert "CDLENGULFING" in pattern_guide.lookup("bullish engulfing")
    assert main(["patterns", "Double", "bottom"]) == 0
    assert "DOUBLE_BOTTOM" in capsys.readouterr().out
    assert main(["patterns", "nonexistent-pattern"]) == 2
    assert "unresolved" in capsys.readouterr().err
    assert main(["patterns"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == len(cards)
    guide = Path(__file__).resolve().parents[1] / "skills/dse-trade-analyst/references/pattern-decisions.md"
    for link in re.findall(r"\]\(([^)#]+)", guide.read_text()):
        assert (guide.parent / link).is_file()


def test_scan_warmup_activity_and_missing_dependency(monkeypatch):
    rows = series()
    result = pattern_guide.scan(rows[:-1])
    assert result["detectors"] == 61 and result["status"] == "scanned"
    assert {"id": "CDLENGULFING", "time": 26, "value": 100} in result["hits"]
    assert min(h["time"] for h in result["hits"]) >= 8
    short = pattern_guide.scan(rows[:4])
    assert short["status"] == "partial" and "CDLHAMMER" in short["insufficient_history"]
    rows[26] = rows[26]._replace(volume=0)
    assert not any(h["time"] == 26 for h in pattern_guide.scan(rows)["hits"])

    def missing():
        raise ImportError

    monkeypatch.setattr(pattern_guide, "_detectors", missing)
    assert pattern_guide.scan(rows)["status"] == "unavailable"


@pytest.mark.parametrize(
    "change",
    [
        {"confirmation_time": 28},
        {"time": 28},
        {"confirmation_time": 26},
        {"confirmation_time": 10},
        {"trigger": 103.4},
        {"trigger": float("nan")},
        {"invalidation": 104},
        {"direction": "down"},
        {"context": " "},
        {"volume": ""},
        {"plan": ""},
        {"countercase": ""},
        {"id": "invented"},
        {"state": "buy"},
    ],
)
def test_unsupported_findings_are_rejected(change):
    with pytest.raises(ValueError):
        pattern_guide.validate_findings(
            {"assessment": "assessed", "findings": [{**claim(), **change}]}, {"status": "complete"}, series()
        )


def test_rejects_double_counting_partial_evidence_and_later_failure():
    note = {"assessment": "assessed", "findings": [{**claim(), "id": "RETEST"}]}
    with pytest.raises(ValueError, match="Unmatched candlestick"):
        pattern_guide.validate_findings(
            {"assessment": "assessed", "findings": [claim()]}, {"status": "complete"}, series()
        )
    with pytest.raises(ValueError, match="partial"):
        pattern_guide.validate_findings(note, {"status": "partial"}, series())
    with pytest.raises(ValueError, match="invalidated"):
        pattern_guide.validate_findings(note, {"status": "complete"}, [*series(), Bar(29, 92, 93, 91, 93, 100)])
    note["findings"].append({**claim(), "id": "BREAKOUT"})
    with pytest.raises(ValueError, match="one confirmed"):
        pattern_guide.validate_findings(note, {"status": "complete"}, series())


def test_new_review_preserves_evidence_and_legacy_still_works(tmp_path, monkeypatch):
    ost = chart_runs.ost
    monkeypatch.setattr(ost.OSTClient, "from_env", lambda: object())
    monkeypatch.setattr(ost, "chart_page", lambda _: nullcontext(object()))
    monkeypatch.setattr(ost, "select_chart", lambda *_: None)
    monkeypatch.setattr(ost, "set_interval", lambda *_: None)

    def png(label):
        return b"\x89PNG\r\n\x1a\n" + label + b"IEND\xaeB`\x82"

    monkeypatch.setattr(ost, "capture_raw", lambda *_: (png(b"raw"), series(), {"partial": False}))
    monkeypatch.setattr(ost, "annotate", lambda *_: png(b"annotated"))
    store = MemoryStore(tmp_path)
    key = "1D-1mo"
    summary = chart_runs.capture(store, "GP", [key])
    assert not summary["pattern_scan_gaps"]
    folder = (store.ticker_dir("GP") / summary["manifest"]).parent
    text = (folder / f"{key}-guide.md").read_text()
    assert "CDLENGULFING (100)" in text and "Failure or trap" in text and "| 28 |" not in text
    data = json.loads((folder / "review-template.json").read_text())
    data.update(conclusion="wait", conflicts="no room", invalidation="98")
    data["views"][key].update(visual="engulfing at 98", verification="clearance at 103.4")
    with pytest.raises(ValueError, match="assessment|assessed"):
        chart_runs.review(store, "GP", data)
    data["views"][key].update(assessment="assessed", findings=[claim()])
    chart_runs.review(store, "GP", data)
    reviewed = json.loads((folder / "review.json").read_text())
    item = reviewed["views"][key]["findings"][0]
    assert item["source"] == "TA-Lib" and item["confirmation_close"] == 103.4
    assert item["confirmation_rvol_20"] == 1.6
    assert store.read_journal("GP")[-1]["pattern_findings"][key] == ["CDLENGULFING price_confirmed"]
    legacy = chart_runs.capture(store, "GP", [key])
    old = store.ticker_dir("GP") / legacy["manifest"]
    run = json.loads(old.read_text())
    del run["review_schema"]
    old.write_text(json.dumps(run))
    data.update(run=run["run"], views={key: {"visual": "test", "verification": "test"}})
    assert chart_runs.review(store, "GP", data)["visual_review"] == "reviewed"
