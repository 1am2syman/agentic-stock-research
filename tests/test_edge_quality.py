"""Tests for causal, vectorized DSE cross-sectional quality scoring."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from dse_ai_trading.research.edge.filters import filters
from dse_ai_trading.research.edge.quality import QUALITY_COLUMNS, quality
from dse_ai_trading.research.edge.signals import signals


def _dse_sessions(n: int, start: str = "2025-01-05") -> pd.DatetimeIndex:
    all_days = pd.date_range(start, periods=n * 2 + 10, freq="D")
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
    resistance: np.ndarray | list[float] | float = 100.0,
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


def test_hand_calculated_scores_ties_missing_components_and_nonbase_exclusion():
    dates = _dse_sessions(21)
    # DSEX: D_0 = 5000 -> D_20 = 5500 (+10% over exact 20 DSEX sessions)
    dsex_close = np.linspace(5000.0, 5500.0, 21)
    idx = _make_index(dsex_close, dates)

    # T1 (base=True):
    #   D_20: low=96, high=100, close=100, res=100 => comp_a = (100-96)/4 - |100/100 - 1|*10 = 1.0
    #   vol: bars 1..15 (15 bars) = 100k, bars 16..20 (5 bars) = 50k => comp_c = -0.5
    #   ret20: D_0 close = 100/1.2 -> D_20 close = 100 => +20%, minus DSEX +10% => comp_r = +0.10
    c1 = np.full(21, 100.0)
    c1[0] = 100.0 / 1.2
    v1 = np.array([100_000.0] * 16 + [50_000.0] * 5)
    t1 = _make_features(
        "T1", dates, close=c1, high=100.0, low=96.0, volume=v1, resistance=100.0
    )

    # T2 (base=True):
    #   D_20: low=96, high=100, close=98, res=100 => comp_a = (98-96)/4 - 0 = 0.5
    #   vol: bars 1..15 = 100k, bars 16..20 = 75k => comp_c = -0.75 (ties with T3!)
    #   ret20: D_0 close = 98/1.15 -> D_20 close = 98 => +15%, minus DSEX +10% => comp_r = +0.05
    c2 = np.full(21, 98.0)
    c2[0] = 98.0 / 1.15
    v2 = np.array([100_000.0] * 16 + [75_000.0] * 5)
    t2 = _make_features(
        "T2", dates, close=c2, high=100.0, low=96.0, volume=v2, resistance=100.0
    )

    # T3 (base=True):
    #   D_20: low=96, high=99, close=99, res=100 => comp_a = 1.0 - |99/100 - 1|*10 = 0.9
    #   vol: bars 0..14 (15 bars on dates[1..15]) = 100k, bars 15..19 (5 bars on dates[16..20]) = 75k => comp_c = -0.75
    #   Missing D_0 bar => no exact 20-session stock close => comp_r = NaN => neutral 0.5!
    v3 = np.array([100_000.0] * 15 + [75_000.0] * 5)
    t3 = _make_features(
        "T3", dates[1:], close=99.0, high=99.0, low=96.0, volume=v3, resistance=100.0
    )

    # T4 (base=True):
    #   D_20: flat bar low=98, high=98, close=98 => comp_a = NaN => neutral 0.5!
    #   Only 10 observed bars (dates[0] and dates[12..20]) => < 20 bars => comp_c = NaN => neutral 0.5!
    #   Has exact D_0 (close=98/1.05) and D_20 (close=98) => ret20 = +5%, minus DSEX +10% => comp_r = -0.05
    t4_dates = dates[[0, 12, 13, 14, 15, 16, 17, 18, 19, 20]]
    c4 = np.full(len(t4_dates), 98.0)
    c4[0] = 98.0 / 1.05
    t4 = _make_features(
        "T4",
        t4_dates,
        close=c4,
        high=98.0,
        low=98.0,
        volume=100_000.0,
        resistance=100.0,
    )

    # T5 (base=False because value < 7e6): extreme metrics that MUST NOT enter the base rank pool
    c5 = np.full(21, 100.0)
    c5[0] = 20.0  # +400% return
    v5 = np.array([100_000.0] * 16 + [1_000.0] * 5)
    t5 = _make_features(
        "T5",
        dates,
        close=c5,
        high=100.0,
        low=96.0,
        volume=v5,
        value=6_999_999.0,
        resistance=100.0,
    )

    feats = pd.concat([t1, t2, t3, t4, t5], ignore_index=True)
    feats.index = [f"r_{i}" for i in range(len(feats))]
    out = quality(feats, idx)

    assert tuple(out.columns) == QUALITY_COLUMNS
    assert out.index.equals(feats.index)
    for col in ("base", "ac", "ar", "cr", "acr"):
        assert out[col].dtype == np.dtype(bool)
    assert out["score"].dtype == np.dtype("float64")

    day20 = out[feats["date"] == dates[20]].set_index(
        feats.loc[feats["date"] == dates[20], "ticker"]
    )

    # Hand-calculated scores on D_20:
    # comp_a valid {T2: 0.5 -> 1/3, T3: 0.9 -> 2/3, T1: 1.0 -> 1.0}; T4 missing -> 0.5
    # comp_c valid {T2: -0.75 -> 0.5, T3: -0.75 -> 0.5, T1: -0.5 -> 1.0}; T4 missing -> 0.5
    # comp_r valid {T4: -0.05 -> 1/3, T2: 0.05 -> 2/3, T1: 0.10 -> 1.0}; T3 missing -> 0.5
    assert bool(day20.loc["T1", "base"]) is True
    assert bool(day20.loc["T2", "base"]) is True
    assert bool(day20.loc["T3", "base"]) is True
    assert bool(day20.loc["T4", "base"]) is True
    assert bool(day20.loc["T5", "base"]) is False

    assert day20.loc["T1", "score"] == pytest.approx((1.0 + 1.0 + 1.0) / 3.0)
    assert day20.loc["T2", "score"] == pytest.approx(
        (1.0 / 3.0 + 0.5 + 2.0 / 3.0) / 3.0
    )
    assert day20.loc["T3", "score"] == pytest.approx((2.0 / 3.0 + 0.5 + 0.5) / 3.0)
    assert day20.loc["T4", "score"] == pytest.approx((0.5 + 0.5 + 1.0 / 3.0) / 3.0)
    assert day20["score"].isna().at["T5"]


def test_filter_combination_truth_table_matches_filters():
    dates = _dse_sessions(22)
    # DSEX +10% from D_0=5000 to D_20=5500
    dsex_close = np.linspace(5000.0, 5550.0, 22)
    idx = _make_index(dsex_close, dates)

    frames = []
    # Build all 8 (a, c, r) combinations on D_20 with base=True, plus base=False with all a/c/r conditions met
    specs = [
        ("B_000", True, False, False, False),
        ("B_100", True, True, False, False),
        ("B_010", True, False, True, False),
        ("B_001", True, False, False, True),
        ("B_110", True, True, True, False),
        ("B_101", True, True, False, True),
        ("B_011", True, False, True, True),
        ("B_111", True, True, True, True),
        ("NO_BASE", False, True, True, True),
    ]
    for sym, is_base, want_a, want_c, want_r in specs:
        c = np.full(22, 100.0)
        # D_20 vs D_0: DSEX is +10.48%; set stock +20% if want_r else +2%
        c[0] = 100.0 / (1.20 if want_r else 1.02)
        low_arr = np.full(22, 97.0)
        high_arr = np.full(
            22, 100.0 if want_a else 105.0
        )  # 105 is > +1% above res=100 => a=False
        close_arr = c.copy()
        close_arr[20] = 99.5 if want_a else 98.0
        vol = np.array(
            [100_000.0] * 16 + ([50_000.0] * 6 if want_c else [100_000.0] * 6)
        )
        frames.append(
            _make_features(
                sym,
                dates,
                close=close_arr,
                high=high_arr,
                low=low_arr,
                volume=vol,
                resistance=100.0,
                accumulation=is_base,
                eligible=True,
                value=10_000_000.0,
            )
        )

    feats = pd.concat(frames, ignore_index=True)
    flt = filters(feats, idx)
    out = quality(feats, idx)

    d20_mask = feats["date"] == dates[20]
    d20_out = out[d20_mask].set_index(feats.loc[d20_mask, "ticker"])
    d20_flt = flt[d20_mask].set_index(feats.loc[d20_mask, "ticker"])

    for sym, is_base, want_a, want_c, want_r in specs:
        assert bool(d20_out.loc[sym, "base"]) is is_base
        assert bool(d20_flt.loc[sym, "absorption"]) is (is_base and want_a)
        assert bool(d20_flt.loc[sym, "contraction"]) is (is_base and want_c)
        assert bool(d20_flt.loc[sym, "strength"]) is (is_base and want_r)

        assert bool(d20_out.loc[sym, "ac"]) is (is_base and want_a and want_c)
        assert bool(d20_out.loc[sym, "ar"]) is (is_base and want_a and want_r)
        assert bool(d20_out.loc[sym, "cr"]) is (is_base and want_c and want_r)
        assert bool(d20_out.loc[sym, "acr"]) is (
            is_base and want_a and want_c and want_r
        )
        assert bool(pd.notna(d20_out.loc[sym, "score"])) is is_base


def test_exact_20_session_gap_semantics_in_quality_score():
    dates = _dse_sessions(26)
    dsex_close = np.linspace(5000.0, 5250.0, 26)
    idx = _make_index(dsex_close, dates)

    # On D_25, exact 20 DSEX sessions earlier is D_5.
    # A (base=True): D_5=100, D_25=120 (+20%), misses D_12 (mid gap) and has D_4=200 (naive shift(20) trap)
    c_a = np.full(26, 120.0)
    c_a[4] = 200.0
    c_a[5] = 100.0
    a = _make_features("A", dates, close=c_a, high=120.0, low=118.0, resistance=120.0)
    a = a[a["date"] != dates[12]].reset_index(drop=True)

    # B (base=True): D_5=100, D_25=110 (+10%)
    c_b = np.full(26, 110.0)
    c_b[5] = 100.0
    b = _make_features("B", dates, close=c_b, high=110.0, low=108.0, resistance=110.0)

    # C (base=True): misses D_5 completely, has tiny D_4=10 (naive shift(20) would rank C #1!),
    # exact 20-session comp_r MUST be NaN => neutral 0.5!
    c_c = np.full(26, 110.0)
    c_c[4] = 10.0
    c = _make_features("C", dates, close=c_c, high=110.0, low=108.0, resistance=110.0)
    c = c[c["date"] != dates[5]].reset_index(drop=True)

    feats = pd.concat([a, b, c], ignore_index=True)
    out = quality(feats, idx)
    d25 = out[feats["date"] == dates[25]].set_index(
        feats.loc[feats["date"] == dates[25], "ticker"]
    )

    # All 3 tie on comp_a (1.0 -> 2/3) and comp_c (-1.0 -> 2/3)
    # On comp_r: A (+20%-dsex) > B (+10%-dsex) => rank_r(A)=1.0, rank_r(B)=0.5; C missing => 0.5
    assert d25.loc["A", "score"] == pytest.approx((2.0 / 3.0 + 2.0 / 3.0 + 1.0) / 3.0)
    assert d25.loc["B", "score"] == pytest.approx((2.0 / 3.0 + 2.0 / 3.0 + 0.5) / 3.0)
    assert d25.loc["C", "score"] == pytest.approx((2.0 / 3.0 + 2.0 / 3.0 + 0.5) / 3.0)


def test_shuffled_prefix_invariance_future_shock_and_signals_integration():
    rng = np.random.default_rng(77)
    n = 150
    dates = _dse_sessions(n)
    idx_close = 5000.0 * np.cumprod(1.0 + rng.normal(0.0004, 0.006, n))
    idx = _make_index(idx_close, dates)

    bar_frames = []
    sectors = {}
    for i, sym in enumerate(("Q0", "Q1", "Q2", "Q3", "Q4")):
        sectors[sym] = "Bank"
        c = 100.0 * np.cumprod(1.0 + rng.normal(0.0012 * (i - 1), 0.014, n))
        o = c * (1.0 + rng.normal(0.0, 0.004, n))
        h = np.maximum(o, c) * (1.0 + rng.uniform(0.005, 0.018, n))
        low_arr = np.minimum(o, c) * (1.0 - rng.uniform(0.005, 0.018, n))
        v = rng.uniform(90_000.0, 140_000.0, n)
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
        if sym == "Q2":
            df_t = df_t.drop(index=[20, 90, 125]).reset_index(drop=True)
        bar_frames.append(df_t)

    bars = pd.concat(bar_frames, ignore_index=True)
    sig = signals(bars, idx, sectors)
    merged = sig.merge(bars, on=["date", "ticker"], how="inner")

    # Create rich same-day base pools and ensure every combination column fires before cutoff=130
    merged.loc[merged["eligible"] & (merged.index % 2 == 0), "accumulation"] = True
    q3_rows = merged.index[merged["ticker"] == "Q3"]
    merged.loc[q3_rows[121:126], "volume"] = 50_000.0
    merged.loc[q3_rows[125], "accumulation"] = True
    merged.loc[q3_rows[125], "high"] = merged.loc[q3_rows[125], "resistance"] * 1.001
    merged.loc[q3_rows[125], "low"] = merged.loc[q3_rows[125], "high"] - 3.0
    merged.loc[q3_rows[125], "close"] = merged.loc[q3_rows[125], "high"] - 0.3
    merged.loc[q3_rows[105], "close"] = merged.loc[q3_rows[125], "close"] * 0.70

    merged.index = [f"id_{i}" for i in range(len(merged))]
    merged_copy = merged.copy(deep=True)
    idx_copy = idx.copy(deep=True)

    full = quality(merged, idx)

    # Inputs untouched
    pd.testing.assert_frame_equal(merged, merged_copy)
    pd.testing.assert_frame_equal(idx, idx_copy)

    # Non-vacuous check: every boolean column has both True and False, score matches base
    for col in ("base", "ac", "ar", "cr", "acr"):
        assert full[col].any(), f"Expected at least one True for {col}"
        assert (~full[col]).any(), f"Expected at least one False for {col}"
    assert (full["score"].notna() == full["base"]).all()
    assert full.loc[full["base"], "score"].between(0.0, 1.0).all()

    # Full shuffle invariance (both features and index shuffled)
    shuf_feats = merged.sample(frac=1.0, random_state=3)
    shuf_idx = idx.sample(frac=1.0, random_state=5)
    out_shuf = quality(shuf_feats, shuf_idx)
    assert out_shuf.index.equals(shuf_feats.index)
    pd.testing.assert_frame_equal(out_shuf, full.loc[shuf_feats.index])

    # Shuffled prefix invariance across multiple cutoffs
    for pos in (18, 60, 121, 128, 144):
        cutoff = dates[pos]
        pref = merged[merged["date"] <= cutoff].sample(frac=1.0, random_state=pos)
        idx_pref = idx.loc[:cutoff].sample(frac=1.0, random_state=pos + 7)
        part = quality(pref, idx_pref)
        assert part.index.equals(pref.index)
        pd.testing.assert_frame_equal(part, full.loc[pref.index])

    # Future shock invariance: wildly mutate everything strictly after cutoff + add future ticker
    cutoff = dates[130]
    shocked = merged.copy()
    after = shocked["date"] > cutoff
    shocked.loc[after, ["high", "low", "close"]] *= 4.0
    shocked.loc[after, "volume"] *= 15.0
    shocked.loc[after, "value"] = 1e9
    shocked.loc[after, "accumulation"] = True
    shocked_idx = idx.copy()
    shocked_idx.loc[shocked_idx.index > cutoff, "close"] *= 2.5

    shocked_shuf = shocked.sample(frac=1.0, random_state=19)
    out_shocked = quality(shocked_shuf, shocked_idx)
    prefix_keys = merged.index[merged["date"] <= cutoff]
    pd.testing.assert_frame_equal(out_shocked.loc[prefix_keys], full.loc[prefix_keys])


def test_edge_cases_empty_single_candidate_empty_index_and_nat():
    dates = _dse_sessions(22)
    idx = _make_index(np.linspace(5000.0, 5100.0, 22), dates)

    # 1. Empty features preserves custom index and dtypes
    empty_labels = pd.Index([], name="custom")
    empty_feats = _make_features("E", dates[:0]).set_index(empty_labels)
    empty_out = quality(empty_feats, idx)
    assert empty_out.empty
    assert empty_out.index.equals(empty_labels)
    assert tuple(empty_out.columns) == QUALITY_COLUMNS
    for col in ("base", "ac", "ar", "cr", "acr"):
        assert empty_out[col].dtype == np.dtype(bool)
    assert empty_out["score"].dtype == np.dtype("float64")

    # 2. Single base candidate: all valid => score=1.0; all missing => score=0.5
    solo = _make_features(
        "SOLO", dates, close=100.0, high=101.0, low=98.0, resistance=100.0
    )
    out_solo = quality(solo, idx)
    assert out_solo["score"].iloc[20] == pytest.approx(1.0)

    all_missing = _make_features(
        "MISS", dates[:1], close=100.0, high=100.0, low=100.0, resistance=100.0
    )
    out_missing = quality(all_missing, idx.iloc[:0])
    assert bool(out_missing["base"].iloc[0]) is True
    assert out_missing["score"].iloc[0] == pytest.approx(0.5)

    # 3. Empty index leaves comp_r neutral (0.5) and ar/cr/acr False while comp_a/comp_c still rank
    out_empty_idx = quality(solo, idx.iloc[:0])
    assert (~out_empty_idx["ar"]).all()
    assert (~out_empty_idx["cr"]).all()
    assert (~out_empty_idx["acr"]).all()
    assert out_empty_idx["score"].iloc[20] == pytest.approx((1.0 + 1.0 + 0.5) / 3.0)

    # 4. NaT date row is never base and gets NaN score; validation delegates cleanly
    nat_feats = solo.copy()
    nat_feats.loc[5, "date"] = pd.NaT
    nat_out = quality(nat_feats, idx)
    assert bool(nat_out.loc[5, "base"]) is False
    assert nat_out["score"].isna().at[5]

    with pytest.raises(ValueError, match="missing required columns"):
        quality(solo.drop(columns=["resistance"]), idx)
    with pytest.raises(TypeError, match="DatetimeIndex"):
        quality(solo, idx.reset_index(drop=True))
