"""Causal, vectorized technical signals for Dhaka Stock Exchange (DSE) equities."""

from __future__ import annotations

import numpy as np
import pandas as pd

REQUIRED_BAR_COLUMNS = ("date", "ticker", "open", "high", "low", "close", "volume")
OUTPUT_COLUMNS = (
    "date",
    "ticker",
    "sector",
    "regime",
    "leading",
    "eligible",
    "rvol",
    "atr",
    "support",
    "resistance",
    "value",
    "accumulation",
    "range_bounce",
    "expansion",
    "reclaim",
    "rotation",
    "continuation",
)
SIGNAL_COLUMNS = (
    "accumulation",
    "range_bounce",
    "expansion",
    "reclaim",
    "rotation",
    "continuation",
)

# Eligibility & DSE microstructure hygiene thresholds
MIN_ELIGIBLE_BARS = 120
MIN_MEDIAN_TURNOVER = 1_000_000.0  # 10 lakh BDT (0.10 Cr) median 20-bar turnover
MIN_TRADED_DAYS_20 = 15
MIN_RANGE10_PCT = 0.01  # >= 1.0% 10-bar span excludes floor-pinned flatlines
MIN_RANGE20_PCT = 0.02  # >= 2.0% 20-bar span excludes stalled tapes
MIN_MOVING_BARS_20 = 12
MIN_ATR_PCT = 0.003  # >= 0.3% daily ATR(14) excludes decayed floor freezes

# Sector relative strength
MIN_ACTIVE_PEERS = 3
UNKNOWN_SECTOR = "Unknown"


def _empty_output() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": pd.Series(dtype="datetime64[ns]"),
            "ticker": pd.Series(dtype="object"),
            "sector": pd.Series(dtype="object"),
            "regime": pd.Series(dtype="object"),
            "leading": pd.Series(dtype=bool),
            "eligible": pd.Series(dtype=bool),
            "rvol": pd.Series(dtype="float64"),
            "atr": pd.Series(dtype="float64"),
            "support": pd.Series(dtype="float64"),
            "resistance": pd.Series(dtype="float64"),
            "value": pd.Series(dtype="float64"),
            "accumulation": pd.Series(dtype=bool),
            "range_bounce": pd.Series(dtype=bool),
            "expansion": pd.Series(dtype=bool),
            "reclaim": pd.Series(dtype=bool),
            "rotation": pd.Series(dtype=bool),
            "continuation": pd.Series(dtype=bool),
        }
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


def _prepare_bars(bars: pd.DataFrame, sectors: dict[str, str]) -> pd.DataFrame:
    missing = [col for col in REQUIRED_BAR_COLUMNS if col not in bars.columns]
    if missing:
        raise ValueError(f"bars is missing required columns: {missing}")

    df = bars.loc[:, list(REQUIRED_BAR_COLUMNS)].copy()
    df["date"] = _normalize_date_series(df["date"])
    df = df.dropna(subset=["date", "ticker"])
    df["ticker"] = df["ticker"].astype(str)
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")

    # Sort deterministically and enforce strictly one row per observed (ticker, date)
    df = (
        df.sort_values(["ticker", "date"], kind="mergesort")
        .drop_duplicates(subset=["ticker", "date"], keep="last")
        .reset_index(drop=True)
    )

    clean_sectors = {
        str(k): str(v).strip()
        for k, v in (sectors or {}).items()
        if v is not None and str(v).strip() != ""
    }
    mapped = df["ticker"].map(clean_sectors)
    has_sector = mapped.notna().to_numpy(dtype=bool)
    df["_has_sector"] = has_sector
    df["sector"] = pd.Series(
        np.where(has_sector, mapped.astype(object), UNKNOWN_SECTOR),
        index=df.index,
    ).astype(df["ticker"].dtype)
    return df


