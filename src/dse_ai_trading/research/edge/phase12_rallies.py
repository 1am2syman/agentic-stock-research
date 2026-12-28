"""Distinguish overlapping 50% windows from entry signals usable in real time."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from .phase4 import Costs
from .phase11 import STYLES


def separated(entries, connected=False):
    """Yield indices for disjoint windows or first entry of each connected group."""
    last = -60
    for i in entries:
        if i - last >= 60:
            yield i
            last = i
        elif connected:
            last = i


def run(root):
    src = root / "phase11"
    dest = root / "phase12"
    m = np.load(src / "market.npz")
    days = m["dates"].tolist()
    dates = dict(zip(days, range(len(days)), strict=True))
    events = pd.read_csv(src / "events.csv.gz")
    e = events[events.target == 50].copy()
    e["i"] = e.entry.map(dates)
    s = pd.read_csv(src / "signals.csv")
    e = e.merge(
        s[["ticker", "date", *STYLES]],
        how="left",
        on=["ticker", "date"],
        validate="one_to_one",
    )
    e["any_signal"] = e[list(STYLES)].eq(True).any(axis=1)
    out = []
    cost = Costs()
    for name, group in e[e.hit].groupby("ticker"):
        b = m["prices"][m["names"].tolist().index(name)]
        signals = s[s.ticker == name].set_index("i")
        entries = sorted(group.i)
        clustered = set(separated(entries, True))
        for start in separated(entries):
            path = b[start : start + 60]
            price = path[0, 0]
            first = np.flatnonzero(path[:, 2] >= price * 1.5 - 1e-9)[0]
            low = path[:first, 1].min() if first else np.nan
            prior = signals[(signals.index >= start - 6) & (signals.index < start)]
            inside = signals[
                (signals.index >= start - 1) & (signals.index < start + first)
            ]
            point = start + first
            practical = []
            for i in inside.index:
                j = int(i) + 1
                op = b[j, 0]
                if abs(op / b[j - 1, 3] - 1) > 0.03000001 or b[j - 1, 2] <= b[j - 1, 1]:
                    continue
                if j + 2 > point:
                    continue
                # Descriptive upside from the first identifiable entry to the original hit.
                practical.append((j, cost.net(op, b[point, 3]), 100 * (op / price - 1)))
            at, net, spent = practical[0] if practical else (None, np.nan, np.nan)
            out.append(
                {
                    "ticker": name,
                    "entry": days[start],
                    "first_hit": days[point],
                    "days": first + 1,
                    "pre_low": 100 * (low / price - 1),
                    "start_price": price,
                    "connected": start in clustered,
                    "on_start": start - 1 in signals.index,
                    "prior6": len(prior) > 0,
                    "detected": len(inside) > 0,
                    "identified_entry": days[at] if at is not None else "",
                    "move_used": spent,
                    "hit_close_net": net,
                    "terminal": cost.net(price, path[-1, 3]),
                    "early_stop": bool((path[:first, 3] <= price * 0.95).any()),
                }
            )
    rallies = pd.DataFrame(out)
    rallies.to_csv(dest / "rallies.csv", index=False)
    rows = []
    for field in ["any_signal", *STYLES]:
        mask = e[field].eq(True)
        rows.append(
            {
                "style": field,
                "n": mask.sum(),
                "hits": e.loc[mask, "hit"].sum(),
                "rate": 100 * e.loc[mask, "hit"].mean(),
                "miss_rate": 100 * e.loc[~mask, "hit"].mean(),
            }
        )
    pd.DataFrame(rows).to_csv(dest / "rally_signals.csv", index=False)
    print(
        len(e),
        e.hit.sum(),
        len(rallies),
        rallies.ticker.nunique(),
        rallies.connected.sum(),
    )
    print(
        rallies.describe(include="all").T.to_string(),
        rallies.ticker.value_counts().head(),
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
