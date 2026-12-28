---
name: dse-deep-research
description: Screen Dhaka Stock Exchange equities for income, growth, range trades, breakouts, post-dividend entries, long-term doublers or sector rotation. Use for deep DSE market research, backtests, solvency checks, model portfolios and investor dashboard refreshes.
---

# DSE market research

For technical-only daily watchlists, X2/P3/P5, the frozen paper accounts or prior strategy findings, use [dse-technical-research](../dse-technical-research/SKILL.md). Keep investment filters out of technical-only reports.

For an existing holding, an individual trade or a third-party thesis, use [dse-trade-analyst](../dse-trade-analyst/SKILL.md). For discovery, separate investment quality from entry timing. Keep personal holdings out of research reports.

## Select the input vintage

Resolve REPO from the installed skill's real path. Use the Python environment created by install.sh. For a replay, point DATA at a matching archive and skip collection. For live research use a new private directory.

~~~bash
umask 077
REPO="$(dirname "$(realpath "$HOME/.pi/agent/skills/dse-deep-research/SKILL.md")")/../.."
SCRIPTS="$REPO/skills/dse-deep-research/scripts"
PY="$REPO/.venv/bin/python"
RESEARCH="$REPO/.venv/bin/dse-research"
ROOT="${XDG_DATA_HOME:-$HOME/.local/share}/agentic-stock-research"
MEMORY="${DSE_MEMORY_DIR:-$ROOT/memory}"
mkdir -p "$ROOT/runs"
WORKDIR="$(mktemp -d "$ROOT/runs/research.XXXXXXXX")"
export WORKDIR
DATA="$WORKDIR/data"
RUN="$WORKDIR/result"
~~~

## Collect a fresh snapshot when requested

1. Collect the market snapshot and indices. Verify the Dhaka session and any delay. Use a consistent session, preferably after close. Check the [EcoSoft reference](references/ecosoft-api-and-browser.md) for the authenticated stock list, AGM and news endpoints. Save each response as a JSON object in DATA under ecosoft_stocks.json, ecosoft_agm.json and ecosoft_news.json. Sign in via the browser when needed. Keep credentials and browser tokens private.

~~~bash
DSE="${DSE_DATA_CLI:-$HOME/.pi/agent/skills/dse-data/dse.py}"
mkdir -p "$DATA"
"$DSE" index > "$DATA/index.json"
"$DSE" snapshot --full > "$DATA/snapshot_full.json"
~~~

2. With the authenticated EcoSoft Analysis tab active in the dse browser session, collect split-adjusted history, company data, dividend marks and the balance sheet. Check the universe and resolve missing files before reporting coverage.

~~~bash
"$PY" "$SCRIPTS/fetch_history.py" --workdir "$WORKDIR" --cache "$ROOT/market-cache"
"$PY" "$SCRIPTS/fetch_ecosoft_fundamentals.py" --workdir "$WORKDIR" --session dse
"$PY" "$SCRIPTS/fetch_tv_balance_sheet.py" --workdir "$WORKDIR"
~~~

3. Verify Bangladesh Bank rates, the 364-day Treasury yield, inflation and reserves for the research date. Record the dated sources. Set DAY to the snapshot date and YIELD to the one-year yield in percent.

## Run and audit

~~~bash
options=()
if [ -d "$MEMORY/tickers" ]; then options+=(--filings "$MEMORY"); fi
"$RESEARCH" run --data "$DATA" --output "$RUN" --as-of "$DAY" --tbill-pct "$YIELD" "${options[@]}"
"$PY" "$SCRIPTS/adversarial_red_team_audit.py" --workdir "$RUN"
~~~

Check reports/research.json, all seven sleeve CSVs, the solvency join and both simulation summaries. Read [quantitative audit](references/quant-models-and-audit.md) for each strategy under review. Treat range samples under 15 as exploratory. Report distinct dates, costs, market regime and potential selection bias. Historical EPS calibration uses realized earnings.

For shortlisted names, follow [sector forensics](../dse-trade-analyst/references/sector-forensics.md). Verify the named filing, publication date, fiscal period, bank provisions, capital, bad loans, audit qualifications and governance. Record only supported facts with dse-trade enrich. Use the same Treasury hurdle. For prospective doublers require an explicit forecast EPS times defensible multiple, debt and cash-flow checks and a dilution review. For sector rotation apply [weekly catch-up checks](../dse-trade-analyst/references/myopia-and-guardrails.md#weekly-catch-up-and-breakout-screens). A screen match alone cannot establish a buy or a doubling thesis.

Rebuild in a new RUN after adding evidence. A later filing cannot validate an earlier historical decision. Keep rejected, caution and unverified names out of model allocation. Explain an empty model. Verify bank exposure stays at or below 35% and reconcile total weights with cash.

## Review and deliver

For live finalists set `export DSE_QUANT_DATA_DIR="$RUN/data"` for matching peer history and run the [ticker workflow](../dse-trade-analyst/SKILL.md) with current quotes and [chart evidence](../dse-trade-analyst/references/chart-review.md). Review reports/markups.json against active prices before using draw_ecosoft_ta.py with --specs and --workdir. Inspect the symbol, timeframe, adjustment status and personal information in every capture before including images in web/assets. Keep private captures separate.

Refresh both outputs with `"$RESEARCH" render --workdir "$RUN"`. Follow the [report checks](references/investor-report-spec.md). Deliver the date, coverage, limitations and report paths. Share only reviewed web content when requested. Use the host preview helper with a private route for a requested tailnet preview. Leave publishing and external alerts off by default.
