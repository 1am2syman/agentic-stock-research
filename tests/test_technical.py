import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from dse_ai_trading.research.edge import technical as tech
from dse_ai_trading.research.edge.phase13_paper import initial
from dse_ai_trading.research.edge.watch_report import render


def test_skill_is_portable_and_links_resolve():
    repo = Path(__file__).resolve().parents[1]
    base = repo / "skills/dse-technical-research"
    assert "name: dse-technical-research" in (base / "SKILL.md").read_text()
    for file in base.glob("*.md"):
        content = file.read_text()
        assert "\x1b" not in content and "/home/" not in content
        for target in re.findall(r"\]\(([^)#]+)", content):
            assert (base / target).is_file(), target
    for sibling in ("dse-deep-research", "dse-trade-analyst"):
        assert (
            "../dse-technical-research/SKILL.md"
            in (base.parent / sibling / "SKILL.md").read_text()
        )


def test_selecting_private_run_requires_unambiguous_history(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    runs = tmp_path / "agentic-stock-research/runs"
    with pytest.raises(ValueError, match="DSE_ENGINE"):
        tech.engine_path(None)
    for name in ("a", "b"):
        engine = runs / name / "engine"
        (engine / "phase13").mkdir(parents=True)
        (engine / "phase13/protocol.txt").touch()
        if name == "a":
            assert tech.engine_path(None) == engine
    with pytest.raises(ValueError, match="DSE_ENGINE"):
        tech.engine_path(None)


def test_verification_rejects_changed_or_same_files(tmp_path):
    original = tmp_path / "original"
    replay = tmp_path / "replay"
    for folder in (original, replay):
        (folder / "phase13").mkdir(parents=True)
        for table in ("results", "paths", "trades", "paired", "stops"):
            (folder / "phase13" / f"{table}.csv").write_text("expected")
    assert tech.verify(original, replay, True)["count"] == 5
    with pytest.raises(ValueError, match="separate"):
        tech.verify(original, original, True)
    (replay / "phase13/trades.csv").write_text("different")
    with pytest.raises(ValueError, match="trades.csv"):
        tech.verify(original, replay, True)


def test_protect_replay_source(tmp_path):
    for dest in (tmp_path, tmp_path / "phase3/paper"):
        with pytest.raises(ValueError, match="outside"):
            tech.reproduce(tmp_path, dest)
    assert not list(tmp_path.iterdir())


def test_breadth_uses_exact_endpoints_and_suspension_blocks_setup():
    b = np.tile([99.0, 95.0, 102.0, 100.0, 100000.0], (70, 1))
    b[-1] = [102, 101, 108, 107, 200000]
    suspended = b.copy()
    suspended[-21] = np.nan
    suspended[-1, 4] = 0
    result, _ = tech.screen(
        {"A": b, "B": suspended},
        {"A": "one", "B": "two"},
        pd.Series(np.ones(70)),
        "2026-12-28",
    )
    assert result["valid"] == 1 and result["positive_pct"] == 100
    assert "breakout" in result["rows"]["A"]["styles"]
    assert not result["rows"]["B"]["eligible"]
    assert result["rows"]["B"]["return20_pct"] is None
    json.dumps(result, allow_nan=False)


def test_plan_cost_and_volume_caps():
    row = {"support": 90, "resistance": 100, "atr": 2, "q": 1000}
    plan = tech.plan(row, "breakout", 1e6)
    assert plan["shares"] == 50 and plan["reward_risk"] < 4
    assert tech.plan({**row, "atr": 0.01}, "breakout", 1e6)["shares"] == 0
    assert tech.plan({**row, "support": None}, "range", 1e6)["shares"] == 0


def test_holdings_respect_available_quantity_and_missing_quotes():
    position = {"ticker": "A", "shares": 100, "available": 25, "cost": 20}
    rows = {"A": {"close": 18, "support": 19, "sector": "Bank"}}
    closes = pd.DataFrame({"A": np.arange(1, 65)})

    def review(items):
        return tech.review({"cash": 200, "positions": items}, rows, closes)

    result = review([position])
    assert result["holdings"]["A"]["locked"] == 75
    assert result["sector_pct"] == {"Bank": 90}
    assert result["marked_value"] == 2000
    for bad in (
        [position, position],
        [{**position, "available": 101}],
        [{**position, "ticker": "B"}],
    ):
        with pytest.raises(ValueError):
            review(bad)


def test_paper_detects_changes_and_backlog(tmp_path, monkeypatch):
    states: list[dict] = [
        dict(initial(arm), events=[], source="a", quote_digest=None)
        for arm in (0, 3, 5)
    ]
    snapshot = {
        "date": tech.FIRST,
        "positions": states,
        "protocol": "frozen",
        "checksum": "abc",
    }
    closes = [
        {"date": tech.FIRST, "checksum": "a"},
        {"date": "2026-12-29", "checksum": "b"},
    ]
    monkeypatch.setattr(tech, "version", lambda root: "frozen")
    monkeypatch.setattr(
        tech,
        "read_chain",
        lambda path: closes if path.parent.name == "phase3" else [snapshot],
    )
    report = tech.paper(tmp_path)
    assert report["sessions"] == 0 and report["unprocessed"] == 1
    assert set(report["accounts"]) == {"X2", "P3", "P5"}
    states[1]["nav"] -= 1
    with pytest.raises(ValueError, match="Balance"):
        tech.paper(tmp_path)
    states[1]["nav"] += 1
    states[0]["source"] = "changed"
    with pytest.raises(ValueError, match="revision"):
        tech.paper(tmp_path)


def test_paper_measures_slippage_and_detects_missing_depth(tmp_path, monkeypatch):
    day = "2026-12-29"
    prior: list[dict] = [
        dict(initial(a), events=[], source="a", quote_digest=None) for a in (0, 3, 5)
    ]
    prior[0]["bid"] = {"ticker": "A"}
    first = {"date": tech.FIRST, "positions": prior, "protocol": "v", "checksum": "abc"}
    q = tmp_path / "phase13/quotes" / f"{day}.json"
    q.parent.mkdir(parents=True)
    q.write_text(
        json.dumps(
            {"source": "abc", "day": day, "quotes": [{"ticker": "A", "open": 100}]}
        )
    )
    digest = hashlib.sha256(q.read_bytes()).hexdigest()
    states: list[dict] = [
        dict(initial(a), events=[], source="b", quote_digest=digest) for a in (0, 3, 5)
    ]
    states[0]["events"] = [
        {"ticker": "A", "action": "buy", "price": 100.2, "spread": 15}
    ]
    second = {"date": day, "positions": states, "protocol": "v", "checksum": "def"}
    closes = [{"date": tech.FIRST, "checksum": "a"}, {"date": day, "checksum": "b"}]
    monkeypatch.setattr(tech, "version", lambda root: "v")
    monkeypatch.setattr(
        tech,
        "read_chain",
        lambda path: closes if path.parent.name == "phase3" else [first, second],
    )
    account = tech.paper(tmp_path)["accounts"]["X2"]
    assert account["execution"]["buy"]["mean_adverse_bps"] == pytest.approx(20)
    assert account["mean_fill_spread_bps"] == 15
    assert account["execution"]["profit_factor"] is None
    q.unlink()
    with pytest.raises(ValueError, match="revision"):
        tech.paper(tmp_path)


def test_private_html_escapes_names_and_never_overwrites(tmp_path):
    report = {
        "through": "2026-12-28",
        "regime": "thin",
        "index20_pct": 0,
        "positive_pct": 10,
        "valid": 10,
        "universe": 10,
        "assumption": "Watch",
        "capital": 1e6,
        "watches": {
            "range": [
                {
                    "ticker": "<script>",
                    "sector": "A&B",
                    "history": [1, None, 2],
                    "close": 2,
                    "support": 1,
                    "resistance": 3,
                    "rv": 1,
                    "return20_pct": 3,
                    "plan": {"condition": "Wait"},
                }
            ]
        },
    }
    out = tmp_path / "report.html"
    render(report, out)
    assert "&lt;script&gt;" in out.read_text() and "<script>" not in out.read_text()
    assert not out.stat().st_mode & 0o077
    with pytest.raises(FileExistsError):
        render(report, out)
