"""Checks for the fixed-ledger intraday execution diagnostic."""

import numpy as np
import pandas as pd
import pytest

from dse_ai_trading.research.edge.fills import inspect_fills


def ledger(**changes):
    trade = {
        "ticker": "AAA",
        "entry": "2024-01-02",
        "price": 100.0,
        "exit_price": 110.0,
        "net": 9.0,
        "label": "fixed",
    }
    trade.update(changes)
    return pd.DataFrame([trade])


def intraday():
    return pd.DataFrame(
        {
            "ticker": "AAA",
            "time": pd.date_range("2024-01-02 10:00", periods=7, freq="5min"),
            "open": [99.0, 100, 100, 100, 100, 100, 102],
            "high": [103.0] * 7,
            "low": [98.0] * 7,
            "close": [100.0] * 7,
            "volume": [1000] * 7,
        }
    )


def test_fixed_exit_fees_factor_and_ledger_preservation():
    trades, bars = ledger(), intraday()
    original_trades, original_bars = trades.copy(deep=True), bars.copy(deep=True)
    result = inspect_fills(trades, bars).iloc[0]
    delayed_price = 102 * 100 / 99
    delayed_net = 100 * (110 / delayed_price * 0.9975 / 1.0025 - 1)
    assert result.status == "ok" and result.reason is None
    assert result.factor == pytest.approx(100 / 99)
    assert result.delay_price == pytest.approx(delayed_price)
    assert result.delay_net == pytest.approx(delayed_net)
    assert result.delta == pytest.approx(delayed_net - 9)
    assert result.label == "fixed" and result.exit_price == 110
    pd.testing.assert_frame_equal(trades, original_trades)
    pd.testing.assert_frame_equal(bars, original_bars)


def test_missing_slot_is_not_filled_from_other_times_dates_or_tickers():
    bars = intraday().drop(index=3)
    extras = intraday().iloc[[3]].copy()
    extras["time"] += pd.Timedelta(days=1)
    wrong_ticker = intraday().iloc[[3]].assign(ticker="BBB")
    later = intraday().iloc[[3]].copy()
    later["time"] += pd.Timedelta(minutes=1)
    result = inspect_fills(ledger(), pd.concat([bars, extras, wrong_ticker, later]))
    assert result.iloc[0].reason == "missing bar"
    assert result.iloc[0].status == "skipped"
    assert result[["factor", "delay_price", "delay_net", "delta"]].isna().all().all()


def test_distinct_slots_and_order_independent_matching():
    bars = intraday()
    result = inspect_fills(ledger(), bars.sample(frac=1, random_state=3))
    assert result.iloc[0].status == "ok"
    duplicate = pd.concat([bars, bars.iloc[[2]]], ignore_index=True)
    assert inspect_fills(ledger(), duplicate).iloc[0].reason == "duplicate bar"


@pytest.mark.parametrize(
    "field,value",
    [
        ("volume", 0),
        ("volume", -1),
        ("volume", np.nan),
        ("open", np.inf),
        ("close", 104),
        ("low", 101),
        ("high", 97),
        ("low", 0),
    ],
)
def test_invalid_required_bar_is_skipped(field, value):
    bars = intraday()
    bars.loc[2, field] = value
    result = inspect_fills(ledger(), bars).iloc[0]
    assert result.reason == "invalid bar" and pd.isna(result.delay_net)


@pytest.mark.parametrize(
    "opening,accepted", [(98.0, True), (102.0, True), (97.99, False), (102.01, False)]
)
def test_opening_mismatch_boundary(opening, accepted):
    bars = intraday()
    bars.loc[0, ["open", "low", "high"]] = [opening, 97.0, 103.0]
    row = inspect_fills(ledger(), bars).iloc[0]
    assert row.factor == pytest.approx(100 / opening)
    assert (row.status == "ok") == accepted
    if not accepted:
        assert row.reason == "opening price mismatch" and pd.isna(row.delta)


def test_aware_timestamps_are_converted_to_dhaka_wall_time():
    bars = intraday()
    bars["time"] = bars.time.dt.tz_localize("Asia/Dhaka").dt.tz_convert("UTC")
    assert inspect_fills(ledger(), bars).iloc[0].status == "ok"


def test_multiple_trades_preserve_order_and_duplicate_index():
    trades = pd.concat([ledger(ticker="BBB"), ledger(), ledger(entry="2024-01-03")])
    result = inspect_fills(trades, intraday())
    assert result.index.tolist() == [0, 0, 0]
    assert result.status.tolist() == ["skipped", "ok", "skipped"]
    assert result.reason.iloc[0] == result.reason.iloc[2] == "missing bar"
    assert pd.isna(result.reason.iloc[1])


@pytest.mark.parametrize(
    "changes",
    [
        {"entry": "bad"},
        {"price": 0},
        {"exit_price": np.inf},
        {"net": np.nan},
    ],
)
def test_invalid_trade_is_retained(changes):
    row = inspect_fills(ledger(**changes), intraday()).iloc[0]
    assert row.reason == "invalid trade" and pd.isna(row.delay_price)


def test_empty_inputs_and_reserved_names():
    trades = ledger().iloc[:0]
    result = inspect_fills(trades, intraday().iloc[:0])
    assert result.empty and list(result.columns) == list(trades.columns) + [
        "status",
        "reason",
        "factor",
        "delay_price",
        "delay_net",
        "delta",
    ]
    with pytest.raises(ValueError, match="reserved"):
        inspect_fills(ledger(status="existing"), intraday())
    with pytest.raises(ValueError, match="required"):
        inspect_fills(ledger(), intraday().drop(columns="time"))
