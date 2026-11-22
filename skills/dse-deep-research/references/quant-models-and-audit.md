# Quantitative Models, Balance-Sheet Scan & 10-Point Adversarial Red-Team Spec

## 1. TradingView 27-Column Bangladesh Balance-Sheet Solvency Scan (Literal POST Payload)

Direct `dsebd.org` HTML scraping frequently fails or times out, and EcoSoftBD omits balance-sheet debt, preference shares, EBITDA, FCF, and ROIC. Fetch all ~382 DSE stocks in one keyless request:

- **Endpoint:** `POST https://scanner.tradingview.com/bangladesh/scan`
- **Headers:** `Content-Type: application/json`, `User-Agent: Mozilla/5.0`
- **Exact JSON Body:**
```json
{
  "filter": [{"left": "exchange", "operation": "equal", "right": "DSEBD"}],
  "options": {"lang": "en"},
  "symbols": {"query": {"types": []}},
  "columns": [
    "name", "close", "market_cap_basic",
    "total_debt", "total_debt_fq", "long_term_debt_fq", "short_term_debt_fq",
    "debt_to_equity", "debt_to_equity_fq", "net_debt", "cash_n_short_term_invest_fq",
    "total_assets_fq", "total_liabilities_fq", "total_current_assets_fq", "total_current_liabilities_fq",
    "current_ratio", "quick_ratio",
    "ebitda_ttm", "free_cash_flow_ttm", "cash_f_operating_activities_ttm",
    "return_on_invested_capital", "return_on_equity",
    "gross_margin", "operating_margin", "net_margin", "pretax_margin",
    "interest_coverage_ttm"
  ],
  "sort": {"sortBy": "market_cap_basic", "sortOrder": "desc"},
  "range": [0, 500]
}
```
- **Unit conversions:** Convert all BDT raw columns to **Crore BDT** by dividing by `1e7`.
- **Derived ratios:**
  - `ev_cr = market_cap_basic_cr + net_debt_cr`
  - `ev_ebitda = ev_cr / ebitda_ttm_cr` (when `ebitda_ttm_cr > 0`)
  - `fcf_yld_pct = free_cash_flow_ttm_cr / market_cap_basic_cr * 100` (ignore industrial FCF for Banks)
  - `net_debt_ebitda = net_debt_cr / ebitda_ttm_cr`

---

## 2. Walk-Forward Dividend Projection Framework (7 Components)

Implemented in `scripts/dividend_projection_model.py`:
1. **8-Year History Cleanup:** Filter `Year >= 2010`, drop `0%` EGM marks, combine interim + final cash payouts into total annual `cash_pct` and `stock_pct`.
2. **Quarterly Seasonality Adjustment:** Compute each company's 3–4 year empirical share of full-year EPS earned by Q1 / Q2 / Q3, shrunk `70/30` toward uniform `(0.25 / 0.50 / 0.75)`. Compute `seasonal_eps = cum_q_eps / shrunk_weight` and `naive_eps_bias_pct = (naive_ann_eps / seasonal_eps - 1) * 100`. Flag `+25%` biases as seasonality traps and `-15%` biases as understated gems.
3. **8-Year Valuation Discount:** Compare `pe_seasonal = ltp / seasonal_eps` against the company's own 8-year median year-end P/E (`pe_disc_vs_8y_pct`) and compute 5-year NAV CAGR.
4. **Policy Regime Classification:** `Bank_BB_Capped`, `Progressive_Cash`, `MNC/HighPayout`, `State_Fuel`, or `Hybrid_Cash_Bonus`.
5. **Lintner Partial-Adjustment + BB Bank Caps:** Blend target payout (`seasonal_eps * median_3y_payout`) with sticky prior-year cash dividend; enforce Bangladesh Bank capital/retention caps on banks.
6. **Cash-Flow Stress Haircut (`NOCFPS`):** Parse `NOCFPS` from EcoSoftBD AGM/News text; haircut Bear/Base dividend projections whenever `NOCFPS < 0` or `NOCFPS < cash_div_bdt`.
7. **Out-of-Sample Walk-Forward Backtest (`FY2022–FY2025`):** Predict each year strictly using prior-year data only; report `n`, `R²`, `MAE`, and `% within Bear–Bull band` versus Naive Last-Dividend and Naive Payout baselines.

---

## 3. Empirical Backtest Design Rules (Zero Lookahead, Floor-Price Hygiene)

- **Friction:** Deduct `0.50%` round-trip cost (`RT_COST = 0.005`) on every trade.
- **DSE Floor-Price Filter:** Mark any session inactive if its 10-day high-low range `< 0.8%` or volume/turnover collapses; always report **Full 5Y** AND **Post-Floor (`>= 2024-02-01`)** separately.
- **Point-in-Time Discipline:**
  - Fundamentals available `Nov 15` (June year-ends) / `May 15` (Dec year-ends).
  - Trading signals enter at `next_open` (`i + 1`).
  - **Post-Dividend Bull Filter (`BT-5b`):** When entering at `p_t4` (Day 5 close = `post.index[4]`), evaluate `dsex["bull_regime"].asof(post.index[4])` — **NEVER `post.index[5]`** (1-day lookahead bug).
