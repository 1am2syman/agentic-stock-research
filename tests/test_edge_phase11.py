from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from dse_ai_trading.research.edge.phase11 import features, labels
from dse_ai_trading.research.edge.phase11_exit import replay


def test_features_do_not_change_with_future_bars():
    prices = np.tile([9.0, 8.0, 11.0, 10.0, 2e6], (80, 1))
    baseline = features(prices)
    prices[60:] *= 3
    pd.testing.assert_frame_equal(features(prices).iloc[:60], baseline.iloc[:60])
    assert not baseline.ok.iloc[:19].any()
    assert baseline.ok.iloc[19]


def test_complete_horizons_and_reserved_close():
    prices = np.tile([10.0, 9.0, 10.0, 10.0, 2e6], (10, 1))
    prices[5, 2] = 12
    prices[-1, 2] = 20
    valid, hit = labels(prices, 5, 20)
    assert valid.sum() == 4 and (hit & valid).sum() == 4
    prices[3, :] = np.nan
    valid, _ = labels(prices, 5, 20)
    assert valid.sum() == 0


def simulated(mode="time", case="base", flat=False):
    days = pd.date_range("2025-06-01", periods=10).strftime("%Y-%m-%d").tolist()
    p = np.tile([10.0, 9.0, 11.0, 10.0, 2e6], (1, 10, 1))
    p[0, 1, 3] = 11 if mode == "partial" else 9
    p[0, 3, 1:3] = 10
    p[0, 4, 3] = 9
    signals = np.stack(
        [p[:, :, 3], np.ones((1, 10)), np.zeros((1, 10)), np.zeros((1, 10))], axis=2
    )
    env = (
        p,
        np.full((1, 10), 2e5),
        signals,
        np.zeros((1, 10)),
        days,
        ["bull"] * 10,
        None,
    )
    row = SimpleNamespace(j=0, ticker="A", date=days[0], atr=1, regime="bull")
    return replay(env, {0: [row]}, "range", mode, case, reject_flat=flat)


@pytest.mark.parametrize(
    ("case", "expected"), [("base", 3), ("late", 4), ("blocked", 5)]
)
def test_first_legal_sale_and_credit(case, expected):
    a, t, _ = simulated(case=case)
    assert t.exit.iloc[0] == a.date.iloc[expected]
    release = expected + (3 if case == "late" else 2)
    assert a.waiting.iloc[release - 1] > 0 and a.waiting.iloc[release] == 0
    assert a.nav.iloc[-1] == pytest.approx(1e6 + t.pnl.iloc[0])


def test_partial_credit_and_flat_veto():
    a, t, _ = simulated("partial")
    assert t.partial_day.iloc[0] == a.date.iloc[3]
    assert t.partial_release.iloc[0] == 5
    assert a.waiting.iloc[3] == t.partial_amount.iloc[0]
    assert a.cash.iloc[-1] == pytest.approx(1e6 + t.pnl.iloc[0])
    a, t, _ = simulated(flat=True)
    assert t.exit.iloc[0] == a.date.iloc[4]
