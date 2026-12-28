"""C+R portfolio state shared by historical and prospective accounts."""

import argparse
from math import isfinite
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from .phase3 import inputs
from .phase5_run import CASES, START, Market, buy, close_order, summarize

PAPER = ("30", "trail", "weekly")
MODES = (
    *PAPER,
    "40",
    "50",
    "60",
    "90",
    "small",
    "sector",
    "volatility",
    "correlation",
    "drawdown",
)


def initial():
    return {
        "cash": START,
        "peak": START,
        "nav": START,
        "lots": {},
        "pending": [],
        "last": -5,
        "bid": None,
    }


def size(mode, account, row):
    weight = 0.2
    if mode == "small" or (
        mode == "drawdown" and account["nav"] <= 0.9 * account["peak"]
    ):
        weight = 0.1
    if mode == "volatility" and row.atr > 0:
        weight = min(weight, 0.005 * row.close / row.atr)
    return min(account["cash"], account["nav"] * weight, row.value * 0.01)


def diversifies(mode, held, name, sectors, returns, i):
    for other in held:
        if mode == "sector" and sectors[name] == sectors[other]:
            return False
        if mode == "correlation":
            pair = returns[[name, other]].iloc[max(0, i - 59) : i + 1].dropna()
            if len(pair) < 40 or not pair[name].corr(pair[other]) < 0.7:
                return False
    return True


def nominate(account, mode, rows, i, sectors, returns):
    if len(account["lots"]) >= 5 or (mode == "weekly" and i + 1 - account["last"] < 5):
        return
    for row in rows:
        name = row.ticker
        if name in account["lots"] or not diversifies(
            mode, account["lots"], name, sectors, returns, i
        ):
            continue
        account["bid"] = {
            "ticker": name,
            "date": row.date,
            "budget": size(mode, account, row),
            "close": row.close,
            "value": row.value,
            "atr": row.atr,
            "support": row.support,
        }
        return


def opening(account, mode, day, i, bars, cost, maturity, release, fill=buy):
    account["cash"] += sum(value for due, value in account["pending"] if due <= i)
    account["pending"] = [p for p in account["pending"] if p[0] > i]
    lots = account["lots"]
    bid = account["bid"]
    account["bid"] = None
    if bid:
        name = bid["ticker"]
        lot = fill(
            SimpleNamespace(**bid),
            bid["budget"],
            bars(name),
            cost,
            i,
            day,
            int(maturity),
        )
        if lot:
            lots[name] = lot
            account["last"] = i
            account["cash"] -= lot["paid"]
    sales = []
    for name, t in list(lots.items()):
        op, lo, hi, c, v = bars(name)
        if i < t["mature_at"]:
            t["low_locked"] = min(t["low_locked"], lo)
            t["blocked"] += int(bool(t["order"]))
            if not isfinite(lo):
                t["missing_low"] = True
        elif t["order"] and hi > lo and t["qty"] <= v * 0.05:
            amount = t["qty"] * op * cost.sell
            account["pending"].append([int(release), amount])
            t.update(
                exit=day,
                exit_price=op,
                proceeds=amount,
                net=100 * (amount / t["paid"] - 1),
                held=i - t["at"],
                locked_loss=100 * (1 - t["low_locked"] / t["price"]),
                release=int(release),
            )
            sales.append(lots.pop(name))
            continue
        close_order(
            t, mode if mode.isdigit() or mode in PAPER else "30", c, v, i - t["at"] + 1
        )
    pending = sum(p[1] for p in account["pending"])
    account["nav"] = (
        account["cash"]
        + pending
        + sum(t["qty"] * t["mark"] * cost.sell for t in lots.values())
    )
    account["peak"] = max(account["peak"], account["nav"])
    return sales, pending


def replay(market, mode, cost, sectors, returns):
    state = initial()
    trades = []
    path = []
    for i, day in enumerate(market.days):
        sold, waiting = opening(
            state,
            mode,
            day,
            i,
            lambda name, i=i: market.prices[name][i],
            cost,
            market.lags[cost.sale][i],
            market.lags[cost.cash][i],
        )
        trades.extend(sold)
        path.append((day, state["nav"], state["cash"], waiting, len(state["lots"])))
        nominate(state, mode, market.books["cr"].get(day, ()), i, sectors, returns)
    return (
        pd.DataFrame(trades),
        pd.DataFrame(path, columns=["date", "nav", "cash", "waiting", "slots"]),
        list(state["lots"].values()),
    )


def run(root):
    sectors, _, _ = inputs(root)
    src = root / "phase5/results"
    cal = pd.DatetimeIndex(pd.read_csv(src / "calendar.csv", parse_dates=["date"]).date)
    for feed in ("primary", "second"):
        dest = root / "phase6" / feed
        dest.mkdir()
        market = Market(src / feed, cal)
        returns = pd.DataFrame(
            {k: v[:, 3] for k, v in market.prices.items()}
        ).pct_change(fill_method=None)
        stats, ledgers, curves, lots = [], [], [], []
        for case in ("main", "stress", "later"):
            for mode in MODES:
                t, e, u = replay(market, mode, CASES[case], sectors, returns)
                key = {"case": case, "mode": mode}
                t["maturity"] = [market.days[i] for i in t.mature_at]
                t["pnl"] = t.proceeds - t.paid
                stats.append(
                    {
                        **key,
                        **summarize(t, e, market.months),
                        "top5": t.pnl.nlargest(5).sum(),
                        "realized": t.pnl.sum(),
                        "worst": t.net.min(),
                    }
                )
                ledgers.append(t.assign(**key))
                curves.append(e.assign(**key))
                lots.extend({**p, **key} for p in u)
        for name, df in [
            ("summary", pd.DataFrame(stats)),
            ("trades", pd.concat(ledgers)),
            ("equity", pd.concat(curves)),
            ("positions", pd.DataFrame(lots)),
        ]:
            df.to_csv(dest / (name + ".csv"), index=False)
        print(feed, len(stats), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    run(parser.parse_args().root)
