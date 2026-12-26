"""Converged technical indicators with Myopia Gate #1 and DSE floor-price freeze safety."""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..contracts import Diagnostic, DiagnosticSeverity, IndicatorBundle, OHLCVBar

MIN_CONVERGED_BARS = 250
HARD_MIN_BARS = 20


def _wilder_rma(values: np.ndarray, period: int) -> np.ndarray:
    """Standard Wilder smoothing seeded with the simple mean of the first `period` valid points."""
    n = len(values)
    out = np.full(n, np.nan, dtype=float)
    valid = np.where(~np.isnan(values))[0]
    if len(valid) < period:
        return out
    seed_end = valid[period - 1]
    out[seed_end] = float(np.mean(values[valid[:period]]))
    for i in range(seed_end + 1, n):
        if np.isnan(values[i]):
            out[i] = out[i - 1]
        else:
            out[i] = (out[i - 1] * (period - 1) + values[i]) / period
    return out


def _safe_last(series: pd.Series | np.ndarray) -> float | None:
    if len(series) == 0:
        return None
    val = series.iloc[-1] if isinstance(series, pd.Series) else series[-1]
    if val is None or (isinstance(val, (float, np.floating)) and np.isnan(val)):
        return None
    return round(float(val), 4)


def wilder_series(df: pd.DataFrame) -> tuple[np.ndarray, ...]:
    """Full-length RSI, ATR, directional indicators and ADX with a common seed."""
    c, h, l = df["close"], df["high"], df["low"]
    # Wilder RSI(14) — flat zero-gain/zero-loss bars yield neutral 50.0 (never 100.0)
    delta = c.diff().to_numpy(dtype=float, copy=True)
    up = np.where(np.isnan(delta), np.nan, np.maximum(delta, 0.0))
    dn = np.where(np.isnan(delta), np.nan, np.maximum(-delta, 0.0))
    avg_up = _wilder_rma(up, 14)
    avg_dn = _wilder_rma(dn, 14)
    with np.errstate(divide="ignore", invalid="ignore"):
        both_zero = (avg_up == 0.0) & (avg_dn == 0.0)
        only_up = (avg_up > 0.0) & (avg_dn == 0.0)
        rs = avg_up / np.where(avg_dn == 0.0, np.nan, avg_dn)
        rsi_arr = np.where(
            np.isnan(avg_up) | np.isnan(avg_dn),
            np.nan,
            np.where(both_zero, 50.0, np.where(only_up, 100.0, 100.0 - (100.0 / (1.0 + rs)))),
        )

    # Wilder ATR(14) & ADX(14) — flat floor-price bars (atr == 0) yield +DI=0, -DI=0, DX=0
    prev_c = c.shift(1)
    tr = pd.concat([h - l, (h - prev_c).abs(), (l - prev_c).abs()], axis=1).max(axis=1).to_numpy(dtype=float, copy=True)
    tr[0] = np.nan
    up_move = (h - h.shift(1)).to_numpy(dtype=float, copy=True)
    dn_move = (l.shift(1) - l).to_numpy(dtype=float, copy=True)
    plus_dm = np.where(np.isnan(up_move), np.nan, np.where((up_move > dn_move) & (up_move > 0), up_move, 0.0))
    minus_dm = np.where(np.isnan(dn_move), np.nan, np.where((dn_move > up_move) & (dn_move > 0), dn_move, 0.0))

    atr_arr = _wilder_rma(tr, 14)
    smooth_pdm = _wilder_rma(plus_dm, 14)
    smooth_mdm = _wilder_rma(minus_dm, 14)
    with np.errstate(divide="ignore", invalid="ignore"):
        pdi_arr = np.where(
            np.isnan(atr_arr),
            np.nan,
            np.where(atr_arr == 0.0, 0.0, 100.0 * smooth_pdm / atr_arr),
        )
        mdi_arr = np.where(
            np.isnan(atr_arr),
            np.nan,
            np.where(atr_arr == 0.0, 0.0, 100.0 * smooth_mdm / atr_arr),
        )
        di_sum = pdi_arr + mdi_arr
        dx_arr = np.where(
            np.isnan(di_sum),
            np.nan,
            np.where(di_sum == 0.0, 0.0, 100.0 * np.abs(pdi_arr - mdi_arr) / di_sum),
        )
    adx_arr = _wilder_rma(dx_arr, 14)

    return rsi_arr, atr_arr, pdi_arr, mdi_arr, adx_arr


