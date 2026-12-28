"""Compare fixed participation windows and completed-bar triggers on OST data."""

import csv
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from .phase4 import Costs

TIMES = {"10:00": 0, "10:15": 15, "10:30": 30, "11:00": 60, "12:00": 120, "13:00": 180}


def load_bars(path):
    groups = defaultdict(dict)
    with path.open() as stream:
        reader = csv.reader(stream)
        next(reader)
        for stamp, *fields in reader:
            day, time = stamp.split("T")
            h, m = map(int, time.split(":"))
            key = 60 * (h - 10) + m
            g = groups[day]
            bar = tuple(map(float, fields))
            if key in g and g[key] != bar:
                g[key] = None
            else:
                g[key] = bar
    return groups


def typical(bar):
    return sum(bar[1:4]) / 3


def triggers(g, resistance):
    amount = shares = 0.0
    below = False
    result = {}
    for minute in range(0, 265, 5):
        b = g.get(minute)
        if not b or b[4] <= 0:
            break
        amount += typical(b) * b[4]
        shares += b[4]
        avg = amount / shares
        if minute >= 15 and below and b[3] > avg:
            result.setdefault("reclaim", minute + 5)
        if b[1] <= resistance < b[3]:
            result.setdefault("retest", minute + 5)
        below = b[3] < avg
    return result


def execution(g, start, duration):
    if start is None:
        return np.nan, np.nan
    cash = quantity = capacity = 0.0
    for k in range(start, start + duration, 5):
        b = g.get(k)
        if not b or b[4] <= 0:
            return np.nan, np.nan
        price = typical(b)
        value = price * 0.05 * b[4]
        capacity += value
        take = min(100000 - cash, value)
        cash += take
        quantity += take / price
    return cash / quantity, capacity


def sell_price(g, shares):
    remaining = shares
    proceeds = 0.0
    for minute in range(0, 30, 5):
        b = g.get(minute)
        if not b or b[4] <= 0:
            break
        take = min(remaining, int(0.05 * b[4]))
        proceeds += take * typical(b)
        remaining -= take
        if remaining == 0:
            return proceeds / shares
    return np.nan


def run(root):
    src = root / "phase11"
    dest = root / "phase12"
    m = np.load(src / "market.npz")
    days = m["dates"].tolist()
    names = m["names"].tolist()
    daily = m["prices"]
    signals = pd.read_csv(src / "signals.csv")
    signals = signals[signals.i.between(len(days) - 21, len(days) - 2)]
    rows = []
    cost = Costs()
    for name, part in signals.groupby("ticker"):
        history = load_bars(src / "bars" / f"{name}.csv")
        b = daily[names.index(name)]
        for r in part.itertuples():
            i = int(str(r.i)) + 1
            day = days[i]
            g = history.get(day, {})
            first = g.get(0)
            op = b[i, 0]
            aligned = bool(first and abs(first[0] / op - 1) <= 0.001)
            gap = abs(op / b[i - 1, 3] - 1) <= 0.03000001
            rules = triggers(g, r.resistance if r.breakout else np.nan)
            windows = (
                [(k, v, 5) for k, v in TIMES.items()]
                + [(f"first{n}", 0, n) for n in (15, 30, 60)]
                + [(k, rules.get(k), 5) for k in ("reclaim", "retest")]
            )
            for label, start, n in windows:
                price, capacity = execution(g, start, n)
                valid = aligned and gap and capacity >= 1e5
                row = {
                    "ticker": name,
                    "day": day,
                    "signal": r.date,
                    "breakout": r.breakout,
                    "window": label,
                    "start": start,
                    "aligned": aligned,
                    "gap_ok": gap,
                    "price": price,
                    "capacity": capacity,
                    "eligible": valid,
                    "vs_open": 100 * (price / op - 1),
                    "to_close": 100 * (b[i, 3] / price - 1),
                }
                for lag in (2, 3):
                    j = i + lag
                    if j >= len(days) or not valid:
                        continue
                    exit_price = sell_price(
                        history.get(days[j], {}), int(100000 / price)
                    )
                    if (
                        np.isfinite(exit_price)
                        and np.isfinite(b[j, 0])
                        and abs(history[days[j]][0][0] / b[j, 0] - 1) <= 0.001
                    ):
                        row[f"t{lag}"] = cost.net(price, exit_price)
                rows.append(row)
    x = pd.DataFrame(rows)
    x.to_csv(dest / "intraday.csv", index=False)
    stats = []
    for key, g in x.groupby("window", sort=False):
        if key == "retest":
            g = g[g.breakout]
        filled = g[g.eligible]
        stats.append(
            {
                "window": key,
                "signals": len(g),
                "observed": g.capacity.count(),
                "enough": g.capacity.ge(1e5).sum(),
                "usable": len(filled),
                "capacity": g.capacity.median(),
                "vs_open": filled.vs_open.median(),
                "close": filled.to_close.median(),
                "t2_n": filled.t2.count(),
                "t2": filled.t2.median(),
                "t3_n": filled.t3.count(),
                "t3": filled.t3.median(),
            }
        )
    report = pd.DataFrame(stats)
    print(report.round(3).to_string(index=False))
    report.to_csv(dest / "windows.csv", index=False)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
