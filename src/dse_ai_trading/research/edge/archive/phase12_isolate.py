import sys
from pathlib import Path

import numpy as np
import pandas as pd

from dse_ai_trading.research.edge.phase8 import fill_exit
from dse_ai_trading.research.edge.phase12 import (
    Costs,
    Market,
    choices,
    indicators,
    prior_bar,
)

p = Path(sys.argv[1])
d = p.parent / "phase10/verified"
idx = pd.read_csv(d / "index.csv", index_col="date").close
m = Market(d, pd.DatetimeIndex(idx.index))
levels = idx.loc[m.days].reset_index(drop=True)
features = indicators(m, levels)
levels = levels.to_numpy()
cost = Costs()
trades = pd.read_csv(p / "trades.csv")
base = trades[trades.run == 0]
entries = pd.read_csv(p / "orders.csv").query("run==0 and qty>0")
rows = []
cr = pd.read_csv(d / "candidates.csv").set_index(["ticker", "date"])
pos = dict(zip(m.days, range(len(m.days)), strict=False))
for r in entries.to_records(index=False):
    i = pos[r.date]
    b = m.prices[r.ticker]
    op = b[i, 0]
    atr = cr.loc[(r.ticker, m.days[i - 1]), "atr"]
    assert np.isclose(op * r.qty * cost.buy, r.paid)
    for rule in choices():
        t = {
            "price": op,
            "at": i,
            "peak": op,
            "mark": op,
            "left": r.qty,
            "qty": r.qty,
            "atr": atr,
            "paid": r.paid,
            "mature_at": i + 2,
            "low_locked": op,
            "extended": False,
            "reduce": False,
            "pv": 0.0,
            "volume": 0.0,
            "proceeds": 0.0,
            "order": "",
            "weak": 0,
            "blocked": 0,
        }
        for j in range(i, len(m.days)):
            if (
                t["order"]
                and j >= i + 2
                and fill_exit(t, j, prior_bar(b, j), cost, j + 2, m.days[j])
            ):
                break
            rule.apply(t, "X2", j, b, levels, features[r.ticker])
        net = 100 * ((t["proceeds"] + t["left"] * t["mark"] * cost.sell) / r.paid - 1)
        rows.append(
            [
                r.ticker,
                r.date,
                rule.kind,
                rule.arm,
                rule.amount,
                net,
                net * r.paid / 100,
                t["left"] > 0,
                t["order"],
            ]
        )
x = pd.DataFrame(
    rows,
    columns=[
        "ticker",
        "entry",
        "kind",
        "arm",
        "amount",
        "net",
        "pnl",
        "open",
        "reason",
    ],
)
x.to_csv(p / "isolated.csv", index=False)
a = x[x.kind == "off"].merge(base, on=["ticker", "entry"])
assert len(a) == len(base) and np.allclose(a.net_x, a.net_y)
s = (
    x.groupby(["kind", "arm", "amount"])
    .agg(
        mean=("net", "mean"),
        pnl=("pnl", "sum"),
        large=("net", lambda a: (a >= 20).sum()),
        positive=("net", lambda a: (a > 0).sum()),
    )
    .reset_index()
)
print(s.round(2).to_string(index=False))
s.to_csv(p / "isolation.csv", index=False)
