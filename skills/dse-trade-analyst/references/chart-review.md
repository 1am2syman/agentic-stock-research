# EcoSoftBD chart review

Run for every individual ticker and every shortlisted finalist before a trade recommendation. Compare the prior review with fresh evidence. A chart review cannot clear a regulatory block or delay a protective exit. Keep unattended alerts on their existing fast path and label any prior visual findings with their capture date. Respect an explicit TradingView-only request, read-only memory request or historical cutoff. Skip live OST captures in those cases and state the scope. Never apply current charts to an earlier decision.

## 1. Collect the evidence

Use the same `CLI`, `REPO`, `TICKER` and memory root as the dossier. The command uses the read-only OST credentials, a separate Chromium context and only the technical chart frame. It needs the `charts` extra and Chromium. See the repository README for setup. Never include the login page, account header, holdings, cookies or credentials in the evidence.

```bash
"$CLI" charts "$TICKER"
```

Keep the exact `run` from this command. Resolve `manifest` relative to `$DSE_MEMORY_DIR/tickers/<TICKER>/`. Each run has a fresh directory. The default matrix contains 18 views.

| Candle | Lookbacks |
| --- | --- |
| 1 minute | 1 day, 5 days |
| 5 minutes | 5 days, 1 month |
| 15 minutes | 1 month, 3 months |
| 1 hour | 3 months, 6 months |
| Daily | 1 month, 6 months, 1 year, 2 years, 5 years |
| Weekly | 2 years, 5 years, 10 years |
| Monthly | 5 years, 10 years |

Calendar windows end at the latest available bar. Check each date axis, ticker, interval and adjustment mode. Check freshness against the quote and exchange calendar. Flag stale charts, list gaps and identify shorter listing histories. A closed market or suspended ticker may have an old last print. Retry transient failures with `--view` using the exact failed keys, for example `--view 1m-5d --view 1W-10y`. Each retry has its own run and needs its own review. Preserve references to both runs. If no chart loads, report the reason, journal the limitation and proceed with the available numerical evidence.

## 2. Inspect raw images first

Read [Pattern decisions](pattern-decisions.md) and use the offline guide for each proposed formation. For detector definitions or disputed conventions consult [Pattern sources](pattern-sources.md).

Open every `*-raw.png` with the image reader before consulting numerical findings or annotated images. Copy `review-template.json` to a working JSON file. Fill `views[view].visual` with the independent observation, location, competing interpretation and what would confirm or refute it. Record uncertainty or absence explicitly. Zoom into ambiguous candles. Never infer a pattern from a filename or a computed label.

- Start with monthly and weekly structure. Locate prior highs, repeated rejection wicks, demand zones, broken floors, major cycles and floors distorted by DSE restrictions. Check double tops or bottoms, head and shoulders, channels, wedges, flags, pennants and triangles against their pivots and necklines.
- Use daily candles to identify bases, failed rallies, pullbacks and retests. Check doji, hammer, shooting star, engulfing and morning or evening star candidates in the context of the preceding trend. Treat an unfinished candle as provisional.
- Check volume expansion on advances and declines, contraction on pullbacks, absorption, false breaks and reclaim attempts. Test accumulation against distribution, including Wyckoff spring or upthrust alternatives. Name a phase only when the sequence supports it. Record divergences with visible indicators. A flat floor, thin trading, a circuit lock or a block print can distort these readings.
- Use hourly through one-minute views for execution. Check the opening move, time near a circuit, failed dips, successive highs and lows, relative volume and position versus the session average. Low liquidity can make a one-tick candle misleading.

## 3. Verify and reconcile

Read `manifest.json` and the view's OHLCV rows `[widget_time, open, high, low, close, volume]`. Open every `*-annotated.png`. Fill each `verification` with the matching numbers, disagreements, caveats and annotation check. If an annotation failed, identify the missing evidence. Never count a missing screenshot as verified.

- The automated checks conservatively exclude the newest bar even after close. Use `through`, `excluded_latest` and the raw rows to identify the exact bar. Cross-check a finalized session with the dossier. Widget intraday times encode Dhaka wall time as UTC. Daily and higher bars use period timestamps. Check the date axis before converting times.
- Verify swing direction and both anchors before using Fibonacci levels. The defaults span the window extremes. Recalculate from a more relevant established swing when necessary and record the alternative anchors. Check the 23.6%, 38.2%, 50%, 61.8% and 78.6% retracements and 127.2% and 161.8% extensions for overlap with independent levels. The chart draws the 61.8% retracement when anchors exist.
- Validate the prior 90-bar range boundaries against repeated touches and the dossier's multi-year supply levels. Inspect the recent changes in on-balance volume and the accumulation/distribution line. Agreement is a clue about pressure. It cannot identify who traded. Compare with shareholding disclosures separately.
- Distinguish approaching resistance, an attempt, a close above the pivot, a volume breakout, a confirmed hold, a pullback, a retest, failure and continuation. The chart rule uses a prior 20–55 bar high, a close over 0.5% above it, at least 1.5× prior 20-bar mean volume and a following close above the pivot for confirmation. Watch the next seven bars for a close below the pivot. Check any retest visually for a credible recovery. A `BASE_BREAKOUT` engine label alone establishes no follow-through.
- Reconcile disagreements across timeframes in `conflicts`. Overlapping lookbacks share candles. Avoid counting them as independent votes. State how higher-timeframe supply limits upside, what the intraday evidence changes and what remains unresolved. Compare with the previous saved conclusion. Put the resulting assessment, decisive view keys, price levels and prior-run changes in `conclusion`. Put the specific price, volume or time conditions that would overturn it in `invalidation`.

## 4. Save and read back

Complete the [structured assessment for each view](pattern-decisions.md#5-record-a-decision-per-view) in the template. Read the matched guide files and disclose any `pattern_scan_gaps` separately from screenshot gaps. Check conflicts and the previous review's follow-up conditions. Older runs without `review_schema` retain their original two-field format.

```bash
"$CLI" chart-review "$TICKER" "$REVIEW_FILE"
"$CLI" memory "$TICKER"
```

Use a completed copy of the template for `REVIEW_FILE`. Confirm the matching run, `reviewed` state, conclusion and file paths. `chart_capture` and `chart_review` journal entries point to the underlying records. Reference the exact run in the final decision note. In the answer, cite the decisive raw and marked files, state coverage and conflicts and explain how they affected the call. If review is pending, label it and explain why. Keep the quantitative verdict and any visual reservations explicit.
