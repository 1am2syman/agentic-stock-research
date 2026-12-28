"""Capture one post-close broker session for an existing Phase 3 plan."""

import argparse
import csv
import math
import shutil
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep
from zoneinfo import ZoneInfo

from ...adapters.ost_ecosoft import OSTClient
from .engine import read_bars
from .forward import read_chain
from .phase3 import inputs, paper


def append_bar(source, target, bars, day, *, suspended=False):
    previous = read_bars(source, day)
    if previous.empty or previous.index[-1].date().isoformat() >= day:
        raise ValueError(f"Invalid starting history for {source.name}")
    old_day = previous.index[-1].date().isoformat()
    if not bars or any(b.date > day for b in bars):
        raise ValueError(f"Invalid provider response for {source.name}")
    overlap = [b for b in bars if b.date == old_day]
    current = [b for b in bars if b.date == day]
    if len(overlap) != 1 or not math.isclose(
        overlap[0].close, previous.close.iloc[-1], rel_tol=1e-5
    ):
        raise ValueError(f"Reconcile price adjustment for {source.name}")
    if len(current) != 1 and not (
        suspended and not current and max(b.date for b in bars) == old_day
    ):
        raise ValueError(f"Unconfirmed session for {source.name}")
    shutil.copyfile(source, target)
    if current:
        b = current[0]
        with target.open("a", newline="") as stream:
            csv.writer(stream).writerow([day, b.open, b.high, b.low, b.close, b.volume])
    return bool(current)


def capture(folder, day):
    now = datetime.now(ZoneInfo("Asia/Dhaka"))
    if day != now.date().isoformat() or now.hour < 15:
        raise ValueError("Only capture today after 15:00 Dhaka time")
    mapping, _, cutoff = inputs(folder)
    stage = folder / "phase3"
    root = stage / "paper"
    chain = read_chain(root)
    last = chain[-1]["date"] if chain else cutoff
    if day <= last:
        raise ValueError("Already recorded or out of order")
    source = stage / ("bars-" + last) if chain else folder / "ost"
    client = OSTClient.from_env()
    if client is None:
        raise RuntimeError("Read-only broker client unavailable")
    if (
        client.fetch_market_status() is not False
        or client.fetch_index_data()["DSEX"]["date"] != day
    ):
        raise ValueError("No verified market close")
    with TemporaryDirectory(dir=stage) as tmp:

        def update(ticker):
            path = source / (ticker + ".csv")
            bars = []
            for attempt in range(3):
                bars, _, _ = client.fetch_history(ticker, "1D", 80)
                if bars:
                    break
                sleep(1 + attempt)
            if ticker == "DSEX" and [b.date for b in bars if b.date > last] != [day]:
                raise ValueError("Missing intermediate sessions")
            old = read_bars(path, last)
            suspended = not old.empty and old.index[-1].date().isoformat() < last
            return append_bar(
                path, Path(tmp) / path.name, bars, day, suspended=suspended
            )

        update("DSEX")
        with ThreadPoolExecutor(4) as pool:
            n = sum(pool.map(update, sorted(mapping)))
        destination = stage / ("bars-" + day)
        if destination.exists():
            raise ValueError(
                "Daily input directory already exists. Check the previous capture."
            )
        Path(tmp).rename(destination)
        snapshot = paper(folder, stage / "results/plan.json", destination, day, root)
        print(snapshot, n, "stock closes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("day")
    args = parser.parse_args()
    capture(args.folder, args.day)
