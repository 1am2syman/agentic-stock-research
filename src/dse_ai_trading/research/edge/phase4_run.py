"""Replay Phase 4 from the original research directory, with no broker writes."""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from ..inputs import read_object
from .engine import fingerprint, load, seal
from .phase3 import inputs, model_id
from .phase4 import ARMS, Costs, Replay, intraday
from .signals import signals
from .study import metrics, verify

CASES = {
    "regular": Costs(),
    "commission": Costs(0),
    "wide": Costs(25),
    "longer": Costs(10, 3, 3),
    "spot": Costs(10, 1, 1),
    "late_sale": Costs(10, 3, 2),
    "legacy": Costs(10, 9, 9),
    "late_credit": Costs(10, 2, 3),
    "reuse": Costs(10, 2, 0),
    "own_calendar": Costs(),
}


def evaluate(frame, index, other, clearing, candidates, output):
    market = Replay(frame, candidates, index.index, clearing)
    rows, ledgers, curves, open_lots = [], [], [], []
    for case, costs in CASES.items():
        market.clearing = (
            index.index[index.index.day_of_week.isin([6, 0, 1, 2, 3])]
            if case == "own_calendar"
            else clearing
        )
        for arm in ARMS:
            ledger, curve, lots = market.run(arm, costs)
            if ledger.empty:
                raise ValueError(f"No trades in {arm} {case}")
            records = ledger.to_dict("records")
            for trade in records:
                if pd.isna(trade["partial"]):
                    trade["partial_price"] = 0
                trade["partial_date"] = trade["partial"]
            verify(records, other)
            ledger["scale_drift"] = [t["scale_drift"] for t in records]
            ledger["matched"] = ledger.scale_drift.le(2)
            ledger["stress"] = 100 * (
                (1 + ledger.net / 100)
                * Costs(25).sell
                / costs.sell
                * costs.buy
                / Costs(25).buy
                - 1
            )
            stats, _ = metrics(ledger, curve, False)
            for key in ("stress", "verified"):
                stats.pop(key)
            rows.append(
                {
                    "case": case,
                    "arm": arm,
                    "bps": costs.bps,
                    "sale_lag": costs.sale,
                    "cash_lag": costs.cash,
                    "deferred": int(ledger.blocked.gt(0).sum()),
                    "matched": int(ledger.matched.sum()),
                    "checked_mean": ledger.loc[ledger.matched, "net"].mean(),
                    "partial_sales": int(ledger.partial.notna().sum()),
                    "unclosed": len(lots),
                    **stats,
                }
            )
            ledgers.append(ledger.assign(arm=arm, case=case))
            curves.append(curve.assign(arm=arm, case=case))
            open_lots.extend({**t, "arm": arm, "case": case} for t in lots)
    pd.DataFrame(rows).to_csv(output / "summary.csv", index=False)
    pd.concat(ledgers).to_csv(output / "trades.csv", index=False)
    pd.concat(curves).to_csv(output / "equity.csv", index=False)
    pd.DataFrame(open_lots).to_csv(output / "open.csv", index=False)


def daily(folder, out):
    mapping, locks, cutoff = inputs(folder)
    plan = read_object(folder / "phase3/results/plan.json")
    if (
        plan["model"] != model_id()
        or plan["checksum"] != seal(plan)
        or plan["baseline"] != [t["checksum"] for t in locks]
    ):
        raise ValueError("Phase 3 source or plan changed")
    feeds = [load(folder / name, mapping, cutoff) for name in ("ost", "archive")]
    common = pd.DatetimeIndex(
        feeds[0][1].index.intersection(feeds[1][1].index)
    ).sort_values()
    common = common[common.day_of_week.isin([6, 0, 1, 2, 3])]
    out.mkdir(mode=0o700, parents=True)
    pd.DataFrame({"date": common}).to_csv(out / "clearing.csv", index=False)
    for i, name in enumerate(("primary", "second")):
        bars, index = feeds[i]
        if fingerprint(bars, index, mapping, cutoff) != locks[i]["data"]:
            raise ValueError("Original data changed")
        observed = bars[bars.date.isin(index.index)]
        frame = signals(observed, index, mapping).merge(
            observed, on=["ticker", "date"], validate="1:1"
        )
        candidates = pd.read_csv(
            folder / "phase3/results" / name / "signals.csv", parse_dates=["date"]
        )
        expected = frame[frame.accumulation & frame.eligible & (frame.value >= 7e6)]
        if list(zip(candidates.date, candidates.ticker, strict=True)) != list(
            zip(expected.date, expected.ticker, strict=True)
        ) or not np.allclose(candidates.value, expected.value):
            raise ValueError("Unmatched Phase 3 signal tape")
        dest = out / name
        dest.mkdir()
        evaluate(frame, index, feeds[1 - i], common, candidates, dest)
        del frame


def minutes(folder, out):
    for name, suffix in [("primary", "ost"), ("second", "tv")]:
        sub = out / name
        ledger = pd.read_csv(
            sub / "trades.csv", parse_dates=["entry"], low_memory=False
        )
        paths = sorted((folder / "phase4/minutes").glob(f"*-{suffix}.csv"))
        bars = pd.concat([pd.read_csv(path) for path in paths], ignore_index=True)
        details, summary = intraday(
            ledger[ledger.case == "regular"], bars, CASES["regular"]
        )
        details.to_csv(sub / "matched.csv", index=False)
        summary.to_csv(sub / "intraday.csv", index=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--minutes", action="store_true")
    args = parser.parse_args()
    (minutes if args.minutes else daily)(args.folder, args.output)
