"""Separate cash, settlement and opening-liquidity assumptions on OST dates."""

import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from .phase4 import Costs
from .phase5_run import Market
from .phase7 import correlation_filter
from .phase7_signals import ranks
from .phase8 import indicators
from .phase9 import PORTS, summary
from .phase9_cash import Plan, simulate
from .phase10 import FILTERS, book


def prior_bar(bars, i):
    # The broker adapter uses hi > lo as its eligibility gate. Here the
    # prior session determines that gate and only today's open is visible.
    op = bars[i, 0]
    if i == 0 or not np.isfinite(op):
        return op, np.nan, np.nan, np.nan, 0
    prev = bars[i - 1]
    volume = np.nan_to_num(bars[max(0, i - 20) : i, 4], nan=0.0)
    return op, prev[1], prev[2], prev[3], np.quantile(volume, 0.1)


def cases():
    no = Plan("none")
    bill = Plan("bills", 0.07, 0.4, 91, observed_sundays=True)
    net = replace(bill, income_tax=0.10, lot_fee=100, delay=2)
    yield "control", no, Costs(), False, 0
    yield "sale3", no, Costs(10, 3, 2), False, 0
    yield "cash3", no, Costs(10, 2, 3), False, 0
    yield "both3", no, Costs(10, 3, 3), False, 0
    yield "delay", no, Costs(), False, 3
    yield "prior", no, Costs(), True, 0
    yield "prior_sale3", no, Costs(10, 3, 2), True, 0
    yield "prior_cash3", no, Costs(10, 2, 3), True, 0
    yield "prior_both3", no, Costs(10, 3, 3), True, 0
    yield "prior_delay", no, Costs(), True, 3
    yield "prior_stress", no, Costs(25, 3, 3), True, 0
    yield "prior_severe", no, Costs(50, 3, 3), True, 0
    yield "accessible", Plan("instant", 0.04), Costs(), True, 0
    yield "deposit", Plan("deposit", 0.054, 0.4, 30, 2), Costs(), True, 0
    yield "bills", bill, Costs(), True, 0
    yield "net_bills", net, Costs(), True, 0
    yield "lagged", replace(net, historical=True), Costs(), True, 0
    yield "matched", replace(no, historical=True), Costs(), True, 0


def run(root):
    dest = root / "phase10/verified"
    index = pd.read_csv(dest / "index.csv", index_col="date").close
    m = Market(dest, pd.DatetimeIndex(index.index))
    levels = index.loc[m.days].reset_index(drop=True)
    allowed = correlation_filter(m)
    signals = indicators(m, levels)
    data = pd.read_csv(dest / "features.csv")
    past = ranks(data[data.date <= m.days[-1]])
    paths, orders, rows = [], [], []

    def opening(name, i):
        return prior_bar(m.prices[name], i)

    for policy in (*PORTS, "fixed"):
        for method in ["base"] if policy == "fixed" else FILTERS:
            tape = {} if policy == "fixed" else book(past, PORTS[policy][1], method)
            for label, plan, cost, prior, delay in cases():
                if method not in (
                    "base",
                    "liquid",
                    "broad",
                    "rotate",
                    "risk_ok",
                    "clean",
                ) and not label.startswith("prior"):
                    continue
                if policy == "fixed" and not plan.term and label != "accessible":
                    continue
                path, bids = simulate(
                    m,
                    tape,
                    "X2" if policy == "fixed" else policy,
                    allowed,
                    levels.to_numpy(),
                    signals,
                    plan,
                    freeze=delay,
                    cost=cost,
                    opening_bar=opening if prior else None,
                )
                key = {"policy": policy, "method": method, "scenario": label}
                paths.append(path.assign(**key))
                if len(bids):
                    orders.append(bids.assign(**key))
                rows.append(
                    {
                        **key,
                        **summary(path.nav),
                        "end": path.date.iloc[-1],
                        "fills": int(bids.qty.gt(0).sum()),
                        "skips": int((bids.qty.eq(0) & bids.full.gt(0)).sum()),
                        "reduced": int((bids.qty.gt(0) & bids.qty.lt(bids.full)).sum()),
                        "waiting": path.waiting.iloc[-1],
                        "income": path.income.iloc[-1],
                        "locked": path.locked.iloc[-1],
                    }
                )
        print(policy, len(rows), flush=True)
    for name, x in [
        ("execution", pd.DataFrame(rows)),
        ("paths", pd.concat(paths)),
        ("orders", pd.concat(orders)),
    ]:
        x.to_csv(dest / (name + ".csv"), index=False)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
