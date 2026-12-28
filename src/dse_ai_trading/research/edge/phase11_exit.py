"""Opening-only fills, dated receivables and close-triggered exits."""

import sys
from math import isfinite
from pathlib import Path

import numpy as np
import pandas as pd

from .phase4 import Costs
from .phase11 import STYLES

EXITS = (
    "time",
    "target",
    "atr",
    "swing",
    "climax",
    "distribution",
    "relative",
    "failure",
    "partial",
    "protect",
    "chandelier",
    "adaptive",
    "style",
)
HOLD = dict(zip(STYLES, (15, 30, 40, 20, 60, 30, 15), strict=True))
CASES = {
    "base": (Costs(), 0),
    "late": (Costs(10, 3, 3), 0),
    "stress": (Costs(25, 3, 3), 0),
    "severe": (Costs(50, 3, 3), 0),
    "blocked": (Costs(), 3),
}


def trigger(mode, style, age, entry, peak, highest, atr, bar, weak, regime, scaled):
    c, rv, low5, red = bar
    if c <= entry * 0.95 or age >= (HOLD[style] if mode == "style" else 30):
        return "all"
    if not isfinite(c):
        return ""
    if mode == "partial" and not scaled and c >= entry * 1.08:
        return "half"
    rules = {
        "target": c >= entry * 1.1,
        "atr": c <= peak - 2 * atr,
        "swing": c < low5,
        "climax": rv >= 3 and c >= entry * 1.05,
        "distribution": rv >= 1.5 and red,
        "relative": age >= 6 and weak,
        "failure": age >= 5 and c < entry,
        "protect": peak >= entry * 1.05 and c <= entry * 1.012,
        "chandelier": c <= highest - 3 * atr,
        "adaptive": regime in ("thin", "bear", "weakening") and c < peak - atr,
        "style": c >= entry * (1.05 if style == "range" else 1.10),
    }
    return "all" if rules.get(mode, False) else ""


def market(folder):
    data = np.load(folder / "market.npz")
    p = data["prices"]
    names = data["names"].tolist()
    cal = pd.read_csv(folder / "calendar.csv")
    days = cal.date.tolist()[:-1]

    def frame(k):
        return pd.DataFrame(p[:, :, k].T)

    lo, hi, c, v = [frame(k) for k in range(1, 5)]
    capacity = (
        (v.fillna(0).rolling(20).quantile(0.1) * 0.05)
        .where(hi > lo, 0)
        .shift()
        .fillna(0)
        .to_numpy()
        .T
    )
    rv = v / v.shift().rolling(20).mean()
    weak = c.pct_change(5, fill_method=None).lt(cal.level.pct_change(5), axis=0)
    factors = np.stack(
        [c, rv, lo.shift().rolling(5).min(), c.diff() < 0], axis=-1
    ).transpose(1, 0, 2)
    tape = pd.read_csv(folder / "signals.csv")
    tape["j"] = tape.ticker.map(dict(zip(names, range(len(names)), strict=True)))
    return p, capacity, factors, weak.to_numpy().T, days, cal.regime.tolist(), tape


