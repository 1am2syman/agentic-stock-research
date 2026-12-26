# Pattern decisions for DSE equities

Use this checklist for each chart review. Start with an observation. If a definition or input is missing, mark the reading unresolved. A weak, conflicting or absent setup is a valid result. Never manufacture a pattern to complete a review.

## 1. Choose the applicable rule

Use `"$CLI" patterns` for the offline index. Search a name such as `"$CLI" patterns "double bottom"` or an exact ID such as `"$CLI" patterns CDLENGULFING`. Read the whole returned entry, including the trap. The full guides below are local fallbacks. Open just the relevant rows for a small context window.

| Observation | Where to look | First question |
| --- | --- | --- |
| Individual bodies, gaps, stars, shadows, clusters | [Candlesticks](../../../src/dse_ai_trading/guide/candles.md) | What was the trend before the first candle? |
| Swings, necklines, boxes, flags, compression, gaps, sweeps, entries | [Structure](../../../src/dse_ai_trading/guide/structure.md) | Which established boundary must price clear? |
| Climax, absorption, distribution, range phases, relative strength | [Flow](../../../src/dse_ai_trading/guide/flow.md) | How much progress did the traded volume produce? |
| Retracements, extensions, harmonics, divergences, indicator signals, alternate charts | [Confluence](../../../src/dse_ai_trading/guide/confluence.md) | Do the anchors and settings match the visible series? |
| Other candle names, stars, matching closes, windows | [Candle variants](../../../src/dse_ai_trading/guide/variants.md) | Does the definition require a gap or equality? |
| Swing variants and Wyckoff phases A to E | [Formations](../../../src/dse_ai_trading/guide/formations.md) | Which events came first and which phase is still uncertain? |
| Harmonics and wave counts | [Waves](../../../src/dse_ai_trading/guide/waves.md) | Can I reproduce the ratios from dated pivots? |
| X and O columns | [Point and figure](../../../src/dse_ai_trading/guide/pointfigure.md) | What are the box size and reversal count? |
| Indicator reversals, Kagi and line breaks | [Signals](../../../src/dse_ai_trading/guide/signals.md) | Are settings and close dates available? |

Use the [published names](../../../src/dse_ai_trading/guide/names.md) for terminology and the [research and benchmark report](pattern-sources.md) for coverage claims. A name maps to a family, not necessarily to the same numerical criteria. A review rule does not run automatically. Never present a detector code, a visual demonstration or a software test count as a forecast probability.

When a source uses an unfamiliar name, search the component shape and test the definition. If the match is uncertain keep the observed prices, record the unknown label as unresolved and seek a primary definition before using it. Avoid forced aliases. The references cover specified conventions, not every regional, proprietary or newly coined variant.

## 2. Decide whether the evidence is usable

1. Verify ticker, actual dates, candle interval, adjustment basis, quote age, latest finalized session and whether the market was open. An old screenshot is historical evidence. A currently forming daily, weekly or monthly candle can reverse before close. Use only bars available at the decision time.
2. Check for ex-dividend, bonus, split, rights and record-date effects. Compare adjusted and raw prices on a consistent basis. Do not draw a gap or Fibonacci leg across mismatched adjustments. If uncertain, quarantine that interpretation.
3. Check price limits, floor restrictions, suspensions, missing sessions, tick size, zero trades and free float. At a ceiling, record time pinned, dips and executed participation. A locked ceiling cannot establish the size of unfilled demand. At a locked floor, an intended stop can be impossible to fill.
4. Compare ordinary turnover, trade count, volume and available depth. Look for block prints, auction effects and a few trades dominating the candle. If a level depends on one suspect print or the trader could not realistically exit, downgrade it and state why.
5. Mark the preceding trend and the nearest weekly supply and demand first. Distinguish a trend reversal, continuation, pullback, range, transition and event shock. A reversal needs a preceding trend. A continuation needs a genuine impulse. If neither exists, withhold that label.

## 3. Read the evidence in order

