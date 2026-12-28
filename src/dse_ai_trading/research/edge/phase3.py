"""Fixed paired quality experiments and forward paper replay."""

import argparse
import hashlib
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from ...storage.memory import normalize_ticker
from ..inputs import read_object
from .accumulation import FIRST, attribution, compare_means
from .engine import fingerprint, load, seal
from .execution import Market
from .fills import inspect_fills
from .quality import quality
from .signals import signals
from .study import metrics, verify

ARMS = ("base", "ac", "ar", "cr", "acr", "rank", "trail")


def model_id():
    files = (
        "execution",
        "signals",
        "filters",
        "quality",
        "phase3",
        "engine",
        "study",
        "accumulation",
    )
    return hashlib.sha256(
        b"".join(Path(__file__).with_name(f + ".py").read_bytes() for f in files)
    ).hexdigest()


def panel(bars, index, mapping):
    observed = bars[bars.date.isin(index.index)]
    frame = signals(observed, index, mapping).merge(
        observed, on=["date", "ticker"], validate="1:1"
    )
    return frame.join(quality(frame, index))


def simulate(market, frame, arm, start):
    rows = frame[frame[arm if arm not in ("rank", "trail") else "base"]]
    if arm == "rank":
        rows = rows.sort_values(
            ["score", "value", "ticker"], ascending=[False, False, True]
        )
    else:
        rows = rows.sort_values(["value", "ticker"], ascending=[False, True])
    bids = defaultdict(list)
    for day, n in zip(
        market.days.get_indexer(rows.date),
        pd.Index(market.names).get_indexer(rows.ticker),
        strict=True,
    ):
        bids["accumulation", day].append(n)
    market.bids = bids
    rule = "accumulation/trail" if arm == "trail" else "accumulation/vwap"
    trades, path, positions = market.simulate(
        dict.fromkeys(market.days.year, rule), start
    )
    return (
        trades,
        pd.DataFrame(path, columns=["date", "equity", "cash", "slots", "drawdown"]),
        positions,
    )


def excursions(trades, market):
    for t in trades:
        # Include entry close through the close before sale, never exit-day high.
        n = market.names.index(t["ticker"])
        closes = market.values["close"][t["d"] + 1 : t["d"] + 1 + t["sessions"], n]
        peak = max(t["price"], np.nanmax(closes))
        t["peak_pct"] = 100 * (peak / t["price"] - 1)
        t["giveback_pp"] = 100 * (peak - t["exit_price"]) / t["price"]
        t["origin"] = t["signal"]


def research(frame, index, other, out):
    market = Market(frame, index)
    start = int(index.index.searchsorted(pd.Timestamp(FIRST, 1, 1)))
    months = pd.period_range(index.index[start], index.index[-1], freq="M")
    base = None
    stats, ledgers, equity = [], [], []
    frame.loc[
        frame.base,
        ["date", "ticker", "close", "value", "ac", "ar", "cr", "acr", "score"],
    ].to_csv(out / "signals.csv", index=False)
    for arm in ARMS:
        trades, curve, positions = simulate(market, frame, arm, start)
        equity.append(curve.assign(arm=arm))
        if not trades:
            if arm == "base":
                raise ValueError("No baseline trades")
            stats.append({"arm": arm, "trades": 0})
            continue
        excursions(trades, market)
        verify(trades, other)
        ledger = pd.DataFrame(trades)
        ledgers.append(ledger.assign(arm=arm))
        if base is None:
            base = ledger
        score, checks = metrics(ledger, curve, True)
        lo, hi = compare_means(base, ledger, months)
        stats.append(
            {
                "arm": arm,
                **score,
                **attribution(base, ledger),
                "delta_low": lo,
                "delta_high": hi,
                "gave_back_5": int(
                    ((ledger.peak_pct >= 5) & (ledger.giveback_pp >= 5)).sum()
                ),
                "peaked_5": int((ledger.peak_pct >= 5).sum()),
                "losses": int((ledger.net < 0).sum()),
                "open_slots": len(positions),
                "passed": sum(checks.values()),
                "criteria": len(checks),
            }
        )
    pd.concat(ledgers).to_csv(out / "trades.csv", index=False)
    pd.concat(equity).to_csv(out / "equity.csv", index=False)
    pd.DataFrame(stats).to_csv(out / "comparison.csv", index=False)


def timing(folder, minutes):
    ledger = pd.read_csv(folder / "trades.csv")
    trades = ledger[ledger.entry >= "2026-09-01"]
    checked = inspect_fills(trades, minutes)
    checked.to_csv(folder / "fills.csv", index=False)
    return (
        checked.groupby("arm")
        .agg(
            attempts=("ticker", "size"),
            matched=("delta", "count"),
            mean_delta=("delta", "mean"),
            median_delta=("delta", "median"),
        )
        .reset_index()
    )