- **Mandatory Statistical Tests (`scipy.stats.ttest_1samp`):** Report `n`, `mean`, `10% trimmed mean`, `median`, `win%`, `Profit Factor`, `t-stat`, `p-value`, AND **Excess Alpha vs DSEX** (`net_ret - dsex_ret`) on every sleeve.

---

## 4. Mandatory 10-Point Adversarial Red-Team Audit Checklist

Run this on **EVERY** candidate across **ALL 6 SLEEVES** — never exempt Sleeves 1–5 from balance-sheet or governance checks:

| # | Red-Team Gate | Trigger / Failure Threshold | Mandatory Action |
| :---: | :--- | :--- | :--- |
| 1 | **Industrial Leverage (`D/E` & `ND/EBITDA`)** | Non-bank `D/E > 0.25×` (Sleeve 6) or `D/E > 1.0×` / `ND/EBITDA > 2.8×` (Sleeves 1–5) | **Disqualify** from Sleeve 6; cap tactical Sleeve 1–5 positions `≤ 10%` only if self-funded by strong FCF (`>12%`) & `ROIC > 12%`. |
| 2 | **Free Cash Flow & Cash Conversion** | Negative TTM `FCF` (non-bank) OR `NOCFPS < 0` OR `NOCFPS / EPS < 0.40` | **Disqualify** negative-FCF / negative-NOCFPS stocks (`PADMAOIL`, `IBNSINA`, `APEXFOOT`, `BSRMLTD`, `MATINSPINN`, `JAMUNAOIL`). |
| 3 | **ROIC vs Risk-Free Hurdle** | Non-bank `ROIC < 1Y BD T-Bill yield (~8.5%)` | **Disqualify** from Multi-Baggers (`RENATA 7.98%`, `DOREENPWR 6.72%`). |
| 4 | **Quasi-Debt & Share Dilution (Web Check)** | Convertible/redeemable preference shares, zero-coupon bonds, GoB share-money-deposit conversions, serial `≥10%` annual stock bonuses | Include quasi-debt in solvency verdict (`RENATA` Tk 540 Cr pref/bonds → Disqualify); value SMD-affected companies strictly on Diluted EPS & disclose (`BSCPLC`). |
| 5 | **Paper Revaluation Surplus Check** | Check EcoSoftBD `Remark` field for `Revaluation Reserve / Surplus` as `%` of `ReserveAndSurplusMN` | **Disqualify** if paper revaluation accounts for `> 50%` of reserves (`SONALIPAPR 94.7%`); disclose when `> 20%`. |
| 6 | **Bank 10% NPL Cliff (Web Check)** | Bangladesh Bank bans dividends when `NPL > 10%` or provision shortfall exists | Verify exact NPL % + credit rating (`AAA` vs `AA+`). **Disqualify** banks `≥ 9%` NPL with insider selling (`JAMUNABANK 9.06%`); cap `8–9%` NPL banks at `≤ 4–5%` (`NCCBANK 8.31%`). |
| 7 | **Non-Operating FDR Dependence & Rate Contradiction** | `net_margin > operating_margin * 1.25` (e.g., state oil distributors) | Check auditor *Emphasis of Matters* for FDRs stuck in distressed/merged banks AND test macro consistency (falling rates hurt FDR earners). Demote from core income (`PADMAOIL` disqualified; `MPETROLEUM` tactical swing only). |
| 8 | **3-Year Insider / Institutional Distribution** | Check `ShareHoldings[]` oldest vs newest: who sold, and did **Institutions/Foreigners** or **Retail Public** buy? | **Disqualify** when Directors/Institutions dump into Public (`JAMUNABANK +11.8%` public, `PRAGATIINS`, `SPCL`); distinguish institutional block transfers (`OLYMPIC`: Dir `-7.3%`, Inst+Fgn `+6.4%` → disclose & cap). |
| 9 | **Liquidity & Slippage Gate** | 20-day avg turnover `< Tk 0.35 Cr/d` (disqualify for active trading) or `< Tk 1.0 Cr/d` (cap size `≤ 5–7%`, limit orders only) | Disqualify ultra-thin trading setups (`KOHINOOR 0.29 Cr/d`); cap `UPGDCL (0.56)`, `OLYMPIC (0.67)`, hold `BSCPLC (0.37)` on patient watchlist. |
| 10 | **Statistical & Portfolio Guardrails** | Backtest `N < 15` (small-sample selection bias), non-significant alpha (`p > 0.10`), or Banking weight `> 35%` | Strip overfit `N=3` range claims; label non-significant alpha strategies honestly as *entry-timing aids*; enforce **Total Banking ≤ 35%** and compute post-floor portfolio return, max DD, beta, and avg pairwise correlation. |
| 11 | **Platinum 2× Multi-Bagger Underwriting Gate** | Any Sleeve 6 candidate where `Proj_EPS_24M_to_30M × Realistic_8Y_Median_PE < 2.0 × LTP`, OR where 3Y EPS CAGR `<= 0%`, OR where stock ALREADY ran `> 100%` off its 2Y low without matching earnings expansion | **NEVER pad Sleeve 6 to fill a quota!** Require an explicit printed `EPS × P/E = 2×` valuation bridge on every Sleeve 6 row. If only 2–3 DSE stocks genuinely clear `≥ +100%` fundamental upside, publish ONLY those 2–3 and honestly reclassify `+35%–60%` clean businesses as *Defensive Compounders / Diversifiers*. |
