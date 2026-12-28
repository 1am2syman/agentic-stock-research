"""Causal recovery events and cross-sectional ranking inputs."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

from .engine import fingerprint, load
from .phase3 import inputs
from .phase6_features import RISK, describe, forecast
from .signals import signals

SPRINGS = ("spring", "climax", "test", "strength")
RANKS = ("turnover", "obv", "contraction", "sector", "money", "risk")


def recoveries(x):
    out = {key: np.zeros(len(x), dtype=bool) for key in SPRINGS}
    for _, part in x.groupby("ticker", sort=False):
        pending = recovered = tested = None
        last = -2
        for i, j, low, high, close, sup, vol, liquid in part[
            ["session", "low", "high", "close", "support", "rvol", "liquid"]
        ].itertuples(name=None):
            if j != last + 1:
                pending = recovered = tested = None
            last = j
            if tested:
                when, level, barrier = tested
                if j - when > 5 or low < level:
                    tested = None
                elif liquid and close > barrier and vol >= 1.2:
                    out["strength"][i] = True
                    tested = None
            if recovered:
                when, level = recovered
                if j - when > 8 or low < level:
                    recovered = None
                elif liquid and low <= 1.02 * level and close > level and vol <= 0.8:
                    out["test"][i] = True
                    tested = (j, level, high)
                    recovered = None
            if liquid and low <= 0.995 * sup and not pending:
                pending = (j, sup, vol)
            if pending:
                when, level, volume = pending
                if (
                    liquid
                    and close > level
                    and close >= (low + high) / 2
                    and (when == j or low >= level)
                ):
                    out["spring"][i] = True
                    out["climax"][i] = volume >= 1.8
                    recovered = (j, level)
                    pending = None
                elif j - when >= 2:
                    pending = None
    return pd.DataFrame(out, index=x.index)


def ranks(rows):
    x = rows.copy()
    for field in RANKS[1:]:
        x[field] = x.groupby("date")[field].rank(pct=True).fillna(0.5)
    for field in RANKS[2:]:
        x[field] = (x.obv + x[field]) / 2
    x["turnover"] = x.value
    return x


def cr_inputs(folder, bars, index, sectors, train):
    tape = pd.read_csv(folder / "signals.csv")
    cr = tape[tape.cr].reset_index(drop=True).rename(columns={"date": "signal"})
    f = describe(bars, index, sectors, cr)
    ordered = bars[bars.date.isin(index.index)].sort_values(["ticker", "date"])
    vol = ordered.groupby("ticker").volume
    short = vol.transform(lambda v: v.rolling(5).mean())
    long = vol.transform(lambda v: v.shift(5).rolling(15).mean())
    ratio = pd.Series(
        (-short / long).to_numpy(),
        index=pd.MultiIndex.from_frame(ordered[["ticker", "date"]]),
    )
    cr["contraction"] = ratio.reindex(
        pd.MultiIndex.from_arrays([cr.ticker, pd.to_datetime(cr.signal)])
    ).to_numpy()
    cr["obv"] = f.obv_balance
    cr["money"] = f.mfi
    cr["sector"] = f.sector_excess
    cr["probability"] = np.nan
    cr["latest_train"] = ""
    for year, g in cr.groupby(cr.signal.str[:4]):
        history = train[(train.maturity < year) & ~train.missing_low.eq(True)].dropna(
            subset=RISK
        )
        if len(history) >= 60:
            _, p = forecast(history, f.loc[g.index], 5)
            cr.loc[g.index, "probability"] = p
            cr.loc[g.index, "latest_train"] = history.maturity.max()
    cr["risk"] = -cr.probability
    return cr.rename(columns={"signal": "date"})


def prepare(root):
    sectors, locks, cut = inputs(root)
    for i, (feed, source) in enumerate([("primary", "ost"), ("second", "archive")]):
        dest = root / "phase7" / feed
        dest.mkdir(exist_ok=True)
        bars, index = load(root / source, sectors, cut)
        if fingerprint(bars, index, sectors, cut) != locks[i]["data"]:
            raise ValueError("Historical input revision")
        train = pd.read_csv(root / "phase6" / feed / "risk_inputs.csv")
        cr = cr_inputs(root / "phase5/results" / feed, bars, index, sectors, train)
        cr.to_csv(dest / "candidates.csv", index=False)
        obs = bars[bars.date.isin(index.index)]
        x = (
            signals(obs, index, sectors)
            .merge(obs, on=["ticker", "date"], validate="1:1")
            .sort_values(["ticker", "date"])
            .reset_index(drop=True)
        )
        x["session"] = index.index.get_indexer(pd.Index(x.date))
        x["liquid"] = x.eligible & (x.value >= 7e6)
        x = x.join(recoveries(x))
        tape = x[x[list(SPRINGS)].any(axis=1) & x.date.ge("2017-01-01")]
        tape.sort_values(
            ["date", "value", "ticker"], ascending=[True, False, True]
        ).to_csv(dest / "springs.csv", index=False)
        print(feed, len(cr), tape[list(SPRINGS)].sum().to_dict(), flush=True)
        del bars, obs, x


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
