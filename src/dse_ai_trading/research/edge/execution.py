"""Daily OHLC simulation. Decisions at close, market fills at later opens."""

from collections import defaultdict
from math import floor, isfinite

import numpy as np
import pandas as pd

SETUPS = (
    "accumulation",
    "range_bounce",
    "expansion",
    "reclaim",
    "rotation",
    "continuation",
)
EXITS = (
    "time",
    "fixed",
    "atr",
    "resistance",
    "extension",
    "trail",
    "vwap",
    "climax",
    "partial",
    "regime",
)
RULES = [f"{s}/{e}" for s in SETUPS for e in EXITS]
CAPITAL = 1_000_000
FEE = 0.0025


def levels(policy, entry, atr, support, resistance):
    stop, target = entry * 0.95, entry * 1.10
    if policy == "atr":
        stop, target = max(0.01, entry - 2 * atr), entry + 3 * atr
    elif policy == "extension":
        target = max(entry + atr, resistance + 0.618 * (resistance - support))
    elif policy == "resistance" and resistance > entry:
        target = resistance
    return stop, target


class Market:
    def __init__(self, features, index):
        self.days = index.index
        self.names = sorted(features.ticker.unique())
        self.bids = defaultdict(list)
        i = self.days.get_indexer(features.date)
        j = pd.Index(self.names).get_indexer(features.ticker)
        self.values = {}
        for field in (
            "open",
            "high",
            "low",
            "close",
            "volume",
            "atr",
            "support",
            "resistance",
            "value",
            "rvol",
        ):
            a = np.full((len(self.days), len(self.names)), np.nan)
            a[i, j] = features[field]
            self.values[field] = a
        self.falling = (
            features.groupby("date")
            .regime.first()
            .reindex(self.days)
            .eq("falling")
            .to_numpy()
        )
        for setup in SETUPS:
            mask = features.eligible & features[setup] & (features.value >= 7e6)
            for k in np.flatnonzero(mask):
                self.bids[setup, i[k]].append(j[k])
        for (_, day), bids in self.bids.items():
            bids.sort(key=lambda n: (-self.values["value"][day, n], n))

    def simulate(self, schedule, start=0):
        # A year change switches new signals only. Open lots retain their original rules.
        a = self.values
        cash, equity, pending = CAPITAL, CAPITAL, defaultdict(float)
        lots, trades, curve = {}, [], []
        peak = CAPITAL
        for d in range(start, len(self.days)):
            day = self.days[d]
            cash += pending.pop(d, 0)
            for n, p in list(lots.items()):
                age = d - p["d"]
                if not age:
                    continue
                op, hi, lo, c, v = (
                    a[k][d, n] for k in ("open", "high", "low", "close", "volume")
                )
                liquid = hi > lo and v > 0
                policy = p["rule"].split("/")[1]
                if age == 1:
                    # No same-session replacement if the selected stock cannot fill.
                    if not (
                        liquid
                        and abs(op / a["close"][d - 1, n] - 1) <= 0.03000001
                        and p["budget"] >= op
                    ):
                        del lots[n]
                        continue
                    qty = floor(p["budget"] / op)
                    if qty > v * 0.05:
                        del lots[n]
                        continue
                    stop, target = levels(
                        policy,
                        op,
                        *(a[k][d - 1, n] for k in ("atr", "support", "resistance")),
                    )
                    p.update(
                        entry=day,
                        price=op,
                        qty=qty,
                        left=qty,
                        stop=stop,
                        target=target,
                        mark=op,
                        proceeds=0.0,
                        pv=0.0,
                        volume=0.0,
                        order="",
                        partial_price=0.0,
                        partial_date=None,
                    )
                    cash -= qty * op * (1 + FEE)
                # Earliest sale two sessions after entry. Retain an unfilled order.
                if age >= 3 and p["order"] and liquid and p["left"] <= v * 0.05:
                    partial = p["order"] == "half" and p["left"] > 1
                    size = p["left"] // 2 if partial else p["left"]
                    p["proceeds"] += size * op
                    pending[d + 2] += size * op * (1 - FEE)
                    p["left"] -= size
                    if not partial:
                        gross = p["proceeds"] / (p["qty"] * p["price"])
                        p.update(
                            exit=day,
                            exit_price=op,
                            net=100 * (gross * (1 - FEE) / (1 + FEE) - 1),
                            stress=100 * (gross * 0.995 / 1.005 - 1),
                            sessions=age - 1,
                        )
                        trades.append(lots.pop(n))
                        continue
                    p.update(order="", partial_price=op, partial_date=day)
                if isfinite(c):
                    p["mark"] = c
                    p["pv"] += c * v
                    p["volume"] += v
                if p["order"] and p["order"] != "half":
                    continue
                if age >= 10:
                    p["order"] = "time"
                elif policy != "time" and c <= p["stop"]:
                    p["order"] = "stop"
                elif (
                    policy in ("fixed", "atr", "resistance", "extension", "partial")
                    and c >= p["target"]
                ):
                    p["order"] = "target"
                elif (
                    policy == "partial"
                    and not p["partial_price"]
                    and c >= p["price"] * 1.05
                ):
                    p["order"] = "half"
                elif policy == "vwap" and c * p["volume"] < p["pv"]:
                    p["order"] = "vwap"
                elif policy == "climax" and a["rvol"][d, n] >= 3 and c < op:
                    p["order"] = "climax"
                elif policy == "regime" and self.falling[d]:
                    p["order"] = "regime"
                if policy == "trail" and isfinite(c):
                    p["stop"] = max(p["stop"], 0.95 * c)
            equity = (
                cash
                + sum(pending.values())
                + sum(
                    p["left"] * p["mark"] * (1 - FEE)
                    for p in lots.values()
                    if "left" in p
                )
            )
            rule = schedule.get(day.year)
            if rule and len(lots) < 5:
                setup, policy = rule.split("/")
                bids = self.bids.get((setup, d), [])
                n = next((k for k in bids if k not in lots), None)
                if n is not None:
                    budget = min(
                        cash / (1 + FEE), equity * 0.2, a["value"][d, n] * 0.01
                    )
                    lots[n] = {
                        "signal": day,
                        "ticker": self.names[n],
                        "rule": rule,
                        "budget": budget,
                        "d": d,
                    }
            peak = max(peak, equity)
            curve.append((day, equity, cash, len(lots), 100 * (equity / peak - 1)))
        return trades, curve, list(lots.values())
