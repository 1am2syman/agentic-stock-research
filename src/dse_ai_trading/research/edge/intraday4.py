"""Intraday first-hour entry rules (10:00–11:00 Dhaka 5-minute bars) for DSE equities."""

from __future__ import annotations

import numpy as np
import pandas as pd

REQUIRED_COLUMNS = ("ticker", "time", "open", "high", "low", "close", "volume")
OUTPUT_COLUMNS = (
    "ticker",
    "date",
    "valid",
    "reason",
    "opening",
    "pullback",
    "recovery",
    "reclaim",
    "opening_time",
    "pullback_time",
    "recovery_time",
    "reclaim_time",
)

WINDOW_START = pd.Timedelta(hours=10)
WINDOW_END = pd.Timedelta(hours=11)
EXPECTED_TOD = tuple(pd.Timedelta(minutes=m) for m in range(600, 665, 5))
EXPECTED_TOD_SET = frozenset(EXPECTED_TOD)
BAR_LABELS = np.array(
    [f"{m // 60:02d}:{m % 60:02d}" for m in range(600, 665, 5)], dtype=object
)
BAR_COUNT = len(EXPECTED_TOD)  # 13 exact 5m bars: 10:00 .. 11:00 inclusive
PULLBACK_DROP_PCT = 0.005


def _empty_output() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ticker": pd.Series(dtype="str"),
            "date": pd.Series(dtype="str"),
            "valid": pd.Series(dtype=bool),
            "reason": pd.Series(dtype="str"),
            "opening": pd.Series(dtype="float64"),
            "pullback": pd.Series(dtype="float64"),
            "recovery": pd.Series(dtype="float64"),
            "reclaim": pd.Series(dtype="float64"),
            "opening_time": pd.Series(dtype="str"),
            "pullback_time": pd.Series(dtype="str"),
            "recovery_time": pd.Series(dtype="str"),
            "reclaim_time": pd.Series(dtype="str"),
        }
    )


def _parse_naive_times(series: pd.Series) -> pd.Series:
    ts = pd.to_datetime(series, format="ISO8601")
    if ts.dt.tz is not None:
        raise ValueError("bars['time'] must contain naive Dhaka timestamps")
    if ts.isna().any():
        raise ValueError("bars['time'] contains null values")
    return ts


def _compute_valid_entries(
    o: np.ndarray,
    h: np.ndarray,
    low: np.ndarray,
    c: np.ndarray,
    v: np.ndarray,
) -> dict[str, np.ndarray]:
    """Vectorized 4-rule entry evaluation on valid (N, 13) first-hour OHLCV matrices."""
    n = o.shape[0]
    rows = np.arange(n)

    # 1. opening: 10:00 bar open
    opening = o[:, 0].copy()
    opening_time = np.full(n, BAR_LABELS[0], dtype=object)

    # 2. pullback: first red close >= 0.5% below highest preceding high since 10:00,
    #    then first bullish close strictly above prior bar high (enter next bar open by 11:00)
    cum_max_h = np.maximum.accumulate(h, axis=1)
    red_qual = np.zeros((n, BAR_COUNT), dtype=bool)
    red_qual[:, 1:] = (c[:, 1:] < o[:, 1:]) & (
        c[:, 1:] <= cum_max_h[:, :-1] * (1.0 - PULLBACK_DROP_PCT)
    )
    seen_red_before = np.zeros((n, BAR_COUNT), dtype=bool)
    seen_red_before[:, 1:] = np.maximum.accumulate(red_qual[:, :-1], axis=1)

    bull_above_prev_high = np.zeros((n, BAR_COUNT - 1), dtype=bool)
    bull_above_prev_high[:, 1:] = (c[:, 1:-1] > o[:, 1:-1]) & (c[:, 1:-1] > h[:, :-2])
    pb_trig = seen_red_before[:, :-1] & bull_above_prev_high
    has_pb = pb_trig.any(axis=1)
    pb_entry = pb_trig.argmax(axis=1) + 1
    pullback = np.where(has_pb, o[rows, pb_entry], np.nan)
    pullback_time = np.where(
        has_pb, BAR_LABELS[pb_entry], np.full(n, None, dtype=object)
    )

    # 3. recovery: after opening 3 bars (10:00, 10:05, 10:10), close below their high
    #    then subsequent close above that high (enter next bar open by 11:00)
    or_high = h[:, :3].max(axis=1, keepdims=True)
    below_or = np.zeros((n, BAR_COUNT), dtype=bool)
    below_or[:, 3:] = c[:, 3:] < or_high
    seen_below_or = np.zeros((n, BAR_COUNT), dtype=bool)
    seen_below_or[:, 1:] = np.maximum.accumulate(below_or[:, :-1], axis=1)

    rec_trig = seen_below_or[:, :-1] & (c[:, :-1] > or_high)
    has_rec = rec_trig.any(axis=1)
    rec_entry = rec_trig.argmax(axis=1) + 1
    recovery = np.where(has_rec, o[rows, rec_entry], np.nan)
    recovery_time = np.where(
        has_rec, BAR_LABELS[rec_entry], np.full(n, None, dtype=object)
    )

    # 4. reclaim: after a close below running typical-price VWAP, close above running VWAP
    #    (enter next bar open by 11:00)
    tp = (h + low + c) / 3.0
    vwap = np.cumsum(tp * v, axis=1) / np.cumsum(v, axis=1)
    below_vwap = c < vwap
    seen_below_vwap = np.zeros((n, BAR_COUNT), dtype=bool)
    seen_below_vwap[:, 1:] = np.maximum.accumulate(below_vwap[:, :-1], axis=1)

    recl_trig = seen_below_vwap[:, :-1] & (c[:, :-1] > vwap[:, :-1])
    has_recl = recl_trig.any(axis=1)
    recl_entry = recl_trig.argmax(axis=1) + 1
    reclaim = np.where(has_recl, o[rows, recl_entry], np.nan)
    reclaim_time = np.where(
        has_recl, BAR_LABELS[recl_entry], np.full(n, None, dtype=object)
    )

    return {
        "opening": opening,
        "pullback": pullback,
        "recovery": recovery,
        "reclaim": reclaim,
        "opening_time": opening_time,
        "pullback_time": pullback_time,
        "recovery_time": recovery_time,
        "reclaim_time": reclaim_time,
    }


