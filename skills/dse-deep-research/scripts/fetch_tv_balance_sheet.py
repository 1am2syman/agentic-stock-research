#!/usr/bin/env python3
"""
Fetch 27-column balance-sheet, debt, cash, EBITDA, FCF, ROIC, and margin data for all DSE stocks
via TradingView's public Bangladesh scanner endpoint, and build reports/master_solvency_table.csv
when fundamental_dividend_projections.csv / master_quant_table.csv are present.
"""
import argparse
import os
import sys
import numpy as np
import pandas as pd
import requests

SCAN_URL = "https://scanner.tradingview.com/bangladesh/scan"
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

    payload = {
        "filter": [{"left": "exchange", "operation": "equal", "right": "DSEBD"}],
        "options": {"lang": "en"},
        "symbols": {"query": {"types": []}},
        "columns": COLUMNS,
        "sort": {"sortBy": "market_cap_basic", "sortOrder": "desc"},
        "range": [0, 500],
    }
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/128.0 Safari/537.36",
    }
    resp = requests.post(SCAN_URL, json=payload, headers=headers, timeout=25)
    resp.raise_for_status()
    rows = []
    for item in resp.json().get("data", []):
        sym = item["s"].split(":")[-1]
        vals = item["d"]
        row = dict(zip(COLUMNS, vals))
        row["ticker"] = sym
        rows.append(row)

    tv = pd.DataFrame(rows)
    out_csv = os.path.join(data_dir, "tv_balance_sheet.csv")
    tv.to_csv(out_csv, index=False)
    print(f"Saved {len(tv)} DSE stocks with 27 balance-sheet fields -> {out_csv}", flush=True)

    # Merge into master_solvency_table.csv if upstream tables already exist
    lv_path = os.path.join(rep_dir, "fundamental_dividend_projections.csv")
    mq_path = os.path.join(data_dir, "master_quant_table.csv")
    if os.path.exists(lv_path):
        lv = pd.read_csv(lv_path)
        m = lv.merge(tv, on="ticker", how="left")
        if os.path.exists(mq_path):
            mq = pd.read_csv(mq_path)
            extra = [c for c in ["ticker", "paid_up_cr", "mcap_cr", "dd_from_3y_hi", "r3m", "rs3m", "rsi14_c", "latest_cum_eps_yoy", "eps_yoy_pct", "pb_mq"] if c in mq.columns]
            if len(extra) > 1:
                m = m.merge(mq[extra], on="ticker", how="left", suffixes=("", "_mq"))
        for col in ["total_debt", "net_debt", "cash_n_short_term_invest_fq", "ebitda_ttm", "free_cash_flow_ttm", "market_cap_basic"]:
            if col in m.columns:
                m[f"{col}_cr"] = pd.to_numeric(m[col], errors="coerce") / 1e7
        m["ev_cr"] = m["market_cap_basic_cr"] + m["net_debt_cr"]
        m["ev_ebitda"] = np.where(m["ebitda_ttm_cr"] > 0, m["ev_cr"] / m["ebitda_ttm_cr"], np.nan)
        m["fcf_yld_pct"] = np.where(m["market_cap_basic_cr"] > 0, m["free_cash_flow_ttm_cr"] / m["market_cap_basic_cr"] * 100.0, np.nan)
        m["net_debt_ebitda"] = np.where(m["ebitda_ttm_cr"] > 0, m["net_debt_cr"] / m["ebitda_ttm_cr"], np.nan)
        solv_out = os.path.join(rep_dir, "master_solvency_table.csv")
        m.to_csv(solv_out, index=False)
        print(f"Merged master solvency table ({len(m)} rows x {len(m.columns)} cols) -> {solv_out}", flush=True)
    return tv


def main():
    ap = argparse.ArgumentParser(description="Fetch 27-column TradingView balance-sheet solvency data for DSE.")
    ap.add_argument("--workdir", default=os.environ.get("WORKDIR", os.getcwd()), help="Research working directory")
    args = ap.parse_args()
    fetch_tv_balance_sheet(args.workdir)


if __name__ == "__main__":
    main()
