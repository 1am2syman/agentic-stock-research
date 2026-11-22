---
name: dse-deep-research
description: >-
  Run an end-to-end institutional Dhaka Stock Exchange (DSE) quantitative research pipeline,
  live headed-browser EcoSoftBD technical markups, adversarial solvency/NPL/statistical audit,
  and plain-English interactive HTML investor dossier published over Tailscale. Use when the
  user asks for deep DSE stock research, a 6-sleeve DSE investment report, dividend/multi-bagger
  screening with backtests, or to refresh the DSE investor dossier.
---

# DSE Deep Research & Investor Dossier Pipeline

Reproducible 8-phase quantitative research workflow for the Dhaka Stock Exchange across 6 investment sleeves:
(1) Dividend Income, (2) Capital Gain (Growth + Trend), (3) Buy-Zone Entries (Range Check),
(4) Confirmed Base Breakouts, (5) Post-Dividend Entry Timing, and (6) Net-Cash Multi-Baggers.

## Prerequisites & Environment Bootstrap

Run once at the start of every research engagement:

```bash
export WORKDIR="${WORKDIR:-$(pwd)/dse-quant-research}"

# Auto-discover installed skill directories (machine-agnostic across Pi, Antigravity, Codex, Claude Code)
for cand in "$HOME/.pi/agent/skills/dse-deep-research" "$HOME/.gemini/config/skills/dse-deep-research" "$HOME/.agents/skills/dse-deep-research" "$(pwd)/skills/dse-deep-research"; do
  [ -f "$cand/SKILL.md" ] && export SKILL_DIR="$cand" && break
done
for cand in "$HOME/.pi/agent/skills/dse-data" "$HOME/.gemini/config/skills/dse-data" "$HOME/.agents/skills/dse-data"; do
  [ -f "$cand/dse.py" ] && export DSE_DATA_DIR="$cand" && break
done
export DSE_CLI="$DSE_DATA_DIR/dse.py"
export DSE_PY="$DSE_DATA_DIR/.venv/bin/python"

mkdir -p "$WORKDIR"/{data/history,data/ecosoft_company,data/ecosoft_marks,reports,charts,web/assets}

if [ ! -x "$WORKDIR/.venv/bin/python" ]; then
  uv venv "$WORKDIR/.venv"
  uv pip install --python "$WORKDIR/.venv/bin/python" \
    pandas numpy scipy matplotlib statsmodels requests beautifulsoup4 lxml
fi
export PY="$WORKDIR/.venv/bin/python"
```

---

## Phase 1 — Launch Headed X11 Browser & Share Live Observability Link

Read [`references/ecosoft-api-and-browser.md`](references/ecosoft-api-and-browser.md) for full EcoSoftBD endpoints, tab-ID discipline, and `tvWidget` JS drawing calls.

1. Discover the machine's tailnet hostname, start the observability dashboard on port `4848`, and expose it **tailnet-only** (never public Funnel):
   ```bash
   export TS_HOST="$(tailscale status --json | python3 -c 'import sys,json; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
   agent-browser dashboard start --port 4848 --allowed-origins "https://${TS_HOST}:4848"
   tailscale serve --bg --https=4848 http://127.0.0.1:4848
   ```
   Extract the dashboard access token printed by `agent-browser dashboard start` (or from `agent-browser dashboard status`) and share `https://${TS_HOST}:4848/#dashboard-access-token=<TOKEN>` with the user immediately.
2. Launch headed Chromium with **X11 Ozone** (`--ozone-platform=x11` is mandatory on Wayland/Hyprland so CDP screencast frames stream live instead of hanging on `"Waiting for frames..."`):
   ```bash
   agent-browser --session dse --headed \
     --args "--ozone-platform=x11,--window-size=1440,900" \
     open https://ost.ecosoftbd.com/Analysis
   ```
3. Authenticate on `https://ost.ecosoftbd.com/Analysis`:
   - Check if `ECOSOFT_EMAIL` and `ECOSOFT_PASSWORD` exist in the environment.
   - If either is missing and the browser is not already logged in, **prompt the user at runtime** for credentials (or let them sign in live on the shared dashboard). Never write credentials to disk or skill files.

**Completion Gate 1:** Live dashboard URL shared, tab `t1` authenticated on `https://ost.ecosoftbd.com/Analysis`, screencast frames verified active.

---

