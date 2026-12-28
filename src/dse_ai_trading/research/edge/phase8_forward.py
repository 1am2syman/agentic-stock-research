"""Remaining return at the close, executable alternatives and opportunity costs."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from .phase5_run import CASES, Market
from .phase7 import HORIZONS

# Bangladesh Bank government securities reports, FY20 table 26, FY23 table 31,
# FY25 table 33. Annual percentages for Jan-Jun 2017 through Jan-Jun 2025.
BILLS = [
    3.16,
    3.64,
    2.93,
    1.82,
    4.33,
    7.11,
    7.04,
    2.46,
    0.62,
    2.11,
    3.96,
    6.33,
    6.75,
    8.83,
    11.43,
    11.61,
    11.26,
]


def forward(market, trades):
    rows = []
    for t in trades.itertuples():
        bars = market.prices[t.ticker]
        for h in HORIZONS:
            if h >= t.held:
                continue
            i = t.at + h
            c = bars[i, 3]
            if not np.isfinite(c):
                continue
            j = max(i + 1, t.mature_at)
            while j <= t.at + t.held:
                op, low, high, _, volume = bars[j]
                if high > low and t.qty <= volume * 0.05:
                    break
                j += 1
            else:
                raise ValueError("Recorded sale unavailable")
            rows.append(
                {
                    "ticker": t.ticker,
                    "entry": t.entry,
                    "h": h,
                    "below": c < t.price,
                    "close": c,
                    "first": market.days[j],
                    "first_price": op,
                    "exit": t.exit,
                    "gross": 100 * (t.exit_price / c - 1),
                    "remaining": 100 * (t.exit_price * CASES["main"].sell / c - 1),
                    "advantage": 100 * (t.exit_price / op - 1),
                    "delay": j - i,
                }
            )
    return pd.DataFrame(rows)


def basket(market):
    close = pd.DataFrame({n: a[:, 3] for n, a in market.prices.items()})
    value = pd.DataFrame({n: a[:, 3] * a[:, 4] for n, a in market.prices.items()})
    marked = close.ffill()
    liquid = value.apply(lambda x: x.dropna().rolling(20).median()).reindex(close.index)
    eligible = (
        (liquid >= 7e6)
        & (close.rolling(25, min_periods=1).count() >= 20)
        & close.notna()
    )
    nav = np.ones(len(close))
    for _, g in marked.groupby(market.months):
        i = g.index[0]
        if i == 0:
            continue
        held = eligible.iloc[i - 1]
        nav[g.index] = (
            nav[i - 1] * (g.loc[:, held] / marked.iloc[i - 1][held]).mean(axis=1)
            if held.any()
            else nav[i - 1]
        )
    return nav


def benchmarks(market, index):
    dates = pd.DatetimeIndex(market.days)
    elapsed = np.asarray((dates - dates[0]).days) / 365.25
    result = pd.DataFrame(
        {
            "date": market.days,
            "DSEX": index / index[0],
            "basket": basket(market),
            "cash": 1.0,
        }
    )
    for rate in (5, 7, 10):
        result[f"fixed{rate}"] = (1 + rate / 100) ** elapsed
    daily = pd.date_range(dates[0], "2025-06-30")
    rates = np.array(BILLS)[(daily.year - 2017) * 2 + (daily.month > 6).astype(int)]
    proxy = pd.Series(np.cumprod(1 + rates / 36500), index=daily)
    result["bills"] = (proxy / proxy.iloc[0]).reindex(dates).to_numpy()
    return result


def run(root):
    base = root / "phase5/results"
    calendar = pd.DatetimeIndex(
        pd.read_csv(base / "calendar.csv", parse_dates=["date"]).date
    )
    for feed, src in [("primary", "ost"), ("second", "archive")]:
        dest = root / "phase8" / feed
        dest.mkdir(exist_ok=True)
        market = Market(base / feed, calendar)
        trades = pd.read_csv(root / "phase7" / feed / "trades.csv", low_memory=False)
        detail = forward(
            market, trades[(trades["name"] == "20") & (trades.case == "main")]
        )
        detail.to_csv(dest / "forward.csv", index=False)
        detail.groupby(["h", "below"]).agg(
            n=("entry", "size"),
            gross=("gross", "mean"),
            remaining=("remaining", "mean"),
            advantage=("advantage", "mean"),
            median=("advantage", "median"),
            better=("advantage", lambda a: 100 * a.gt(0).mean()),
        ).to_csv(dest / "checkpoints.csv")
        index = pd.read_csv(root / src / "DSEX.csv", index_col="date").close.loc[
            market.days
        ]
        benchmarks(market, index.to_numpy()).to_csv(
            dest / "benchmarks.csv", index=False
        )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
