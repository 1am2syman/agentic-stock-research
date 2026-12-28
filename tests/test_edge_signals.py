"""Tests for causal, vectorized DSE technical signals."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from dse_ai_trading.research.edge.signals import (
    OUTPUT_COLUMNS,
    SIGNAL_COLUMNS,
    signals,
)


def _make_index(
    closes: np.ndarray | list[float],
    start: str = "2025-01-01",
    dates: pd.DatetimeIndex | None = None,
) -> pd.DataFrame:
    c = np.asarray(closes, dtype=float)
    idx = dates if dates is not None else pd.date_range(start, periods=len(c), freq="B")
    return pd.DataFrame(
        {
            "open": c * 0.998,
            "high": c * 1.005,
            "low": c * 0.995,
            "close": c,
            "volume": np.full(len(c), 1_000_000.0),
        },
        index=idx,
    )


def _make_ticker_bars(
    ticker: str,
    dates: pd.DatetimeIndex,
    close: np.ndarray | list[float],
    *,
    open_: np.ndarray | list[float] | None = None,
    high: np.ndarray | list[float] | None = None,
    low: np.ndarray | list[float] | None = None,
    volume: np.ndarray | list[float] | float = 50_000.0,
) -> pd.DataFrame:
    c = np.asarray(close, dtype=float)
    n = len(c)
    o = np.asarray(open_, dtype=float) if open_ is not None else c * 0.995
    h = np.asarray(high, dtype=float) if high is not None else np.maximum(o, c) * 1.012
    low_price = (
        np.asarray(low, dtype=float) if low is not None else np.minimum(o, c) * 0.988
    )
    v = (
        np.full(n, float(volume))
        if np.isscalar(volume)
        else np.asarray(volume, dtype=float)
    )
    return pd.DataFrame(
        {
            "date": dates,
            "ticker": ticker,
            "open": o,
            "high": h,
            "low": low_price,
            "close": c,
            "volume": v,
        }
    )


def _oscillating_series(
    n: int,
    center: float = 100.0,
    amp: float = 6.0,
    period: float = 16.0,
    drift: float = 0.0,
) -> np.ndarray:
    t = np.arange(n, dtype=float)
    return center + drift * t + amp * np.sin(2.0 * np.pi * t / period)


def test_schema_dtypes_order_dedup_and_immutability():
    dates = pd.date_range("2025-01-01", periods=140, freq="B")
    idx = _make_index(5000.0 + np.arange(140) * 3.0, dates=dates)
    a = _make_ticker_bars("ALPHA", dates, _oscillating_series(140, 100.0, 5.0))
    b = _make_ticker_bars("BETA", dates, _oscillating_series(140, 80.0, 4.0))

    # Add a duplicate (ticker, date) row with updated close and scramble row order
    dup = a.iloc[[-1]].copy()
    dup["close"] = dup["close"] + 1.0
    dup["high"] = np.maximum(dup["high"], dup["close"])
    # Keep duplicate row's "last" test deterministic on unscrambled copy
    bars_with_dup = pd.concat([b, a, dup], ignore_index=True)

    bars_copy = bars_with_dup.copy(deep=True)
    idx_copy = idx.copy(deep=True)
    sectors = {"ALPHA": "Bank", "BETA": "Pharma"}

    out = signals(bars_with_dup, idx, sectors)

    # Inputs untouched
    pd.testing.assert_frame_equal(bars_with_dup, bars_copy)
    pd.testing.assert_frame_equal(idx, idx_copy)

    # Exact columns and row count (deduplicated to 1 row per observed ticker/date)
    assert tuple(out.columns) == OUTPUT_COLUMNS
    assert len(out) == 2 * len(dates)
    assert not out.duplicated(subset=["date", "ticker"]).any()

    # Exact dtypes and no inf / invalid regime
    for col in ("leading", "eligible", *SIGNAL_COLUMNS):
        assert out[col].dtype == np.dtype(bool)
        assert not out[col].isna().any()
    for col in ("rvol", "atr", "support", "resistance", "value"):
        assert out[col].dtype == np.dtype("float64")
        assert not np.isinf(out[col].dropna()).any()
    assert set(out["regime"].unique()).issubset({"rising", "falling", "mixed"})

    # Shuffled clean input produces identical output
    clean_bars = pd.concat([a, b], ignore_index=True)
    out_sorted = signals(clean_bars, idx, sectors)
    out_shuffled = signals(clean_bars.sample(frac=1.0, random_state=42), idx, sectors)
    pd.testing.assert_frame_equal(out_sorted, out_shuffled)


def test_core_indicator_formulas_prior20_and_median_value():
    dates = pd.date_range("2025-01-01", periods=30, freq="B")
    idx = _make_index(np.full(30, 5000.0), dates=dates)
    closes = np.linspace(100.0, 129.0, 30)
    highs = closes + 2.0
    lows = closes - 2.0
    vols = np.arange(1, 31, dtype=float) * 10_000.0
    bars = _make_ticker_bars(
        "TEST", dates, closes, open_=closes - 0.5, high=highs, low=lows, volume=vols
    )

    out = signals(bars, idx, {"TEST": "Bank"})

    # Prior 20 support/resistance/rvol are NaN for bars 0..19, exact on bar 20
    assert out["support"].iloc[:20].isna().all()
    assert out["resistance"].iloc[:20].isna().all()
    assert out["rvol"].iloc[:20].isna().all()
    assert out["value"].iloc[:19].isna().all()
    assert out["atr"].iloc[:14].isna().all()

    row20 = out.iloc[20]
    assert row20["support"] == pytest.approx(lows[:20].min())
    assert row20["resistance"] == pytest.approx(highs[:20].max())
    assert row20["rvol"] == pytest.approx(vols[20] / vols[:20].mean())
    assert row20["value"] == pytest.approx(np.median(closes[1:21] * vols[1:21]))
    # Steady +1 close step with +-2 high/low => TR is constant 4.0 from bar 1 onward
    assert row20["atr"] == pytest.approx(4.0)


def test_regime_rising_falling_mixed_and_backward_alignment():
    dates = pd.date_range("2025-01-01", periods=130, freq="B")
    ticker_bars = _make_ticker_bars("T1", dates, _oscillating_series(130, 100.0, 5.0))

    rising_idx = _make_index(5000.0 + np.arange(130) * 8.0, dates=dates)
    falling_idx = _make_index(6000.0 - np.arange(130) * 8.0, dates=dates)
    flat_idx = _make_index(5500.0 + 30.0 * np.sin(np.arange(130) * 0.5), dates=dates)

    out_rise = signals(ticker_bars, rising_idx, {"T1": "Bank"})
    out_fall = signals(ticker_bars, falling_idx, {"T1": "Bank"})
    out_flat = signals(ticker_bars, flat_idx, {"T1": "Bank"})

    assert (out_rise["regime"].iloc[:54] == "mixed").all()
    assert (out_rise["regime"].iloc[60:] == "rising").all()
    assert (out_fall["regime"].iloc[60:] == "falling").all()
    assert (out_flat["regime"].iloc[60:] == "mixed").all()

    # Index missing some bar dates uses backward-only alignment; empty index yields mixed
    sparse_idx = rising_idx.iloc[::2]
    out_sparse = signals(ticker_bars, sparse_idx, {"T1": "Bank"})
    assert out_sparse["regime"].iloc[-1] == "rising"

    empty_idx = rising_idx.iloc[:0]
    out_empty_idx = signals(ticker_bars, empty_idx, {"T1": "Bank"})
    assert (out_empty_idx["regime"] == "mixed").all()
    assert (~out_empty_idx["leading"]).all()


def test_eligibility_bar_count_liquidity_and_floor_hygiene():
    dates = pd.date_range("2025-01-01", periods=135, freq="B")
    idx = _make_index(5000.0 + np.arange(135) * 4.0, dates=dates)

    # 1. Healthy liquid active stock
    healthy = _make_ticker_bars(
        "HEALTHY", dates, _oscillating_series(135, 100.0, 6.0), volume=50_000.0
    )

    # 2. Illiquid stock (median turnover = 100 * 1,000 = 100k < 1M BDT)
    illiquid = _make_ticker_bars(
        "ILLIQUID", dates, _oscillating_series(135, 100.0, 6.0), volume=1_000.0
    )

    # 3. Floor-price pinned stock (completely flat OHLC even with huge volume)
    flat_c = np.full(135, 50.0)
    floor_pinned = _make_ticker_bars(
        "FLOOR", dates, flat_c, open_=flat_c, high=flat_c, low=flat_c, volume=200_000.0
    )

    # 4. Tick-pinned stock (0.1% oscillation, below floor hygiene range threshold)
    tick_c = 100.0 + 0.05 * np.sin(np.arange(135))
    tick_pinned = _make_ticker_bars(
        "TICKPIN",
        dates,
        tick_c,
        open_=tick_c,
        high=tick_c + 0.05,
        low=tick_c - 0.05,
        volume=100_000.0,
    )

    # 5. Sparse-trading block stock (mostly 0 volume with occasional spike)
    sparse_v = np.zeros(135)
    sparse_v[::5] = 500_000.0
    sparse = _make_ticker_bars(
        "SPARSE", dates, _oscillating_series(135, 100.0, 6.0), volume=sparse_v
    )

    bars = pd.concat(
        [healthy, illiquid, floor_pinned, tick_pinned, sparse], ignore_index=True
    )
    out = signals(bars, idx, {})

    h_out = out[out["ticker"] == "HEALTHY"].reset_index(drop=True)
    assert (~h_out["eligible"].iloc[:119]).all()  # bars 1..119 ineligible
    assert h_out["eligible"].iloc[119:].all()  # bar 120+ eligible

    for bad_ticker in ("ILLIQUID", "FLOOR", "TICKPIN", "SPARSE"):
        sub = out[out["ticker"] == bad_ticker]
        assert (~sub["eligible"]).all(), f"{bad_ticker} must not be eligible"
        for sig in SIGNAL_COLUMNS:
            assert (~sub[sig]).all(), f"{bad_ticker} must not fire {sig}"

    floor_out = out[out["ticker"] == "FLOOR"]
    assert (floor_out["atr"].iloc[14:] == 0.0).all()


def test_sector_leadership_leave_one_out_peer_exclusion_and_min_peers():
    dates = pd.date_range("2025-01-01", periods=60, freq="B")
    # Flat DSEX (0% 20-day return)
    idx = _make_index(np.full(60, 5000.0), dates=dates)

    # Sector "Tech" has 4 active tickers:
    # A surges +50% over last 20 bars, while B, C, D each decline -5%.
    # Leave-one-out for A => peers {B, C, D} average -5% < 0% => leading=False!
    # Leave-one-out for B => peers {A, C, D} average (+50 - 5 - 5)/3 = +13.3% > 0% => leading=True!
    def ramp(start_val: float, end_val: float) -> np.ndarray:
        base = _oscillating_series(40, start_val, 2.0)
        tail = np.linspace(start_val, end_val, 20)
        return np.concatenate([base, tail])

    a = _make_ticker_bars("A", dates, ramp(100.0, 150.0), volume=50_000.0)
    b = _make_ticker_bars("B", dates, ramp(100.0, 95.0), volume=50_000.0)
    c = _make_ticker_bars("C", dates, ramp(100.0, 95.0), volume=50_000.0)
    d = _make_ticker_bars("D", dates, ramp(100.0, 95.0), volume=50_000.0)

    # Sector "Small" has ONLY 3 active tickers (all +20%), so leave-one-out has 2 peers (< 3) => leading=False!
    s1 = _make_ticker_bars("S1", dates, ramp(100.0, 120.0), volume=50_000.0)
    s2 = _make_ticker_bars("S2", dates, ramp(100.0, 120.0), volume=50_000.0)
    s3 = _make_ticker_bars("S3", dates, ramp(100.0, 120.0), volume=50_000.0)

    # Sector "FrozenMix" has 3 active tickers (+20%) + 2 floor-frozen tickers (inactive => excluded!)
    # Each active ticker still has only 2 active peers => leading=False!
    m1 = _make_ticker_bars("M1", dates, ramp(100.0, 120.0), volume=50_000.0)
    m2 = _make_ticker_bars("M2", dates, ramp(100.0, 120.0), volume=50_000.0)
    m3 = _make_ticker_bars("M3", dates, ramp(100.0, 120.0), volume=50_000.0)
    flat = np.full(60, 50.0)
    mf1 = _make_ticker_bars(
        "MF1", dates, flat, open_=flat, high=flat, low=flat, volume=100_000.0
    )
    mf2 = _make_ticker_bars(
        "MF2", dates, flat, open_=flat, high=flat, low=flat, volume=100_000.0
    )

    # Unmapped tickers (even 5 of them all +20%) must never form a leading "Unknown" sector
    unmapped = [
        _make_ticker_bars(f"U{i}", dates, ramp(100.0, 120.0), volume=50_000.0)
        for i in range(5)
    ]

    bars = pd.concat(
        [a, b, c, d, s1, s2, s3, m1, m2, m3, mf1, mf2, *unmapped], ignore_index=True
    )
    sectors = {
        "A": "Tech",
        "B": "Tech",
        "C": "Tech",
        "D": "Tech",
        "S1": "Small",
        "S2": "Small",
        "S3": "Small",
        "M1": "FrozenMix",
        "M2": "FrozenMix",
        "M3": "FrozenMix",
        "MF1": "FrozenMix",
        "MF2": "FrozenMix",
        "U0": "",
    }

    out = signals(bars, idx, sectors)
    last = out[out["date"] == dates[-1]].set_index("ticker")

    assert bool(last.loc["A", "leading"]) is False
    assert bool(last.loc["B", "leading"]) is True
    assert bool(last.loc["C", "leading"]) is True
    assert bool(last.loc["D", "leading"]) is True

    for t in ("S1", "S2", "S3"):
        assert bool(last.loc[t, "leading"]) is False

    # M1/M2/M3 each only have 2 other active peers (MF1/MF2 are frozen and excluded) => leading=False
    for t in ("M1", "M2", "M3"):
        assert bool(last.loc[t, "leading"]) is False
    # MF1/MF2 are inactive themselves, so all 3 active peers (M1/M2/M3) count leave-one-out => leading=True,
    # while MF1/MF2 remain ineligible and never emit signals.
    for t in ("MF1", "MF2"):
        assert bool(last.loc[t, "leading"]) is True
        assert bool(last.loc[t, "eligible"]) is False
        assert bool(last.loc[t, "rotation"]) is False

    for i in range(5):
        assert last.loc[f"U{i}", "sector"] == "Unknown"
        assert bool(last.loc[f"U{i}", "leading"]) is False


def test_signal_accumulation_compression_under_resistance():
    n = 135
    dates = pd.date_range("2025-01-01", periods=n, freq="B")
    idx = _make_index(5000.0 + np.arange(n) * 2.0, dates=dates)

    # 130 bars oscillating cleanly between ~92 and ~105
    c = _oscillating_series(n, center=98.5, amp=5.5, period=18.0)
    o = c - 0.5
    h = c + 1.8
    low_price = c - 1.8
    v = np.full(n, 50_000.0)

    # Ensure prior 20-bar resistance is ~106 and support is ~91, then coil tightly under resistance on last 5 bars
    h[n - 15] = 106.0
    low_price[n - 12] = 91.0
    for i in range(n - 5, n):
        o[i] = 103.5
        c[i] = 104.2
        h[i] = 104.8
        low_price[i] = 103.1
        v[i] = 42_000.0

    bars = _make_ticker_bars("COIL", dates, c, open_=o, high=h, low=low_price, volume=v)
    out = signals(bars, idx, {"COIL": "Pharma"})
    last = out.iloc[-1]

    assert bool(last["eligible"]) is True
    assert bool(last["accumulation"]) is True
    assert bool(last["range_bounce"]) is False
    assert bool(last["expansion"]) is False
    assert bool(last["reclaim"]) is False
    assert bool(last["continuation"]) is False

    # Negative check: volume surge breaks quiet accumulation rule
    v_loud = v.copy()
    v_loud[-1] = 120_000.0
    out_loud = signals(
        _make_ticker_bars(
            "COIL", dates, c, open_=o, high=h, low=low_price, volume=v_loud
        ),
        idx,
        {},
    )
    assert bool(out_loud.iloc[-1]["accumulation"]) is False


def test_signal_range_bounce_at_held_support():
    n = 135
    dates = pd.date_range("2025-01-01", periods=n, freq="B")
    idx = _make_index(np.full(n, 5200.0), dates=dates)

    # Sideways 90..110 channel
    c = _oscillating_series(n, center=100.0, amp=8.0, period=20.0)
    o = c - 0.3
    h = c + 1.5
    low_price = c - 1.5
    v = np.full(n, 50_000.0)

    # Establish clean prior 20-bar support at 90.0 and resistance at 110.0
    h[n - 10] = 110.0
    low_price[n - 15] = 90.0
    # Yesterday sits just above support; today dips near support (without breaking it) and bounces bullishly
    o[n - 2], h[n - 2], low_price[n - 2], c[n - 2] = 93.0, 93.5, 91.0, 91.5
    o[n - 1], h[n - 1], low_price[n - 1], c[n - 1] = 91.2, 95.5, 90.3, 94.8
    v[n - 1] = 65_000.0

    bars = _make_ticker_bars(
        "RANGE", dates, c, open_=o, high=h, low=low_price, volume=v
    )
    out = signals(bars, idx, {"RANGE": "Cement"})
    last = out.iloc[-1]

    assert bool(last["eligible"]) is True
    assert bool(last["range_bounce"]) is True
    assert bool(last["accumulation"]) is False
    assert bool(last["expansion"]) is False
    assert bool(last["reclaim"]) is False
    assert bool(last["continuation"]) is False

    # Negative check: red bar at support does not trigger range_bounce
    c_red = c.copy()
    o_red = o.copy()
    o_red[-1], c_red[-1] = 94.0, 91.0
    out_red = signals(
        _make_ticker_bars(
            "RANGE", dates, c_red, open_=o_red, high=h, low=low_price, volume=v
        ),
        idx,
        {},
    )
    assert bool(out_red.iloc[-1]["range_bounce"]) is False


def test_signal_expansion_turnover_breakout():
    n = 135
    dates = pd.date_range("2025-01-01", periods=n, freq="B")
    idx = _make_index(5000.0 + np.arange(n) * 3.0, dates=dates)

    c = _oscillating_series(n, center=100.0, amp=4.0, period=18.0)
    o = c - 0.3
    h = c + 1.2
    low_price = c - 1.2
    v = np.full(n, 40_000.0)

    # Prior 20-bar resistance ~ 105.2; today breaks out decisively on 3x volume & turnover
    o[n - 2], h[n - 2], low_price[n - 2], c[n - 2] = 103.0, 104.2, 102.5, 103.8
    o[n - 1], h[n - 1], low_price[n - 1], c[n - 1] = 104.0, 110.0, 103.8, 109.2
    v[n - 1] = 120_000.0

    bars = _make_ticker_bars(
        "BREAK", dates, c, open_=o, high=h, low=low_price, volume=v
    )
    out = signals(bars, idx, {"BREAK": "Engineering"})
    last = out.iloc[-1]

    assert bool(last["eligible"]) is True
    assert bool(last["expansion"]) is True
    assert bool(last["accumulation"]) is False
    assert bool(last["range_bounce"]) is False
    assert bool(last["reclaim"]) is False
    assert bool(last["continuation"]) is False

    # Negative check: price breakout WITHOUT turnover/volume expansion must not fire
    v_weak = v.copy()
    v_weak[-1] = 35_000.0
    out_weak = signals(
        _make_ticker_bars(
            "BREAK", dates, c, open_=o, high=h, low=low_price, volume=v_weak
        ),
        idx,
        {},
    )
    assert bool(out_weak.iloc[-1]["expansion"]) is False


def test_signal_reclaim_same_bar_spring_and_multibar_failed_breakdown():
    n = 136
    dates = pd.date_range("2025-01-01", periods=n, freq="B")
    idx = _make_index(np.full(n, 5100.0), dates=dates)

    # Base holding support >= 100.0 across prior 20 bars
    c = 106.0 + 4.0 * np.sin(np.arange(n) * 0.35)
    o = c - 0.4
    h = c + 1.5
    low_price = np.maximum(c - 1.5, 100.0)
    v = np.full(n, 50_000.0)
    # Pin exact prior support at 100.0
    low_price[n - 12] = 100.0

    # Case 1: Same-bar spring on bar n-2 (undercuts 100.0 to 96.5 and closes back at 102.2)
    c1, o1, h1, l1, v1 = c.copy(), o.copy(), h.copy(), low_price.copy(), v.copy()
    o1[n - 1], h1[n - 1], l1[n - 1], c1[n - 1] = 100.5, 102.8, 96.5, 102.2
    v1[n - 1] = 75_000.0
    out1 = signals(
        _make_ticker_bars("SPRING", dates, c1, open_=o1, high=h1, low=l1, volume=v1),
        idx,
        {},
    )
    assert bool(out1.iloc[-1]["reclaim"]) is True
    assert bool(out1.iloc[-1]["range_bounce"]) is False
    assert bool(out1.iloc[-1]["expansion"]) is False

    # Case 2: Multi-bar failed breakdown (bar n-3 breaks below 100, bar n-2 reclaims, bar n-1 does NOT re-fire)
    c2, o2, h2, l2, v2 = c.copy(), o.copy(), h.copy(), low_price.copy(), v.copy()
    o2[n - 4], h2[n - 4], l2[n - 4], c2[n - 4] = 101.5, 102.5, 100.5, 101.2
    o2[n - 3], h2[n - 3], l2[n - 3], c2[n - 3] = (
        100.2,
        100.5,
        96.5,
        97.2,
    )  # breakdown close < 100
    o2[n - 2], h2[n - 2], l2[n - 2], c2[n - 2] = (
        97.8,
        103.0,
        97.4,
        102.1,
    )  # reclaim close > 100
    v2[n - 2] = 75_000.0
    o2[n - 1], h2[n - 1], l2[n - 1], c2[n - 1] = (
        102.2,
        104.0,
        101.5,
        103.5,
    )  # follow-through (no double fire)
    v2[n - 1] = 75_000.0

    out2 = signals(
        _make_ticker_bars("TRAP", dates, c2, open_=o2, high=h2, low=l2, volume=v2),
        idx,
        {},
    )
    assert bool(out2.iloc[-3]["reclaim"]) is False  # breakdown bar itself
    assert bool(out2.iloc[-2]["reclaim"]) is True  # reclaim bar fires
    assert bool(out2.iloc[-1]["reclaim"]) is False  # does not double-fire next day


def test_signal_rotation_leading_sector_laggard():
    n = 135
    dates = pd.date_range("2025-01-01", periods=n, freq="B")
    # Mildly positive DSEX (+1% over last 20 bars)
    idx_c = np.concatenate([np.full(n - 20, 5000.0), np.linspace(5000.0, 5050.0, 20)])
    idx = _make_index(idx_c, dates=dates)

    # 3 sector leaders rallying +15% over last 20 bars
    leader_frames = []
    for sym in ("L1", "L2", "L3"):
        base = _oscillating_series(n - 20, 100.0, 3.0)
        rally = np.linspace(100.0, 115.0, 20)
        leader_frames.append(
            _make_ticker_bars(
                sym, dates, np.concatenate([base, rally]), volume=50_000.0
            )
        )

    # Laggard flat over last 20 bars (+1%), below resistance, turning up over last 5 bars
    lag_c = _oscillating_series(n, center=100.0, amp=4.0, period=18.0)
    lag_c[n - 21] = 100.0
    lag_c[n - 6] = 98.5
    lag_c[n - 5 : n - 1] = [98.8, 99.2, 99.6, 99.8]
    lag_c[n - 1] = 101.2
    lag_o = lag_c - 0.4
    lag_h = lag_c + 1.2
    lag_l = lag_c - 1.2
    lag_h[n - 15] = 108.0  # overhead resistance > close
    lag_l[n - 12] = 95.0  # support < close
    lag_v = np.full(n, 50_000.0)
    lag_v[n - 1] = 65_000.0
    laggard = _make_ticker_bars(
        "LAG", dates, lag_c, open_=lag_o, high=lag_h, low=lag_l, volume=lag_v
    )

    sectors = {"L1": "Pharma", "L2": "Pharma", "L3": "Pharma", "LAG": "Pharma"}
    bars = pd.concat([*leader_frames, laggard], ignore_index=True)

    out = signals(bars, idx, sectors)
    last = out[out["date"] == dates[-1]].set_index("ticker")

    assert bool(last.loc["LAG", "leading"]) is True
    assert bool(last.loc["LAG", "rotation"]) is True
    for sym in ("L1", "L2", "L3"):
        assert bool(last.loc[sym, "rotation"]) is False

    # Negative check: drop one leader so only 2 active peers remain => leading=False, rotation=False
    bars_two_peers = pd.concat(
        [leader_frames[0], leader_frames[1], laggard], ignore_index=True
    )
    out_two = signals(bars_two_peers, idx, sectors)
    last_two = out_two[out_two["date"] == dates[-1]].set_index("ticker")
    assert bool(last_two.loc["LAG", "leading"]) is False
    assert bool(last_two.loc["LAG", "rotation"]) is False


def test_signal_continuation_momentum_pullback_and_falling_regime_gate():
    n = 140
    dates = pd.date_range("2025-01-01", periods=n, freq="B")
    rising_idx = _make_index(5000.0 + np.arange(n) * 6.0, dates=dates)
    falling_idx = _make_index(6000.0 - np.arange(n) * 6.0, dates=dates)

    # Strong established uptrend from 70 -> 132 over bars 0..135
    t = np.arange(n, dtype=float)
    c = 70.0 + 0.45 * t + 1.5 * np.sin(t * 0.4)
    o = c - 0.5
    h = c + 1.6
    low_price = c - 1.6
    v = np.full(n, 50_000.0)

    # Peak at bar n-5 around 134, then orderly 3-bar pullback on lighter volume toward rising SMA20 (~126),
    # followed by bullish resumption bar on n-1 closing above SMA20 and below resistance
    h[n - 5] = 135.5
    c[n - 5] = 134.0
    o[n - 5], low_price[n - 5] = 132.5, 132.0

    # Pullback bars n-4, n-3, n-2 (orderly low volume)
    o[n - 4], h[n - 4], low_price[n - 4], c[n - 4], v[n - 4] = (
        133.0,
        133.5,
        130.5,
        131.0,
        38_000.0,
    )
    o[n - 3], h[n - 3], low_price[n - 3], c[n - 3], v[n - 3] = (
        130.8,
        131.2,
        127.8,
        128.4,
        35_000.0,
    )
    o[n - 2], h[n - 2], low_price[n - 2], c[n - 2], v[n - 2] = (
        128.0,
        128.5,
        125.8,
        126.5,
        34_000.0,
    )

    # Bullish resumption bar n-1
    o[n - 1], h[n - 1], low_price[n - 1], c[n - 1], v[n - 1] = (
        126.8,
        131.8,
        126.4,
        131.0,
        62_000.0,
    )

    bars = _make_ticker_bars("MOM", dates, c, open_=o, high=h, low=low_price, volume=v)

    out_rise = signals(bars, rising_idx, {"MOM": "IT"})
    last_rise = out_rise.iloc[-1]
    assert last_rise["regime"] == "rising"
    assert bool(last_rise["eligible"]) is True
    assert bool(last_rise["continuation"]) is True
    assert bool(last_rise["accumulation"]) is False
    assert bool(last_rise["range_bounce"]) is False
    assert bool(last_rise["expansion"]) is False
    assert bool(last_rise["reclaim"]) is False

    # Same chart in a falling DSEX regime must suppress continuation
    out_fall = signals(bars, falling_idx, {"MOM": "IT"})
    assert out_fall.iloc[-1]["regime"] == "falling"
    assert bool(out_fall.iloc[-1]["continuation"]) is False


def test_prefix_parity_and_future_shock_invariance():
    rng = np.random.default_rng(123)
    n = 180
    dates = pd.date_range("2025-01-01", periods=n, freq="B")

    # Regime transitions: rising -> mixed -> falling -> rising
    idx_steps = np.concatenate(
        [
            rng.normal(0.004, 0.005, 65),
            rng.normal(-0.005, 0.005, 55),
            rng.normal(0.004, 0.005, 60),
        ]
    )
    idx_close = 5000.0 * np.cumprod(1.0 + idx_steps)
    idx = _make_index(idx_close, dates=dates)

    frames = []
    sectors = {}
    for i in range(8):
        sym = f"STK{i}"
        sectors[sym] = "Bank" if i < 5 else "Pharma"
        rets = rng.normal(0.001 * (i - 3), 0.018, n)
        c = 80.0 * np.cumprod(1.0 + rets)
        o = c * (1.0 + rng.normal(0.0, 0.005, n))
        h = np.maximum(o, c) * (1.0 + rng.uniform(0.003, 0.025, n))
        low_price = np.minimum(o, c) * (1.0 - rng.uniform(0.003, 0.025, n))
        v = rng.uniform(30_000.0, 90_000.0, n)
        df_t = _make_ticker_bars(
            sym, dates, c, open_=o, high=h, low=low_price, volume=v
        )
        # Drop some trading days for one ticker to test irregular observation calendars
        if i == 2:
            df_t = df_t.iloc[::2].reset_index(drop=True)
        frames.append(df_t)

    bars = pd.concat(frames, ignore_index=True)
    full = signals(bars, idx, sectors)

    # Exact prefix parity at multiple cutoffs
    for cutoff_pos in (24, 65, 119, 145, 170):
        cutoff = dates[cutoff_pos]
        part = signals(bars[bars["date"] <= cutoff], idx.loc[:cutoff], sectors)
        expected = full[full["date"] <= cutoff].reset_index(drop=True)
        pd.testing.assert_frame_equal(expected, part)

    # Adversarial future shock: wildly alter data strictly after cutoff + add a new future ticker
    cutoff = dates[140]
    shocked_bars = bars.copy()
    after = shocked_bars["date"] > cutoff
    shocked_bars.loc[after, ["open", "high", "low", "close"]] *= 10.0
    shocked_bars.loc[after, "volume"] *= 100.0
    new_future_ticker = _make_ticker_bars(
        "FUTURE_IPO", dates[141:], np.linspace(50, 200, n - 141)
    )
    shocked_bars = pd.concat([shocked_bars, new_future_ticker], ignore_index=True)

    shocked_idx = idx.copy()
    shocked_idx.loc[shocked_idx.index > cutoff, "close"] *= 5.0

    shocked_full = signals(shocked_bars, shocked_idx, {**sectors, "FUTURE_IPO": "Bank"})
    pd.testing.assert_frame_equal(
        full[full["date"] <= cutoff].reset_index(drop=True),
        shocked_full[shocked_full["date"] <= cutoff].reset_index(drop=True),
    )


def test_edge_cases_empty_single_bar_corrupted_tz_and_validation():
    dates = pd.date_range("2025-01-01", periods=5, freq="B")
    idx = _make_index([5000, 5010, 5020, 5030, 5040], dates=dates)

    # 1. Empty bars
    empty_bars = pd.DataFrame(
        columns=["date", "ticker", "open", "high", "low", "close", "volume"]
    )
    empty_out = signals(empty_bars, idx, {})
    assert empty_out.empty
    assert tuple(empty_out.columns) == OUTPUT_COLUMNS

    # 2. Single bar
    one_bar = _make_ticker_bars("SOLO", dates[:1], [100.0], volume=50_000.0)
    one_out = signals(one_bar, idx, {"SOLO": "Bank"})
    assert len(one_out) == 1
    assert bool(one_out.iloc[0]["eligible"]) is False
    assert bool(one_out.iloc[0]["leading"]) is False
    assert np.isnan(one_out.iloc[0]["rvol"])
    assert np.isnan(one_out.iloc[0]["atr"])

    # 3. Corrupted OHLCV rows (negative/zero price, high < low, zero volume, NaN) never produce inf or crash
    dates30 = pd.date_range("2025-01-01", periods=30, freq="B")
    idx30 = _make_index(np.full(30, 5000.0), dates=dates30)
    bad = _make_ticker_bars("BAD", dates30, np.full(30, 100.0), volume=0.0)
    bad.loc[4, "close"] = 0.0
    bad.loc[5, "close"] = -10.0
    bad.loc[6, "high"] = 90.0
    bad.loc[6, "low"] = 110.0
    bad.loc[7, "close"] = np.nan
    bad.loc[25, "volume"] = (
        50_000.0  # prior 20 mean vol is 0 => rvol must be NaN, not inf
    )
    bad_out = signals(bad, idx30, {"BAD": "Bank"})
    assert len(bad_out) == 30
    assert np.isnan(bad_out.iloc[25]["rvol"])
    assert not np.isinf(bad_out["rvol"].dropna()).any()
    assert (~bad_out["eligible"]).all()

    # 4. Timezone-aware timestamps & mismatched datetime resolutions (ns vs us)
    tz_dates = pd.date_range("2025-01-01", periods=130, freq="B", tz="Asia/Dhaka")
    ns_idx_dates = pd.date_range("2025-01-01", periods=130, freq="B").as_unit("ns")
    tz_bars = _make_ticker_bars("TZ", tz_dates, _oscillating_series(130, 100.0, 6.0))
    ns_idx = _make_index(5000.0 + np.arange(130) * 5.0, dates=ns_idx_dates)
    tz_out = signals(tz_bars, ns_idx, {"TZ": "Bank"})
    assert len(tz_out) == 130
    assert tz_out["date"].dt.tz is None
    assert tz_out["regime"].iloc[-1] == "rising"
    assert bool(tz_out["eligible"].iloc[-1]) is True

    # 5. Missing required columns / non-DatetimeIndex validation
    with pytest.raises(ValueError, match="missing required columns"):
        signals(pd.DataFrame({"date": dates, "ticker": "A"}), idx, {})
    with pytest.raises(TypeError, match="DatetimeIndex"):
        signals(one_bar, idx.reset_index(drop=True), {})
    with pytest.raises(ValueError, match="close"):
        signals(one_bar, idx.drop(columns=["close"]), {})


def test_vectorized_performance_on_multi_ticker_panel():
    rng = np.random.default_rng(7)
    n_tickers, n_bars = 30, 250
    dates = pd.date_range("2024-01-01", periods=n_bars, freq="B")
    idx = _make_index(
        5000.0 * np.cumprod(1.0 + rng.normal(0.0005, 0.008, n_bars)), dates=dates
    )

    sector_names = ["Bank", "Pharma", "Engineering", "IT", "Textile"]
    sectors = {
        f"DSE{i:02d}": sector_names[i % len(sector_names)] for i in range(n_tickers)
    }
    frames = []
    for i in range(n_tickers):
        c = 50.0 * np.cumprod(1.0 + rng.normal(0.0005, 0.02, n_bars))
        frames.append(_make_ticker_bars(f"DSE{i:02d}", dates, c, volume=60_000.0))
    bars = pd.concat(frames, ignore_index=True)

    out = signals(bars, idx, sectors)

    assert len(out) == n_tickers * n_bars
    assert out.ticker.nunique() == n_tickers
