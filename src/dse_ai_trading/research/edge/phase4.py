"""Cost, maturity and exit sensitivity using the frozen Phase 3 signal dates."""

from collections import defaultdict
from dataclasses import dataclass
from math import floor, isfinite

import numpy as np
import pandas as pd

from .execution import CAPITAL

FEE = 0.004
ARMS = (
    "base",
    "rank",
    "cr",
    "partial",
    "atr",
    "reversal",
    "regime",
    "ac",
    "resistance",
    "stall",
)


@dataclass(frozen=True)
class Costs:
    bps: int = 10
    sale: int = 2
    cash: int = 2

    def __post_init__(self):
        if self.sale < 1 or self.cash < 0 or not 0 <= self.bps < 10000:
            raise ValueError("Invalid settlement or price assumption")

    @property
    def buy(self):
        return (1 + self.bps / 10000) * (1 + FEE)

    @property
    def sell(self):
        return (1 - self.bps / 10000) * (1 - FEE)

    def net(self, entry, exit_price):
        return 100 * (exit_price * self.sell / (entry * self.buy) - 1)


def mature(calendar, day, lag):
    """Strictly count clearing dates after execution. No invented end-of-series date."""
    offset = calendar.searchsorted(day, side="right") + lag - 1
    return calendar[offset] if offset < len(calendar) else pd.NaT


def order_book(frame, arm):
    selected = frame[frame[arm]] if arm in ("ac", "cr") else frame
    cols = (
        ["value", "ticker"]
        if arm in ("base", "cr", "ac")
        else ["score", "value", "ticker"]
    )
    ordered = selected.sort_values(cols, ascending=[False] * (len(cols) - 1) + [True])
    return {
        day: list(zip(g.ticker, g.value, strict=True))
        for day, g in ordered.groupby("date")
    }


def decision(lot, close, volume, age, arm):
    if isfinite(close):
        lot["mark"] = close
        lot["peak"] = max(lot["peak"], close)
        lot["weighted"] += close * volume
        lot["volume"] += volume
        lot["weak"] = lot["weak"] + 1 if close * lot["volume"] < lot["weighted"] else 0
    if lot["order"] and lot["order"] != "half":
        return
    if age >= 10:
        lot["order"] = "timeout"
    elif close <= lot["price"] * 0.95:
        lot["order"] = "stop"
    elif arm == "atr":
        if close <= lot["peak"] - 2 * lot["atr"]:
            lot["order"] = "atr"
    elif arm == "stall" and age >= 3 and lot["peak"] < 1.01 * lot["price"]:
        lot["order"] = "stall"
    elif lot["weak"] >= (2 if arm == "reversal" else 1):
        lot["order"] = "weighted"
    elif (
        arm in ("partial", "resistance")
        and not lot["partial"]
        and lot["qty"] >= 2
        and close >= (lot["resistance"] if arm == "resistance" else lot["price"] * 1.05)
        and (arm != "resistance" or lot["resistance"] > lot["price"])
    ):
        lot["order"] = "half"


