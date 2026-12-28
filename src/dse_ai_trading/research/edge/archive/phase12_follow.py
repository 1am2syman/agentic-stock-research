import sys
from pathlib import Path

import numpy as np
import pandas as pd

from dse_ai_trading.research.edge.phase12_entry import (
    execution,
    load_bars,
)

p = Path(sys.argv[1])
src = p.parent / "phase11"
m = np.load(src / "market.npz")
names = m["names"].tolist()
days = m["dates"].tolist()
daily = m["prices"]
z = pd.read_csv(p / "intraday.csv")
rows = []
for name, g in z[z.window == "10:00"].groupby("ticker"):
    history = load_bars(src / "bars" / f"{name}.csv")
    b = daily[names.index(name)]
    for r in g.itertuples():
        i = days.index(r.day)
        bars = history.get(r.day, {})
        a = [bars.get(k) for k in range(90, 120, 5)]
        if not all(v and v[4] > 0 for v in a):
            continue
        top = max(v[2] for v in a if v)
        low = min(v[1] for v in a if v)
        if top / low > 1.015:
            continue
        for k in range(120, 235, 5):
            v = bars.get(k)
            if not v:
                break
            if v[3] > top:
                price, cap = execution(bars, k + 5, 5)
                good = r.aligned and r.gap_ok and cap >= 1e5
                rows.append(
                    [name, r.day, k + 5, price, cap, good, 100 * (b[i, 3] / price - 1)]
                )
                break
x = pd.DataFrame(
    rows, columns=["ticker", "day", "minute", "price", "capacity", "eligible", "close"]
)
x.to_csv(p / "afternoon.csv", index=False)
print(len(x), x.eligible.sum(), x[x.eligible].close.median())
f = pd.read_csv(p / "isolated.csv")
ref = f[f.kind == "off"].set_index(["ticker", "entry"])
for arm in [3, 5]:
    a = f[(f.kind == "floor") & (f.arm == arm) & (f.amount == 1.2)].set_index(
        ["ticker", "entry"]
    )
    delta = a.pnl - ref.pnl
    print(
        arm,
        len(delta),
        sum(delta > 1e-6),
        sum(delta < -1e-6),
        delta.sum(),
        delta.nlargest(5).sum(),
    )
    print(delta.nlargest(3), delta.nsmallest(3))
t = pd.read_csv(p / "trades.csv")
x = pd.read_csv(p / "results.csv")
out = []
for row in x.itertuples():
    g = t[t.run == row.run]
    a = g[g.order == "protect"]
    out.append(
        [
            row.run,
            len(a),
            sum(a.net < 0),
            a.net.median(),
            g.pnl.nlargest(5).sum() / g.pnl.sum() * 100,
        ]
    )
q = pd.DataFrame(out, columns=["run", "triggered", "losses", "median", "top5_share"])
q.to_csv(p / "reversals.csv", index=False)
print(q.iloc[[10, 40, 41, 42, 43, 44, 45, 50]])
print(pd.read_csv(p / "extra.csv").head().round(2).to_string(index=False))
