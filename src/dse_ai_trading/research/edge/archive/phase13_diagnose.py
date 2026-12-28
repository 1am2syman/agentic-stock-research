import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from dse_ai_trading.research.edge.phase5_run import buy
from dse_ai_trading.research.edge.phase7 import budget
from dse_ai_trading.research.edge.phase8 import RULES, fill_exit
from dse_ai_trading.research.edge.phase12 import (
    Costs,
    Market,
    Protection,
    book,
    correlation_filter,
    indicators,
    metrics,
    prior_bar,
    ranks,
)
from dse_ai_trading.research.inputs import read_object

p = Path(sys.argv[1])
root = p.parent
d = root / "phase10/verified"
idx = pd.read_csv(d / "index.csv", index_col="date").close
m = Market(d, pd.DatetimeIndex(idx.index))
levels = idx.loc[m.days].reset_index(drop=True)
features = indicators(m, levels)
levels = levels.to_numpy()
allow = correlation_filter(m)
f = pd.read_csv(d / "features.csv")
tape = book(ranks(f[f.date <= m.days[-1]]), "risk", "base")
sectors = read_object(root / "paired.json")
if set(m.prices) - sectors.keys():
    raise ValueError("Missing sector for a historical ticker")
breadth = pd.read_csv(d / "breadth.csv", index_col="date").broad


@lru_cache(maxsize=50000)
def opening(name, i):
    return prior_bar(m.prices[name], i)


@lru_cache(maxsize=50000)
def ret(name, i):
    return (
        pd.Series(m.prices[name][i - 60 : i + 1, 3])
        .pct_change(fill_method=None)
        .to_numpy()[1:]
    )


