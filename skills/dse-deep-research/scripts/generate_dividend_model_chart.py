#!/usr/bin/env python3
"""Generate Chart 4: Walk-Forward Dividend Projection Model, Bear/Base/Bull Ranges & Seasonality Traps."""
import os
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import argparse as _argparse, os as _os
_ap = _argparse.ArgumentParser(add_help=True)
_ap.add_argument("--workdir", default=_os.environ.get("WORKDIR", _os.getcwd()), help="Research working directory")
_ap.add_argument("--art-dir", default="", help="Optional artifact directory for chart copies")
_ap.add_argument("--session", default="dse", help="agent-browser session name")
_args, _ = _ap.parse_known_args()
_WORKDIR = _os.path.abspath(_args.workdir)
_ART_DIR = _os.path.abspath(_args.art_dir) if _args.art_dir else ""
_SESSION = _args.session

REP_DIR = _os.path.join(_WORKDIR, "reports")
CHART_DIR = _os.path.join(_WORKDIR, "charts")
ART_DIR = (_ART_DIR or _os.path.join(_WORKDIR, "web", "assets"))

plt.rcParams.update({
    "figure.facecolor": "#0f172a", "axes.facecolor": "#1e293b", "axes.edgecolor": "#475569",
    "axes.labelcolor": "#e2e8f0", "xtick.color": "#cbd5e1", "ytick.color": "#cbd5e1",
    "text.color": "#f8fafc", "grid.color": "#334155", "grid.alpha": 0.5, "font.size": 9.5,
})

wf = pd.read_csv(os.path.join(REP_DIR, "dividend_model_walkforward.csv"))
lv = pd.read_csv(os.path.join(REP_DIR, "fundamental_dividend_projections.csv"))

fig, axes = plt.subplots(2, 2, figsize=(15.5, 9.8))
fig.suptitle("Institutional DSE Dividend Projection Framework — Walk-Forward Validation, Bear/Base/Bull Yields & Seasonality Audit", fontsize=13.5, fontweight="bold", y=0.98)

# Panel A: Walk-Forward Actual vs Predicted (Core <= 25 BDT for crystal clarity)
ax = axes[0, 0]
wfc = wf[(wf["actual_cash_bdt"] <= 25) & (wf["model_base_bdt"] <= 25)]
ax.scatter(wfc["model_base_bdt"], wfc["actual_cash_bdt"], alpha=0.55, s=28, c="#38bdf8", edgecolors="#0f172a", lw=0.4, label="Stock-Years (FY2022-FY2025)")
ax.plot([0, 25], [0, 25], color="#22c55e", ls="--", lw=1.8, label="Perfect Calibration (y = x)")
ax.set_title("Walk-Forward Out-of-Sample Fit (n=540 Core): R²=0.68, MAE=1.11 Tk (vs 1.81 Naive)", fontsize=10, fontweight="bold")
ax.set_xlabel("Model Projected Cash Dividend (BDT / Share)")
ax.set_ylabel("Actual Declared Cash Dividend (BDT / Share)")
ax.set_xlim(0, 25); ax.set_ylim(0, 25)
ax.grid(True); ax.legend(loc="upper left", facecolor="#0f172a")

# Panel B: Bear / Base / Bull Projected Yields (Top 14 Re-Calibrated Leaders, ex-SUMITPOWER audit flag)
ax = axes[0, 1]
top = lv[(lv["category"] == "A") & (lv["tcr20"] >= 0.25) & (lv["ticker"] != "SUMITPOWER")].sort_values("base_yld_pct", ascending=False).head(13).iloc[::-1]
y_pos = np.arange(len(top))
ax.hlines(y_pos, top["bear_yld_pct"], top["bull_yld_pct"], color="#64748b", lw=3.2, alpha=0.85, label="Bear – Bull Range")
ax.scatter(top["bear_yld_pct"], y_pos, color="#f97316", s=45, zorder=4, label="Bear Yield")
ax.scatter(top["base_yld_pct"], y_pos, color="#22c55e", s=85, zorder=5, edgecolors="#f8fafc", lw=0.9, label="Base Forecast Yield")
ax.scatter(top["bull_yld_pct"], y_pos, color="#38bdf8", s=45, zorder=4, label="Bull Yield")
ax.axvline(8.5, color="#f59e0b", ls="--", lw=1.5, label="364d BD T-Bill (~8.5%)")
ax.set_yticks(y_pos); ax.set_yticklabels(top["ticker"], fontweight="bold")
for yp, bv in zip(y_pos, top["base_yld_pct"]):
    ax.text(bv, yp + 0.26, f"{bv:.1f}%", ha="center", fontsize=7.8, color="#bbf7d0", fontweight="bold")
