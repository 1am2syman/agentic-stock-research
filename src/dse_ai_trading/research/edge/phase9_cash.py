"""Cash sleeves, fixed maturities and delayed access to settled proceeds."""

import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from .phase5_run import CASES, START, buy
from .phase7 import budget, correlation_filter
from .phase8 import decide, fill_exit, indicators
from .phase8_forward import BILLS
from .phase9 import PORTS, load_feed, summary


@dataclass(frozen=True)
class Plan:
    name: str
    rate: float = 0.0
    reserve: float = 0.0
    term: int = 0
    delay: int = 0
    stagger: bool = False
    historical: bool = False
    observed_sundays: bool = False
    income_tax: float = 0.0
    lot_fee: float = 0.0


@dataclass
class Holding:
    start: date
    term: int
    cost: float
    face: float
    due: int | None = None
    fee: float = 0.0

    def value(self, today):
        principal = self.cost - self.fee
        return principal + (self.face - principal) * min(
            1, (today - self.start).days / self.term
        )


def yield_at(today):
    offset = (today.year - 2017) * 2 + int(today.month > 6)
    return [3.49, *BILLS][offset] / 100


def subscribe(plan, today, available):
    if plan.term == 0 or available <= 0:
        return None
    if plan.term == 30:
        return Holding(today, 30, available, available * (1 + plan.rate * 30 / 365))
    if today.weekday() != 6:
        return None
    rate = yield_at(today) if plan.historical else plan.rate
    unit = 100000 / (1 + rate * 91 / 365)
    count = int(available / (unit + plan.lot_fee))
    if plan.stagger:
        count = min(count, 1)
    redemption = 100000 - (100000 - unit) * plan.income_tax
    return (
        Holding(
            today,
            91,
            count * (unit + plan.lot_fee),
            count * redemption,
            fee=count * plan.lot_fee,
        )
        if count
        else None
    )


def release(holdings, today, i, delay):
    cash = 0.0
    for h in holdings.copy():
        if h.due is None and (today - h.start).days >= h.term:
            h.due = i + delay
        if h.due is not None and i >= h.due:
            holdings.remove(h)
            cash += h.face
    return cash


def simulate(
    m,
    tape,
    policy,
    allowed,
    levels,
    features,
    plan,
    capital: float = START,
    freeze=0,
    *,
    cost=CASES["main"],
    opening_bar=None,
    exit_decision=decide,
    closed=None,
):
    rule = PORTS[policy][0]
    state = {"cash": capital, "nav": capital, "peak": capital}
    pending = np.zeros(len(m.days) + 1)
    lots = {}
    holdings = []
    bid = None
    waiting = income = 0.0
    next_purchase = date.min
    previous = date(2017, 1, 1) if plan.term == 91 else date.fromisoformat(m.days[0])
    missing = set()
    if plan.term == 91 and not plan.observed_sundays:
        sundays = pd.date_range(previous, m.days[-1], freq="W-SUN")
        missing = set(sundays.strftime("%Y-%m-%d")) - set(m.days)
    carry = 0.0
    path = []
    entries = []
    i = -1
    for day in sorted([*m.days, *missing]):
        if day not in missing:
            i += 1
        if plan.historical and day > "2025-06-30":
            break
        today = date.fromisoformat(day)
        if plan.term == 0:
            interest = state["cash"] * plan.rate * (today - previous).days / 365
            income += interest
            state["cash"] += interest
        income += sum(h.value(today) - h.value(previous) for h in holdings)
        previous = today
        state["cash"] += release(holdings, today, i, plan.delay)
        if day in missing:
            locked = sum(h.value(today) for h in holdings)
            equity = path[-1][4] if path else 0.0
            nav = state["cash"] + waiting + equity + locked
            available = state["cash"] - max(plan.reserve * nav, bid[1] if bid else 0.0)
            h = subscribe(plan, today, available) if today >= next_purchase else None
            if h:
                holdings.append(h)
                state["cash"] -= h.cost
                locked += h.value(today)
                income -= h.fee
                carry += h.cost
                if plan.stagger:
                    next_purchase = today + timedelta(days=28)
            # Preserve the equity clock. Combine the cash-only event with the next mark.
            continue
        state["cash"] += pending[i]
        waiting -= pending[i]
        if bid:
            row, amount, desired = bid
            bid = None
            bar = opening_bar(row.ticker, i) if opening_bar else m.prices[row.ticker][i]
            lot = buy(row, amount, bar, cost, i, day, m.lags[cost.sale][i])
            full = buy(row, desired, bar, cost, i, day, m.lags[cost.sale][i])
            entries.append(
                (
                    day,
                    row.ticker,
                    amount,
                    desired,
                    lot["qty"] if lot else 0,
                    full["qty"] if full else 0,
                    lot["paid"] if lot else 0,
                )
            )
            if lot:
                state["cash"] -= lot["paid"]
                lots[row.ticker] = {
                    **lot,
                    "left": lot["qty"],
                    "extended": False,
                    "reduce": False,
                    "proceeds": 0.0,
                    "part_qty": 0,
                    "part_amount": 0.0,
                }
        for name, t in list(lots.items()):
            bars = m.prices[name]
            if t["order"] and freeze:
                t["mature_at"] = max(
                    t["mature_at"], t.setdefault("unblock", i + freeze)
                )
            due = m.lags[cost.cash][i]
            bar = (
                opening_bar(name, i)
                if opening_bar and (t["order"] or t["reduce"]) and i >= t["mature_at"]
                else bars[i]
            )
            sold = fill_exit(t, i, bar, cost, due, day)
            pending[due] += sold
            waiting += sold
            if not t["left"]:
                if closed is not None:
                    closed.append(t)
                del lots[name]
            else:
                exit_decision(t, policy, i, bars, levels, features[name])
        locked = sum(h.value(today) for h in holdings)
        equity = sum(t["left"] * t["mark"] * cost.sell for t in lots.values())
        nav = state["cash"] + waiting + equity + locked
        state["nav"] = nav
        state["peak"] = max(state["peak"], nav)
        if len(lots) < 5:
            for row in tape.get(day, ()):
                if row.ticker not in lots and all(
                    allowed(i, row.ticker, k) for k in lots
                ):
                    desired = budget(rule, {**state, "cash": nav}, row)
                    bid = row, min(state["cash"], desired), desired
                    break
        purchase = 0.0
        if today >= next_purchase:
            available = state["cash"] - max(plan.reserve * nav, bid[1] if bid else 0.0)
            h = subscribe(plan, today, available)
            if h:
                holdings.append(h)
                purchase = h.cost
                state["cash"] -= purchase
                locked += h.value(today)
                income -= h.fee
                nav -= h.fee
                if plan.stagger:
                    next_purchase = today + timedelta(days=28)

        path.append(
            (day, nav, state["cash"], waiting, equity, locked, purchase + carry, income)
        )
        carry = 0.0
    return pd.DataFrame(
        path,
        columns=[
            "date",
            "nav",
            "cash",
            "waiting",
            "equity",
            "locked",
            "purchase",
            "income",
        ],
    ), pd.DataFrame(
        entries, columns=["date", "ticker", "budget", "desired", "qty", "full", "paid"]
    )


