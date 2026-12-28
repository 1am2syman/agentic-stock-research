"""Observe public quotes for the frozen journal's prior-close accumulation candidates."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from ...adapters.ost_ecosoft import OSTClient
from .forward import read_chain
from .intraday4 import entries
from .phase3 import native

DHAKA = ZoneInfo("Asia/Dhaka")


def depth_snapshot(depth, budget):
    bids = sorted(depth.buy_levels, key=lambda row: -row["price"])
    asks = sorted(depth.sell_levels, key=lambda row: row["price"])
    result = {
        "as_of": depth.as_of,
        "volume": depth.volume,
        "open": depth.open,
        "block": depth.is_block,
    }
    if depth.is_block or not asks or not bids or asks[0]["price"] < bids[0]["price"]:
        return {**result, "status": "unusable_book"}
    bid = bids[0]["price"]
    ask = asks[0]["price"]
    qty = int(budget / (1.004 * ask))
    remaining = qty
    gross = 0.0
    for level in asks:
        count = min(remaining, int(level["volume"]))
        gross += level["price"] * count
        remaining -= count
    full = remaining == 0 and qty > 0
    return {
        **result,
        "status": "observed",
        "bid": bid,
        "ask": ask,
        "ask_qty": asks[0]["volume"],
        "spread_bps": 20000 * (ask - bid) / (ask + bid),
        "target_shares": qty,
        "visible_shares": qty - remaining,
        "visible_vwap": gross / qty if full else None,
        "within_budget": full and gross * 1.004 <= budget,
    }


def bar_snapshot(client, ticker, day):
    bars, _, _ = client.fetch_history(ticker, "5m", 100)
    rows = [
        [ticker, b.date[:19], b.open, b.high, b.low, b.close, b.volume]
        for b in bars
        if b.date[:10] == day and "10:00" <= b.date[11:16] <= "11:00"
    ]
    df = pd.DataFrame(
        rows, columns=["ticker", "time", "open", "high", "low", "close", "volume"]
    )
    signals = native(entries(df).to_json(orient="records"))
    return {
        "bars": rows,
        "entries": signals,
        "status": "complete" if signals and signals[0]["valid"] else "incomplete",
    }


def observe(root, client, now):
    day = now.date().isoformat()
    if not "10:00" <= now.strftime("%H:%M") <= "11:14":
        raise ValueError("Outside first-hour sampling window")
    if client.fetch_market_status() is not True:
        return "market not confirmed open"
    chain = read_chain(root / "phase3/paper")
    history, _, _ = client.fetch_history("DSEX", "1D", 20)
    prior = sorted(b.date for b in history if b.date < day)
    current = client.fetch_index_data().get("DSEX", {}).get("date")
    if not chain or not prior or prior[-1] != chain[-1]["date"] or current != day:
        raise ValueError("Cannot verify prior session and current DSEX date")
    last = chain[-1]
    selected = sorted(
        last["candidates"],
        key=lambda r: (not r["cr"], not r["ac"], -r["value"], r["ticker"]),
    )[:10]
    folder = root / "phase5/quotes" / day
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)

    def sample(row):
        ticker = row["ticker"]
        try:
            if now.hour == 11 and now.minute >= 5:
                result = bar_snapshot(client, ticker, day)
            else:
                result = depth_snapshot(
                    client.fetch_market_depth(ticker), min(200000, row["value"] * 0.01)
                )
        except (OSError, RuntimeError, ValueError, KeyError) as exc:
            result = {"status": "failed", "error": type(exc).__name__}
        return {"ticker": ticker, "received": datetime.now(DHAKA).isoformat(), **result}

    with ThreadPoolExecutor(3) as pool:
        samples = list(pool.map(sample, selected))
    with (folder / (now.strftime("%H%M") + ".json")).open("x") as stream:
        json.dump(
            {
                "start": now.isoformat(),
                "source": last["checksum"],
                "signal": last["date"],
                "candidates": len(last["candidates"]),
                "samples": samples,
            },
            stream,
            allow_nan=False,
        )
    return f"{len(samples)} public market observations"


if __name__ == "__main__":
    client = OSTClient.from_env(timeout=6)
    if client is None:
        raise RuntimeError("Read-only data unavailable")
    print(observe(Path(sys.argv[1]), client, datetime.now(DHAKA)))
