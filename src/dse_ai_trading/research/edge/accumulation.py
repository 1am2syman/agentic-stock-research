"""Compare fixed accumulation refinements without reselecting the frozen policy."""

import argparse
import hashlib
from collections import defaultdict
from copy import copy
from pathlib import Path

import numpy as np
import pandas as pd

from ...storage.memory import normalize_ticker
from ..inputs import read_object
from .engine import fingerprint, load, seal
from .execution import Market
from .signals import signals
from .study import metrics, verify

RULE = "accumulation/vwap"
FIRST = 2017
GATES = ("absorption", "turnover", "contraction", "strength", "breakout", "history")


def qualifies(trades):
    """Require repeated observations and survival after removing the largest gain."""
    return (
        len(trades) >= 8
        and len({t["signal"].year for t in trades}) >= 2
        and sum(t["stress"] for t in trades) > max(t["stress"] for t in trades)
    )


def profiles(market, names):
    # Each isolated account sees only one ticker. Preserve the portfolio's bid book.
    isolated = copy(market)
    books = defaultdict(dict)
    for (setup, d), bids in market.bids.items():
        if setup == "accumulation":
            for n in bids:
                books[market.names[n]][setup, d] = [n]
    years = sorted(set(market.days.year))
    eligible, summaries, records = set(), [], []
    for name in names:
        isolated.bids = books[name]
        trades = (
            isolated.simulate(dict.fromkeys(years, RULE))[0] if isolated.bids else []
        )
        for year in range(FIRST, years[-1] + 2):
            prior = [t for t in trades if t["exit"].year < year]
            if qualifies(prior):
                eligible.add((name, year))
        later = []
        for t in trades:
            t["selected"] = (name, t["signal"].year) in eligible
            if t["selected"]:
                later.append(t)
            records.append(t)
        stressed = sorted(t["stress"] for t in later)
        summaries.append(
            {
                "ticker": name,
                "closed": len(trades),
                "next_year": (name, years[-1] + 1) in eligible,
                "later": len(later),
                "years": len({t["signal"].year for t in later}),
                "mean": np.mean([t["net"] for t in later]) if later else None,
                "stress_ex_best": np.mean(stressed[:-1]) if len(later) > 1 else None,
                "repeated": qualifies(later),
            }
        )
    return eligible, pd.DataFrame(summaries), records


def compare_means(base, variant, months):
    """Resample the same calendar months for both arms, preserving empty months."""
    rng = np.random.default_rng(9)
    counts = rng.multinomial(
        len(months), np.full(len(months), 1 / len(months)), size=10000
    )

    def draws(frame):
        grouped = (
            frame.groupby(frame.signal.dt.to_period("M"))
            .net.agg(["sum", "size"])
            .reindex(months, fill_value=0)
        )
        n = counts @ grouped["size"].to_numpy()
        return np.divide(
            counts @ grouped["sum"].to_numpy(),
            n,
            out=np.full(len(n), np.nan),
            where=n > 0,
        )

    delta = draws(variant) - draws(base)
    tail = 0.025 / len(GATES)
    if np.isfinite(delta).sum() < 9500:
        return None, None
    return tuple(np.nanquantile(delta, [tail, 1 - tail]))


def attribution(base, variant):
    held = set(zip(variant.ticker, variant.origin, strict=True))
    keep = np.array(
        [(t.ticker, t.signal) in held for t in base.itertuples()], dtype=bool
    )
    return {
        "retained": int(keep.sum()),
        "added": len(variant) - int(keep.sum()),
        "losses_avoided": int(((base.net < 0) & ~keep).sum()),
        "big_retained": int(((base.net >= 10) & keep).sum()),
        "best5_retained": int(keep[base.net.to_numpy().argsort()[-5:]].sum()),
    }


