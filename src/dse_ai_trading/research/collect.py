"""Collect incremental split-adjusted histories into a dedicated research cache."""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
from datetime import datetime
from pathlib import Path
from time import sleep

from ..adapters.tradingview import fetch_history_via_dse_cli
from ..storage.memory import BST, MemoryStore, _atomic_write_text, normalize_ticker
from .inputs import read_object, snapshot_date


def universe(rows: list[dict]) -> list[str]:
    tickers = {"DSEX", "DSES"}
    for row in rows:
        if (
            (row.get("close") or 0) * (row.get("average_volume_10d_calc") or 0) >= 1_500_000
            or (row.get("market_cap_basic") or 0) >= 2_500_000_000
            or (row.get("dividends_yield_current") or 0) >= 4
        ):
            tickers.add(normalize_ticker(row["ticker"]))
    return sorted(tickers)


def history(store: MemoryStore, sym: str, stamp: datetime, dest: Path) -> bool:
    day = stamp.date().isoformat()
    cached = store.load_ohlcv_1d(sym)
    full = 1500
    count = 75 if len(cached) >= 1000 else full
    live = day if stamp.hour < 15 else None
    for size in dict.fromkeys((count, full)):
        bars, source, error = fetch_history_via_dse_cli(sym, "1D", size)
        if not bars or error or source is None:
            return False
        if any(b.date > day for b in bars):
            raise ValueError("Refresh the snapshot before fetching newer market history")
        merged, diagnostics = store.merge_ohlcv_1d(sym, bars, live_today_iso=live, bar_source="dse-data")
        if any(d.code.endswith("NEEDS_FULL_REFRESH") for d in diagnostics):
            continue
        if not merged or merged[-1].date > day:
            return False
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["datetime", "symbol", "open", "high", "low", "close", "volume"])
        for b in merged:
            writer.writerow([b.date, sym, b.open, b.high, b.low, b.close, b.volume])
        _atomic_write_text(dest / (sym + ".csv"), buf.getvalue())
        return True
    return False


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workdir", type=Path, default=os.environ.get("WORKDIR", "."))
    parser.add_argument("--cache", type=Path)
    args = parser.parse_args()
    data = args.workdir / "data"
    dest = data / "history"
    dest.mkdir(parents=True, exist_ok=True)
    now = datetime.now(BST)
    snapshot_date(args.workdir, now.date().isoformat())
    symbols = universe(read_object(data / "snapshot_full.json")["stocks"])
    store = MemoryStore(args.cache or args.workdir / ".history-cache")
    failed = []
    for i, sym in enumerate(symbols, 1):
        if not history(store, sym, now, dest):
            failed.append(sym)
        if i % 25 == 0:
            print(f"{i}/{len(symbols)} attempted", flush=True)
        sleep(0.18)
    _atomic_write_text(data / "failed_history.json", json.dumps(failed))
    if failed:
        raise SystemExit(f"{len(failed)} failed. See failed_history.json before proceeding.")