def _index_features(
    index: pd.DataFrame,
    target_dtype: np.dtype | pd.api.extensions.ExtensionDtype,
) -> pd.DataFrame:
    if index is None or index.empty:
        return pd.DataFrame(
            {
                "date": pd.Series(dtype=target_dtype),
                "regime": pd.Series(dtype="object"),
                "dsex_ret20": pd.Series(dtype="float64"),
            }
        )
    if "close" not in index.columns:
        raise ValueError("index must contain a 'close' column")

    dates = _normalize_date_index(index.index, target_dtype)
    close = pd.to_numeric(index["close"], errors="coerce").to_numpy(dtype="float64")
    idx_df = (
        pd.DataFrame({"date": dates, "close": close})
        .sort_values("date", kind="mergesort")
        .drop_duplicates(subset=["date"], keep="last")
        .reset_index(drop=True)
    )

    c = idx_df["close"].where(idx_df["close"] > 0.0, np.nan)
    sma20 = c.rolling(20, min_periods=20).mean()
    sma50 = c.rolling(50, min_periods=50).mean()
    sma50_prev5 = sma50.shift(5)

    rising = (c > sma20) & (sma20 > sma50 * 1.005) & (sma50 > sma50_prev5 * 1.001)
    falling = (c < sma20) & (sma20 < sma50 * 0.995) & (sma50 < sma50_prev5 * 0.999)
    regime = np.where(rising, "rising", np.where(falling, "falling", "mixed"))

    prev20 = c.shift(20)
    dsex_ret20 = np.where(
        np.isfinite(c) & np.isfinite(prev20) & (prev20 > 0.0),
        c / prev20 - 1.0,
        np.nan,
    )

    return pd.DataFrame(
        {
            "date": idx_df["date"],
            "regime": regime,
            "dsex_ret20": dsex_ret20.astype("float64"),
        }
    )


def _attach_index_features(df: pd.DataFrame, idx_feat: pd.DataFrame) -> pd.DataFrame:
    unique_dates = pd.DataFrame({"date": np.sort(df["date"].unique())})
    if idx_feat.empty:
        aligned = unique_dates.assign(regime="mixed", dsex_ret20=np.nan)
    else:
        aligned = pd.merge_asof(
            unique_dates,
            idx_feat,
            on="date",
            direction="backward",
        )
        aligned["regime"] = aligned["regime"].fillna("mixed")

    lookup = aligned.set_index("date")
    df["regime"] = df["date"].map(lookup["regime"]).fillna("mixed")
    df["_dsex_ret20"] = df["date"].map(lookup["dsex_ret20"]).to_numpy(dtype="float64")
    return df


def _shift_by_ticker(
    series: pd.Series, ticker: pd.Series, periods: int = 1
) -> pd.Series:
    return series.groupby(ticker, sort=False).shift(periods)


def _rolling_by_ticker(
    series: pd.Series,
    ticker: pd.Series,
    window: int,
    agg: str,
) -> pd.Series:
    rolled = series.groupby(ticker, sort=False).rolling(window, min_periods=window)
    return getattr(rolled, agg)().droplevel(0)


