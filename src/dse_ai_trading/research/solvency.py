"""Join the current projection and balance sheet only after both are built."""

import os
from pathlib import Path
import numpy as np
import pandas as pd


def build_solvency(workdir: Path) -> pd.DataFrame:
    data_dir = workdir / "data"
    rep_dir = workdir / "reports"
    tv = pd.read_csv(data_dir / "tv_balance_sheet.csv")
    lv_path = os.path.join(rep_dir, "fundamental_dividend_projections.csv")
    mq_path = os.path.join(data_dir, "master_quant_table.csv")
    lv = pd.read_csv(lv_path)
    m = lv.merge(tv, on="ticker", how="left", validate="one_to_one")
    if os.path.exists(mq_path):
        mq = pd.read_csv(mq_path)
        extra = [
            c
            for c in [
                "ticker",
                "paid_up_cr",
                "mcap_cr",
                "dd_from_3y_hi",
                "r3m",
                "rs3m",
                "rsi14_c",
                "latest_cum_eps_yoy",
                "eps_yoy_pct",
                "pb_mq",
            ]
            if c in mq.columns
        ]
        if len(extra) > 1:
            m = m.merge(mq[extra], on="ticker", how="left", validate="one_to_one", suffixes=("", "_mq"))
    for col in [
        "total_debt",
        "net_debt",
        "cash_n_short_term_invest_fq",
        "ebitda_ttm",
        "free_cash_flow_ttm",
        "market_cap_basic",
    ]:
        if col in m.columns:
            m[f"{col}_cr"] = np.divide(pd.to_numeric(m[col], errors="coerce"), 1e7)
    m["ev_cr"] = m["market_cap_basic_cr"] + m["net_debt_cr"]
    m["ev_ebitda"] = np.where(m["ebitda_ttm_cr"] > 0, m["ev_cr"] / m["ebitda_ttm_cr"], np.nan)
    m["fcf_yld_pct"] = np.where(
        m["market_cap_basic_cr"] > 0, m["free_cash_flow_ttm_cr"] / m["market_cap_basic_cr"] * 100.0, np.nan
    )
    m["net_debt_ebitda"] = np.where(m["ebitda_ttm_cr"] > 0, m["net_debt_cr"] / m["ebitda_ttm_cr"], np.nan)
    solv_out = os.path.join(rep_dir, "master_solvency_table.csv")
    m.to_csv(solv_out, index=False)
    print(f"Merged master solvency table ({len(m)} rows x {len(m.columns)} cols) -> {solv_out}", flush=True)
    return m