def replay(env, book, style, mode, case, *, reject_flat=False):
    p, cap, factors, weak, days, regimes, _ = env
    cost, delay = CASES[case]
    cash = 1e6
    waiting = 0.0
    due = np.zeros(len(days) + 4)
    held = {}
    path = []
    trades = []
    bid = None
    for i, day in enumerate(days):
        cash += due[i]
        waiting -= due[i]
        if bid:
            r, budget = bid
            bid = None
            j = r.j
            op = p[j, i, 0]
            # Optional hindsight veto is a diagnostic for uncertain single-price fills.
            if abs(op / p[j, i - 1, 3] - 1) <= 0.03000001 and (
                not reject_flat or p[j, i, 2] > p[j, i, 1]
            ):
                qty = int(min(budget / (op * cost.buy), cap[j, i]))
                if qty:
                    paid = qty * op * cost.buy
                    cash -= paid
                    held[j] = {
                        "entry": day,
                        "ticker": r.ticker,
                        "signal": r.date,
                        "regime": r.regime,
                        "at": i,
                        "price": op,
                        "paid": paid,
                        "qty": qty,
                        "left": qty,
                        "atr": r.atr,
                        "peak": op,
                        "highest": op,
                        "lowest": op,
                        "mark": op,
                        "sold": 0.0,
                        "order": "",
                        "ready": i + cost.sale,
                        "stalls": 0,
                    }
        for j, t in list(held.items()):
            op, low, high, c, _ = p[j, i]
            if t["order"] and i >= t["ready"]:
                qty = t["left"] if t["order"] == "all" else max(1, t["left"] // 2)
                if (
                    isfinite(op)
                    and qty <= cap[j, i]
                    and (not reject_flat or high > low)
                ):
                    amount = qty * op * cost.sell
                    if qty < t["left"]:
                        t.update(
                            partial_day=day,
                            partial_qty=qty,
                            partial_amount=amount,
                            partial_release=i + cost.cash,
                        )
                    t["sold"] += amount
                    waiting += amount
                    due[i + cost.cash] += amount
                    t["left"] -= qty
                    t["order"] = ""
                    if not t["left"]:
                        trades.append(
                            {
                                **t,
                                "exit": day,
                                "release": i + cost.cash,
                                "pnl": t["sold"] - t["paid"],
                                "net": 100 * (t["sold"] / t["paid"] - 1),
                                "mfe": 100 * (max(op, t["highest"]) / t["price"] - 1),
                                "mae": 100 * (min(op, t["lowest"]) / t["price"] - 1),
                            }
                        )
                        del held[j]
                        continue
                else:
                    t["stalls"] += 1
            if isfinite(c):
                t["mark"] = c
                t["peak"] = max(c, t["peak"])
                t["highest"] = max(high, t["highest"])
                t["lowest"] = min(low, t["lowest"])
            action = trigger(
                mode,
                style,
                i - t["at"] + 1,
                t["price"],
                t["peak"],
                t["highest"],
                t["atr"],
                factors[j, i],
                weak[j, i],
                regimes[i],
                t["left"] < t["qty"],
            )
            if action and not t["order"]:
                t["ready"] = max(t["ready"], i + 1 + delay)
            if action == "all" or not t["order"]:
                t["order"] = action
        equity = sum(t["left"] * t["mark"] * cost.sell for t in held.values())
        nav = cash + waiting + equity
        path.append((day, nav, cash, waiting, equity, len(held)))
        if len(held) < 5 and cash > 0:
            for row in book.get(i, ()):
                if row.j not in held:
                    bid = row, min(cash, nav * 0.10, 100000)
                    break
    return (
        pd.DataFrame(
            path, columns=["date", "nav", "cash", "waiting", "equity", "slots"]
        ),
        pd.DataFrame(trades),
        list(held.values()),
    )


def metrics(path, t):
    v = np.r_[1e6, path.nav]
    dd = 100 * max(1 - v / np.maximum.accumulate(v))
    years = (
        pd.Timestamp(path.date.iloc[-1]) - pd.Timestamp(path.date.iloc[0])
    ).days / 365.25
    annual = 100 * ((v[-1] / 1e6) ** (1 / years) - 1)
    yearly = path.groupby(path.date.str[:4]).nav.last()
    gains = t.pnl.clip(lower=0).sum()
    loss = -t.pnl.clip(upper=0).sum()
    out = {
        "trades": len(t),
        "total": 100 * (v[-1] / 1e6 - 1),
        "annual": annual,
        "dd": dd,
        "calmar": annual / dd if dd else np.nan,
        "pf": gains / loss if loss else np.nan,
        "positive": int((np.diff(np.r_[1e6, yearly]) > 0).sum()),
        "win": 100 * t.net.gt(0).mean(),
        "mean": t.net.mean(),
        "mfe": t.mfe.mean(),
        "mae": t.mae.mean(),
        "giveback": (t.mfe - t.net).mean(),
        "exposure": 100 * (path.equity / path.nav).mean(),
        "waiting": path.waiting.iloc[-1],
        "slots": path.slots.iloc[-1],
    }
    for first, last in [("2017", "2021"), ("2022", "2024"), ("2025", "2026")]:
        out[first] = 100 * (
            yearly[last] / (1e6 if first == "2017" else yearly[str(int(first) - 1)]) - 1
        )
    return out


def run(root):
    folder = root / "phase11"
    env = market(folder)
    tape = env[-1]
    results = []
    curves = []
    fills = []
    lots = []
    for style in STYLES:
        book = {i: list(g.itertuples()) for i, g in tape[tape[style]].groupby("i")}
        for mode in EXITS:
            for case in CASES:
                path, t, open_lots = replay(env, book, style, mode, case)
                key = {"style": style, "mode": mode, "case": case}
                results.append({**key, **metrics(path, t)})
                curves.append(path.assign(**key))
                fills.append(t.assign(**key))
                lots.extend({**key, **u} for u in open_lots)
        print(style, len(results), flush=True)
    for name, x in [
        ("results", pd.DataFrame(results)),
        ("positions", pd.DataFrame(lots)),
        ("trades", pd.concat(fills)),
        ("paths", pd.concat(curves)),
    ]:
        x.to_csv(folder / (name + ".csv"), index=False)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