def market_features(df: pd.DataFrame) -> pd.DataFrame:
    """Historical features for screening and point-in-time strategy simulations."""
    out = df.copy()
    rsi, atr, _, _, adx = wilder_series(df)
    out["rsi14"], out["atr14"], out["adx14"] = rsi, atr, adx
    for length in (20, 50, 200):
        out[f"sma{length}"] = df.close.rolling(length).mean()
    out["std20"] = df.close.rolling(20).std()
    out["bb_up"] = out.sma20 + 2 * out.std20
    out["bb_lo"] = out.sma20 - 2 * out.std20
    out["bb_width"] = 4 * out.std20 / out.sma20.replace(0, np.nan)
    v = df.volume.fillna(0)
    out["vol20"] = v.rolling(20).mean()
    out["rel_vol"] = v / out.vol20.replace(0, np.nan)
    frozen = ((df.high - df.low).rolling(14).max().lt(1e-6) &
              (df.close.rolling(14).max() - df.close.rolling(14).min()).lt(1e-6)) | (atr < df.close * 1e-5)
    out.loc[frozen, ["rsi14", "atr14", "adx14"]] = [50., 0., 0.]
    return out


def compute_indicators(bars: list[OHLCVBar]) -> IndicatorBundle:
    """Compute converged full-history indicators and enforce Myopia Gate #1.

    Handles DSE floor-price freeze periods (where high == low == close across many sessions):
    - When both gains and losses are 0.0, RSI(14) = 50.0 and MFI(14) = 50.0 (neutral, never 100.0).
    - When ATR == 0.0, +DI = 0.0, -DI = 0.0, and DX = 0.0 so ADX(14) converges cleanly (never NaN).
    """
    if len(bars) < HARD_MIN_BARS:
        raise ValueError(f"Need at least {HARD_MIN_BARS} daily bars to compute indicators; got {len(bars)}")

    diagnostics: list[Diagnostic] = []
    n = len(bars)
    myopia_passed = n >= MIN_CONVERGED_BARS
    if not myopia_passed:
        diagnostics.append(
            Diagnostic(
                code="MYOPIA_SHORT_HISTORY",
                severity=DiagnosticSeverity.WARNING,
                message=(
                    f"Only {n} daily bars available (< {MIN_CONVERGED_BARS}). "
                    "Doubly-smoothed ADX(14), MACD, and SMA(200) may be distorted or unavailable."
                ),
                remediation="Backfill >= 1,200 daily bars before making final trend-strength judgments.",
            )
        )

    df = pd.DataFrame(
        {
            "open": [b.open for b in bars],
            "high": [b.high for b in bars],
            "low": [b.low for b in bars],
            "close": [b.close for b in bars],
            "volume": [b.volume for b in bars],
        }
    )
    c = df["close"]
    h = df["high"]
    l = df["low"]
    v = df["volume"]

    rsi_arr, atr_arr, pdi_arr, mdi_arr, adx_arr = wilder_series(df)

    # Stochastic (14, 3, 3) & Williams %R(14)
    ll14 = l.rolling(14).min()
    hh14 = h.rolling(14).max()
    rng14 = (hh14 - ll14).replace(0.0, np.nan)
    raw_k = 100.0 * (c - ll14) / rng14
    stoch_k = raw_k.rolling(3).mean()
    stoch_d = stoch_k.rolling(3).mean()
    williams_r = -100.0 * (hh14 - c) / rng14

    # CCI(20)
    tp = (h + l + c) / 3.0
    sma_tp = tp.rolling(20).mean()
    mad_tp = tp.rolling(20).apply(lambda x: float(np.mean(np.abs(x - np.mean(x)))), raw=True)
    cci_20 = (tp - sma_tp) / (0.015 * mad_tp.replace(0.0, np.nan))

    # MFI(14) — flat zero-flow bars yield neutral 50.0 (never 100.0)
    rmf = tp * v
    tp_prev = tp.shift(1)
    pos_mf = pd.Series(np.where(tp > tp_prev, rmf, 0.0))
    neg_mf = pd.Series(np.where(tp < tp_prev, rmf, 0.0))
    pmf14 = pos_mf.rolling(14).sum().to_numpy(dtype=float)
    nmf14 = neg_mf.rolling(14).sum().to_numpy(dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        mfi_both_zero = (pmf14 == 0.0) & (nmf14 == 0.0)
        mfi_only_pos = (pmf14 > 0.0) & (nmf14 == 0.0)
        mfi_arr = np.where(
            np.isnan(pmf14) | np.isnan(nmf14),
            np.nan,
            np.where(
                mfi_both_zero,
                50.0,
                np.where(mfi_only_pos, 100.0, 100.0 - 100.0 / (1.0 + pmf14 / np.where(nmf14 == 0.0, np.nan, nmf14))),
            ),
        )

    # MACD(12, 26, 9)
    ema12 = c.ewm(span=12, adjust=False).mean()
    ema26 = c.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    macd_sig = macd.ewm(span=9, adjust=False).mean()
    macd_hist = macd - macd_sig

    # SMAs & EMAs
    sma5 = c.rolling(5).mean()
    sma10 = c.rolling(10).mean()
    sma20 = c.rolling(20).mean()
    sma50 = c.rolling(50).mean()
    sma100 = c.rolling(100).mean()
    sma200 = c.rolling(200).mean()
    ema9 = c.ewm(span=9, adjust=False).mean()
    ema20 = c.ewm(span=20, adjust=False).mean()
    ema200 = c.ewm(span=200, adjust=False).mean() if n >= 200 else pd.Series([np.nan] * n)

    # Bollinger Bands (20, 2, population std matching TradingView)
    std20 = c.rolling(20).std(ddof=0)
    bb_upper = sma20 + 2.0 * std20
    bb_lower = sma20 - 2.0 * std20

    # Chaikin Money Flow (20)
    hl_span = (h - l).replace(0.0, np.nan)
    mfv = (((c - l) - (h - c)) / hl_span).fillna(0.0) * v
    cmf_20 = mfv.rolling(20).sum() / v.rolling(20).sum().replace(0.0, np.nan)

    close_now = float(c.iloc[-1])

    # Detect DSE floor-price freeze / extreme illiquidity (>= 10 recent motionless bars or vanished ATR)
    # Prevents Wilder ratio decay artifacts (e.g., 1 upward tick followed by 250 frozen bars yielding RSI=100, ADX=100)
    recent_tail = df.iloc[max(0, n - 14) :]
    recent_range = float((recent_tail["high"] - recent_tail["low"]).max()) if not recent_tail.empty else 0.0
    recent_close_span = float(recent_tail["close"].max() - recent_tail["close"].min()) if not recent_tail.empty else 0.0
    last_atr_val = float(atr_arr[-1]) if (len(atr_arr) > 0 and not np.isnan(atr_arr[-1])) else 0.0
    floor_frozen = (recent_range < 1e-6 and recent_close_span < 1e-6) or (
        close_now > 0 and last_atr_val < 1e-5 * close_now
    )
    if floor_frozen:
        diagnostics.append(
            Diagnostic(
                code="FLOOR_PRICE_FREEZE_DETECTED",
                severity=DiagnosticSeverity.CRITICAL,
                message=(
                    "Recent sessions show zero price movement (floor-price freeze or illiquid suspension). "
                    "Trend/momentum oscillators neutralized (RSI=50, ADX=0) to prevent Wilder decay artifacts."
                ),
            )
        )
        rsi_arr[-1] = 50.0
        mfi_arr[-1] = 50.0
        pdi_arr[-1] = 0.0
        mdi_arr[-1] = 0.0
        adx_arr[-1] = 0.0
        atr_arr[-1] = 0.0
    raw_ret_6d = (close_now / float(c.iloc[-7]) - 1.0) * 100.0 if n >= 7 and float(c.iloc[-7]) > 0 else None
    ret_6d = round(raw_ret_6d, 2) if raw_ret_6d is not None else None
    ret_20d = round((close_now / float(c.iloc[-21]) - 1.0) * 100.0, 2) if n >= 21 and float(c.iloc[-21]) > 0 else None

    raw_sma20 = float(sma20.iloc[-1]) if (len(sma20) > 0 and not np.isnan(sma20.iloc[-1])) else None
    raw_sma50 = float(sma50.iloc[-1]) if (len(sma50) > 0 and not np.isnan(sma50.iloc[-1])) else None
    raw_sma200 = float(sma200.iloc[-1]) if (len(sma200) > 0 and not np.isnan(sma200.iloc[-1])) else None
    raw_rsi = float(rsi_arr[-1]) if (len(rsi_arr) > 0 and not np.isnan(rsi_arr[-1])) else None

    sma20_v = _safe_last(sma20)
    sma200_v = _safe_last(sma200)
    raw_ext20 = (close_now / raw_sma20 - 1.0) * 100.0 if (raw_sma20 is not None and raw_sma20 > 0) else None
    ext20 = round(raw_ext20, 2) if raw_ext20 is not None else None
    ext200 = round((close_now / raw_sma200 - 1.0) * 100.0, 2) if (raw_sma200 is not None and raw_sma200 > 0) else None

    rally_vol_mult: float | None = None
    if n >= 26:
        recent6_vol = float(v.iloc[-6:].mean())
        prior20_vol = float(v.iloc[-26:-6].mean())
        if prior20_vol > 0:
            rally_vol_mult = round(recent6_vol / prior20_vol, 2)

    return IndicatorBundle(
        bars_used=n,
        myopia_passed=myopia_passed,
        close=round(close_now, 2),
        ret_6d_pct=ret_6d,
        ret_20d_pct=ret_20d,
        rsi_14=_safe_last(rsi_arr),
        stoch_k=_safe_last(stoch_k),
        stoch_d=_safe_last(stoch_d),
        williams_r_14=_safe_last(williams_r),
        cci_20=_safe_last(cci_20),
        mfi_14=_safe_last(mfi_arr),
        macd=_safe_last(macd),
        macd_signal=_safe_last(macd_sig),
        macd_hist=_safe_last(macd_hist),
        sma_5=_safe_last(sma5),
        sma_10=_safe_last(sma10),
        sma_20=sma20_v,
        sma_50=_safe_last(sma50),
        sma_100=_safe_last(sma100),
        sma_200=sma200_v,
        ema_9=_safe_last(ema9),
        ema_20=_safe_last(ema20),
        ema_200=_safe_last(ema200),
        adx_14=_safe_last(adx_arr),
        plus_di_14=_safe_last(pdi_arr),
        minus_di_14=_safe_last(mdi_arr),
        atr_14=_safe_last(atr_arr),
        bb_upper_20=_safe_last(bb_upper),
        bb_lower_20=_safe_last(bb_lower),
        cmf_20=_safe_last(cmf_20),
        ext_above_sma20_pct=ext20,
        ext_above_sma200_pct=ext200,
        rally_vol_multiple_vs_20d=rally_vol_mult,
        diagnostics=tuple(diagnostics),
        raw_close=close_now,
        raw_rsi_14=raw_rsi,
        raw_ret_6d_pct=raw_ret_6d,
        raw_ext_above_sma20_pct=raw_ext20,
        raw_sma_20=raw_sma20,
        raw_sma_50=raw_sma50,
        raw_sma_200=raw_sma200,
    )
