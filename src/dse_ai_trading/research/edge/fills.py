"""Inspect a fixed daily ledger against the first seven intraday bars."""

from datetime import date
from math import isfinite

import numpy as np
import pandas as pd

from dse_ai_trading.research.edge.execution import FEE

_OUTPUT_COLUMNS = ("status", "reason", "factor", "delay_price", "delay_net", "delta")


def _wall_time(value):
    """Interpret naive times as Dhaka wall time and convert aware times to Dhaka."""
    try:
        stamp = pd.Timestamp(value)
        if pd.isna(stamp):
            return pd.NaT
        if stamp.tzinfo is not None:
            stamp = stamp.tz_convert("Asia/Dhaka").tz_localize(None)
        return stamp
    except (TypeError, ValueError, OverflowError):
        return pd.NaT


def _number(value):
    try:
        result = float(value)
        return result if isfinite(result) else np.nan
    except (TypeError, ValueError, OverflowError):
        return np.nan


def inspect_fills(trades: pd.DataFrame, bars: pd.DataFrame) -> pd.DataFrame:
    """Compare each daily fill with the 10:30 open on its entry date.

    Require one valid, positive-volume bar at each five-minute start from
    10:00 through 10:30 inclusive. Naive bar timestamps are Dhaka wall time;
    timezone-aware timestamps are converted to Dhaka. Other bars are ignored.
    The factor is daily price / 10:00 open, reported even if the opening
    mismatch exceeds 2% of the daily price. A skipped row has a reason and
    missing computed returns. Delta is delayed net minus ledger net in points.
    Input columns and row order/index are preserved; output names are reserved.
    """
    if set(_OUTPUT_COLUMNS) & set(trades.columns):
        raise ValueError("trades contain reserved diagnostic columns")
    required_trades = {"ticker", "entry", "price", "exit_price", "net"}
    required_bars = {"ticker", "time", "open", "high", "low", "close", "volume"}
    if not required_trades <= set(trades.columns) or not required_bars <= set(
        bars.columns
    ):
        raise ValueError("trades or bars are missing required columns")

    lookup = {}
    for bar in bars.itertuples(index=False, name=None):
        record = dict(zip(bars.columns, bar, strict=True))
        stamp = _wall_time(record["time"])
        if pd.notna(stamp) and pd.notna(record["ticker"]):
            lookup.setdefault((record["ticker"], stamp), []).append(record)

    results = []
    for trade in trades.to_dict("records"):
        result: dict[str, float | str | None] = dict.fromkeys(_OUTPUT_COLUMNS, np.nan)
        result.update(status="skipped", reason="invalid trade")
        price, exit_price, net = map(
            _number, (trade["price"], trade["exit_price"], trade["net"])
        )
        try:
            entry = date.fromisoformat(trade["entry"])
        except (TypeError, ValueError):
            results.append(result)
            continue
        if not (
            pd.notna(trade["ticker"]) and price > 0 and exit_price > 0 and isfinite(net)
        ):
            results.append(result)
            continue

        start = pd.Timestamp(entry) + pd.Timedelta(hours=10)
        slots = [
            lookup.get((trade["ticker"], start + pd.Timedelta(minutes=5 * i)), [])
            for i in range(7)
        ]
        if any(len(slot) == 0 for slot in slots):
            result["reason"] = "missing bar"
        elif any(len(slot) != 1 for slot in slots):
            result["reason"] = "duplicate bar"
        else:
            rows = [slot[0] for slot in slots]
            values = [
                [
                    _number(row[field])
                    for field in ("open", "high", "low", "close", "volume")
                ]
                for row in rows
            ]
            if not all(
                all(isfinite(x) for x in (op, hi, lo, close, volume))
                and lo > 0
                and volume > 0
                and lo <= min(op, close) <= max(op, close) <= hi
                for op, hi, lo, close, volume in values
            ):
                result["reason"] = "invalid bar"
            else:
                factor = price / values[0][0]
                result["factor"] = factor
                if abs(values[0][0] / price - 1) > 0.02 + 1e-12:
                    result["reason"] = "opening price mismatch"
                else:
                    delay_price = values[-1][0] * factor
                    delay_net = 100 * (
                        exit_price / delay_price * (1 - FEE) / (1 + FEE) - 1
                    )
                    result.update(
                        status="ok",
                        reason=None,
                        delay_price=delay_price,
                        delay_net=delay_net,
                        delta=delay_net - net,
                    )
        results.append(result)

    output = trades.copy()
    diagnostics = pd.DataFrame(results, columns=_OUTPUT_COLUMNS)
    for column in _OUTPUT_COLUMNS:
        output[column] = diagnostics[column].to_numpy()
    return output
