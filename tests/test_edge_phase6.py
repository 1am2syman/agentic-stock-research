import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from dse_ai_trading.research.edge.phase6 import diversifies, initial, size
from dse_ai_trading.research.edge.phase6_features import predictions, profile
from dse_ai_trading.research.edge.phase6_paper import quote_book, step


def candidate():
    return SimpleNamespace(
        ticker="X", date="2026-12-28", value=3e7, atr=5.0, close=100.0, support=94.0
    )


def test_constraints_only_use_history():
    r = candidate()
    s = initial()
    assert size("volatility", s, r) == 100000
    s["peak"] = 1200000
    assert size("drawdown", s, r) == 100000
    assert not diversifies("sector", ["Y"], "X", {"X": "A", "Y": "A"}, None, 0)
    returns = pd.DataFrame({"X": range(100), "Y": range(100)})
    returns.loc[60:, "Y"] = -200
    assert not diversifies("correlation", ["Y"], "X", {}, returns, 59)
    assert diversifies("correlation", ["Y"], "X", {}, returns, 88)


def test_missing_book_skips_and_fill_waits_for_maturity():
    for good in [False, True]:
        s = initial()
        step("30", s, 0, "2026-12-28", [candidate()], {}, {})
        book = {
            "X": {
                "bid": 99,
                "ask": 100,
                "visible_vwap": 100.5,
                "within_budget": True,
                "open": 100,
                "visible_shares": 1900,
                "target_shares": 1900,
                "spread_bps": 100,
                "received": "10:00",
            }
        }
        price = {"X": (100.0, 90.0, 103.0, 91.0, 100000.0)}
        x = step("30", s, 1, "2026-12-29", [], price, book if good else {})
        if not good:
            assert x["action"] == "skipped" and s["cash"] == 1e6
            continue
        assert s["lots"]["X"]["price"] == 100.5
        assert not step("30", s, 2, "2026-12-30", [], price, {})["sales"]
        assert step("30", s, 3, "2027-01-03", [], price, {})["sales"][0]["blocked"] == 1
        assert s["pending"][0][0] == 5


def test_stale_quotes(tmp_path):
    day = "2026-12-29"
    folder = tmp_path / "phase5/quotes" / day
    folder.mkdir(parents=True)
    prior = {"date": "2026-12-28", "checksum": "abc"}
    now = day + "T10:00:10+06:00"
    sample = {"ticker": "X", "received": now, "status": "observed", "as_of": now}
    payload = {
        "start": now,
        "samples": [sample],
        "source": "abc",
        "signal": prior["date"],
    }
    for stamp, expected in [
        (now, True),
        ("2026-12-28T10:00:10+06:00", False),
        ("invalid", False),
    ]:
        sample["as_of"] = stamp
        (folder / "1000.json").write_text(json.dumps(payload))
        assert bool(quote_book(tmp_path, day, prior)) == expected
    with pytest.raises(ValueError):
        quote_book(tmp_path, day, {**prior, "checksum": "changed"})


def test_expanding_training_and_thresholds():
    rows = pd.DataFrame(
        {
            "ticker": "X",
            "signal": ["2021-01-01"] * 61 + ["2022-03-01"],
            "entry": "2021-01-02",
            "maturity": ["2021-01-04"] * 60 + ["2022-02-01", "2022-03-06"],
            "sigma": 1.0,
            "atr_pct": 3.0,
            "downside": 1.0,
            "locked_loss": [4.0] * 60 + [10.0, 6.0],
            "missing_low": False,
        }
    )
    res = predictions(rows)
    assert res.n_train.tolist() == [60] * 4
    assert res.p.tolist() == [1.0, 0.0, 0.0, 0.0]
    assert res.actual.tolist() == [1, 1, 0, 0]


def test_profile_covers_dominant_bin():
    lo, hi, poc = profile(np.array([1.0, 2.0, 3.0]), np.array([1.0, 20.0, 1.0]))
    assert lo <= 2 <= hi and lo < poc < hi
