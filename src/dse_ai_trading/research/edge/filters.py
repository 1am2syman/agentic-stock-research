"""Causal, vectorized entry filters layered on top of DSE accumulation signals."""

from __future__ import annotations

import numpy as np
import pandas as pd

FILTER_COLUMNS = (
    "absorption",
    "turnover",
    "contraction",
    "strength",
    "breakout",
)
REQUIRED_FEATURE_COLUMNS = (
    "date",
    "ticker",
    "high",
    "low",
    "close",
    "volume",
    "accumulation",
    "eligible",
    "value",
    "resistance",
    "rvol",
)

MIN_FILTER_VALUE = 7_000_000.0
RESISTANCE_BAND_PCT = 0.01
CONTRACTION_RATIO = 0.80
MIN_BREAKOUT_RVOL = 1.5
STRENGTH_SESSIONS = 20


def _empty_output(index: pd.Index) -> pd.DataFrame:
    return pd.DataFrame(
        {col: pd.Series(dtype=bool, index=index) for col in FILTER_COLUMNS},
        index=index,
    )


def _normalize_date_series(values: pd.Series) -> pd.Series:
    dates = pd.to_datetime(values)
    if dates.dt.tz is not None:
        dates = dates.dt.tz_localize(None)
    return dates.dt.normalize()


def _normalize_date_index(
    idx: pd.Index, target_dtype: np.dtype | pd.api.extensions.ExtensionDtype
) -> pd.DatetimeIndex:
    if not isinstance(idx, pd.DatetimeIndex):
        raise TypeError("index must be indexed by a DatetimeIndex")
    dates = idx.tz_localize(None) if idx.tz is not None else idx
    dates = dates.normalize()
    if dates.dtype != target_dtype:
        dates = dates.astype(target_dtype)
    return pd.DatetimeIndex(dates)


def _as_bool_array(series: pd.Series) -> np.ndarray:
    return series.astype("boolean").fillna(False).to_numpy(dtype=bool)


def _index_sessions(
    index: pd.DataFrame,
    target_dtype: np.dtype | pd.api.extensions.ExtensionDtype,
) -> pd.DataFrame:
    if index is None or index.empty:
        return pd.DataFrame(
            {
                "prev1_date": pd.Series(dtype=target_dtype),
                "prev20_date": pd.Series(dtype=target_dtype),
                "dsex_ret20": pd.Series(dtype="float64"),
            },
            index=pd.DatetimeIndex(pd.Series(dtype=target_dtype), name="date"),
        )
    if "close" not in index.columns:
        raise ValueError("index must contain a 'close' column")

    dates = _normalize_date_index(index.index, target_dtype)
    close = pd.to_numeric(index["close"], errors="coerce").to_numpy(dtype="float64")
    idx_df = (
        pd.DataFrame({"date": dates, "close": close})
        .dropna(subset=["date"])
        .sort_values("date", kind="mergesort")
        .drop_duplicates(subset=["date"], keep="last")
        .reset_index(drop=True)
    )

    c = idx_df["close"].where(idx_df["close"] > 0.0, np.nan)
    prev20_c = c.shift(STRENGTH_SESSIONS)
    dsex_ret20 = np.where(
        np.isfinite(c) & np.isfinite(prev20_c) & (prev20_c > 0.0),
        c / prev20_c - 1.0,
        np.nan,
    )

    return pd.DataFrame(
        {
            "prev1_date": idx_df["date"].shift(1).to_numpy(),
            "prev20_date": idx_df["date"].shift(STRENGTH_SESSIONS).to_numpy(),
            "dsex_ret20": dsex_ret20.astype("float64"),
        },
        index=pd.DatetimeIndex(idx_df["date"], name="date"),
    )


def _rolling_by_ticker(
    series: pd.Series,
    ticker: pd.Series,
    window: int,
) -> pd.Series:
    return (
        series.groupby(ticker, sort=False)
        .rolling(window, min_periods=window)
        .mean()
        .droplevel(0)
    )


def _shift_by_ticker(series: pd.Series, ticker: pd.Series, periods: int) -> pd.Series:
    return series.groupby(ticker, sort=False).shift(periods)


