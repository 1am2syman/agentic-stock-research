import sys
from pathlib import Path

import numpy as np
import pandas as pd

from dse_ai_trading.research.edge.phase11 import STYLES, features, labels

p = Path(sys.argv[1])
m = np.load(p / "market.npz")
dates = m["dates"]
rows = []
audit = []
for name, b in zip(m["names"], m["prices"], strict=False):
    f = features(b)
    valid, won = labels(b, 20, 20)
    eligible = f.ok.to_numpy()[:-1]
    ok = eligible & valid.to_numpy()
    i = np.flatnonzero(ok)
    op = b[1:, 0]
    gap = np.abs(op / b[:-1, 3] - 1)
    audit.append(
        [
            name,
            eligible.sum(),
            (eligible & ~np.isfinite(gap)).sum(),
            (eligible & (gap > 0.03000001)).sum(),
            ok.sum(),
        ]
    )
    rows.append(
        pd.DataFrame(
            {
                "ticker": name,
                "i": i,
                "date": dates[i],
                "hit": won.to_numpy()[i].astype(float),
                "atr": f.atr.to_numpy()[i] / b[i, 3],
                "value": f.value.to_numpy()[i],
            }
        )
    )
a = pd.DataFrame(audit, columns=["ticker", "eligible", "missing", "gap", "complete"])
a.to_csv(p / "exclusions.csv", index=False)
print(a.sum(numeric_only=True))
x = pd.concat(rows, ignore_index=True)
s = pd.read_csv(p / "signals.csv")
x = x.merge(s[["ticker", "i", *STYLES]], on=["ticker", "i"], how="left")
x["vol"] = pd.cut(x.atr, [0, 0.02, 0.035, 0.05, 0.08, 1])
x["liquidity"] = pd.cut(x.value, [0, 15e6, 50e6, 150e6, np.inf])
out = []
for style in STYLES:
    mask = x[style].eq(True)
    x["control"] = x.hit.mask(mask)
    x["peer"] = x.groupby(["i", "vol", "liquidity"], observed=True).control.transform(
        "mean"
    )
    g = x[mask & x.peer.notna()].copy()
    g["effect"] = 100 * (g.hit - g.peer)
    g["month"] = g.date.str[:7]
    for label, start, end in [
        ("early", "2017", "2022"),
        ("middle", "2022", "2025"),
        ("recent", "2025", "2027"),
    ]:
        sub = g[(g.date >= start) & (g.i + 20 < np.searchsorted(dates, end))]
        monthly = sub.groupby("month").effect.agg(["sum", "size"])
        rng = np.random.default_rng(11)
        ids = rng.integers(0, len(monthly), size=(2000, len(monthly)))
        boot = monthly["sum"].to_numpy()[ids].sum(1) / monthly["size"].to_numpy()[
            ids
        ].sum(1)
        lo, hi = np.percentile(boot, [2.5, 97.5])
        out.append(
            [
                style,
                label,
                len(sub),
                sub.hit.mean() * 100,
                sub.peer.mean() * 100,
                sub.effect.mean(),
                lo,
                hi,
            ]
        )
y = pd.DataFrame(
    out, columns=["style", "period", "n", "hit", "control", "edge", "lo", "hi"]
)
y.to_csv(p / "controls.csv", index=False)
print(y.round(2).to_string(index=False))
