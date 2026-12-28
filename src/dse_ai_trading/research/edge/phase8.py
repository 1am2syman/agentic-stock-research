"""Phase 8 close decisions, staged exits and delayed cash settlement."""

import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

from .phase5_run import CASES, START, Market, buy, close_order, summarize
from .phase7 import Rule, books, budget, correlation_filter

POLICIES = (
    "base",
    *(f"E{i}" for i in range(1, 9)),
    *(f"X{i}" for i in range(1, 7)),
    "E2+X1",
    "E4+X1",
)
RULES = (
    Rule("20"),
    Rule("20CAB", corr=True, atr=True, brake=True),
    Rule("15CB", cap=15, corr=True, brake=True),
)


def indicators(market, index):
    out = {}
    for name, bars in market.prices.items():
        c = pd.Series(bars[:, 3])
        v = pd.Series(bars[:, 4])
        signed = pd.Series(np.sign(c.diff()) * v)
        mean = c.rolling(10).mean()
        rs = c / c.shift(5) - index / index.shift(5)
        out[name] = pd.DataFrame(
            {
                "signed": signed.fillna(0).cumsum(),
                "broken": (c < mean) & (signed.rolling(5).sum() < 0),
                "strong": (rs > 0) & (rs > rs.shift(5)),
                "rising": (c > mean) & (mean > mean.shift()),
                "distribution": (c < c.shift())
                & (v >= 1.5 * v.shift().rolling(20).mean()),
            }
        ).to_numpy(float)
    return out


def decide(t, policy, i, bars, index, features):
    at = t["at"]
    h = i - at
    c = bars[i, 3]
    weak = c < t["price"]
    if h == 20 and np.isfinite(c):
        gain = c > 1.10 * t["price"]
        t["extended"] = (
            (policy.endswith("X1") and gain)
            or (policy == "X2" and bool(features[i, 2]))
            or (policy == "X3" and bool(features[i, 3]))
            or (policy == "X4" and not weak and c > t["price"])
            or (policy == "X5" and gain)
        )
        if policy == "X5" and gain:
            t["reduce"] = True
    close_order(t, "40" if t["extended"] else "30", c, bars[i, 4], h + 1)
    if t["order"] or not np.isfinite(c):
        return
    early = policy.split("+")[0]
    if weak and h == 5 and early in ("E3", "E4"):
        t["reduce"] = True
    if (
        weak
        and h in (5, 10)
        and (
            (h == 5 and early == "E1")
            or (h == 10 and early in ("E2", "E4"))
            or (early == "E5" and features[i, 0] < features[at, 0])
            or (early == "E6" and c / bars[at, 3] < index[i] / index[at])
        )
    ):
        t["order"] = early
    if (
        (policy == "E7" and i >= t["mature_at"] and c < t["support"])
        or (policy == "E8" and h >= 5 and features[i, 1])
        or (policy == "X6" and h >= 5 and features[i, 4])
        or (policy == "X4" and t["extended"] and c <= t["peak"] - 2 * t["atr"])
    ):
        t["order"] = policy


def fill_exit(t, i, bar, cost, release, day):
    op, lo, hi, _, volume = bar
    if i < t["mature_at"]:
        t["low_locked"] = min(t["low_locked"], lo)
        t["blocked"] += int(bool(t["order"]))
        return 0.0
    qty = t["left"] if t["order"] else t["left"] // 2 if t["reduce"] else 0
    if not (0 < qty <= volume * 0.05 and hi > lo):
        return 0.0
    amount = qty * op * cost.sell
    t["left"] -= qty
    t["reduce"] = False
    t["proceeds"] += amount
    if t["left"]:
        t.update(
            part_day=day,
            part_qty=qty,
            part_price=op,
            part_release=release,
            part_amount=amount,
        )
    else:
        t.update(
            exit=day,
            exit_price=op,
            release=release,
            net=100 * (t["proceeds"] / t["paid"] - 1),
            held=i - t["at"],
            locked_loss=100 * (1 - t["low_locked"] / t["price"]),
            pnl=t["proceeds"] - t["paid"],
        )
    return amount


