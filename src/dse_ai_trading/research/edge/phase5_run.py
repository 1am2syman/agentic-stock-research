"""Account-level replays on Phase 5 causal signal tapes."""

import argparse
from collections import defaultdict
from math import floor, isfinite
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

from .phase4 import Costs
from .phase5 import SETUPS

MODES = ("5", "10", "15", "20", "30", "weak", "trail", "structure", "weekly", "regime")
CASES = {
    "main": Costs(),
    "commission": Costs(0),
    "stress": Costs(25),
    "later": Costs(10, 3, 3),
}
START = 1_000_000


def schedule(days, common, lag):
    offset = common.searchsorted(days, side="right") + lag - 1
    return np.where(
        offset < len(common),
        days.searchsorted(common.take(offset.clip(max=len(common) - 1))),
        len(days),
    )


def close_order(t, mode, c, v, age):
    if isfinite(c):
        t["mark"] = c
        t["peak"] = max(t["peak"], c)
        t["pv"] += c * v
        t["volume"] += v
        t["weak"] = t["weak"] + 1 if c * t["volume"] < t["pv"] else 0
    if t["order"]:
        return
    if c <= t["price"] * 0.95:
        t["order"] = "stop"
    elif age >= (int(mode) if mode.isdigit() else 20):
        t["order"] = "time"
    elif mode == "trail" and c <= t["peak"] - 2 * t["atr"]:
        t["order"] = "trail"
    elif mode == "weak" and t["weak"] >= 2:
        t["order"] = "weak"
    elif mode == "structure" and c < t["support"]:
        t["order"] = "structure"


def buy(row, budget, bar, cost, i, day, maturity):
    op, lo, hi, _, v = bar
    if not (hi > lo and abs(op / row.close - 1) <= 0.03000001 and v > 0):
        return None
    qty = floor(budget / (op * cost.buy))
    if not 1 <= qty <= 0.05 * v:
        return None
    return {
        "ticker": row.ticker,
        "signal": row.date,
        "entry": day,
        "at": i,
        "mature_at": maturity,
        "price": op,
        "qty": qty,
        "paid": qty * op * cost.buy,
        "mark": op,
        "peak": op,
        "low_locked": op,
        "atr": row.atr,
        "support": row.support,
        "order": "",
        "blocked": 0,
        "pv": 0.0,
        "volume": 0.0,
        "weak": 0,
    }


class Market:
    def __init__(self, folder, calendar):
        dates = pd.DatetimeIndex(
            pd.read_csv(folder / "days.csv", parse_dates=["date"]).date
        )
        days = dates[dates >= pd.Timestamp("2017-01-01")]
        self.days = days.strftime("%Y-%m-%d").tolist()
        self.months = days.to_period("M")
        self.lags = {n: schedule(days, calendar, n) for n in (2, 3)}
        tape = pd.read_csv(folder / "signals.csv")
        self.books = {}
        for setup in SETUPS:
            self.books[setup] = defaultdict(list)
            for r in tape[tape[setup]].itertuples():
                self.books[setup][r.date].append(r)
        self.prices = {}
        bars = pd.read_csv(folder / "prices.csv")
        for ticker, g in bars.groupby("ticker"):
            a = np.full((len(days), 5), np.nan)
            a[g.session.to_numpy() - (len(dates) - len(days))] = g[
                ["open", "low", "high", "close", "volume"]
            ].to_numpy()
            self.prices[ticker] = a

    def simulate(self, setup, mode, cost):
        sale = self.lags[cost.sale]
        credit = self.lags[cost.cash]
        book = self.books[setup]
        cash = START
        pending = np.zeros(len(self.days) + 1)
        lots = {}
        trades = []
        path = []
        bid = None
        last = -5
        waiting = 0.0
        for i, day in enumerate(self.days):
            cash += pending[i]
            waiting -= pending[i]
            if bid:
                row, budget = bid
                t = buy(row, budget, self.prices[row.ticker][i], cost, i, day, sale[i])
                if t:
                    cash -= t["paid"]
                    lots[row.ticker] = t
                    last = i
                bid = None
            for name, t in list(lots.items()):
                op, lo, hi, c, v = self.prices[name][i]
                if i < t["mature_at"]:
                    t["low_locked"] = min(t["low_locked"], lo)
                    t["blocked"] += int(bool(t["order"]))
                elif t["order"] and hi > lo and t["qty"] <= 0.05 * v:
                    proceeds = t["qty"] * op * cost.sell
                    pending[credit[i]] += proceeds
                    waiting += proceeds
                    t.update(
                        exit=day,
                        exit_price=op,
                        proceeds=proceeds,
                        net=100 * (proceeds / t["paid"] - 1),
                        held=i - t["at"],
                        locked_loss=100 * (1 - t["low_locked"] / t["price"]),
                        maturity=self.days[t["mature_at"]],
                    )
                    trades.append(lots.pop(name))
                    continue
                close_order(t, mode, c, v, i - t["at"] + 1)
            nav = (
                cash
                + waiting
                + sum(t["mark"] * t["qty"] * cost.sell for t in lots.values())
            )
            path.append((day, nav, cash, waiting, len(lots)))
            if len(lots) >= 5 or (mode == "weekly" and i + 1 - last < 5):
                continue
            for row in book.get(day, ()):
                if row.ticker in lots:
                    continue
                weight = (
                    {"rising": 0.2, "mixed": 0.1, "falling": 0}[row.regime]
                    if mode == "regime"
                    else 0.2
                )
                if weight:
                    bid = (row, min(cash, nav * weight, row.value * 0.01))
                break
        return (
            pd.DataFrame(trades),
            pd.DataFrame(path, columns=["date", "nav", "cash", "waiting", "slots"]),
            list(lots.values()),
        )


