#!/usr/bin/env python3
"""
Fetch 27-column balance-sheet, debt, cash, EBITDA, FCF, ROIC, and margin data for all DSE stocks
via TradingView's public Bangladesh scanner endpoint, for the separate solvency stage.
"""
import argparse
import os
import pandas as pd
from datetime import datetime
from dse_ai_trading.adapters.tradingview import scan_rows
from dse_ai_trading.storage.memory import BST, normalize_ticker

COLUMNS = [
    "name", "close", "market_cap_basic",
    "total_debt", "total_debt_fq", "long_term_debt_fq", "short_term_debt_fq",
    "debt_to_equity", "debt_to_equity_fq", "net_debt", "cash_n_short_term_invest_fq",
    "total_assets_fq", "total_liabilities_fq", "total_current_assets_fq", "total_current_liabilities_fq",
    "current_ratio", "quick_ratio",
    "ebitda_ttm", "free_cash_flow_ttm", "cash_f_operating_activities_ttm",
    "return_on_invested_capital", "return_on_equity",
    "gross_margin", "operating_margin", "net_margin", "pretax_margin",
    "interest_coverage_ttm",
]


def fetch_tv_balance_sheet(workdir: str) -> pd.DataFrame:
    data_dir = os.path.join(workdir, "data")
    rep_dir = os.path.join(workdir, "reports")
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(rep_dir, exist_ok=True)

    rows = []
    for item in scan_rows(COLUMNS, exchange="DSEBD"):
        sym = normalize_ticker(item["s"].split(":")[-1])
        vals = item["d"]
        row = dict(zip(COLUMNS, vals))
        row["ticker"] = sym
        rows.append(row)

    tv = pd.DataFrame(rows)
    out_csv = os.path.join(data_dir, "tv_balance_sheet.csv")
    if tv.empty or tv.ticker.duplicated().any():
        raise ValueError("Empty or duplicate balance-sheet scan")
    tv["fetched_at"] = datetime.now(BST).isoformat()
    tv.to_csv(out_csv, index=False)
    print(f"Saved {len(tv)} DSE stocks with 27 balance-sheet fields -> {out_csv}", flush=True)

    return tv


def main():
    ap = argparse.ArgumentParser(description="Fetch 27-column TradingView balance-sheet solvency data for DSE.")
    ap.add_argument("--workdir", default=os.environ.get("WORKDIR", os.getcwd()), help="Research working directory")
    args = ap.parse_args()
    fetch_tv_balance_sheet(args.workdir)


if __name__ == "__main__":
    main()
