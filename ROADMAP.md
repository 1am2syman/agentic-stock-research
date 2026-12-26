# DSE pattern recognition roadmap

**Guiding principle:** Python should identify every formation that can reasonably be expressed in mathematical rules. The language model should interpret the evidence, explain conflicting signals, flag unusual circumstances and describe the decision in plain language. When the evidence is insufficient, the skill should say what remains uncertain.

The [current catalogue and recognition checks](skills/dse-trade-analyst/references/pattern-sources.md) describe what works today. Python already checks 61 candlestick patterns and calculates selected price and volume signals. The seven priorities below are planned work. The goal is consistent analysis even when a smaller model runs the skill.

## Priorities

### 1. Detect complex chart formations in Python

Start with double tops and bottoms, head and shoulders and its inverse, triangles, wedges, flags and pennants. Use completed candles and record when each turning point became knowable. Define tolerances, confirmation and failure conditions for each formation.

**Done when** the same price history produces the same findings across models. Each finding identifies its turning points, relevant price levels and status. Tests cover valid shapes, near misses and failed breakouts without using future prices.

### 2. Verify harmonic patterns mathematically

Find candidate sequences of turning points and check every required Fibonacci ratio for each supported pattern. Start with Gartley, Bat, Butterfly, Crab, Shark and 5-0. Record the definition and tolerance used for each variant.

**Done when** a reviewer can reproduce each ratio from the saved prices, see which checks passed or failed and distinguish an incomplete formation from a confirmed price reversal.

### 3. Assess Wyckoff phases systematically

Compare price movement, volume, trading ranges and the sequence of tests to assess phases A through E. Consider both accumulation and distribution, including cases without a spring or upthrust.

**Done when** each proposed phase cites dated evidence, the strongest competing explanation and what would change the assessment. Ambiguous cases can remain unresolved. Price and volume alone cannot identify who traded.

### 4. Measure recognition on real DSE charts

Build a test set of unseen DSE stocks, dates, timeframes and market conditions. Include ambiguous charts and charts without a setup. Have independent reviewers label them without seeing later prices. Keep overlapping windows together so a chart used to tune a rule cannot also test it.

**Done when** results show how many alerts were correct, how many genuine patterns were missed, how often the system abstained and how often reviewers disagreed. Report sample sizes by pattern and timeframe. Score Python detection and visual review separately.

### 5. Build a market-wide historical pattern database

Record every qualifying occurrence across available DSE stocks, including failures and stocks that later stopped trading. Use only information available on each date. Account for corporate actions, trading restrictions, liquidity, missed fills and costs. Document gaps in historical coverage.

**Done when** a query such as “How often did a bullish engulfing near support gain 5% within ten sessions?” returns the rule, sample size, dates, results and a market comparison. Separate a price reaching a target from the return a trader could have earned.

### 6. Benchmark different language models

Give smaller and larger models the same unseen charts, Python findings, guide entries and instructions. Compare their interpretations against the independent labels from priority 4. Record the model version, cost and response time.

**Done when** a repeatable comparison shows which models meet predefined standards for correct interpretation, evidence use, false alarms and appropriate abstention. Identify cases that need stronger review.

### 7. Track outcomes continuously

The merged package now measures hypothetical 1, 5, 10 and 20-session long returns from saved calls with `dse-research outcomes`. It reads finalized bars on demand. The remaining work covers scheduled evaluation, actual execution and the baseline comparison.

Save each new call with its original evidence, timestamp, rule and model versions, trigger, target, invalidation and time limit. Check subsequent completed sessions automatically. Append outcomes without rewriting the original prediction.

**Done when** each call can be traced from prediction to result, including calls that never triggered or whose outcome is unclear. Summarize results after 1, 5, 10 and 20 sessions and compare live performance with the historical baseline from priority 5.

## How to read the results

Keep three questions separate. Did the software apply its rules correctly? Did it recognize the pattern that independent reviewers saw? Could a trader have earned a return after costs? Each question needs its own evidence.
