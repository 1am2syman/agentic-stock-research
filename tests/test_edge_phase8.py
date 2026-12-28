from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from dse_ai_trading.research.edge.phase5_run import CASES, buy
from dse_ai_trading.research.edge.phase8 import decide, fill_exit, indicators
from dse_ai_trading.research.edge.phase8_forward import forward


def setup_trade():
    bars = np.tile([100.0, 97.0, 103.0, 99.0, 5000.0], (45, 1))
    row = SimpleNamespace(ticker="X", date="prior", close=100.0, atr=2.0, support=98.0)
    t = buy(row, 10200, bars[0], CASES["main"], 0, "today", 2)
    assert t
    t.update(left=t["qty"], reduce=False, extended=False, proceeds=0.0)
    return bars, t


def test_partial_cash_and_stop_override():
    b, t = setup_trade()
    cost = CASES["main"]
    decide(t, "E4", 5, b, np.ones(45), np.zeros((45, 5)))
    assert t["reduce"] and t["qty"] == 101
    amount = fill_exit(t, 6, b[6], cost, 8, "six")
    assert amount == pytest.approx(50 * 100 * cost.sell)
    assert t["left"] == 51 and t["part_release"] == 8
    decide(t, "E4", 10, b, np.ones(45), np.zeros((45, 5)))
    assert t["order"] == "E4"
    fill_exit(t, 11, b[11], cost, 13, "eleven")
    assert t["proceeds"] == pytest.approx(101 * 100 * cost.sell)
    assert t["left"] == 0


def test_maturity_and_unfilled_partial():
    b, t = setup_trade()
    t["reduce"] = True
    assert fill_exit(t, 1, b[1], CASES["main"], 3, "one") == 0
    b[2, 4] = 5
    assert fill_exit(t, 2, b[2], CASES["main"], 4, "two") == 0
    b[2, 3] = 94
    decide(t, "E3", 2, b, np.ones(45), np.zeros((45, 5)))
    assert t["order"] == "stop"
    fill_exit(t, 3, b[3], CASES["main"], 5, "three")
    assert t["left"] == 0


@pytest.mark.parametrize(("price", "due"), [(110.0, 29), (111.0, 39)])
def test_extension_threshold(price, due):
    b, t = setup_trade()
    b[20, 3] = price
    for i in range(due + 1):
        assert not t["order"]
        decide(t, "X1", i, b, np.ones(45), np.zeros((45, 5)))
    assert t["order"] == "time"


def test_no_future_data_in_features():
    bars, _ = setup_trade()
    market = SimpleNamespace(prices={"X": bars})
    index = pd.Series(np.arange(45) + 100)
    before = indicators(market, index)["X"]
    bars[21:, 3] = 150
    np.testing.assert_equal(before[:21], indicators(market, index)["X"][:21])


def test_remaining_return_uses_first_available_open():
    b, _ = setup_trade()
    b[2, 4] = 0
    b[3, 0] = 102
    market = SimpleNamespace(days=list(range(45)), prices={"X": b})
    trades = pd.DataFrame(
        [
            {
                "ticker": "X",
                "entry": 0,
                "at": 0,
                "held": 6,
                "exit": 6,
                "qty": 100,
                "mature_at": 2,
                "price": 100,
                "exit_price": 100,
            }
        ]
    )
    x = forward(market, trades)
    assert x.h.tolist() == [1, 2, 5]
    assert x["first"].tolist() == [3, 3, 6]
    assert x.advantage.iloc[0] == pytest.approx(100 * (100 / 102 - 1))
