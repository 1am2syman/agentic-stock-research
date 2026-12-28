"""Point-in-time technical features and separate forward opportunity labels."""

import csv
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from ..inputs import read_object

STYLES = (
    "range",
    "recovery",
    "momentum",
    "breakout",
    "accumulation",
    "rotation",
    "pullback",
)
HORIZONS = ((5, 5), (10, 10), (15, 15), (20, 20), (30, 30), (50, 60))


def panel(root):
    src = root / "phase10/verified"
    names = sorted(read_object(root / "paired.json"))
    dates = pd.read_csv(src / "days.csv").date.tolist()
    n = len(dates)
    prices = np.full((len(names), n + 1, 5), np.nan)
    lookup = dict(zip(names, range(len(names)), strict=True))
    with (src / "prices.csv").open() as f:
        rows = csv.reader(f)
        next(rows)
        for name, i, *values in rows:
            prices[lookup[name], int(i)] = values
    dates.append("2026-12-28")
    bar = {}
    for j, name in enumerate([*names, "DSEX"]):
        with (root / "phase3/bars-2026-12-28" / f"{name}.csv").open() as f:
            bar = list(csv.DictReader(f))[-1]
        assert bar["date"] == dates[-1]
        if name != "DSEX":
            prices[j, -1] = [bar[k] for k in ("open", "low", "high", "close", "volume")]
    index = pd.read_csv(src / "index.csv").close.tolist() + [float(bar["close"])]
    start = dates.index("2017-01-01")
    return names, dates[start:], prices[:, start:], pd.Series(index[start:])


def features(bars):
    o, low, high, close, vol = [pd.Series(column) for column in bars.T]
    w = close.rolling(20)
    avg = w.mean()
    ma50 = close.rolling(50).mean()
    ret = close.pct_change(20, fill_method=None)
    top = high.shift().rolling(20).max()
    floor = low.shift().rolling(20).min()
    width = top / floor - 1
    loc = (close - floor) / (top - floor).replace(0, np.nan)
    rv = vol / vol.shift().rolling(20).mean().replace(0, np.nan)
    q = vol.rolling(20).quantile(0.1)
    active = ((high > low) & (vol > 0)).rolling(20).sum()
    value = (close * vol).rolling(20).median()
    ok = (w.count() == 20) & (active >= 18) & (value >= 7e6) & (q * close * 0.05 >= 1e5)
    flow = pd.Series(np.sign(close.diff()) * vol).rolling(10).sum() / vol.rolling(
        10
    ).sum().replace(0, np.nan)
    atr = (
        pd.concat(
            [high - low, (high - close.shift()).abs(), (low - close.shift()).abs()],
            axis=1,
        )
        .max(axis=1)
        .rolling(14)
        .mean()
    )
    typical = (high + low + close) / 3
    money = typical * vol
    mfi = money.where(typical.diff() > 0, 0).rolling(14).sum() / money.rolling(
        14
    ).sum().replace(0, np.nan)
    quiet = vol.rolling(5).mean() < 0.7 * vol.shift(5).rolling(15).mean()
    spring = (low < floor) & (close > floor) & (close > o)
    return pd.DataFrame(
        {
            "ok": ok,
            "ret": ret,
            "q": q,
            "atr": atr,
            "value": value,
            "support": floor,
            "resistance": top,
            "ma": avg,
            "rv": rv,
            "flow": flow,
            "quiet": quiet,
            "spring": spring,
            "compressed": width < 0.1,
            "positive_flow": flow > 0,
            "money": mfi > 0.6,
            "converging": (avg / ma50 - 1).abs() < 0.02,
            "absorption": (rv > 1.5)
            & (low <= floor * 1.02)
            & (close >= (high + low) / 2),
            "fib": loc.between(0.382, 0.618),
            "range": width.between(0.07, 0.25) & loc.between(0, 0.25) & (close > o),
            "recovery": spring & (rv >= 1),
            "momentum": (ret > 0.1) & (close > avg) & (avg > ma50) & (rv >= 1),
            "breakout": (close > top) & (rv >= 1.5),
            "accumulation": (width < 0.12) & (flow > 0.2) & quiet,
            "pullback": (avg > ma50)
            & (avg > avg.shift(5))
            & (low <= avg)
            & (close > avg)
            & (close > o),
            "swing": low.rolling(5).min(),
        }
    )


def labels(bars, horizon, target):
    """Last row is reserved for screening and cannot complete a label."""
    high = pd.Series(bars[:-1, 2])
    op = pd.Series(bars[:-1, 0])
    c = pd.Series(bars[:-1, 3])
    peak = high.rolling(horizon).max().shift(-horizon)
    valid = peak.notna() & ((op.shift(-1) / c - 1).abs() <= 0.03000001)
    return valid, peak >= op.shift(-1) * (1 + target / 100) - 1e-9


