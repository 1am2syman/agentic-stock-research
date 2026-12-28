"""Rebuild technical signals and maturity training on the OST index calendar."""

import sys
from pathlib import Path

import pandas as pd

from ...adapters.ost_ecosoft import DSE_SPECIAL_SESSIONS
from ..inputs import read_object
from .engine import fingerprint, load
from .phase3 import inputs, panel
from .phase5 import SETUPS
from .phase5_run import CASES, Market
from .phase6 import replay
from .phase6_features import describe
from .phase7_signals import cr_inputs


def restore(bars, index, folder, mapping, cutoff):
    last = max(DSE_SPECIAL_SESSIONS)
    if cutoff < last:
        raise ValueError("Special sessions exceed snapshot cutoff")
    additional, special = load(folder, mapping, last)
    if (
        set(pd.DatetimeIndex(special.index).strftime("%Y-%m-%d"))
        != DSE_SPECIAL_SESSIONS
    ):
        raise ValueError("Unexpected special session calendar")
    if (
        not additional.date.isin(special.index).all()
        or index.index.intersection(special.index).size
    ):
        raise ValueError("Overlapping or unverified session")
    merged = (
        pd.concat([bars, additional], ignore_index=True)
        .sort_values(["ticker", "date"])
        .reset_index(drop=True)
    )
    if merged.duplicated(["ticker", "date"]).any():
        raise ValueError("Duplicate stock candle")
    return merged, pd.concat([index, special]).sort_index()


def prepare(root):
    mapping, locks, cut = inputs(root)
    dest = root / "phase10/verified"
    dest.mkdir(exist_ok=True)
    bars, index = load(root / "ost", mapping, cut)
    if fingerprint(bars, index, mapping, cut) != locks[0]["data"]:
        raise ValueError("OST snapshot changed")
    bars, index = restore(bars, index, dest.parent / "special", mapping, cut)
    index.to_csv(dest / "index.csv")
    x = panel(bars, index, mapping)
    dates = pd.DatetimeIndex(index.index)
    x["session"] = dates.get_indexer(pd.Index(x.date))
    active = x.date.ge("2017-01-01")
    x.loc[
        active, ["ticker", "session", "open", "low", "high", "close", "volume"]
    ].sort_values(["ticker", "session"]).to_csv(dest / "prices.csv", index=False)
    dates.to_series().to_csv(dest / "days.csv", index=False, header=["date"])
    tape = x[active & x.eligible & x.value.ge(7e6) & x.cr].copy()
    del x
    for field in SETUPS:
        if field not in tape:
            tape[field] = False
    fields = [
        "date",
        "ticker",
        "regime",
        "value",
        "close",
        "support",
        "resistance",
        "atr",
        *SETUPS,
    ]
    tape[fields].sort_values(
        ["date", "value", "ticker"], ascending=[True, False, True]
    ).to_csv(dest / "signals.csv", index=False)
    m = Market(dest, dates)
    trades, _, held = replay(m, "30", CASES["main"], mapping, None)
    all_lots = pd.concat([trades, pd.DataFrame(held)], ignore_index=True)
    history = (
        all_lots[all_lots.mature_at.lt(len(m.days))]
        .sort_values("signal")
        .reset_index(drop=True)
    )
    history["maturity"] = [m.days[i] for i in history.mature_at]
    history["locked_loss"] = 100 * (1 - history.low_locked / history.price)
    if "missing_low" not in history:
        history["missing_low"] = False
    train = history.join(describe(bars, index, mapping, history))
    train.to_csv(dest / "risk_inputs.csv", index=False)
    cr = cr_inputs(dest, bars, index, mapping, train)
    cr.to_csv(dest / "candidates.csv", index=False)
    print("Native signals and training", len(cr), len(train), flush=True)
    del bars, index, m
    day = "2026-12-28"
    latest, idx = load(root / f"phase3/bars-{day}", mapping, day)
    journal = read_object(root / f"phase3/paper/{day}.json")
    if fingerprint(latest, idx, mapping, day) != journal["positions"][0]["data"]:
        raise ValueError("Close capture mismatch")
    latest, idx = restore(latest, idx, dest.parent / "special", mapping, day)
    sample = panel(latest, idx, mapping)
    current = sample[
        sample.date.eq(day) & sample.eligible & sample.value.ge(7e6) & sample.cr
    ].copy()
    current[["date", "ticker", "close", "support", "atr", "value", "regime"]].to_csv(
        dest / "current.csv", index=False
    )
    print("Close", current.ticker.tolist())


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
