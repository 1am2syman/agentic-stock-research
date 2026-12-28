"""Prior-close diagnostics and expanding-year pre-maturity forecasts."""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from .engine import fingerprint, load
from .phase3 import inputs

RISK = ["atr_pct", "sigma", "downside"]
THRESHOLDS = (3, 5, 7, 10)


def profile(price, volume):
    hist, edges = np.histogram(price, bins=20, weights=volume)
    left = right = peak = int(hist.argmax())
    while hist[left : right + 1].sum() < 0.7 * hist.sum():
        if right == len(hist) - 1 or (left > 0 and hist[left - 1] >= hist[right + 1]):
            left -= 1
        else:
            right += 1
    return edges[left], edges[right + 1], (edges[peak] + edges[peak + 1]) / 2


def features(window, atr):
    x = window.tail(120)
    c = x.close.to_numpy()
    h = x.high.to_numpy()
    low = x.low.to_numpy()
    v = x.volume.to_numpy()
    # Exclude incomplete weekly and monthly bars from the higher-timeframe check.
    weekly = window.close.resample("W-THU").last().iloc[:-1].dropna()
    monthly = window.close.resample("ME").last().iloc[:-1].dropna()
    price = c[-1]
    tp = (c + h + low) / 3
    anchor = len(c) - 60 + int(low[-60:].argmin())
    avwap = np.average(tp[anchor:], weights=v[anchor:])
    bottom, top, poc = profile(tp[-60:], v[-60:])
    direction = np.sign(np.diff(tp[-15:]))
    flow = v[-14:] * tp[-14:]
    denom = flow[direction != 0].sum()
    spread = h - low
    clv = np.divide(2 * c - h - low, spread, out=np.zeros_like(c), where=spread > 0)
    support = x.low.shift().rolling(20).min().to_numpy()
    sweep = (low < support) & (c > support)
    ret = c[-20:] / c[-21:-1] - 1
    range20 = h[-20:].max() - low[-20:].min()
    return {
        "weekly_up": int(
            weekly.iloc[-1] > weekly.tail(10).mean() > weekly.iloc[-12:-2].mean()
        )
        if len(weekly) >= 12
        else np.nan,
        "monthly_up": int(
            monthly.iloc[-1] > monthly.tail(6).mean() > monthly.iloc[-7:-1].mean()
        )
        if len(monthly) >= 7
        else np.nan,
        "atr_pct": 100 * atr / price,
        "sigma": 100 * ret.std(),
        "downside": 100 * max(0, -ret.min()),
        "spring10": int(sweep[-10:].any()),
        "sweep_today": int(sweep[-1]),
        "absorb": int(clv[-1] >= 1 / 3 and abs(h[-1] / h[-21:-1].max() - 1) <= 0.01),
        "compression": (h[-5:].max() - low[-5:].min()) / range20 if range20 else np.nan,
        "trend_stack": int(price >= c[-20:].mean() > c[-60:].mean() > c.mean())
        if len(c) >= 120
        else np.nan,
        "avwap_gap": 100 * (price / avwap - 1),
        "above_value": int(price > top),
        "below_value": int(price < bottom),
        "poc_gap": 100 * (price / poc - 1),
        "obv_balance": 100 * np.dot(np.sign(np.diff(c[-21:])), v[-20:]) / v[-20:].sum(),
        "mfi": 100 * flow[direction > 0].sum() / denom if denom else np.nan,
        "ad_balance": 100 * np.dot(clv[-20:], v[-20:]) / v[-20:].sum(),
        "overhead": 100 * (h[-21:-1].max() / price - 1),
        "overhead60": 100 * (h[-61:-1].max() / price - 1),
    }


def describe(bars, index, sectors, trades):
    days = index.index
    stock = (
        bars[bars.date.isin(days)]
        .pivot(index="date", columns="ticker", values="close")
        .reindex(days)
    )
    ret = stock.pct_change(20, fill_method=None)
    rs = ret.sub(index.close.pct_change(20, fill_method=None), axis=0)
    accel = rs.diff(5)
    groups = {
        ticker: g.set_index("date").sort_index()
        for ticker, g in bars[bars.date.isin(days)].groupby("ticker")
    }
    rows = []
    for t in trades.itertuples():
        day = pd.Timestamp(t.signal)
        name = t.ticker
        group = groups[name].loc[:day]
        f = features(group, t.atr)
        peers = [s for s in ret.columns if s != name and sectors[s] == sectors[name]]
        f["sector_excess"] = 100 * (ret.loc[day, name] - ret.loc[day, peers].mean())
        f["rs_accel"] = 100 * accel.loc[day, name]
        rows.append(f)
    return pd.DataFrame(rows)


