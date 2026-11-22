#!/usr/bin/env python3
"""Bulk download ~5 years (1200 daily bars) of DSE OHLCV history via tvDatafeed."""
import json
import os
import sys
import time
import pandas as pd

# Add dse-data venv site-packages or run directly with dse-data's .venv/bin/python
from tvDatafeed import TvDatafeed, Interval

import argparse as _argparse, os as _os
_ap = _argparse.ArgumentParser(add_help=True)
_ap.add_argument("--workdir", default=_os.environ.get("WORKDIR", _os.getcwd()), help="Research working directory")
_ap.add_argument("--art-dir", default="", help="Optional artifact directory for chart copies")
_ap.add_argument("--session", default="dse", help="agent-browser session name")
_args, _ = _ap.parse_known_args()
_WORKDIR = _os.path.abspath(_args.workdir)
_ART_DIR = _os.path.abspath(_args.art_dir) if _args.art_dir else ""
_SESSION = _args.session

DATA_DIR = _os.path.join(_WORKDIR, "data")
HIST_DIR = os.path.join(DATA_DIR, "history")
os.makedirs(HIST_DIR, exist_ok=True)

snap = json.load(open(os.path.join(DATA_DIR, "snapshot_full.json")))
df = pd.DataFrame(snap["stocks"])
df["turnover_cr"] = (df["close"].fillna(0) * df["average_volume_10d_calc"].fillna(0)) / 1e7
df["mcap_cr"] = df["market_cap_basic"].fillna(0) / 1e7

# Investable + comprehensive research universe:
# turnover >= 0.15 Cr OR mcap >= 250 Cr OR dividend yield >= 4%
mask = (
    (df["turnover_cr"] >= 0.15)
    | (df["mcap_cr"] >= 250.0)
    | (df["dividends_yield_current"].fillna(0) >= 4.0)
)
tickers = ["DSEX", "DSES"] + sorted(df.loc[mask, "ticker"].dropna().unique().tolist())
print(f"Target universe: {len(tickers)} symbols (incl. DSEX, DSES)", flush=True)

tv = TvDatafeed()

ok = 0
skipped = 0
failed = []

for idx, sym in enumerate(tickers, 1):
    out_csv = os.path.join(HIST_DIR, f"{sym}.csv")
    if os.path.exists(out_csv) and os.path.getsize(out_csv) > 200:
        skipped += 1
        continue
    hist = None
    for attempt in range(3):
        try:
            hist = tv.get_hist(symbol=sym, exchange="DSEBD", interval=Interval.in_daily, n_bars=1200)
            if hist is not None and len(hist) > 0:
                break
        except Exception as e:
            if attempt == 2:
                print(f"[{idx}/{len(tickers)}] FAIL {sym}: {e}", flush=True)
            time.sleep(0.8 * (attempt + 1))
            try:
                tv = TvDatafeed()
            except Exception:
                pass
    if hist is not None and len(hist) > 0:
        hist = hist.reset_index()
        hist.to_csv(out_csv, index=False)
        ok += 1
        if idx % 25 == 0 or idx <= 5:
            print(f"[{idx}/{len(tickers)}] OK {sym}: {len(hist)} bars ({hist['datetime'].iloc[0]} -> {hist['datetime'].iloc[-1]})", flush=True)
    else:
        failed.append(sym)
    time.sleep(0.18)

print(f"\nDONE: ok={ok}, skipped={skipped}, failed={len(failed)}", flush=True)
if failed:
    print("Failed:", failed[:30], flush=True)
    open(os.path.join(DATA_DIR, "failed_history.json"), "w").write(json.dumps(failed, indent=2))
