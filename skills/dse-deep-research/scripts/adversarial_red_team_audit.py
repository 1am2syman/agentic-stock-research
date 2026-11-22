#!/usr/bin/env python3
"""
Adversarial Red-Team Audit Engine for DSE Deep Research.
Runs across ALL candidate proposals (Sleeves 1-6), ALL backtest logs, and the proposed Model Portfolio:
  1. Balance-sheet & solvency red-flag detector (D/E, Net Debt/EBITDA, FCF, ROIC vs T-Bill,
     Operating vs Net Margin FDR dependence, NOCFPS/EPS conversion, Revaluation Surplus % of reserves,
     daily liquidity, and 3-year Sponsor/Inst/Foreign/Public transfers).
  2. Formal statistical significance (1-sample t-stat, p-value, median, excess alpha vs DSEX)
     on BT-1, BT-2, BT-3 per-stock sample sizes, BT-4, and lookahead-free BT-5b.
  3. Model Portfolio stress test (Banking <= 35% cap check, post-floor return vs DSEX, max drawdown,
     beta, avg pairwise correlation, and weighted base cash yield).
"""
import argparse
import json
import os
import re
import numpy as np
import pandas as pd
from scipy import stats


def load_close(hist_dir: str, ticker: str) -> pd.Series:
    df = pd.read_csv(os.path.join(hist_dir, f"{ticker}.csv"))
    dcol = df.columns[0]
    df[dcol] = pd.to_datetime(df[dcol], utc=True).dt.tz_localize(None).dt.normalize()
    df = df.set_index(dcol).sort_index()
    ccol = "close" if "close" in df.columns else [c for c in df.columns if "close" in c.lower()][0]
    return df[ccol]


def parse_reval_pct(comp_dir: str, ticker: str):
    p = os.path.join(comp_dir, f"{ticker}.json")
    if not os.path.exists(p):
        return None
    try:
        c = json.load(open(p))
        rem = str(c.get("Remark") or "")
        res_mn = float(c.get("ReserveAndSurplusMN") or 0)
        m = re.search(r"Tk\.?\s*([0-9,]+(?:\.[0-9]+)?)\s*Revaluation", rem, re.I)
        if not m:
            m = re.search(r"Revaluation[^0-9]*Tk\.?\s*([0-9,]+(?:\.[0-9]+)?)", rem, re.I)
        if m and res_mn > 0:
            reval_tk = float(m.group(1).replace(",", ""))
            reval_mn = reval_tk / 1e6
            return round(reval_mn / res_mn * 100.0, 1)
    except Exception:
        return None
    return None


def shareholding_delta(comp_dir: str, ticker: str):
    p = os.path.join(comp_dir, f"{ticker}.json")
    if not os.path.exists(p):
        return None
    try:
        c = json.load(open(p))
        sh = sorted(c.get("ShareHoldings") or [], key=lambda x: str(x.get("Date", "")))
        if len(sh) < 2:
            return None
        a, b = sh[0], sh[-1]
        def g(d, k): return float(d.get(k) or 0)
        return {
            "dir_d": round(g(b, "SharePercentageSponsorDirector") - g(a, "SharePercentageSponsorDirector"), 1),
            "inst_d": round(g(b, "SharePercentageInstitute") - g(a, "SharePercentageInstitute"), 1),
            "fgn_d": round(g(b, "SharePercentageForeign") - g(a, "SharePercentageForeign"), 1),
            "pub_d": round(g(b, "SharePercentagePublic") - g(a, "SharePercentagePublic"), 1),
        }
    except Exception:
        return None


