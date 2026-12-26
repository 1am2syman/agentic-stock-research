# Sector-Specific Primary Filing Forensics & LankaBD Workflow

Surface ratios (`P/E`, `P/B`, `headline EPS`, `headline NAV`) routinely conceal fatal DSE accounting distortions. Audit the primary quarterly/annual financial statements once per quarter, then persist verified facts into `$DSE_MEMORY_DIR/tickers/<TICKER>/forensic_ledger.json` via `dse-trade enrich` so the same PDF never needs to be re-read until the next quarter drops.

## Sanctioned LankaBD Harvest Workflow (When `FORENSIC_LEDGER_MISSING` or New Quarter Drops)
1. Get canonical URLs: `dse-trade lankabd <TICKER>`.
2. Open `https://www.lankabd.com/Company/Search?searchText=<TICKER>` in `agent-browser` (using a dedicated `--session` name).
3. Inspect:
   - **Live Header & Market Depth:** Zero-delay LTP, official turnover/volume (`VWAP = turnover / volume`), trade count (`avg ticket = turnover / trades` — `< ৳50k` indicates retail-dominated flow).
   - **Block Market (`https://www.lankabd.com/Home/BlockMarket`):** Confirm whether institutional/HNI block crosses are occurring in this ticker or rotating into higher-category peers.
   - **Financial Statement Tab (6-Year Summary):** Check multi-year trend of core operating profit, PAT, Cash/FDRs, and audited `NOCFPS`.
   - **Financial Report Tab (`Quarterly Report` / `Annual Report`):** Download the latest official quarterly PDF (`Uploads/Reports/*<TICKER>*.pdf`) and read its Balance Sheet, Profit & Loss, Cash Flow, and key Notes.
   - **Shareholding Pattern & Market Announcements:** Record latest monthly mix and confirm whether any fresh PSI justifies the price move.
4. Persist every material finding with `dse-trade enrich <TICKER> ...` and cite exact filing period + page numbers.

---

## Sector Forensic Checklists

### 1. General (Non-Life) Insurance
- **Core Underwriting vs. Non-Operating Income:** Inspect the *Consolidated Insurance Revenue Account* (`Profit/(Loss) transferred from Revenue Account`). Separate actual underwriting profit from FDR interest, T-bond income, and stock-market gains/losses. Flag if core underwriting is shrinking or negative.
- **Claims Surge vs. Zero-Commission Windfall:** Compare Net Premium YoY, Net Claims Incurred YoY, and Paid vs. Outstanding Claims. Check whether rising claims wiped out IDRA's 2026 agency-commission savings.
- **Stock-Portfolio Mark-to-Market (`Unrealized Gain/(Loss) on Revaluation of Share`):** Check the cost vs. fair value of listed share holdings. Note both Q3 drag and potential Q4 reversal if DSE rallied into Dec 31.
- **NOCFPS Cash-Flow Quality:** Compare *Cash collected from premiums* YoY and *Change in Outstanding Claims* in the Cash Flow Reconciliation Note. Rising NOCFPS driven solely by unpaid outstanding claims is temporary working-capital deferral, not operational growth.
- **Tangible NAV & ROE Hurdle:** Subtract *Revaluation Surplus* (property revaluations) from Total Equity to get `tangible_nav_ex_reval`. Compare annualized `ROE` against Bangladesh's ~11.5–12.0% 1Y T-Bill/T-Bond yield.
- **Governance & Related-Party Note (`IAS-24`):** Inspect related-party premium list and Board group affiliations (useful for recognizing DSE low-float momentum/reversion DNA).

### 2. Commercial Banks (Conventional & Islamic)
- **Bangladesh Bank DOS Circular 01 (13 Mar 2025) — Mandatory Dividend Eligibility Checks:**
  - Classified loan/investment ratio (`NPL %`) **must not exceed `10.00%`** (`NPL > 10.00%` triggers `BANK_NPL_CLIFF_BREACHED`, hard cash-dividend ban).
  - `8.00% <= NPL <= 10.00%`: Caution zone (`BANK_NPL_NEAR_CLIFF`) — blocks fresh automated buys (`NO_POSITION_WAIT_PULLBACK`) until NPL trends below 8% and full provisioning/CRAR/paid-up prerequisites are verified clean.
  - Check **provision shortfall**, **provisioning deferral**, and **post-dividend CRAR / Tier-1 adequacy** (`--bank-provision-shortfall`, `--bank-provision-deferral`, `--bank-crar-adequate`).
- **Bangladesh Bank SPCD Circular 06 (23 May 2026, FY ending 31 Dec 2026+):**
  - Paid-up capital below **৳2,000 Cr** bars cash dividends (`--bank-paid-up-cr`); eligible banks may distribute at most **50%** of declared total dividend in cash.
- **Credit Rating & Deposit Quality:** Distinguish `AAA` / clean `AA+` franchises from stressed merged/liquidity-supported banks; check ADR and Net Interest Margin vs Treasury bond income reliance.

### 2b. Life Insurance, NBFIs & Mutual Funds
- **Life Insurance:** Under BSEC Margin Rules (Aug 2026), statutory margin eligibility uses **P/B <= 3.0×** and positive NAV (not `40×` P/E). Verify actuarial valuation surplus, Life Fund growth, claim-settlement ratio, and management expense ratio.
- **Financial Institutions (NBFI / Investment Corp, e.g., `IDLC`, `LANKABAFIN`, `ICB`, `MIDASFIN`):** Do NOT apply commercial bank NPL circulars blindly — check NBFI asset classification, deposit repayment obligations, funding concentration, provisioning, and CAR.
- **Mutual Funds:** Verify NAV at market vs cost, market-price discount to NAV, distributable income, expense ratio, and fund maturity/redemption timeline.

### 3. State Fuel / High-FDR Cash-Rich Companies
- **Auditor *Emphasis of Matters* on Stuck FDRs:** Check whether cash/FDR balances are trapped in distressed, restructured, or liquidity-frozen banks/NBFIs.
- **Operating Margin vs. Net Margin (Rate-Cut Contradiction):** Measure how much of Net Profit comes from non-operating FDR interest rather than core operations; test sensitivity to Bangladesh Bank rate cuts.

### 4. Non-Financial Industrials (Pharma, Steel, Cement, Textiles, Power, Telecom)
- **Leverage & Solvency:** Audit `Debt / Equity`, `Net Debt / EBITDA`, `Interest Coverage`, `Current Ratio`, and `Free Cash Flow (FCF)`.
- **Hidden Quasi-Debt & Dilution:** Check convertible/redeemable preference shares, zero-coupon bonds, and Government *Share Money Deposit (SMD)* pending equity conversion.
- **Cash Conversion (`NOCFPS / EPS`):** Persistent `NOCFPS < EPS` over 2+ years signals receivable bloat or inventory buildup.
- **Regulatory / Litigation Overhangs:** Check BPDB/BTRC/NBR disputes, gas/FX cost shocks, and BSEC/court governance actions.
- **ROIC vs. 1Y T-Bill:** Compounders must earn `ROIC > 1Y T-Bill` (`~11.5–12%`); below-hurdle businesses trading above tangible book are strictly tactical momentum trades.