## Phase 2 — Harvest Complete Market, 5Y OHLCV, EcoSoftBD & 27-Column Solvency Datasets

1. **DSE Market Snapshot & Index (`dse-data`):**
   ```bash
   "$DSE_CLI" index > "$WORKDIR/data/index.json"
   "$DSE_CLI" snapshot --full > "$WORKDIR/data/snapshot_full.json"
   ```
2. **5-Year Daily OHLCV History (1,200 bars, ~295 investable symbols + `DSEX`, `DSES`):**
   ```bash
   "$DSE_PY" "$SKILL_DIR/scripts/fetch_history.py" --workdir "$WORKDIR"
   ```
3. **EcoSoftBD Universe, AGM, Latest 250 Disclosures & All Main-Board Company Fundamentals + Record-Date Marks:**
   - Ensure tab `t1` (`ost.ecosoftbd.com/Analysis`) is active: `agent-browser --session dse tab t1`
   - Pull `ecosoft_stocks.json`, `ecosoft_agm.json`, and `ecosoft_news.json` using the exact `agent-browser eval` commands in [`references/ecosoft-api-and-browser.md`](references/ecosoft-api-and-browser.md).
   - Batch-fetch all ~369 Main-Board companies (8y financials, 4y quarterly EPS, 3y monthly shareholding, historical record dates):
     ```bash
     "$PY" "$SKILL_DIR/scripts/fetch_ecosoft_fundamentals.py" --workdir "$WORKDIR" --session dse
     ```
4. **27-Column Balance-Sheet Solvency Scan (All ~382 DSE Stocks via TradingView Bangladesh Scanner):**
   ```bash
   "$PY" "$SKILL_DIR/scripts/fetch_tv_balance_sheet.py" --workdir "$WORKDIR"
   ```
   *(EcoSoftBD does not expose balance-sheet debt, preference shares, EBITDA, FCF, or ROIC; direct `dsebd.org` scraping is unreliable. Always use the TradingView 27-column scanner.)*

**Completion Gate 2:** `snapshot_full.json` (~350 stocks), `history/DSEX.csv` + ~290 symbol CSVs, `ecosoft_company/*.json` (≥350), `ecosoft_marks/*.json` (≥350), and `tv_balance_sheet.csv` (≥350 rows with `total_debt`, `net_debt`, `debt_to_equity`, `free_cash_flow_ttm`, `ebitda_ttm`, `return_on_invested_capital`, `current_ratio`).

---

## Phase 3 — Live Macro Context, Master Quant Panel & Walk-Forward Dividend Model

1. **Bangladesh Macro Verification (Web Search):** Gather current Bangladesh Bank policy repo rate, 91d/182d/364d Treasury bill yields, latest CPI inflation, and gross/BPM6 FX reserves. Record exact citations and vintage date.
2. **Build Master Panel & Run Walk-Forward Dividend Projection Model:**
   ```bash
   "$PY" "$SKILL_DIR/scripts/build_master_panel.py" --workdir "$WORKDIR" && \
   "$PY" "$SKILL_DIR/scripts/dividend_projection_model.py" --workdir "$WORKDIR"
   ```
   *(Filters EcoSoftBD `Year == 0` summary rows and `0%` EGM marks, sums interim + final payouts per fiscal year, applies 70/30 shrunk quarterly seasonality weights, Lintner partial adjustment, Bangladesh Bank bank payout caps, and `NOCFPS` stress haircuts; merges `tv_balance_sheet.csv` into `reports/master_solvency_table.csv`.)*

**Completion Gate 3:** `data/master_quant_table.csv`, `reports/fundamental_dividend_projections.csv`, `reports/dividend_model_walkforward_summary.json` (showing out-of-sample `R²` & `MAE` vs naive baselines), and `reports/master_solvency_table.csv` generated cleanly.

---

## Phase 4 — Empirical Theory Backtests (Zero Lookahead) & 6-Sleeve Screens

```bash
"$PY" "$SKILL_DIR/scripts/run_backtests.py" --workdir "$WORKDIR" && \
"$PY" "$SKILL_DIR/scripts/run_backtests_refined.py" --workdir "$WORKDIR" && \
"$PY" "$SKILL_DIR/scripts/screen_all_6_sleeves.py" --workdir "$WORKDIR"
```
- Deducts `0.50%` round-trip cost, removes floor-price freeze sessions (`10d range < 0.8%`), reports **Full 5Y** and **Post-Floor (`2024-02+`)** separately, and checks `dsex_bull_t5` strictly point-in-time at `post.index[4]` (never `post.index[5]`).