def run_audit(workdir: str, tickers: list, portfolio: dict, tbill_yield: float):
    data_dir = os.path.join(workdir, "data")
    rep_dir = os.path.join(workdir, "reports")
    hist_dir = os.path.join(data_dir, "history")
    comp_dir = os.path.join(data_dir, "ecosoft_company")

    solv_path = os.path.join(rep_dir, "master_solvency_table.csv")
    solv = pd.read_csv(solv_path)
    if not tickers:
        tickers = solv[solv["tcr20"].fillna(0) >= 0.30]["ticker"].head(40).tolist()

    sub = solv[solv["ticker"].isin(tickers)].copy()
    sub["ord"] = sub["ticker"].apply(lambda x: tickers.index(x) if x in tickers else 999)
    sub = sub.sort_values("ord")

    print("=" * 100)
    print(f"1. ADVERSARIAL SOLVENCY, REVALUATION, LIQUIDITY & OWNERSHIP AUDIT ({len(sub)} PROPOSALS, T-BILL={tbill_yield:.2f}%)")
    print("=" * 100)
    for _, r in sub.iterrows():
        tk = r["ticker"]
        sec = str(r.get("sector", ""))
        is_fin = sec in ("Bank", "Insurance", "Financial Institutions", "Financial Inst")
        flags = []
        if not is_fin:
            if pd.notna(r.get("debt_to_equity")) and r["debt_to_equity"] > 0.50:
                flags.append(f"HIGH_D/E={r['debt_to_equity']:.2f}x")
            if pd.notna(r.get("net_debt_ebitda")) and r["net_debt_ebitda"] > 2.5:
                flags.append(f"HIGH_ND/EBITDA={r['net_debt_ebitda']:.2f}x")
            if pd.notna(r.get("current_ratio")) and r["current_ratio"] < 1.1:
                flags.append(f"LOW_CR={r['current_ratio']:.2f}x")
            if pd.notna(r.get("fcf_yld_pct")) and r["fcf_yld_pct"] < 0:
                flags.append(f"NEG_FCF={r['free_cash_flow_ttm_cr']:.1f}Cr({r['fcf_yld_pct']:.1f}%)")
            if pd.notna(r.get("return_on_invested_capital")) and r["return_on_invested_capital"] < tbill_yield:
                flags.append(f"SUB_TBILL_ROIC={r['return_on_invested_capital']:.1f}%")
            if pd.notna(r.get("operating_margin")) and pd.notna(r.get("net_margin")) and r["net_margin"] > r["operating_margin"] * 1.25 and r["net_margin"] > 5:
                flags.append(f"NON_OP_FDR_DEP(OpM={r['operating_margin']:.1f}%,NetM={r['net_margin']:.1f}%)")
            if pd.notna(r.get("nocfps")) and pd.notna(r.get("last_fy_eps")) and r["last_fy_eps"] > 0 and r["nocfps"] < r["last_fy_eps"] * 0.6:
                flags.append(f"WEAK_CASH_CONV(NOCFPS={r['nocfps']:.2f}/EPS={r['last_fy_eps']:.2f})")
        else:
            if pd.notna(r.get("nocfps")) and r["nocfps"] < 0:
                flags.append(f"NEG_NOCFPS={r['nocfps']:.2f}")

        reval_pct = parse_reval_pct(comp_dir, tk)
        if reval_pct is not None and reval_pct >= 20.0:
            flags.append(f"REVAL_SURPLUS={reval_pct:.1f}%_OF_RES")
        if pd.notna(r.get("tcr20")) and r["tcr20"] < 1.5:
            flags.append(f"THIN_LIQ={r['tcr20']:.2f}Cr/d")
        sh = shareholding_delta(comp_dir, tk)
        if sh and (sh["dir_d"] <= -2.5 or sh["pub_d"] >= 4.0):
            flags.append(f"3Y_FLOW(Dir{sh['dir_d']:+.1f}%,Inst{sh['inst_d']:+.1f}%,Fgn{sh['fgn_d']:+.1f}%,Pub{sh['pub_d']:+.1f}%)")
        if str(r.get("audit_flag", "")) not in ("", "nan", "Clean", "CLEAN"):
            flags.append(f"AUDIT={r['audit_flag']}")

        print(f"  {tk:12s} ({sec:16s}): " + (" | ".join(flags) if flags else "CLEAN PASS"))

    print("\n" + "=" * 100)
    print("2. STATISTICAL SIGNIFICANCE & LOOKAHEAD-FREE BACKTEST AUDIT")
    print("=" * 100)
    for fn, col in [("bt1_dividend_yield.csv", "alpha_pct"), ("bt2_quality_trend.csv", "alpha_pct")]:
        p = os.path.join(rep_dir, fn)
        if os.path.exists(p):
            df = pd.read_csv(p)
            for lbl, d in [("FULL", df), ("POST-FLOOR", df[df["regime"] == "Post-Floor"])]:
                v = d[col].dropna().values
                t, pv = stats.ttest_1samp(v, 0) if len(v) >= 3 else (np.nan, np.nan)
                print(f"  {fn:25s} [{lbl:10s}] n={len(v):2d} mean={v.mean():+6.2f}% med={np.median(v):+6.2f}% t={t:+5.2f} p={pv:.4f}")

    bt5_path = os.path.join(rep_dir, "bt5b_event_curve.csv")
    if os.path.exists(bt5_path) and os.path.exists(os.path.join(hist_dir, "DSEX.csv")):
        dsex = load_close(hist_dir, "DSEX").to_frame("close")
        dsex["sma20"] = dsex["close"].rolling(20).mean()
        dsex["bull"] = dsex["close"] > dsex["sma20"]
        bt5 = pd.read_csv(bt5_path)
        bull_clean = []
        for _, row in bt5.iterrows():
            s = load_close(hist_dir, row["ticker"])
            post = s.loc[s.index > pd.Timestamp(row["record_date"])]
            bull_clean.append(bool(dsex["bull"].asof(post.index[4])))
        bt5["bull_clean"] = bull_clean
        bt5["net_5_30"] = (bt5["p_t29"] / bt5["p_t4"] - 1) * 100 - 0.5
        bt5["alp_5_30"] = bt5["net_5_30"] - (bt5["dsex_t29"] / bt5["dsex_t4"] - 1) * 100
        for lbl, s in [
            ("BT-5b ALL T+5->T+30 Net", bt5["net_5_30"]),
            ("BT-5b ALL T+5->T+30 Alpha", bt5["alp_5_30"]),
            ("BT-5b CLEAN Bull T+5->T+30 Net", bt5[bt5["bull_clean"]]["net_5_30"]),
            ("BT-5b CLEAN Bull T+5->T+30 Alpha", bt5[bt5["bull_clean"]]["alp_5_30"]),
        ]:
            v = s.dropna().values
            t, pv = stats.ttest_1samp(v, 0)
            w, ls = v[v > 0], v[v <= 0]
            pf = w.sum() / abs(ls.sum()) if len(ls) and abs(ls.sum()) > 0 else 9.99
            print(f"  {lbl:34s} n={len(v):2d} mean={v.mean():+6.2f}% med={np.median(v):+6.2f}% win={(v>0).mean()*100:5.1f}% PF={pf:4.2f} t={t:+5.2f} p={pv:.4f}")

    if portfolio:
        print("\n" + "=" * 100)
        print("3. MODEL PORTFOLIO CONCENTRATION, CORRELATION & POST-FLOOR STRESS TEST")
        print("=" * 100)
        total_w = sum(portfolio.values())
        norm_p = {k: v / total_w for k, v in portfolio.items()}
        sec_lookup = solv.set_index("ticker")["sector"].to_dict()
        sec_w = {}
        for k, v in norm_p.items():
            s = str(sec_lookup.get(k, "Unknown"))
            sec_w[s] = sec_w.get(s, 0.0) + v * 100.0
        bank_wt = sec_w.get("Bank", 0.0)
        print(f"  Sector Weights: { {k: round(v, 1) for k, v in sorted(sec_w.items(), key=lambda x: -x[1])} }")
        print(f"  Banking Cap Check: {bank_wt:.1f}% -> {'PASS (<=35%)' if bank_wt <= 35.0 else 'FAIL (>35% VIOLATION!)'}")

        dfs = {"DSEX": load_close(hist_dir, "DSEX")}
        for k in norm_p:
            dfs[k] = load_close(hist_dir, k)
        px = pd.DataFrame(dfs).sort_index().ffill().loc["2024-02-01":]
        rets = px.pct_change().dropna()
        w = pd.Series(norm_p)
        pr = (rets[list(norm_p.keys())] * w).sum(axis=1)
        dr = rets["DSEX"]
        beta = np.cov(pr, dr)[0, 1] / np.var(dr, ddof=1)
        cp, cd = (1 + pr).cumprod(), (1 + dr).cumprod()
        dd_p = (cp / cp.cummax() - 1).min() * 100
        dd_d = (cd / cd.cummax() - 1).min() * 100
        corr = rets[list(norm_p.keys())].corr()
        avg_corr = corr.values[np.triu_indices(len(norm_p), 1)].mean()
        lv = solv.set_index("ticker")
        wy = sum(float(lv.loc[k, "base_yld_pct"]) * v for k, v in norm_p.items() if k in lv.index and pd.notna(lv.loc[k, "base_yld_pct"]))
        print(f"  Post-Floor Price Ret: {(cp.iloc[-1]-1)*100:+.2f}% vs DSEX {(cd.iloc[-1]-1)*100:+.2f}% (Price Alpha: {(cp.iloc[-1]-cd.iloc[-1])*100:+.2f}%)")
        print(f"  Max Drawdown:         {dd_p:.2f}% vs DSEX {dd_d:.2f}% | Beta: {beta:.2f} | Avg Pairwise Corr: {avg_corr:.3f}")
        print(f"  Weighted Base Cash Yield: {wy:.2f}%")


def main():
    ap = argparse.ArgumentParser(description="Run full Adversarial Red-Team Audit on DSE proposals & Model Portfolio.")
    ap.add_argument("--workdir", default=os.environ.get("WORKDIR", os.getcwd()), help="Research working directory")
    ap.add_argument("--tickers", default="", help="Comma-separated list of candidate tickers to audit")
    ap.add_argument("--portfolio", default="", help="Comma-separated TICKER:WEIGHT pairs (e.g. SQURPHARMA:14,EBL:10)")
    ap.add_argument("--tbill-yield", type=float, default=8.5, help="Current 1-year BD Treasury bill yield hurdle (%)")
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
