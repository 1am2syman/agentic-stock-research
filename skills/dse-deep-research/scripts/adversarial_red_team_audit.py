#!/usr/bin/env python3
"""Inspect the audited candidates, statistical evidence and weights of a completed run."""
import argparse
import json
import os
from pathlib import Path

from dse_ai_trading.research.inputs import read_object, snapshot_date
from dse_ai_trading.research.portfolio import risk
from dse_ai_trading.storage.memory import normalize_ticker


def run_audit(workdir: str, tickers: list, portfolio: dict, tbill_yield: float | None = None):
    work = Path(workdir)
    research = read_object(work / 'reports/research.json')
    day = snapshot_date(work, research['as_of'])
    if tbill_yield is not None and tbill_yield != research['tbill_pct']:
        raise ValueError('Rebuild the run with this Treasury bill yield')
    candidates = {c['ticker']:c for c in research['candidates']}
    for sym in tickers or candidates:
        item = candidates.get(sym)
        if item is None:
            print(sym, 'UNVERIFIED — outside reviewed universe')
        else:
            print(sym, item['quality'], *item['reasons'], sep=' | ')
    print(json.dumps(research['backtests'], indent=2))
    if portfolio:
        print(json.dumps(risk(work, day, {normalize_ticker(k):v for k,v in portfolio.items()},
                              {k:c['sector'] for k,c in candidates.items()}), indent=2))
    else:
        print(json.dumps(research['portfolio_risk'], indent=2))


def main():
    ap = argparse.ArgumentParser(description="Run full Adversarial Red-Team Audit on DSE proposals & Model Portfolio.")
    ap.add_argument("--workdir", default=os.environ.get("WORKDIR", os.getcwd()), help="Research working directory")
    ap.add_argument("--tickers", default="", help="Comma-separated list of candidate tickers to audit")
    ap.add_argument("--portfolio", default="", help="Comma-separated TICKER:WEIGHT pairs (e.g. SQURPHARMA:14,EBL:10)")
    ap.add_argument("--tbill-yield", type=float, default=None, help="Current 1-year BD Treasury bill yield hurdle (%)")
    args = ap.parse_args()

    tickers = [x.strip().upper() for x in args.tickers.split(",") if x.strip()]
    portfolio = {}
    if args.portfolio:
        for part in args.portfolio.split(","):
            if ":" in part:
                k, v = part.split(":", 1)
                portfolio[k.strip().upper()] = float(v.strip())
    run_audit(args.workdir, tickers, portfolio, args.tbill_yield)


if __name__ == "__main__":
    main()
