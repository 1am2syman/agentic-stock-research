# Agentic Stock Research (`dse-deep-research`)

An end-to-end **agent skill + quantitative pipeline** for institutional-grade **Dhaka Stock Exchange (DSE)** equity research, live headed-browser EcoSoftBD technical chart markups, adversarial solvency/NPL/statistical auditing, and plain-English interactive HTML investor dossier publishing.

## What It Automates (8 Phases)

1. **Live Headed X11 Browser & Observability:** Launches Chromium (`--ozone-platform=x11`) streamed over Tailscale HTTPS (`agent-browser dashboard`) so you can watch EcoSoftBD work live.
2. **Full-Universe Data Harvest:** Pulls ~350 DSE snapshots (`dse-data`), 5 years (1,200 daily bars) of OHLCV history, all ~369 Main-Board EcoSoftBD 8-year financials / quarterly EPS / 3-year monthly shareholding / historical record dates, plus a **27-column balance-sheet solvency scan** (`total_debt`, `net_debt`, `debt_to_equity`, `free_cash_flow_ttm`, `ebitda_ttm`, `return_on_invested_capital`, `current_ratio`) across ~382 DSE stocks.
3. **Walk-Forward Dividend Projection Model:** Seasonality-adjusted EPS (70/30 shrunk quarterly weights), Lintner partial adjustment, Bangladesh Bank banking payout caps, and operating cash-flow (`NOCFPS`) stress haircuts backtested out-of-sample across `FY2022–FY2025`.
4. **Empirical 6-Sleeve Backtests (Zero Lookahead):** Evaluates Dividend Yield, Quality+Trend, Range Trading, Breakout Retests, Post-Dividend Entry Timing (point-in-time `post.index[4]`), and Multi-Bagger DNA net of `0.50%` round-trip cost with DSE floor-price freeze filtering.
5. **10-Point Adversarial Red-Team Audit:** Automatically stress-tests every proposal across **all 6 sleeves** for debt/equity, Net Debt/EBITDA, negative FCF, sub-T-bill ROIC, paper land-revaluation reserves, Bangladesh Bank's `10%` NPL dividend-ban cliff, FDR rate-cut/counterparty risk, insider-to-retail dumping, thin liquidity, small-sample backtest bias, and Model Portfolio Banking caps (`≤ 35%`).
6. **Live EcoSoftBD Drawn TA Markups:** Programmatically draws real boxes, support/resistance levels, trendlines, Weekly bases, and Unadjusted ex-dividend verification directly on EcoSoftBD's `tvWidget.activeChart()`.
7. **Plain-English Interactive HTML Investor Dossier:** Compact `43px` utility strip (zero header fluff), 9 thematic tabs, live BDT Order Sizer (`5L / 10L / 25L / 50L`), clickable 4-section plain-English memos, Red Rejection Boxes, and a filterable Risk & Debt Audit ledger.
8. **Tailnet-Only Publishing & Automated DOM/Visual QA:** Serves locally and exposes tailnet-only via `tailscale serve`, then verifies zero broken images and zero horizontal table/tab clipping via browser DOM audit + screenshot inspection.

---

## Quick Install

### Option A — One-Command Local Install (Pi + Antigravity)
```bash
git clone https://github.com/1am2syman/agentic-stock-research.git
cd agentic-stock-research
./install.sh
```

### Option B — Install via Pi Package Manager
```bash
pi install git:github.com/1am2syman/agentic-stock-research
```

### Option C — Install via `skills` CLI
```bash
npx skills add 1am2syman/agentic-stock-research
```

### Companion Dependency (`dse-data`)
This skill relies on [`1am2syman/dse-data`](https://github.com/1am2syman/dse-data) for keyless DSE snapshots and 5-year OHLCV downloads:
```bash
git clone https://github.com/1am2syman/dse-data.git "$HOME/.pi/agent/skills/dse-data"
cd "$HOME/.pi/agent/skills/dse-data" && ./setup.sh
ln -sfn "$HOME/.pi/agent/skills/dse-data" "$HOME/.gemini/config/skills/dse-data"
```

---

## Credentials & Security

No EcoSoftBD credentials are stored in this repository. At runtime, either export them in your shell or let the agent prompt you interactively (or sign in directly via the live browser dashboard):
```bash
export ECOSOFT_EMAIL="you@example.com"
export ECOSOFT_PASSWORD="your-password"
```

---

## Repository Layout

```text
agentic-stock-research/
├── install.sh                                   # Symlinks skill into Pi & Antigravity global skill dirs
├── package.json                                 # Agent/Pi skill package manifest
├── requirements.txt                             # Python quant stack dependencies
├── examples/ta_specs.example.json               # Example EcoSoftBD tvWidget drawing spec
└── skills/dse-deep-research/
    ├── SKILL.md                                 # 8-phase master runbook with literal commands & gates
    ├── references/
    │   ├── ecosoft-api-and-browser.md           # X11 headed browser, EcoSoftBD REST API & tvWidget JS API
    │   ├── quant-models-and-audit.md            # 27-col solvency scan, dividend math & 10-pt Red-Team spec
    │   └── investor-report-spec.md              # Plain-English prose rules, HTML layout & DOM/visual QA
    └── scripts/                                 # 13 parameterized Python pipeline scripts (--workdir)
```

## License

MIT
