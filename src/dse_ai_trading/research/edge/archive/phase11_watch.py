import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from dse_ai_trading.research.edge.phase11 import STYLES

p = Path(sys.argv[1])
s = pd.read_csv(p / "signals.csv")
s = s[s.date == "2026-12-28"].copy()
m = np.load(p / "market.npz")
a = m["prices"]
names = m["names"].tolist()
charts = {}
plans = []
for r in s.to_records(index=False):
    b = a[names.index(r.ticker)]
    o, low, high, c, v = b[-1]
    styles = [k for k in STYLES if getattr(r, k)]
    k = styles[0]
    charts[r.ticker] = [round(x, 3) if np.isfinite(x) else None for x in b[-60:, 3]]
    if k == "breakout":
        trigger = r.resistance
        stop = r.resistance - r.atr * 0.5
        condition = "Retest and reclaim"
        target = r.resistance + 2 * r.atr
    elif k == "range":
        trigger = r.support
        stop = r.support - r.atr * 0.5
        target = r.resistance
        condition = "Hold and reclaim"
    elif k == "recovery":
        trigger = r.support
        stop = low - 0.1
        target = r.resistance
        condition = "Retest and reclaim"
    elif k == "momentum" or k == "accumulation":
        trigger = r.resistance
        stop = trigger - r.atr
        target = trigger + 2.5 * r.atr
        condition = "Close above"
    elif k == "pullback":
        trigger = r.ma
        stop = min(low, r.ma) - r.atr * 0.5
        target = r.resistance
        condition = "Retest and hold"
    else:
        trigger = high
        stop = low - 0.1
        target = high + 2.5 * r.atr
        condition = "Close above"
    entry, stop, target = [round(x, 1) for x in [trigger, stop, target]]
    risk = entry * 1.005004 - stop * 0.995004
    reward = target * 0.995004 - entry * 1.005004
    plans.append(
        [
            r.ticker,
            ", ".join(styles),
            c,
            r.rv,
            r.atr,
            r.support,
            r.resistance,
            condition,
            entry,
            stop,
            target,
            reward / risk if risk > 0 else -1,
            int(min(100000 / (entry * 1.005004), 5000 / risk, r.q * 0.05))
            if risk > 0
            else 0,
            round(np.mean(b[-21:-1, 4])),
        ]
    )
x = pd.DataFrame(
    plans,
    columns=[
        "ticker",
        "styles",
        "close",
        "rv",
        "atr",
        "support",
        "resistance",
        "condition",
        "trigger",
        "stop",
        "target",
        "rr",
        "qty",
        "volume",
    ],
)
x.to_csv(p / "watch.csv", index=False)
(p / "charts.json").write_text(json.dumps(charts))
print(x.head(9).round(2).to_string(index=False))
print(len(x), s[list(STYLES)].sum())
