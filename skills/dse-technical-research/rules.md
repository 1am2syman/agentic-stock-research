# Interpreting the numbers

## Seven watchlists

The current screen reuses phase11.features on DSEX-aligned daily bars with restored special sessions. Relative volume divides current volume by the previous 20-session mean. Support and resistance are the prior 20-session low and high. ATR here averages 14 true ranges. Relative strength is 20-session return minus DSEX return, in percentage points. Breadth counts strictly positive returns among stocks with both endpoints. Missing bars stay missing.

Require 20 complete closes, ≥18 nonflat positive-volume sessions, median close × volume ≥৳7m and capacity of at least ৳100k at 5% of the 20-session tenth percentile share volume. The daily command also requires a positive ATR and current volume and range. The rank is liquidity, with alphabetical ties. It does not predict profit.

| Setup | Evidence required | Conditional plan |
|---|---|---|
| Range | 7–25% prior channel, green candle in bottom quarter | Reclaim support, invalidate half ATR below, aim for resistance |
| Recovery | Undercut support and close above it and the open, relative volume ≥1 | Retest support, invalidate 0.1 below signal low, aim for resistance |
| Momentum | Gain over 10%, ahead of DSEX, close > SMA20 > SMA50, relative volume ≥1 | Close above resistance, one ATR risk, 2.5 ATR objective |
| Breakout | Close above resistance on ≥1.5× volume | Retest and reclaim resistance, half ATR risk, two ATR objective |
| Accumulation | Channel narrower than 12%, ten-day signed volume fraction >20%, five-day volume below 70% of preceding 15 | Close above resistance, one ATR risk, 2.5 ATR objective |
| Rotation | At least three peers, group lagging DSEX with improving five-session breadth, stock ahead of peers with positive volume flow | Close above high, invalidate 0.1 below low, 2.5 ATR objective |
| Pullback | Rising SMA20 above SMA50, green candle tests and closes above SMA20 | Hold SMA20, invalidate half ATR below lower of low and average, aim for resistance |

Regime checks run in order. Thin means under 25% breadth. Bear requires DSEX below −3% and breadth under 45%. Bull requires above +3% and at least 60%. Rebound requires a negative index return with breadth rising over ten points in five sessions. Weakening means a positive return with breadth under 45%. Sideways is within ±2%. Remaining markets are selective.

Plans are scenario estimates rounded to 0.1 taka. Confirm permitted ticks and recalculate after gaps. Quantity floors the smallest of 10% of capital including purchase costs, 0.5% of capital divided by modeled loss per share, and 5% of the volume quantile. Buy and sale factors are 1.005004 and 0.995004. Gaps, locks or absent buyers can exceed the illustrated risk. Never add independent share estimates across a portfolio without checking available cash and correlation.

## Frozen accounts

These use the earlier accumulation definition in signals.py and quality.py. C+R requires contraction of five-bar mean volume below 80% of the preceding 15 and exact 20-session outperformance of DSEX. The base compresses under prior resistance. Eligible median turnover must reach ৳7m. Rank by mean percentile of OBV balance and lower forecast pre-maturity loss risk. The forecast uses the frozen training file restricted to earlier years. Break ties by value then symbol. Incomplete inputs halt nomination.

Each starts with ৳1m idle cash. Up to five positions and one nomination per day. Position budget is the minimum of available cash, 15% of NAV and 1% of turnover, halving the NAV cap at a 10% drawdown. For each holding require ≥40 common return observations across 60 sessions and correlation below 0.70. Repeated tickers are excluded.

At 10:01 Dhaka check the previous sealed nominations and pending exits. Require prior-session range and capacity, visible depth on both sides, noncrossed prices, usable timestamps, and agreement with the recorded opening price. Model a whole-size ladder sweep and at least 10 bp adverse movement from open, then charge 0.4% each side. Both opening and simulated purchase prices must be within ±3% of signal close. Missing entry liquidity skips the purchase. Missing eligible exit liquidity defers the sale. The feed sometimes labels Dhaka wall time as UTC. The collector retains the original timestamp and checks both interpretations. Queue priority, actual fill and broker availability remain unknown.

X2 uses a −5% closing trigger. At T+20 extend the 30-session maximum to 40 when five-session excess return is positive and improving versus five sessions earlier. Count entry as session one. P3 and P5 also trigger liquidation on a close at or below +1.2% after a peak close of at least +3% or +5% respectively. Neither trigger guarantees the exit price. Sale eligibility and reuse of proceeds each use two subsequent index sessions as a proxy. Check [settlement evidence](../../docs/dse-maturity.md) before discussing actual availability.