**Completion Gate 4:** `reports/backtest_summary.json`, `reports/backtest_refined.json`, `reports/bt1..bt6*.csv`, and `reports/sleeve*.csv` populated with zero errors.

---

## Phase 5 — Mandatory Adversarial Red-Team Audit (All 6 Sleeves & Model Portfolio)

Read [`references/quant-models-and-audit.md`](references/quant-models-and-audit.md) and execute **every** check on **every** proposed ticker across Sleeves 1–6 (never restrict solvency checks to Sleeve 6 alone):

1. **Run Automated Quantitative & Solvency Red-Team Audit:**
   ```bash
   "$PY" "$SKILL_DIR/scripts/adversarial_red_team_audit.py" --workdir "$WORKDIR" \
     --tickers "SQURPHARMA,EBL,BRACBANK,..." \
     --portfolio "SQURPHARMA:14,BSRMSTEEL:10,..."
   ```
   Checks across all proposals: `D/E`, `Net Debt / EBITDA`, `FCF`, `ROIC vs 1Y T-Bill`, `Operating Margin vs Net Margin` (non-operating FDR dependence), `NOCFPS / EPS` cash conversion, `Revaluation Surplus %` of reserves, daily liquidity (`Cr/d`), 3-year Sponsor/Inst/Foreign/Public transfers, formal 1-sample `t`-stats / `p`-values / medians / excess alpha vs DSEX on every backtest, and Model Portfolio banking weight (`≤ 35%`), beta, max drawdown, and pairwise correlation.
2. **Run Targeted Web Forensic Checks on All Surviving Finalists:**
   - **Banks:** Exact latest NPL % vs Bangladesh Bank's **10% hard cash-dividend ban cliff**, provision shortfalls, and credit rating (`AAA` vs `AA+`). Disqualify banks near 9–10% NPL with insider selling; cap `8–9%` NPL banks to `≤ 4–5%`.
   - **State Fuel / High-FDR Companies:** Auditor *Emphasis of Matters* on FDRs stuck in distressed/merged banks + rate-cut macro contradiction test.
   - **Non-Bank Multi-Baggers (Sleeve 6 Hard Gate + Platinum 2× Math Rule):** Enforce `D/E ≤ 0.25×`, Net Cash (or `Net Debt/EBITDA < 0.5×`), Positive FCF, `ROIC > 1Y T-Bill`, **AND an explicit `Est. 24–30M EPS × Realistic 8Y Median P/E ≥ 2.0 × Today's Price` underwriting bridge**. Never pad Sleeve 6 to fill a quota — disqualify stocks with flat/negative 3-year EPS growth or that already doubled to fair value; reclassify `+35%–60%` clean stocks honestly as *Defensive Compounders*. Also audit quasi-debt (convertible/redeemable preference shares, zero-coupon bonds), government share-money-deposit dilution, BPDB/BTRC disputes, and group/court/BSEC governance overhangs.
   - **Statistical Honesty:** Reject per-stock range hits with `N < 15` as multiple-testing noise; reframe strategies with non-significant alpha vs DSEX strictly as *entry-timing aids*.

**Completion Gate 5:** Every candidate explicitly classified as `CLEAN PASS`, `CAUTION` (with exact position-size cap), or `REJECTED` (with exact numbers for Red Rejection Boxes); Model Portfolio Banking weight `≤ 35%` and zero disqualified tickers included.

---

## Phase 6 — Quantitative Charts & Live EcoSoftBD Drawn TA Markups

1. **Generate 4 Quantitative Matplotlib Charts:**
   ```bash
   "$PY" "$SKILL_DIR/scripts/generate_charts.py" --workdir "$WORKDIR" && \
   "$PY" "$SKILL_DIR/scripts/generate_dividend_model_chart.py" --workdir "$WORKDIR"
   ```
2. **Capture Live EcoSoftBD Fundamental Tab Screenshots** on tab `t1` (`agent-browser --session dse tab t1`) for core anchors and top rejected red flags.
3. **Draw Live Interactive TA Shapes on EcoSoftBD's `tvWidget.activeChart()`** (Daily `D` accumulation/retest/channel/post-div boxes, Weekly `W` multi-year bases for Sleeve 6 net-cash finalists, plus `toggleAdjustedData()` Unadjusted verification on the top post-dividend swing):
   ```bash
   "$PY" "$SKILL_DIR/scripts/draw_ecosoft_ta.py" --workdir "$WORKDIR" --session dse --specs "$WORKDIR/reports/ta_specs.json"
   ```