def _compute_ticker_features(df: pd.DataFrame) -> pd.DataFrame:
    ticker = df["ticker"]
    o = df["open"].to_numpy(dtype="float64")
    h = df["high"].to_numpy(dtype="float64")
    low_price = df["low"].to_numpy(dtype="float64")
    c = df["close"].to_numpy(dtype="float64")
    v = df["volume"].to_numpy(dtype="float64")

    valid_ohlc = (
        np.isfinite(o)
        & np.isfinite(h)
        & np.isfinite(low_price)
        & np.isfinite(c)
        & (o > 0.0)
        & (low_price > 0.0)
        & (c > 0.0)
        & (h >= low_price)
    )
    valid_vol = np.isfinite(v) & (v >= 0.0)

    close_s = pd.Series(np.where(valid_ohlc, c, np.nan), index=df.index)
    high_s = pd.Series(np.where(valid_ohlc, h, np.nan), index=df.index)
    low_s = pd.Series(np.where(valid_ohlc, low_price, np.nan), index=df.index)
    vol_s = pd.Series(np.where(valid_vol, v, np.nan), index=df.index)

    bar_count = df.groupby("ticker", sort=False).cumcount() + 1
    prev_c = _shift_by_ticker(close_s, ticker, 1)

    # Wilder ATR(14) via causal per-ticker EWM (alpha = 1/14)
    prev_c_arr = prev_c.to_numpy(dtype="float64")
    hl = np.where(valid_ohlc, h - low_price, np.nan)
    hc = np.where(valid_ohlc & np.isfinite(prev_c_arr), np.abs(h - prev_c_arr), np.nan)
    lc = np.where(
        valid_ohlc & np.isfinite(prev_c_arr), np.abs(low_price - prev_c_arr), np.nan
    )
    tr_arr = np.maximum(hl, np.maximum(hc, lc))
    tr_s = pd.Series(tr_arr, index=df.index)

    atr = (
        tr_s.groupby(ticker, sort=False)
        .ewm(alpha=1.0 / 14.0, adjust=False, min_periods=14)
        .mean()
        .droplevel(0)
    )
    hl_s = pd.Series(hl, index=df.index)
    max_hl14 = _rolling_by_ticker(hl_s, ticker, 14, "max")
    close_span14 = _rolling_by_ticker(close_s, ticker, 14, "max") - _rolling_by_ticker(
        close_s, ticker, 14, "min"
    )
    strictly_frozen14 = (max_hl14 < 1e-9) & (close_span14 < 1e-9)
    atr = atr.where(~strictly_frozen14, 0.0)

    # Prior 20-bar volume, support, resistance
    vol_mean20 = _rolling_by_ticker(vol_s, ticker, 20, "mean")
    prior_vol20 = _shift_by_ticker(vol_mean20, ticker, 1)
    safe_prior_vol20 = prior_vol20.where(prior_vol20 > 0.0, np.nan)
    rvol = pd.Series(
        np.where(valid_vol, v / safe_prior_vol20.to_numpy(dtype="float64"), np.nan),
        index=df.index,
        dtype="float64",
    )

    low20 = _rolling_by_ticker(low_s, ticker, 20, "min")
    high20 = _rolling_by_ticker(high_s, ticker, 20, "max")
    support = _shift_by_ticker(low20, ticker, 1)
    resistance = _shift_by_ticker(high20, ticker, 1)

    # 20-bar median turnover (BDT)
    turnover = pd.Series(
        np.where(valid_ohlc & valid_vol, c * v, np.nan),
        index=df.index,
        dtype="float64",
    )
    value = _rolling_by_ticker(turnover, ticker, 20, "median")
    prior_value = _shift_by_ticker(value, ticker, 1)

    # Moving averages, multi-horizon returns, and range/volatility features
    sma20 = _rolling_by_ticker(close_s, ticker, 20, "mean")
    sma50 = _rolling_by_ticker(close_s, ticker, 50, "mean")

    c_shift5 = _shift_by_ticker(close_s, ticker, 5)
    c_shift20 = _shift_by_ticker(close_s, ticker, 20)
    c_shift60 = _shift_by_ticker(close_s, ticker, 60)

    ret1 = close_s / prev_c - 1.0
    ret5 = close_s / c_shift5 - 1.0
    ret20 = close_s / c_shift20 - 1.0
    ret60 = close_s / c_shift60 - 1.0

    high5 = _rolling_by_ticker(high_s, ticker, 5, "max")
    low5 = _rolling_by_ticker(low_s, ticker, 5, "min")
    range5 = high5 - low5
    tr5 = _rolling_by_ticker(tr_s, ticker, 5, "mean")

    high10 = _rolling_by_ticker(high_s, ticker, 10, "max")
    low10 = _rolling_by_ticker(low_s, ticker, 10, "min")
    range10_pct = (high10 - low10) / close_s
    range20_cur_pct = (high20 - low20) / close_s
    close10_span = _rolling_by_ticker(close_s, ticker, 10, "max") - _rolling_by_ticker(
        close_s, ticker, 10, "min"
    )

    moving_bar = pd.Series(
        (
            valid_ohlc
            & (
                (h > low_price + 1e-9)
                | (np.isfinite(prev_c_arr) & (np.abs(c - prev_c_arr) > 1e-9))
            )
        ).astype("float64"),
        index=df.index,
    )
    moving_bars_20 = _rolling_by_ticker(moving_bar, ticker, 20, "sum")

    traded_bar = pd.Series((valid_vol & (v > 0.0)).astype("float64"), index=df.index)
    traded_bars_20 = _rolling_by_ticker(traded_bar, ticker, 20, "sum")

    recent_liquidity = (
        (value >= MIN_MEDIAN_TURNOVER)
        & (traded_bars_20 >= MIN_TRADED_DAYS_20)
        & valid_vol
        & (v > 0.0)
    )
    floor_hygiene = (
        (range10_pct >= MIN_RANGE10_PCT)
        & (range20_cur_pct >= MIN_RANGE20_PCT)
        & (close10_span > 1e-6)
        & (moving_bars_20 >= MIN_MOVING_BARS_20)
        & (atr / close_s >= MIN_ATR_PCT)
    )
    active = (
        (valid_ohlc & recent_liquidity & floor_hygiene)
        .fillna(False)
        .to_numpy(dtype=bool)
    )
    eligible = (
        (bar_count.to_numpy() >= MIN_ELIGIBLE_BARS)
        & active
        & np.isfinite(rvol.to_numpy(dtype="float64"))
        & np.isfinite(atr.to_numpy(dtype="float64"))
        & np.isfinite(support.to_numpy(dtype="float64"))
        & np.isfinite(resistance.to_numpy(dtype="float64"))
        & np.isfinite(value.to_numpy(dtype="float64"))
        & (support.to_numpy(dtype="float64") > 0.0)
        & (resistance.to_numpy(dtype="float64") >= support.to_numpy(dtype="float64"))
    )

    df["rvol"] = rvol
    df["atr"] = atr
    df["support"] = support
    df["resistance"] = resistance
    df["value"] = value
    df["eligible"] = eligible

    # Internal columns for leadership and setup rules
    df["_active"] = active
    df["_turnover"] = turnover
    df["_prior_value"] = prior_value
    df["_prev_close"] = prev_c
    df["_sma20"] = sma20
    df["_sma50"] = sma50
    df["_ret1"] = ret1
    df["_ret5"] = ret5
    df["_ret20"] = ret20
    df["_ret60"] = ret60
    df["_low5"] = low5
    df["_range5"] = range5
    df["_tr5"] = tr5
    df["_close_s"] = close_s
    df["_low_s"] = low_s
    return df


