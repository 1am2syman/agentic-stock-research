import sys
from pathlib import Path

import numpy as np
import pandas as pd

from dse_ai_trading.research.edge.phase12 import Market

p = Path(sys.argv[1])
d = p.parent / "phase10/verified"
m = Market(d, pd.DatetimeIndex(pd.read_csv(d / "index.csv").date))
pos = {k: i for i, k in enumerate(m.days)}
x = pd.read_csv(p / "results.csv")
paths = pd.read_csv(p / "paths.csv")
t = pd.read_csv(p / "trades.csv")
assert (
    len(x) == 99
    and len(paths) == 99 * len(m.days)
    and np.allclose(paths.nav, paths.cash + paths.waiting + paths.equity)
    and paths.cash.min() >= 0
)
for k, a in paths.groupby(["arm", "variant", "case"]):
    arm, variant, case = k
    r = x[(x.arm == arm) & (x.variant == variant) & (x.case == case)].iloc[0]
    assert np.isclose((a.nav.iloc[-1] / 1e6 - 1) * 100, r.total) and np.isclose(
        100 * (1 - a.nav / a.nav.cummax()).max(), r.dd
    )
print(x.annual.max(), len(paths))
f = pd.read_csv(p.parent / "phase12/isolated.csv")
f = f[
    (f.kind == "off") | ((f.kind == "floor") & (f.amount == 1.2) & f.arm.isin([3, 5]))
]
z = f.pivot(index=["ticker", "entry"], columns="arm", values="pnl")
assert z.shape == (265, 3) and z.notna().all().all()
diff = z[[3, 5]].sub(z[0], axis=0)
y = diff.groupby(diff.index.get_level_values(1).str[:4]).sum()
y.columns = ["P3", "P5"]
y["omit3"] = y.P3.sum() - y.P3
y["omit5"] = y.P5.sum() - y.P5
y.to_csv(p / "paired.csv")
print(y.round(), diff.sum(), diff[3].nlargest().sum())
rows = []
for r in t.query(
    'arm==0 and variant=="control" and case=="base" and order=="stop"'
).itertuples():
    b = m.prices[r.ticker]
    entry = pos[r.entry]
    exitday = pos[r.exit]
    price = b[entry, 0] * 1.001
    if entry < 20:
        continue
    i = entry + np.flatnonzero(b[entry:exitday, 3] <= 0.95 * price)[0]
    assert b[i, 3] <= 0.95 * price
    future = b[exitday + 1 : exitday + 11, 3]
    c = b[i, 3]
    v = b[i, 4]
    avg = np.nanmean(b[i - 20 : i, 4])
    support = np.nanmin(b[entry - 20 : entry, 1])
    label = (
        "Below prior 20-day low"
        if c < support
        else "High-volume decline"
        if v >= 1.5 * avg and c < b[i - 1, 3]
        else "Other stop"
    )
    if len(future) == 10 and np.isfinite(future).all():
        rows.append(
            [
                r.ticker,
                r.entry,
                r.exit,
                label,
                max(future) >= price,
                100 * (future[-1] / price - 1),
            ]
        )
a = pd.DataFrame(
    rows, columns=["ticker", "entry", "exit", "pattern", "recovered", "day10"]
)
a.to_csv(p / "stops.csv", index=False)
print(
    a.groupby("pattern").agg({"recovered": ["size", "sum", "mean"], "day10": "median"})
)
print(
    t.query(
        'arm==3 and variant=="retry" and case=="base" and reason=="retry"'
    ).pnl.describe()
)
