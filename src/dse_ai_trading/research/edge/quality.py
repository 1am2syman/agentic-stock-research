"""Causal, vectorized cross-sectional quality scoring for DSE base accumulation setups."""

from __future__ import annotations

import numpy as np
import pandas as pd

from .filters import (
    MIN_FILTER_VALUE,
    REQUIRED_FEATURE_COLUMNS,
    _as_bool_array,
    _index_sessions,
    _normalize_date_series,
    _rolling_by_ticker,
    _shift_by_ticker,
    filters,
)

QUALITY_COLUMNS = ("base", "ac", "ar", "cr", "acr", "score")
NEUTRAL_RANK = 0.5


def _empty_output(index: pd.Index) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "base": pd.Series(dtype=bool, index=index),
            "ac": pd.Series(dtype=bool, index=index),
            "ar": pd.Series(dtype=bool, index=index),
            "cr": pd.Series(dtype=bool, index=index),
            "acr": pd.Series(dtype=bool, index=index),
            "score": pd.Series(dtype="float64", index=index),
        },
        index=index,
    )


def _cross_sectional_rank(
    values: np.ndarray,
    dates: pd.Series,
    base: np.ndarray,
) -> np.ndarray:
    """Rank finite values ascending (pct, average ties) among same-day base rows.

    Missing components on base rows receive ``NEUTRAL_RANK`` (0.5); non-base rows stay NaN.
    """
    masked = pd.Series(
        np.where(base & np.isfinite(values), values, np.nan),
        index=dates.index,
        dtype="float64",
    )
    ranked = (
        masked.groupby(dates, sort=False)
        .rank(method="average", ascending=True, pct=True)
        .to_numpy(dtype="float64")
    )
    return np.where(base, np.where(np.isfinite(ranked), ranked, NEUTRAL_RANK), np.nan)


