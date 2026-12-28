import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from dse_ai_trading.research.edge.engine import fingerprint, load
from dse_ai_trading.research.edge.phase3 import inputs
from dse_ai_trading.research.edge.phase9 import load_feed

p = Path(sys.argv[1])
root = p.parent
sectors, locks, cut = inputs(root)


def walk(feed, d):
    e = pd.read_csv(root / "phase8" / feed / "equity.csv", low_memory=False)
    e = e[e.case == "main"]
    nav = e.pivot(index="date", columns=["rule", "ranker", "policy"], values="nav")
    out = []
    for y in range(2020, 2027):
        start = str(y - 3)
        train = nav[(nav.index >= start) & (nav.index < str(y))]
        prev = nav[nav.index < start]
        first = prev.iloc[-1] if len(prev) else pd.Series(1e6, index=train.columns)
        dd = 1 - train / train.cummax().clip(lower=first, axis=1)
        ret = train.iloc[-1] / first - 1
        ok = ret[dd.max() <= 0.15]
        test = nav[nav.index.str.startswith(str(y))].iloc[-1] / train.iloc[-1] - 1
        choice = ok.idxmax() if len(ok) and ok.max() > 0 else None
        out.append(
            [
                y,
                "/".join(choice) if choice else "cash",
                100 * ok.max() if len(ok) else 0,
                100 * test[choice] if choice else 0,
                100 * test["15CB", "risk", "X2"],
            ]
        )
    w = pd.DataFrame(out, columns=["year", "picked", "train", "next", "leader"])
    w.to_csv(d / "walk.csv", index=False)
    print(
        feed,
        "walk",
        w.to_string(index=False),
        ((1 + w[["next", "leader"]] / 100).prod() - 1) * 100,
    )


def boot(d):
    x = pd.read_csv(d / "paths.csv")
    rng = np.random.default_rng(92026)
    idx = (rng.integers(0, 120, (5000, 20, 1)) + np.arange(6)) % 120
    idx = idx.reshape(5000, 120)
    rows = []
    for (policy, plan), g in x.groupby(["policy", "plan"]):
        if plan == "historical":
            continue
        v = (
            g.groupby(g.date.str[:7])
            .nav.last()
            .reindex(pd.period_range("2017-01", "2026-12", freq="M").astype(str))
            .ffill()
            .to_numpy()
        )
        a = np.diff(np.log(np.r_[1e6, v]))
        assert len(a) == 120
        c = np.cumsum(a[idx], axis=1)
        dd = 100 * (
            1
            - np.exp((c - np.maximum.accumulate(np.maximum(0, c), axis=1)).min(axis=1))
        )
        annual = 100 * np.expm1(c[:, -1] / 10)
        rows.append(
            [
                policy,
                plan,
                *np.percentile(annual, [2.5, 50, 97.5]),
                np.mean(dd > 15) * 100,
                np.percentile(dd, 95),
            ]
        )
    pd.DataFrame(
        rows, columns=["policy", "plan", "low", "mid", "high", "over15", "dd95"]
    ).to_csv(d / "bootstrap.csv", index=False)