def inputs(folder):
    mapping = read_object(folder / "paired.json")
    if not mapping or any(normalize_ticker(t) != t or t == "DSEX" for t in mapping):
        raise ValueError("Invalid sector map")
    locks = [read_object(folder / name / "lock.json") for name in ("final", "reverse")]
    cutoff = locks[0]["cutoff"]
    code = hashlib.sha256(
        b"".join(
            Path(__file__).with_name(f + ".py").read_bytes()
            for f in ("engine", "signals", "study", "execution")
        )
    ).hexdigest()
    if any(
        lock["checksum"] != seal(lock)
        or lock["rule"] != "accumulation/vwap"
        or lock["cutoff"] != cutoff
        or lock["code"] != code
        for lock in locks
    ):
        raise ValueError("Invalid baseline lock")
    return mapping, locks, cutoff


def run(folder, out):
    mapping, locks, cutoff = inputs(folder)
    feeds = [load(folder / name, mapping, cutoff) for name in ("ost", "archive")]
    for feed, lock in zip(feeds, locks, strict=True):
        if fingerprint(*feed, mapping, cutoff) != lock["data"]:
            raise ValueError("Baseline snapshot has changed")
    if locks[0]["data"] == locks[1]["data"]:
        raise ValueError("Duplicate feeds")
    out.mkdir(parents=True, mode=0o700)
    for i, name in enumerate(("primary", "second")):
        sub = out / name
        sub.mkdir()
        bars, index = feeds[i]
        research(panel(bars, index, mapping), index, feeds[1 - i], sub)
    plan = {
        "cutoff": cutoff,
        "model": model_id(),
        "baseline": [lock["checksum"] for lock in locks],
        "arms": list(ARMS),
        "protocol": hashlib.sha256(
            (folder / "phase3/protocol.txt").read_bytes()
        ).hexdigest(),
    }
    plan["checksum"] = seal(plan)
    (out / "plan.json").write_text(json.dumps(plan, indent=2))


def native(payload):
    try:
        return json.loads(payload)
    except ValueError as exc:
        raise ValueError("Invalid paper data") from exc


def paper(folder, plan_path, history, day, root):
    from .forward import read_chain, record

    mapping, locks, cutoff = inputs(folder)
    plan = read_object(plan_path)
    if (
        plan["checksum"] != seal(plan)
        or plan["model"] != model_id()
        or plan["cutoff"] != cutoff
        or plan["baseline"] != [lock["checksum"] for lock in locks]
        or plan["protocol"]
        != hashlib.sha256((folder / "phase3/protocol.txt").read_bytes()).hexdigest()
    ):
        raise ValueError("Phase 3 plan mismatch")
    now = datetime.now(ZoneInfo("Asia/Dhaka"))
    if (
        day <= cutoff
        or day > now.date().isoformat()
        or (day == now.date().isoformat() and now.hour < 15)
    ):
        raise ValueError("Supply a completed post-study session")
    bars, index = load(history, mapping, day)
    if fingerprint(bars, index, mapping, cutoff) != locks[0]["data"]:
        raise ValueError("Historical inputs changed")
    start = int(index.index.searchsorted(pd.Timestamp(cutoff), side="right"))
    chain = read_chain(root) if root.exists() else []
    days = [str(d.date()) for d in index.index[start:]]
    if [r["date"] for r in chain] not in (days[:-1], days):
        raise ValueError("Missing or out-of-order paper sessions")
    if chain:
        last = chain[-1]
        if last["positions"][0]["data"] != fingerprint(
            bars, index, mapping, last["date"]
        ):
            raise ValueError("Paper history revised")
    if not bars.date.eq(index.index[-1]).any():
        raise ValueError("Missing close for all stocks")
    f = panel(bars, index, mapping)
    market = Market(f, index)
    candidates = f.loc[
        f.base & f.date.eq(index.index[-1]),
        ["ticker", "close", "value", "score", "ac", "ar", "cr", "acr"],
    ]
    positions: list[dict] = [{"data": fingerprint(bars, index, mapping, day)}]
    for arm in ARMS:
        trades, curve, opened = simulate(market, f, arm, start)
        positions.append(
            {
                "arm": arm,
                "equity": float(curve.equity.iloc[-1]),
                "completed": len(trades),
                "lots": native(
                    pd.DataFrame(opened).to_json(orient="records", date_format="iso")
                ),
                "sales": native(
                    pd.DataFrame(
                        [t for t in trades if t["exit"] == index.index[-1]]
                    ).to_json(orient="records", date_format="iso")
                ),
            }
        )
    return record(
        root,
        day,
        plan["checksum"],
        native(candidates.to_json(orient="records")),
        positions,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--paper", type=Path)
    parser.add_argument("--history", type=Path)
    parser.add_argument("--day")
    args = parser.parse_args()
    if args.paper:
        if not args.history or not args.day:
            parser.error("Paper replay requires --history and --day")
        print(paper(args.folder, args.paper, args.history, args.day, args.output))
    else:
        run(args.folder, args.output)


if __name__ == "__main__":
    main()