class Replay:
    def __init__(self, frame, signals, days, clearing):
        self.days = days[days >= pd.Timestamp("2017-01-01")]
        self.clearing = clearing
        self.regime = frame.groupby("date").regime.first().to_dict()
        self.books = {
            arm: order_book(signals, arm) for arm in ("base", "rank", "cr", "ac")
        }
        self.data = {}
        wanted = set(signals.ticker)
        for name, group in frame[frame.ticker.isin(wanted)].groupby("ticker"):
            self.data[name] = (
                group.set_index("date")
                .reindex(self.days)[
                    ["open", "high", "low", "close", "volume", "atr", "resistance"]
                ]
                .to_numpy(float)
            )

    def run(self, arm, costs):
        if arm not in ARMS:
            raise ValueError("Unknown strategy")
        book = self.books.get(arm, self.books["rank"])
        cash = peak = CAPITAL
        lots, unsettled = {}, defaultdict(float)
        trades, curve = [], []
        bid = None
        for i, day in enumerate(self.days):
            for release in list(unsettled):
                if pd.notna(release) and release <= day:
                    cash += unsettled.pop(release)
            if bid:
                name, budget = bid
                op, hi, lo, _, v, _, _ = self.data[name][i]
                prior, _, atr, resistance = self.data[name][i - 1, 3:]
                if hi > lo and abs(op / prior - 1) <= 0.03000001 and v > 0:
                    qty = floor(budget / (op * costs.buy))
                    if 1 <= qty <= 0.05 * v:
                        cash -= qty * op * costs.buy
                        lots[name] = {
                            "ticker": name,
                            "signal": self.days[i - 1],
                            "entry": day,
                            "price": op,
                            "at": i,
                            "mature": mature(self.clearing, day, costs.sale),
                            "qty": qty,
                            "left": qty,
                            "partial": None,
                            "paid": qty * op * costs.buy,
                            "proceeds": 0.0,
                            "peak": op,
                            "mark": op,
                            "weak": 0,
                            "weighted": 0.0,
                            "volume": 0.0,
                            "atr": atr,
                            "resistance": resistance,
                            "order": "",
                            "blocked": 0,
                        }
                bid = None
            for name, t in list(lots.items()):
                op, hi, lo, c, v, _, _ = self.data[name][i]
                if t["order"]:
                    half = t["order"] == "half"
                    size = t["qty"] // 2 if half else t["left"]
                    if pd.isna(t["mature"]) or day < t["mature"]:
                        t["blocked"] += 1
                    elif hi > lo and size <= v * 0.05:
                        proceeds = size * op * costs.sell
                        release = mature(self.clearing, day, costs.cash)
                        if costs.cash:
                            unsettled[release] += proceeds
                        else:
                            cash += proceeds
                            release = day
                        t["left"] -= size
                        t["proceeds"] += proceeds
                        if half:
                            t.update(partial=day, partial_price=op, order="")
                        else:
                            t.update(
                                exit=day,
                                exit_price=op,
                                release=release,
                                net=100 * (t["proceeds"] / t["paid"] - 1),
                            )
                            trades.append(lots.pop(name))
                            continue
                decision(t, c, v, i - t["at"] + 1, arm)
            equity = (
                cash
                + sum(unsettled.values())
                + sum(t["left"] * t["mark"] * costs.sell for t in lots.values())
            )
            peak = max(peak, equity)
            curve.append(
                (
                    day,
                    equity,
                    cash,
                    sum(unsettled.values()),
                    len(lots),
                    100 * (equity / peak - 1),
                )
            )
            if len(lots) >= 5:
                continue
            weight = 0.2
            if arm == "regime":
                weight = {"rising": 0.2, "mixed": 0.1, "falling": 0}.get(
                    self.regime.get(day), 0
                )
            for name, value in book.get(day, []):
                if name not in lots and weight:
                    bid = (name, min(cash, weight * equity, value * 0.01))
                    break
        return (
            pd.DataFrame(trades),
            pd.DataFrame(
                curve,
                columns=[
                    "date",
                    "equity",
                    "cash",
                    "unsettled",
                    "positions",
                    "drawdown",
                ],
            ),
            list(lots.values()),
        )


def intraday(ledger, bars, costs):
    from .intraday4 import entries

    signals = entries(bars)
    x = ledger[
        ledger.arm.isin(["base", "rank", "cr"])
        & (ledger.entry >= pd.Timestamp("2026-01-01"))
    ].copy()
    x["date"] = x.entry.dt.strftime("%Y-%m-%d")
    x = x.merge(signals, on=["ticker", "date"], how="left", validate="m:1")
    x["usable"] = x.valid.eq(True) & ((x.opening / x.price - 1).abs() <= 0.02)
    rows = []
    for arm, group in x.groupby("arm"):
        paired = group[group.usable]
        for mode in ("opening", "pullback", "recovery", "reclaim"):
            valid = paired[paired[mode].notna()]
            net = costs.net(valid[mode] * valid.price / valid.opening, valid.exit_price)
            rows.append(
                {
                    "arm": arm,
                    "entry": mode,
                    "attempts": len(group),
                    "complete": len(paired),
                    "triggered": len(valid),
                    "net": net.mean(),
                    "delta": (net - valid.net).mean(),
                    "median_delta": (net - valid.net).median(),
                    "per_opportunity": net.sum() / len(paired)
                    if len(paired)
                    else np.nan,
                }
            )
    return x, pd.DataFrame(rows)
