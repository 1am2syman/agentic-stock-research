from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from dse_ai_trading.research.edge.phase7 import Rule, budget, paths, rules
from dse_ai_trading.research.edge.phase7_signals import ranks, recoveries


def sample():
    return pd.DataFrame(
        {
            "ticker": "X",
            "session": [0, 1, 2, 3],
            "support": [100, 98, 98, 98],
            "low": [98, 100, 101, 101],
            "high": [102, 102, 104, 105],
            "close": [101, 101, 103, 104],
            "liquid": True,
            "rvol": [2, 0.7, 1.3, 2],
        }
    )


def test_recovery_order_and_no_future_leakage():
    x = sample()
    events = recoveries(x)
    assert events.spring.tolist() == [True, False, False, False]
    assert events.climax[0] and events.test[1] and events.strength[2]
    assert events.strength.sum() == 1
    pd.testing.assert_frame_equal(events.iloc[:2], recoveries(x.iloc[:2]))
    x.loc[2, "session"] = 7
    assert not recoveries(x).strength.any()


def test_delayed_recovery_lost_support_and_separate_symbols():
    x = sample()
    x.loc[0, "close"] = 99
    assert recoveries(x).spring[1]
    x.loc[1:, "ticker"] = "Y"
    assert not recoveries(x).spring.any()
    y = sample()
    y.loc[1, "low"] = 99
    assert not recoveries(y).strength.any()


def test_rank_combinations_are_daily():
    frame = pd.DataFrame(
        {
            "date": ["A", "A", "B"],
            "value": [1, 2, 3],
            "obv": [3, 2, 99],
            "contraction": [1, 2, 3],
            "sector": [1, 1, 1],
            "money": [2, 3, 4],
            "risk": [-0.15, -0.05, np.nan],
        }
    )
    x = ranks(frame)
    assert x.obv.tolist() == [1, 0.5, 1]
    assert x.risk.tolist() == [0.75, 0.75, 0.75]
    assert x.turnover.tolist() == [1, 2, 3]
    pd.testing.assert_frame_equal(x.iloc[:2], ranks(frame.iloc[:2]))


def test_sizing_and_limits():
    assert len({rule.name for rule in rules()}) == 57
    state = {"cash": 1e6, "peak": 1.2e6, "nav": 1e6}
    row = SimpleNamespace(close=100, atr=5, probability=0.11, value=4e7)
    assert budget(
        Rule("all", cap=15, atr=True, risk=True, brake=True), state, row
    ) == pytest.approx(25000)
    row.probability = np.nan
    assert budget(Rule("simple", cap=15, risk=True), state, row) == 150000


def test_paths_keep_hypothetical_and_missing_distinct():
    prices = np.tile([100.0, 95.0, 105.0, 100.0, 1000.0], (41, 1))
    prices[1, 3] = 104
    prices[6, 3] = np.nan
    t = pd.DataFrame(
        [
            {
                "ticker": "X",
                "entry": "2020-01-01",
                "net": 23,
                "price": 100,
                "at": 0,
                "held": 3,
            }
        ]
    )
    path = paths(SimpleNamespace(prices={"X": prices}), t)
    assert path.close[0] == pytest.approx(4.0)
    assert path.sold.tolist()[:3] == [False, False, True]
    assert path.valid.sum() == 3
    assert path.close.iloc[3:].isna().all()
