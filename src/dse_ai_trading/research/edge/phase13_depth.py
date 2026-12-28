"""Read-only opening depth for the prior sealed X2 paper nominations."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from math import isfinite
from pathlib import Path
from zoneinfo import ZoneInfo

from ...adapters.ost_ecosoft import OSTClient
from .forward import read_chain

DHAKA = ZoneInfo("Asia/Dhaka")


def fresh(stamp, received):
    try:
        raw = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return False
    # OST may suffix Dhaka wall time with Z. Retain original stamp for audit.
    times = [raw.replace(tzinfo=DHAKA)]
    if raw.tzinfo is not None:
        times.append(raw.astimezone(DHAKA))
    return any(
        t.date() == received.date() and -5 <= (received - t).total_seconds() <= 60
        for t in times
    )


def targets(snapshot):
    names = set()
    for state in snapshot["positions"]:
        if state["bid"]:
            names.add(state["bid"]["ticker"])
        names.update(k for k, t in state["lots"].items() if t["order"])
    return sorted(names)


def observe(root, client, now):
    day = now.date().isoformat()
    if now.strftime("%H:%M") != "10:01":
        raise ValueError("Outside observation minute")
    folder = root / "phase13"
    last = read_chain(folder / "paper")[-1]
    if client.fetch_market_status() is not True:
        return "Market not confirmed open"
    history, _, _ = client.fetch_history("DSEX", "1D", 20)
    prior = [b.date for b in history if b.date < day]
    if (
        not prior
        or prior[-1] != last["date"]
        or client.fetch_index_data()["DSEX"]["date"] != day
    ):
        raise ValueError("No current market date or missing previous ledger")

    def sample(name):
        try:
            d = client.fetch_market_depth(name, require_timestamp=True)
            return {
                "ticker": name,
                "received": datetime.now(DHAKA).isoformat(),
                "stamp": d.as_of,
                "block": d.is_block,
                "open": d.open,
                "asks": d.sell_levels,
                "bids": d.buy_levels,
            }
        except (OSError, ValueError, RuntimeError, KeyError) as e:
            return {"ticker": name, "error": type(e).__name__}

    with ThreadPoolExecutor(4) as pool:
        quotes = list(pool.map(sample, targets(last)))
    dest = folder / "quotes"
    dest.mkdir(exist_ok=True, mode=0o700)
    payload = json.dumps(
        {"day": day, "source": last["checksum"], "quotes": quotes}, allow_nan=False
    )
    with (dest / (day + ".json")).open("x") as stream:
        stream.write(payload)
    return f"{len(quotes)} snapshots"


def price_for(q, day, side, quantity):
    if not q or "error" in q or not q["bids"] or not q["asks"] or q["block"]:
        return None
    received = datetime.fromisoformat(q["received"]).astimezone(DHAKA)
    if received.strftime("%Y-%m-%d %H:%M") != day + " 10:01" or not fresh(
        q["stamp"], received
    ):
        return None
    bids = sorted(q["bids"], key=lambda r: -r["price"])
    asks = sorted(q["asks"], key=lambda r: r["price"])
    if any(
        not (isfinite(r[k]) and r[k] > 0)
        for r in bids + asks
        for k in ("price", "volume")
    ):
        return None
    bid = bids[0]["price"]
    ask = asks[0]["price"]
    if bid > ask or quantity < 1:
        return None
    left = quantity
    gross = 0.0
    for row in asks if side == "buy" else bids:
        take = min(left, int(row["volume"]))
        gross += take * row["price"]
        left -= take
        if not left:
            return gross / quantity, 20000 * (ask - bid) / (ask + bid)
    return None


if __name__ == "__main__":
    client = OSTClient.from_env(timeout=5)
    if client is None:
        raise RuntimeError("Read-only feed unavailable")
    print(observe(Path(sys.argv[1]), client, datetime.now(DHAKA)))