def profile(feed, d):
    m, index, _tapes, _cal = load_feed(root, feed)
    src = "ost" if feed == "primary" else "archive"
    days_all = pd.read_csv(root / "phase5/results" / feed / "days.csv").date.tolist()
    offset = len(days_all) - len(m.days)
    close = pd.DataFrame({k: v[:, 3] for k, v in m.prices.items()})
    vol = pd.DataFrame({k: v[:, 4] for k, v in m.prices.items()})
    turn = (close * vol).sum(axis=1)
    liq = turn.rolling(20).mean() / turn.rolling(120).mean()
    r = close.pct_change(20, fill_method=None)
    breadth = r.gt(0).sum(axis=1) / r.count(axis=1)
    sector = r.T.groupby(sectors).mean().T
    market = index.pct_change(20)
    sec = sector.sub(market, axis=0)
    cand = pd.read_csv(root / "phase7" / feed / "candidates.csv").set_index(
        ["ticker", "date"]
    )
    other = "archive" if feed == "primary" else "ost"
    t = pd.read_csv(root / "phase8" / feed / "trades.csv", low_memory=False).query(
        'case=="main" and rule=="15CB" and ranker=="risk" and policy=="X2"'
    )
    rows = []
    charts = {}
    for a in t.to_records(index=False):
        i = a.at - 1
        k = a.ticker
        date = a.signal
        arr = m.prices[k]
        history = days_all[offset + i - 119 : offset + i + 1]
        left = (
            arr[i - 119 : i + 1]
            if i >= 119
            else pd.read_csv(root / src / (k + ".csv"), index_col=0)
            .reindex(history)[["open", "low", "high", "close", "volume"]]
            .to_numpy()
        )
        right = arr[a.at : a.at + a.held]
        c = left[:, 3]
        v = left[:, 4]
        s = sectors[k]
        b = cand.loc[(k, date)]
        daily = right[:, 3] / np.r_[c[-1], right[:-1, 3]] - 1
        peak = np.nanargmax(right[:, 2])
        relative = market[i]
        sector_return = sec[str(s)].to_numpy(dtype=float)[int(i)]
        floor = (
            "floor window"
            if "2020-03-19" <= date < "2021-06-20"
            or "2022-07-31" <= date < "2024-01-21"
            else "other dates"
        )
        row = {
            "ticker": k,
            "entry": a.entry,
            "signal": date,
            "exit": a.exit,
            "net": a.net,
            "pnl": a.pnl,
            "sector": s,
            "trend": b.regime,
            "breadth": "unknown"
            if not np.isfinite(breadth[i])
            else "broad"
            if breadth[i] >= 0.5
            else "narrow",
            "liquidity": "high"
            if liq[i] >= 1
            else "low"
            if np.isfinite(liq[i])
            else "unknown",
            "floor": floor,
            "lead": "unknown"
            if not np.isfinite(sector_return)
            else "leading"
            if sector_return > 0
            else "lagging",
            "sector_excess": b.sector,
            "rs20": 100 * (r.loc[i, k] - relative),
            "acceleration": 100
            * (r.loc[i, k] - relative - r.loc[i - 5, k] + market[i - 5])
            if i >= 5
            else np.nan,
            "obv": b.obv,
            "mfi": b.money,
            "contract": -b.contraction,
            "prior120": len(c) - np.isnan(c).sum(),
            "breakout": 100 * (c[-1] / np.nanmax(left[-21:-1, 2]) - 1),
            "gain60": 100 * (c[-1] / c[-61] - 1) if len(c) > 60 else np.nan,
            "mfe": 100 * (np.nanmax(right[:, 2]) / a.price - 1),
            "mae": 100 * (np.nanmin(right[:, 1]) / a.price - 1),
            "peak_session": peak,
            "largest_move": 100 * np.nanmax(abs(daily)),
            "distribution": int(
                sum(
                    (daily < 0)
                    & (right[:, 4] >= 1.5 * np.nanmean(v[-20:]))
                    & (np.arange(len(right)) >= peak)
                )
            ),
            "giveback": 100 * (1 - a.exit_price / right[peak, 2]),
            "extended": a.extended,
        }
        for h in [1, 2, 5, 10, 20]:
            row["t" + str(h)] = (
                100 * (right[h, 3] / a.price - 1) if len(right) > h else np.nan
            )
        if a.net >= 20:
            z = pd.read_csv(root / other / (k + ".csv"), index_col=0)
            days = history + m.days[a.at : a.at + a.held]
            alt = z.close.reindex(days).to_numpy()
            bars = np.vstack([left, right])
            ratio = bars[:, 3] / alt
            row.update(
                peer_bars=np.isfinite(ratio).sum(),
                max_difference=100 * np.nanmax(abs(ratio - 1)),
                ratio_jump=100 * np.nanmax(abs(ratio[1:] / ratio[:-1] - 1)),
                peer_gross=100
                * (z.open.get(a.exit, np.nan) / z.open.get(a.entry, np.nan) - 1),
                gross=100 * (a.exit_price / a.price - 1),
            )
            charts[k + " " + a.entry] = {
                "dates": days,
                "split": len(left),
                "bars": np.round(bars, 4).tolist(),
                "peer": np.round(alt, 4).tolist(),
            }
        rows.append(row)
    x = pd.DataFrame(rows)
    x.to_csv(d / "profiles.csv", index=False)
    (d / "charts.json").write_text(json.dumps(charts).replace("NaN", "null"))
    groups = []
    for key in ["trend", "breadth", "liquidity", "floor", "lead"]:
        for name, g in x.groupby(key):
            groups.append(
                [
                    key,
                    name,
                    len(g),
                    g.net.mean(),
                    g.net.median(),
                    (g.net > 0).mean() * 100,
                    sum(g.net >= 20),
                    g.pnl.sum(),
                ]
            )
    pd.DataFrame(
        groups, columns=["group", "label", "n", "mean", "median", "win", "big", "pnl"]
    ).to_csv(d / "regimes.csv", index=False)
    print(feed, "winners", len(charts), flush=True)


def audit_data():
    for num, src in enumerate(["ost", "archive"]):
        bars, index = load(root / src, sectors, cut)
        assert fingerprint(bars, index, sectors, cut) == locks[num]["data"]
        del bars, index
    a = []
    for f in ["primary", "second"]:
        folder = root / "phase5/results" / f
        days = pd.read_csv(folder / "days.csv").date
        z = pd.read_csv(folder / "prices.csv")
        z["date"] = days.to_numpy()[z.session.to_numpy(dtype=int)]
        a.append(z.set_index(["ticker", "date"]).drop(columns="session"))
    x, y = a
    idx = x.index.intersection(y.index)
    x = x.loc[idx]
    y = y.loc[idx]
    gap = abs(x / y - 1)
    s = pd.DataFrame(
        {
            "volume_diff": x.volume != y.volume,
            "close_1": gap.close > 0.010000001,
            "open_1": gap.open > 0.010000001,
            "delta_1": abs(
                x.close.pct_change(fill_method=None)
                - y.close.pct_change(fill_method=None)
            )
            > 0.01,
        }
    )
    s.loc[~s.index.get_level_values(0).duplicated(), "delta_1"] = False
    by = s.groupby(level="ticker").mean() * 100
    by["common"] = s.groupby(level="ticker").size()
    by.to_csv(p / "feeds.csv")
    print("gap", s.mean())


audit_data()
for feed in ["primary", "second"]:
    d = p / feed
    boot(d)
    walk(feed, d)
    profile(feed, d)
