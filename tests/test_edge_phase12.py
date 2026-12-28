import numpy as np
import pytest

from dse_ai_trading.research.edge.phase12 import Protection, choices
from dse_ai_trading.research.edge.phase12_entry import (
    execution,
    load_bars,
    sell_price,
    triggers,
)
from dse_ai_trading.research.edge.phase12_rallies import separated


def test_protection_requires_peak_and_preserves_x2_stop():
    rule = Protection()
    assert rule.threshold(100, 104.99, 2) == -np.inf
    assert rule.threshold(100, 105, 2) == pytest.approx(101.2)
    assert Protection("atr", 5, 2).threshold(100, 110, 2) == 106
    assert Protection("trail", 5, 5).threshold(100, 110, 2) == 104.5
    assert len(set(choices())) == 25
    lot = {
        "at": 0,
        "extended": False,
        "peak": 110,
        "price": 100,
        "weak": 0,
        "volume": 0,
        "pv": 0,
        "order": "",
    }
    rule.apply(lot, "X2", 0, np.array([[100, 94, 100, 94, 100]]), [], [])
    assert lot["order"] == "stop"


def test_nonoverlap_and_connected_components_differ():
    starts = [0, 1, 59, 60, 61, 121]
    assert list(separated(starts)) == [0, 60, 121]
    assert list(separated(starts, True)) == [0, 121]


def test_reclaim_and_retest_wait_for_next_bar():
    bars = {
        0: (10, 9, 11, 10, 1000),
        5: (10, 9, 11, 10, 1000),
        10: (10, 8, 10, 8, 1000),
        15: (9, 9, 12, 12, 1000),
    }
    assert triggers(bars, 11) == {"reclaim": 20, "retest": 20}
    bars[20] = (10, 9, 11, 10, 100)
    assert triggers(bars, 11)["reclaim"] == 20
    del bars[5]
    assert not triggers(bars, 11)


def test_capacity_and_share_exit_require_observations():
    bars = {0: (10, 10, 10, 10, 100000), 5: (20, 20, 20, 20, 50000)}
    price, capacity = execution(bars, 0, 10)
    assert capacity == 100000
    assert price == pytest.approx(100000 / 7500)
    assert sell_price(bars, 7500) == pytest.approx(price)
    assert np.isnan(sell_price(bars, 7501))
    assert np.isnan(execution(bars, 0, 15)[0])


def test_conflicting_timestamp_stays_invalid(tmp_path):
    f = tmp_path / "sample.csv"
    f.write_text(
        "stamp,o,l,h,c,v\n"
        + "".join(f"2026-12-28T10:00,1,1,1,1,{v}\n" for v in [1, 2, 1])
    )
    assert load_bars(f)["2026-12-28"][0] is None
