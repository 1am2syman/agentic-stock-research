---
name: dse-trade-analyst
description: Produce deterministic, institutional-grade Dhaka Stock Exchange (DSE) trading calls for any ticker, identify and interpret DSE candlesticks, chart patterns, Wyckoff, Fibonacci and volume signals across EcoSoftBD OST timeframes, screen sectors for catch-up and breakout candidates, critique a third-party DSE trade thesis, manage an active holding with volume-correlated scaling ladders, enrich incremental per-ticker forensic memory, or deploy a Hermes/Discord DSE watcher.
---

# DSE Trade Analyst

For technical-only daily watchlists, X2/P3/P5, the frozen paper accounts or prior strategy findings, use [dse-technical-research](../dse-technical-research/SKILL.md). Keep investment filters out of technical-only reports.

Deterministic trading-call workflow for **any** Dhaka Stock Exchange (`DSE`) ticker, backed by the `dse-trade` Python engine and private memory (`$DSE_MEMORY_DIR/tickers/<TICKER>/`). Run the engine first so all indicator math, multi-year supply profiles, regulatory cliffs, peer percentiles, empirical backtests, and net blended P&L numbers come from verified code rather than estimation.

For market discovery, valuation screens or a model portfolio, use [dse-deep-research](../dse-deep-research/SKILL.md). Read reports/research.json for the dated quality verdict and reports/dossiers for the technical review. Refresh live data before a trade call. Research must leave personal plans unchanged.

## Context Pointers (Load Only When the Branch Fires)

- **Before interpreting any pattern or chart, including user-supplied screenshots**, read [Pattern decisions](references/pattern-decisions.md). Use `"$CLI" patterns` for the index and `"$CLI" patterns "<name or ID>"` for the relevant rules. Check prior trend, location, volume, alternatives, confirmation, invalidation and execution risk. Leave unknowns unresolved. A detector hit is a candidate. For education or an image-only question, answer at that scope without updating ticker memory or issuing a live call.