def prepare(root):
    dest = root / "phase11"
    dest.mkdir(exist_ok=True)
    names, dates, prices, idx = panel(root)
    sectors = read_object(root / "paired.json")
    frames = [features(b) for b in prices]
    ret = pd.concat([f.ret for f in frames], axis=1, ignore_index=True)
    positive = ret.gt(0).where(ret.notna()).astype(float)
    breadth = positive.mean(axis=1)
    market = idx.pct_change(20, fill_method=None)
    regime = np.select(
        [
            breadth < 0.25,
            (market < -0.03) & (breadth < 0.45),
            (market > 0.03) & (breadth >= 0.6),
            (market < 0) & (breadth > breadth.shift(5) + 0.1),
            (market > 0) & (breadth < 0.45),
            market.abs() <= 0.02,
        ],
        ["thin", "bear", "bull", "rebound", "weakening", "sideways"],
        default="selective",
    )
    cal = pd.DataFrame(
        {"date": dates, "level": idx, "breadth": breadth, "regime": regime}
    )
    cal.to_csv(dest / "calendar.csv", index=False)
    fields = [
        "quiet",
        "spring",
        "compressed",
        "positive_flow",
        "money",
        "converging",
        "absorption",
        "fib",
        "leader",
        "sector_lead",
        "expansion",
        *STYLES,
    ]
    rows = []
    events = []
    signals = []
    for name, f, b in zip(names, frames, prices, strict=True):
        peers = [
            k for k, t in enumerate(names) if t != name and sectors[t] == sectors[name]
        ]
        group = ret[peers]
        sector = group.mean(axis=1)
        share = positive[peers].mean(axis=1)
        f["rotation"] = (
            (group.count(axis=1) >= 3)
            & (sector < market)
            & (share > share.shift(5))
            & (f.ret > sector)
            & (f.flow > 0)
        )
        f["leader"] = f.ret > market
        f["sector_lead"] = sector > market
        f["expansion"] = f.rv >= 1.5
        f["momentum"] &= f.leader
        selected = f.ok & f[list(STYLES)].any(axis=1) & f.atr.gt(0)
        signals.append(
            f[selected].assign(
                ticker=name,
                i=f.index[selected],
                date=np.array(dates)[selected],
                regime=regime[selected],
            )
        )
        for target, h in HORIZONS:
            valid, won = labels(b, h, target)
            mask = valid.to_numpy() & f.ok.to_numpy()[:-1]
            ids = np.flatnonzero(mask)
            hits = won.to_numpy()[ids]
            events.extend(
                (name, dates[i], dates[i + 1], target, h, bool(hit))
                for i, hit in zip(ids, hits, strict=True)
            )
            for period, start, end in [
                ("early", "2017", "2022"),
                ("middle", "2022", "2025"),
                ("recent", "2025", "2027"),
            ]:
                a = np.searchsorted(dates, start)
                z = np.searchsorted(dates, end)
                take = (ids >= a) & (ids + h < z)
                use = ids[take]
                y = hits[take]
                flags = f.iloc[use][fields].to_numpy(bool)
                rows.extend(
                    (period, target, key, len(use), int(y.sum()), int(n), int(w))
                    for key, n, w in zip(
                        fields, flags.sum(0), flags[y].sum(0), strict=True
                    )
                )
    scores = (
        pd.DataFrame(
            rows, columns=["period", "target", "feature", "all", "wins", "n", "hits"]
        )
        .groupby(["period", "target", "feature"])
        .sum()
        .reset_index()
    )
    scores["rate"] = 100 * scores.hits / scores.n
    scores["base"] = 100 * scores.wins / scores["all"]
    scores["lift"] = scores.rate - scores.base
    scores.to_csv(dest / "scores.csv", index=False)
    pd.DataFrame(
        events, columns=["ticker", "date", "entry", "target", "sessions", "hit"]
    ).to_csv(
        dest / "events.csv.gz",
        index=False,
        compression={"method": "gzip", "compresslevel": 1},
    )
    tape = pd.concat(signals, ignore_index=True).sort_values(
        ["date", "value", "ticker"], ascending=[True, False, True]
    )
    tape.to_csv(dest / "signals.csv", index=False)
    np.savez(
        dest / "market.npz", prices=prices, names=np.array(names), dates=np.array(dates)
    )
    print(len(events), len(tape), cal.tail(1), flush=True)


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