def filters(features: pd.DataFrame, index: pd.DataFrame) -> pd.DataFrame:
    """Compute causal DSE accumulation filters aligned to ``features.index``.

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
        Boolean DataFrame sharing ``features.index`` with columns ``absorption``,
        ``turnover``, ``contraction``, ``strength``, and ``breakout``.
    """
    missing = [col for col in REQUIRED_FEATURE_COLUMNS if col not in features.columns]
    if missing:
        raise ValueError(f"features is missing required columns: {missing}")

    if features.empty:
        if index is not None and not index.empty:
            if not isinstance(index.index, pd.DatetimeIndex):
                raise TypeError("index must be indexed by a DatetimeIndex")
            if "close" not in index.columns:
                raise ValueError("index must contain a 'close' column")
        return _empty_output(features.index)

    orig_index = features.index
    work = features.loc[:, list(REQUIRED_FEATURE_COLUMNS)].copy()
    work["_orig_pos"] = np.arange(len(work), dtype=np.int64)
    work["_valid_ticker"] = work["ticker"].notna().to_numpy(dtype=bool)
    work["date"] = _normalize_date_series(work["date"])
    work["ticker"] = work["ticker"].astype(str)
    for col in ("high", "low", "close", "volume", "value", "resistance", "rvol"):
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
    rvol = work["rvol"].to_numpy(dtype="float64")
    accumulation = work["accumulation"].to_numpy(dtype=bool)
    eligible = work["eligible"].to_numpy(dtype=bool)

    liquid_eligible = (
        valid_key & eligible & np.isfinite(value) & (value >= MIN_FILTER_VALUE)
    )
    base = accumulation & liquid_eligible

    # 1. absorption: high within 1% below/above prior resistance & close in upper third of positive range
    bar_range = high - low
    absorption = (
        base
        & np.isfinite(resistance)
        & (resistance > 0.0)
        & np.isfinite(high)
        & np.isfinite(low)
        & np.isfinite(close)
        & (high >= resistance * (1.0 - RESISTANCE_BAND_PCT))
        & (high <= resistance * (1.0 + RESISTANCE_BAND_PCT))
        & (bar_range > 0.0)
        & (close <= high)
        & (3.0 * (close - low) >= 2.0 * bar_range)
    )

    # 2. turnover: mean(close * volume) over last 3 bars > prior nonoverlapping 10-bar mean
    valid_close = np.isfinite(close) & (close > 0.0)
    valid_volume = np.isfinite(volume) & (volume >= 0.0)
    bar_turnover = pd.Series(
        np.where(valid_close & valid_volume, close * volume, np.nan),
        index=work.index,
        dtype="float64",
    )
    turnover_mean3 = _rolling_by_ticker(bar_turnover, ticker, 3).to_numpy(
        dtype="float64"
    )
    turnover_mean10 = _rolling_by_ticker(bar_turnover, ticker, 10)
    prev_turnover_mean10 = _shift_by_ticker(turnover_mean10, ticker, 3).to_numpy(
        dtype="float64"
    )
    turnover = (
        base
        & np.isfinite(turnover_mean3)
        & np.isfinite(prev_turnover_mean10)
        & (turnover_mean3 > prev_turnover_mean10)
    )

    # 3. contraction: mean volume over last 5 bars < 80% of prior nonoverlapping 15-bar mean
    vol_clean = pd.Series(
        np.where(valid_volume, volume, np.nan),
        index=work.index,
        dtype="float64",
    )
    vol_mean5 = _rolling_by_ticker(vol_clean, ticker, 5).to_numpy(dtype="float64")
    vol_mean15 = _rolling_by_ticker(vol_clean, ticker, 15)
    prev_vol_mean15 = _shift_by_ticker(vol_mean15, ticker, 5).to_numpy(dtype="float64")
    contraction = (
        base
        & np.isfinite(vol_mean5)
        & np.isfinite(prev_vol_mean15)
        & (prev_vol_mean15 > 0.0)
        & (vol_mean5 < CONTRACTION_RATIO * prev_vol_mean15)
    )

    # Exact DSEX session calendar lookups (no missing-day shortcuts)
    sessions = _index_sessions(index, work["date"].dtype)
    if sessions.empty:
        strength = np.zeros(len(work), dtype=bool)
        breakout = np.zeros(len(work), dtype=bool)
    else:
        prev1_date = work["date"].map(sessions["prev1_date"])
        prev20_date = work["date"].map(sessions["prev20_date"])
        dsex_ret20 = work["date"].map(sessions["dsex_ret20"]).to_numpy(dtype="float64")

        # Per-(ticker, date) lookup table for exact session matching (exclude invalid keys)
        keyed = (
            pd.DataFrame(
                {
                    "ticker": work["ticker"].to_numpy(),
                    "date": work["date"].to_numpy(),
                    "close": np.where(valid_close, close, np.nan),
                    "base": base,
                    "resistance": resistance,
                }
            )
            .loc[valid_key]
            .drop_duplicates(subset=["ticker", "date"], keep="last")
        )
        key_index = pd.MultiIndex.from_arrays([keyed["ticker"], keyed["date"]])
        close_lookup = pd.Series(
            keyed["close"].to_numpy(dtype="float64"), index=key_index
        )
        base_lookup = pd.Series(keyed["base"].to_numpy(dtype=bool), index=key_index)
        res_lookup = pd.Series(
            keyed["resistance"].to_numpy(dtype="float64"), index=key_index
        )

        # 4. strength: stock close return over exactly 20 DSEX sessions > matching DSEX return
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
        strength = (
            base
            & has_prev20
            & np.isfinite(stock_ret20)
            & np.isfinite(dsex_ret20)
            & (stock_ret20 > dsex_ret20)
        )

        # 5. breakout: eligible & value>=7e6 today, Base exactly 1 DSEX session ago,
        #    today close > yesterday resistance, and rvol >= 1.5
        has_prev1 = prev1_date.notna().to_numpy(dtype=bool)
        prev1_keys = pd.MultiIndex.from_arrays([work["ticker"], prev1_date])
        prev1_base = has_prev1 & base_lookup.reindex(prev1_keys).astype(
            "boolean"
        ).fillna(False).to_numpy(dtype=bool)
        prev1_res = np.where(
            has_prev1,
            res_lookup.reindex(prev1_keys).to_numpy(dtype="float64"),
            np.nan,
        )
        breakout = (
            liquid_eligible
            & prev1_base
            & valid_close
            & np.isfinite(prev1_res)
            & (prev1_res > 0.0)
            & (close > prev1_res)
            & np.isfinite(rvol)
            & (rvol >= MIN_BREAKOUT_RVOL)
        )

    # Restore exact caller row order and index
    order = np.argsort(work["_orig_pos"].to_numpy(dtype=np.int64), kind="mergesort")
    return pd.DataFrame(
        {
            "absorption": absorption[order],
            "turnover": turnover[order],
            "contraction": contraction[order],
            "strength": strength[order],
            "breakout": breakout[order],
        },
        index=orig_index,
    )
