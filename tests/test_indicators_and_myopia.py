"""Tests for converged Wilder indicators, Myopia Gate #1 (>=250 bars), and Myopia Gate #2 (pre-impulse 52W high)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from dse_ai_trading.contracts import OHLCVBar
from dse_ai_trading.core.indicators import compute_indicators
from dse_ai_trading.core.structure import compute_structure


def _make_bars(closes: list[float], base_vol: float = 200_000.0, start: date = date(2024, 1, 1)) -> list[OHLCVBar]:
    bars: list[OHLCVBar] = []
    cur = start
    for idx, c in enumerate(closes):
        while cur.weekday() in (4, 5):  # skip DSE Fri/Sat weekend
            cur += timedelta(days=1)
        prev = closes[idx - 1] if idx > 0 else c
        hi = max(c, prev) * 1.015
        lo = min(c, prev) * 0.985
        vol = base_vol * (12.0 if idx >= len(closes) - 6 else 1.0)
        bars.append(OHLCVBar(date=cur.isoformat(), open=round(prev, 2), high=round(hi, 2), low=round(lo, 2), close=round(c, 2), volume=vol))
        cur += timedelta(days=1)
    return bars


def test_myopia_gate_1_flags_short_51_bar_history_and_passes_300_bars() -> None:
    short_bars = _make_bars([30.0] * 45 + [32.0, 35.0, 36.1, 38.4, 40.4, 42.2])
    short_ind = compute_indicators(short_bars)
    assert short_ind.myopia_passed is False
    assert any(d.code == "MYOPIA_SHORT_HISTORY" for d in short_ind.diagnostics)
    assert short_ind.sma_200 is None

    long_bars = _make_bars([30.0] * 294 + [32.0, 35.0, 36.1, 38.4, 40.4, 42.2])
    long_ind = compute_indicators(long_bars)
    assert long_ind.myopia_passed is True
    assert not any(d.code == "MYOPIA_SHORT_HISTORY" for d in long_ind.diagnostics)
    assert long_ind.sma_200 is not None
    assert long_ind.rsi_14 is not None and long_ind.rsi_14 > 80.0
    assert long_ind.adx_14 is not None


def test_myopia_gate_1_fails_fast_on_too_few_bars() -> None:
    with pytest.raises(ValueError, match="at least 20"):
        compute_indicators(_make_bars([30.0] * 10))


def test_myopia_gate_2_detects_fake_52w_breakout_inside_parabolic_run() -> None:
    # 250 bars ranging 28..35 (true pre-rally 52W ceiling ~35.5), then 6-day rocket to 42.2
    pre = [29.0 + (i % 7) * 0.8 for i in range(250)]
    pre[180] = 35.0  # genuine prior 52W peak ~35.52
    rally = [29.0, 31.9, 35.0, 36.1, 38.4, 40.4, 42.2]
    bars = _make_bars(pre + rally)

    st = compute_structure(bars, total_shares=65_197_464, sponsor_pct=60.0)
    assert st.fake_52w_breakout_detected is True
    assert st.rolling_52w_high > 40.0
    assert st.pre_impulse_52w_high < 37.0
    assert any(d.code == "MYOPIA_FAKE_52W_BREAKOUT" for d in st.diagnostics)
    assert st.free_float_lakh == pytest.approx(260.79, rel=1e-2)
    assert st.rally_float_churn_pct is not None and st.rally_float_churn_pct > 50.0
    assert any(d.code == "EXTREME_FLOAT_CHURN" for d in st.diagnostics)


def test_flat_floor_price_bars_do_not_yield_null_adx_or_fake_100_rsi() -> None:
    # Simulate 260 days of DSE floor-price freeze (completely flat OHLC, zero movement)
    bars: list[OHLCVBar] = []
    cur = date(2024, 1, 1)
    for _ in range(260):
        while cur.weekday() in (4, 5):
            cur += timedelta(days=1)
        bars.append(OHLCVBar(cur.isoformat(), 40.0, 40.0, 40.0, 40.0, 50_000.0))
        cur += timedelta(days=1)

    ind = compute_indicators(bars)
    assert ind.rsi_14 == pytest.approx(50.0, abs=0.01)
    assert ind.mfi_14 == pytest.approx(50.0, abs=0.01)
    assert ind.adx_14 == pytest.approx(0.0, abs=0.01)
    assert ind.atr_14 == pytest.approx(0.0, abs=0.01)


def test_govt_locked_float_and_impulse_only_churn_and_day1_fake_52w() -> None:
    # 250 quiet bars at ~30.0 (with one older spike to 34.0), then 3-day surge to 42.5 peak, followed by 2 heavy post-peak selloff days
    pre = [30.0 + (i % 3) * 0.1 for i in range(250)]
    pre[150] = 34.0
    bars = _make_bars(pre, base_vol=100_000.0)
    # Manually append 3-day impulse + 2-day post-peak selloff with huge volume
    cur = date.fromisoformat(bars[-1].date) + timedelta(days=1)
    extra = [
        (30.2, 34.5, 30.0, 34.2, 2_000_000.0),  # impulse day 1
        (34.2, 39.0, 34.0, 38.5, 2_000_000.0),  # impulse day 2
        (38.5, 42.5, 38.0, 42.0, 2_000_000.0),  # impulse peak (total rally vol = 60L)
        (41.5, 41.8, 39.5, 40.0, 5_000_000.0),  # post-peak selloff (must NOT inflate rally churn)
        (40.0, 40.5, 38.5, 39.0, 5_000_000.0),  # post-peak selloff
    ]
    for o, h, l, c, v in extra:
        while cur.weekday() in (4, 5):
            cur += timedelta(days=1)
        bars.append(OHLCVBar(cur.isoformat(), o, h, l, c, v))
        cur += timedelta(days=1)

    # 100M shares, 10% sponsor + 65% govt => 25% free float = 250L shares
    st = compute_structure(bars, total_shares=100_000_000, sponsor_pct=10.0, govt_pct=65.0)
    assert st.free_float_lakh == pytest.approx(250.0, rel=1e-3)
    # Rally churn should reflect ~60L / 250L = 24% (not 160L / 250L = 64%!)
    assert st.rally_float_churn_pct is not None and 20.0 <= st.rally_float_churn_pct <= 30.0
    assert st.impulse_peak_high == pytest.approx(42.5, abs=0.01)

    # Day-1 fake 52W breakout: single-day spike above 35 from quiet 30 base
    day1_bars = _make_bars([30.0] * 250, base_vol=100_000.0)
    cur2 = date.fromisoformat(day1_bars[-1].date) + timedelta(days=1)
    while cur2.weekday() in (4, 5):
        cur2 += timedelta(days=1)
    day1_bars.append(OHLCVBar(cur2.isoformat(), 30.5, 36.5, 30.2, 36.0, 3_000_000.0))
    st_day1 = compute_structure(day1_bars, total_shares=50_000_000, sponsor_pct=50.0)
    assert st_day1.fake_52w_breakout_detected is True
    assert st_day1.pre_impulse_52w_high < 32.0


def test_single_tick_then_250_floor_frozen_bars_neutralizes_wilder_decay() -> None:
    # M13: 1 upward tick followed by 250 completely motionless floor-price bars must NOT yield RSI=100 or ADX=100
    bars: list[OHLCVBar] = []
    cur = date(2024, 1, 1)
    prices = [39.0, 40.0] + [40.0] * 250
    for c in prices:
        while cur.weekday() in (4, 5):
            cur += timedelta(days=1)
        bars.append(OHLCVBar(cur.isoformat(), c, c, c, c, 50_000.0))
        cur += timedelta(days=1)

    ind = compute_indicators(bars)
    assert any(d.code == "FLOOR_PRICE_FREEZE_DETECTED" for d in ind.diagnostics)
    assert ind.rsi_14 == pytest.approx(50.0, abs=0.01)
    assert ind.adx_14 == pytest.approx(0.0, abs=0.01)


def test_staircase_rally_not_truncated_and_broken_floor_strictly_above_spot() -> None:
    # Staircase rally: 5 consecutive +3.2%/day bars followed by a +5% ignition bar (total > +22%)
    base = [30.0] * 250
    staircase = [30.96, 31.95, 32.97, 34.03, 35.12, 36.88]
    bars = _make_bars(base + staircase, base_vol=100_000.0)
    st = compute_structure(bars)
    assert st.impulse_sessions >= 5
    assert st.impulse_gain_pct >= 20.0
    assert st.fake_52w_breakout_detected is True
    assert st.pre_impulse_52w_high < 31.0
