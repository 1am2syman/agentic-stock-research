# Research record through 28 December 2026

Historical technical research used 349 paired names, static membership and sector mapping. Portfolios run from 2017 through 27 December 2026. The 28 December close initialized forward accounts. Historical periods were repeatedly inspected. No historical split is independent forward evidence. Data adjustments, suspended names, changing boards and survivorship limit transfer. No real orders were sent.

## Decision trail

Paths below are relative to the private engine. Module names refer to src/dse_ai_trading/research/edge. Preserve the vintage of each result. The original protocols in phase3 through phase13 record hypotheses before their corresponding comparisons.

| Phase | Research and decision | Evidence to inspect |
|---|---|---|
| 1 | Six setups crossed with ten exits, prior completed trades for annual selection and both feed directions. Accumulation with a weighted exit was a research candidate. The adjusted lower bound was negative. | final/lock.json, reverse/lock.json, final/ranking.csv |
| 2 | Refined accumulation with absorption, tight volume, relative strength and confirmation. Carry the common base into matched comparisons. | accumulation/index.html, filters.py |
| 3 | Compare pairs of filters, rank and trailing exit. Seal the model, inputs and close journal. | phase3/results/plan.json, primary/comparison.csv under results |
| 4 | Enforce maturity, delayed cash reuse, costs and matched intraday availability. A decision at the close cannot sell retrospectively. | phase4/results/primary/intraday.csv, phase4_run.py |
| 5 | Compare holding horizons, retests and large moves. Separate retrospective high potential from earned profit. | phase5/results/primary/summary.csv |
| 6 | Study contraction plus relative strength, sizing and losses before maturity. Retain earlier-year training and independent legacy paper accounts. | phase6/primary/risk_inputs.csv, phase6/paper |
| 7 | Compare turnover, OBV, contraction, money flow, sector strength, risk and spring recoveries. Carry sizing and correlation controls forward. | phase7/primary/summary.csv |
| 8 | Compare early reductions, invalidation and conditional extensions. Carry X2 and support-based E7 into stress testing. | phase8/primary/summary.csv, phase8_forward.py |
| 9 | Test robustness to timing, issuer, sector, signal year, attribution and locked cash. Treat immediately available yield as hypothetical. | phase9/primary/robust.csv, phase9_cash.py |
| 10 | Restore exceptional DSEX sessions and rebuild on EcoSoftBD only. Prior liquidity is an estimate. Delayed execution differs from delayed credit. | phase10/verified/execution.csv, breadth.csv in that folder |
| 11 | Seven styles and overlapping upside labels. Current screens use only observable features. Time, cash and slots can change later entries. | phase11/signals.csv, results.csv and fixed_summary.csv |
| 12 | Compare profit protection, idle cash, bills, fallback breakouts and intraday windows. Keep X2, P3 and P5 separate. | phase12/results.csv, isolated.csv, rallies.csv, windows.csv |
| 13 | Compare 11 variants × 3 accounts × 3 execution cases. Freeze tuning and observe future depth. | phase13/results.csv, paired.csv, stops.csv, protocol.txt and paper/ |

## Findings worth retaining

Annualized growth and peak-to-trough loss in percent, idle cash. Base uses T+2 and 10 bp impact each side. Severe uses T+3 with 50 bp. Delay adds three exit sessions under base costs. Fees are 0.4% per side throughout.

| Rule | Base growth | Base drawdown | Severe growth | Delay growth |
|---|---:|---:|---:|---:|
| X2 | 6.50 | 14.28 | 5.14 | 0.94 |
| P3 | 9.81 | 14.26 | 6.67 | 2.02 |
| P5 | 9.16 | 13.54 | 7.33 | 0.51 |
| P3 half allocation in weak breadth | 9.59 | 8.30 | 7.46 | 4.51 |
| P3 single retry | 10.47 | 14.55 | 7.36 | 3.92 |
| P3 fixed risk sizing | 9.13 | 9.81 | 6.41 | 3.21 |

- Across 265 identical entries and sizes, P3 added ৳140,832 versus X2. Removing 2026 entries leaves ৳8,647. Five trades explain 94.2% of the advantage. P5 added ৳41,153 and loses ৳21,212 excluding 2026. Portfolio differences also include later cash and slot changes.
- Only 18 of 122 eligible X2 stop exits regained entry on a close in ten subsequent sessions. One ৳50,982 winner exceeded combined net profit from 14 P3 retries. Keep automatic retry disabled. Structural and two-ATR stops increased P3 drawdown to 16.17% and 18.01%.
- Halving allocations below 50% positive breadth reduced drawdown across all three accounts. Preserve as an exploratory observation. It is outside the current protocol. P3 scaling into winners returned 7.14%, and one-per-sector returned 4.66%. Neither justified replacement.
- P5 plus fallback breakouts returned 7.58% with 24.04% drawdown. P3 with hypothetical 4% immediately available interest returned 12.93%. Access terms are unverified. Bill timing, historical yield publication and fee accounting introduce additional uncertainty.
- The 655 non-overlapping 50% upside windows were identified with hindsight. Across 475 prior-signal stock-days, 118 of 407 usable opening five-minute bars showed ৳100k capacity at 5% of estimated turnover. Missing or conflicting bars are unknown. Executability requires separate evidence.

None of the 99 Phase 13 cases met 15% annualized growth. Preserve the original criteria of ≥15% growth, ≤15% drawdown, profit factor ≥1.5, Calmar ≥1 and ≥70% positive years. Revisit only with genuinely new evidence. For operational review use [workflows](workflows.md).
