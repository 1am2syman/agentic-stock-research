"""Verification of the fixed follow-up protocol and attribution."""

import pandas as pd
import pytest

from dse_ai_trading.research.edge.accumulation import (
    attribution,
    compare_means,
    profiles,
    qualifies,
)


def test_selection_uses_only_prior_completed_trades():
    days = pd.date_range("2015-01-01", "2019-12-31")
    dates = pd.date_range("2015-01-01", periods=8, freq="3MS")
    rows = [
        {"signal": d, "exit": d + pd.Timedelta(days=5), "net": 2.0, "stress": 1.0}
        for d in dates
    ]
    assert qualifies(rows)
    assert not qualifies(rows[:-1])
    assert not qualifies(
        [{**t, "stress": 100 if i == 0 else -1} for i, t in enumerate(rows)]
    )
    assert not qualifies([rows[0]] * 8)
    rows[-1]["exit"] = pd.Timestamp("2017-01-03")
    rows.append(
        {
            "signal": pd.Timestamp("2018-03-01"),
            "exit": pd.Timestamp("2018-03-08"),
            "net": -12.0,
            "stress": -12.5,
        }
    )

    class Tape:
        def __init__(self):
            self.names = ["AAA"]
            self.bids = {("accumulation", 0): [0]}
            self.days = days

        def simulate(self, schedule):
            return rows, [], []

    market = Tape()
    selected, summary, _ = profiles(market, ["AAA", "BBB"])
    assert selected == {("AAA", 2018)}
    assert summary.later.tolist() == [1, 0]
    assert not summary.repeated.any()


def test_delayed_signal_matching_and_replacement():
    dates = pd.date_range("2019-01-01", periods=6)
    base = pd.DataFrame(
        {"ticker": "AAA", "signal": dates, "net": [-9, -1, 1, 3, 7, 11]}
    )
    delayed = pd.DataFrame(
        {
            "ticker": ["AAA", "BBB"],
            "origin": [dates[-1], dates[0]],
            "signal": [dates[-1] + pd.Timedelta(days=1), dates[1]],
        }
    )
    assert attribution(base, delayed) == {
        "retained": 1,
        "added": 1,
        "losses_avoided": 2,
        "big_retained": 1,
        "best5_retained": 1,
    }


def test_bootstrap_resamples_identical_months_for_both_arms():
    dates = pd.date_range("2017-01-01", periods=60, freq="MS")
    base = pd.DataFrame({"signal": dates, "net": range(60)})
    months = pd.period_range("2017-01", "2021-12", freq="M")
    assert compare_means(base, base.assign(net=base.net + 1), months) == pytest.approx(
        (1, 1)
    )
    assert compare_means(base, base.iloc[:1], months) == (None, None)