def quality(features: pd.DataFrame, index: pd.DataFrame) -> pd.DataFrame:
    """Compute filter combinations and equal-weight cross-sectional quality score.

    Parameters
    ----------
    features:
        Output of :func:`dse_ai_trading.research.edge.signals.signals` merged with
        daily OHLCV on ``date`` and ``ticker`` (rows may be in any order).
    index:
        DSEX daily DataFrame indexed by a ``DatetimeIndex`` with a ``close`` column.

    Returns
    -------
    pd.DataFrame
        DataFrame sharing ``features.index`` with bool columns ``base``, ``ac``,
        ``ar``, ``cr``, ``acr`` and float64 column ``score`` (NaN outside ``base``).
    """
    flt = filters(features, index)
    if features.empty:
        return _empty_output(features.index)

    orig_index = features.index
    work = features.loc[:, list(REQUIRED_FEATURE_COLUMNS)].copy()
    work["_orig_pos"] = np.arange(len(work), dtype=np.int64)
    work["_valid_ticker"] = work["ticker"].notna().to_numpy(dtype=bool)
    work["date"] = _normalize_date_series(work["date"])
    work["ticker"] = work["ticker"].astype(str)
    for col in ("high", "low", "close", "volume", "value", "resistance"):
        work[col] = pd.to_numeric(work[col], errors="coerce").astype("float64")
    work["accumulation"] = _as_bool_array(work["accumulation"])
    work["eligible"] = _as_bool_array(work["eligible"])

    work = work.sort_values(
        ["ticker", "date", "_orig_pos"], kind="mergesort"
    ).reset_index(drop=True)

    ticker = work["ticker"]
    valid_key = work["_valid_ticker"].to_numpy(dtype=bool) & work[
        "date"
    ].notna().to_numpy(dtype=bool)
    high = work["high"].to_numpy(dtype="float64")
    low = work["low"].to_numpy(dtype="float64")
    close = work["close"].to_numpy(dtype="float64")
    volume = work["volume"].to_numpy(dtype="float64")
    value = work["value"].to_numpy(dtype="float64")
    resistance = work["resistance"].to_numpy(dtype="float64")
    accumulation = work["accumulation"].to_numpy(dtype=bool)
    eligible = work["eligible"].to_numpy(dtype=bool)

    base = (
        valid_key
        & eligible
        & np.isfinite(value)
        & (value >= MIN_FILTER_VALUE)
        & accumulation
    )

    # Component 1 (absorption quality): close location in positive bar range - |high/res - 1| * 10
    bar_range = high - low
    valid_a = (
        np.isfinite(high)
        & np.isfinite(low)
        & np.isfinite(close)
        & np.isfinite(resistance)
        & (bar_range > 0.0)
        & (resistance > 0.0)
    )
    safe_range = np.where(bar_range > 0.0, bar_range, np.nan)
    safe_res = np.where(resistance > 0.0, resistance, np.nan)
    comp_a = np.where(
        valid_a,
        (close - low) / safe_range - np.abs(high / safe_res - 1.0) * 10.0,
        np.nan,
    )

    # Component 2 (contraction quality): -(mean volume last 5 / preceding nonoverlapping 15)
    valid_volume = np.isfinite(volume) & (volume >= 0.0)
    vol_clean = pd.Series(
        np.where(valid_volume, volume, np.nan),
        index=work.index,
        dtype="float64",
    )
    vol_mean5 = _rolling_by_ticker(vol_clean, ticker, 5).to_numpy(dtype="float64")
    vol_mean15 = _rolling_by_ticker(vol_clean, ticker, 15)
    prev_vol_mean15 = _shift_by_ticker(vol_mean15, ticker, 5).to_numpy(dtype="float64")
    valid_c = (
        np.isfinite(vol_mean5) & np.isfinite(prev_vol_mean15) & (prev_vol_mean15 > 0.0)
    )
    safe_prev15 = np.where(prev_vol_mean15 > 0.0, prev_vol_mean15, np.nan)
    comp_c = np.where(valid_c, -(vol_mean5 / safe_prev15), np.nan)

    # Component 3 (relative strength): 20 exact DSEX session stock return - matching DSEX return
    valid_close = np.isfinite(close) & (close > 0.0)
    sessions = _index_sessions(index, work["date"].dtype)
    if sessions.empty:
        comp_r = np.full(len(work), np.nan, dtype="float64")
    else:
        prev20_date = work["date"].map(sessions["prev20_date"])
        dsex_ret20 = work["date"].map(sessions["dsex_ret20"]).to_numpy(dtype="float64")
        keyed = (
            pd.DataFrame(
                {
                    "ticker": work["ticker"].to_numpy(),
                    "date": work["date"].to_numpy(),
                    "close": np.where(valid_close, close, np.nan),
                }
            )
            .loc[valid_key]
            .drop_duplicates(subset=["ticker", "date"], keep="last")
        )
        close_lookup = pd.Series(
            keyed["close"].to_numpy(dtype="float64"),
            index=pd.MultiIndex.from_arrays([keyed["ticker"], keyed["date"]]),
        )
        has_prev20 = prev20_date.notna().to_numpy(dtype=bool)
        prev20_keys = pd.MultiIndex.from_arrays([work["ticker"], prev20_date])
        prev20_close = np.where(
            has_prev20,
            close_lookup.reindex(prev20_keys).to_numpy(dtype="float64"),
            np.nan,
        )
        safe_prev20_close = np.where(
            np.isfinite(prev20_close) & (prev20_close > 0.0), prev20_close, np.nan
        )
        stock_ret20 = np.where(valid_close, close / safe_prev20_close - 1.0, np.nan)
        comp_r = np.where(
            has_prev20 & np.isfinite(stock_ret20) & np.isfinite(dsex_ret20),
            stock_ret20 - dsex_ret20,
            np.nan,
        )

    rank_a = _cross_sectional_rank(comp_a, work["date"], base)
    rank_c = _cross_sectional_rank(comp_c, work["date"], base)
    rank_r = _cross_sectional_rank(comp_r, work["date"], base)
    score = np.where(base, (rank_a + rank_c + rank_r) / 3.0, np.nan)

    order = np.argsort(work["_orig_pos"].to_numpy(dtype=np.int64), kind="mergesort")
    base_orig = base[order]
    score_orig = score[order]

    a_orig = flt["absorption"].to_numpy(dtype=bool)
    c_orig = flt["contraction"].to_numpy(dtype=bool)
    r_orig = flt["strength"].to_numpy(dtype=bool)

    return pd.DataFrame(
        {
            "base": base_orig,
            "ac": base_orig & a_orig & c_orig,
            "ar": base_orig & a_orig & r_orig,
            "cr": base_orig & c_orig & r_orig,
            "acr": base_orig & a_orig & c_orig & r_orig,
            "score": score_orig,
        },
        index=orig_index,
    )
