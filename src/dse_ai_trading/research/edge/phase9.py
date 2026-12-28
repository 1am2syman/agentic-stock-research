"""Frozen Phase 8 robustness replays and calendar comparisons."""

import random
import sys
from copy import copy
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from .phase3 import inputs
from .phase4 import Costs
from .phase5_run import Market, schedule
from .phase7 import books, correlation_filter
from .phase8 import RULES, indicators, replay

PORTS = {"X2": (RULES[2], "risk"), "E7": (RULES[1], "turnover")}


def load_feed(root, feed):
    base = root / "phase5/results"
    cal = pd.DatetimeIndex(
        pd.read_csv(base / "calendar.csv", parse_dates=["date"]).date
    )
    market = Market(base / feed, cal)
    src = "ost" if feed == "primary" else "archive"
    index = (
        pd.read_csv(root / src / "DSEX.csv", index_col="date")
        .close.loc[market.days]
        .reset_index(drop=True)
    )
    return market, index, books(root / "phase7" / feed), cal


def summary(nav):
    a = np.r_[1e6, nav]
    return {
        "total": 100 * (a[-1] / 1e6 - 1),
        "dd": 100 * (1 - a / np.maximum.accumulate(a)).max(),
    }


def shared(market, index, cal):
    sub = copy(market)
    mask = pd.DatetimeIndex(market.days).isin(cal)
    days = pd.DatetimeIndex(market.days)[mask]
    sub.days = days.strftime("%Y-%m-%d").tolist()
    sub.prices = {k: v[mask] for k, v in market.prices.items()}
    sub.lags = {2: schedule(days, cal, 2)}
    return sub, index[mask].reset_index(drop=True)


def run(root):
    mapping, _, _ = inputs(root)
    for feed in ("primary", "second"):
        run_feed(root, feed, mapping)


def run_feed(root, feed, mapping):
    dest = root / "phase9" / feed
    dest.mkdir(exist_ok=True)
    m, index, tapes, cal = load_feed(root, feed)
    m.lags[4] = schedule(pd.DatetimeIndex(m.days), cal, 4)
    features = indicators(m, index)
    allowed = correlation_filter(m)
    levels = index.to_numpy()
    rows = []
    tape = tapes["risk"]
    rule = RULES[2]

    def record(kind, key, result):
        t, e = result[:2]
        rows.append({"test": kind, "key": key, "trades": len(t), **summary(e.nav)})

    standard = Costs()

    def test(kind, key, book=tape, sizing=rule, cost=standard, filt=allowed):
        result = replay(m, book, sizing, "X2", cost, filt, levels, features)
        record(kind, key, result)
        return result[0]

    baseline = test("base", "X2")
    for kind, values in [
        ("ticker", sorted(baseline.ticker.unique())),
        ("sector", sorted(set(mapping.values()))),
        ("year", list(map(str, range(2017, 2027)))),
    ]:
        for key in values:
            book = {
                d: [
                    r
                    for r in bids
                    if {"ticker": r.ticker, "sector": mapping[r.ticker], "year": d[:4]}[
                        kind
                    ]
                    != key
                ]
                for d, bids in tape.items()
            }
            test(kind, key, book)
    for seed in range(100):
        rng = random.Random(seed)
        test(
            "random",
            str(seed),
            {d: rng.sample(b, len(b)) for d, b in sorted(tape.items())},
        )
    test("stress", "50bp", cost=Costs(50))
    test("stress", "T+4", cost=Costs(10, 4, 4))
    for cap in (12, 18):
        test("stress", f"cap{cap}", sizing=replace(rule, cap=cap))
    returns = pd.DataFrame({k: v[:, 3] for k, v in m.prices.items()}).pct_change(
        fill_method=None
    )

    @lru_cache(maxsize=50000)
    def corr(i, name, other):
        pair = returns[[name, other]].iloc[max(0, i - 59) : i + 1].dropna()
        return pair[name].corr(pair[other]) if len(pair) >= 40 else np.nan

    for limit in (0.6, 0.8):
        test(
            "stress",
            f"corr{limit}",
            filt=lambda i, n, o, limit=limit: corr(i, n, o) < limit,
        )
    sub, idx = shared(m, index, cal)
    subset = indicators(sub, idx)
    for policy, (sizing, rank) in PORTS.items():
        record(
            "shared",
            policy,
            replay(
                sub,
                tapes[rank],
                sizing,
                policy,
                Costs(),
                correlation_filter(sub),
                idx.to_numpy(),
                subset,
            ),
        )
    pd.DataFrame(rows).to_csv(dest / "robust.csv", index=False)
    print(feed, len(rows), flush=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
