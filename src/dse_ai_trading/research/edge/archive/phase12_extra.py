import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from dse_ai_trading.research.edge.phase12 import (
    Costs,
    Market,
    Plan,
    Protection,
    book,
    correlation_filter,
    indicators,
    metrics,
    prior_bar,
    ranks,
    simulate,
)

p = Path(sys.argv[1])
d = p.parent / "phase10/verified"
idx = pd.read_csv(d / "index.csv", index_col="date").close
m = Market(d, pd.DatetimeIndex(idx.index))
levels = idx.loc[m.days].reset_index(drop=True)
features = indicators(m, levels)
levels = levels.to_numpy()
allow = correlation_filter(m)
f = pd.read_csv(d / "features.csv")
tape = book(ranks(f[f.date <= m.days[-1]]), "risk", "base")


@lru_cache(maxsize=50000)
def opening(name, i):
    return prior_bar(m.prices[name], i)


rows = []
for arm in [3, 4, 5, 6, 8, 10]:
    for plan in [
        Plan("liquid", 0.04),
        Plan(
            "bill",
            0.07,
            0.4,
            91,
            2,
            observed_sundays=True,
            income_tax=0.10,
            lot_fee=100,
        ),
    ]:
        for case, cost, lag in [
            ("base", Costs(), 0),
            ("stress", Costs(25, 3, 3), 0),
            ("severe", Costs(50, 3, 3), 0),
            ("day1", Costs(), 1),
            ("day3", Costs(), 3),
        ]:
            closed = []
            a, b = simulate(
                m,
                tape,
                "X2",
                allow,
                levels,
                features,
                plan,
                freeze=lag,
                cost=cost,
                opening_bar=opening,
                exit_decision=Protection("floor", arm, 1.2).apply,
                closed=closed,
            )
            assert np.allclose(
                a.nav, a.cash + a.waiting + a.locked + a.equity, atol=1e-5, rtol=0
            )
            rows.append(
                dict(
                    arm=arm,
                    cash_plan=plan.name,
                    case=case,
                    **metrics(a, pd.DataFrame(closed), b),
                )
            )
x = pd.DataFrame(rows)
x.to_csv(p / "extra.csv", index=False)
print(x.groupby(["arm", "cash_plan"]).agg({"annual": ["min", "max"], "dd": "max"}))
print(x[x.case == "base"][["arm", "cash_plan", "annual", "dd", "pf", "calmar"]])
