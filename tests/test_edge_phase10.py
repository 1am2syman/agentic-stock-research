from datetime import date, datetime
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from dse_ai_trading.adapters.ost_ecosoft import (
    DSE_SPECIAL_SESSIONS,
    OSTClient,
    OSTCredentials,
)
from dse_ai_trading.research.edge.phase5_run import schedule
from dse_ai_trading.research.edge.phase9_cash import Plan, subscribe
from dse_ai_trading.research.edge.phase10 import book, breadth
from dse_ai_trading.research.edge.phase10_execution import prior_bar


def test_confirmed_saturdays_survive_adapter():
    client = OSTClient(OSTCredentials("u", "p"))
    days = sorted(DSE_SPECIAL_SESSIONS)
    assert len(days) == 6
    assert all(date.fromisoformat(day).weekday() == 5 for day in days)
    data = {key: [10.0] * len(days) for key in "ohlcv"}
    stamps = [datetime.fromisoformat(d + "T00:00:00+00:00").timestamp() for d in days]
    with patch.object(
        client, "_request_json", return_value={**data, "s": "ok", "t": stamps}
    ):
        bars, _, diagnostic = client.fetch_history("DSEX", "1D", 100)
    assert diagnostic is None
    assert [b.date for b in bars] == days


def test_special_session_and_end_sentinel():
    days = pd.DatetimeIndex(["2026-10-15", "2026-10-17", "2026-10-18", "2026-10-22"])
    assert schedule(days, days, 2).tolist() == [2, 3, 4, 4]
    assert schedule(days, days, 3).tolist() == [3, 4, 4, 4]


def test_opening_gate_excludes_same_day_and_future_data():
    bars = np.tile([100.0, 99.0, 101.0, 100.0, 100000.0], (25, 1))
    before = prior_bar(bars, 20)
    bars[20:, 1:] = 0
    assert prior_bar(bars, 20) == before
    bars[20, 0] = np.nan
    assert prior_bar(bars, 20)[4] == 0
    bars[20, 0] = 100
    bars[17:20, 4] = np.nan
    assert prior_bar(bars, 20)[4] == 0


def test_exact_endpoint_and_complete_averages_are_distinct():
    c = pd.DataFrame(
        {"A": np.arange(60, dtype=float) + 1, "B": np.arange(60, 0, -1, dtype=float)}
    )
    c.loc[48, "B"] = np.nan
    x = breadth(c)
    assert x.broad.iloc[-1] == 0.5
    assert x.valid20.iloc[-1] == x.valid50.iloc[-1] == 1
    assert x.ma20.iloc[-1] == 1
    pd.testing.assert_frame_equal(x.iloc[:54], breadth(c.iloc[:54]))


def test_liquidity_budget_applies_after_ranking():
    frame = pd.DataFrame(
        {
            "ticker": ["A", "B"],
            "date": ["t", "t"],
            "turnover": [2, 1],
            "value": [2e7, 1e7],
            "q10": [1000, 20000],
            "close": [100, 100],
            "liquid": [True, True],
        }
    )
    a, b = book(frame, "turnover", "liquid")["t"]
    assert a.ticker == "A" and b.ticker == "B"
    assert a.value == pytest.approx(500000)
    assert frame.value.iloc[0] == 2e7


def test_tax_is_on_discount_and_fee_per_lot():
    day = date(2026, 12, 27)
    bill = subscribe(
        Plan("net", 0.07, 0.4, 91, income_tax=0.1, lot_fee=100), day, 200000
    )
    assert bill
    principal = 200000 / (1 + 0.07 * 91 / 365)
    assert bill.cost == pytest.approx(principal + 200)
    assert bill.value(day) == pytest.approx(principal)
    assert bill.face == pytest.approx(200000 - 0.1 * (200000 - principal))