def summarize(t, e, months):
    values = e.nav.to_numpy()
    cut = e.date.searchsorted("2022-01-01")
    annual = e.groupby(e.date.str[:4]).nav.last()
    row = {
        "trades": len(t),
        "total": 100 * (values[-1] / START - 1),
        "drawdown": 100
        * (1 - values / np.maximum.accumulate(values.clip(min=START))).max(),
        "early": 100 * (values[cut - 1] / START - 1),
        "late": 100 * (values[-1] / values[cut - 1] - 1),
        "up_years": int((annual > annual.shift(fill_value=START)).sum()),
        "exposure": 100 * (1 - (e.cash + e.waiting) / e.nav).mean(),
    }
    if t.empty:
        return row
    avg = t.net.mean()
    residual = (
        (t.net - avg)
        .groupby(pd.to_datetime(t.signal).dt.to_period("M"))
        .sum()
        .reindex(months.unique(), fill_value=0)
        .to_numpy()
    )
    variance = residual @ residual + sum(
        2 * (1 - k / 4) * (residual[k:] @ residual[:-k]) for k in range(1, 4)
    )
    critical = NormalDist().inv_cdf(
        1 - 0.05 / (2 * len(SETUPS) * len(MODES) * len(CASES))
    )
    row.update(
        mean=avg,
        lower=avg - critical * np.sqrt(max(0, variance)) / len(t),
        trimmed=t.net.sort_values().iloc[:-5].mean(),
        win=100 * t.net.gt(0).mean(),
        delayed=t.blocked.gt(0).sum(),
        locked5=100 * t.locked_loss.ge(5 - 1e-8).mean(),
        p95_loss=t.locked_loss.quantile(0.95),
        median_hold=t.held.median(),
    )
    return row


def run(root):
    calendar = pd.DatetimeIndex(
        pd.read_csv(root / "calendar.csv", parse_dates=["date"]).date
    )
    for name in ("primary", "second"):
        folder = root / name
        market = Market(folder, calendar)
        rows = []
        ledgers = []
        curves = []
        positions = []
        for case, cost in CASES.items():
            for setup in SETUPS:
                for mode in MODES:
                    key = {"case": case, "setup": setup, "mode": mode}
                    t, e, lots = market.simulate(setup, mode, cost)
                    rows.append({**key, **summarize(t, e, market.months)})
                    ledgers.append(t.assign(**key))
                    curves.append(e.assign(**key))
                    positions.extend({**lot, **key} for lot in lots)
            print(name, case, flush=True)
        pd.DataFrame(rows).to_csv(folder / "summary.csv", index=False)
        pd.concat(ledgers).to_csv(folder / "trades.csv", index=False)
        pd.DataFrame(positions).to_csv(folder / "positions.csv", index=False)
        pd.concat(curves).to_csv(folder / "equity.csv", index=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    run(parser.parse_args().root)
