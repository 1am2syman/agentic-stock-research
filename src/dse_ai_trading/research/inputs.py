"""Read one dated market snapshot. Reject accidental mixing of research vintages."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path

import pandas as pd

from ..adapters.ecosoft_local import extract_shareholding_points
from ..storage.memory import BST, normalize_ticker


def read_object(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read {path.name}: {exc}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"Expected an object in {path.name}")
    return value


def snapshot_date(workdir: Path, requested: str | None = None) -> pd.Timestamp:
    snapshot = read_object(workdir / "data/snapshot_full.json")
    stamp = datetime.fromisoformat(snapshot["as_of"])
    day = stamp.astimezone(BST).date() if stamp.tzinfo else stamp.date()
    if requested and requested != day.isoformat():
        raise ValueError(f"Snapshot is dated {day}, requested {requested}. Use matching archived inputs.")
    result = pd.Timestamp(day)
    if not isinstance(result, pd.Timestamp):
        raise ValueError("Invalid snapshot date")
    return result


def stage_main(stage) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workdir", type=Path, default=os.getenv("WORKDIR", "."))
    parser.add_argument("--as-of")
    args = parser.parse_args()
    stage(args.workdir, snapshot_date(args.workdir, args.as_of))


def load_daily(workdir: Path, symbol: str, as_of: pd.Timestamp) -> pd.DataFrame | None:
    path = workdir / "data/history" / (normalize_ticker(symbol) + ".csv")
    if not path.is_file():
        return None
    frame = pd.read_csv(path)
    dates = pd.to_datetime(frame["datetime" if "datetime" in frame else "date"])
    frame["date"] = dates.dt.tz_localize(None).dt.normalize()
    frame = frame.drop_duplicates("date", keep="last").set_index("date").sort_index().loc[:as_of]
    fields = ["open", "high", "low", "close", "volume"]
    frame[fields] = frame[fields].apply(pd.to_numeric, errors="coerce")
    return frame[frame["close"].gt(0) & frame["volume"].ge(0)]


def ownership_changes(raw: dict, as_of: pd.Timestamp) -> tuple[float, ...]:
    months = {
        int(p.date[:4]) * 12 + int(p.date[5:7]): p
        for p in extract_shareholding_points(raw)
        if p.date <= as_of.date().isoformat()
    }
    if not months:
        return (float("nan"),) * 4
    last = max(months)

    def delta(offset: int, combined: bool) -> float:
        old = months.get(last - offset)
        if old is None:
            return float("nan")
        cur = months[last]
        diff = cur.institute_pct - old.institute_pct
        if combined:
            diff += cur.sponsor_pct + cur.foreign_pct - old.sponsor_pct - old.foreign_pct
        return diff

    return delta(3, False), delta(12, False), delta(6, True), delta(12, True)
