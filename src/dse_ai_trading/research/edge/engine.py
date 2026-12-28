"""Offline, reproducible research runs. Only dated technical data enter the model."""

import hashlib
import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from ...storage.memory import normalize_ticker
from ..inputs import read_object


def read_bars(path: Path, cutoff: str) -> pd.DataFrame:
    columns = ["date", "open", "high", "low", "close", "volume"]
    data = pd.read_csv(path).rename(columns={"datetime": "date"})[columns]
    data["date"] = pd.to_datetime(data.date, format="%Y-%m-%d")
    data = data[data.date <= cutoff].sort_values("date").set_index("date").astype(float)
    prices = data[["open", "high", "low", "close"]]
    if (
        data.index.has_duplicates
        or not np.isfinite(data.values).all()
        or (prices <= 0).any().any()
        or (data.volume < 0).any()
        or (prices.max(axis=1) > data.high).any()
        or (prices.min(axis=1) < data.low).any()
    ):
        raise ValueError(f"Invalid or duplicate OHLCV in {path.name}")
    return data


def load(folder, mapping, cutoff, optional=False) -> tuple[pd.DataFrame, pd.DataFrame]:
    index = read_bars(folder / "DSEX.csv", cutoff)
    if index.empty or index.index[-1].date().isoformat() != cutoff:
        raise ValueError("DSEX history must include the requested close")
    frames = []
    for ticker in sorted(mapping):
        path = folder / f"{ticker}.csv"
        if optional and not path.exists():
            continue
        bars = read_bars(path, cutoff)
        if not bars.empty:
            frames.append(bars.assign(ticker=ticker))
    if not frames:
        raise ValueError("No stocks at this cutoff")
    return pd.concat(frames).reset_index(), index


def fingerprint(bars, index, mapping, cutoff):
    digest = hashlib.sha256(json.dumps(mapping, sort_keys=True).encode())
    for frame in (bars[bars.date <= cutoff], index.loc[:cutoff].reset_index()):
        digest.update(
            pd.util.hash_pandas_object(frame, index=False).to_numpy().tobytes()
        )
    return digest.hexdigest()


def seal(lock):
    fields = {k: v for k, v in lock.items() if k != "checksum"}
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def run(
    history: Path,
    sectors: Path,
    output: Path,
    as_of: str,
    verify_history: Path | None = None,
    paper: Path | None = None,
) -> Path:
    from .report import render
    from .signals import signals
    from .study import evaluate

    cutoff = date.fromisoformat(as_of).isoformat()
    mapping = read_object(sectors)
    if (
        not isinstance(mapping, dict)
        or not mapping
        or any(
            normalize_ticker(k) != k
            or k == "DSEX"
            or not isinstance(v, str)
            or not v.strip()
            for k, v in mapping.items()
        )
    ):
        raise ValueError("Expected a nonempty ticker to sector mapping")
    if output.exists():
        raise ValueError("Choose a new output directory")
    bars, index = load(history, mapping, cutoff)
    if len(index) < 250:
        raise ValueError("At least 250 index sessions required")
    alternate = load(verify_history, mapping, cutoff, True) if verify_history else None
    code = hashlib.sha256(
        b"".join(
            (Path(__file__).parent / f).read_bytes()
            for f in ("engine.py", "signals.py", "study.py", "execution.py")
        )
    ).hexdigest()
    frozen = read_object(paper) if paper else None
    if paper:
        if (
            not isinstance(frozen, dict)
            or frozen.get("checksum") != seal(frozen)
            or not frozen.get("rule")
            or cutoff <= frozen["cutoff"]
        ):
            raise ValueError(
                "Paper replay needs a frozen rule and later completed sessions"
            )
        if (
            code != frozen["code"]
            or fingerprint(bars, index, mapping, frozen["cutoff"]) != frozen["data"]
        ):
            raise ValueError(
                "Frozen code or input history changed. Reconcile before paper evaluation."
            )
    inputs = fingerprint(bars, index, mapping, cutoff)
    if alternate is not None and alternate[0].equals(bars):
        raise ValueError("Independent history duplicates the primary feed")
    observed = bars[bars.date.isin(index.index)]
    if not (observed.date == index.index[-1]).any():
        raise ValueError("No stock observations at this close")
    features = signals(observed, index, mapping).merge(
        observed, on=["ticker", "date"], validate="1:1"
    )
    output.mkdir(mode=0o700, parents=True)
    study = evaluate(features, index, alternate, mapping, output, frozen)
    lock = frozen or {
        "cutoff": cutoff,
        "code": code,
        "data": inputs,
        "rule": study["rule"],
        "adjusted_lower": study["adjusted_lower"],
        "historical_checks": {
            k: v for k, v in study["checks"].items() if "prospective" not in k
        },
    }
    lock["checksum"] = seal(lock)
    (output / "lock.json").write_text(json.dumps(lock, indent=2))
    study.update(
        cutoff=cutoff,
        input_hash=inputs,
        tickers=len(mapping),
        excluded_dates=int((~bars.date.isin(index.index)).sum()),
        paper=bool(paper),
    )
    (output / "study.json").write_text(json.dumps(study, indent=2, allow_nan=False))
    return render(study, observed, output)
