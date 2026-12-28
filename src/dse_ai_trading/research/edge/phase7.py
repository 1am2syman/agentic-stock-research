"""Matched ranking experiments, joint constraints, spring entries and trade paths."""

import sys
from collections import defaultdict
from dataclasses import asdict, dataclass
from functools import lru_cache
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd

from .phase5_run import CASES, Market, summarize
from .phase6 import initial, nominate, opening
from .phase7_signals import RANKS, SPRINGS, ranks

HORIZONS = (1, 2, 5, 10, 15, 20, 30, 40)


@dataclass(frozen=True)
class Rule:
    name: str
    book: str = "turnover"
    cap: int = 20
    corr: bool = False
    atr: bool = False
    risk: bool = False
    brake: bool = False


def rules():
    for book in (*RANKS[1:], *SPRINGS):
        yield Rule(book, book)
    for cap in (10, 15, 20):
        for flags in product((False, True), repeat=4):
            tags = "".join(
                tag for tag, active in zip("CARB", flags, strict=True) if active
            )
            yield Rule(str(cap) + tags, "turnover", cap, *flags)


def budget(rule, state, row):
    weight = rule.cap / 100
    if rule.atr and row.atr > 0:
        weight = min(weight, 0.005 * row.close / row.atr)
    if rule.risk and row.probability >= 0.10:
        weight *= 0.5
    if rule.brake and state["nav"] <= state["peak"] * 0.9:
        weight *= 0.5
    return min(state["cash"], state["nav"] * weight, row.value * 0.01)


def books(folder):
    cr = ranks(pd.read_csv(folder / "candidates.csv"))
    springs = pd.read_csv(folder / "springs.csv")
    result = {}
    for book in (*RANKS, *SPRINGS):
        tape = (
            cr.sort_values([book, "value", "ticker"], ascending=[False, False, True])
            if book in RANKS
            else springs[springs[book]]
        )
        bids = defaultdict(list)
        for row in tape.itertuples():
            bids[row.date].append(row)
        result[book] = bids
    return result


def correlation_filter(market):
    returns = pd.DataFrame(
        {name: v[:, 3] for name, v in market.prices.items()}
    ).pct_change(fill_method=None)

    @lru_cache(maxsize=50000)
    def allowed(i, name, other):
        pair = returns[[name, other]].iloc[max(0, i - 59) : i + 1].dropna()
        return len(pair) >= 40 and pair[name].corr(pair[other]) < 0.70

    return allowed


def replay(market, book, rule, cost, allowed):
    state = initial()
    trades = []
    path = []
    for i, day in enumerate(market.days):
        sold, waiting = opening(
            state,
            "30",
            day,
            i,
            lambda name, i=i: market.prices[name][i],
            cost,
            market.lags[cost.sale][i],
            market.lags[cost.cash][i],
        )
        trades.extend(sold)
        path.append((day, state["nav"], state["cash"], waiting, len(state["lots"])))
        held = state["lots"]
        if len(held) >= 5:
            continue
        for row in book.get(day, ()):
            if row.ticker in held or (
                rule.corr and not all(allowed(i, row.ticker, k) for k in held)
            ):
                continue
            nominate(state, "30", [row], i, {}, None)
            state["bid"]["budget"] = budget(rule, state, row)
            break
    return (
        pd.DataFrame(trades),
        pd.DataFrame(path, columns=["date", "nav", "cash", "waiting", "slots"]),
        list(state["lots"].values()),
    )


def paths(market, trades):
    details = []
    for t in trades.itertuples():
        group = "winner" if t.net >= 20 else "loss" if t.net <= 0 else "middle"
        for h in HORIZONS:
            window = market.prices[t.ticker][t.at : t.at + h + 1]
            valid = len(window) == h + 1 and np.isfinite(window[:, 1:4]).all()
            row = {
                "ticker": t.ticker,
                "entry": t.entry,
                "group": group,
                "h": h,
                "net": t.net,
                "valid": valid,
                "sold": t.held <= h,
            }
            if valid:
                row.update(
                    close=100 * (window[-1, 3] / t.price - 1),
                    mae=100 * (window[:, 1].min() / t.price - 1),
                    mfe=100 * (window[:, 2].max() / t.price - 1),
                )
            details.append(row)
    return pd.DataFrame(details)


def summarize_paths(d):
    return d.groupby(["group", "h"]).agg(
        total=("valid", "size"),
        complete=("valid", "sum"),
        exited=("sold", "sum"),
        median=("close", "median"),
        low=("mae", "median"),
        high=("mfe", "median"),
    )


def run(root):
    base = root / "phase5/results"
    cal = pd.DatetimeIndex(
        pd.read_csv(base / "calendar.csv", parse_dates=["date"]).date
    )
    for feed in ("primary", "second"):
        folder = root / "phase7" / feed
        market = Market(base / feed, cal)
        allowed = correlation_filter(market)
        tapes = books(folder)
        stats, curves, ledgers, positions = [], [], [], []
        for case in ("main", "stress", "later"):
            for rule in rules():
                t, e, u = replay(market, tapes[rule.book], rule, CASES[case], allowed)
                if t.empty:
                    raise ValueError(f"No completed trades for {rule.name}")
                key = {"case": case, "name": rule.name}
                t["pnl"] = t.proceeds - t.paid
                t["maturity"] = [market.days[i] for i in t.mature_at]
                stats.append(
                    {
                        **asdict(rule),
                        **key,
                        **summarize(t, e, market.months),
                        "top5": t.pnl.nlargest(5).sum(),
                        "realized": t.pnl.sum(),
                    }
                )
                ledgers.append(t.assign(**key))
                positions.extend({**p, **key} for p in u)
                curves.append(e.assign(**key))
                if rule.name == "20" and case == "main":
                    detail = paths(market, t)
                    detail.to_csv(folder / "paths.csv", index=False)
                    summarize_paths(detail).to_csv(folder / "path_summary.csv")
            print(feed, case, flush=True)
        ledger = pd.concat(ledgers, ignore_index=True)
        summary = pd.DataFrame(stats)
        for case, g in ledger.groupby("case"):
            base_rows = g[g.name == "20"]
            original = set(zip(base_rows.ticker, base_rows.entry, strict=True))
            wins = {(t.ticker, t.entry) for t in base_rows.itertuples() if t.net >= 20}
            for name, z in g.groupby("name"):
                keys = set(zip(z.ticker, z.entry, strict=True))
                mask = summary.case.eq(case) & summary.name.eq(name)
                summary.loc[mask, ["retained", "winners", "new_entries"]] = [
                    len(wins & keys),
                    len(wins),
                    len(keys - original),
                ]
        for name, df in [
            ("trades", ledger),
            ("equity", pd.concat(curves)),
            ("summary", summary),
            ("positions", pd.DataFrame(positions)),
        ]:
            df.to_csv(folder / (name + ".csv"), index=False)
        del curves, ledgers, ledger, market, allowed


if __name__ == "__main__":
    run(Path(sys.argv[1]))