def entries(bars: pd.DataFrame) -> pd.DataFrame:
    """Compute first-hour intraday entry prices and times per observed (ticker, date).

    Parameters
    ----------
    bars:
        DataFrame with columns ``ticker``, ``time`` (ISO naive Dhaka bar starts),
        ``open``, ``high``, ``low``, ``close``, ``volume``.

    Returns
    -------
    pd.DataFrame
        One row per observed ``(ticker, date)`` sorted by ``["ticker", "date"]`` with
        columns ``ticker, date, valid, reason, opening, pullback, recovery, reclaim,
        opening_time, pullback_time, recovery_time, reclaim_time``.
    """
    missing = [col for col in REQUIRED_COLUMNS if col not in bars.columns]
    if missing:
        raise ValueError(f"bars is missing required columns: {missing}")
    if bars.empty:
        return _empty_output()

    work = bars.loc[:, list(REQUIRED_COLUMNS)].copy()
    if work["ticker"].isna().any():
        raise ValueError("bars['ticker'] contains null values")
    work["ticker"] = work["ticker"].astype(str)
    work["_ts"] = _parse_naive_times(work["time"])
    work["date"] = work["_ts"].dt.strftime("%Y-%m-%d")
    work["_tod"] = work["_ts"] - work["_ts"].dt.normalize()
    for col in ("open", "high", "low", "close", "volume"):
        work[col] = pd.to_numeric(work[col], errors="coerce").astype("float64")

    # Identify all observed (ticker, date) sessions sorted deterministically
    sessions = (
        work.loc[:, ["ticker", "date"]]
        .drop_duplicates()
        .sort_values(["ticker", "date"], kind="mergesort")
        .reset_index(drop=True)
    )
    n_sessions = len(sessions)

    # Filter strictly to the 10:00..11:00 inclusive evaluation window
    in_window = (work["_tod"] >= WINDOW_START) & (work["_tod"] <= WINDOW_END)
    win = work.loc[in_window].copy()

    # Validate each bar inside the window
    o_w = win["open"].to_numpy(dtype="float64")
    h_w = win["high"].to_numpy(dtype="float64")
    l_w = win["low"].to_numpy(dtype="float64")
    c_w = win["close"].to_numpy(dtype="float64")
    v_w = win["volume"].to_numpy(dtype="float64")

    win["_on_grid"] = win["_tod"].isin(EXPECTED_TOD_SET)
    win["_valid_ohlc"] = (
        np.isfinite(o_w)
        & np.isfinite(h_w)
        & np.isfinite(l_w)
        & np.isfinite(c_w)
        & (o_w > 0.0)
        & (h_w > 0.0)
        & (l_w > 0.0)
        & (c_w > 0.0)
        & (h_w >= np.maximum(o_w, c_w))
        & (l_w <= np.minimum(o_w, c_w))
    )
    win["_valid_vol"] = np.isfinite(v_w) & (v_w > 0.0)

    # Aggregate session-level validation flags over the 10:00..11:00 window
    if win.empty:
        stats = pd.DataFrame(
            columns=["count", "nunique_tod", "all_on_grid", "all_ohlc", "all_vol"],
            index=pd.MultiIndex.from_arrays([[], []], names=["ticker", "date"]),
        )
    else:
        grp = win.groupby(["ticker", "date"], sort=False)
        stats = grp.agg(
            count=("_tod", "size"),
            nunique_tod=("_tod", "nunique"),
            all_on_grid=("_on_grid", "all"),
            all_ohlc=("_valid_ohlc", "all"),
            all_vol=("_valid_vol", "all"),
        )

    session_keys = pd.MultiIndex.from_frame(sessions)
    stats = stats.reindex(session_keys)

    count = stats["count"].fillna(0).to_numpy(dtype=np.int64)
    nunique_tod = stats["nunique_tod"].fillna(0).to_numpy(dtype=np.int64)
    all_on_grid = (
        stats["all_on_grid"].astype("boolean").fillna(False).to_numpy(dtype=bool)
    )
    all_ohlc = stats["all_ohlc"].astype("boolean").fillna(False).to_numpy(dtype=bool)
    all_vol = stats["all_vol"].astype("boolean").fillna(False).to_numpy(dtype=bool)

    has_dup = count > nunique_tod
    has_irregular = (count > 0) & (~all_on_grid)
    has_missing = nunique_tod < BAR_COUNT
    bad_ohlc = ~all_ohlc

    valid = (
        (count == BAR_COUNT)
        & (nunique_tod == BAR_COUNT)
        & all_on_grid
        & all_ohlc
        & all_vol
    )
    reason = np.where(
        valid,
        "",
        np.where(
            count == 0,
            "missing_bars",
            np.where(
                has_dup,
                "duplicate_bars",
                np.where(
                    has_irregular,
                    "irregular_grid",
                    np.where(
                        has_missing,
                        "missing_bars",
                        np.where(bad_ohlc, "invalid_ohlc", "non_positive_volume"),
                    ),
                ),
            ),
        ),
    )

    opening = np.full(n_sessions, np.nan, dtype="float64")
    pullback = np.full(n_sessions, np.nan, dtype="float64")
    recovery = np.full(n_sessions, np.nan, dtype="float64")
    reclaim = np.full(n_sessions, np.nan, dtype="float64")
    opening_time = np.full(n_sessions, None, dtype=object)
    pullback_time = np.full(n_sessions, None, dtype=object)
    recovery_time = np.full(n_sessions, None, dtype=object)
    reclaim_time = np.full(n_sessions, None, dtype=object)

    if valid.any():
        valid_sessions = sessions.loc[valid].copy()
        valid_sessions["_sid"] = np.arange(len(valid_sessions), dtype=np.int64)
        valid_bars = win.merge(
            valid_sessions, on=["ticker", "date"], how="inner"
        ).sort_values(["_sid", "_tod"], kind="mergesort")
        n_valid = len(valid_sessions)
        o_mat = valid_bars["open"].to_numpy(dtype="float64").reshape(n_valid, BAR_COUNT)
        h_mat = valid_bars["high"].to_numpy(dtype="float64").reshape(n_valid, BAR_COUNT)
        l_mat = valid_bars["low"].to_numpy(dtype="float64").reshape(n_valid, BAR_COUNT)
        c_mat = (
            valid_bars["close"].to_numpy(dtype="float64").reshape(n_valid, BAR_COUNT)
        )
        v_mat = (
            valid_bars["volume"].to_numpy(dtype="float64").reshape(n_valid, BAR_COUNT)
        )

        res = _compute_valid_entries(o_mat, h_mat, l_mat, c_mat, v_mat)
        opening[valid] = res["opening"]
        pullback[valid] = res["pullback"]
        recovery[valid] = res["recovery"]
        reclaim[valid] = res["reclaim"]
        opening_time[valid] = res["opening_time"]
        pullback_time[valid] = res["pullback_time"]
        recovery_time[valid] = res["recovery_time"]
        reclaim_time[valid] = res["reclaim_time"]

    return pd.DataFrame(
        {
            "ticker": pd.Series(sessions["ticker"].to_numpy(), dtype="str"),
            "date": pd.Series(sessions["date"].to_numpy(), dtype="str"),
            "valid": valid,
            "reason": pd.Series(reason, dtype="str"),
            "opening": opening,
            "pullback": pullback,
            "recovery": recovery,
            "reclaim": reclaim,
            "opening_time": pd.Series(opening_time, dtype="str"),
            "pullback_time": pd.Series(pullback_time, dtype="str"),
            "recovery_time": pd.Series(recovery_time, dtype="str"),
            "reclaim_time": pd.Series(reclaim_time, dtype="str"),
        },
        columns=list(OUTPUT_COLUMNS),
    )
