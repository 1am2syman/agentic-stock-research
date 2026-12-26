# Myopia Controls, Guardrails & Operational Traps

Every guardrail below addresses a documented failure mode observed on DSE analyses (including traps exposed during our Dec 17, 2026 EIL forensic audit). Each trap lists the wrong move, why it fails, and the enforced control.

## 1. Short-History Indicator Distortion (`MYOPIA_SHORT_HISTORY`)
- **Wrong:** Calculating indicators on 50–60 daily bars.
- **Why it fails:** Doubly-smoothed Wilder `ADX(14)` needs >100 bars to converge (51 bars inflated EIL's ADX from `35.42` to `44.45`), `SMA(200)` disappears completely, and multi-year 2021–2025 distribution walls vanish from sight.
- **Correct:** Enforce `MIN_CONVERGED_BARS = 250` and backfill `1,500` daily bars (IPO-to-present) into `ohlcv_1d.csv`. Handle DSE's 2022–2024 floor-price freeze bars by setting `DX = 0.0` (never `NaN`) when `+DI + -DI == 0`.

## 2. Fake "Previous 52-Week High" Artifact (`MYOPIA_FAKE_52W_BREAKOUT`)
- **Wrong:** Scraping a summary widget's "52-week high" during Day 5–6 of a parabolic rally and calling it major structural breakout support.
- **Why it fails:** On Day 6 of a vertical run, the "52-week high" is simply yesterday's intraday wick (e.g., EIL's Dec 14 high `৳41.00`, whereas the genuine pre-rally 52-week ceiling was `৳35.80` on 11 Aug 2026). Treating a 1-day wick as major support induces false confidence.
- **Correct:** `compute_structure()` separates `rolling_52w_high` from `pre_impulse_52w_high` (excluding the active `>= 15%` rally burst) and emits `MYOPIA_FAKE_52W_BREAKOUT` whenever they diverge by `> 3%`.

