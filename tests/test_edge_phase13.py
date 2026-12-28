from types import SimpleNamespace

import numpy as np
import pytest

from dse_ai_trading.research.edge.phase13_depth import price_for, targets
from dse_ai_trading.research.edge.phase13_paper import initial, step

DAY = "2026-12-29"
Q = {
    "received": DAY + "T10:01:08+06:00",
    "stamp": DAY + "T04:01:04Z",
    "open": 100.0,
    "block": False,
    "asks": [{"price": 100.0, "volume": 20}, {"price": 100.2, "volume": 980}],
    "bids": [{"price": 99.9, "volume": 1000}],
}


def test_depth():
    assert price_for(Q, DAY, "buy", 40)[0] == pytest.approx(100.1)
    assert price_for(Q, DAY, "sell", 1000)[0] == 99.9
    assert price_for(Q, DAY, "sell", 1001) is None
    for bad in [
        {"block": True},
        {"stamp": DAY + "T03:50:00Z"},
        {"asks": []},
        {"bids": [{"price": 101, "volume": 50}]},
        {"error": "offline"},
    ]:
        assert price_for({**Q, **bad}, DAY, "buy", 1) is None


def advance(state, i, close, quoted=True):
    bars = np.tile([100.0, 99.0, 102.0, 100.0, 10000.0], (35, 1))
    bars[i] = [100.0, 100.0, 100.0, close, 0.0]
    return step(
        state,
        i,
        DAY,
        SimpleNamespace(prices={"S": bars}),
        np.ones(35),
        {"S": np.zeros((35, 5))},
        None,
        [],
        {"S": Q} if quoted else {},
    )


def account(arm):
    s = initial(arm)
    s["bid"] = {
        "ticker": "S",
        "budget": 10000.0,
        "close": 100.0,
        "atr": 2.0,
        "support": 95.0,
    }
    return s


def test_missing_skip_and_pending_targets():
    x = advance(account(0), 20, 100, False)
    assert x["missed"] == 1 and x["cash"] == 1e6 and not x["lots"]
    y = advance(account(3), 20, 90)
    assert targets({"positions": [x, y, account(5)]}) == ["S"]
    advance(y, 21, 99)
    assert y["lots"]["S"]["order"] == "stop" and not y["closed"]
    advance(y, 22, 100, False)
    assert y["deferred"] == 1 and y["lots"]["S"]["order"] == "stop"
    cash = y["cash"]
    advance(y, 23, 100)
    assert y["closed"] == 1 and y["cash"] == cash and y["pending"]["25"] > 0
    nav = y["nav"]
    advance(y, 24, 100)
    assert y["cash"] == cash
    advance(y, 25, 100)
    assert y["cash"] == nav and not y["pending"]


@pytest.mark.parametrize(("arm", "trigger"), [(0, ""), (3, "protect"), (5, "")])
def test_close_activation(arm, trigger):
    s = advance(account(arm), 20, 104)
    assert 990000 <= s["cash"] < 1e6
    advance(s, 21, 101)
    assert s["lots"]["S"]["order"] == trigger
