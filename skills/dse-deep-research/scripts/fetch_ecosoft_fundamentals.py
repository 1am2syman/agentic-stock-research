#!/usr/bin/env python3
"""Fetch EcoSoftBD CompanyData + historical Record Date timescale_marks via the headed agent-browser session."""
import json
import os
import subprocess
from datetime import datetime
from pathlib import Path
from dse_ai_trading.storage.memory import BST, normalize_ticker, _atomic_write_text
from dse_ai_trading.research.inputs import read_object, snapshot_date
import time
import pandas as pd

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
COMP_DIR = os.path.join(DATA_DIR, "ecosoft_company")
MARK_DIR = os.path.join(DATA_DIR, "ecosoft_marks")
try:
    os.makedirs(COMP_DIR, exist_ok=True)
    os.makedirs(MARK_DIR, exist_ok=True)
    snapshot_date(Path(_WORKDIR), datetime.now(BST).date().isoformat())
    stocks = read_object(Path(DATA_DIR) / 'ecosoft_stocks.json')['data']
except (OSError, KeyError, ValueError) as exc:
    raise SystemExit(f'Invalid market inputs: {exc}') from exc
df = pd.DataFrame(stocks)

# All Main-board stocks (excluding Mutual Funds only? No, keep all Main-board A/B/N + active Z so we have full coverage!)
main_df = df[df["BoardText"] == "Main"].copy()
# Prioritize A, B, N and non-zero value Z stocks
tickers = sorted(main_df["TradingCode"].dropna().unique().tolist())
print(f"Total Main-board tickers to enrich from EcoSoftBD: {len(tickers)}", flush=True)

todo = [normalize_ticker(t) for t in tickers]
failed = set(todo)
print(f"Remaining to fetch: {len(todo)}", flush=True)

BATCH = 25
for i in range(0, len(todo), BATCH):
    batch = todo[i:i+BATCH]
    js = f"""(async () => {{
      const syms = {json.dumps(batch)};
      const out = {{}};
      const pool = 5;
      let idx = 0;
      async function worker() {{
        while (idx < syms.length) {{
          const s = syms[idx++];
          try {{
            const [c, m] = await Promise.all([
              fetch('/core/api/v1/Analysis/CompanyData/' + encodeURIComponent(s)).then(r => r.ok ? r.json() : null),
              fetch('/core/api/v1/Ta/timescale_marks?symbol=' + encodeURIComponent(s) + '&from=1546300800&to={int(time.time())}&resolution=D').then(r => r.ok ? r.json() : null)
            ]);
            out[s] = {{c, m}};
          }} catch (e) {{
            out[s] = {{err: String(e)}};
          }}
        }}
      }}
      await Promise.all(Array.from({{length: pool}}, worker));
      return JSON.stringify(out);
    }})()"""
    r = subprocess.run(["agent-browser", "--session", _SESSION, "eval", js], capture_output=True, text=True)
    if r.returncode != 0:
        print(f"Batch {i//BATCH+1} error: {r.stderr[:200]}", flush=True)
        continue
    raw = r.stdout.strip()
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, str):
            parsed = json.loads(parsed)
    except Exception as e:
        print(f"Batch {i//BATCH+1} JSON decode err: {e} | raw[:200]={raw[:200]}", flush=True)
        continue
    ok_c = 0
    for s, payload in parsed.items():
        if s in batch and payload.get('c') and payload.get('m') is not None:
            _atomic_write_text(Path(COMP_DIR) / f'{s}.json', json.dumps(payload['c']))
            _atomic_write_text(Path(MARK_DIR) / f'{s}.json', json.dumps(payload['m']))
            failed.discard(s)
            ok_c += 1
    print(f"Batch {i//BATCH+1}/{(len(todo)+BATCH-1)//BATCH}: saved {ok_c}/{len(batch)} ({batch[0]}..{batch[-1]})", flush=True)
    time.sleep(0.25)

if failed:
    raise SystemExit(f"Missing companies or marks: {sorted(failed)}")
print("EcoSoftBD enrichment complete", flush=True)
