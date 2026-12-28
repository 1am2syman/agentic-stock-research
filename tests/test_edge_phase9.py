from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from dse_ai_trading.research.edge.phase9 import shared, summary
from dse_ai_trading.research.edge.phase9_cash import (
    Plan,
    release,
    simulate,
    subscribe,
    yield_at,
)

SUNDAY = date(2017, 1, 1)


def test_bill_units_and_delayed_release():
    plan = Plan("bill", 0.07, 0.4, 91)
    h = subscribe(plan, SUNDAY, 150000)
    assert h and h.face == 100000
    assert h.value(SUNDAY) == h.cost
    assert h.cost < h.value(SUNDAY + timedelta(days=50)) < h.face
    assert subscribe(plan, SUNDAY, h.cost - 1) is None
    assert subscribe(plan, SUNDAY + timedelta(days=1), 200000) is None
    held = [h]
    assert release(held, SUNDAY + timedelta(days=91), 20, 2) == 0
    assert release(held, SUNDAY + timedelta(days=92), 21, 2) == 0
    assert release(held, SUNDAY + timedelta(days=93), 22, 2) == h.face
    assert not held


def test_ladder_and_lagged_rates():
    h = subscribe(Plan("one", 0.07, 0.2, 91, stagger=True), SUNDAY, 800000)
    assert h and h.face == 100000
    assert yield_at(SUNDAY) == pytest.approx(0.0349)
    assert yield_at(date(2025, 6, 30)) == pytest.approx(0.1161)


def test_missing_sundays_do_not_change_bill_only_terminal_nav():
    dates = pd.date_range(SUNDAY, periods=191)
    results = []
    for days in [dates, dates[dates.day_of_week != 6]]:
        m = SimpleNamespace(days=days.strftime("%Y-%m-%d").tolist())
        path, _ = simulate(m, {}, "X2", None, None, None, Plan("bill", 0.07, 0, 91))
        assert np.allclose(path.nav, path.cash + path.locked)
        assert np.allclose(path.nav, 1e6 + path.income)
        results.append(path.nav.iloc[-1])
    assert results[0] == pytest.approx(results[1])


def test_shared_clock_rebuilds_maturity_without_mutating_original():
    dates = pd.date_range(SUNDAY, periods=6)
    m = SimpleNamespace(
        days=dates.strftime("%Y-%m-%d").tolist(), prices={"X": np.arange(6)}
    )
    sub, index = shared(m, pd.Series(range(6)), dates[::2])
    assert sub.prices["X"].tolist() == index.tolist() == [0, 2, 4]
    assert sub.lags[2].tolist() == [2, 3, 3]
    assert len(m.days) == 6
    assert summary([900000, 1100000])["dd"] == pytest.approx(10)
