"""Tests for first-hour intraday entry rules (10:00–11:00 Dhaka 5m bars)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from dse_ai_trading.research.edge.intraday4 import OUTPUT_COLUMNS, entries


def _session_bars(
    ticker: str = "DSE",
    day: str = "2026-12-27",
    *,
    opens: list[float] | np.ndarray | None = None,
    highs: list[float] | np.ndarray | None = None,
    lows: list[float] | np.ndarray | None = None,
    closes: list[float] | np.ndarray | None = None,
    volumes: list[float] | np.ndarray | float = 10_000.0,
    iso_t: bool = True,
) -> pd.DataFrame:
    n = 13
    sep = "T" if iso_t else " "
    times = [f"{day}{sep}{m // 60:02d}:{m % 60:02d}:00" for m in range(600, 665, 5)]
    c = np.full(n, 100.0) if closes is None else np.asarray(closes, dtype=float)
    o = c.copy() if opens is None else np.asarray(opens, dtype=float)
    h = np.maximum(o, c) + 0.2 if highs is None else np.asarray(highs, dtype=float)
    low = np.minimum(o, c) - 0.2 if lows is None else np.asarray(lows, dtype=float)
    v = (
        np.full(n, float(volumes))
        if np.isscalar(volumes)
        else np.asarray(volumes, dtype=float)
    )
    return pd.DataFrame(
        {
            "ticker": ticker,
            "time": times,
            "open": o,
            "high": h,
            "low": low,
            "close": c,
            "volume": v,
        }
    )


def test_opening_pullback_recovery_reclaim_synthetic_and_exact_timing():
    # Craft one clean session where all four rules trigger at distinct, hand-verified bars:
    # i=0  10:00: O=100.0, H=102.0, L=99.8, C=101.5, V=10000 -> TP=101.10, VWAP=101.10 (C > VWAP), ORH=102.0
    # i=1  10:05: O=101.5, H=102.5, L=101.2, C=102.0, V=10000 -> ORH=102.5, C > VWAP
    # i=2  10:10: O=102.0, H=103.0, L=101.8, C=102.5, V=10000 -> ORH=103.0 (opening 3 bars high = 103.0!)
    # i=3  10:15: O=102.4, H=102.6, L=101.0, C=101.2, V=20000 ->
    #     - Red bar (101.2 < 102.4) & <= 103.0 * 0.995 (=102.485): FIRST qualifying red pullback bar!
    #     - After opening 3 bars, close 101.2 < ORH 103.0: FIRST close below ORH!
    #     - Running VWAP ~ 101.66 -> close 101.2 < VWAP: FIRST close below VWAP!
    # i=4  10:20: O=101.3, H=102.2, L=101.0, C=102.1, V=10000 ->
    #     - Running VWAP ~ 101.68 -> close 102.1 > VWAP: RECLAIM triggers at 10:20 -> enter at 10:25 open!
    #     - Close 102.1 <= H[3]=102.6 so NOT pullback trigger yet; close 102.1 < ORH 103.0 so NOT recovery yet.
    # i=5  10:25: O=102.15 (RECLAIM ENTRY!), H=102.8, L=102.0, C=102.7, V=10000 ->
    #     - Bullish (102.7 > 102.15) & close 102.7 > H[4]=102.2: PULLBACK triggers at 10:25 -> enter at 10:30 open!
    #     - Close 102.7 < ORH 103.0 so NOT recovery yet.
    # i=6  10:30: O=102.85 (PULLBACK ENTRY!), H=102.95, L=102.5, C=102.9, V=10000 -> still < ORH 103.0
    # i=7  10:35: O=102.9, H=103.6, L=102.8, C=103.4, V=10000 ->
    #     - Close 103.4 > ORH 103.0: RECOVERY triggers at 10:35 -> enter at 10:40 open!
    # i=8  10:40: O=103.55 (RECOVERY ENTRY!), ...
    o = [
        100.0,
        101.5,
        102.0,
        102.4,
        101.3,
        102.15,
        102.85,
        102.9,
        103.55,
        103.6,
        103.7,
        103.8,
        103.9,
    ]
    h = [
        102.0,
        102.5,
        103.0,
        102.6,
        102.2,
        102.8,
        102.95,
        103.6,
        104.0,
        104.1,
        104.2,
        104.3,
        104.4,
    ]
    low = [
        99.8,
        101.2,
        101.8,
        101.0,
        101.0,
        102.0,
        102.5,
        102.8,
        103.4,
        103.5,
        103.6,
        103.7,
        103.8,
    ]
    c = [
        101.5,
        102.0,
        102.5,
        101.2,
        102.1,
        102.7,
        102.9,
        103.4,
        103.6,
        103.7,
        103.8,
        103.9,
        104.0,
    ]
    v = [
        10000,
        10000,
        10000,
        20000,
        10000,
        10000,
        10000,
        10000,
        10000,
        10000,
        10000,
        10000,
        10000,
    ]

    bars = _session_bars(
        "ALPHA",
        "2026-12-27",
        opens=o,
        highs=h,
        lows=low,
        closes=c,
        volumes=np.asarray(v),
    )
    # Also append afternoon bars (11:05, 11:10) to verify they are ignored and do not invalidate the session
    afternoon = pd.DataFrame(
        {
            "ticker": ["ALPHA", "ALPHA"],
            "time": ["2026-12-27T11:05:00", "2026-12-27T11:10:00"],
            "open": [104.0, 104.2],
            "high": [104.5, 104.6],
            "low": [103.9, 104.0],
            "close": [104.2, 104.5],
            "volume": [10000.0, 10000.0],
        }
    )
    full_bars = pd.concat([bars, afternoon], ignore_index=True)
    # Shuffle rows to verify order independence and immutability
    shuffled = full_bars.sample(frac=1.0, random_state=7).reset_index(drop=True)
    shuffled_copy = shuffled.copy(deep=True)

    out = entries(shuffled)
    pd.testing.assert_frame_equal(shuffled, shuffled_copy)

    assert tuple(out.columns) == OUTPUT_COLUMNS
    assert len(out) == 1
    row = out.iloc[0]

    assert row["ticker"] == "ALPHA"
    assert row["date"] == "2026-12-27"
    assert bool(row["valid"]) is True
    assert row["reason"] == ""

    assert row["opening"] == pytest.approx(100.0)
    assert row["opening_time"] == "10:00"
    assert row["reclaim"] == pytest.approx(102.15)
    assert row["reclaim_time"] == "10:25"
    assert row["pullback"] == pytest.approx(102.85)
    assert row["pullback_time"] == "10:30"
    assert row["recovery"] == pytest.approx(103.55)
    assert row["recovery_time"] == "10:40"


def test_pullback_threshold_exact_half_percent_and_timing_cutoff():
    # Case 1: Red close at 0.4% below preceding high does NOT qualify; later red at exact 0.5% DOES qualify.
    # Preceding high = 100.0 => 0.5% below = 99.50 exact.
    o = [
        99.8,
        99.9,
        99.7,
        99.8,
        99.7,
        99.6,
        99.8,
        100.1,
        100.2,
        100.3,
        100.4,
        100.5,
        100.6,
    ]
    h = [
        100.0,
        99.9,
        99.85,
        99.9,
        99.75,
        99.9,
        100.2,
        100.3,
        100.4,
        100.5,
        100.6,
        100.7,
        100.8,
    ]
    low = [
        99.5,
        99.55,
        99.6,
        99.4,
        99.45,
        99.5,
        99.7,
        100.0,
        100.1,
        100.2,
        100.3,
        100.4,
        100.5,
    ]
    # i=1: red close=99.60 (0.4% below 100.0 -> NOT qualifying!)
    # i=2: bullish close=99.85? No, keep <=99.85; wait make i=2 bullish above h[1]=99.9 -> c=99.95, h=99.95
    # i=3: red close=99.50 (EXACT 0.5% below 100.0 -> QUALIFIES!)
    # i=4: red bar (not bullish)
    # i=5: bullish close=99.80 > h[4]=99.75 -> triggers at 10:25 -> enters at 10:30 open (o[6]=99.80)!
    h[2], c = (
        99.95,
        [
            99.9,
            99.60,
            99.95,
            99.50,
            99.55,
            99.80,
            100.1,
            100.2,
            100.3,
            100.4,
            100.5,
            100.6,
            100.7,
        ],
    )
    b1 = _session_bars("PB_EXACT", "2026-12-27", opens=o, highs=h, lows=low, closes=c)

    # Case 2: Trigger on bar 11 (10:55) enters at bar 12 (11:00) open!
    o2 = [100.0] * 13
    h2 = [100.2] * 13
    l2 = [99.8] * 13
    c2 = [100.1] * 13
    # Bar 10 (10:50): qualifying red close 99.0 <= 100.2 * 0.995
    o2[10], h2[10], l2[10], c2[10] = 99.9, 99.95, 98.9, 99.0
    # Bar 11 (10:55): bullish close 100.0 > h2[10]=99.95 -> enters at bar 12 (11:00) open = 101.25!
    o2[11], h2[11], l2[11], c2[11] = 99.2, 100.1, 99.1, 100.0
    o2[12], h2[12], l2[12], c2[12] = 101.25, 101.5, 101.0, 101.3
    b2 = _session_bars(
        "PB_AT_1100", "2026-12-27", opens=o2, highs=h2, lows=l2, closes=c2
    )

    # Case 3: Trigger ONLY on bar 12 (11:00) -> no next bar by 11:00 -> NaN!
    o3, h3, l3, c3 = [100.0] * 13, [100.2] * 13, [99.8] * 13, [100.1] * 13
    o3[11], h3[11], l3[11], c3[11] = 99.9, 99.95, 98.9, 99.0  # red at 10:55
    o3[12], h3[12], l3[12], c3[12] = (
        99.2,
        100.1,
        99.1,
        100.0,
    )  # bullish at 11:00 (too late!)
    b3 = _session_bars("PB_LATE", "2026-12-27", opens=o3, highs=h3, lows=l3, closes=c3)

    out = entries(pd.concat([b1, b2, b3], ignore_index=True)).set_index("ticker")

    assert out.loc["PB_EXACT", "pullback"] == pytest.approx(99.8)
    assert out.loc["PB_EXACT", "pullback_time"] == "10:30"

    assert out.loc["PB_AT_1100", "pullback"] == pytest.approx(101.25)
    assert out.loc["PB_AT_1100", "pullback_time"] == "11:00"

    assert out.isna().at["PB_LATE", "pullback"]
    assert out.isna().at["PB_LATE", "pullback_time"]


def test_recovery_requires_close_below_opening_range_high_first_and_late_cutoff():
    # Case 1: Breaks straight above ORH at 10:15 without ever closing below ORH => recovery MUST be NaN!
    o1 = [
        100.0,
        100.2,
        100.4,
        100.7,
        101.0,
        101.2,
        101.4,
        101.6,
        101.8,
        102.0,
        102.2,
        102.4,
        102.6,
    ]
    h1 = [
        100.3,
        100.5,
        100.6,
        101.1,
        101.3,
        101.5,
        101.7,
        101.9,
        102.1,
        102.3,
        102.5,
        102.7,
        102.9,
    ]
    l1 = [
        99.9,
        100.1,
        100.3,
        100.6,
        100.9,
        101.1,
        101.3,
        101.5,
        101.7,
        101.9,
        102.1,
        102.3,
        102.5,
    ]
    c1 = [
        100.2,
        100.4,
        100.5,
        101.0,
        101.2,
        101.4,
        101.6,
        101.8,
        102.0,
        102.2,
        102.4,
        102.6,
        102.8,
    ]
    b1 = _session_bars("NO_DIP", "2026-12-27", opens=o1, highs=h1, lows=l1, closes=c1)

    # Case 2: Closes below ORH at bar 3 (10:15), equal to ORH at bar 4 (strict > required),
    # then strictly above ORH at bar 11 (10:55) -> enters at bar 12 (11:00) open = 101.75!
    o2 = [100.0] * 13
    h2 = [100.5, 101.0, 100.8] + [101.0] * 10  # ORH = 101.0
    l2 = [99.5] * 13
    c2 = [
        100.2,
        100.8,
        100.6,
        100.5,
        101.0,
        100.7,
        100.6,
        100.7,
        100.8,
        100.9,
        100.95,
        101.2,
        101.8,
    ]
    h2[11] = 101.3
    o2[12], h2[12], l2[12], c2[12] = 101.75, 102.0, 101.5, 101.9
    b2 = _session_bars(
        "REC_AT_1100", "2026-12-27", opens=o2, highs=h2, lows=l2, closes=c2
    )

    # Case 3: Breaks above ORH only at bar 12 (11:00) -> too late -> NaN!
    c3 = list(c2)
    c3[11] = 100.9
    b3 = _session_bars("REC_LATE", "2026-12-27", opens=o2, highs=h2, lows=l2, closes=c3)

    out = entries(pd.concat([b1, b2, b3], ignore_index=True)).set_index("ticker")

    assert out.isna().at["NO_DIP", "recovery"]
    assert out.isna().at["NO_DIP", "recovery_time"]
    assert out.loc["REC_AT_1100", "recovery"] == pytest.approx(101.75)
    assert out.loc["REC_AT_1100", "recovery_time"] == "11:00"
    assert out.isna().at["REC_LATE", "recovery"]
    assert out.isna().at["REC_LATE", "recovery_time"]


def test_vwap_reclaim_earliest_bar0_below_and_never_below():
    # Case 1: Bar 0 (10:00) closes BELOW its own typical price (H=104, L=100, C=100.5 -> TP=101.5 > 100.5),
    # bar 1 (10:05) closes ABOVE running VWAP -> triggers at 10:05 -> enters at bar 2 (10:10) open!
    o1 = [103.0, 100.5, 102.75] + [102.8] * 10
    h1 = [104.0, 103.5, 103.5] + [103.5] * 10
    l1 = [100.0, 100.4, 102.5] + [102.5] * 10
    c1 = [100.5, 103.2, 103.0] + [103.0] * 10
    b1 = _session_bars(
        "EARLY_VWAP", "2026-12-27", opens=o1, highs=h1, lows=l1, closes=c1
    )

    # Case 2: Always closes above running VWAP (every bar closes at its high with rising closes) => NaN!
    c2 = np.linspace(100.0, 112.0, 13)
    o2 = c2 - 0.5
    h2 = c2.copy()
    l2 = c2 - 0.8
    b2 = _session_bars(
        "ALWAYS_ABOVE", "2026-12-27", opens=o2, highs=h2, lows=l2, closes=c2
    )

    # Case 3: Volume-weighted running VWAP check (huge volume at 10:00 anchors VWAP near 105.0,
    # small volume bars at 10:05..10:15 dip to 101, then bar 5 at 10:25 closes 105.5 > VWAP -> enters 10:30)
    o3 = [105.0, 104.0, 102.0, 101.0, 102.5, 104.0, 105.65] + [105.7] * 6
    h3 = [105.5, 104.2, 102.5, 102.0, 104.2, 106.0, 106.0] + [106.0] * 6
    l3 = [104.5, 101.8, 100.8, 100.8, 102.0, 103.8, 105.4] + [105.4] * 6
    c3 = [105.0, 102.0, 101.0, 101.5, 104.0, 105.5, 105.8] + [105.8] * 6
    v3 = [1_000_000.0, 1_000.0, 1_000.0, 1_000.0, 1_000.0, 1_000.0] + [1_000.0] * 7
    b3 = _session_bars(
        "HEAVY_OPEN", "2026-12-27", opens=o3, highs=h3, lows=l3, closes=c3, volumes=v3
    )

    out = entries(pd.concat([b1, b2, b3], ignore_index=True)).set_index("ticker")

    assert out.loc["EARLY_VWAP", "reclaim"] == pytest.approx(102.75)
    assert out.loc["EARLY_VWAP", "reclaim_time"] == "10:10"

    assert out.isna().at["ALWAYS_ABOVE", "reclaim"]
    assert out.isna().at["ALWAYS_ABOVE", "reclaim_time"]

    # Bar 4 closes at 104.0 (below VWAP ~104.99); bar 5 (10:25) closes 105.5 > VWAP -> enters at 10:30 open 105.65
    assert out.loc["HEAVY_OPEN", "reclaim"] == pytest.approx(105.65)
    assert out.loc["HEAVY_OPEN", "reclaim_time"] == "10:30"


def test_invalid_sessions_skipped_with_reasons_and_edge_cases():
    # 1. Missing bar (drop 10:30)
    missing_bar = (
        _session_bars("MISS_BAR", "2026-12-27").drop(index=[6]).reset_index(drop=True)
    )

    # 2. Duplicate timestamp (duplicate 10:15)
    dup_bar = _session_bars("DUP_BAR", "2026-12-27")
    dup_bar = pd.concat([dup_bar, dup_bar.iloc[[3]]], ignore_index=True)

    # 3. Irregular grid (10:03 instead of 10:05)
    irreg_bar = _session_bars("IRREG", "2026-12-27")
    irreg_bar.loc[1, "time"] = "2026-12-27T10:03:00"

    # 4. Zero volume on one bar (10:50)
    zero_vol = _session_bars("ZERO_VOL", "2026-12-27")
    zero_vol.loc[10, "volume"] = 0.0

    # 5. Invalid OHLC (high < close on one bar)
    bad_ohlc = _session_bars("BAD_OHLC", "2026-12-27")
    bad_ohlc.loc[4, "high"] = bad_ohlc["close"].to_numpy(dtype=float)[4] - 0.5

    # 6. Afternoon-only session (no bars in 10:00..11:00)
    afternoon_only = pd.DataFrame(
        {
            "ticker": ["NO_MORN"],
            "time": ["2026-12-27T12:00:00"],
            "open": [100.0],
            "high": [101.0],
            "low": [99.0],
            "close": [100.5],
            "volume": [1000.0],
        }
    )

    # 7. Valid session alongside invalid sessions on another date
    good = _session_bars("GOOD", "2026-12-28", iso_t=False)

    all_bars = pd.concat(
        [missing_bar, dup_bar, irreg_bar, zero_vol, bad_ohlc, afternoon_only, good],
        ignore_index=True,
    )
    out = entries(all_bars).set_index("ticker")

    assert len(out) == 7
    assert bool(out.loc["GOOD", "valid"]) is True
    assert out.loc["GOOD", "date"] == "2026-12-28"
    assert out.loc["GOOD", "reason"] == ""
    assert out.loc["GOOD", "opening"] == pytest.approx(100.0)
    assert out.loc["GOOD", "opening_time"] == "10:00"

    expected_reasons = {
        "MISS_BAR": "missing_bars",
        "DUP_BAR": "duplicate_bars",
        "IRREG": "irregular_grid",
        "ZERO_VOL": "non_positive_volume",
        "BAD_OHLC": "invalid_ohlc",
        "NO_MORN": "missing_bars",
    }
    for sym, exp_reason in expected_reasons.items():
        row = out.loc[sym].to_dict()
        assert bool(row["valid"]) is False
        assert row["reason"] == exp_reason
        for pcol in ("opening", "pullback", "recovery", "reclaim"):
            assert np.isnan(row[pcol])
        for tcol in ("opening_time", "pullback_time", "recovery_time", "reclaim_time"):
            assert pd.isna(row[tcol])

    # Empty input returns empty schema with exact columns and dtypes
    empty_out = entries(good.iloc[:0])
    assert empty_out.empty
    assert tuple(empty_out.columns) == OUTPUT_COLUMNS
    assert empty_out["valid"].dtype == np.dtype(bool)

    # Validation errors: missing columns & timezone-aware timestamps
    with pytest.raises(ValueError, match="missing required columns"):
        entries(good.drop(columns=["volume"]))
    tz_bars = good.copy()
    tz_bars["time"] = [t + "+06:00" for t in tz_bars["time"]]
    with pytest.raises(ValueError, match="naive"):
        entries(tz_bars)
