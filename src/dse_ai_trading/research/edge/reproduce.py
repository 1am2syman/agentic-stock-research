"""Offline replay of the December 2026 study into a new private directory."""

import filecmp
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pandas as pd

from .engine import run
from .phase3 import inputs

# Inputs captured outside the simulations. No collector or ledger writer runs here.
INPUTS = (
    "paired.json",
    "ost",
    "archive",
    "phase3/minutes",
    "phase4/minutes",
    "phase3/bars-2026-12-28",
    "phase3/paper/2026-12-28.json",
    "phase10/special",
    "phase11/bars",
)
STEPS = {
    2: [
        "accumulation --primary ost --second archive --sectors paired.json --lock-a final/lock.json --lock-b reverse/lock.json --output accumulation"
    ],
    3: ["phase3 . phase3/results", "phase3_report phase3/results phase3/minutes"],
    4: ["phase4_run . phase4/results", "phase4_run . phase4/results --minutes"],
    5: ["phase5 . phase5/results", "phase5_run phase5/results"],
    6: ["phase6 .", "phase6_features ."],
    7: ["phase7_signals .", "phase7 ."],
    8: ["phase8 .", "phase8_forward ."],
    9: ["phase9 .", "phase9_cash .", "archive.phase9_study phase9"],
    10: ["phase10_prepare .", "phase10 .", "phase10_execution ."],
    11: [
        "phase11 .",
        "phase11_exit .",
        "archive.phase11_controls phase11",
        "archive.phase11_windows phase11",
        "archive.phase11_watch phase11",
        "archive.phase11_fixed phase11",
    ],
    12: [
        "phase12 .",
        "phase12_rallies .",
        "phase12_entry .",
        "archive.phase12_isolate phase12",
        "archive.phase12_extra phase12",
        "archive.phase12_follow phase12",
    ],
    13: ["archive.phase13_diagnose phase13", "archive.phase13_audit phase13"],
}


def verify(source: Path, output: Path, last_only=False):
    """Check representative historical outputs against the retained original study."""
    if source.resolve() == output.resolve():
        raise ValueError("Select a separate replay directory")
    checked = []

    def compare(name, original=None):
        ref = source / (original or name)
        actual = output / name
        if actual.samefile(ref) or not filecmp.cmp(ref, actual, shallow=False):
            raise ValueError(f"Replay mismatch for {name}")
        checked.append(name)

    if not last_only:
        for name in (
            "final/lock.json",
            "reverse/lock.json",
            "phase3/results/plan.json",
            "phase10/verified/summary.csv",
            "phase10/verified/execution.csv",
            "phase11/signals.csv",
            "phase11/results.csv",
            "phase12/results.csv",
            "phase12/isolated.csv",
            "phase12/windows.csv",
        ):
            compare(name)
        compare("accumulation/comparison.csv", "accumulation/results/comparison.csv")
        for feed in ("primary", "second"):
            # The published Phase 4 table joined two batches. The older results
            # directory contains a superseded trial with different eligibility.
            key = ["case", "arm"]
            name = f"phase4/results/{feed}/summary.csv"
            original = pd.concat(
                [
                    pd.read_csv(source / "phase4" / batch / feed / "summary.csv")
                    for batch in ("study", "additional")
                ]
            )
            current = pd.read_csv(output / name)
            if (
                not original.set_index(key)
                .sort_index()
                .equals(current.set_index(key).sort_index())
            ):
                raise ValueError(f"Replay mismatch for {name}")
            checked.append(name)
            compare(f"phase3/results/{feed}/comparison.csv")
            compare(f"phase5/results/{feed}/summary.csv")
            for n in (6, 7, 8):
                compare(f"phase{n}/{feed}/summary.csv")
            compare(f"phase9/{feed}/robust.csv")
            compare(f"phase9/{feed}/cash.csv")
    for table in ("results", "paths", "trades", "paired", "stops"):
        compare(f"phase13/{table}.csv")
    return {"matched": checked, "count": len(checked)}


def reproduce(source: Path, output: Path, last_only=False):
    source, output = source.resolve(), output.resolve()
    if output.is_relative_to(source) or output.exists():
        raise ValueError("Choose a new directory outside the input tree")
    if not __debug__ or os.environ.get("PYTHONOPTIMIZE"):
        raise ValueError("Replay requires enabled assertions")
    _, _, day = inputs(source)
    if day != "2026-12-27":
        raise ValueError("Expected the frozen December 2026 study")
    output.mkdir(parents=True, mode=0o700)
    data = (
        (
            "paired.json",
            "phase10/verified",
            "phase12/results.csv",
            "phase12/isolated.csv",
        )
        if last_only
        else INPUTS
    )
    for name in data:
        src, dest = source / name, output / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dest, ignore=shutil.ignore_patterns("*.py", "*.pyc"))
        else:
            shutil.copyfile(src, dest)
    for n in range(3, 14):
        target = output / f"phase{n}"
        target.mkdir(exist_ok=True)
        shutil.copyfile(source / target.name / "protocol.txt", target / "protocol.txt")
    if not last_only:
        for feed, check, name in [
            ("ost", "archive", "final"),
            ("archive", "ost", "reverse"),
        ]:
            print("Discovery", name, flush=True)
            run(
                output / feed,
                output / "paired.json",
                output / name,
                day,
                output / check,
            )
    for phase, commands in STEPS.items():
        if last_only and phase != 13:
            continue
        for command in commands:
            print("Replay", phase, command, flush=True)
            module, *args = command.split()
            subprocess.run(
                [sys.executable, "-P", "-m", f"{__package__}.{module}", *args],
                cwd=output,
                check=True,
                env={**os.environ, "OPENBLAS_NUM_THREADS": "1"},
            )
    (output / "complete.json").write_text(
        json.dumps({"cutoff": day, "phases": [13] if last_only else list(range(1, 14))})
    )