def replay(features, index, other, mapping, out):
    from .filters import filters

    market = Market(features, index)
    days = market.days
    schedule = dict.fromkeys(range(FIRST, int(days[-1].year) + 1), RULE)
    start = int(days.searchsorted(pd.Timestamp(FIRST, 1, 1)))
    if start >= len(days):
        raise ValueError("Need observations from 2017 onward")
    allowed, summary, records = profiles(market, sorted(mapping))
    verify(records, other)
    samples = pd.DataFrame(records)
    if records:
        later = samples[samples.selected]
        counts = later.groupby("ticker").consistent.sum()
        summary["verified"] = summary.ticker.map(counts).fillna(0).astype(int)
    else:
        summary["verified"] = 0
    summary.to_csv(out / "tickers.csv", index=False)
    samples.to_csv(out / "isolated.csv", index=False)
    masks = filters(features, index)
    masks["base"] = features.accumulation & features.eligible & (features.value >= 7e6)
    masks["history"] = False
    ix = features.index[masks.base]
    masks.loc[ix, "history"] = [
        (features.at[k, "ticker"], features.at[k, "date"].year) in allowed for k in ix
    ]
    last = features.date == days[-1]
    features.loc[last, ["ticker", "close", "resistance", "rvol"]].join(masks).to_csv(
        out / "close.csv", index=False
    )
    months = pd.period_range(days[start], days[-1], freq="M")
    results, ledgers, curves = [], [], []
    base = None
    for gate in ("base", *GATES):
        book = defaultdict(list)
        rows = features.loc[masks[gate]].sort_values(
            ["value", "ticker"], ascending=[False, True]
        )
        for i, j in zip(
            days.get_indexer(rows.date),
            pd.Index(market.names).get_indexer(rows.ticker),
            strict=True,
        ):
            book["accumulation", i].append(j)
        market.bids = book
        trades, path, opened = market.simulate(schedule, start)
        for t in trades:
            t["origin"] = days[t["d"] - 1] if gate == "breakout" else t["signal"]
        verify(trades, other)
        curve = pd.DataFrame(
            path, columns=["date", "equity", "cash", "slots", "drawdown"]
        )
        curves.append(curve.assign(gate=gate))
        if not trades:
            if gate == "base":
                raise ValueError("No completed baseline trades")
            results.append({"gate": gate, "trades": 0, "open_slots": len(opened)})
            continue
        df = pd.DataFrame(trades)
        ledgers.append(df.assign(gate=gate))
        if base is None:
            base = df
        stats, _ = metrics(df, curve, True)
        lower, upper = compare_means(base, df, months)
        results.append(
            {
                "gate": gate,
                **stats,
                **attribution(base, df),
                "losses": int((df.net < 0).sum()),
                "big_wins": int((df.net >= 10).sum()),
                "open_slots": len(opened),
                "delta": df.net.mean() - base.net.mean(),
                "delta_low": lower,
                "delta_high": upper,
            }
        )
    pd.concat(ledgers).to_csv(out / "trades.csv", index=False)
    pd.concat(curves).to_csv(out / "equity.csv", index=False)
    pd.DataFrame(results).to_csv(out / "comparison.csv", index=False)


def run(primary, second, sectors, lock_a, lock_b, output):
    from .accumulation_report import render

    locks = [read_object(lock_a), read_object(lock_b)]
    mapping = read_object(sectors)
    if not mapping or any(normalize_ticker(k) != k or k == "DSEX" for k in mapping):
        raise ValueError("Invalid sector mapping")
    code = hashlib.sha256(
        b"".join(
            (Path(__file__).parent / f).read_bytes()
            for f in ("engine.py", "signals.py", "study.py", "execution.py")
        )
    ).hexdigest()
    if any(
        lock.get("checksum") != seal(lock)
        or lock.get("rule") != RULE
        or lock.get("code") != code
        or lock.get("cutoff") != locks[0]["cutoff"]
        for lock in locks
    ):
        raise ValueError("Expected matching frozen accumulation/vwap runs")
    cutoff = locks[0]["cutoff"]
    feeds = [load(folder, mapping, cutoff) for folder in (primary, second)]
    if feeds[0][0].equals(feeds[1][0]):
        raise ValueError("Provide separate feeds")
    for feed, lock in zip(feeds, locks, strict=True):
        if fingerprint(*feed, mapping, cutoff) != lock["data"]:
            raise ValueError("Feed differs from frozen research snapshot")
    output.mkdir(mode=0o700, parents=True)
    for i, (bars, index) in enumerate(feeds):
        out = output / ("primary", "second")[i]
        out.mkdir()
        observed = bars[bars.date.isin(index.index)]
        features = signals(observed, index, mapping).merge(
            observed, on=["date", "ticker"], validate="1:1"
        )
        replay(features, index, feeds[1 - i], mapping, out)
        del features
    return render(output, cutoff)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("primary", "second", "sectors", "lock-a", "lock-b", "output"):
        parser.add_argument("--" + field, type=Path, required=True)
    print(run(**vars(parser.parse_args())))


if __name__ == "__main__":
    main()
