#!/usr/bin/env python3
"""Generate publication-grade quant research charts for the DSE Deep Research Report."""
import json, os
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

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
REP_DIR = _os.path.join(_WORKDIR, "reports")
CHART_DIR = _os.path.join(_WORKDIR, "charts")
ART_DIR = (_ART_DIR or _os.path.join(_WORKDIR, "web", "assets"))
os.makedirs(CHART_DIR, exist_ok=True)

plt.rcParams.update({
    "figure.facecolor": "#0f172a",
    "axes.facecolor": "#1e293b",
    "axes.edgecolor": "#475569",
    "axes.labelcolor": "#e2e8f0",
    "xtick.color": "#cbd5e1",
    "ytick.color": "#cbd5e1",
    "text.color": "#f8fafc",
    "grid.color": "#334155",
    "grid.alpha": 0.5,
    "font.size": 10,
})

def save_both(fig, name):
    p1 = os.path.join(CHART_DIR, name)
    p2 = os.path.join(ART_DIR, name)
    fig.savefig(p1, dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
    fig.savefig(p2, dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    print(f"Saved {name} -> {p1} & artifact dir")

# ==============================================================================
# CHART 1: QUANTITATIVE BACKTEST TEAR-SHEET (4-PANEL)
# ==============================================================================
bt1 = pd.read_csv(os.path.join(REP_DIR, "bt1_dividend_yield.csv"))
bt2 = pd.read_csv(os.path.join(REP_DIR, "bt2_quality_trend.csv"))
bt5_ref = json.load(open(os.path.join(REP_DIR, "backtest_refined.json")))

fig, axes = plt.subplots(2, 2, figsize=(15, 9.5))
fig.suptitle("Dhaka Stock Exchange (DSE) — 5-Year Quantitative Theory Backtests (Net of 0.50% RT Cost)", fontsize=14, fontweight="bold", y=0.98)

# Panel A: BT-1 Dividend Yield Equity Curve vs DSEX
ax = axes[0, 0]
eq1_p = [100.0]
eq1_b = [100.0]
lbl1 = [bt1["start"].iloc[0][:7]]
for _, r in bt1.iterrows():
    eq1_p.append(eq1_p[-1] * (1 + r["port_total_ret_pct"]/100))
    eq1_b.append(eq1_b[-1] * (1 + r["dsex_ret_pct"]/100))
    lbl1.append(r["end"][:7])
ax.plot(lbl1, eq1_p, marker="o", lw=2.5, color="#10b981", label=f"Covered Div Yield (Cat-A): {eq1_p[-1]-100:+.1f}%")
ax.plot(lbl1, eq1_b, marker="s", lw=2, ls="--", color="#94a3b8", label=f"DSEX Benchmark: {eq1_b[-1]-100:+.1f}%")
ax.axhline(100, color="#64748b", lw=0.8, ls=":")
ax.set_title("BT-1: Covered Dividend Yield Factor (+76.3% Cum Alpha, 87.5% Beat Rate)", fontsize=10.5, fontweight="bold")
ax.set_ylabel("Growth of Tk 100")
ax.tick_params(axis="x", rotation=35)
ax.grid(True); ax.legend(loc="upper left", frameon=True, facecolor="#0f172a")

# Panel B: BT-2 Quality + Trend Equity Curve vs DSEX
ax = axes[0, 1]
eq2_p = [100.0]; eq2_b = [100.0]; lbl2 = [bt2["start"].iloc[0][:7]]
for _, r in bt2.iterrows():
    eq2_p.append(eq2_p[-1] * (1 + r["port_total_ret_pct"]/100))
    eq2_b.append(eq2_b[-1] * (1 + r["dsex_ret_pct"]/100))
    lbl2.append(r["end"][:7])
ax.plot(range(len(lbl2)), eq2_p, marker="o", lw=2.5, color="#38bdf8", label=f"GARP + Trend (Cat-A): {eq2_p[-1]-100:+.1f}%")
ax.plot(range(len(lbl2)), eq2_b, marker="s", lw=2, ls="--", color="#94a3b8", label=f"DSEX Benchmark: {eq2_b[-1]-100:+.1f}%")
ax.axhline(100, color="#64748b", lw=0.8, ls=":")
ax.set_xticks(range(0, len(lbl2), 2))
ax.set_xticklabels([lbl2[i] for i in range(0, len(lbl2), 2)], rotation=35)
ax.set_title("BT-2: Fundamental Quality + Trend Momentum (+56.6% Cum Alpha)", fontsize=10.5, fontweight="bold")
ax.set_ylabel("Growth of Tk 100")
ax.grid(True); ax.legend(loc="upper left", frameon=True, facecolor="#0f172a")

# Panel C: BT-5b Post-Dividend Event-Time Parity Curve (T+1 -> T+45)
ax = axes[1, 0]
pc = bt5_ref["bt5b_post_div"]["parity_curve"]
days = [int(k.replace("T+", "")) for k in pc.keys()]
vals = list(pc.values())
ax.plot(days, vals, marker="o", lw=2.8, color="#f59e0b", label="Mean Price vs Ex-Div Parity (P_cum - CashDiv)")
ax.axvspan(3, 7, color="#10b981", alpha=0.18, label="Optimal Washout Entry Window (T+3 to T+7)")
ax.axhline(0, color="#ef4444", lw=1, ls="--", alpha=0.7)
for x, y in zip(days, vals):
    ax.annotate(f"{y:+.2f}%", (x, y), textcoords="offset points", xytext=(0, 8), ha="center", fontsize=8.5, color="#fef08a")
ax.set_title("BT-5b: Post-Dividend Swing Event Curve (n=98 Cat-A Pure Cash >=4%, PF 3.17 in Bull)", fontsize=10.5, fontweight="bold")
ax.set_xlabel("Trading Days Post-Record Date (T+1 = Ex-Date Resumption)")
ax.set_ylabel("% Above / Below Ex-Div Parity")
ax.grid(True); ax.legend(loc="upper left", frameon=True, facecolor="#0f172a")

# Panel D: Strategy Profit Factor Comparison (Naive vs Quant-Filtered Post-Floor)
ax = axes[1, 1]
strats = [
    "Naive Range\n(All Stocks)", "Regime Range\n(Cat-A Bull)", "Naive Breakout\n(Chasing)",
    "Anti-Chase BO\n(<=6.5% Day1)", "Pullback-Retest\nBreakout (B4)",
    "Post-Div T+1->20\n(Too Early)", "Post-Div T+5->30\n(All Regimes)", "Post-Div T+5->30\n(DSEX>SMA20)"
]
pfs = [0.46, 0.98, 1.03, 1.20, 1.35, 1.11, 2.35, 3.17]
colors = ["#ef4444", "#f97316", "#94a3b8", "#38bdf8", "#0ea5e9", "#94a3b8", "#10b981", "#22c55e"]
bars = ax.barh(strats, pfs, color=colors, edgecolor="#0f172a")
ax.axvline(1.0, color="#f8fafc", lw=1.2, ls="--", alpha=0.8)
for b, v in zip(bars, pfs):
    ax.text(v + 0.05, b.get_y() + b.get_height()/2, f"PF {v:.2f}", va="center", fontsize=9, fontweight="bold")
ax.set_xlim(0, 3.7)
ax.set_title("Post-Floor (2024-2026) Strategy Profit Factor — Naive vs Refined Rules", fontsize=10.5, fontweight="bold")
ax.set_xlabel("Profit Factor (Gross Wins / Gross Losses, Net of 0.50% Cost)")
ax.grid(True, axis="x")

plt.tight_layout(rect=[0, 0, 1, 0.95])
save_both(fig, "chart1_backtest_tearsheet.png")

# ==============================================================================
# CHART 2: DSE VALUATION vs QUALITY & DIVIDEND YIELD MAP (HIGHLIGHTING TOP PICKS)
# ==============================================================================
full = pd.read_csv(os.path.join(DATA_DIR, "master_quant_table.csv"))
cat_a = full[(full["category"] == "A") & (full["sector"] != "Mutual Funds") & (full["tcr20"] >= 0.20) & (full["pe_forward"].between(1, 35)) & (full["roe"].between(0, 55))].copy()

fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(15, 6.2))
fig.suptitle("DSE Investable Category-A Landscape (2026-11-22) — Valuation, Quality & Forecast Cash Yield", fontsize=13.5, fontweight="bold", y=0.98)

# Left: Forward P/E vs ROE
sc1 = ax1.scatter(cat_a["pe_forward"], cat_a["roe"], s=np.clip(cat_a["tcr20"]*18, 25, 260),
                  c=cat_a["forecast_div_yield_pct"].clip(0, 12), cmap="viridis", alpha=0.78, edgecolors="#0f172a", lw=0.6)
cbar = plt.colorbar(sc1, ax=ax1, label="Forecast Cash Div Yield (%)")
offsets1 = {
    "GP": (6, -3), "JAMUNABANK": (6, 4), "PUBALIBANK": (6, -10), "UPGDCL": (6, 4),
    "PADMAOIL": (-58, 6), "BSRMSTEEL": (8, 5), "ENVOYTEX": (7, 2), "BRACBANK": (7, -5),
    "SQURPHARMA": (8, -11), "PRIMEBANK": (-62, -6), "MPETROLEUM": (-68, -12),
    "CITYBANK": (7, -3), "DOREENPWR": (7, -10), "RENATA": (6, -8),
}
for sym, (dx, dy) in offsets1.items():
    r = cat_a[cat_a["ticker"] == sym]
    if len(r):
        x, y = r["pe_forward"].iloc[0], r["roe"].iloc[0]
        ax1.annotate(sym, (x, y), xytext=(dx, dy), textcoords="offset points", fontsize=7.8, fontweight="bold",
                     color="#f8fafc", arrowprops=dict(arrowstyle="-", color="#64748b", lw=0.6))
ax1.axvspan(0, 8, color="#10b981", alpha=0.09, label="Deep Value Zone (Fwd P/E < 8x)")
ax1.axhline(15, color="#38bdf8", ls="--", lw=1, alpha=0.7, label="High Quality Threshold (ROE >= 15%)")
ax1.set_xlim(-1.5, 36); ax1.set_ylim(0, 55)
ax1.set_xlabel("Forward P/E (Annualized EPS)")
ax1.set_ylabel("Return on Equity (ROE %)")
ax1.set_title("Quality vs Valuation (Bubble Size = Liquidity, Color = Div Yield)", fontsize=10.5, fontweight="bold")
ax1.grid(True); ax1.legend(loc="upper right", fontsize=8.5, facecolor="#0f172a")

# Right: Top Forecast Dividend Yielders vs 52-Week Price Position
s1 = pd.read_csv(os.path.join(REP_DIR, "sleeve1_dividend_yield.csv")).head(14)
ax2.scatter(s1["pos_52w_pct"], s1["forecast_div_yield_pct"], s=140, c="#10b981", edgecolors="#f8fafc", lw=1.2, zorder=4)
ax2.axhline(8.5, color="#f59e0b", ls="--", lw=1.5, label="364-Day BD T-Bill Hurdle (~8.5%)")
offsets2 = {
    "JAMUNABANK": (-15, -16), "NCCBANK": (8, -3), "PADMAOIL": (-95, 5), "BANKASIA": (8, 2),
    "MPETROLEUM": (-95, 7), "PRIMEBANK": (-85, 6), "JAMUNAOIL": (-78, 8), "EBL": (8, 5),
    "GP": (8, 4), "SQURPHARMA": (8, -4), "BSRMSTEEL": (-50, -16), "BSRMLTD": (8, -4),
    "DHAKABANK": (10, -10), "UPGDCL": (8, -12),
}
for _, r in s1.iterrows():
    dx, dy = offsets2.get(r["ticker"], (7, 3))
    ax2.annotate(f"{r['ticker']} ({r['forecast_div_yield_pct']:.1f}%)", (r["pos_52w_pct"], r["forecast_div_yield_pct"]),
                 xytext=(dx, dy), textcoords="offset points", fontsize=8.0, fontweight="bold",
                 arrowprops=dict(arrowstyle="-", color="#64748b", lw=0.6))
ax2.axvspan(0, 45, color="#38bdf8", alpha=0.09, label="Discounted Price Zone (<45% of 52w Band)")
ax2.set_xlim(-2, 108); ax2.set_ylim(5.2, 15.2)
ax2.set_xlabel("Current Price Position in 52-Week Range (0% = 52w Low, 100% = 52w High)")
ax2.set_ylabel("Forecast Cash Dividend Yield (%)")
ax2.set_title("Sleeve #1 Sweet Spot: High Forecast Yield vs 52-Week Price Position", fontsize=10.5, fontweight="bold")
ax2.grid(True); ax2.legend(loc="upper right", fontsize=8.5, facecolor="#0f172a")

plt.tight_layout(rect=[0, 0, 1, 0.94])
save_both(fig, "chart2_valuation_yield_map.png")

# ==============================================================================
# CHART 3: TECHNICAL PLAYBOOK CHARTS (6 HIGH-CONVICTION SETUPS ACROSS SLEEVES 3, 4, 5)
# ==============================================================================
def load_h(sym):
    df = pd.read_csv(os.path.join(HIST_DIR, f"{sym}.csv"))
    df["date"] = pd.to_datetime(df["datetime"]).dt.tz_localize(None)
    df = df.sort_values("date").tail(140)
    df["sma20"] = df["close"].rolling(20).mean()
    df["sma50"] = df["close"].rolling(50).mean()
    return df

setups = [
    ("PRIMEBANK", "PRIMEBANK — #4 Breakout: 120d Base (27.9–31.9)", 27.9, 31.9, "#22c55e", None),
    ("JAMUNABANK", "JAMUNABANK — #1/#4/#6: 90d Base BO (22.4–24.9)", 22.4, 24.9, "#22c55e", None),
    ("SQUARETEXT", "SQUARETEXT — #4 Breakout (Post-Ex): 120d Base", 45.5, 57.2, "#22c55e", "2026-11-16"),
    ("CITYBANK", "CITYBANK — #3 Range Channel (28.0–32.2, 100% Win)", 28.0, 32.2, "#38bdf8", None),
    ("SQURPHARMA", "SQURPHARMA — #5 Post-Div (T+4): Parity 206.7", 206.7, 219.7, "#f59e0b", "2026-11-16"),
    ("UPGDCL", "UPGDCL — #5 Post-Div (T+1): Parity 109.8, 5.8% 52w", 109.8, 115.8, "#f59e0b", "2026-11-19"),
]

fig, axes = plt.subplots(2, 3, figsize=(16, 9))
fig.suptitle("Actionable Technical Setups — Confirmed Breakouts, Validated Channels & Live Post-Dividend Swings", fontsize=13.5, fontweight="bold", y=0.98)

for ax, (sym, title, lvl_lo, lvl_hi, col, rec_dt) in zip(axes.flat, setups):
    df = load_h(sym)
    ax.plot(df["date"], df["close"], color="#f8fafc", lw=1.8, label=f"Close ({df['close'].iloc[-1]:.1f})")
    ax.plot(df["date"], df["sma20"], color="#38bdf8", lw=1.1, alpha=0.85, label="SMA20")
    ax.plot(df["date"], df["sma50"], color="#f59e0b", lw=1.1, alpha=0.85, label="SMA50")
    ax.axhline(lvl_hi, color=col, ls="--", lw=1.3, alpha=0.9, label=f"Pivot/Cum: {lvl_hi:.1f}")
    ax.axhline(lvl_lo, color="#ef4444", ls=":", lw=1.2, alpha=0.85, label=f"Support/Parity: {lvl_lo:.1f}")
    ax.axhspan(lvl_lo, lvl_hi, color=col, alpha=0.07)
    if rec_dt:
        ax.axvline(pd.Timestamp(rec_dt), color="#f43f5e", ls="-.", lw=1.3, label=f"Rec Date {rec_dt[5:]}")
    ax.set_title(title, fontsize=9.5, fontweight="bold")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b"))
    ax.grid(True); ax.legend(loc="upper left", fontsize=7.5, facecolor="#0f172a")

plt.tight_layout(rect=[0, 0, 1, 0.94])
save_both(fig, "chart3_technical_setups.png")
