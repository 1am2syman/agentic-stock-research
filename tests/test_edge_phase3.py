"""Integration checks on the fixed study and post-cutoff paper tracking."""

import hashlib
import json
from types import SimpleNamespace

import pandas as pd
import pytest

from dse_ai_trading.research.edge import phase3 as p
from dse_ai_trading.research.edge.close_capture import append_bar
from dse_ai_trading.research.edge.execution import SETUPS, Market
from dse_ai_trading.research.edge.forward import read_chain


def test_append_only_verified_closes(tmp_path):
    source = tmp_path / "original.csv"
    source.write_text("date,open,high,low,close,volume\n2021-01-01,20,22,19,21,40\n")
    target = tmp_path / "new.csv"
    old = SimpleNamespace(date="2021-01-01", close=21.0)
    day = "2021-01-02"
    new = SimpleNamespace(
        date=day, open=21.0, high=22.0, low=21.0, close=22.0, volume=50
    )
    with pytest.raises(ValueError, match="Unconfirmed"):
        append_bar(source, target, [old], day)
    assert not append_bar(source, target, [old], day, suspended=True)
    assert target.read_bytes() == source.read_bytes()
    assert append_bar(source, target, [old, new], day)
    assert len(pd.read_csv(target)) == 2 and len(pd.read_csv(source)) == 1
    old.close = 10.5
    with pytest.raises(ValueError, match="adjustment"):
        append_bar(source, target, [old, new], day)


def example(days):
    frames = []
    for ticker, value, score in [("AAA", 2e7, 0.1), ("BBB", 1e7, 0.8)]:
        frames.append(
            pd.DataFrame(
                {
                    "date": days,
                    "ticker": ticker,
                    "open": 100.0,
                    "high": 102.0,
                    "low": 99.0,
                    "close": 100.0,
                    "volume": 500000.0,
                    "regime": "mixed",
                    "eligible": True,
                    "value": value,
                    "score": score,
                    "atr": 2.0,
                    "rvol": 1.0,
                    "support": 95.0,
                    "resistance": 101.0,
                    **dict.fromkeys(SETUPS, False),
                    **dict.fromkeys(("base", "ac", "ar", "cr", "acr"), False),
                }
            )
        )
    data = pd.concat(frames, ignore_index=True)
    data.loc[data.date == days[0], "base"] = True
    return data


def test_ranking_and_trailing_exit_use_causal_prices():
    days = pd.date_range("2021-01-01", periods=20)
    data = example(days)
    data.loc[data.date == days[1], "close"] = 110.0
    data.loc[data.date == days[2], "close"] = 104.0
    data.loc[data.date == days[3], "close"] = 155.0
    market = Market(data, pd.DataFrame(index=days))
    assert p.simulate(market, data, "rank", 0)[0][0]["ticker"] == "BBB"
    trades, _, _ = p.simulate(market, data, "trail", 0)
    p.excursions(trades, market)
    (t,) = trades
    assert t["ticker"] == "AAA" and t["exit"] == days[3]
    assert t["peak_pct"] == pytest.approx(10) and t["giveback_pp"] == pytest.approx(10)
    assert not p.simulate(market, data, "acr", 0)[0]


def test_paper_from_flat_persists_and_detects_revisions(tmp_path, monkeypatch):
    days = pd.date_range("2021-03-01", periods=6)
    cutoff = "2021-03-01"
    data = example(days[1:])
    mapping = {"AAA": "One", "BBB": "Two"}
    idx = pd.DataFrame({"close": 100.0}, index=days)
    locks = [
        {"data": p.fingerprint(data, idx, mapping, cutoff), "checksum": "a" * 64}
    ] * 2
    monkeypatch.setattr(p, "inputs", lambda folder: (mapping, locks, cutoff))
    monkeypatch.setattr(
        p, "load", lambda folder, m, d: (data[data.date <= d], idx.loc[:d])
    )
    monkeypatch.setattr(p, "panel", lambda b, i, m: b)
    (tmp_path / "phase3").mkdir()
    (tmp_path / "phase3/protocol.txt").write_bytes(b"test")
    plan = {
        "cutoff": cutoff,
        "baseline": ["a" * 64] * 2,
        "model": p.model_id(),
        "protocol": hashlib.sha256(b"test").hexdigest(),
    }
    plan["checksum"] = p.seal(plan)
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan))
    root = tmp_path / "observations"

    def capture(date):
        return p.paper(tmp_path, path, tmp_path, date, root)

    with pytest.raises(ValueError, match="Missing"):
        capture("2021-03-03")
    assert capture("2021-03-02") == capture("2021-03-02")
    capture("2021-03-03")
    first, second = read_chain(root)
    assert "entry" not in first["positions"][1]["lots"][0]
    assert second["positions"][1]["lots"][0]["entry"].startswith("2021-03-03")
    assert len(second["positions"]) == 8
    data.loc[0, "close"] = 102.0
    with pytest.raises(ValueError, match="revised"):
        capture("2021-03-04")
