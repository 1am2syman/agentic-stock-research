# Technical pattern catalogue and recognition checks

The skill uses two kinds of evidence. Software reads the numbers and flags shapes that meet a formula. A reviewer looks at the chart and decides whether the shape makes sense in context. A later price check can verify that a threshold was crossed. It cannot tell us whether the reviewer chose the right shape, whether an institution was buying or whether a trade made money.

## What is covered

The [guide](../../../src/dse_ai_trading/guide/) contains **234 entries**. The original 167 include indicator and risk concepts as well as patterns. The 67 additions cover 18 candle variants, 14 price formations and Wyckoff tests, 14 harmonic and wave setups, 11 point and figure families and 10 indicator or chart setups. Some are more specific versions of a larger family. Never count them as independent votes.

The [published name index](../../../src/dse_ai_trading/guide/names.md) maps the following four lists to the closest entries. It preserves 179 source rows after removing a duplicate, with 160 distinct search names across sources. These names do not add to the 234. The scope is the named lists and selected specialist references below. New variants and proprietary rules remain possible.

| Source list | Mapping convention |
| --- | --- |
| [CandleScanner supported patterns](https://www.candlescanner.com/candlestick-patterns/patterns-supported-by-candlescanner/) | The page advertises 20 basic candles and 84 patterns. The all-patterns section repeats Three Outside Up. We retained 103 distinct rows. Directional pairs may share an entry. |
| [StockCharts candlestick dictionary](https://chartschool.stockcharts.com/table-of-contents/chart-analysis/candlestick-charts/candlestick-pattern-dictionary) | All 32 headings, including candle anatomy. |
| [StockCharts chart patterns](https://chartschool.stockcharts.com/table-of-contents/chart-analysis/chart-patterns) | 21 names after splitting the combined Flag, Pennant item. |
| [StockCharts point and figure alerts](https://chartschool.stockcharts.com/table-of-contents/chart-analysis/point-and-figure-charts/p-and-f-scans-and-alerts/p-and-f-pattern-alerts) | All 23 alerts grouped into 11 families. Use the P&F prefix to distinguish them from ordinary price charts. |

For example, `dse-trade patterns "P&F Double Top Breakout"` describes strength. `dse-trade patterns "Double Top Reversal"` describes potential weakness after the intervening low breaks. The chart type matters. The search index is a terminology aid. A match does not reproduce a vendor's scanner.

## Which parts run automatically

| Task | What actually happens |
| --- | --- |
| Candlesticks | [Detector wrapper](../../../src/dse_ai_trading/pattern_guide.py) calls all 61 [TA-Lib pattern functions](https://ta-lib.github.io/ta-lib-python/func_groups/pattern_recognition.html) with sufficient history. It reports matches ending on active candles in the last 20 completed positions. It omits the newest bar. A missing dependency or insufficient history is reported. |
| Other price calculations | [Window analysis](../../../src/dse_ai_trading/core/chart_patterns.py) also applies seven simpler candle rules. It calculates recent extremes, Fibonacci levels between the window extremes, trend, a pullback test, breakout states and two volume summaries. Settings are project choices. A high or low may be a poor swing anchor. |
| Complex shapes | The reviewer identifies pivots, necklines, Wyckoff events and harmonic legs on the image, then checks the prices. A harmonic ratio is arithmetic once the pivots are chosen. The skill does not automatically find every valid pivot sequence or assign a Wyckoff phase. |
| Saved findings | The validator checks dates, the stated trigger, a later close and invalidation. A confirmed CDL entry must also match a saved detector event. It does not certify that a chosen threshold is sensible or that the pattern will work. |

A [hammer](https://github.com/TA-Lib/ta-lib/blob/v0.6.4/src/ta_func/ta_CDLHAMMER.c) still needs a preceding decline checked separately. [Hikkake](https://github.com/TA-Lib/ta-lib/blob/v0.6.4/src/ta_func/ta_CDLHIKKAKE.c) can produce a different code on a later confirmation. Neither code is a probability. The original 117 software tests and replay of 18 overlapping chart windows did not establish recognition accuracy.

## Local measurements

### Agreement between two definitions

We used a single saved BRACBANK daily five-year EcoSoft window from run `20261220T125754643623-db1f1fdb`. It had 1,197 rows. We dropped the most recent row, skipped ten initial rows for a shared warm-up, then excluded 338 zero-volume or zero-range endpoints. **848** dates remained. Prior bars stayed in the history, including flat bars. Python TA-Lib 0.6.8 used core 0.6.4. Each date was counted once per rule. No subsequent returns were used.

| Rule | Both matched | TA-Lib only | Simple rule only | Neither |
| --- | ---: | ---: | ---: | ---: |
| Bullish engulfing | 10 | 19 | 0 | 819 |
| Bearish engulfing | 25 | 38 | 0 | 785 |
| Doji | 53 | 69 | 0 | 726 |
| Marubozu | 9 | 29 | 5 | 805 |

Our simple engulfing rule requires two opposite, nonzero bodies and strict coverage at both ends. Of 92 TA-Lib alerts, 35 met that rule, 45 shared one edge and the remaining 12 covered a previous body of zero width. The [engulfing code](https://github.com/TA-Lib/ta-lib/blob/v0.6.4/src/ta_func/ta_CDLENGULFING.c) allows an edge tie. The simple doji requires equal open and close. The simple marubozu requires no shadows, regardless of body length. TA-Lib uses [adaptive thresholds](https://github.com/TA-Lib/ta-lib/blob/v0.6.4/src/ta_common/ta_global.c) for [doji](https://github.com/TA-Lib/ta-lib/blob/v0.6.4/src/ta_func/ta_CDLDOJI.c) and [marubozu](https://github.com/TA-Lib/ta-lib/blob/v0.6.4/src/ta_func/ta_CDLMARUBOZU.c). These disagreements show how definitions affect counts. Neither rule is an independent expert answer key.

### Two image-only exercises

One assistant designed both exercises, knew the class choices and balance, viewed the shuffled images and recorded one guess per panel before seeing the answer key. These are small demonstrations with unusually clear crops. Other models were not evaluated.

- **24 of 24** last-pair classifications matched strict body comparisons on eight-bar charts redrawn from the same BRACBANK file. There were eight bullish, eight bearish and eight non-engulfing opposite-color pairs. The task used no trend requirement. It did not test finding a setup in an entire EcoSoft screenshot.
- **30 of 30** generated charts matched their generating class. Five examples each used double top, double bottom, head and shoulders, inverse head and shoulders, ascending triangle or random walk. They share simple templates, similar timing and varying noise. Even the random walks can contain coincidental shapes. These are easy examples of known forms.

**Real-world accuracy is unknown** for complex DSE charts, Wyckoff interpretation and harmonic identification. A credible test would freeze the rules and model, sample unseen tickers and periods with difficult negatives, and have two independent reviewers label the same charts without later prices. Record disagreement, misses, false alarms and abstentions by pattern, interval and model. Keep overlapping windows together. Report both the share of alerts reviewers agreed with and the share of expert examples the model found. Evaluate subsequent returns separately.

#### Replay

Use the repository Python environment with the charts extra. Set `FILE` to a saved `1D-5y.json` from a chart run. The original data stay outside Git. The SHA-256 of this particular input is `d1606de6a6c1aa9d3cec17ae4b838ac016b6e9fbd8be51256362bf11756025af`. A fresh capture will produce different counts. The optional real-data sheet needs eight eligible examples of each class.

```bash
.venv/bin/python benchmarks/dse_candles.py "$FILE"
.venv/bin/python benchmarks/dse_candles.py "$FILE" --seed 49310139 --sheet /tmp/daily.svg --guesses 'NNDUUD NNDNUD NNUDDU DUUUND'
.venv/bin/python benchmarks/chart_shapes.py 1989910440 /tmp/shapes.svg --guesses 'HBIBH NATAN NANIH NATTT IBHHA IBBTI'
```

For a new attempt choose fresh seeds and omit `--guesses` until answers are recorded. [Candle comparison](../../../benchmarks/dse_candles.py) uses U, D, N in the order above. [Generated charts](../../../benchmarks/chart_shapes.py) use T, B, H, I, A, N. The commands score submitted guesses. They do not invoke a model.

## Published benchmarks

| Study | What it measured | Why the number stays with the study |
| --- | --- | --- |
| [Zapranis and Tsinaslanidis, 2010](https://dl.acm.org/doi/10.5555/1886436.1886454) | 97.1% overall classification for head and shoulders on simulated series | The authors used a rule to label simulated training examples and tested on new simulations. |
| [Encoding candlesticks as images, 2020](https://link.springer.com/article/10.1186/s40854-020-00187-0) | 90.7% average classification accuracy on minute EUR/USD data for eight candle patterns plus an other class | The researchers used encoded numerical data, explicit labelling rules and a trained neural network. The other class was harder. |
| [Sonu, Thakur and Kumar, 2024](https://ieeexplore.ieee.org/document/10545693) | 86.1% mAP@50 for locating head and shoulders, its inverse and double tops and bottoms | This summarizes precision across detection thresholds with a 50% box overlap criterion. It is not the percentage of correct chart calls. |

[Lo, Mamaysky and Wang](https://www.nber.org/papers/w7613) show how to formalize geometric patterns and separately study subsequent returns on historical US stocks. [FinChart-Bench](https://arxiv.org/abs/2507.14823) addresses broader financial chart comprehension. Neither supplies a DSE score for this skill.

## What historical evaluation means

The skill keeps a notebook for each stock. It can save the chart, what looked promising, what would prove it wrong and what happened on a later review. The [review procedure](pattern-decisions.md#6-revisit-the-previous-claim) asks the next reviewer to revisit the call. No process automatically finds every past example of each pattern on every DSE stock and checks the result.

For example, a saved note might say a breakout needs a close above Tk 100. If the stock closes at Tk 102, the condition happened. A buyer might only get in at Tk 104 next session and lose money. Answering how often that happens requires a separate study with fixed entry and exit rules, missed fills, costs, corporate actions and a comparison against ordinary market moves. The existing trading strategy backtest cannot supply that answer for every guide entry.

## Specialist sources for the additional entries

The sources below supply definitions and terminology. Confirmation choices, competing explanations and DSE execution checks in the guide are local review conventions. No published success rates are used as trading rules.

- [Candle variants](../../../src/dse_ai_trading/guide/variants.md) follow the CandleScanner list above. Compare [one-candle](https://www.candlescanner.com/candlestick-patterns/one-candle-shooting-star/) and [two-candle](https://www.candlescanner.com/candlestick-patterns/two-candle-shooting-star/) shooting stars, [descending hawk](https://www.candlescanner.com/candlestick-patterns/descending-hawk/), [matching high](https://www.candlescanner.com/candlestick-patterns/matching-high/), [Tasuki line](https://www.candlescanner.com/candlestick-patterns/bullish-tasuki-line/), [last engulfing bottom](https://www.candlescanner.com/candlestick-patterns/last-engulfing-bottom/), [collapsing doji star](https://www.candlescanner.com/candlestick-patterns/collapsing-doji-star/) and the [ladder top convention](https://patternswizard.com/ladder-top-candlestick-pattern/).
- [Formations](../../../src/dse_ai_trading/guide/formations.md) draw from [Bulkowski's pattern index](https://thepatternsite.com/chartpatterns.html), including [Adam and Eve](https://thepatternsite.com/AdamEvePatterns.html), [three rising valleys](https://www.thepatternsite.com/3rv.html), [three falling peaks](https://thepatternsite.com/3fp.html), [inverted cup](https://www.thepatternsite.com/icup.html), [scallops](https://thepatternsite.com/ascscallop.html) and [broadening wedges](https://www.thepatternsite.com/abw.html). Compare the [StockCharts measured move](https://chartschool.stockcharts.com/table-of-contents/chart-analysis/chart-patterns/measured-move-bullish).
- [Wyckoff tutorial](https://chartschool.stockcharts.com/table-of-contents/market-analysis/wyckoff-analysis-articles/the-wyckoff-method-a-tutorial) supplies the phase sequence, tests without a spring and back-up after a break. [OBV](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/on-balance-volume-obv) and the [accumulation/distribution line](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/accumulation-distribution-line) summarize different aspects of volume. Neither identifies a buyer.
- [Fibonacci retracements](https://chartschool.stockcharts.com/table-of-contents/chart-analysis/chart-annotation-tools/fibonacci-retracements) and Scott Carney's [alternate AB=CD](https://harmonictrader.com/harmonic-patterns/alternate-abcd-pattern/), [alternate Bat](https://harmonictrader.com/harmonic-patterns/alternate-bat-pattern/), [Deep Crab](https://harmonictrader.com/harmonic-patterns/deep-crab-pattern/), [Shark](https://harmonictrader.com/harmonic-patterns/shark-pattern/) and [5-0](https://harmonictrader.com/harmonic-patterns/5-0/) explain the numerical conventions in [waves](../../../src/dse_ai_trading/guide/waves.md).
- Elliott Wave International describes [impulses](https://www.elliottwave.com/waveopedia/impulse/), [diagonals](https://www.elliottwave.com/waveopedia/elliott-wave-pattern-diagonals/), [truncation](https://www.elliottwave.com/waveopedia/truncation/), [corrections](https://www.elliottwave.com/waveopedia/corrective-waves/), [flats](https://www.elliottwave.com/waveopedia/flats/), [triangles](https://www.elliottwave.com/waveopedia/triangles/) and [combinations](https://www.elliottwave.com/waveopedia/combinations/). A proposed count remains subjective.
- [Signals](../../../src/dse_ai_trading/guide/signals.md) use StockCharts definitions for [RSI](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/relative-strength-index-rsi), [MACD histogram](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-indicators/macd-histogram), [Bollinger Bands](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-overlays/bollinger-bands), [Ichimoku](https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-overlays/ichimoku-cloud), [Kagi](https://chartschool.stockcharts.com/table-of-contents/chart-analysis/chart-types/kagi-charts) and [three line break](https://chartschool.stockcharts.com/table-of-contents/chart-analysis/chart-types/three-line-break-charts).