def _compute_sector_leadership(df: pd.DataFrame) -> pd.DataFrame:
    ret20 = df["_ret20"].to_numpy(dtype="float64")
    dsex_ret20 = df["_dsex_ret20"].to_numpy(dtype="float64")
    has_sector = df["_has_sector"].to_numpy(dtype=bool)
    active = df["_active"].to_numpy(dtype=bool)

    peer_eligible = active & has_sector & np.isfinite(ret20)
    peer_flag = pd.Series(peer_eligible.astype("int64"), index=df.index)
    peer_ret_masked = pd.Series(np.where(peer_eligible, ret20, 0.0), index=df.index)

    keys = [df["date"], df["sector"]]
    sector_count = (
        peer_flag.groupby(keys, sort=False).transform("sum").to_numpy(dtype="int64")
    )
    sector_sum = (
        peer_ret_masked.groupby(keys, sort=False)
        .transform("sum")
        .to_numpy(dtype="float64")
    )

    # Leave-one-out peer count and mean return
    loo_count = sector_count - peer_flag.to_numpy(dtype="int64")
    loo_sum = sector_sum - peer_ret_masked.to_numpy(dtype="float64")
    enough_peers = has_sector & (loo_count >= MIN_ACTIVE_PEERS)
    denom = np.where(enough_peers, loo_count, 1)
    peer_ret20 = np.where(enough_peers, loo_sum / denom, np.nan)

    leading = enough_peers & np.isfinite(dsex_ret20) & (peer_ret20 > dsex_ret20)
    df["_peer_ret20"] = peer_ret20
    df["leading"] = leading.astype(bool)
    return df


