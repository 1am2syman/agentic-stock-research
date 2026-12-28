"""Independent checks on timing, scoring, account arithmetic and frozen replay."""

import json

import numpy as np
import pandas as pd
import pytest

from dse_ai_trading.research.cli import main
from dse_ai_trading.research.edge import signals
from dse_ai_trading.research.edge.engine import read_bars, run
from dse_ai_trading.research.edge.events import describe
from dse_ai_trading.research.edge.execution import CAPITAL, RULES, SETUPS, Market
from dse_ai_trading.research.edge.study import rank, verify


def panel(n=25):
    days = pd.date_range("2020-01-01", periods=n, freq="B")
    frame = pd.DataFrame(
        {
            "date": days,
            "ticker": "AAA",
            "sector": "A",
            "open": 100.0,
            "close": 100.0,
            "high": 101.0,
            "low": 99.0,
            "volume": 1e6,
            "resistance": 105.0,
            "support": 95.0,
            "atr": 2.0,
            "rvol": 1.0,
            "leading": True,
            "regime": "mixed",
            "eligible": True,
            "value": 25e6,
            **dict.fromkeys(SETUPS, False),
        }
    )
    frame.loc[0, list(SETUPS)] = True
    return frame, frame.set_index("date")[["close"]]


@pytest.mark.parametrize("rule", RULES)
def test_fills_charge_both_sides_and_settle(rule):
    frame, index = panel()
    trades, curve, positions = Market(frame, index).simulate({2020: rule})
    assert not positions
    (trade,) = trades
    assert trade["entry"] == index.index[1] and trade["exit"] == index.index[11]
    assert trade["net"] == pytest.approx(100 * (0.9975 / 1.0025 - 1))
    assert trade["stress"] < trade["net"]
    assert curve[11][2] == curve[12][2] < curve[13][2]
    assert curve[-1][1] == curve[-1][2] == pytest.approx(CAPITAL - 1000)


def test_gap_stop_suspension_and_unfilled_order():
    frame, index = panel()
    frame.loc[1, "close"] = 90.0
    frame.loc[3, "volume"] = 0.0
    frame.loc[4, "open"] = 80.0
    rule = {2020: "reclaim/fixed"}
    trades, _, _ = Market(frame, index).simulate(rule)
    assert trades[0]["exit"] == index.index[4] and trades[0]["net"] < -20
    assert Market(frame.iloc[:4], index).simulate(rule)[2][0]["order"] == "stop"
    frame.loc[1, "open"] = 104.0
    assert Market(frame, index).simulate(rule)[0] == []


def test_partial_sale_and_price_scale_discontinuity():
    frame, index = panel()
    frame.loc[2, "close"] = 106.0
    frame.loc[3, "open"] = 105.0
    trades, _, _ = Market(frame, index).simulate({2020: "expansion/partial"})
    (trade,) = trades
    assert trade["partial_date"] == index.index[3]
    assert trade["proceeds"] == 205000
    reference = frame.copy()
    reference["open"] *= 4
    verify(trades, (reference, index))
    assert trade["consistent"] and trade["alternate_net"] == pytest.approx(trade["net"])
    reference.loc[3, "open"] = 105.0
    verify(trades, (reference, index))
    assert not trade["consistent"]


def test_unclosed_profit_cannot_change_selection():
    dates = pd.date_range("2010-01-01", periods=60, freq="MS")
    trades = [
        {"signal": d, "exit": d + pd.Timedelta(days=5), "net": i % 3}
        for i, d in enumerate(dates)
    ]
    before = rank(trades, dates[-1])
    trades[-1]["net"] = 1000
    assert rank(trades, dates[-1]) == before
    assert before[3] is not None and before[2] is not None
    assert before[0] == 59 and before[3] < before[2]


def test_event_order_and_no_incomplete_windows(tmp_path):
    frame, index = panel(33)
    frame.loc[1, "close"] = 94.0
    frame.loc[2, "close"] = 120.0
    # Keep subsequent opens within the entry gap limit for all three complete windows.
    frame.loc[2, "open"] = 94.0
    frame.loc[3, "open"] = 120.0
    frame.loc[1:2, "low"] = 93.0
    frame.loc[2:3, "high"] = 121.0
    profiles = describe(frame, index, tmp_path)
    p = profiles[(profiles.sessions == 10) & (profiles.setup == "accumulation")].iloc[0]
    assert p.failures == 1 and p.wins == 0
    assert (
        profiles[(profiles.sessions == 30) & (profiles.setup == "all")].iloc[0].n == 3
    )


def test_duplicate_bar_is_rejected(tmp_path):
    frame, _ = panel()
    path = tmp_path / "AAA.csv"
    pd.concat([frame, frame]).to_csv(path, index=False)
    with pytest.raises(ValueError, match="duplicate"):
        read_bars(path, "2020-01-31")


def test_cli_and_frozen_paper_contract(tmp_path, monkeypatch):
    frame, index = panel(950)
    days = index.index
    history = tmp_path / "data"
    history.mkdir()
    sectors = tmp_path / "sectors.json"
    sectors.write_text(json.dumps({"AAA": "</script><script>bad()"}))
    for ticker in ("DSEX", "AAA"):
        frame.to_csv(history / f"{ticker}.csv", index=False)

    def predetermined(bars, idx, mapping):
        data = (
            frame.iloc[: len(idx)]
            .drop(columns=["open", "high", "low", "close", "volume"])
            .copy()
        )
        data["accumulation"] = np.arange(len(data)) % 13 == 0
        data["date"] = bars.date
        data["sector"] = mapping["AAA"]
        return data

    monkeypatch.setattr(signals, "signals", predetermined)
    cutoff = days[819].date().isoformat()
    end = days[-1].date().isoformat()
    root = tmp_path / "initial"
    assert (
        main(
            [
                "edge",
                "--history",
                str(history),
                "--sectors",
                str(sectors),
                "--as-of",
                cutoff,
                "--output",
                str(root),
            ]
        )
        == 0
    )
    assert "</script><script>bad()" not in (root / "index.html").read_text()
    frozen = root / "lock.json"
    replay = tmp_path / "paper"
    run(history, sectors, replay, end, paper=frozen)
    assert (replay / "lock.json").read_bytes() == frozen.read_bytes()
    assert not (replay / "ranking.csv").exists()
    ledger = pd.read_csv(replay / "trades.csv")
    assert len(ledger) > 0 and (ledger.entry > cutoff).all()
    with pytest.raises(ValueError, match="later"):
        run(history, sectors, tmp_path / "same", cutoff, paper=frozen)
    with pytest.raises(ValueError, match="duplicates"):
        run(history, sectors, tmp_path / "duplicate", end, verify_history=history)
    frame.loc[1, "close"] = 100.5
    frame.to_csv(history / "AAA.csv", index=False)
    with pytest.raises(ValueError, match="history changed"):
        run(history, sectors, tmp_path / "revised", end, paper=frozen)
    frozen.write_text(frozen.read_text().replace("accumulation/", "rotation/"))
    with pytest.raises(ValueError, match="frozen rule"):
        run(history, sectors, tmp_path / "tampered", end, paper=frozen)