## 3. Invisible Overhead Breakdown Floors (`OVERHEAD_BROKEN_FLOOR`)
- **Wrong:** Labeling prices above a 52-week high as "blue sky / psychological resistance only."
- **Why it fails:** On DSE, stocks frequently trade 40–65% below 2-year peaks; broken multi-month support floors (e.g., EIL's 9-month `৳42.80–44.00` floor from Sep 2024–Jun 2025) trap >2–4× free float of holders waiting to break even.
- **Correct:** Always compute pre-rally volume-by-price buckets above spot expressed in **free-float multiples (`× Float`)** plus multi-month broken floor shelves. Scale out 50% of remaining shares into that shelf.

### Weekly catch-up and breakout screens

1. **Classify before ranking.** Rebuild adjusted weekly candles from daily bars and flag partial weeks. Trace the base, prior run, correction and recovery. A small gain since a common date can hide a completed rally and retracement. Map the first supply zone from repeated weekly closes, rejection wicks and broken support. Compare room to its near edge with downside to structural invalidation. Keep names already testing supply on a separate breakout watch, even with strong momentum. Return no catch-up picks if none qualify.
2. **Test competing readings.** Compare successive pullbacks, relative strength versus peers and DSEX, and price progress per unit of volume at the same stage of earlier runs. State what would distinguish absorption from rejection. At a DSE circuit limit, check OST five-minute bars for time pinned and failed dips. Executed volume alone cannot reveal queued demand or prove seller exhaustion.
3. **Match the event.** Compare a return to a prior high after a drawdown with earlier returns to resistance. Starting a week earlier at the base credits the signal with gains already earned. Define the zone and horizon using information available at the signal. Count intraperiod breaches and end-of-horizon closes above the zone separately. Measure returns from the next tradable entry after any required confirmation and report sample size and distinct signal dates.

## 4. Two-Month Shareholding Blindness (`MYOPIA_SHORT_SHAREHOLDING_WINDOW`)
- **Wrong:** Comparing only last month vs this month (`3.17% → 3.15%`) and concluding "neutral / no institutional activity."
- **Why it fails:** Misses multi-quarter institutional liquidation (e.g., EIL institutions dumped from `14.34%` in Jun 2024 down to `3.15%` in Nov 2026 — 2nd percentile of peers).
- **Correct:** Audit `12–36` months of monthly shareholding, compute `delta_from_peak_pp`, flag `INSTITUTIONAL_EXODUS_DETECTED` when institutional stake falls `>= 4 pp` from peak, and verify live Block Market presence.

## 5. Coarse Sector Lumping
- **Wrong:** Comparing a General (Non-Life) Insurer against all 58 Insurance tickers including 15 Life Insurers, or lumping Conventional and Islamic Banks together.
- **Why it fails:** Life insurers and distressed Islamic banks have completely different balance sheets, valuation multiples, and intraday drivers, distorting peer medians and rotation signals.
- **Correct:** `classify_sub_sector()` splits sub-sectors cleanly before computing peer medians, green/red rotation, and percentile ranks.

## 6. Ignoring Effective-Dated BSEC Margin Rules (Aug 2026) & Bangladesh Bank Dividend Circulars
- **Wrong:** Setting speculative upside targets without checking statutory ceilings, conflating FY audited EPS with statutory TTM EPS, or recommending a Commercial Bank without checking NPL/provisioning/capital rules.
- **Why it fails:**
  - Under **BSEC Consolidated Margin Rules (20 Aug 2026, Rules 10–11)**, Category G/N/Z, going-concern qualified, or suspended securities are barred from margin; main-board equities lose margin eligibility when **closing Trailing 4-Quarter (TTM) P/E > 40×** (`40 × ৳1.24 = ৳49.60` for EIL; `40 × ৳1.18 = ৳47.20` audited FY cap is tracked separately as a conservative valuation ceiling); and **Listed Life Insurers** are governed by **P/B ≤ 3.0×** and positive NAV.
  - Under **Bangladesh Bank DOS Circular 01 (13 Mar 2025)**, commercial banks whose classified loan/investment ratio **exceeds `10.00%`** (`> 10%`), or which carry provisioning shortfalls/deferrals or inadequate CRAR, face cash-dividend bans. Under **BB SPCD Circular 06 (23 May 2026)**, for FY ending 31 Dec 2026+, banks with `< ৳2,000 Cr` paid-up capital cannot pay cash dividends and eligible banks are capped at `50%` cash share.
- **Correct:** `compute_regulatory_profile()` enforces all effective-dated BSEC and BB rules on unrounded ratios, separates statutory TTM vs conservative audited ceilings, and restricts bank checks strictly to commercial banks (excluding investment brokers like `ICB`).

## 7. Tight Sub-ATR Stop Whipsaws on Light Volume
- **Wrong:** Tightening a runner's intraday stop to `< 0.8× ATR` (`-2.5% to -3%`) after already booking 50% profit.
- **Why it fails:** Across 5 years of DSE General Insurance parabolic bursts (`N=106`, unified 250-bar warm-up, 21-session non-overlap cooldown, net of `0.25%` one-way exit cost), `46.2%` reach Target 1 before stopping (`64.2%` any-touch), yet tight `0.75× ATR` intraday stops get whipsawed (`-0.15%` median; `-1.15%` in extreme `6d >= +30%, RSI >= 82` bursts, `N=22`) versus `+0.90%` median (`+0.23%` in extreme bursts) for `50% exit + 25% scale + 1.5× ATR closing trail`.
- **Correct:** Correlate price dips with **volume pace** and **sector rotation**. Hold light-volume breathers above the structural closing safety line; exit 100% immediately only on heavy-volume breaks, sector rollovers, or closing breaches.

## 8. Low-Sample Statistical Dishonesty (`BACKTEST_LOW_SAMPLE_SIZE`)
- **Wrong:** Presenting a 4-event or 8-event historical hit rate ("88% win rate!") as high-confidence proof, or conflating any-touch target probability with first-touch trade success.
- **Why it fails:** Multiple-testing noise on small DSE samples collapses out-of-sample, and reporting any-touch target probability masks episodes that breached the stop first.
- **Correct:** `run_regime_backtest()` enforces `250`-bar warm-up, strips floor-price freeze sessions (`10d range < 0.8%`), deducts `0.25%` one-way exit cost on exit-strategy simulations (`0.50%` round-trip on live blended P&L), enforces `>= 21`-session liquidation-aware cooldowns, reports opening-price-aware first-touch probabilities and true peak-to-trough MaxDD vs MAE, and fires `BACKTEST_LOW_SAMPLE_SIZE` whenever `N < 15`.

## 9. Split / Bonus-Share Memory Poisoning (`OHLCV_SPLIT_RESTATEMENT_NEEDS_FULL_REFRESH` / `OHLCV_SPLIT_RESTATEMENT_REPLACED`)
- **Wrong:** Blindly appending new split-adjusted bars onto old unadjusted cached bars after a DSE stock dividend or rights issue.
- **Why it fails:** Creates a fake cliff in cached OHLCV that corrupts RSI, ATR, and support shelves.
- **Correct:** `MemoryStore.merge_ohlcv_1d()` checks finalized overlapping closes (including single-bar overlaps and disjoint boundaries); any `> 1%` shift during a partial pull refuses splicing (`OHLCV_SPLIT_RESTATEMENT_NEEDS_FULL_REFRESH`), prompting automatic full 1,500-bar replacement (`OHLCV_SPLIT_RESTATEMENT_REPLACED`) under an exclusive per-ticker file lock.

## 10. Mandatory Operational Caveats (Include in Every Deep Report)
- **Feed Delay:** Anonymous TradingView snapshots/history are delayed ~2–15 minutes; use LankaBD / broker OMS live depth before placing intraday limit orders.
- **No Guaranteed Server-Side Trailing Stops:** DSE retail OMS terminals generally require manual/limit order execution; gap-downs or lower-circuit locks (`-3%` to `-10%`) can prevent fills at exact target prices.
- **Settlement & Margin:** Main-board Category A/B settle `T+2`; Category Z settles `T+3` with cash-netting restrictions and zero margin eligibility.
- **Sanctioned Access Only:** Never solve CAPTCHAs or bypass anti-bot controls (`TS*` cookies / Cloudflare Turnstile) with forged headers or stealth scripts.