- Examine the raw screenshot first. Write what happened at a price, date and zone before naming the pattern. Sketch the opposite case. Inspect the marked screenshot only after the independent reading.
- Read `<view>-guide.md` for detected candle candidates when present. `analysis.ta_lib.hits` records the detector ID, event bar time and integer output. The scan reports the latest 20 eligible bar positions and omits signals ending on flat or zero-volume candles. Check `insufficient_history` and `status`. The seven simplified shape tests under `candles` and `recent_patterns` can differ from TA-Lib's adaptive thresholds. Keep both observations separate.
- A positive integer is not a buy and its magnitude is not a confidence percentage. Some functions describe a shape or candle color. Hikkake may encode a local follow-through. Multiple tags on one candle describe one observation. Record the contextually plausible case and reject contradictory labels with reasons. Do not vote by indicator count or duplicated lookbacks.
- Monthly and weekly views define the major trend and room. Daily defines the base, catalyst risk, trigger and invalidation. Hourly and 15-minute views test progress and supply. Five-minute and one-minute views refine timing and liquidity. Compare equivalent stages of the move and the same time of day. The shorter view cannot erase an overhead weekly shelf.
- Check the actual preceding volume mean, change in price per unit of turnover, close location within range and whether the next bar accepted the level. Compare sector breadth and DSEX. Use the dossier for block adjustments, official average price and ownership changes. A candle alone cannot identify manipulation or institutional activity.

## 4. Pick one conditional strategy

| Context | Trigger and response | Invalidation and exit | Avoid |
| --- | --- | --- | --- |
| Reversal at demand | Require a later close beyond the reversal cluster, then a defended higher low. Consider the next tradable entry only if the engine permits | Track the cluster low and protected swing. First hurdle is the prior lower high | Buying the first hammer during a continuing selloff |
| Base breakout | Freeze the prior ceiling. Use the measured breakout and follow-through rules from [chart review](chart-review.md). Check available room before staging | A close back inside calls for a failure assessment. Recheck the base low, engine stop and nearest higher shelf | Counting an intraday wick, projected volume or a single close as full confirmation |
| Retest entry | Look for a shallower return with quieter selling, a held pivot, then a renewed close away from it | Loss of the retest low or reentry into the base weakens the case. Next resistance caps the target | Averaging down on an expanding breakdown or calling a deep undercut a clean retest |
| Trend continuation | Check intact higher lows, constructive pullback and resumed demand past the reaction high | Use the protected swing and trailing plan. Prior peak is the first obstacle | Chasing a parabolic final leg or widening a previously committed stop |
| Range rotation | Require repeated independent defenses, a rejection at the lower edge and room after costs | Reassess at the midpoint and upper boundary. Accepted lower exit invalidates | Treating a regulatory floor as demand or entering in the middle |
| Failed break and reclaim | Require a close back through the level and defense on a second test. Mark the failed low or high | A renewed break through that extreme defeats the trap thesis | Assuming a wick proves a stop hunt or that a failed breakout automatically reverses |
| Weakness at supply | For a holding, compare failed recovery, close versus average, relative volume and sector breadth with the exit ladder | A held reclaim challenges the bearish case. Maintain the engine's protection and liquidation priorities | Recommending a short sale by default or delaying an urgent exit to finish image review |
| Mixed or incomplete | State the missing evidence, a price and participation trigger for reassessment and which view governs | Keep the existing protective plan. Hold back any assertion of chart confirmation | Overriding a forensic block or inventing price targets to make an entry attractive |

For a proposed long, calculate downside as entry minus structural exit plus expected friction. Calculate room as the near edge of the first credible supply zone minus entry and friction. If either input is unknown, disclose it. If downside or room is nonpositive, no defensible long reward-to-risk ratio exists. With a user-defined cash risk budget, divide that budget by per-share stressed loss, round down to tradable size and cap by liquidity, available cash, regulatory eligibility and existing portfolio constraints. Never invent a budget, guarantee a fill, double-charge costs or present a geometric projection as expected return. Keep the engine's verdict explicit. A visual concern can justify waiting for more evidence. It cannot authorize a blocked entry or relax a protective stop.