- **Before ranking sector laggards or assessing a return to resistance**, apply [Weekly catch-up and breakout screens](references/myopia-and-guardrails.md#weekly-catch-up-and-breakout-screens) across the universe. Run the ticker pipeline below for finalists. An empty catch-up list is valid.

- **Before accepting any technical, breakout, shareholding, or backtest claim:** read [`references/myopia-and-guardrails.md`](references/myopia-and-guardrails.md) for all 10 myopia controls, regulatory traps, and caveats.
- **When `forensic_ledger.json` is missing, older than the latest reported quarter, or a Bank/Insurer/Fuel/Non-Financial deep fundamental check is required:** read [`references/sector-forensics.md`](references/sector-forensics.md) for the exact sector forensic checklist and LankaBD primary-filing workflow.
- **When issuing an active position call, stop/scaling ladder, or entry plan:** read [`references/price-volume-scaling.md`](references/price-volume-scaling.md) for the 2D Price × Volume × Sector correlation matrix and DSE time-of-day rules.
- **When critiquing a third-party trade call or deploying a Hermes/Discord watcher cron:** read [`references/critique-and-watcher.md`](references/critique-and-watcher.md) for the claim-by-claim critique rubric and Hermes watcher deployment contract.
- **When formatting a plain-English alert or institutional critique:** read [`references/gold-examples.md`](references/gold-examples.md) for the 6 scenario templates and institutional dossier blueprint.

---

## Mandatory 6-Step Execution Pipeline

Locate the repository root safely (works from any working directory or `bash -c` invocation):
```bash
REPO=""
for _cand in \
  "${DSE_AI_TRADING_REPO:-}" \
  "$PWD" \
  "$(dirname "$(readlink -f "$HOME/.gemini/config/skills/dse-trade-analyst/SKILL.md" 2>/dev/null || true)")/../.." \
  "$(dirname "$(readlink -f "$HOME/.pi/agent/skills/dse-trade-analyst/SKILL.md" 2>/dev/null || true)")/../.." \
  "$HOME/GitHub/agentic-stock-research"; do
  if [ -n "$_cand" ] && [ -x "$_cand/.venv/bin/dse-research" ] && [ -x "$_cand/.venv/bin/dse-trade" ]; then
    REPO="$(cd "$_cand" && pwd)"
    break
  fi
done
[ -n "$REPO" ] || { echo "Set DSE_AI_TRADING_REPO to the installed agentic-stock-research repository" >&2; exit 2; }
CLI="$REPO/.venv/bin/dse-trade"
export DSE_MEMORY_DIR="${DSE_MEMORY_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/agentic-stock-research/memory}"
TICKER='<TICKER>' # Always quote "$TICKER" in bash to support ampersand symbols like 'KAY&QUE'
```

### Step 1 — Check Incremental Memory Before Fetching Anything
```bash
"$CLI" memory "$TICKER"
```
Check what is already durable and fresh:
- `charts.latest_capture` and `charts.latest_review` — open the previous conclusion, invalidation conditions and linked evidence. Check the run IDs and dates separately. A new capture can still be awaiting review.
- `ohlcv_1d.csv` — daily bars merge incrementally; on corporate-action split restatement (`>1%` historical drift), the engine refuses unsafe splicing and automatically triggers a full 1,500-bar refresh.
- `forensic_ledger.json` — durable per quarter; reuse cached quarterly filings when `forensic_period` already matches the latest reported quarter.
- `shareholding_history.json` — requires `>= 12` calendar months (`36` ideal); merge new months with `"$CLI" shareholding <TICKER> ...`.
- `position.json` & `journal.jsonl` — check whether the user already holds shares or recorded partial exits. Persist any user-supplied cost basis, partial sale, or portfolio weight immediately:
  ```bash
  "$CLI" position <TICKER> --avg-cost <BDT> --sold-fraction <0..1> --realized-price <BDT> --weight-pct <PCT>
  ```

**Completion criterion:** Memory inventory inspected; any user-supplied position state persisted before analysis runs.

### Step 2 — Run the Deterministic Quantitative Engine
```bash
"$CLI" analyze <TICKER> --mode dossier --save --persist-plan
```
By default (`--source auto`), if read-only EcoSoftBD OST credentials exist in env vars (`OST_ECOSOFT_USER` / `OST_ECOSOFT_PASS`) or `~/.config/dse-ai-trading/.env` (`chmod 600`, never committed), the engine pulls **zero-delay DSE Workstation (`DWS`)** quotes, live `MarketStatus` (holiday detection), L2 depth/official turnover & trade count, live `CompanyData` (36m shareholding, NAV, EPS), and zero-delay `5m` bars automatically—falling back transparently to TradingView if unavailable. Use `--source tradingview` to force delayed TradingView (never touches OST or a cached OST snapshot), `--source ost` to require OST (a failed snapshot errors out with exit 1; 5m bars never fall back to delayed TradingView, and a CompanyData failure is a WARNING diagnostic that uses the local cache), or run read-only `"$CLI" ost {status,depth,news,portfolio}` directly (strict allowlist; order-placement endpoints are blocked at runtime). `ost portfolio --sync` merges all BO accounts (combined portfolio weight, masked IDs only in memory/journal; `--bo-id` is display-only and rejected with `--sync`), never rewrites share history silently (a re-entry archives the closed position to `position_history.jsonl`; a full exit <4 days old is left alone as T+2 settlement), and prints `warnings` for `UNRECORDED_SALE_SUSPECTED`, `QUANTITY_MISMATCH`, `REENTRY_AFTER_FULL_EXIT`, and `SOLD_SHARES_STILL_IN_BO` (record sales explicitly with `sold_fraction` + `realized_sell_price`). Pass `--turnover-bdt`, `--official-volume`, `--trades`, and `--block-note` whenever overriding with manual LankaBD/broker captures (always pair `--turnover-bdt` with matching `--official-volume`). Add `--refresh` only when bypassing TTL caches during a fast-moving DSE session. For plain-English alerts, use `--mode alert` (exits `2` if jargon or `>= 1,200` char budget fails). For third-party thesis audits, also run `"$CLI" critique <TICKER> --as-of <YYYY-MM-DD> --window 51 --proposed-stop <PX> --proposed-targets <PX1,PX2>`.

Verify every automated output block in the generated dossier:
1. **Myopia Gate #1 (`bars_used >= 250`):** Confirm converged Wilder `RSI(14)`, `ADX(14)`, `ATR(14)`, `MACD`, `SMA 5/20/50/200`, and automated `51` vs full-history warm-up distortion audit. If `< 250` bars or `FLOOR_PRICE_FREEZE_DETECTED` fires, flag loudly.
2. **Myopia Gate #2 (Calendar 365d `pre_impulse_52w_high` vs `rolling_52w_high`):** Confirm whether `MYOPIA_FAKE_52W_BREAKOUT` fired so a recent intraday peak inside an active surge is treated as tactical noise, not a multi-month breakout.
3. **Overhead Supply & Free-Float Churn:** Review pre-rally typical-price volume buckets in **free-float multiples** (excluding Sponsor + Government locked shares), `broken_floor_resistance`, and impulse-only `rally_float_churn_pct`.
4. **Effective-Dated DSE/BSEC & Bangladesh Bank Cliffs:** Verify Market Category (`A/B/Z`), settlement (`T+2` vs `T+3`), **BSEC Margin Rules (Aug 2026)** (`40×` Trailing 4Q P/E statutory cap for equities; `3.0×` P/B & positive NAV for Life Insurers; conservative `40×` Audited P/E cap), and for Commercial Banks: **BB DOS-01 (Mar 2025)** (`NPL > 10%` hard ban, provisioning, CRAR) + **BB SPCD-06 (May 2026)** (`>= Tk 2,000 Cr` paid-up capital & `50%` cash payout cap for FY2026+).
5. **Sub-Sector Peer Rotation & Myopia Gate #3 (`>= 12` calendar months shareholding):** Verify cohesive DSE sub-sector classification, active green/red/flat rotation, valuation/ownership percentiles (`N >= 5`), and institutional + sponsor peak-to-current deltas.
6. **Unified Empirical Regime Backtest & Low-N Honesty Gate:** Inspect `All DSE Corpus`, sub-sector medians (`5d/10d/20d`), **10d first-touch** target-vs-stop probabilities, **20d MAE vs True Peak-to-Trough MaxDD**, ticker's own historical episodes, and strategy comparisons (`0.25%` one-way exit cost, stop-first). Flag `N < 15` explicitly as directional only.

**Completion criterion:** Every `Diagnostic` emitted by `dse-trade analyze` is accounted for in your reasoning; zero calculations estimated by hand.

### Step 3 — Close Forensic & Primary-Filing Gaps (Incremental Enrichment)
If `FORENSIC_LEDGER_MISSING`, `FORENSIC_LEDGER_UNVERIFIED`, `BANK_NPL_UNVERIFIED`, `MARKET_CATEGORY_UNVERIFIED`, `MYOPIA_MISSING_SHAREHOLDING`, or `MYOPIA_SHORT_SHAREHOLDING_WINDOW` fired—or if a newer quarter/PSI has been published:
1. Read [`references/sector-forensics.md`](references/sector-forensics.md) for the ticker's sector checklist.
2. Fetch primary disclosures via sanctioned paths only (`"$CLI" lankabd <TICKER>` + `agent-browser` on LankaBD's web portal / official quarterly PDF uploads + `search_web` for DSE PSI). Never bypass CAPTCHAs or anti-bot gates.
3. Persist structured metrics and discoveries back into durable repo memory so future runs skip the PDF read (always include `--verdict` + `--period` + `--ttm-eps` and all bank prerequisites for commercial banks):
   ```bash
   "$CLI" enrich "$TICKER" \
     --market-category <A|B|Z> --sector "<Sector>" --period "<YYYY-QN>" \
     --audited-eps <VAL> --ttm-eps <VAL> --tangible-nav <VAL> --roe <PCT> \
     --verdict <CLEAN_COMPOUNDER|QUALITY_HOLD|FAIR_VALUE|WATCHLIST|WEAK_MOMENTUM_ONLY|AVOID> \
     --category <underwriting|npl|cashflow|balance_sheet|governance|catalyst|valuation> \
     --finding "<standalone factual finding with exact numbers>" \
     --source "<exact primary filing & page>" --impact <bullish|bearish|neutral|risk>
   ```
   *(For commercial banks, also pass `--bank-npl <PCT> --bank-provision-shortfall <true|false> --bank-provision-deferral <true|false> --bank-crar-adequate <true|false> --bank-paid-up-cr <CR>`.)*
4. Re-run `"$CLI" analyze "$TICKER" --mode dossier --save --persist-plan` so the updated ledger feeds into the final decision bundle.

**Completion criterion:** Every critical missing forensic check for the ticker's sector is either verified and persisted via `dse-trade enrich`, or explicitly flagged as an unresolved blocker restricting entry/sizing.

### Step 4 — Review EcoSoftBD Charts and Finalize the Ladder

**For every individual ticker analysis and shortlisted finalist**, follow [EcoSoftBD chart review](references/chart-review.md) before making the call. Run `"$CLI" charts "$TICKER"`, inspect every raw screenshot, apply [the pattern checklist](references/pattern-decisions.md) and matched guide entries, verify against the candle data and marked charts, reconcile timeframes and persist the conclusion with `chart-review`. Report missing views or restricted sources. Keep protective exits and unattended alerts timely.

Read [`references/price-volume-scaling.md`](references/price-volume-scaling.md) and align your final call with the engine's deterministic `VerdictCode`:
- Match price vs. today's average traded price, U-shaped delay-adjusted volume pace, multi-day candle progression, sub-sector rotation, and DSE time-of-day phase (`10:00–10:15 PRE_OPEN`, `10:15–12:00 Open`, `12:00–13:40 Midday`, `13:40–14:20 Pre-Close`, `14:20 Close`).
- For **active holdings**, specify exact `% of remaining` (and `% of original`) to sell at each downside and upside band, front-running broken-floor resistance (`Target 1`) and the `40×` P/E margin cutoff (`Target 2`). For **immediate exit calls**, emit one decisive exit action without contradictory hold bands.
- For **no-position evaluations**, emit an **Entry / Wait Plan** (never a sell ladder) and block fresh buys whenever `BANK_NPL_UNVERIFIED`, `FORENSIC_LEDGER_MISSING`, `SECTOR_ROLLOVER`, or `PARABOLIC_RUN` is active.

**Completion criterion:** One unambiguous verdict paired with a coherent entry or exit plan and net blended P&L math. Include actual chart coverage, conflicts and the saved review reference or the reason it is unavailable.

### Step 5 — Deliver in the Right Register
- **Deep Research / Audit / Critique:** Deliver structured institutional markdown covering all 10 numbered blocks from `dse-trade analyze --mode dossier`, quoting exact `as_of` timestamps, feed-delay caveats, and DSE execution caveats (no guaranteed server-side trailing stops on retail OMS; `T+2`/`T+3` settlement). For third-party critiques, include the agreement scorecard from [`references/critique-and-watcher.md`](references/critique-and-watcher.md).
- **Live Trade Alert / Chat / Discord / Hermes:** Follow [`references/gold-examples.md`](references/gold-examples.md) and write plain, everyday English (`< 1,200` chars) that passes `lint_plain_english_alert` with zero violations.

**Completion criterion:** Output matches the requested register, passes linting in alert mode, and cites exact provenance and caveats.

### Step 6 — Record Durable Journal Entry
Append a standalone record to `journal.jsonl` whenever a concrete decision, critique, or trade update occurs:
```bash
"$CLI" journal "$TICKER" --note "<date, verdict, key trigger, chart run IDs and limitations>"
```

**Completion criterion:** New discoveries, position updates, and trade-call decisions are durably written to `$DSE_MEMORY_DIR/tickers/<TICKER>/` when requested. Use `dse-research watch` for one read-only alert pass and `dse-research outcomes` for subsequent price paths. Report actual fills separately.
