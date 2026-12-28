"""Compare pre-specified X2 protections, breakout nominations and cash plans."""

import sys
from dataclasses import dataclass
from functools import lru_cache
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd

from .phase4 import Costs
from .phase5_run import Market
from .phase7 import correlation_filter
from .phase7_signals import ranks
from .phase8 import decide, indicators
from .phase9 import summary
from .phase9_cash import Plan, simulate
from .phase10 import book
from .phase10_execution import prior_bar


@dataclass(frozen=True)
class Protection:
    kind: str = "floor"
    arm: float = 5
    amount: float = 1.2

    def threshold(self, entry, peak, atr):
        if self.kind == "off" or peak < entry * (1 + self.arm / 100):
            return -np.inf
        if self.kind == "floor":
            return entry * (1 + self.amount / 100)
        if self.kind == "trail":
            return peak * (1 - self.amount / 100)
        if self.kind == "atr":
            return peak - self.amount * atr
        raise ValueError(self.kind)

    def apply(self, t, policy, i, bars, levels, features):
        decide(t, policy, i, bars, levels, features)
        if not t["order"] and bars[i, 3] <= self.threshold(
            t["price"], t["peak"], t["atr"]
        ):
            t["order"] = "protect"


def choices():
    yield Protection("off", 0, 0)
    for arm, amount in product((3, 4, 5, 6, 8, 10), (0, 1.2, 2)):
        yield Protection("floor", arm, amount)
    for kind, values in [("trail", (3, 5, 8)), ("atr", (1.5, 2, 3))]:
        for amount in values:
            yield Protection(kind, 5, amount)


def books(m, folder, base):
    signals = pd.read_csv(folder / "signals.csv")
    cal = pd.read_csv(folder / "calendar.csv").set_index("date")
    assert cal.index[:-1].tolist() == m.days
    yield "core", base
    extra = signals[
        signals.breakout & signals.leader & signals.date.le(m.days[-1])
    ].copy()
    extra["close"] = [m.prices[r.ticker][r.i, 3] for r in extra.itertuples()]
    extra["value"] = extra.value.clip(upper=1e7)
    for label, mask in [
        ("fallback", extra.breakout),
        ("breadth", extra.date.map(cal.breadth).ge(0.50)),
    ]:
        tape = {day: list(rows) for day, rows in base.items()}
        for day, g in extra[mask].groupby("date"):
            rows = tape.setdefault(day, [])
            seen = {r.ticker for r in rows}
            rows.extend(r for r in g.itertuples() if r.ticker not in seen)
        yield label, tape


def metrics(path, trades, bids):
    yearly = path.groupby(path.date.str[:4]).nav.last()
    s = summary(path.nav)
    years = (
        pd.Timestamp(path.date.iloc[-1]) - pd.Timestamp(path.date.iloc[0])
    ).days / 365.25
    annual = 100 * ((1 + s["total"] / 100) ** (1 / years) - 1)
    loss = -trades.pnl.clip(upper=0).sum()
    profit = trades.pnl.sum()
    return {
        **s,
        "annual": annual,
        "calmar": annual / s["dd"],
        "pf": trades.pnl.clip(lower=0).sum() / loss,
        "positive": sum(np.diff(np.r_[1e6, yearly]) > 0),
        "early": 100 * (yearly["2021"] / 1e6 - 1),
        "middle": 100 * (yearly["2024"] / yearly["2021"] - 1),
        "recent": 100 * (yearly.iloc[-1] / yearly["2024"] - 1),
        "closed": len(trades),
        "fills": bids.qty.gt(0).sum(),
        "protected": trades.order.eq("protect").sum(),
        "large": trades.net.ge(20).sum(),
        "top5": trades.pnl.nlargest(5).sum(),
        "profit": profit,
        "income": path.income.iloc[-1],
        "locked": path.locked.iloc[-1],
        "waiting": path.waiting.iloc[-1],
        "skips": (bids.qty.eq(0) & bids.full.gt(0)).sum(),
        "reduced": (bids.qty.gt(0) & bids.qty.lt(bids.full)).sum(),
    }


def run(root):
    dest = root / "phase12"
    dest.mkdir(exist_ok=True)
    d = root / "phase10/verified"
    index = pd.read_csv(d / "index.csv", index_col="date").close
    m = Market(d, pd.DatetimeIndex(index.index))
    levels = index.loc[m.days].reset_index(drop=True)
    signal = indicators(m, levels)
    allow = correlation_filter(m)
    f = pd.read_csv(d / "features.csv")
    base = book(ranks(f[f.date <= m.days[-1]]), "risk", "base")

    @lru_cache(maxsize=50000)
    def opening(name, i):
        return prior_bar(m.prices[name], i)

    plans = [
        Plan("idle"),
        Plan("liquid", 0.04),
        Plan(
            "bill", 0.07, 0.4, 91, 2, observed_sundays=True, income_tax=0.1, lot_fee=100
        ),
    ]
    stats = []
    paths = []
    fills = []
    orders = []
    for method, tape in books(m, root / "phase11", base):
        for rule in choices():
            if method != "core" and rule != Protection():
                continue
            for plan in plans:
                if plan.name != "idle" and rule != Protection():
                    continue
                for case, cost, lag in [
                    ("base", Costs(), 0),
                    ("stress", Costs(25, 3, 3), 0),
                    ("severe", Costs(50, 3, 3), 0),
                    ("day1", Costs(), 1),
                    ("day3", Costs(), 3),
                ]:
                    closed = []
                    path, bids = simulate(
                        m,
                        tape,
                        "X2",
                        allow,
                        levels.to_numpy(),
                        signal,
                        plan,
                        freeze=lag,
                        cost=cost,
                        opening_bar=opening,
                        exit_decision=rule.apply,
                        closed=closed,
                    )
                    trades = pd.DataFrame(closed)
                    key = {
                        "run": len(stats),
                        "method": method,
                        "kind": rule.kind,
                        "arm": rule.arm,
                        "amount": rule.amount,
                        "cash_plan": plan.name,
                        "case": case,
                    }
                    stats.append({**key, **metrics(path, trades, bids)})
                    paths.append(path.assign(run=key["run"]))
                    fills.append(trades.assign(run=key["run"]))
                    orders.append(bids.assign(run=key["run"]))
        print(method, len(stats), flush=True)
    for name, x in [
        ("results", pd.DataFrame(stats)),
        ("trades", pd.concat(fills)),
        ("orders", pd.concat(orders)),
        ("paths", pd.concat(paths)),
    ]:
        x.to_csv(dest / (name + ".csv"), index=False)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