## 5. Record a decision per view

Every raw screenshot has `visual`, `verification`, `assessment` and `findings` in the template. Use `none` with `[]` after checking an uneventful chart. Use `unresolved` with `[]` for unusable or ambiguous evidence and specify the missing inputs. Use `assessed` with one or more findings for material setups. Record important rejected alternatives as well. If a scan returned many minor overlapping shapes, explain the grouping in `verification`. Do not transcribe every low-information doji.

A finding uses a catalog `id`, exact integer `time` of the last completed setup candle, `state` of `candidate`, `rejected` or `price_confirmed`, plus `context`, `volume`, `countercase` and `plan`. Include the price level, next hurdle, action or wait condition and invalidation in the plan. For `price_confirmed`, also provide `direction` (`up` or `down`), numeric `trigger` and `invalidation` and a later `confirmation_time` from the same candle file. Use original widget seconds. Use the final pivot's confirmation time if the formation requires later pivots to be known. Record later failures as rejected. Store incomplete or illiquid setups as unresolved or candidates.

Use one price-confirmed reading per setup bar. Record overlapping tags as alternative candidates or rejected readings. A `CDL` confirmation requires a matching detector event in the current scan. When the library is missing, history is short or a visual variant differs, leave it a candidate. The validator checks the stated price condition against the saved candles. It cannot verify that the selected trigger is meaningful, the image was interpreted correctly or the setup has positive expectancy. Compare the pattern-specific conditions manually. A confirmed price move can still have poor entry economics.

### Worked cases with synthetic prices

- After a decline to demand near 98, a red body from 102 to 99 is covered by a green body from 98.8 to 102.5. The pair high is 103 and low 98. A later completed close of 103.4 on volume of 160,000 versus a prior mean of 100,000 clears the pair. A shelf at 104 still leaves only 0.6 of room against 5.4 downside before costs. A valid pattern can justify waiting.
- A high of 101 over an established ceiling of 100 followed by a close at 99.6 is a rejected probe. A different session closing at 101 on 1.7 times volume is a volume breakout candidate. A following close at 99.8 fails the hold. Do not describe either as sustained acceptance.
- A one-minute long lower tail at the end of an advance beneath weekly supply may be a hanging man. At the bottom of a decline into defended support the same body may be a hammer. With a single transaction or an unverified adjustment, neither is actionable. A no-range candle at a limit gives no reversal evidence.
- A weekly range shows a failed low, lighter secondary test and strong exit. If a later return breaks the range floor on higher traded volume, reject the spring thesis. Preserve the original assessment and link the new evidence. Never replace earlier screenshots to fit what happened later.

Example of a completed finding for the first case. Substitute actual timestamps and observations for each real capture.

```json
{
  "id": "CDLENGULFING",
  "time": 1700000300,
  "state": "price_confirmed",
  "context": "Decline into demand near 98. Pair high 103.",
  "volume": "160000 versus the preceding 20-bar mean of 100000.",
  "countercase": "Short rebound facing supply at 104.",
  "plan": "Wait. Little room to 104. Loss of 98 rejects the reversal.",
  "direction": "up",
  "trigger": 103,
  "invalidation": 98,
  "confirmation_time": 1700000600
}
```

## 6. Revisit the previous claim

Retrieve the previous `review.json`, its timestamp and the cited raw and annotated views. Compare the predeclared trigger, stop, target and horizon with later completed bars on the same adjustment basis. Separate pending, triggered, failed, target first, stop first, expired and indeterminate. If target and stop fall in the same candle and finer data cannot resolve order, record indeterminate. Record 1, 5, 10 and 20 completed session changes only when available, with the correct tradable entry date. Append new observations to the journal and reference both runs. Never quote win rates without a defined signal, independent sample size, costs, period and out-of-sample evaluation. Treat overlapping timeframes as dependent observations.
