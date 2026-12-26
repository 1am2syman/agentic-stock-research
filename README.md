# Agentic Stock Research

One Python package and two skills cover Dhaka Stock Exchange research and trade management. The package retains the `dse_ai_trading` import name. The market workflow evaluates every screen match with the same decision engine used for individual tickers.

| Start here | Use it for |
|---|---|
| [dse-deep-research](skills/dse-deep-research/SKILL.md) | Market data, screening, backtests, investment evidence, model allocations and reports |
| [dse-trade-analyst](skills/dse-trade-analyst/SKILL.md) | Filings, chart evidence, live timing, position plans, alerts and trade critiques |

## Install

Use Python 3.11+ on Linux or macOS with uv. The installer creates a local virtual environment and links both skills into Pi and Antigravity. It moves conflicting installations into private backup directories under your home directory. Pi can also discover both skills from package.json. Skill discovery alone does not install Python dependencies.

~~~bash
DSE_DEV=1 ./install.sh
.venv/bin/python -m pytest -q
.venv/bin/dse-research --help
.venv/bin/dse-trade patterns CDLHAMMER
~~~

Omit DSE_DEV for normal use. For a Python-only installation use `uv pip install -e '.[research,charts]'` in a virtual environment. Live history uses [dse-data](https://github.com/1am2syman/dse-data) or DSE_DATA_CLI. Live chart capture also needs a Playwright browser. Offline replay needs no account or browser.

## Replay a dated market snapshot

Set DATA to the directory containing snapshot_full.json, ecosoft_stocks.json, tv_balance_sheet.csv and the history, ecosoft_company and ecosoft_marks directories. Include same-day index.json, ecosoft_news.json and ecosoft_agm.json when available. Follow the [collection steps](skills/dse-deep-research/SKILL.md) for a new snapshot. Use a fresh output path and the one-year Treasury bill yield applicable to that date. The following numbers illustrate a historical replay.

~~~bash
DATA="$HOME/.local/share/agentic-stock-research/archive/data"
RUN="$HOME/.local/share/agentic-stock-research/runs/november-example"
.venv/bin/dse-research run --data "$DATA" --output "$RUN" --as-of 2026-11-22 --tbill-pct 8.5
.venv/bin/dse-research render --workdir "$RUN"
~~~

Each run copies raw market files into a private staging directory. It builds fundamentals and events, computes indicators and screens, models dividends, joins balance sheets, simulates strategies, reviews tickers, and finally renders the report. The output directory appears only after success. Reusing a destination fails. A repeat render reads reports/research.json and optional local images. It does not rerun the analysis.

| File in the run | Contents |
|---|---|
| web/index.html and web/assets/ | Offline interactive dashboard, budget sizing and four figures |
| reports/investor.md | Matching Markdown report |
| reports/research.json | Dated candidate records, per-strategy scores, evidence flags, timing, model weights and risk |
| reports/dossiers/ | Technical dossiers for reviewed stocks. The combined financial decision in research.json governs allocation. |
| reports/markups.json | Suggested drawings for manual review before using the EcoSoft markup tool |
| reports/sleeve*.csv, reports/bt*.csv | Discovery and simulation data, including unverified scenarios |
| reports/master_solvency_table.csv | Financial projections joined to the balance-sheet scan |

## How to interpret a run

The six original screens cover income, growth, range entries, breakouts, post-dividend timing and potential long-term doublers. The seventh screen looks for laggards in rising sub-sectors using completed weeks. The last two are exploratory and cannot qualify a stock on their own. A range signal needs at least 15 observations to count toward allocation. Screen scores rank matches and do not estimate probabilities.

Supply `--filings /path/to/memory` to use dated, sourced forensic records. Publication must follow the reporting period, be within 180 days of the snapshot, and both publication and ledger update must be known by the research date. Missing evidence stays unverified. The original balance-sheet format has no retrieval timestamp and supports exploratory replay only. A new scan records its timestamp. Models require verified quality, a dated balance sheet and an eligible technical entry. Tranches are capped at 10% per issuer and 35% for banks. Unallocated capital stays in cash. Empty portfolios are valid.

The research engine uses the supplied Treasury hurdle. The standalone ticker engine reads its stored hurdle, so record the same dated value with `dse-trade enrich --tbill-hurdle`. Regulatory logic implements the repository's documented assumptions and withholds historical margin conclusions before 20 August 2026. Check applicable official rules and the filing period before acting. Bank dividend numbers in intermediate tables are statistical scenarios. The dashboard withholds yields without verified bank eligibility.

Simulations assume 0.50% round-trip costs. Exit-only comparisons charge one side. Some filing dates are proxies, the universe reflects available companies and events overlap. Payout calibration uses realized EPS. Same-day histories can include a partial session. A historical replay cannot establish a profitable strategy or reproduce the exact intraday order book. Confirm liquidity, settlement, price limits and actionable levels on current data.

## Personal tools

~~~bash
export DSE_QUANT_DATA_DIR="$RUN/data"
.venv/bin/dse-trade analyze EIL --read-only --mode dossier
.venv/bin/dse-trade ost portfolio
.venv/bin/dse-research portfolio --workdir "$RUN"
.venv/bin/dse-research watch EIL BRACBANK
.venv/bin/dse-research outcomes EIL
~~~

Set DSE_QUANT_DATA_DIR to the selected run’s data directory for local company and peer history. Check its date before interpreting live quotes. Without this setting the ticker engine can discover the legacy dse-quant-research directory.

Live OST access uses OST_ECOSOFT_USER and OST_ECOSOFT_PASS, the legacy ECOSOFT_EMAIL and ECOSOFT_PASSWORD pair, or the existing private ~/.config/dse-ai-trading/.env file with mode 600. Automatic mode can fall back to delayed TradingView data. OST endpoints are read-only. There is no broker order placement.

Private state defaults to ~/.local/share/agentic-stock-research/memory under XDG_DATA_HOME, with DSE_MEMORY_DIR or --memory-dir overriding it. To migrate an existing installation, copy its memory directory privately before switching. Keep the source and verify file hashes. Store historical outputs separately. Do not publish memory, journals, raw inputs, private screenshots or dossier directories. Review web assets before sharing.

Research never syncs holdings. The portfolio command applies current stored weights to the selected market history, with idle cash earning zero. Reconcile weights first. Only explicit `ost portfolio --sync` imports account data. Watch emits one plain-text update per symbol on stdout. It does not install a scheduler or send messages. Outcomes reads saved calls and subsequent finalized bars, measures a hypothetical long from the next traded open at 1, 5, 10 and 20 sessions, and identifies ambiguous same-bar touches. These observations are separate from actual fills.

See the [roadmap](ROADMAP.md) for ongoing pattern research and long-term evaluation.

## License

MIT