4. **Copy All Assets & Visually Verify Every Chart:** Copy final PNGs into `$WORKDIR/web/assets/` and inspect **every** EcoSoftBD capture via `read_file` to verify correct tab (`t1`), ticker, timeframe, and drawn shapes.

**Completion Gate 6:** All charts and drawn EcoSoftBD PNGs verified visually via `read_file` and copied into `$WORKDIR/web/assets/`.

---

## Phase 7 — Build Plain-English Interactive HTML Dossier & Synced Markdown Report

Read [`references/investor-report-spec.md`](references/investor-report-spec.md) strictly before generating output.

1. **Mandatory Plain-English Investor Language Pass:**
   - Write all narrative prose, 4-section stock memos, Red Rejection Boxes, chart captions, and Risk & Debt Ledger findings in clear, natural English that an investor reads effortlessly.
   - Replace cryptic analyst shorthand (`T+5 harvester flush`, `VCP`, `B4`, `ND/EB`, `EoM`, `CR`, `PF`, `t-stat`) with plain explanations while keeping every exact number, balance-sheet figure, bad-loan check, and price level intact.
2. **Generate HTML Dossier & Synced Markdown Report:**
   - Start from `$SKILL_DIR/scripts/build_investor_html.py` (compact `~43px` top utility bar with zero header fluff, 9 thematic tabs, interactive BDT Order Sizer, stacked columns so `1440px` desktop has zero horizontal clipping, clickable 4-section memos, filterable Risk & Debt Ledger, trailing-slash `<head>` redirect, lightbox chart zoom).
   - Sync a matching plain-English Markdown report to `$WORKDIR/reports/DSE_Investment_Dossier_<YYYY-MM-DD>.md` (and conversation artifact if running in Antigravity).

**Completion Gate 7:** HTML dossier and Markdown report contain zero analyst-jargon leaks and match all audited CSVs to the decimal.

---

## Phase 8 — Publish Tailnet-Only & Run Automated DOM + Visual QA

1. **Start Local HTTP Server & Expose Tailnet-Only (`tailscale serve`, never public Funnel):**
   ```bash
   # Start as background daemon (IsDaemon=true):
   python3 -m http.server 8892 --bind 127.0.0.1 --directory "$WORKDIR/web"

   # Publish tailnet-only subpath:
   tailscale serve --bg --set-path=/dse-investor-report http://127.0.0.1:8892
   ```
2. **Open Live URL on Tab `t2` & Run Automated DOM/Asset Health Audit:**
   ```bash
   agent-browser --session dse tab t2 && \
   agent-browser --session dse open "https://${TS_HOST}/dse-investor-report/" && \
   agent-browser --session dse wait --load networkidle && \
   agent-browser --session dse eval '(() => {
     const tb = document.querySelector(".tab-bar");
     const tw = document.querySelector("#tab-exec .tbl-wrap");
     const imgs = Array.from(document.querySelectorAll("img"));
     const broken = imgs.filter(i => i.getAttribute("src") && (!i.complete || i.naturalWidth === 0)).map(i => i.getAttribute("src"));
     return JSON.stringify({
       headerH: Math.round(document.querySelector(".topbar").getBoundingClientRect().height),
       tabOverflow: tb.scrollWidth > tb.clientWidth,
       execTblOverflow: tw ? tw.scrollWidth > tw.clientWidth : false,
       brokenImgs: broken.length, broken,
       execRows: document.querySelectorAll("#execTableBody tr.data-row").length,
       auditRows: document.querySelectorAll("#forensicTableBody tr.data-row").length
     });
   })()'
   ```
3. **Visual Screenshot Verification:** Capture screenshots of (a) the top Order Sizer, (b) an expanded Stock Memo, and (c) the Risk & Debt Audit tab; inspect all three with `read_file`.

**Final Gate:** `headerH <= 50`, `tabOverflow === false`, `execTblOverflow === false`, `brokenImgs === 0`, all screenshots visually verified, and live Tailnet URLs + clickable local file links delivered to the user.