def replay(market, tape, rule, policy, cost, allowed, index, features):
    state = {"cash": START, "peak": START, "nav": START}
    lots = {}
    bid = None
    pending = np.zeros(len(market.days) + 1)
    waiting = 0.0
    trades = []
    path = []
    for i, day in enumerate(market.days):
        state["cash"] += pending[i]
        waiting -= pending[i]
        if bid:
            row, amount = bid
            bid = None
            lot = buy(
                row,
                amount,
                market.prices[row.ticker][i],
                cost,
                i,
                day,
                market.lags[cost.sale][i],
            )
            if lot:
                state["cash"] -= lot["paid"]
                lots[row.ticker] = dict(
                    lot,
                    left=lot["qty"],
                    reduce=False,
                    extended=False,
                    proceeds=0.0,
                    part_amount=0.0,
                    part_qty=0,
                )
        for name, t in list(lots.items()):
            bars = market.prices[name]
            release = market.lags[cost.cash][i]
            paid = fill_exit(t, i, bars[i], cost, release, day)
            pending[release] += paid
            waiting += paid
            if not t["left"]:
                trades.append(lots.pop(name))
                continue
            decide(t, policy, i, bars, index, features[name])
        state["nav"] = (
            state["cash"]
            + waiting
            + sum(t["left"] * t["mark"] * cost.sell for t in lots.values())
        )
        state["peak"] = max(state["peak"], state["nav"])
        path.append((day, state["nav"], state["cash"], waiting, len(lots)))
        if len(lots) < 5:
            for row in tape.get(day, ()):
                if row.ticker not in lots and (
                    not rule.corr or all(allowed(i, row.ticker, k) for k in lots)
                ):
                    bid = row, budget(rule, state, row)
                    break
    return (
        pd.DataFrame(trades),
        pd.DataFrame(path, columns=["date", "nav", "cash", "waiting", "slots"]),
        list(lots.values()),
    )


def lower_bound(t, months):
    avg = t.net.mean()
    x = (
        (t.net - avg)
        .groupby(pd.to_datetime(t.signal).dt.to_period("M"))
        .sum()
        .reindex(months.unique(), fill_value=0)
        .to_numpy()
    )
    var = x @ x + sum(2 * (1 - k / 4) * (x[k:] @ x[:-k]) for k in range(1, 4))
    return avg - NormalDist().inv_cdf(1 - 0.05 / (2 * 612)) * np.sqrt(
        max(0, var)
    ) / len(t)


def run(root):
    base = root / "phase5/results"
    cal = pd.DatetimeIndex(
        pd.read_csv(base / "calendar.csv", parse_dates=["date"]).date
    )
    for feed, src in [("primary", "ost"), ("second", "archive")]:
        dest = root / "phase8" / feed
        dest.mkdir(exist_ok=True)
        market = Market(base / feed, cal)
        allowed = correlation_filter(market)
        tapes = books(root / "phase7" / feed)
        index = (
            pd.read_csv(root / src / "DSEX.csv", index_col="date")
            .close.loc[market.days]
            .reset_index(drop=True)
        )
        features = indicators(market, index)
        levels = index.to_numpy()
        stats = []
        curves = []
        ledgers = []
        positions = []
        for case in ("main", "stress", "later"):
            for rule in RULES:
                for rank in ("turnover", "risk"):
                    for policy in POLICIES:
                        t, e, u = replay(
                            market,
                            tapes[rank],
                            rule,
                            policy,
                            CASES[case],
                            allowed,
                            levels,
                            features,
                        )
                        key = {
                            "case": case,
                            "rule": rule.name,
                            "ranker": rank,
                            "policy": policy,
                        }
                        s = summarize(t, e, market.months)
                        s["lower"] = lower_bound(t, market.months)
                        stats.append(
                            dict(
                                **key,
                                **s,
                                partial=(t.part_qty > 0).sum(),
                                extensions=t.extended.sum(),
                                realized=t.pnl.sum(),
                                top5=t.pnl.nlargest(5).sum(),
                                sales=len(t) + (t.part_qty > 0).sum(),
                                winners=(t.net >= 20).sum(),
                            )
                        )
                        ledgers.append(t.assign(**key))
                        curves.append(e.assign(**key))
                        positions.extend({**p, **key} for p in u)
            print(feed, case, flush=True)
        for filename, frame in [
            ("summary", pd.DataFrame(stats)),
            ("positions", pd.DataFrame(positions)),
            ("trades", pd.concat(ledgers)),
            ("equity", pd.concat(curves)),
        ]:
            frame.to_csv(dest / (filename + ".csv"), index=False)
        del curves, ledgers, features, market, allowed


if __name__ == "__main__":
    run(Path(sys.argv[1]))