def _compute_setup_signals(df: pd.DataFrame) -> pd.DataFrame:
    ticker = df["ticker"]
    eligible = df["eligible"].to_numpy(dtype=bool)

    o = df["open"].to_numpy(dtype="float64")
    h = df["high"].to_numpy(dtype="float64")
    low_price = df["low"].to_numpy(dtype="float64")
    c = df["close"].to_numpy(dtype="float64")
    rvol = df["rvol"].to_numpy(dtype="float64")
    atr = df["atr"].to_numpy(dtype="float64")
    sup = df["support"].to_numpy(dtype="float64")
    res = df["resistance"].to_numpy(dtype="float64")

    turnover = df["_turnover"].to_numpy(dtype="float64")
    prior_value = df["_prior_value"].to_numpy(dtype="float64")
    prev_c = df["_prev_close"].to_numpy(dtype="float64")
    sma20 = df["_sma20"].to_numpy(dtype="float64")
    sma50 = df["_sma50"].to_numpy(dtype="float64")
    ret1 = df["_ret1"].to_numpy(dtype="float64")
    ret5 = df["_ret5"].to_numpy(dtype="float64")
    ret20 = df["_ret20"].to_numpy(dtype="float64")
    ret60 = df["_ret60"].to_numpy(dtype="float64")
    low5 = df["_low5"].to_numpy(dtype="float64")
    range5 = df["_range5"].to_numpy(dtype="float64")
    tr5 = df["_tr5"].to_numpy(dtype="float64")
    peer_ret20 = df["_peer_ret20"].to_numpy(dtype="float64")
    leading = df["leading"].to_numpy(dtype=bool)
    regime = df["regime"].to_numpy()

    bar_range = h - low_price
    pos_bar_range = bar_range > 0.0
    close_pos_in_bar = np.where(
        pos_bar_range, (c - low_price) / np.where(pos_bar_range, bar_range, 1.0), 0.0
    )

    safe_c = np.where(c > 0.0, c, np.nan)
    channel = res - sup
    pos_channel = channel > 0.0
    safe_channel = np.where(pos_channel, channel, 1.0)
    channel_pos = np.where(pos_channel, (c - sup) / safe_channel, np.nan)
    channel_low_pos = np.where(pos_channel, (low_price - sup) / safe_channel, np.nan)
    channel_pct = np.where(sup > 0.0, channel / np.where(sup > 0.0, sup, 1.0), np.nan)

    # 1. accumulation: tight volatility/range compression directly under prior 20-bar resistance
    accumulation = (
        eligible
        & pos_channel
        & (c <= res)
        & (c >= res * 0.95)
        & ((res - c) <= 1.5 * atr)
        & (channel_pos >= 0.70)
        & (channel / safe_c <= 0.25)
        & (range5 <= 0.55 * channel)
        & (range5 / safe_c <= 0.08)
        & (tr5 < atr)
        & (bar_range <= 1.15 * atr)
        & (low5 > sup)
        & (c >= sma20)
        & (rvol >= 0.4)
        & (rvol < 1.5)
        & (np.abs(ret1) <= 0.025)
        & (close_pos_in_bar >= 0.40)
    )

    # 4. reclaim: failed breakdown reclaim (same-bar spring OR 1-to-3 bar breakdown & reclaim)
    undercut_today = (low_price < sup * 0.995) & (low_price < sup - 0.20 * atr)
    same_bar_reclaim = (
        undercut_today & (c > sup) & pos_bar_range & (close_pos_in_bar >= 0.60)
    )

    close_s = df["_close_s"]
    sup_s = df["support"]
    multi_bar_reclaim = np.zeros(len(df), dtype=bool)
    for k in (1, 2, 3):
        level_k = _shift_by_ticker(sup_s, ticker, k).to_numpy(dtype="float64")
        c_at_break = _shift_by_ticker(close_s, ticker, k).to_numpy(dtype="float64")
        c_before_break = _shift_by_ticker(close_s, ticker, k + 1).to_numpy(
            dtype="float64"
        )
        broke_at_k = (
            np.isfinite(level_k)
            & (level_k > 0.0)
            & (c_at_break < level_k * 0.995)
            & (c_before_break >= level_k * 0.995)
        )
        stayed_below = np.ones(len(df), dtype=bool)
        for j in range(1, k):
            c_mid = _shift_by_ticker(close_s, ticker, j).to_numpy(dtype="float64")
            stayed_below &= np.isfinite(c_mid) & (c_mid < level_k)
        reclaimed_k = (
            broke_at_k
            & stayed_below
            & (c > level_k)
            & (c > o)
            & (c > prev_c)
            & pos_bar_range
            & (close_pos_in_bar >= 0.55)
        )
        multi_bar_reclaim |= reclaimed_k

    reclaim = (
        eligible & (same_bar_reclaim | multi_bar_reclaim) & (c <= res) & (rvol >= 1.1)
    )

    # 2. range_bounce: bullish bounce off held support inside a bounded sideways channel
    range_bounce = (
        eligible
        & (~reclaim)
        & pos_channel
        & (channel_pct >= 0.06)
        & (channel_pct <= 0.35)
        & np.isfinite(sma20)
        & np.isfinite(sma50)
        & (sma50 > 0.0)
        & (np.abs(sma20 / np.where(sma50 > 0.0, sma50, 1.0) - 1.0) <= 0.08)
        & (low_price >= sup * 0.995)
        & (prev_c >= sup)
        & ((low_price <= sup + 0.75 * atr) | (channel_low_pos <= 0.20))
        & (c < sma20)
        & (channel_pos <= 0.45)
        & (c > o)
        & (c > prev_c)
        & pos_bar_range
        & (close_pos_in_bar >= 0.55)
        & (rvol >= 0.8)
    )

    # 3. expansion: turnover-backed upward breakout expansion above prior 20-bar resistance
    expansion = (
        eligible
        & (rvol >= 1.8)
        & np.isfinite(prior_value)
        & (prior_value > 0.0)
        & (turnover >= 2.0 * prior_value)
        & (c > res)
        & (c > o)
        & (c > prev_c)
        & ((c - prev_c) >= 0.8 * atr)
        & (ret1 >= 0.02)
        & pos_bar_range
        & (close_pos_in_bar >= 0.60)
    )

    # 5. rotation: leading-sector laggard turning higher with room below resistance
    rotation = (
        eligible
        & leading
        & np.isfinite(peer_ret20)
        & (peer_ret20 > 0.0)
        & np.isfinite(ret20)
        & ((peer_ret20 - ret20) >= 0.03)
        & (ret20 > -0.10)
        & (c >= sup)
        & (c < res)
        & (c > o)
        & (c > prev_c)
        & (ret5 > 0.0)
        & (rvol >= 1.0)
    )

    # 6. continuation: momentum pullback to rising SMA20 in an established uptrend
    sma20_prev5 = _shift_by_ticker(df["_sma20"], ticker, 5).to_numpy(dtype="float64")
    sma50_prev5 = _shift_by_ticker(df["_sma50"], ticker, 5).to_numpy(dtype="float64")
    sma50_prev10 = _shift_by_ticker(df["_sma50"], ticker, 10).to_numpy(dtype="float64")
    c_prev5 = _shift_by_ticker(close_s, ticker, 5).to_numpy(dtype="float64")
    pullback_low = _rolling_by_ticker(df["_low_s"], ticker, 4, "min").to_numpy(
        dtype="float64"
    )
    rvol_mean3 = _rolling_by_ticker(df["rvol"], ticker, 3, "mean")
    prev_rvol3 = _shift_by_ticker(rvol_mean3, ticker, 1).to_numpy(dtype="float64")

    continuation = (
        eligible
        & (regime != "falling")
        & np.isfinite(sma20)
        & np.isfinite(sma50)
        & (sma20 > sma50)
        & (sma20 > sma20_prev5)
        & (sma50 > sma50_prev10)
        & (c_prev5 > sma50_prev5)
        & (ret60 > 0.08)
        & (pullback_low <= sma20 + 0.75 * atr)
        & (pullback_low >= sma50)
        & (pullback_low <= res - 1.0 * atr)
        & (prev_c < res * 0.985)
        & (c <= res)
        & (c > sma20)
        & np.isfinite(prev_rvol3)
        & (prev_rvol3 <= 1.25)
        & (c > o)
        & (c > prev_c)
        & pos_bar_range
        & (close_pos_in_bar >= 0.55)
        & (rvol >= 0.9)
    )

    df["accumulation"] = np.asarray(accumulation, dtype=bool)
    df["range_bounce"] = np.asarray(range_bounce, dtype=bool)
    df["expansion"] = np.asarray(expansion, dtype=bool)
    df["reclaim"] = np.asarray(reclaim, dtype=bool)
    df["rotation"] = np.asarray(rotation, dtype=bool)
    df["continuation"] = np.asarray(continuation, dtype=bool)
    return df