def replay(arm, variant, cost, delay):
    rule = Protection("floor", arm, 1.2) if arm else Protection("off", 0, 0)
    nav = cash = peak = 1e6
    equity = 0.0
    held = {}
    due = np.zeros(len(m.days) + 1)
    path = []
    trades = []
    bid = None
    watch = {}
    bids = []
    adds = retry = 0
    for i, day in enumerate(m.days):
        cash += due[i]
        if bid:
            row, size, reason = bid
            bid = None
            k = row.ticker
            bar = opening(k, i)
            lot = buy(row, size, bar, cost, i, day, m.lags[cost.sale][i])
            bids.append([lot["qty"] if lot else 0, 0])
            if lot:
                cash -= lot["paid"]
                if reason == "add":
                    t = held[k]
                    t["qty"] += lot["qty"]
                    t["left"] = t["qty"]
                    t["paid"] += lot["paid"]
                    t["mature_at"] = lot["mature_at"]
                    t["added"] = True
                    adds += 1
                else:
                    watch.pop(k, None)
                    held[k] = dict(
                        lot,
                        left=lot["qty"],
                        extended=False,
                        reduce=False,
                        proceeds=0.0,
                        part_qty=0,
                        part_amount=0.0,
                        reason=reason,
                        row=row,
                        added=False,
                    )
                    retry += int(reason == "retry")
        for k, t in list(held.items()):
            bars = m.prices[k]
            if t["order"]:
                t["mature_at"] = max(t["mature_at"], t.setdefault("unblock", i + delay))
                j = m.lags[cost.cash][i]
                sold = fill_exit(t, i, opening(k, i), cost, j, day)
                if sold:
                    due[j] += sold
                    del held[k]
                    trades.append(
                        {
                            key: t[key]
                            for key in [
                                "ticker",
                                "entry",
                                "exit",
                                "order",
                                "net",
                                "pnl",
                                "paid",
                                "reason",
                                "added",
                            ]
                        }
                    )
                    if (
                        variant == "retry"
                        and t["order"] == "stop"
                        and t["reason"] == "core"
                    ):
                        watch[k] = (i, t["price"], t["row"])
                    continue
            if variant in ("structure", "atr_stop") and not t["order"]:
                level = (
                    t["support"]
                    if variant == "structure"
                    else t["price"] - 2 * t["atr"]
                )
                c = bars[i, 3]
                # Replace only the original stop, preserving the time and protection decisions.
                rule.apply(t, "X2", i, bars, levels, features[k])
                age = i - t["at"] + 1
                if t["order"] == "stop":
                    t["order"] = (
                        "time"
                        if age >= (40 if t["extended"] else 30)
                        else (
                            "protect"
                            if c <= rule.threshold(t["price"], t["peak"], t["atr"])
                            else ""
                        )
                    )
                if c <= level:
                    t["order"] = "stop"
            else:
                rule.apply(t, "X2", i, bars, levels, features[k])
        equity = sum(t["left"] * t["mark"] * cost.sell for t in held.values())
        waiting = due[i + 1 :].sum()
        nav = cash + equity + waiting
        peak = max(peak, nav)
        path.append([day, nav, cash, waiting, equity, 0, 0])
        assert cash >= -0.0001
        if variant == "scale":
            for k, t in held.items():
                if (
                    not t["added"]
                    and not t["order"]
                    and m.prices[k][i, 3] >= 1.05 * t["price"]
                ):
                    bid = (
                        t["row"]._replace(date=day, close=t["mark"]),
                        min(cash, t["paid"] / 2),
                        "add",
                    )
                    break
        if bid or len(held) >= 5:
            continue
        candidates = [(r, "core") for r in tape.get(day, ())]
        if variant == "retry":
            for k, (start, price, row) in list(watch.items()):
                c = m.prices[k][i, 3]
                if i - start > 10:
                    del watch[k]
                elif i > start and c >= price:
                    candidates.insert(0, (row._replace(date=day, close=c), "retry"))
                    del watch[k]
        for row, why in candidates:
            k = row.ticker
            if k in held or not all(allow(i, k, j) for j in held):
                continue
            if variant == "sector" and any(sectors[k] == sectors[j] for j in held):
                continue
            size = budget(RULES[2], {"nav": nav, "cash": cash, "peak": peak}, row)
            if variant == "risk":
                size = min(size, nav * 0.005 / 0.05)
            if variant == "atr_size":
                size = min(size, nav * 0.005 * row.close / (2 * row.atr))
            if variant == "quality" and (
                not np.isfinite(row.probability) or row.probability >= 0.10
            ):
                size *= 0.5
            if variant == "breadth" and not breadth[day] >= 0.5:
                size *= 0.5
            if variant == "scale":
                reserved = sum(t["paid"] / 2 for t in held.values() if not t["added"])
                size = min(size, max(0, cash - reserved)) * 2 / 3
            if variant == "vol":
                if i < 60:
                    continue
                current = sum(
                    (ret(j, i) * t["mark"] * t["qty"] / nav for j, t in held.items()),
                    np.zeros(60),
                )
                change = ret(k, i) * size / nav
                for weight in [1, 0.75, 0.5, 0.25, 0]:
                    z = current + change * weight
                    if (
                        np.isfinite(z).sum() >= 40
                        and np.nanstd(z) * np.sqrt(240) <= 0.10
                    ):
                        break
                size *= weight
            bid = row, size, why
            break
    a = pd.DataFrame(
        path, columns=["date", "nav", "cash", "waiting", "equity", "locked", "income"]
    )
    t = pd.DataFrame(trades)
    b = pd.DataFrame(bids, columns=["qty", "full"])
    assert np.allclose(a.nav, a.cash + a.waiting + a.equity)
    assert (
        abs(nav - 1e6 - t.pnl.sum() - equity + sum(t["paid"] for t in held.values()))
        < 0.001
    )
    return {**metrics(a, t, b), "adds": adds, "retries": retry}, t, a


rows = []
orders = []
paths = []
for arm in [0, 3, 5]:
    for variant in [
        "control",
        "structure",
        "atr_stop",
        "retry",
        "risk",
        "atr_size",
        "vol",
        "quality",
        "sector",
        "breadth",
        "scale",
    ]:
        for case, cost, delay in [
            ("base", Costs(), 0),
            ("severe", Costs(50, 3, 3), 0),
            ("delay", Costs(), 3),
        ]:
            key = {"arm": arm, "variant": variant, "case": case}
            r, t, a = replay(arm, variant, cost, delay)
            rows.append({**key, **r})
            orders.append(t.assign(**key))
            paths.append(a.assign(**key))
    print(arm, len(rows), flush=True)
x = pd.DataFrame(rows)
ref = pd.read_csv(root / "phase12/results.csv")
for r in x[x.variant == "control"].itertuples():
    z = ref[
        (ref.arm == r.arm)
        & (ref.method == "core")
        & (ref.cash_plan == "idle")
        & (ref.amount == (1.2 if r.arm else 0))
        & (ref.case == ("day3" if r.case == "delay" else r.case))
    ].iloc[0]
    assert np.allclose([z.total, z.dd], np.array([r.total, r.dd], dtype=float)), (r, z)
x.to_csv(p / "results.csv", index=False)
pd.concat(orders).to_csv(p / "trades.csv", index=False)
pd.concat(paths).to_csv(p / "paths.csv", index=False)
print(
    x[x.arm == 3]
    .pivot(index="variant", columns="case", values=["annual", "dd"])
    .round(2)
)