def forecast(train, test, level):
    raw = train[RISK].to_numpy(float)
    scale = raw.std(axis=0)
    scale[scale == 0] = 1
    y = train.locked_loss.ge(level - 1e-8).to_numpy(float)
    base = y.mean()
    values = []
    for vector in test[RISK].to_numpy(float):
        nearest = (
            (((raw - vector) / scale) ** 2).sum(axis=1).argsort(kind="stable")[:60]
        )
        values.append((y[nearest].sum() + 20 * base) / (len(nearest) + 20))
    return base, np.array(values)


def predictions(frame):
    valid = frame[~frame.missing_low.eq(True)].dropna(subset=RISK)
    rows = []
    for year in range(2022, 2027):
        train = valid[valid.maturity < str(year)]
        test = valid[valid.signal.str.startswith(str(year))]
        if len(train) < 60 or test.empty:
            continue
        for level in THRESHOLDS:
            base, p = forecast(train, test, level)
            y = test.locked_loss.ge(level - 1e-8).astype(int)
            rows.append(
                test[["ticker", "signal", "entry", "maturity", "locked_loss"]].assign(
                    year=year,
                    threshold=level,
                    n_train=len(train),
                    latest_train=train.maturity.max(),
                    base=base,
                    p=p,
                    actual=y,
                    brier=(y - p) ** 2,
                    naive=(y - base) ** 2,
                )
            )
    return pd.concat(rows, ignore_index=True)


def run(root):
    sectors, locks, cutoff = inputs(root)
    for i, (feed, src) in enumerate([("primary", "ost"), ("second", "archive")]):
        folder = root / "phase6" / feed
        bars, index = load(root / src, sectors, cutoff)
        if fingerprint(bars, index, sectors, cutoff) != locks[i]["data"]:
            raise ValueError("Historical inputs changed")
        ledger = pd.read_csv(folder / "trades.csv")
        trades = (
            ledger[(ledger["mode"] == "30") & (ledger.case == "main")]
            .sort_values("signal")
            .reset_index(drop=True)
        )
        if "missing_low" not in trades:
            trades["missing_low"] = False
        f = describe(bars, index, sectors, trades)
        x = trades.join(f)
        x.to_csv(folder / "features.csv", index=False)
        # A trade still open at cutoff can already have a known maturity outcome.
        held = pd.read_csv(folder / "positions.csv")
        days = pd.DatetimeIndex(index.index[index.index >= pd.Timestamp("2017-01-01")])
        held = held[
            (held["mode"] == "30")
            & (held.case == "main")
            & held.mature_at.lt(len(days))
        ].reset_index(drop=True)
        held["maturity"] = days.take(held.mature_at.to_numpy()).strftime("%Y-%m-%d")
        held["locked_loss"] = 100 * (1 - held.low_locked / held.price)
        eligible = pd.concat(
            [x, held.join(describe(bars, index, sectors, held))], ignore_index=True
        ).sort_values("signal")
        eligible.to_csv(folder / "risk_inputs.csv", index=False)
        preds = predictions(eligible)
        preds.to_csv(folder / "predictions.csv", index=False)
        preds.groupby("threshold").agg(
            cases=("p", "size"),
            predicted=("p", "mean"),
            observed=("actual", "mean"),
            brier=("brier", "mean"),
            baseline=("naive", "mean"),
        ).to_csv(folder / "risk.csv")
        rows = []
        for era, g in [("early", x[x.exit < "2022"]), ("late", x[x.signal >= "2022"])]:
            for field in f.columns:
                a = g.loc[g.net >= 20, field].dropna()
                b = g.loc[g.net <= 0, field].dropna()
                rows.append(
                    {
                        "period": era,
                        "feature": field,
                        "winners": len(a),
                        "losers": len(b),
                        "win_mean": a.mean(),
                        "loss_mean": b.mean(),
                        "difference": a.mean() - b.mean(),
                    }
                )
        pd.DataFrame(rows).to_csv(folder / "contrast.csv", index=False)
        print(feed, len(x), len(preds), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    run(parser.parse_args().root)