def signals(
    bars: pd.DataFrame,
    index: pd.DataFrame,
    sectors: dict[str, str],
) -> pd.DataFrame:
    """Compute causal DSE technical regime, leadership, eligibility, and setup signals.

    Parameters
    ----------
    bars:
        Flat daily OHLCV DataFrame with columns ``date``, ``ticker``, ``open``,
        ``high``, ``low``, ``close``, ``volume``.
    index:
        DSEX daily OHLCV DataFrame indexed by a ``DatetimeIndex``.
    sectors:
        Mapping from ticker symbol to sector name.

    Returns
    -------
    pd.DataFrame
        One row per observed ``(date, ticker)`` sorted by ``["date", "ticker"]`` with
        columns ``date, ticker, sector, regime, leading, eligible, rvol, atr, support,
        resistance, value, accumulation, range_bounce, expansion, reclaim, rotation,
        continuation``.
    """
    if bars is None or bars.empty:
        if bars is not None:
            missing = [col for col in REQUIRED_BAR_COLUMNS if col not in bars.columns]
            if missing:
                raise ValueError(f"bars is missing required columns: {missing}")
        return _empty_output()

    df = _prepare_bars(bars, sectors)
    if df.empty:
        return _empty_output()

    idx_feat = _index_features(index, df["date"].dtype)
    df = _attach_index_features(df, idx_feat)
    df = _compute_ticker_features(df)
    df = _compute_sector_leadership(df)
    df = _compute_setup_signals(df)

    out = (
        df.loc[:, list(OUTPUT_COLUMNS)]
        .sort_values(["date", "ticker"], kind="mergesort")
        .reset_index(drop=True)
    )
    return out
