"""Phase 5. Keep forward labels separate from investable signals."""

import argparse
import hashlib
from pathlib import Path

import numpy as np
import pandas as pd

from .engine import fingerprint, load
from .phase3 import inputs, panel

SETUPS = ("ac", "cr", "leaders", "expansion", "confirmed", "retest", "continuation")
FEATURES = (
    "base",
    "ac",
    "cr",
    "acr",
    "leading",
    "leaders",
    "expansion",
    "continuation",
    "confirmed",
    "retest",
    "falling",
    "high_volume",
    "tight",
)


def technical(frame, days):
    x = frame.sort_values(["ticker", "date"]).reset_index(drop=True)
    x["session"] = days.get_indexer(x.date)
    x["liquid"] = x.eligible & x.value.ge(7e6)
    x["leaders"] = x.acr & x.leading
    x["falling"] = x.regime.eq("falling")
    x["high_volume"] = x.rvol.ge(1.8)
    x["tight"] = x.atr.le(0.03 * x.close)
    g = x.groupby("ticker", sort=False)
    level = g.resistance.shift(2)
    after = g.expansion.shift(2, fill_value=False) & g.session.diff(2).eq(2)
    held = g.close.shift().gt(level) & x.close.gt(level)
    x["confirmed"] = after & held
    x["retest"] = x.confirmed & (g.low.shift().le(level) | x.low.le(level))
    x["failed"] = after & ~held
    return x


def outcomes(x):
    g = x.groupby("ticker", sort=False)
    complete = (g.session.shift(-30) - x.session).eq(30)
    peak = x.close.rolling(30).max().shift(-30)
    gain = 100 * (peak / g.open.shift(-1) - 1)
    # A full horizon ends within its own evaluation block.
    end = g.date.shift(-30)
    valid = (
        complete
        & x.liquid
        & x.date.ge("2017-01-01")
        & (x.date.lt("2022-01-01") == end.lt("2022-01-01"))
    )
    events = x.loc[
        valid, ["ticker", "date", *FEATURES, "rvol", "close", "resistance"]
    ].copy()
    events["gain"] = gain[valid]
    events["terminal"] = 100 * (g.close.shift(-30)[valid] / g.open.shift(-1)[valid] - 1)
    events["period"] = np.where(events.date.lt("2022-01-01"), "early", "late")
    events["outcome"] = np.select(
        [
            g.retest.shift(-2, fill_value=False)[valid],
            g.confirmed.shift(-2, fill_value=False)[valid],
            g.failed.shift(-2, fill_value=False)[valid],
        ],
        ["retest", "held", "failed"],
        default="other",
    )
    for field in FEATURES:
        events["prior_" + field] = g[field].shift(fill_value=False)[
            valid
        ] & g.session.diff()[valid].eq(1)
    events["prior_valid"] = g.session.diff()[valid].eq(1)
    return events


def profile(events, dest):
    rows = []
    for period, b in events.groupby("period"):
        for cohort, z in [("all", b), ("breakouts", b[b.expansion & b.prior_valid])]:
            winner = z.gain.ge(20)
            loser = z.gain.lt(8)
            for field in ("universe", *FEATURES):
                flag = (
                    pd.Series(True, index=z.index)
                    if field == "universe"
                    else z[("prior_" if cohort == "breakouts" else "") + field]
                )
                sample = z[flag]
                rows.append(
                    {
                        "period": period,
                        "cohort": cohort,
                        "feature": field,
                        "count": len(sample),
                        "winners": int((winner & flag).sum()),
                        "winner_share": 100 * flag[winner].mean(),
                        "loser_share": 100 * flag[loser].mean(),
                        "median_end": sample.terminal.median(),
                        **{
                            f"hit{k}": 100 * sample.gain.ge(k).mean()
                            for k in (8, 12, 15, 20)
                        },
                    }
                )
    pd.DataFrame(rows).to_csv(dest / "profile.csv", index=False)
    breaks = events[events.expansion].copy()
    breaks["winner"] = breaks.gain.ge(20) * 100
    breaks.groupby(["period", "outcome"]).agg(
        count=("gain", "size"),
        hit20=("winner", "mean"),
        median_end=("terminal", "median"),
    ).to_csv(dest / "breakouts.csv")
    breaks.to_csv(dest / "events.csv", index=False)


def prepare(root: Path, out: Path):
    mapping, locks, cutoff = inputs(root)
    out.mkdir(mode=0o700, parents=True)
    (out / "protocol.sha256").write_text(
        hashlib.sha256((root / "phase5/protocol.txt").read_bytes()).hexdigest()
    )
    common = None
    for i, (name, folder) in enumerate([("primary", "ost"), ("second", "archive")]):
        dest = out / name
        dest.mkdir()
        bars, index = load(root / folder, mapping, cutoff)
        if fingerprint(bars, index, mapping, cutoff) != locks[i]["data"]:
            raise ValueError("Baseline changed")
        days = pd.DatetimeIndex(index.index)
        common = days if common is None else common.intersection(days)
        x = technical(panel(bars, index, mapping), days)
        del bars
        profile(outcomes(x), dest)
        use = x.liquid & x[list(SETUPS)].any(axis=1) & x.date.ge("2017-01-01")
        x.loc[
            use,
            [
                "date",
                "ticker",
                "regime",
                "value",
                "close",
                "support",
                "resistance",
                "atr",
                *SETUPS,
            ],
        ].sort_values(
            ["date", "value", "ticker"], ascending=[True, False, True]
        ).to_csv(dest / "signals.csv", index=False)
        days.to_series().to_csv(dest / "days.csv", index=False, header=["date"])
        x.loc[
            x.date.ge("2017-01-01"),
            ["ticker", "session", "open", "low", "high", "close", "volume"],
        ].to_csv(dest / "prices.csv", index=False)
        del x
    if common is not None:
        common[common.day_of_week.isin([0, 1, 2, 3, 6])].to_series().to_csv(
            out / "calendar.csv", index=False, header=["date"]
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    prepare(args.root, args.out)