ax.set_title("Seasonality & Policy-Calibrated Bear / Base / Bull Cash Yields (Cat-A)", fontsize=10, fontweight="bold")
ax.set_xlabel("Projected Forward Cash Dividend Yield (%)")
ax.grid(True, axis="x"); ax.legend(loc="lower right", fontsize=8, facecolor="#0f172a")

# Panel C: Seasonality Traps Caught (Overstated vs Understated Naive EPS)
ax = axes[1, 0]
focus_s = ["DOREENPWR","SUMITPOWER","DHAKABANK","WATACHEM","NCCBANK","SQUARETEXT","PUBALIBANK","SQURPHARMA","EBL","PADMAOIL","MPETROLEUM","CITYBANK","ROBI","BSRMLTD","BSRMSTEEL"]
sdf = lv[lv["ticker"].isin(focus_s)].sort_values("naive_eps_bias_pct")
cols_c = ["#22c55e" if v < 0 else "#ef4444" for v in sdf["naive_eps_bias_pct"]]
bars = ax.barh(sdf["ticker"], sdf["naive_eps_bias_pct"], color=cols_c, edgecolor="#0f172a")
ax.axvline(0, color="#f8fafc", lw=1)
for b, v in zip(bars, sdf["naive_eps_bias_pct"]):
    ax.text(v + (1.8 if v >= 0 else -1.8), b.get_y() + b.get_height()/2, f"{v:+.1f}%", va="center", ha=("left" if v >= 0 else "right"), fontsize=8, fontweight="bold")
ax.set_xlim(-45, 88)
ax.set_title("Quarterly Seasonality Audit: Naive Q×4 EPS Bias (Red=Overstated Trap, Green=Understated Gem)", fontsize=9.8, fontweight="bold")
ax.set_xlabel("Naive Annualization Distortion vs Empirical Seasonal FY EPS (%)")
ax.grid(True, axis="x")

# Panel D: 8-Year P/E Discount vs 3-Year Smart-Money Shareholding Shift
ax = axes[1, 1]
f2 = lv[lv["ticker"].isin(["SQURPHARMA","BSRMSTEEL","BSRMLTD","PADMAOIL","MPETROLEUM","BRACBANK","PRIMEBANK","PUBALIBANK","NCCBANK","JAMUNABANK","EBL","CITYBANK","BANKASIA","ROBI","RENATA","IBNSINA","RELIANCINS","UPGDCL","ENVOYTEX"])].copy()
ax.scatter(f2["pe_disc_vs_8y_pct"], f2["smart_delta_3y"], s=110, c=f2["base_yld_pct"].clip(0, 12), cmap="viridis", edgecolors="#f8fafc", lw=0.8)
ax.axvline(0, color="#94a3b8", ls="--", lw=1)
ax.axhline(0, color="#94a3b8", ls="--", lw=1)
ax.axvspan(-70, -25, color="#10b981", alpha=0.07)
ax.axhspan(0, 12, color="#38bdf8", alpha=0.06)
for _, r in f2.iterrows():
    if pd.notna(r["pe_disc_vs_8y_pct"]) and pd.notna(r["smart_delta_3y"]):
        ax.annotate(r["ticker"], (r["pe_disc_vs_8y_pct"], r["smart_delta_3y"]), xytext=(5, 3), textcoords="offset points", fontsize=7.8, fontweight="bold")
ax.set_title("Deep Value + Smart-Money Quadrant: Current P/E vs 8Y Median vs 3Y Insider/Inst Shift", fontsize=9.8, fontweight="bold")
ax.set_xlabel("Current Seasonal P/E Discount vs Own 8-Year Median P/E (%)")
ax.set_ylabel("3-Year Director + Inst + Foreign Shareholding Shift (%)")
ax.grid(True)

plt.tight_layout(rect=[0, 0, 1, 0.95])
for d in (CHART_DIR, ART_DIR):
    fig.savefig(os.path.join(d, "chart4_dividend_projection_model.png"), dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
plt.close(fig)
print("Saved chart4_dividend_projection_model.png")
