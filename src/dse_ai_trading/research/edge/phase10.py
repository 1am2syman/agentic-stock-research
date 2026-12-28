"""OST-only breadth, sector recovery and ex-ante liquidity comparisons."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from .engine import load
from .phase3 import inputs
from .phase4 import Costs
from .phase5_run import Market, summarize
from .phase7 import correlation_filter
from .phase7_signals import ranks
from .phase8 import indicators, replay
from .phase9 import PORTS
from .phase10_prepare import restore

FILTERS = (
    "base",
    "broad",
    "ma20",
    "ma50",
    "ad",
    "highs",
    "rotate",
    "accelerate",
    "follow",
    "liquid",
    "risk_ok",
    "broad_liquid",
    "rotate_liquid",
    "clean",
)


def share(above, valid):
    return (above & valid).sum(axis=1) / valid.sum(axis=1).replace(0, np.nan)


def breadth(c):
    ret = c.pct_change(20, fill_method=None)
    result = pd.DataFrame(index=c.index)
    result["broad"] = share(ret.gt(0), ret.notna())
    for n in (20, 50):
        avg = c.rolling(n).mean()
        result[f"ma{n}"] = share(c.gt(avg), avg.notna())
        result[f"valid{n}"] = avg.count(axis=1)
    d = c.diff()
    result["ad"] = (d.gt(0).sum(axis=1) - d.lt(0).sum(axis=1)).rolling(5).sum()
    prior = c.shift().rolling(20)
    result["highs"] = c.gt(prior.max()).sum(axis=1) - c.lt(prior.min()).sum(axis=1)
    result["valid"] = ret.count(axis=1)
    return result


def enrich(bars, index, mapping, tape, dest):
    def matrix(field):
        return bars.pivot(index="date", columns="ticker", values=field).reindex(
            index.index
        )

    c = matrix("close")
    v = matrix("volume")
    active = matrix("high").gt(matrix("low")) & v.gt(0)
    market = breadth(c)
    market.to_csv(dest / "breadth.csv")
    ret = c.pct_change(20, fill_method=None)
    idx = index.close.pct_change(20, fill_method=None)
    rs = ret.sub(idx, axis=0)
    accel = rs.diff(5)
    jump = c.pct_change(fill_method=None).abs().gt(0.120000001)
    surge = v.gt(10 * v.shift().rolling(20).median().clip(lower=1))
    follow = (c.diff().gt(0) & v.ge(v.shift().rolling(20).mean())).rolling(5).max()
    period = c.index >= "2017-01-01"
    obs = c.notna().cummax().loc[period]
    gap = obs & c.loc[period].isna()
    stale = c.diff().eq(0).rolling(5).sum().eq(5)
    audit = pd.DataFrame(
        {
            "first": c.apply(pd.Series.first_valid_index),
            "last": c.apply(pd.Series.last_valid_index),
            "bars": c.loc[period].count(),
            "missing": gap.sum(),
            "sundays": gap.loc[gap.index.day_of_week == 6].sum(),
            "inactive": (c.notna() & ~active).loc[period].sum(),
            "flat5": stale.loc[period].sum(),
            "jump": jump.loc[period].sum(),
            "surge": surge.loc[period].sum(),
        }
    )
    audit.to_csv(dest / "audit.csv")
    flagged = (jump | surge).loc[period].stack()
    flagged[flagged].to_frame("flag").join(c.stack().rename("close")).join(
        jump.stack().rename("jump")
    ).join(surge.stack().rename("surge")).to_csv(dest / "flags.csv")
    rows = []
    for row in tape.itertuples():
        k = row.ticker
        i = c.index.get_loc(pd.Timestamp(row.date))
        peers = [s for s in c.columns if s != k and mapping[s] == mapping[k]]
        now = ret.iloc[i][peers].dropna()
        old = ret.iloc[i - 5][peers].dropna()
        same = now.index.intersection(old.index)
        diff = now[same].gt(0).mean() - old[same].gt(0).mean()
        recent = slice(i - 19, i + 1)
        volume = v[k].iloc[recent]
        turn = (volume * c[k].iloc[recent]).median()
        n = active[k].iloc[recent].sum()
        q = volume.quantile(0.1)
        liquid = n >= 18 and volume.tail(5).notna().all() and turn >= 1e7 and q > 0
        rows.append(
            {
                "rotate": len(same) >= 3
                and now[same].mean() < idx.iloc[i]
                and diff > 0,
                "sector_change": diff,
                "peers": len(same),
                "rs20": rs[k].iloc[i],
                "accel": accel[k].iloc[i],
                "accelerate": accel[k].iloc[i] > 0,
                "follow": follow[k].iloc[i] == 1,
                "days_active": n,
                "turnover20": turn,
                "q10": q,
                "liquid": liquid,
                "clean": not (
                    jump[k].iloc[recent].any()
                    or surge[k].iloc[recent].any()
                    or volume.isna().any()
                ),
            }
        )
    out = tape.reset_index(drop=True).join(pd.DataFrame(rows))
    daily = market.reindex(pd.to_datetime(out.date)).reset_index(drop=True)
    for key in ("broad", "ma20", "ma50"):
        out[key] = daily[key] >= 0.5
    for key in ("ad", "highs"):
        out[key] = daily[key] > 0
    out["risk_ok"] = out.probability.isna() | out.probability.lt(0.10)
    out["base"] = True
    out["broad_liquid"] = out.broad & out.liquid
    out["rotate_liquid"] = out.rotate & out.liquid
    return out


def book(frame, rank, method):
    chosen = (
        frame[frame[method]]
        .sort_values([rank, "value", "ticker"], ascending=[False, False, True])
        .copy()
    )
    if method.endswith("liquid"):
        # The existing budget function takes one percent of value.
        chosen["value"] = np.minimum(chosen.value, 5 * chosen.q10 * chosen.close)
    return {day: list(g.itertuples()) for day, g in chosen.groupby("date")}


def run(root):
    mapping, _, cut = inputs(root)
    dest = root / "phase10/verified"
    cr = pd.read_csv(dest / "candidates.csv")
    current = pd.read_csv(dest / "current.csv")
    day = current.date.iloc[0]
    bars, index = load(root / f"phase3/bars-{day}", mapping, day)
    bars, index = restore(bars, index, dest.parent / "special", mapping, day)
    features = enrich(
        bars, index, mapping, pd.concat([cr, current], ignore_index=True), dest
    )
    features.to_csv(dest / "features.csv", index=False)
    del bars
    past = ranks(features[features.date <= cut])
    m = Market(dest, pd.DatetimeIndex(index.index[:-1]))
    allowed = correlation_filter(m)
    levels = index.close.loc[m.days].reset_index(drop=True)
    signals = indicators(m, levels)
    stats, curves, trades, open_lots = [], [], [], []
    for policy, (rule, rank) in PORTS.items():
        for method in FILTERS:
            tape = book(past, rank, method)
            for case, cost in [
                ("main", Costs()),
                ("stress", Costs(25)),
                ("severe", Costs(50)),
                ("later", Costs(10, 3, 3)),
            ]:
                t, e, u = replay(
                    m, tape, rule, policy, cost, allowed, levels.to_numpy(), signals
                )
                key = {"policy": policy, "method": method, "case": case}
                metrics = summarize(t, e, m.months)
                metrics.pop("lower", None)
                stats.append(
                    {
                        **key,
                        **metrics,
                        "eligible": sum(map(len, tape.values())),
                        "big": sum(t.net >= 20),
                    }
                )
                curves.append(e.assign(**key))
                trades.append(t.assign(**key))
                open_lots.extend({**lot, **key} for lot in u)
        print(policy, len(stats), flush=True)
    for name, x in [
        ("summary", pd.DataFrame(stats)),
        ("equity", pd.concat(curves)),
        ("trades", pd.concat(trades)),
        ("positions", pd.DataFrame(open_lots)),
    ]:
        x.to_csv(dest / (name + ".csv"), index=False)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
