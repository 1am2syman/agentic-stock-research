import csv
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

p = Path(sys.argv[1])
data = np.load(p / "market.npz")
names = data["names"].tolist()
days = data["dates"].tolist()
bars = data["prices"]
rows = []
s = pd.read_csv(p / "signals.csv")
signaled = set(zip(s.ticker, s.i + 1, strict=False))
for f in sorted((p / "bars").glob("*.csv")):
    j = names.index(f.stem)
    d = defaultdict(dict)
    duplicate = set()
    with f.open() as fi:
        reader = csv.reader(fi)
        next(reader)
        for stamp, *x in reader:
            day, time = stamp.split("T")
            h, m = map(int, time.split(":"))
            minute = (h - 10) * 60 + m
            if minute in d[day]:
                duplicate.add(day)
            d[day][minute] = list(map(float, x))
    for day, g in d.items():
        if day in duplicate or day not in days:
            continue
        i = days.index(day)
        op, _, _, close, _ = bars[j, i]
        prev = bars[j, i - 1, 3]
        if not np.isfinite(op) or 0 not in g or abs(g[0][0] / op - 1) > 0.001:
            continue
        r = {
            "ticker": f.stem,
            "date": day,
            "signal": (f.stem, i) in signaled,
            "gap": 100 * (op / prev - 1),
            "oc": 100 * (close / op - 1),
            "bars": len(g),
        }
        for n in (5, 15, 30, 60):
            if not all(k in g and g[k][4] > 0 for k in range(0, n, 5)):
                continue
            a = np.array([g[k] for k in range(0, n, 5)])
            money = a[:, 1:4].mean(axis=1) @ a[:, 4]
            vw = money / a[:, 4].sum()
            r["cap" + str(n)] = 0.05 * money
            r["vwap" + str(n)] = 100 * (vw / close - 1)
        if "cap60" in r:
            opening = max(g[k][2] for k in range(0, 30, 5))
            r["breakout"] = g[55][3] > opening
            r["pullback"] = (
                min(g[k][1] for k in range(0, 60, 5)) < op * 0.99 and g[55][3] > op
            )
            r["follow"] = 100 * (close / g[55][3] - 1)
            if 120 in g and g[120][4] > 0:
                r["noon"] = 100 * (close / g[120][3] - 1)
        rows.append(r)
x = pd.DataFrame(rows)
x.to_csv(p / "windows.csv", index=False)
y = x.dropna(subset=["cap60"])
print(
    "files, names, days, matched opens",
    len(list((p / "bars").glob("*.csv"))),
    x.ticker.nunique(),
    x.date.nunique(),
    len(x),
    x.date.min(),
    x.date.max(),
)
out = []
for label, g in [("all", x), ("same", y), ("signals", y[y.signal])]:
    for n in (5, 15, 30, 60):
        a = g["cap" + str(n)].dropna()
        out.append(
            [
                label,
                n,
                len(a),
                a.ge(1e5).sum(),
                100 * a.ge(1e5).mean(),
                a.median(),
                g["vwap" + str(n)].median(),
            ]
        )
out = pd.DataFrame(
    out, columns=["sample", "minutes", "n", "enough", "percent", "capacity", "vwap"]
)
out.to_csv(p / "capacity.csv", index=False)
print(out.round(2))
for col in ["breakout", "pullback"]:
    print(y.groupby(col)[["follow", "noon"]].agg(["size", "count", "mean", "median"]))
print(
    x.gap.median(),
    x[x.date == "2026-12-28"].query(
        'ticker in ["NAHEEACP","IPDC","BRACBANK","CONTININS","SAIHAMTEX","PRIMEBANK"]'
    )[["ticker", "cap5", "cap30", "cap60", "follow", "noon"]],
)
