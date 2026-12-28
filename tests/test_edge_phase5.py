from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from dse_ai_trading.research.edge import phase5_quotes as quotes
from dse_ai_trading.research.edge.phase4 import Costs
from dse_ai_trading.research.edge.phase5 import FEATURES, outcomes, technical
from dse_ai_trading.research.edge.phase5_run import Market, schedule


def tape(start="2022-01-01"):
    days = pd.date_range(start, periods=35)
    raw = pd.DataFrame(
        {
            "date": days,
            "ticker": "A",
            "eligible": True,
            "value": 8e6,
            "regime": "mixed",
            "open": 100.0,
            "close": 101.0,
            "low": 100.0,
            "resistance": 100.0,
            "rvol": 1.0,
            "atr": 2.0,
            **dict.fromkeys(FEATURES, False),
        }
    )
    raw.loc[0, "expansion"] = True
    return raw, days


def test_confirmation_is_causal_and_needs_two_consecutive_sessions():
    raw, days = tape()
    x = technical(raw, days)
    assert x.confirmed.tolist()[:4] == [False, False, True, False]
    assert x.retest[2]
    raw.loc[3:, "close"] = 500.0
    pd.testing.assert_frame_equal(x.iloc[:3], technical(raw, days).iloc[:3])
    assert not technical(raw.drop(index=1), days).confirmed.any()
    raw.loc[1, "close"] = 99.0
    assert technical(raw, days).failed[2]


def test_forward_window_excludes_day_zero_day_31_and_cross_period():
    raw, days = tape()
    raw.loc[[0, 31], "close"] = 200.0
    raw.loc[30, "close"] = 121.0
    z = outcomes(technical(raw, days))
    assert len(z) == 5 and z.gain.iloc[0] == pytest.approx(21)
    assert z.gain.iloc[1] == pytest.approx(100)
    assert outcomes(technical(raw.drop(index=7), days)).empty
    raw, days = tape("2021-12-15")
    assert outcomes(technical(raw, days)).empty


def test_timing_and_settled_cash():
    days = pd.date_range("2022-01-01", periods=10)
    m = Market.__new__(Market)
    m.days = days.strftime("%Y-%m-%d").tolist()
    m.lags = {2: schedule(days, days.delete(2), 2)}
    row = SimpleNamespace(
        ticker="X", date=m.days[0], close=100.0, atr=1.0, support=96.0, value=3e7
    )
    m.books = {"cr": {m.days[0]: [row]}}
    a = np.tile([100.0, 99.0, 101.0, 100.0, 100000.0], (10, 1))
    m.prices = {"X": a}
    t, _, _ = m.simulate("cr", "5", Costs())
    assert t.iloc[0]["exit"] == m.days[6]
    a[1] = [100, 90, 102, 94, 100000]
    a[4] = [90, 90, 90, 90, 100000]
    t, e, _ = m.simulate("cr", "30", Costs())
    assert t.blocked[0] == 2 and t.iloc[0]["exit"] == m.days[5]
    assert t.locked_loss[0] == pytest.approx(10)
    assert e.cash[5] == e.cash[6] < e.cash[7]
    assert e.nav[7] == pytest.approx(1e6 - t.paid[0] + t.proceeds[0])


def test_quote_capacity_and_no_invented_liquidity():
    d = SimpleNamespace(
        is_block=False,
        as_of="10:00",
        volume=500,
        open=100,
        buy_levels=[{"price": 99, "volume": 500}],
        sell_levels=[{"price": 100, "volume": 2}, {"price": 102, "volume": 3}],
    )
    assert quotes.depth_snapshot(d, 510)["visible_vwap"] == pytest.approx(101.2)
    assert quotes.depth_snapshot(d, 1000)["visible_vwap"] is None
    d.is_block = True
    assert quotes.depth_snapshot(d, 510)["status"] == "unusable_book"


def test_monitor_rejects_stale_signals_and_duplicate_samples(tmp_path, monkeypatch):
    now = datetime(2026, 12, 29, 10, 0, tzinfo=quotes.DHAKA)
    last = {"date": "2026-12-27", "candidates": [], "checksum": "abc"}
    monkeypatch.setattr(quotes, "read_chain", lambda root: [last])
    client = SimpleNamespace(
        fetch_market_status=lambda: True,
        fetch_history=lambda *_: ([SimpleNamespace(date="2026-12-28")], None, None),
        fetch_index_data=lambda: {"DSEX": {"date": "2026-12-29"}},
    )
    with pytest.raises(ValueError, match="prior session"):
        quotes.observe(tmp_path, client, now)
    last["date"] = "2026-12-28"
    quotes.observe(tmp_path, client, now)
    with pytest.raises(FileExistsError):
        quotes.observe(tmp_path, client, now)
