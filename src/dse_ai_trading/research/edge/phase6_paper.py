"""Append three quote-aware paper accounts without changing the source journal."""

import hashlib
import json
import sys
from datetime import datetime
from math import floor, isfinite
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas as pd

from ..inputs import read_object
from .engine import fingerprint, load, seal
from .forward import read_chain, record
from .phase3 import inputs, model_id, native
from .phase5_run import CASES, buy
from .phase6 import PAPER, initial, nominate, opening

DHAKA = ZoneInfo("Asia/Dhaka")
FIRST = "2026-12-28"


def version(root):
    digest = hashlib.sha256((root / "phase6/protocol.txt").read_bytes())
    for name in (
        "phase6_paper",
        "phase6",
        "phase5_run",
        "phase5_quotes",
        "phase4",
        "forward",
    ):
        digest.update(Path(__file__).with_name(name + ".py").read_bytes())
    digest.update(model_id().encode())
    return digest.hexdigest()


def quote_book(root, day, prior):
    path = root / "phase5/quotes" / day / "1000.json"
    if not path.exists():
        return {}
    snapshot = read_object(path)
    if snapshot["source"] != prior["checksum"] or snapshot["signal"] != prior["date"]:
        raise ValueError("Opening sample belongs to another signal")
    start = datetime.fromisoformat(snapshot["start"]).astimezone(DHAKA)
    if start.strftime("%Y-%m-%d %H:%M") != day + " 10:00":
        return {}
    books = {}
    for q in snapshot["samples"]:
        received = datetime.fromisoformat(q["received"]).astimezone(DHAKA)
        if (
            q["status"] != "observed"
            or not 0 <= (received - start).total_seconds() <= 60
        ):
            continue
        try:
            stamp = pd.Timestamp(q["as_of"])
            if pd.isna(stamp):
                continue
            stamp = (
                stamp.tz_localize(DHAKA)
                if stamp.tzinfo is None
                else stamp.tz_convert(DHAKA)
            )
        except (TypeError, ValueError):
            continue
        if (
            stamp.strftime("%Y-%m-%d %H:%M") == day + " 10:00"
            and abs((received - stamp).total_seconds()) <= 60
        ):
            books[q["ticker"]] = q
    return books


def quote_fill(q, row, budget, bar, cost, i, day, maturity):
    if (
        not q
        or q.get("block")
        or not q.get("within_budget")
        or q["visible_vwap"] is None
    ):
        return None
    op, lo, hi, _, _ = bar
    price = max(op * (1 + cost.bps / 10000), q["visible_vwap"])
    if not (
        0 < q["bid"] <= q["ask"] <= q["visible_vwap"] + 1e-8
        and q["visible_shares"] >= q["target_shares"] > 0
        and lo <= q["visible_vwap"] <= hi
        and abs(q["open"] - op) < 0.01
        and abs(price / row.close - 1) <= 0.03000001
    ):
        return None
    lot = buy(row, budget, bar, cost, i, day, maturity)
    if not lot:
        return None
    qty = min(floor(budget / (price * 1.004)), q["target_shares"])
    if qty < 1:
        return None
    lot.update(
        qty=qty,
        price=price,
        paid=qty * price * 1.004,
        low_locked=price,
        mark=price,
        peak=price,
        quote=q["received"],
        spread=q["spread_bps"],
    )
    return lot


def signal_rows(source, bars):
    rows = []
    for item in source["candidates"]:
        if not item["cr"]:
            continue
        x = bars[bars.ticker == item["ticker"]].sort_values("date")
        prev = x.close.shift()
        true_range = pd.concat(
            [x.high - x.low, (x.high - prev).abs(), (x.low - prev).abs()], axis=1
        ).max(axis=1, skipna=False)
        atr = float(
            true_range.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean().iloc[-1]
        )
        if (
            x.date.iloc[-1].date().isoformat() != source["date"]
            or abs(x.close.iloc[-1] - item["close"]) > 1e-6
            or not isfinite(atr)
        ):
            raise ValueError("Invalid current signal")
        rows.append(
            SimpleNamespace(
                **item,
                date=source["date"],
                atr=atr,
                support=float(x.low.iloc[-21:-1].min()),
            )
        )
    return sorted(rows, key=lambda r: (-r.value, r.ticker))


def step(mode, state, i, day, rows, prices, books):
    def fill(row, *args):
        return quote_fill(books.get(row.ticker), row, *args)

    def bar(name):
        return prices.get(name, (float("nan"),) * 5)

    prior = state["bid"]
    sold, _ = opening(state, mode, day, i, bar, CASES["main"], i + 2, i + 2, fill)
    action = "none" if not prior else ("filled" if state["last"] == i else "skipped")
    nominate(state, mode, rows, i, {}, None)
    return {
        "mode": mode,
        "account": state,
        "action": action,
        "previous_bid": prior,
        "sales": sold,
    }


def update(root):
    src = root / "phase3"
    dest = root / "phase6/paper"
    plan = read_object(src / "results/plan.json")
    if plan["checksum"] != seal(plan) or plan["model"] != model_id():
        raise ValueError("Source model mismatch")
    chain = read_chain(src / "paper")
    past = read_chain(dest)
    protocol = version(root)
    if not chain or chain[0]["date"] != FIRST or len(past) > len(chain):
        raise ValueError("Missing source observations")
    for j, s in enumerate(past):
        if (
            s["protocol"] != protocol
            or s["date"] != chain[j]["date"]
            or s["positions"][0]["source"] != chain[j]["checksum"]
        ):
            raise ValueError("Frozen experiment changed")
    if len(chain) == len(past):
        return "Already current"
    mapping, _, _ = inputs(root)
    for i in range(len(past), len(chain)):
        source = chain[i]
        day = source["date"]
        bars, index = load(src / ("bars-" + day), mapping, day)
        if (
            source["protocol"] != plan["checksum"]
            or fingerprint(bars, index, mapping, day) != source["positions"][0]["data"]
        ):
            raise ValueError("Input history changed")
        if pd.DatetimeIndex(index.index[index.index >= pd.Timestamp(FIRST)]).strftime(
            "%Y-%m-%d"
        ).tolist() != [x["date"] for x in chain[: i + 1]]:
            raise ValueError("Missing market session")
        rows = signal_rows(source, bars[bars.date.isin(index.index)])
        prices = {
            r.ticker: (r.open, r.low, r.high, r.close, r.volume)
            for r in bars[bars.date == pd.Timestamp(day)].itertuples()
        }
        books = quote_book(root, day, chain[i - 1]) if i else {}
        positions = [{"source": source["checksum"], "quoted": sorted(books)}]
        for j, mode in enumerate(PAPER, 1):
            state = past[-1]["positions"][j]["account"] if past else initial()
            positions.append(step(mode, state, i, day, rows, prices, books))
        record(
            dest,
            day,
            protocol,
            [vars(r) for r in rows],
            native(json.dumps(positions, allow_nan=False)),
        )
        past = read_chain(dest)
    return f"Recorded {past[-1]['date']}"


if __name__ == "__main__":
    print(update(Path(sys.argv[1])))
