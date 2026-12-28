# Agentic Stock Research

One Python package and three skills cover Dhaka Stock Exchange research and trade management. The package retains the `dse_ai_trading` import name. The technical watchlist and the investment model use separate eligibility rules.

| Start here | Use it for |
|---|---|
| [dse-technical-research](skills/dse-technical-research/SKILL.md) | Technical-only daily screen, conditional plans, holdings, X2/P3/P5 journals and offline replay |
| [dse-deep-research](skills/dse-deep-research/SKILL.md) | Market data, screening, backtests, investment evidence, model allocations and reports |
| [dse-trade-analyst](skills/dse-trade-analyst/SKILL.md) | Filings, chart evidence, live timing, position plans, alerts and trade critiques |

## Install

Use Python 3.11+ on Linux or macOS with uv. The installer creates a local virtual environment and links all three skills into Pi and Antigravity. It moves conflicting installations into private backup directories under your home directory. Pi can also discover all three skills from package.json. Skill discovery alone does not install Python dependencies.

~~~bash
DSE_DEV=1 ./install.sh
.venv/bin/python -m pytest -q
.venv/bin/dse-research --help
.venv/bin/dse-trade patterns CDLHAMMER
~~~

Omit DSE_DEV for normal use. For a Python-only installation use `uv pip install -e '.[research,charts]'` in a virtual environment. Live history uses [dse-data](https://github.com/1am2syman/dse-data) or DSE_DATA_CLI. Live chart capture also needs a Playwright browser. Offline replay needs no account or browser.

## Reuse the technical study

In a new Pi session use /skill:dse-technical-research followed by a request. In an existing session reload skills first. The [research record](skills/dse-technical-research/evidence.md) works without private data. To use the saved market history and journals, follow [installation, migration and replay](skills/dse-technical-research/operations.md). The reports automatically locate a single private study or use DSE_ENGINE. No report contacts a broker or places orders.

~~~bash
.venv/bin/dse-technical paper
.venv/bin/dse-technical screen --top 5 --capital 1000000
.venv/bin/dse-technical stock SHARPIND
.venv/bin/dse-technical portfolio "$HOME/private/holdings.json"
~~~

See [workflows and input format](skills/dse-technical-research/workflows.md) for interactive HTML and [definitions](skills/dse-technical-research/rules.md) for liquidity and execution assumptions. The CLI reads the latest sealed close, which may be older than today. Use the original discovery command below for a separate study on your own CSVs.

## Technical edge discovery and paper replay

Run `dse-research edge` offline against daily OHLCV. Each history directory contains `DSEX.csv` and `<TICKER>.csv` files with `date,open,high,low,close,volume` columns and ISO dates. Supply a JSON object mapping uppercase tickers to sector names. Use a completed DSEX close and a fresh private output directory for every run. Both feeds need the cutoff index bar. Missing secondary stock histories count against verification.

~~~bash
.venv/bin/dse-research edge --history data/primary --verify-history data/second \
  --sectors data/sectors.json --as-of 2026-12-27 --output runs/discovery
# After adding later completed sessions, preserve the original inputs and lock.
.venv/bin/dse-research edge --history data/primary --verify-history data/second \
  --sectors data/sectors.json --as-of 2026-12-28 --output runs/paper-01 \
  --paper runs/discovery/lock.json
~~~

Open `index.html` locally. The searchable screen includes candles, volume, prior support and resistance. A paper match may already be held. `open.csv` includes unsettled positions and pending entries. `trades.csv` records completed positions. `equity.csv` marks the account daily. `ranking.csv` contains annual training results plus the final candidate for paper research. `study.json` records assumptions reflected in the run, criteria and results.

The six hypotheses are compression under resistance, range bounce, turnover breakout, failed breakdown recovery, sector laggard recovery and momentum continuation. The engine requires 120 observed bars, floor and liquidity checks and median 20-bar turnover of at least ৳70 lakh. Regime uses DSEX close, SMA20, SMA50 and the five-bar slope of SMA50. Leadership uses 20-bar returns of at least three other active peers. Features use observed bars, so a suspension can lengthen the calendar lookback.

Each setup competes under ten exits. All time out after ten sessions. The time-only exit has no stop. Other policies start with a 5% closing stop except ATR, which uses two ATR. Fixed takes 10%, ATR takes three ATR, resistance uses the prior high when above entry, and extension uses the prior high plus 0.618 times the range with a minimum one ATR gain. Partial takes half at 5% then exits at 10%. The remaining exits use a 5% closing trail, loss of the volume-weighted mean of closes since entry, a bearish three-times-volume bar, or falling DSEX. These are daily proxies. A trigger queues an order for a subsequent tradable open.

The account starts with ৳10 lakh. It attempts the most liquid unheld match each session within a 3% opening gap. Buy size is capped at 20% of equity, settled cash and 1% of median turnover. Flat and zero-volume sessions block fills. The daily 5% volume participation check is an ex-post approximation. Entry failures are skipped and exit failures wait. Sale eligibility and cash settlement each use a two-session lag. These approximations cannot certify opening liquidity or category-specific exchange rules. Fees are 0.25% each side and the stress calculation reprices identical fills at 0.50% each side.

After 700 prior index sessions, each calendar year uses only completed prior exits to rank eligible rules (50 trades across 12 active months). The score subtracts a Bonferroni-adjusted normal margin across 60 rules using month-clustered standard errors. A negative winner remains a research candidate. Existing lots retain their policy. The 95% interval resamples active signal months 10,000 times. Cross-feed checks require consistent entry and sale price ratios within 2% including partial exits. They never remove trades from the original ledger. Historical reuse, current listings, corporate actions and static sectors limit inference.

`profiles.csv` and `events.csv` describe overlapping next-open windows at 5%, 10%, 15% and 25% targets over 5, 10, 15 and 30 sessions. A 5% closing loss first counts as failure. Only complete moving windows qualify. Excursions are based on closes. Returns at the horizon subtract 0.5 percentage points. These outcome labels are separate from selection.

Paper replay reuses the original lock, reruns from its closing signal with fresh cash and never reselects. It checks the rule checksum, model source and historical primary data including sectors. Preserve a dated original separately. A checksum alone cannot establish when a file was created. A historical replay does not establish prospective evidence. The engine never places orders or schedules collection.

### Compare accumulation refinements

Use two original research snapshots that selected `accumulation/vwap` at the same cutoff. The comparison checks their input fingerprints and engine version. It writes a separate report without updating either paper lock.

~~~bash
.venv/bin/python -m dse_ai_trading.research.edge.accumulation \
  --primary data/primary --second data/second --sectors data/sectors.json \
  --lock-a runs/discovery/lock.json --lock-b runs/reverse/lock.json \
  --output runs/accumulation
~~~

Both portfolios start in 2017 with the same fixed exit. Each entry filter runs separately, keeping the original execution constraints. The ticker history filter uses prior calendar years of completed isolated trades. It requires eight trades from at least two signal years and positive mean after 1% fees excluding the best trade. The same standard applies to later trades to assess repetition. The two providers observe the same market. Agreement checks sensitivity to source data. It does not create a second independent sample.

Open the generated index.html for results, the exact thresholds and signal retention. Each feed has its own trades, equity, isolated ticker histories and closing screen. Intervals on differences use paired monthly resampling and adjust for six comparisons within each feed. These retrospective analyses do not qualify a trading rule for capital.

### Phase 3 quality study and paper capture

The input root below contains `ost/` and `archive/` daily histories, `paired.json` sectors, `final/lock.json` and `reverse/lock.json` from the corresponding original runs, and `phase3/protocol.txt` with the fixed experiment definitions. Keep the original files immutable. Run the following from the repository root with the installed editable package.

~~~bash
.venv/bin/python -m dse_ai_trading.research.edge.phase3 data data/phase3/results
.venv/bin/python -m dse_ai_trading.research.edge.phase3_report data/phase3/results data/phase3/minutes
~~~

The report expects `<ticker>-ost.csv` and `<ticker>-tv.csv` five-minute files with `ticker,time,open,high,low,close,volume` columns. Use Dhaka bar start times. Only completed daily entries from September 2026 onward enter the delay diagnostic. It reprices the entry at 10:30 with the exit unchanged. Missing five-minute bars make a comparison ineligible. The adjustment uses the ratio of daily to 10:00 opens within a 2% tolerance.

All seven simulations start with fresh cash in 2017. The four binary filters combine absorption, contraction and relative strength in pairs or together. Continuous ranking averages cross-sectional percentile ranks of close location minus ten times proportional high-to-resistance distance, negative five-to-fifteen bar volume ratio and excess twenty-session return. Missing scores receive 0.5 per component. Break ties by turnover then symbol. The exit comparison substitutes a 5% closing trailing stop for the weighted exit, retaining the ten-session timeout. The resulting `plan.json` binds all seven arms, the earlier locks, model code and protocol.

After a verified close, capture one real session locally using read-only broker access. The date must be today's Dhaka date after 15:00. The command checks the market status, DSEX date, prior close overlap and session continuity. The first day starts flat. Every subsequent day requires the previous files. Stop and reconcile data revisions before proceeding.

~~~bash
.venv/bin/python -m dse_ai_trading.research.edge.close_capture data "$(TZ=Asia/Dhaka date +%F)"
~~~

The command writes private input histories to `data/phase3/bars-YYYY-MM-DD/` and checksum-linked daily snapshots under `data/phase3/paper/`. To replay a separately collected history, use `python -m dse_ai_trading.research.edge.phase3 data OUTPUT --paper data/phase3/results/plan.json --history HISTORY --day YYYY-MM-DD`. Keep replay output separate from prospective observations. Local checksums cannot prove the capture time or detect deletion of the final record without a separately preserved chain head. No command places orders.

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

## Phase 4 execution study

From the repository root, use the private Phase 3 research directory as ENGINE and a new directory as OUTPUT. Keep the original daily feeds, locks and frozen plan intact.

```sh
.venv/bin/python -m dse_ai_trading.research.edge.phase4_run "$ENGINE" "$OUTPUT"
.venv/bin/python -m dse_ai_trading.research.edge.phase4_run "$ENGINE" "$OUTPUT" --minutes
```

The second command expects ENGINE/phase4/minutes/TICKER-ost.csv and TICKER-tv.csv with ticker, time (naive Dhaka), open, high, low, close and volume. It compares matched trades only. Review coverage before interpreting timing results. Each portfolio charges 0.4% on each side, with separate execution and settlement sensitivities. The [DSE settlement investigation](docs/dse-maturity.md) explains the limits of using index dates and uniform lags. These simulations do not change the frozen Phase 3 paper journal.

## Phase 5 holding periods and large moves

Use the locked Phase 3 ENGINE with phase5/protocol.txt in place and a new private output path. The first command separates technical signals from forward outcomes. The second reads the signal and price files only for trading decisions.

```sh
.venv/bin/python -m dse_ai_trading.research.edge.phase5 "$ENGINE" "$OUTPUT"
.venv/bin/python -m dse_ai_trading.research.edge.phase5_run "$OUTPUT"
```

Each feed has 70 strategy combinations and four execution scenarios. The 30-session event profiles require complete windows on one side of the 2022 boundary. Portfolio paths remain continuous across that boundary. The lower bound uses monthly trade residuals, three lags with Bartlett weights and a Bonferroni correction across 560 comparisons. Treat the bounds as approximate. The study reuses previously inspected historical periods.

The optional phase5_quotes module reads the verified previous Phase 3 journal and public OST data. Invoke it with ENGINE during the first hour, then at 11:10 Dhaka for completed five-minute bars. It samples up to ten accumulation candidates, prioritizing contraction with relative strength, then absorption with contraction and turnover. Keep phase5/quotes private. Visible quantities do not guarantee a fill. No broker orders or portfolio calls are made.

## Phase 6 C+R experiments

Use a private ENGINE containing the original locks, phase5/results with input prices, and phase6/protocol.txt. The historical command creates fresh primary and second directories. Run the feature analysis after the accounts finish.

```sh
.venv/bin/python -m dse_ai_trading.research.edge.phase6 "$ENGINE"
.venv/bin/python -m dse_ai_trading.research.edge.phase6_features "$ENGINE"
```

Historical accounts compare next-open fills with a 5% closing stop under the Phase 5 assumptions. The risk model fits only on observations whose maturity preceded the forecast year. The profile assigns daily volume to typical-price bins. The spring, absorption and moving-average measures are technical proxies.

The separate phase6_paper module takes ENGINE and appends frozen simulations from the Phase 3 close journal starting 2026-12-28. It uses local Phase 5 opening samples only. Missing or stale depth skips an entry. A sale uses a daily open proxy. The weekly and ATR variants retain the Phase 5 twenty-session cap. The protocol binds source hashes, so changing code requires a new experiment. Keep all live journals and opening snapshots private. The module has no broker order functionality.

## License

MIT
