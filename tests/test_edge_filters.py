"""Tests for causal, vectorized DSE entry filters."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from dse_ai_trading.research.edge.filters import FILTER_COLUMNS, filters
from dse_ai_trading.research.edge.signals import signals


def _dse_sessions(n: int, start: str = "2025-01-05") -> pd.DatetimeIndex:
    """Generate DSE trading sessions (Sunday–Thursday, skipping Fri/Sat)."""
    all_days = pd.date_range(start, periods=n * 2 + 10, freq="D")
    # Monday=0..Thursday=3, Sunday=6 (skip Friday=4, Saturday=5)
    trading = all_days[~all_days.day_of_week.isin([4, 5])]
    return trading[:n]


def _make_index(
    closes: np.ndarray | list[float], dates: pd.DatetimeIndex
) -> pd.DataFrame:
    c = np.asarray(closes, dtype=float)
    return pd.DataFrame(
        {
            "open": c * 0.998,
            "high": c * 1.005,
            "low": c * 0.995,
            "close": c,
            "volume": np.full(len(c), 1_000_000.0),
        },
        index=dates,
    )


def _make_features(
    ticker: str,
    dates: pd.DatetimeIndex,
    *,
    close: np.ndarray | list[float] | float = 100.0,
    high: np.ndarray | list[float] | float | None = None,
    low: np.ndarray | list[float] | float | None = None,
    volume: np.ndarray | list[float] | float = 100_000.0,
    accumulation: np.ndarray | list[bool] | bool = True,
    eligible: np.ndarray | list[bool] | bool = True,
    value: np.ndarray | list[float] | float = 10_000_000.0,
    resistance: np.ndarray | list[float] | float = 101.0,
    rvol: np.ndarray | list[float] | float = 1.0,
) -> pd.DataFrame:
    n = len(dates)

    def _arr(val: np.ndarray | list | float | bool, dtype: type) -> np.ndarray:
        if np.isscalar(val):
            return np.full(n, val, dtype=dtype)
        return np.asarray(val, dtype=dtype)

    c = _arr(close, float)
    h = _arr(high, float) if high is not None else c + 1.0
    low_arr = _arr(low, float) if low is not None else c - 2.0
    v = _arr(volume, float)
    return pd.DataFrame(
        {
            "date": dates,
            "ticker": ticker,
            "open": c - 0.5,
            "high": h,
            "low": low_arr,
            "close": c,
            "volume": v,
            "accumulation": _arr(accumulation, bool),
            "eligible": _arr(eligible, bool),
            "value": _arr(value, float),
            "resistance": _arr(resistance, float),
            "rvol": _arr(rvol, float),
        }
    )


def test_base_gate_and_absorption_positives_and_negatives():
    dates = _dse_sessions(10)
    idx = _make_index(np.full(10, 5000.0), dates)

    # Row-by-row absorption boundary checks (resistance = 100.0 throughout)
    res = np.full(10, 100.0)
    high = np.array(
        [99.0, 101.0, 100.0, 98.99, 101.01, 100.0, 100.0, 100.0, 100.0, 100.0]
    )
    low = np.array([96.0, 98.0, 97.0, 96.0, 98.0, 97.0, 100.0, 97.0, 97.0, 97.0])
    # Upper-third threshold: low + 2/3*(high-low)
    # Row 0: 96 + 2 = 98.0 (exact upper third, high=-1%) -> True
    # Row 1: 98 + 2 = 100.0 (exact upper third, high=+1%) -> True
    # Row 2: close=100.0 == high (top of range) -> True
    # Row 3: high=98.99 (< 0.99*res) -> False
    # Row 4: high=101.01 (> 1.01*res) -> False
    # Row 5: close=98.99 (< 99.0 upper third) -> False
    # Row 6: high==low==100.0 (zero range) -> False
    # Row 7: value=6_999_999.99 (< 7e6) -> False
    # Row 8: accumulation=False -> False
    # Row 9: eligible=False -> False
    close = np.array([98.0, 100.0, 100.0, 98.5, 100.5, 98.99, 100.0, 99.5, 99.5, 99.5])
    value = np.array([7e6, 7e6, 8e6, 8e6, 8e6, 8e6, 8e6, 6_999_999.99, 8e6, 8e6])
    acc = np.array([True, True, True, True, True, True, True, True, False, True])
    elig = np.array([True, True, True, True, True, True, True, True, True, False])

    feats = _make_features(
        "ABS",
        dates,
        close=close,
        high=high,
        low=low,
        value=value,
        resistance=res,
        accumulation=acc,
        eligible=elig,
    )
    feats.index = [f"row_{i}" for i in range(10)]
    out = filters(feats, idx)

    assert tuple(out.columns) == FILTER_COLUMNS
    assert out.index.equals(feats.index)
    for col in FILTER_COLUMNS:
        assert out[col].dtype == np.dtype(bool)

    expected_abs = [True, True, True, False, False, False, False, False, False, False]
    assert out["absorption"].tolist() == expected_abs
    # Rows 7, 8, 9 fail Base => all first four columns must be False
    for bad_row in ("row_7", "row_8", "row_9"):
        for col in ("absorption", "turnover", "contraction", "strength"):
            assert bool(out.loc[bad_row, col]) is False


def test_turnover_nonoverlapping_3_vs_prior_10_and_ticker_isolation():
    dates = _dse_sessions(16)
    idx = _make_index(np.full(16, 5000.0), dates)

    # Ticker A:
    # Bars 0..9: close=100, vol=100_000 => turnover = 10M
    # Bars 10..12: close=100, vol=105_000 => mean3 = 10.5M > prev10 (10M) => True at bar 12
    # Bar 13: close=100, vol=90_000 => bars 11..13 mean = (10.5+10.5+9)/3 = 10.0M;
    #         bars 1..10 mean = (9*10 + 10.5)/10 = 10.05M => 10.0 <= 10.05 => False!
    # Bar 14: close=100, vol=100_000 => bars 12..14 mean = (10.5+9+10)/3 = 9.833M <= prev10 => False
    # Bar 15: close=110, vol=100_000 => turnover=11M, bars 13..15 mean=(9+10+11)/3=10.0M;
    #         bars 3..12 mean = (7*10 + 3*10.5)/10 = 10.15M => False
    close_a = np.full(16, 100.0)
    close_a[15] = 110.0
    vol_a = np.array(
        [100_000] * 10 + [105_000, 105_000, 105_000, 90_000, 100_000, 100_000],
        dtype=float,
    )
    a = _make_features("AAA", dates, close=close_a, volume=vol_a)

    # Ticker B: exact equality (all constant 10M turnover) must be False,
    # and early bars (< 13 bars) must be False without bleeding from Ticker A.
    b = _make_features("BBB", dates, close=100.0, volume=100_000.0)

    # Ticker C: bar 9 has a huge spike (50M) while bars 10..12 have 20M and bars 0..8 have 10M:
    # At bar 12: mean3 = 20M, prev10 (bars 0..9) = (9*10 + 50)/10 = 14M => 20 > 14 => True
    # At bar 12 with bar 9 = 120M: prev10 = (9*10 + 120)/10 = 21M => 20 <= 21 => False (proves bar 9 is in prev10!)
    vol_c = np.array([100_000] * 9 + [1_200_000] + [200_000] * 6, dtype=float)
    c = _make_features("CCC", dates, close=100.0, volume=vol_c)

    feats = pd.concat([a, b, c], ignore_index=True)
    out = filters(feats, idx)

    out_a = out[feats["ticker"] == "AAA"].reset_index(drop=True)
    assert (~out_a["turnover"].iloc[:12]).all()  # bars 0..11 have < 13 bars
    assert bool(out_a["turnover"].iloc[12]) is True
    assert bool(out_a["turnover"].iloc[13]) is False
    assert bool(out_a["turnover"].iloc[14]) is False
    assert bool(out_a["turnover"].iloc[15]) is False

    out_b = out[feats["ticker"] == "BBB"].reset_index(drop=True)
    assert (~out_b["turnover"]).all()

    out_c = out[feats["ticker"] == "CCC"].reset_index(drop=True)
    assert bool(out_c["turnover"].iloc[12]) is False
    # At bar 13, bar 9 is still inside bars 1..10 (prev10 = 22M) vs mean3 = 20M => False
    assert bool(out_c["turnover"].iloc[13]) is False


def test_contraction_nonoverlapping_5_vs_prior_15():
    dates = _dse_sessions(23)
    idx = _make_index(np.full(23, 5000.0), dates)

    # Bars 0..14 (15 bars): volume = 100_000 (mean = 100_000, 80% = 80_000)
    # Bars 15..19 (5 bars): volume = 79_000 => at bar 19: 79_000 < 80_000 => True!
    # Bar 20: volume = 84_000 => bars 16..20 mean = (4*79k + 84k)/5 = 80_000;
    #         bars 1..15 mean = (14*100k + 79k)/15 = 98_600, 80% = 78_880 => 80_000 >= 78_880 => False!
    # Bar 21: volume = 50_000 => bars 17..21 mean = (3*79k + 84k + 50k)/5 = 74_200;
    #         bars 2..16 mean = (13*100k + 2*79k)/15 = 97_200, 80% = 77_760 => 74_200 < 77_760 => True!
    vol = np.array(
        [100_000] * 15 + [79_000] * 5 + [84_000, 50_000, 120_000], dtype=float
    )
    a = _make_features("CON", dates, volume=vol)

    # Exact 80% boundary must be False (strictly < 80%)
    vol_eq = np.array([100_000] * 15 + [80_000] * 8, dtype=float)
    b = _make_features("EQ80", dates, volume=vol_eq)

    # Zero prior volume must be False
    c = _make_features("ZERO", dates, volume=0.0)

    feats = pd.concat([a, b, c], ignore_index=True)
    out = filters(feats, idx)

    out_a = out[feats["ticker"] == "CON"].reset_index(drop=True)
    assert (~out_a["contraction"].iloc[:19]).all()  # bars 0..18 have < 20 bars
    assert bool(out_a["contraction"].iloc[19]) is True
    assert bool(out_a["contraction"].iloc[20]) is False
    assert bool(out_a["contraction"].iloc[21]) is True

    out_b = out[feats["ticker"] == "EQ80"].reset_index(drop=True)
    assert bool(out_b["contraction"].iloc[19]) is False

    out_c = out[feats["ticker"] == "ZERO"].reset_index(drop=True)
    assert (~out_c["contraction"]).all()


def test_strength_exact_20_dsex_sessions_and_missing_day_gaps():
    dates = _dse_sessions(30)
    # DSEX rises linearly: 5000 -> 5000 + 25*k (+10% over 20 sessions from D_0=5000 to D_20=5500,
    # and +9.756% from D_5=5125 to D_25=5625)
    dsex_close = 5000.0 + np.arange(30) * 25.0
    idx = _make_index(dsex_close, dates)

    # 1. Clean outperformer (+12% over 20 sessions) vs exact match (+10%) vs underperformer (+5%)
    strong_c = 100.0 * (
        1.0 + 0.006 * np.arange(30)
    )  # D_0=100 -> D_20=112 (+12% > +10%)
    strong = _make_features("STRONG", dates, close=strong_c)

    equal_c = dsex_close / 50.0  # identical % return to DSEX
    equal = _make_features("EQUAL", dates, close=equal_c)

    weak_c = 100.0 * (1.0 + 0.002 * np.arange(30))  # +4% < +10%
    weak = _make_features("WEAK", dates, close=weak_c)

    # 2. Missing-day gap AT D_5 (exactly 20 DSEX sessions before D_25):
    # Even if D_4 close is tiny (50.0, so naive shift(20) would give +140% > DSEX),
    # D_5 is missing => strength on D_25 MUST be False!
    gap_anchor = _make_features("GAP_ANCHOR", dates, close=120.0)
    gap_anchor.loc[4, "close"] = 50.0
    gap_anchor = gap_anchor[gap_anchor["date"] != dates[5]].reset_index(drop=True)

    # 3. Missing intermediate day (D_12 missing, D_5 present with close=100, D_25 close=125 => +25% > DSEX +9.76%):
    # Set D_4 close=200 so naive shift(20) on D_25 would pick D_4 (125/200 - 1 = -37.5% -> False),
    # proving exact DSEX-session alignment uses D_5 (125/100 - 1 = +25% -> True)!
    gap_mid = _make_features("GAP_MID", dates, close=125.0)
    gap_mid.loc[4, "close"] = 200.0
    gap_mid.loc[5, "close"] = 100.0
    gap_mid = gap_mid[gap_mid["date"] != dates[12]].reset_index(drop=True)

    # 4. Ticker bar on a non-DSEX calendar date (e.g. a Friday not in index) -> False
    off_day = _make_features(
        "OFFDAY",
        pd.DatetimeIndex([pd.Timestamp("2025-02-07")]),  # Friday
        close=200.0,
    )

    feats = pd.concat(
        [strong, equal, weak, gap_anchor, gap_mid, off_day], ignore_index=True
    )
    out = filters(feats, idx)

    def _on(sym: str, dt: pd.Timestamp) -> bool:
        mask = (feats["ticker"] == sym) & (feats["date"] == dt)
        return bool(out.loc[mask, "strength"].iloc[0])

    # Before 20 DSEX sessions, always False
    assert _on("STRONG", dates[19]) is False
    assert _on("STRONG", dates[20]) is True
    assert _on("EQUAL", dates[20]) is False
    assert _on("WEAK", dates[20]) is False

    # Missing exact 20-sessions-ago bar => False (no missing-day shortcut)
    assert _on("GAP_ANCHOR", dates[25]) is False
    # Missing intermediate bar => exact D_5 -> D_25 comparison => True
    assert _on("GAP_MID", dates[25]) is True
    # Date outside DSEX calendar => False
    assert _on("OFFDAY", pd.Timestamp("2025-02-07")) is False


def test_breakout_delayed_entry_weekend_and_missing_session_gap():
    # Start on a Wednesday so index includes a Thursday -> Sunday DSE weekend transition
    dates = _dse_sessions(12, start="2025-01-08")
    # Verify Thursday -> Sunday is consecutive in DSEX sessions
    thurs_pos = next(i for i in range(len(dates) - 1) if dates[i].weekday() == 3)
    assert dates[thurs_pos + 1].weekday() == 6
    idx = _make_index(np.full(len(dates), 5200.0), dates)

    # 1. Valid delayed breakout across Thursday (Base, res=100) -> Sunday (close=101, rvol=1.5, acc=False)
    # Also set Sunday's own resistance to 105.0 to prove we compare against YESTERDAY's resistance (100.0)!
    brk = _make_features(
        "BRK",
        dates,
        close=99.0,
        resistance=100.0,
        accumulation=False,
        eligible=True,
        value=10_000_000.0,
        rvol=1.0,
    )
    brk.loc[thurs_pos, "accumulation"] = True
    brk.loc[thurs_pos, "resistance"] = 100.0
    brk.loc[thurs_pos, "value"] = 7_000_000.0  # exact 7e6 Base yesterday
    brk.loc[thurs_pos + 1, "close"] = 101.0
    brk.loc[thurs_pos + 1, "resistance"] = (
        105.0  # today's resistance > close, yesterday's < close
    )
    brk.loc[thurs_pos + 1, "rvol"] = 1.5
    brk.loc[thurs_pos + 1, "value"] = 7_000_000.0

    # 2. Missing-day gap: Base on session k-2, ticker MISSING on session k-1, breaks out on session k
    # Must be False (no shift(1) missing-day shortcut!)
    gap = _make_features(
        "GAP_BRK",
        dates,
        close=99.0,
        resistance=100.0,
        accumulation=False,
        eligible=True,
        value=10_000_000.0,
        rvol=1.0,
    )
    gap.loc[5, "accumulation"] = True
    gap.loc[5, "resistance"] = 100.0
    gap.loc[7, "close"] = 105.0
    gap.loc[7, "rvol"] = 2.5
    gap = gap[gap["date"] != dates[6]].reset_index(drop=True)

    # 3. Negatives on consecutive DSEX sessions:
    #    - LOW_RVOL: rvol = 1.49 (< 1.5)
    #    - NOT_ABOVE: close == yesterday resistance (100.0)
    #    - LOW_VAL_TODAY: today value = 6.99e6
    #    - INELIG_TODAY: today eligible = False
    #    - BAD_YEST_BASE: yesterday value = 6.99e6 (Base was False yesterday)
    neg_frames = []
    for sym, tweak in [
        ("LOW_RVOL", ("today", "rvol", 1.49)),
        ("NOT_ABOVE", ("today", "close", 100.0)),
        ("LOW_VAL_TODAY", ("today", "value", 6_999_999.0)),
        ("INELIG_TODAY", ("today", "eligible", False)),
        ("BAD_YEST_BASE", ("yest", "value", 6_999_999.0)),
    ]:
        f = _make_features(
            sym,
            dates,
            close=99.0,
            resistance=100.0,
            accumulation=False,
            eligible=True,
            value=10_000_000.0,
            rvol=1.0,
        )
        f.loc[5, "accumulation"] = True
        f.loc[6, "close"] = 103.0
        f.loc[6, "rvol"] = 2.0
        which, col, val = tweak
        f.loc[6 if which == "today" else 5, col] = val
        neg_frames.append(f)

    feats = pd.concat([brk, gap, *neg_frames], ignore_index=True)
    out = filters(feats, idx)

    def _brk_on(sym: str, dt: pd.Timestamp) -> bool:
        mask = (feats["ticker"] == sym) & (feats["date"] == dt)
        return bool(out.loc[mask, "breakout"].iloc[0])

    assert _brk_on("BRK", dates[thurs_pos]) is False
    assert _brk_on("BRK", dates[thurs_pos + 1]) is True
    assert _brk_on("GAP_BRK", dates[7]) is False

    for sym in (
        "LOW_RVOL",
        "NOT_ABOVE",
        "LOW_VAL_TODAY",
        "INELIG_TODAY",
        "BAD_YEST_BASE",
    ):
        assert _brk_on(sym, dates[6]) is False, f"{sym} should not trigger breakout"


def test_shuffled_prefix_invariance_future_shock_and_signals_integration():
    rng = np.random.default_rng(2026)
    n = 150
    dates = _dse_sessions(n)
    idx_close = 5000.0 * np.cumprod(1.0 + rng.normal(0.0005, 0.007, n))
    idx = _make_index(idx_close, dates)

    bar_frames = []
    sectors = {}
    for i, sym in enumerate(("T0", "T1", "T2", "T3")):
        sectors[sym] = "Pharma"
        c = 100.0 * np.cumprod(1.0 + rng.normal(0.001 * (i - 1), 0.015, n))
        o = c * (1.0 + rng.normal(0.0, 0.004, n))
        h = np.maximum(o, c) * (1.0 + rng.uniform(0.005, 0.02, n))
        low_arr = np.minimum(o, c) * (1.0 - rng.uniform(0.005, 0.02, n))
        v = rng.uniform(80_000.0, 140_000.0, n)
        df_t = pd.DataFrame(
            {
                "date": dates,
                "ticker": sym,
                "open": o,
                "high": h,
                "low": low_arr,
                "close": c,
                "volume": v,
            }
        )
        # Introduce realistic missing-day gaps on T2
        if sym == "T2":
            df_t = df_t.drop(index=[25, 80, 125, 131]).reset_index(drop=True)
        bar_frames.append(df_t)

    bars = pd.concat(bar_frames, ignore_index=True)
    sig = signals(bars, idx, sectors)
    merged = sig.merge(bars, on=["date", "ticker"], how="inner")
    # Mark bars with accumulation=True and ensure all five filters actively fire in the dataset
    merged.loc[merged["eligible"] & (merged.index % 3 == 0), "accumulation"] = True
    # Craft clean firing windows before cutoff=130 so all five filters have live True values
    t0_rows = merged.index[merged["ticker"] == "T0"]
    merged.loc[t0_rows[122], "accumulation"] = True
    merged.loc[t0_rows[122], "high"] = merged.loc[t0_rows[122], "resistance"] * 1.002
    merged.loc[t0_rows[122], "low"] = merged.loc[t0_rows[122], "high"] - 3.0
    merged.loc[t0_rows[122], "close"] = merged.loc[t0_rows[122], "high"] - 0.5
    merged.loc[t0_rows[123], "close"] = merged.loc[t0_rows[122], "resistance"] * 1.02
    merged.loc[t0_rows[123], "rvol"] = 2.0
    t1_rows = merged.index[merged["ticker"] == "T1"]
    merged.loc[t1_rows[121:126], "volume"] = 50_000.0
    merged.loc[t1_rows[125], "accumulation"] = True
    merged.index = [f"k_{i}" for i in range(len(merged))]

    merged_copy = merged.copy(deep=True)
    idx_copy = idx.copy(deep=True)
    full = filters(merged, idx)

    # Ensure every single filter column actually fires (non-vacuous invariance test)
    for col in FILTER_COLUMNS:
        assert full[col].any(), f"Expected at least one True for {col}"
        assert (~full[col]).any(), f"Expected at least one False for {col}"

    # Inputs untouched
    pd.testing.assert_frame_equal(merged, merged_copy)
    pd.testing.assert_frame_equal(idx, idx_copy)

    # Full shuffle invariance (both features AND index shuffled)
    shuffled_feats = merged.sample(frac=1.0, random_state=11)
    shuffled_idx = idx.sample(frac=1.0, random_state=13)
    out_shuf = filters(shuffled_feats, shuffled_idx)
    assert out_shuf.index.equals(shuffled_feats.index)
    pd.testing.assert_frame_equal(out_shuf, full.loc[shuffled_feats.index])

    # Shuffled prefix invariance across multiple cutoffs
    for pos in (15, 45, 121, 132, 145):
        cutoff = dates[pos]
        pref = merged[merged["date"] <= cutoff].sample(frac=1.0, random_state=pos)
        idx_pref = idx.loc[:cutoff].sample(frac=1.0, random_state=pos + 1)
        part = filters(pref, idx_pref)
        assert part.index.equals(pref.index)
        pd.testing.assert_frame_equal(part, full.loc[pref.index])

    # Future shock invariance: mutate everything strictly after cutoff + shuffle
    cutoff = dates[130]
    shocked = merged.copy()
    after = shocked["date"] > cutoff
    shocked.loc[after, ["high", "low", "close"]] *= 5.0
    shocked.loc[after, "volume"] *= 20.0
    shocked.loc[after, "value"] = 1e9
    shocked.loc[after, "resistance"] = 1.0
    shocked.loc[after, "rvol"] = 10.0
    shocked.loc[after, "accumulation"] = ~shocked.loc[after, "accumulation"]

    shocked_idx = idx.copy()
    shocked_idx.loc[shocked_idx.index > cutoff, "close"] *= 3.0

    shocked_shuf = shocked.sample(frac=1.0, random_state=99)
    out_shocked = filters(shocked_shuf, shocked_idx)
    prefix_keys = merged.index[merged["date"] <= cutoff]
    pd.testing.assert_frame_equal(out_shocked.loc[prefix_keys], full.loc[prefix_keys])


def test_edge_cases_empty_tz_resolution_and_validation():
    dates = _dse_sessions(25)
    idx = _make_index(np.linspace(5000.0, 5100.0, 25), dates)

    # Empty features preserves exact custom index and bool dtypes
    empty_idx_labels = pd.Index([], name="row_id")
    empty_feats = _make_features("E", dates[:0]).set_index(empty_idx_labels)
    empty_out = filters(empty_feats, idx)
    assert empty_out.empty
    assert empty_out.index.equals(empty_idx_labels)
    assert tuple(empty_out.columns) == FILTER_COLUMNS
    for col in FILTER_COLUMNS:
        assert empty_out[col].dtype == np.dtype(bool)

    # Empty DSEX index: absorption/turnover/contraction still compute, strength/breakout are False
    feats = _make_features(
        "EMPTY_IDX",
        dates,
        close=100.0,
        high=100.5,
        low=98.0,
        resistance=100.0,
        volume=np.array([100_000] * 15 + [50_000] * 10, dtype=float),
    )
    out_empty_idx = filters(feats, idx.iloc[:0])
    assert bool(out_empty_idx["absorption"].iloc[-1]) is True
    assert bool(out_empty_idx["contraction"].iloc[19]) is True
    assert (~out_empty_idx["strength"]).all()
    assert (~out_empty_idx["breakout"]).all()

    # Timezone-aware features + mismatched datetime unit (ns vs us) on index
    tz_dates = dates.tz_localize("Asia/Dhaka")
    ns_idx = _make_index(np.linspace(5000.0, 5050.0, 25), dates.as_unit("ns"))
    tz_feats = _make_features(
        "TZ",
        tz_dates,
        close=np.linspace(100.0, 120.0, 25),
        high=np.linspace(100.5, 120.5, 25),
        low=np.linspace(98.0, 118.0, 25),
        resistance=np.linspace(100.0, 120.0, 25),
    )
    tz_out = filters(tz_feats, ns_idx)
    assert bool(tz_out["strength"].iloc[-1]) is True

    # NaT date rows never match lookups or fire filters
    nat_feats = feats.copy()
    nat_feats.loc[5, "date"] = pd.NaT
    nat_out = filters(nat_feats, idx)
    for col in FILTER_COLUMNS:
        assert bool(nat_out.loc[5, col]) is False

    # Validation errors
    with pytest.raises(ValueError, match="missing required columns"):
        filters(feats.drop(columns=["rvol"]), idx)
    with pytest.raises(TypeError, match="DatetimeIndex"):
        filters(feats, idx.reset_index(drop=True))
    with pytest.raises(ValueError, match="close"):
        filters(feats, idx.drop(columns=["close"]))