def run(root):
    plans = [
        Plan("base"),
        Plan("instant", 0.04),
        Plan("deposit", 0.06, 0.4, 30),
        Plan("ladder", 0.07, 0.2, 91, stagger=True),
        Plan("delay", 0.07, 0.4, 91, 2),
        Plan("historical", reserve=0.4, term=91, historical=True),
        Plan("freeze"),
    ]
    plans.extend(
        Plan(f"bill{r}_{s}", r / 100, s / 100, 91)
        for r, s in [(7, 20), (7, 40), (7, 60), (5, 40), (10, 40)]
    )
    for feed in ("primary", "second"):
        dest = root / "phase9" / feed
        dest.mkdir(exist_ok=True)
        m, index, tapes, _ = load_feed(root, feed)
        filt = correlation_filter(m)
        features = indicators(m, index)
        levels = index.to_numpy()
        rows, paths, bids = [], [], []
        for policy, (_, rank) in PORTS.items():
            for plan in plans:
                path, b = simulate(
                    m,
                    tapes[rank],
                    policy,
                    filt,
                    levels,
                    features,
                    plan,
                    freeze=3 if plan.name == "freeze" else 0,
                )
                paths.append(path.assign(policy=policy, plan=plan.name))
                bids.append(b.assign(policy=policy, plan=plan.name))
            for size in (30, 50, 70):
                path, b = simulate(
                    m,
                    tapes[rank],
                    policy,
                    filt,
                    levels,
                    features,
                    Plan("base"),
                    START * size / 100,
                )
                fixed, _ = simulate(
                    m,
                    {},
                    policy,
                    filt,
                    levels,
                    features,
                    Plan("fixed", 0.07, 0, 91),
                    START * (100 - size) / 100,
                )
                fields = path.columns.drop("date")
                path[fields] = path[fields] + fixed[fields]
                paths.append(path.assign(policy=policy, plan=f"split{size}"))
                bids.append(b.assign(policy=policy, plan=f"split{size}"))
        for plan in [
            Plan("instant", 0.04),
            Plan("deposit", 0.06, 0, 30),
            Plan("historical", term=91, historical=True),
            *(Plan(f"bill{r}", r / 100, 0, 91) for r in (5, 7, 10)),
        ]:
            path, _ = simulate(m, {}, "X2", filt, levels, features, plan)
            paths.append(path.assign(policy="fixed", plan=plan.name))
        orders = pd.concat(bids, ignore_index=True)
        for path in paths:
            policy, plan = path.policy.iloc[0], path.plan.iloc[0]
            b = orders[(orders.policy == policy) & (orders.plan == plan)]
            original = orders[
                (orders.policy == policy)
                & (orders.plan == "base")
                & (orders.date <= path.date.iloc[-1])
                & (orders.qty > 0)
            ]
            fills = b[b.qty > 0]
            missing = set(zip(original.date, original.ticker, strict=True)) - set(
                zip(fills.date, fills.ticker, strict=True)
            )
            rows.append(
                {
                    "policy": policy,
                    "plan": plan,
                    "end": path.date.iloc[-1],
                    **summary(path.nav),
                    "exposure": 100 * (path.equity / path.nav).mean(),
                    "locked": 100 * (path.locked / path.nav).mean(),
                    "income": path.income.iloc[-1],
                    "fills": len(fills),
                    "skips": sum((b.qty == 0) & (b.full > 0)),
                    "smaller": sum((b.qty > 0) & (b.qty < b.full)),
                    "absent": len(missing),
                }
            )
        for name, frame in [
            ("cash", pd.DataFrame(rows)),
            ("orders", orders),
            ("paths", pd.concat(paths)),
        ]:
            frame.to_csv(dest / (name + ".csv"), index=False)
        print(feed, flush=True)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
