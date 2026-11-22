#!/usr/bin/env python3
"""
Build the Adversarially Audited Investor HTML Dossier for Dhaka Stock Exchange (DSE)
written in clear, natural investor language (zero cryptic analyst jargon) while keeping
every hard balance-sheet, NPL, free-cash-flow, governance, and statistical proof intact.
"""
import json, os
import numpy as np
import pandas as pd

import argparse as _argparse, os as _os
_ap = _argparse.ArgumentParser(add_help=True)
_ap.add_argument("--workdir", default=_os.environ.get("WORKDIR", _os.getcwd()), help="Research working directory")
_ap.add_argument("--art-dir", default="", help="Optional artifact directory for chart copies")
_ap.add_argument("--session", default="dse", help="agent-browser session name")
_args, _ = _ap.parse_known_args()
_WORKDIR = _os.path.abspath(_args.workdir)
_ART_DIR = _os.path.abspath(_args.art_dir) if _args.art_dir else ""
_SESSION = _args.session

ROOT = _WORKDIR
DATA_DIR = os.path.join(ROOT, "data")
REP_DIR = os.path.join(ROOT, "reports")
WEB_DIR = os.path.join(ROOT, "web")
ASSET_DIR = os.path.join(WEB_DIR, "assets")
os.makedirs(ASSET_DIR, exist_ok=True)

mq = pd.read_csv(os.path.join(DATA_DIR, "master_quant_table.csv")).set_index("ticker")
lv = pd.read_csv(os.path.join(REP_DIR, "fundamental_dividend_projections.csv")).set_index("ticker")
sv = pd.read_csv(os.path.join(REP_DIR, "master_solvency_table.csv")).set_index("ticker")

def g(df, sym, col, default=None):
    try:
        v = df.loc[sym, col]
        if pd.isna(v): return default
        return float(v) if isinstance(v, (np.floating, np.integer)) else v
    except Exception:
        return default

# ==============================================================================
# PLAIN-ENGLISH INVESTOR MEMOS (EVERY SURVIVING RECOMMENDATION)
# ==============================================================================
MEMOS = {
    "SQURPHARMA": {
        "verdict": "PASS",
        "headline": "Our Top Core Holding — Fortress Cash Balance, Heavy Insider Buying & Ideal Entry Tomorrow",
        "fundamental": "Square Pharmaceuticals is the cleanest balance sheet on the Dhaka Stock Exchange. It holds Tk 6,635 crore in cash and short-term investments against just Tk 10 crore in debt, giving it Tk 6,625 crore in net cash and generating over Tk 2,016 crore a year in free cash flow (a 10.8% free-cash-flow yield). After adjusting for normal quarterly seasonality, the stock trades at just 6.4 times forward earnings—nearly 40% cheaper than its 8-year average multiple. Management has raised its pure-cash dividend every year for five straight years (from 100% up to 130%, and we project ~137% or a 6.5% yield next year). Most tellingly, company sponsors and directors have steadily bought another 9.5% of the company over the past three years, raising their stake from 34.7% to 44.1%.",
        "technical": "After going ex-dividend on 16 November for its Tk 13 cash payout, the share price stepped down cleanly from Tk 219.70 to Tk 210.00—holding slightly above its mathematical ex-dividend price of Tk 206.70. Over the past four sessions, trading volume has dried up and the price has barely moved, which shows that short-term dividend sellers are already running out of shares to unload while the stock is unusually oversold (RSI 27.5). Tomorrow (23 November) is the fifth trading day after the record date, which is historically the sweet spot to start buying without getting hit by the initial post-dividend selloff.",
        "catalyst": "A classic post-dividend rebound over the next four to six weeks, followed by a broader valuation re-rating toward 8.5 to 9.5 times earnings as Bangladesh Treasury bill yields decline below 8.5%.",
        "risk": "One item to watch next quarter: operating cash flow per share (Tk 18.65) temporarily trailed reported earnings (Tk 31.24) due to working-capital and dividend-receivable timing. With Tk 6,625 crore in net cash and 14 times current-asset coverage, this is not a solvency concern, just a figure to monitor. Because this is a defensive blue chip, it may lag during speculative rallies. We place a firm stop-loss at Tk 199.50."
    },
    "EBL": {
        "verdict": "PASS",
        "headline": "Our Cleanest AAA Bank for Dividend Income — Low Bad Loans & Nearly 10% Projected Cash Yield",
        "fundamental": "Eastern Bank moves to the top of our income list after our banking risk check disqualified Jamuna Bank and forced a cap on NCC Bank. EBL carries a top 'AAA' credit rating and keeps non-performing loans down around 2.7% to 3.1%—leaving a wide 7-percentage-point safety margin below Bangladesh Bank's 10% bad-loan limit that triggers dividend bans. Even after conservative year-end provisioning adjustments, shares trade at just 4.2 times forward earnings (37% below their 8-year norm) and 0.77 times book value. Our policy-adjusted model projects a 23.5% cash dividend next year—an attractive 9.7% cash yield (with a conservative bear case of 8.2%) that comfortably beats 1-year Treasury bills.",
        "technical": "Unlike several rival banks that have already surged into overbought territory, EBL sits calmly in the lower half (41%) of its 52-week price range at Tk 24.20. It is holding steadily above its short- and medium-term moving averages with comfortable daily liquidity (Tk 1.68 crore per day), offering a patient entry just before it tests its long-term 200-day average near Tk 24.60.",
        "catalyst": "Depositors continuing to move funds out of weaker banks into AAA institutions, capital gains on EBL's government bond portfolio as interest rates fall, and dividend anticipation ahead of spring 2027.",
        "risk": "Local institutions trimmed their stake by 4.5 percentage points over the past three years (though they still own a hefty 42.7% of the bank), and past stock-bonus issues slightly diluted book value per share. Keep a disciplined stop-loss at Tk 22.20."
    },
    "BSRMSTEEL": {
        "verdict": "CAVEAT",
        "headline": "Strongest Tactical Convergence — Surging Cash Flow & Ideal Pullback Entry, Capped at 10% for Debt",
        "fundamental": "BSRM Steels delivered a 115% jump in first-quarter earnings (from Tk 2.60 to Tk 5.60 per share). Because monsoon months are normally its slowest season, simple annualization understates full-year earning power by roughly a third; once adjusted for seasonality, shares trade at under 3 times forward earnings—a 62% discount to their 8-year average. Crucially, the earnings are backed by real cash: the company generated Tk 693 crore in free cash flow (a 19.5% yield) and Tk 24.46 per share in operating cash flow, covering its Tk 6 cash dividend four times over. Why the caution tag? The company carries Tk 4,061 crore in total debt (roughly matching its equity, or 2.6 times annual operating profit) and Tk 783 crore of land-revaluation surplus in its reserves. Because of that leverage, we exclude it from our debt-free multi-bagger basket and cap our tactical position at 10%.",
        "technical": "After spending two months building a steady price base between Tk 81.50 and Tk 96.50, the stock broke higher on nearly four times normal trading volume. Since going ex-dividend on 15 November for its 60% cash payout, shares have drifted right back to test that old Tk 92–96 breakout level while trading volume cooled off—giving investors a calm, textbook pullback entry right on the fifth trading day after the record date, backed by strong daily liquidity (Tk 5.35 crore/day).",
        "catalyst": "An immediate post-dividend rebound paired with Bangladesh's rate-cut cycle, which directly lowers BSRM's borrowing costs while reviving domestic construction and infrastructure steel demand.",
        "risk": "Because BSRM operates with meaningful working-capital debt, a spike in global scrap-steel prices, domestic gas tariffs, or a construction slowdown would squeeze profits faster than at a debt-free business. Keep position size at or below 10% and respect a firm stop-loss at Tk 87.50."
    },
    "ROBI": {
        "verdict": "CAVEAT",
        "headline": "Hidden Earnings Power & Nearly 8% Cash Yield Coiling Right Under a Breakout Point",
        "fundamental": "Simple stock screens miss how cheap Robi Axiata really is because its fourth quarter is historically its strongest—meaning annualized nine-month figures understate full-year profits by about 18%. Adjusted for that pattern, Robi trades at 12.8 times forward earnings, nearly 40% below its 8-year average. All three quarters of 2026 grew year-over-year, and the business throws off Tk 1,292 crore in annual free cash flow (an 8.3% yield). Management has raised its cash dividend five years in a row (from 5% to 18%, and we project ~23.5% or a 7.9% yield next year) while local institutions nearly doubled their ownership. Note on the caution tag: like most telecom operators, Robi carries lease and spectrum liabilities equal to equity and a low short-term current ratio (0.25x) because prepaid revenue and regulatory payables sit on the short-term balance sheet.",
        "technical": "Over the past two months, Robi's share price has squeezed into an unusually narrow 4% trading corridor between Tk 29.10 and Tk 30.30—one of the tightest coils on the exchange—while sitting in the lower third of its 52-week range. Momentum indicators have just turned upward near Tk 30.00 with solid liquidity (Tk 2.35 crore/day).",
        "catalyst": "A decisive daily close above Tk 30.40 on stronger-than-average volume opens a clean path toward Tk 34.50–38.00 ahead of its February–March 2027 annual dividend declaration.",
        "risk": "Ongoing telecom regulatory or tax disputes with BTRC remain a permanent sector risk, and Robi's relatively thin retained reserves mean future dividends rely directly on sustaining current-year cash earnings. Set a stop-loss at Tk 26.20."
    },
    "BRACBANK": {
        "verdict": "PASS",
        "headline": "Bangladesh's Premier AAA Growth Bank at Less Than Half Its Historical Valuation",
        "fundamental": "BRAC Bank—along with its majority-owned bKash mobile-money franchise—is the gold standard of private banking in Bangladesh. It carries an 'AAA' credit rating, keeps bad loans remarkably low at 1.8% to 3.6% (nowhere near Bangladesh Bank's 10% dividend-ban threshold), earns roughly 20% return on equity, and grew quarterly earnings 26% year-over-year. Foreign investors own 32.4% of the bank and actually added another 2.1% over the past three years, leaving a tight 8.6% public float. Yet shares trade at just 6.1 times forward earnings—a 55% discount to their 8-year average of 13.3 times.",
        "technical": "With Tk 11.55 crore in daily trading liquidity, BRAC Bank is one of the easiest institutional stocks to buy or sell without moving the price. It has been resting calmly between Tk 61.50 and Tk 68.90 with neutral momentum (RSI 52), giving investors an uncrowded entry well before a potential breakout above Tk 69.50.",
        "catalyst": "Steady deposit gains as customers exit troubled lenders, lower domestic interest rates boosting bond values, and a gradual valuation recovery toward 8–10 times earnings over the next 18–24 months.",
        "risk": "Because BRAC Bank retains capital and splits payouts between cash and stock bonuses, its immediate cash yield is modest (around 2.5%). Your return here comes from steady share-price compounding rather than high upfront cash income. Stop-loss at Tk 61.00."
    },
    "RELIANCINS": {
        "verdict": "PASS",
        "headline": "Debt-Free General Insurer With Massive Quiet Accumulation by Insiders & Institutions",
        "fundamental": "Reliance Insurance passed every single stress test with zero flags. It carries literally zero debt alongside Tk 57 crore in net cash, earns a healthy 15% return on equity, trades at just 8.1 times forward earnings (nearly 20% below its 8-year norm) and 1.1 times book value, and has steadily lifted its cash dividend from 25% to 30%. What stands out most is ownership behavior: over the past three years, company directors increased their stake by 3.7% AND local institutions more than doubled theirs (+6.3%)—together absorbing 10% of the entire company out of public hands.",
        "technical": "Shares have pulled back 32% from their 3-year peak into a reasonable Tk 82–88 accumulation zone, trading comfortably at Tk 2.53 crore per day. Adding a debt-free insurer also lowers our portfolio's reliance on banking stocks and improves overall diversification.",
        "catalyst": "When the broader Dhaka market enters an active bull phase, general insurance has historically produced more 2x winners than any other sector—and Reliance's shrinking public float gives it strong upside elasticity once it reclaims Tk 96.",
        "risk": "Because the stock is still trading below its 50-day average, avoid putting all your money in on a single day; stagger your purchases across Tk 82–88 and use a firm stop-loss at Tk 77.00."
    },
    "ISLAMIINS": {
        "verdict": "PASS",
        "headline": "Strongest Insider & Institutional Buying on DSE Inside a Tiny-Float, Debt-Free Insurer",
        "fundamental": "Islami Insurance checks every box of a classic Dhaka Stock Exchange multi-bagger without taking on balance-sheet risk. Its paid-up capital is a compact Tk 41.2 crore, it carries virtually zero debt (just Tk 1 crore in debt against Tk 22 crore in net cash), earns 20% return on equity and 17.4% return on invested capital, and generates an 8% free-cash-flow yield. Over the past three years, insiders and institutions absorbed an extraordinary 12.5% of the company's shares—the highest net accumulation among all clean companies we audited—while daily liquidity remains healthy at Tk 2.72 crore.",
        "technical": "Shares are holding firmly near Tk 66.50, within 10% of their three-year highs, showing steady quiet demand rather than erratic retail spikes.",
        "catalyst": "Strong underwriting profitability combined with a tiny, tightly held share float that tends to amplify gains during healthy market upswings.",
        "risk": "At roughly 14 times earnings, Islami Insurance is not as cheap on valuation as Reliance Insurance (8.1 times). Build the position gradually between Tk 60 and Tk 66 and enforce a stop-loss at Tk 56.00."
    },
    "OLYMPIC": {
        "verdict": "CAVEAT",
        "headline": "Market-Leading Biscuit Maker Sitting on Tk 788 Crore Net Cash (28% of Its Entire Market Value)",
        "fundamental": "Olympic Industries is Bangladesh's dominant biscuit and confectionery franchise, and its balance sheet is rock-solid: just Tk 49 crore in debt against Tk 838 crore in cash—meaning net cash of Tk 788 crore equals 28% of the company's entire stock-market value. It earns a 14.2% return on invested capital, generates Tk 206 crore in free cash flow (7.4% yield), converts more than 100% of profit into operating cash, and trades at 13.4 times earnings (20% below its 8-year norm). Why the caution tag? Two details to know upfront: first, daily trading volume is relatively light (Tk 0.67 crore/day), so we cap our weight at 7% and only use limit orders; second, directors reduced their stake by 7.3% over three years, though ownership records confirm that foreign funds (+2.5%, now owning 27.3%) and local institutions (+3.9%) bought almost all of those shares rather than retail investors.",
        "technical": "On the weekly chart, shares have spent well over a year forming a solid floor between Tk 128 and Tk 158—still 36% below their three-year highs.",
        "catalyst": "As Bangladesh inflation cools toward 8% and foreign-exchange availability normalizes, Olympic's imported wheat, sugar, and palm-oil costs ease while rural consumer spending recovers. A weekly break above Tk 158 opens room toward Tk 175–215 over 18 to 24 months.",
        "risk": "Light daily trading liquidity means market orders can suffer poor fills, and a fresh jump in global grain or edible-oil prices would squeeze margins temporarily. Accumulate patiently with limit bids between Tk 132 and Tk 142, with a stop-loss at Tk 124.00."
    },
    "CITYBANK": {
        "verdict": "PASS",
        "headline": "Quality AAA Bank Sitting Right at the Bottom of Its Trading Range at 3.7x Earnings",
        "fundamental": "City Bank holds an 'AAA' credit rating, keeps non-performing loans well-contained around 4.8% (more than 5 percentage points safely below the central bank's 10% dividend-ban line), and has seen foreign investors raise their ownership from 4.8% to 7.1% over the past three years. Adjusted for seasonality, shares trade at just 3.7 times forward earnings and 0.73 times book value, offering a solid ~4.9% cash dividend on top of regular stock-bonus compounding.",
        "technical": "Since July 2026, City Bank has repeatedly found buyers near Tk 28.00 and met sellers around Tk 32.20. Today's move up to Tk 29.80 (+1.36%) is lifting right off that Tk 28.00–29.20 support floor on strong daily liquidity (Tk 8.36 crore/day). To be completely transparent: we removed the earlier '100% win rate' range-trading claim because it was based on only three historical trades. You should buy this floor because 3.7x earnings for an AAA bank is genuinely cheap—not because of a mechanical chart formula.",
        "catalyst": "A straightforward swing back toward Tk 32.20 (+10%), with the option to hold longer if shares break cleanly above Tk 32.50.",
        "risk": "A decisive drop below Tk 28.00 breaks the current floor, so keep a firm stop-loss at Tk 27.10 and size at 6% so our total banking allocation stays strictly under 35%."
    },
    "BXPHARMA": {
        "verdict": "CAVEAT",
        "headline": "Special-Situation Pharma Leader With Tk 608 Crore Net Cash — Strictly Capped at 6% for Governance Risk",
        "fundamental": "On standalone numbers alone, Beximco Pharmaceuticals is remarkably cheap: it holds Tk 1,003 crore in cash against Tk 395 crore in debt (Tk 608 crore net cash), generates Tk 724 crore in annual free cash flow (a 10.9% yield), trades at just 6.7 times forward earnings (46% below its 8-year average) and 4.5 times operating cash profit, and has raised cash dividends for five consecutive years up to 60%. Why the strict 6% cap? Because Beximco Pharma belongs to the broader Beximco Group. While the High Court canceled its receiver mandate in March 2025 and Salman F Rahman stepped down in September 2026 as BSEC approved a newly reconstituted nine-member board, the company remains under close Bangladesh Bank supervision. That governance cloud is exactly why the stock is priced at half its normal valuation—making it a high-upside special situation, not an uncapped core holding.",
        "technical": "Weekly charts show a clean 14-month base between Tk 118 and Tk 152 pressing right up against its Tk 152 ceiling on heavy liquidity (Tk 7.96 crore/day). Having just gone ex-dividend on 19 November (Tk 6 cash), waiting a few sessions until 25–29 November lets short-term dividend sellers finish exiting near Tk 141–146.",
        "catalyst": "Continued smooth operations under the newly reconstituted board gradually removes the governance discount, allowing valuation to re-rate from 4.5x toward 7–8x cash profit (Tk 164–210 over 18–24 months).",
        "risk": "Any unexpected political or regulatory headline tied to legacy Beximco Group loans could spark sharp price swings. Never let this exceed 6% of your portfolio, and keep a firm stop-loss at Tk 136.50."
    },
    "PUBALIBANK": {
        "verdict": "CAVEAT",
        "headline": "AAA Bank Posting 125% Quarterly Profit Growth — Do Not Chase Today's +8.7% Jump",
        "fundamental": "Pubali Bank is an 'AAA' first-generation private bank with low bad loans (2.2%–5.5%) and booming operating momentum: third-quarter profit more than doubled (+125% year-over-year), putting shares at roughly 4 times forward earnings and 0.85 times book value even after today's rally. Two caveats to keep in mind: first, cash dividend yield is modest (~3.1%) because Pubali favors stock bonuses to build capital; second, local institutions trimmed 7.7% of their stake over the past three years into retail buyers, which means sharp rallies can run into profit-taking.",
        "technical": "Shares jumped +8.72% today to Tk 48.60, leaving the stock stretched well above its recent average price. Chasing big one-day jumps on the Dhaka exchange consistently produces poor returns. Be patient and leave staged buy orders in the Tk 43.50–45.80 pullback zone.",
        "catalyst": "Strong low-cost deposit inflows from customers leaving troubled banks plus treasury bond gains as domestic interest rates decline.",
        "risk": "Buying after an +8.7% single-day spike exposes you to an immediate 6–10% pullback, compounded by ongoing institutional profit-taking. Keep weight modest at 5% and place a stop-loss at Tk 40.40."
    },
    "UPGDCL": {
        "verdict": "CAVEAT",
        "headline": "Deep-Value Power Producer Near 2-Year Floor — Strictly Capped at 5% for Low Liquidity & Tariff Disputes",
        "fundamental": "United Power has very low debt (just 10% of equity), generates strong free cash flow (+19.2% yield) and an 18.4% return on invested capital, and covers its Tk 6 cash dividend twice over with operating cash flow—yet trades at just 7.2 times earnings (half its 8-year average) near the bottom 6% of its 52-week range. Why cap it at 5%? Two very real constraints: first, because sponsors own 90% of the company, daily trading liquidity is thin (Tk 0.56 crore/day), making large orders difficult; second, auditors regularly flag unresolved receivables from the state power board (BPDB) and ongoing gas-tariff pricing disputes for its export-zone power plants.",
        "technical": "Shares resumed trading ex-dividend today (22 November) at Tk 110.70—just above its Tk 109.80 ex-dividend price—landing squarely on a two-year horizontal floor around Tk 108–110 that has sparked rebounds three times in the past two years. Wait two to four sessions (25–29 November) to place patient limit bids between Tk 107.00 and Tk 110.50.",
        "catalyst": "A post-dividend bounce off two-year support toward Tk 125.00, supported by periodic government releases clearing power-sector arrears.",
        "risk": "An adverse court or regulatory ruling on export-zone gas pricing, prolonged BPDB payment delays, or wide bid-ask spreads if you need to exit quickly. Cap strictly at 5% and set a stop-loss at Tk 103.50."
    },
    "NCCBANK": {
        "verdict": "CAVEAT",
        "headline": "High 11.5% Projected Cash Yield With Insider Buying — Trimmed to 4% Because Bad Loans Sit at 8.31%",
        "fundamental": "On valuation and insider behavior alone, NCC Bank looks tempting: 4.7 times forward earnings, 0.57 times book value, an 11.5% projected cash dividend yield (9.3% in our bear case), and company directors actively buying +5.3% of the bank over the past three years. However, our adversarial banking audit caught an important risk: central-bank disclosures put NCC Bank's non-performing loans at 8.31% (AA+ rating), leaving only 1.69 percentage points of breathing room below Bangladesh Bank's 10% threshold that bans cash dividends entirely. For that reason, we cut NCC Bank from a 10% core holding down to a 4% capped income satellite.",
        "technical": "Shares are trending steadily higher above their short-, medium-, and long-term averages with healthy daily liquidity (Tk 3.21 crore/day).",
        "catalyst": "Annual earnings and dividend declaration in April–May 2027, plus bond-portfolio gains from lower interest rates.",
        "risk": "If bad loans edge past 10% or a provisioning shortfall emerges in year-end audits, Bangladesh Bank will block its cash dividend—breaking the entire income thesis. Monitor quarterly NPL disclosures closely, cap weight at 4%, and keep a stop-loss at Tk 13.80."
    },
    "PRIMEBANK": {
        "verdict": "CAVEAT",
        "headline": "AAA Bank Breaking Out of a 7-Month Base — Wait for Pullback & Note Director Trimming",
        "fundamental": "Prime Bank carries an 'AAA' credit rating, clean 4.0% bad loans, a 4.2x earnings multiple (44% below its 8-year average), an estimated 7.6% cash yield, and foreign ownership that jumped tenfold over three years (from 0.3% to 3.7%). Two reasons it sits on our watchlist rather than our core portfolio: company directors trimmed 5.7% of their stake over the past three years, and our core portfolio is already at its strict 34% banking limit.",
        "technical": "Shares broke out cleanly from a seven-month Tk 27.90–31.90 base on heavy liquidity (Tk 10.1 crore/day), but jumped to Tk 33.40 with stretched short-term momentum (RSI 79.5). Wait patiently for a pullback into the Tk 31.80–32.50 retest area rather than chasing.",
        "catalyst": "A successful retest of Tk 31.80 opens upside toward Tk 37.50–42.00 heading into spring 2027 dividend season.",
        "risk": "Chasing an overbought rally risks an immediate 5–7% drop, and lingering director supply can slow upside bursts. Stop-loss at Tk 29.40."
    },
    "GP": {
        "verdict": "CAVEAT",
        "headline": "High-Cash-Flow Telecom Blue Chip Near Multi-Year Lows (7.5% Projected Full-Year Cash Yield)",
        "fundamental": "Grameenphone generates an enormous Tk 4,718 crore in annual free cash flow (a 15.4% yield) and a 28% return on invested capital, yet trades near the bottom 8% of its 52-week range at 11.3 times forward earnings. Combining its interim and final payouts, we project roughly 170% full-year cash dividends (~7.5% yield). Caveats: quarterly profits dipped 4.1% year-over-year, and like Robi, GP carries telecom lease/regulatory payables (low 0.16x short-term ratio) plus recurring tax and spectrum disputes with BTRC.",
        "technical": "Oversold (RSI 33.5) and testing long-term price support around Tk 220–228 with solid Tk 2.20 crore/day liquidity.",
        "catalyst": "Easing consumer inflation supporting mobile data spending and foreign institutional buying returning to index heavyweights.",
        "risk": "Slow top-line growth and sudden regulatory/tax assessments from BTRC make GP a defensive income hold rather than a rapid growth story."
    },
    "BSCPLC": {
        "verdict": "CAVEAT",
        "headline": "Net-Cash Subsea Cable Monopoly — Strong Fundamentals, Held on Watchlist for Low Liquidity & Share Dilution",
        "fundamental": "Bangladesh Submarine Cables holds a national monopoly on undersea internet cables, backed by Tk 398 crore in net cash, a 12.7% free-cash-flow yield, and international bandwidth traffic that has climbed past 4 terabits per second (even alongside Starlink, as local routing rules keep traffic flowing through submarine cables). It recently raised its cash dividend to 47.5%. Why watchlist-only instead of our core portfolio? Daily trading volume is very light (Tk 0.37 crore/day), and the government's conversion of Tk 166 crore in share money deposits into roughly 2.21 crore new shares expands the share count, so investors must value it conservatively on diluted earnings.",
        "technical": "Weekly charts show a clean 14-month base between Tk 118 and Tk 155—still 35% below three-year highs—and shares already cleared their 17 November ex-dividend date.",
        "catalyst": "Ongoing internet traffic growth and monetization of the new SEA-ME-WE-6 cable; a weekly break above Tk 155 targets Tk 190–235 over 18–24 months.",
        "risk": "Very thin daily trading liquidity means you must enter and exit slowly with limit orders, while state telecom clients can occasionally delay payments. Stop-loss at Tk 116.00."
    },
    "DUTCHBANGL": {
        "verdict": "CAVEAT",
        "headline": "Strong Profit Rebound at 0.77x Book — Modest Liquidity & Slight Director Trimming",
        "fundamental": "Dutch-Bangla Bank kept its loan book compliant and delivered a 132% jump in cumulative quarterly earnings, yet trades around 4.5 to 5.8 times forward earnings and 0.77 times book value. Caveats: directors trimmed 3.4% over three years (though sponsors still hold a commanding 83.6%, leaving a small public float) and daily trading liquidity is modest at Tk 1.27 crore/day.",
        "technical": "Trending cleanly above all major moving averages without being overbought (RSI 64).",
        "catalyst": "Continued retail and agent-banking profit momentum lifting its valuation closer to peers.",
        "risk": "Lower return on equity (13.2%) than BRAC Bank or Pubali Bank and thinner trading volume. Stop-loss at Tk 43.00."
    },
    "BANKASIA": {
        "verdict": "CAVEAT",
        "headline": "Clean Pullback Retest With Institutional Buying — Modest Liquidity & Slight Director Trim",
        "fundamental": "Bank Asia carries an 'AA+' rating, trades at 4.5 times earnings (half its 8-year average) and 0.66 times book value, and saw local institutions raise their stake by 3.3% over three years (to 39.2%). Our model projects a conservative 6.7% cash yield to account for capital retention. Caveats: directors trimmed 3.0% over three years and daily turnover is modest at Tk 1.38 crore/day.",
        "technical": "Holding right on top of its tight 40-day breakout ceiling (Tk 17.70), giving a tidy risk-reward setup between Tk 17.50 and Tk 18.10.",
        "catalyst": "Follow-through toward Tk 20.80–22.50 as clean private banks re-rate.",
        "risk": "Any rise in bad-loan provisions could cap future cash dividends. Stop-loss at Tk 16.70."
    },
    "MPETROLEUM": {
        "verdict": "CAVEAT",
        "headline": "Downgraded From Core Yield — Profits Rely Heavily on Bank Deposit Interest (Dec Post-Dividend Swing Only)",
        "fundamental": "On the surface, Meghna Petroleum looks like a dream income stock: 3.4 times earnings, Tk 1,277 crore in free cash flow, and a declared 210% cash dividend (9.3% yield). However, our deeper audit uncovered two major catches. First, core fuel-distribution profit margins are razor-thin (0.53%); the vast majority of its net profit comes from interest earned on huge bank fixed deposits (FDRs)—meaning falling interest rates in Bangladesh actually HURT its future earnings, contradicting our rate-cut thesis. Second, auditors have repeatedly flagged that substantial FDR deposits sit inside liquidity-stressed local Islamic banks where encashment has been restricted. Because of these two risks, we removed it from our core portfolio.",
        "technical": "Pre-dividend excitement has pushed shares to Tk 226.00—extremely overbought (RSI 83) just three days before its 25 November record date. Do NOT buy before the record date. Only consider it as a short-term tactical swing after the ex-dividend drop during 1–7 December near Tk 198–205.",
        "catalyst": "A short-term post-dividend bounce in December back toward Tk 220–225.",
        "risk": "Lower deposit rates reducing next year's profits and any write-down or delay in recovering deposits from distressed banks. Short-term tactical trade only; strict stop-loss at Tk 190.00."
    },
    "ACMELAB": {
        "verdict": "CAVEAT",
        "headline": "Short-Term Post-Dividend Timing Play Only — Meaningful Debt & Land-Revaluation Reserves",
        "fundamental": "ACME Laboratories trades cheaply at 5.7 times earnings and 0.56 times book value with healthy operating cash flow (Tk 20.19 per share and Tk 317 crore in free cash flow). However, it carries Tk 2,484 crore in debt (83% of equity) and Tk 570 crore of non-cash land-revaluation surplus in its reserves—so we treat it strictly as a short-term post-dividend swing rather than a core multi-year holding.",
        "technical": "Having gone ex-dividend on 18 November (40% cash), shares sit calmly near Tk 77.50 (close to the Tk 76.50 ex-dividend level). Wait two to three more sessions (24–26 November) to buy around Tk 75–77.",
        "catalyst": "A modest post-dividend recovery toward Tk 83–86 over the next month.",
        "risk": "Higher leverage and historically slow post-dividend rebounds. Keep position size small and use a firm stop-loss at Tk 72.00."
    },
}

# ==============================================================================
# REBALANCED 13-STOCK MODEL PORTFOLIO (BANKS = 34.0% <= 35% PASS! ZERO DISQUALIFIED!)
# ==============================================================================
MODEL_ALLOC = [
    {"ticker":"SQURPHARMA","verdict":"PASS","sleeves":["Dividend Income","Post-Div Timing"],"weight":14,"action":"Buy Tomorrow (23 Nov)","urgency":"immediate","entry_lo":205.5,"entry_hi":210.0,"stop":199.5,"t1":219.7,"t2":228.0,"img":"ecosoft_TA_DRAWN_SQURPHARMA.png","fund_img":"ecosoft_FUND_SQURPHARMA_2.png"},
    {"ticker":"BSRMSTEEL","verdict":"CAVEAT","sleeves":["Income","Growth","Breakout","Post-Div"],"weight":10,"action":"Buy Now (Pullback)","urgency":"immediate","entry_lo":92.0,"entry_hi":95.5,"stop":87.5,"t1":110.0,"t2":125.0,"img":"ecosoft_TA_DRAWN_BSRMSTEEL.png","fund_img":"ecosoft_FUND_BSRMSTEEL.png"},
    {"ticker":"ROBI","verdict":"CAVEAT","sleeves":["Dividend (7.9%)","Breakout Coil"],"weight":10,"action":"Buy / Break >30.4","urgency":"active","entry_lo":28.8,"entry_hi":30.4,"stop":26.2,"t1":34.5,"t2":38.0,"img":"ecosoft_TA_DRAWN_ROBI.png","fund_img":"ecosoft_FUND_ROBI.png"},
    {"ticker":"EBL","verdict":"PASS","sleeves":["Top AAA Dividend"],"weight":10,"action":"Accumulate Now","urgency":"active","entry_lo":23.5,"entry_hi":24.3,"stop":22.2,"t1":28.5,"t2":32.0,"img":"chart2_valuation_yield_map.png","fund_img":""},
    {"ticker":"BRACBANK","verdict":"PASS","sleeves":["Growth","Buy-Zone","AAA Bank"],"weight":9,"action":"Accumulate Now","urgency":"active","entry_lo":64.5,"entry_hi":66.8,"stop":61.0,"t1":76.0,"t2":85.0,"img":"chart3_technical_setups.png","fund_img":""},
    {"ticker":"RELIANCINS","verdict":"PASS","sleeves":["Zero-Debt Multi-Bagger"],"weight":8,"action":"Build Slowly","urgency":"active","entry_lo":82.0,"entry_hi":88.0,"stop":77.0,"t1":115.0,"t2":140.0,"img":"chart4_dividend_projection_model.png","fund_img":""},
    {"ticker":"OLYMPIC","verdict":"CAVEAT","sleeves":["Net-Cash Multi-Bagger"],"weight":7,"action":"Build Slowly","urgency":"active","entry_lo":132.0,"entry_hi":142.0,"stop":124.0,"t1":175.0,"t2":215.0,"img":"ecosoft_TA_DRAWN_OLYMPIC.png","fund_img":""},
    {"ticker":"CITYBANK","verdict":"PASS","sleeves":["Buy-Zone Floor","AAA Bank"],"weight":6,"action":"Buy Near Floor","urgency":"immediate","entry_lo":28.2,"entry_hi":29.8,"stop":27.1,"t1":32.2,"t2":35.0,"img":"ecosoft_TA_DRAWN_CITYBANK.png","fund_img":""},
    {"ticker":"ISLAMIINS","verdict":"PASS","sleeves":["Micro-Float Multi-Bagger"],"weight":6,"action":"Build Slowly","urgency":"active","entry_lo":60.0,"entry_hi":66.0,"stop":56.0,"t1":95.0,"t2":120.0,"img":"chart4_dividend_projection_model.png","fund_img":""},
    {"ticker":"BXPHARMA","verdict":"CAVEAT","sleeves":["Post-Div","Special-Sit ≤6%"],"weight":6,"action":"Queue 25–29 Nov","urgency":"queued","entry_lo":141.0,"entry_hi":146.0,"stop":136.5,"t1":164.0,"t2":210.0,"img":"ecosoft_TA_DRAWN_BXPHARMA.png","fund_img":""},
    {"ticker":"PUBALIBANK","verdict":"CAVEAT","sleeves":["Growth","AAA Bank"],"weight":5,"action":"Wait for Dip","urgency":"wait","entry_lo":43.5,"entry_hi":45.8,"stop":40.4,"t1":54.0,"t2":62.0,"img":"ecosoft_TA_DRAWN_PUBALIBANK.png","fund_img":"ecosoft_FUND_PUBALIBANK.png"},
    {"ticker":"UPGDCL","verdict":"CAVEAT","sleeves":["Income","Post-Div ≤5%"],"weight":5,"action":"Queue 25–29 Nov","urgency":"queued","entry_lo":107.0,"entry_hi":110.5,"stop":103.5,"t1":125.0,"t2":135.0,"img":"ecosoft_TA_DRAWN_UPGDCL.png","fund_img":""},
    {"ticker":"NCCBANK","verdict":"CAVEAT","sleeves":["Income Satellite ≤4%"],"weight":4,"action":"Capped at 4%","urgency":"active","entry_lo":14.8,"entry_hi":15.5,"stop":13.8,"t1":19.0,"t2":22.0,"img":"chart2_valuation_yield_map.png","fund_img":""},
]
assert sum(x["weight"] for x in MODEL_ALLOC) == 100
for item in MODEL_ALLOC:
    t = item["ticker"]
    item["ltp"] = round(g(lv, t, "ltp", g(mq, t, "ltp", 0)), 2)
    item["base_yld"] = round(g(lv, t, "base_yld_pct", 0), 2)
    item["sector"] = str(g(lv, t, "sector", ""))

S1_LIST = [
    ("EBL","23.50–24.30","star","PASS","AAA rated · Low 3.1% bad loans"),
    ("SQURPHARMA","205.50–210.00","star","PASS","Tk 6,625 Cr net cash · Insiders buying"),
    ("BSRMSTEEL","92.00–95.50","star","CAVEAT","Debt = equity, but 19.5% free cash flow"),
    ("ROBI","28.80–30.40","star","CAVEAT","Strong cash flow · Telecom payable structure"),
    ("NCCBANK","14.80–15.50","wait","CAVEAT","Bad loans 8.31% (near 10% cap) · Limit ≤4%"),
    ("UPGDCL","107.00–110.50 (Nov 25)","wait","CAVEAT","Thin volume (0.56 Cr/d) · Tariff/BPDB risk"),
    ("GP","220–228","clean","CAVEAT","Huge cash flow · Regulatory/BTRC disputes"),
    ("PRIMEBANK","31.80–32.50","wait","CAVEAT","AAA 4.0% bad loans · Directors trimmed 5.7%"),
    ("BANKASIA","17.50–18.10","clean","CAVEAT","AA+ · Institutions buying · Modest volume"),
    ("MPETROLEUM","198–205 (Dec Swing)","warn","CAVEAT","FDR interest risk · Short-term swing only"),
]
s1_rows = [{
    "ticker":t,"sector":g(lv,t,"sector",""),"ltp":round(g(lv,t,"ltp",0),2),
    "pe_seas":round(g(lv,t,"pe_seasonal",0),2),"pe_disc":round(g(lv,t,"pe_disc_vs_8y_pct",0),1),
    "bear_y":round(g(lv,t,"bear_yld_pct",0),2),"base_y":round(g(lv,t,"base_yld_pct",0),2),"bull_y":round(g(lv,t,"bull_yld_pct",0),2),
    "pos52":round(g(lv,t,"pos_52w_pct",50),1),"zone":zone,"tag":tag,"verdict":verd,"note":note
} for t,zone,tag,verd,note in S1_LIST]

S2_LIST = [
    ("BRACBANK","PASS","AAA rated · 1.8–3.6% bad loans · 32% foreign","Buy Now (64.5–66.8)","61.0","76 / 85","chart3_technical_setups.png"),
    ("BSRMSTEEL","CAVEAT","19.5% free cash flow · Cap 10% for debt","Buy Now (92–95.5)","87.5","110 / 125","ecosoft_TA_DRAWN_BSRMSTEEL.png"),
    ("PUBALIBANK","CAVEAT","AAA · Profit +125% · Institutions trimmed 7.7%","Wait Dip (43.5–45.8)","40.4","54 / 62","ecosoft_TA_DRAWN_PUBALIBANK.png"),
    ("PRIMEBANK","CAVEAT","AAA · Foreign stake 10x · Directors trimmed 5.7%","Wait Dip (31.8–32.5)","29.4","37.5 / 42","ecosoft_TA_DRAWN_PRIMEBANK.png"),
    ("DUTCHBANGL","CAVEAT","Profit +132% · Modest daily volume (1.27 Cr)","Buy Now (46.5–48.0)","43.0","56 / 64","chart2_valuation_yield_map.png"),
]
s2_rows = [{
    "ticker":t,"verdict":verd,"note":note,"sector":g(lv,t,"sector",""),"ltp":round(g(lv,t,"ltp",0),2),
    "pe_seas":round(g(lv,t,"pe_seasonal",0),2),"pe_disc":round(g(lv,t,"pe_disc_vs_8y_pct",0),1),
    "roe":round(g(lv,t,"roe_seasonal",g(mq,t,"roe",0)),1),"q_yoy":round(g(mq,t,"latest_cum_eps_yoy",0),1),
    "rsi":round(g(mq,t,"rsi14_c",50),1),"tcr":round(g(mq,t,"tcr20",0),2),
    "act":act,"stop":stp,"tgt":tgt,"img":img
} for t,verd,note,act,stp,tgt,img in S2_LIST]

S3_LIST = [
    ("CITYBANK","PASS",28.00,32.20,35.7,"4 floors / 5 tops","Only 3 past trades — use as cheap floor for an AAA bank","28.20–29.80","27.10","31.60–32.20","ecosoft_TA_DRAWN_CITYBANK.png"),
    ("BRACBANK","PASS",61.50,68.90,66.2,"9 floors / 5 tops","Only 3 past trades — buy lower band for long-term hold","61.80–63.20","59.80","68.20–68.90","chart3_technical_setups.png"),
]
s3_rows = [{
    "ticker":t,"verdict":verd,"sector":g(lv,t,"sector",""),"ltp":round(g(lv,t,"ltp",0),2),
    "lo":lo,"hi":hi,"width":round((hi-lo)/lo*100,1),"pos":pos,
    "touches":tch,"bt":bt_s,"buy":buyz,"stop":stp,"tgt":tgt,"img":img
} for t,verd,lo,hi,pos,tch,bt_s,buyz,stp,tgt,img in S3_LIST]

S4_LIST = [
    ("BSRMSTEEL","CAVEAT","19.5% free cash flow · Cap 10% for debt","2-month base (81.5–96.5)",-1.5,3.89,"Clean Pullback Retest","92.5–96.0","87.5","110 / 122","ecosoft_TA_DRAWN_BSRMSTEEL.png"),
    ("ROBI","CAVEAT","Strong cash flow · Tight 4% price coil","2-month coil (27.4–30.3)",-1.0,1.40,"Ready to Break >30.40","29.0–30.4","26.2","34.5 / 38","ecosoft_TA_DRAWN_ROBI.png"),
    ("PRIMEBANK","CAVEAT","AAA · Directors trimmed 5.7%","7-month base (27.9–31.9)",3.1,2.18,"Overbought — Wait Dip","31.8–32.5","29.4","37.5 / 42","ecosoft_TA_DRAWN_PRIMEBANK.png"),
    ("BANKASIA","CAVEAT","AA+ · Modest volume (1.38 Cr/d)","40-day base (15.9–17.7)",1.7,1.53,"Clean Pullback Retest","17.5–18.1","16.7","20.8 / 22.5","chart2_valuation_yield_map.png"),
]
s4_rows = [{
    "ticker":t,"verdict":verd,"note":note,"sector":g(lv,t,"sector",""),"ltp":round(g(lv,t,"ltp",0),2),
    "pe":round(g(lv,t,"pe_seasonal",0),2),"box":box,"ext":ext,"rvol":rv,
    "status":stat,"buy":buyz,"stop":stp,"tgt":tgt,"img":img
} for t,verd,note,box,ext,rv,stat,buyz,stp,tgt,img in S4_LIST]

S5_LIST = [
    ("SQURPHARMA","PASS","16 Nov 2026","Day 4 — Buy Tomorrow (Day 5)","Tk 13.0 (6.2%)",219.7,206.7,1.55,27.5,"205.5–210.0","199.5","219.7 / 228","ecosoft_TA_DRAWN_SQURPHARMA.png"),
    ("BSRMSTEEL","CAVEAT","15 Nov 2026","Day 5 — Ideal Entry Window Now","Tk 6.0 (6.3%)",97.7,91.7,3.71,58.5,"92.0–95.5","87.5","105 / 110","ecosoft_TA_DRAWN_BSRMSTEEL.png"),
    ("BXPHARMA","CAVEAT","19 Nov 2026","Day 1 — Wait for 25–29 Nov (Cap ≤6%)","Tk 6.0 (4.1%)",149.4,143.4,2.86,54.7,"141.0–146.0","136.5","158 / 164","ecosoft_TA_DRAWN_BXPHARMA.png"),
    ("UPGDCL","CAVEAT","19 Nov 2026","Day 1 — Wait for 25–29 Nov (Cap ≤5%)","Tk 6.0 (5.4%)",115.8,109.8,0.82,42.3,"107.0–110.5","103.5","125.0","ecosoft_TA_DRAWN_UPGDCL.png"),
    ("ACMELAB","CAVEAT","18 Nov 2026","Day 2 — Short-Term Swing Only","Tk 4.0 (5.2%)",80.5,76.5,0.92,42.5,"75.0–77.0","72.0","83 / 86","chart1_backtest_tearsheet.png"),
    ("MPETROLEUM","CAVEAT","25 Nov 2026","Upcoming — Wait for 1–7 Dec (FDR Risk)","Tk 21.0 (9.3%)",226.0,205.0,None,82.8,"198–205 (Dec)","190.0","220–225","ecosoft_MPETROLEUM.png"),
]
s5_rows = [{
    "ticker":t,"verdict":verd,"sector":g(lv,t,"sector",""),"ltp":round(g(lv,t,"ltp",0),2),
    "rec":rd,"stage":stg,"cash_div":cd,"pcum":pcum,"ppar":ppar,
    "vpar":vpar,"rsi":rsi,"buy":buyz,"stop":stp,"tgt":tgt,"img":img
} for t,verd,rd,stg,cd,pcum,ppar,vpar,rsi,buyz,stp,tgt,img in S5_LIST]

S6_LIST = [
    ("RELIANCINS","PASS","Zero-Debt Insurer",105.2,"0.00×","Tk +57 Cr Net Cash","+4.8%","Insiders & funds bought +10% · Liquid","82–88","77.0","115 / 140","chart4_dividend_projection_model.png"),
    ("ISLAMIINS","PASS","Tiny-Float Insurer",41.2,"0.01×","Tk +22 Cr Net Cash","+8.0%","Insiders & funds bought +12.5% · 17% ROIC","60–66","56.0","95 / 120","chart4_dividend_projection_model.png"),
    ("OLYMPIC","CAVEAT","Net-Cash Consumer",199.9,"0.03×","Tk +788 Cr Net Cash","+7.4%","Cash = 28% of mcap · Light daily volume","132–142","124.0","175 / 215","ecosoft_TA_DRAWN_OLYMPIC.png"),
    ("BXPHARMA","CAVEAT","Special-Sit Pharma",446.1,"0.06×","Tk +608 Cr Net Cash","+10.9%","Half normal valuation · Under BB oversight","141–146","136.5","164 / 210","ecosoft_TA_DRAWN_BXPHARMA.png"),
    ("BSCPLC","CAVEAT","Watchlist Monopoly",187.0,"0.24×","Tk +398 Cr Net Cash","+12.7%","Very thin volume (0.37 Cr) · Share dilution","136–144","116.0","190 / 235","ecosoft_TA_DRAWN_BSCPLC.png"),
    ("BRACBANK","PASS","AAA Growth Bank",2289.6,"Bank","AAA · 1.8–3.6% NPL","N/A","32% foreign owned · 55% below 8y multiple","64.5–66.8","61.0","95 / 120","chart4_dividend_projection_model.png"),
    ("PUBALIBANK","CAVEAT","AAA Growth Bank",1560.0,"Bank","AAA · 2.2–5.5% NPL","N/A","Profit +125% · Wait dip after +8.7% jump","43.5–45.8","40.4","54 / 62","ecosoft_TA_DRAWN_PUBALIBANK.png"),
    ("NCCBANK","CAVEAT","Capped Bank ≤4%",1154.8,"Bank","AA+ · 8.31% NPL","N/A","0.57x book · Close to 10% bad-loan limit","14.8–15.5","13.8","22 / 26","chart4_dividend_projection_model.png"),
]
s6_rows = [{
    "ticker":t,"verdict":verd,"tier":tier,"sector":g(lv,t,"sector",""),"ltp":round(g(lv,t,"ltp",0),2),
    "paid_up":pu,"pe_seas":round(g(lv,t,"pe_seasonal",0),2),"pe_disc":round(g(lv,t,"pe_disc_vs_8y_pct",0),1),
    "de":de,"net_cash":nc,"fcf_y":fcf,"edge":edge,
    "buy":buyz,"stop":stp,"tgt":tgt,"img":img
} for t,verd,tier,pu,de,nc,fcf,edge,buyz,stp,tgt,img in S6_LIST]

FORENSIC_SPECS = [
    ("SQURPHARMA","PASS","Fortress balance sheet with Tk 6,625 Cr net cash and +9.5% insider buying; watch quarterly cash conversion."),
    ("EBL","PASS","Top AAA bank keeping bad loans down at 2.7–3.1%; our cleanest ~9.7% dividend anchor."),
    ("BRACBANK","PASS","Premier AAA growth bank with 1.8–3.6% bad loans, 32% foreign ownership, trading 55% below its 8-year multiple."),
    ("CITYBANK","PASS","AAA bank with 4.8% bad loans and rising foreign ownership, sitting near a clear price floor at 3.7x earnings."),
    ("RELIANCINS","PASS","Zero debt with Tk 57 Cr net cash; insiders and institutions quietly bought +10% of the company over 3 years."),
    ("ISLAMIINS","PASS","Virtually zero debt, compact Tk 41 Cr float, 17.4% return on capital, and #1 insider/fund buying (+12.5%)."),
    ("OLYMPIC","CAVEAT","Tk 788 Cr net cash (28% of market value), but light daily volume (0.67 Cr); foreign & local funds bought director shares."),
    ("BXPHARMA","CAVEAT","Tk 608 Cr net cash and half its historical valuation, but strictly capped at ≤6% due to ongoing Bangladesh Bank oversight."),
    ("BSCPLC","CAVEAT","Tk 398 Cr net cash and 12.7% free cash flow, held on watchlist due to very thin volume (0.37 Cr) and government share dilution."),
    ("BSRMSTEEL","CAVEAT","Strong 19.5% free cash flow funds operations, but debt equals equity (Tk 3,820 Cr net debt) — kept strictly tactical at ≤10%."),
    ("ROBI","CAVEAT","Healthy Tk 1,292 Cr free cash flow and growing earnings, though carries standard telecom lease/regulatory payables."),
    ("GP","CAVEAT","Massive Tk 4,718 Cr free cash flow near 52-week lows, tempered by flat earnings and ongoing BTRC regulatory disputes."),
    ("PUBALIBANK","CAVEAT","AAA bank with low bad loans and +125% profit growth, but local institutions trimmed 7.7% — wait for a pullback."),
    ("PRIMEBANK","CAVEAT","AAA bank with 4% bad loans and rising foreign interest, but directors trimmed 5.7% and shares are short-term overbought."),
    ("NCCBANK","CAVEAT","Attractive 11.5% projected yield and insider buying, but bad loans sit at 8.31% (close to BB's 10% ban) — capped at ≤4%."),
    ("UPGDCL","CAVEAT","Very low debt and 19% free cash flow, but strictly capped at ≤5% for thin volume (0.56 Cr) and BPDB/gas-tariff disputes."),
    ("DUTCHBANGL","CAVEAT","Strong +132% profit rebound at 0.77x book, tempered by modest trading volume (1.27 Cr/day) and 3.4% director trimming."),
    ("BANKASIA","CAVEAT","AA+ bank trading at half its 8-year multiple with institutional buying, but modest volume (1.38 Cr) and 3% director trim."),
    ("MPETROLEUM","CAVEAT","Core fuel margins are just 0.53%; profits depend on bank FDR interest (vulnerable to rate cuts and distressed Islamic banks)."),
    ("ACMELAB","CAVEAT","Good cash flow at 0.56x book, but carries Tk 2,484 Cr debt (83% of equity) and Tk 570 Cr revaluation surplus — swing only."),
    ("JAMUNABANK","DISQUALIFIED","Bad loans at 9.06% (just 0.94% below Bangladesh Bank's dividend ban) while insiders and funds dumped 11.8% onto retail."),
    ("PADMAOIL","DISQUALIFIED","Negative free cash flow (-Tk 211 Cr) and heavy dependence on bank FDR interest exposed to distressed local banks."),
    ("RENATA","DISQUALIFIED","Weighed down by Tk 1,492 Cr debt plus Tk 540 Cr in preference shares & bonds, earning just 8.0% on capital (below T-bills)."),
    ("APEXFOOT","DISQUALIFIED","Extreme debt load: Tk 2,668 Cr debt (3.79x equity, or 8x its entire market value) alongside -36% negative free cash flow."),
    ("IBNSINA","DISQUALIFIED","High debt (89% of equity), weak short-term liquidity (0.68x), and deeply negative free cash flow (-Tk 184 Cr / -19.7%)."),
    ("SQUARETEXT","DISQUALIFIED","Heavy leverage with debt at 1.33x equity and net debt running 4.6 times annual operating cash profit."),
    ("ENVOYTEX","DISQUALIFIED","Debt equals equity (2.9x operating profit), institutions & foreign funds sold 11.7%, plus Tk 299 Cr revaluation surplus."),
    ("MATINSPINN","DISQUALIFIED","High debt (3.5x operating profit), negative free cash flow (-Tk 18 Cr), and parabolic short-term overextension."),
    ("BSRMLTD","DISQUALIFIED","Negative free cash flow (-Tk 85 Cr), weak cash conversion (only 28% of profit), and Tk 1,585 Cr revaluation surplus."),
    ("DOREENPWR","DISQUALIFIED","Summer first-quarter profits overstate annual earnings by 73%, paired with 1.19x debt-to-equity and weak 6.7% return on capital."),
    ("SONALIPAPR","DISQUALIFIED","Nearly all of its reserves (94.7%, or Tk 493 Cr of Tk 520 Cr) come from paper land revaluation rather than earned profits."),
    ("KOHINOOR","DISQUALIFIED","Extremely thin daily volume (Tk 0.29 Cr/day causes heavy slippage) alongside serial 10% annual stock-bonus dilution."),
    ("PRAGATIINS","DISQUALIFIED","Thin daily trading volume (Tk 0.51 Cr/day) paired with directors selling 6.9% of the company into retail hands."),
    ("SPCL","DISQUALIFIED","Low debt, but company directors sold 5.8% of the company into retail buyers over three years while price is stretched."),
    ("JAMUNAOIL","DISQUALIFIED","Severe operating cash-flow outflow (-Tk 278.80 per share) that already forced a cash dividend cut from 180% down to 120%."),
    ("SUMITPOWER","DISQUALIFIED","First-quarter profits overstate full-year earnings by 40%, plus an auditor Emphasis of Matter warning in annual accounts."),
]
forensic_rows = []
for t, verd, reason in FORENSIC_SPECS:
    noc = g(lv, t, "nocfps", None)
    de_v = g(sv, t, "debt_to_equity", None)
    nd_v = g(sv, t, "net_debt_cr", None)
    fcf_v = g(sv, t, "fcf_yld_pct", None)
    tcr_v = g(sv, t, "tcr20", g(mq, t, "tcr20", None))
    forensic_rows.append({
        "ticker": t, "verdict": verd, "reason": reason,
        "sector": g(lv, t, "sector", ""), "ltp": round(g(lv, t, "ltp", 0), 2),
        "tcr": round(tcr_v, 2) if tcr_v is not None else None,
        "pe_seas": round(g(lv, t, "pe_seasonal", 0), 2) if g(lv, t, "pe_seasonal") else None,
        "de": round(de_v, 2) if de_v is not None else None,
        "net_debt": round(nd_v, 0) if nd_v is not None else None,
        "fcf_y": round(fcf_v, 1) if fcf_v is not None else None,
        "nocfps": round(noc, 2) if noc is not None else None,
        "smart3y": round(g(lv, t, "smart_delta_3y", 0), 2) if g(lv, t, "smart_delta_3y") is not None else None,
    })

PAYLOAD = {
    "memos": MEMOS,
    "model_alloc": MODEL_ALLOC,
    "s1": s1_rows, "s2": s2_rows, "s3": s3_rows, "s4": s4_rows, "s5": s5_rows, "s6": s6_rows,
    "forensic": forensic_rows,
}

HTML = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>DSE Investment Dossier — Independently Stress-Tested (22 Nov 2026)</title>
<script>
  if (!location.pathname.endsWith('/') && !location.pathname.endsWith('.html')) {{
    location.replace(location.pathname + '/' + location.search + location.hash);
  }}
</script>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;600;700&family=Newsreader:ital,opsz,wght@0,6..72,500;0,6..72,600;0,6..72,700;1,6..72,500&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
  :root {{
    --bg: #F6F8FA;
    --surface: #FFFFFF;
    --surface-subtle: #EFF3F7;
    --ink: #0E1B2A;
    --ink-2: #33455B;
    --muted: #5B6E84;
    --border: #DCE3EC;
    --border-strong: #C2CEDC;
    --emerald: #0B6E4F;
    --emerald-bg: #E7F5EF;
    --brass: #A66008;
    --brass-bg: #FEF4E4;
    --crimson: #B42318;
    --crimson-bg: #FDECEC;
    --indigo: #1E3A5F;
    --indigo-bg: #EAF1FA;
    --navy-panel: #0F172A;
    --radius: 10px;
    --shadow: 0 1px 3px rgba(14,27,42,0.06), 0 6px 20px rgba(14,27,42,0.04);
  }}
  * {{ box-sizing: border-box; }}
  html {{ scroll-behavior: smooth; }}
  body {{
    margin: 0;
    background: var(--bg);
    color: var(--ink);
    font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
    font-size: 14.2px;
    line-height: 1.62;
    -webkit-font-smoothing: antialiased;
  }}
  .mono {{ font-family: 'JetBrains Mono', monospace; font-variant-numeric: tabular-nums; }}
  .serif {{ font-family: 'Newsreader', Georgia, serif; }}

  .topbar {{ background: var(--ink); color: #E2E8F0; border-bottom: 2px solid var(--emerald); }}
  .topbar-inner {{ max-width: 1420px; margin: 0 auto; padding: 8px 24px; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; font-size: 12px; }}
  .brand-title {{ font-family: 'Newsreader', Georgia, serif; font-size: 16px; font-weight: 600; color: #FFF; letter-spacing: -0.01em; }}
  .ticker-tape {{ display: flex; flex-wrap: wrap; gap: 14px; font-family: 'JetBrains Mono', monospace; font-size: 11.4px; color: #CBD5E1; }}
  .ticker-tape strong {{ color: #7DD3B0; }}
  .ticker-tape .amber {{ color: #FCD34D; }}

  .tab-bar-wrap {{ position: sticky; top: 0; z-index: 40; background: rgba(255,255,255,0.97); backdrop-filter: blur(8px); border-bottom: 1px solid var(--border); box-shadow: 0 2px 10px rgba(14,27,42,0.05); }}
  .tab-bar {{ max-width: 1420px; margin: 0 auto; padding: 0 20px; display: flex; gap: 3px; overflow-x: auto; scrollbar-width: thin; }}
  .tab-btn {{ appearance: none; background: transparent; border: none; border-bottom: 3px solid transparent; padding: 11px 10px 9px; font-family: 'Plus Jakarta Sans', sans-serif; font-size: 12.1px; font-weight: 600; color: var(--muted); cursor: pointer; white-space: nowrap; transition: color .15s, border-color .15s, background .15s; display: inline-flex; align-items: center; gap: 5px; }}
  .tab-btn:hover {{ color: var(--ink); background: var(--surface-subtle); }}
  .tab-btn.active {{ color: var(--ink); border-bottom-color: var(--emerald); background: #F0F9F5; }}
  .tab-tag {{ font-family: 'JetBrains Mono', monospace; font-size: 10px; padding: 1px 5px; border-radius: 4px; background: var(--surface-subtle); color: var(--ink-2); }}
  .tab-btn.active .tab-tag {{ background: var(--emerald); color: #FFF; }}

  .container {{ max-width: 1420px; margin: 0 auto; padding: 22px 24px 64px; }}
  .tab-panel {{ display: none; animation: fadeIn .15s ease-out; }}
  .tab-panel.active {{ display: block; }}
  @keyframes fadeIn {{ from {{ opacity: 0; transform: translateY(3px); }} to {{ opacity: 1; transform: translateY(0); }} }}

  .panel-header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: flex-end; gap: 14px; margin-bottom: 16px; padding-bottom: 12px; border-bottom: 1px solid var(--border); }}
  .panel-header h2 {{ font-family: 'Newsreader', Georgia, serif; font-size: 26px; font-weight: 600; margin: 0 0 4px; color: var(--ink); }}
  .panel-header p {{ margin: 0; color: var(--ink-2); max-width: 82ch; font-size: 13.8px; }}
  .proof-pill {{ font-family: 'JetBrains Mono', monospace; font-size: 11.6px; font-weight: 600; padding: 6px 11px; border-radius: 6px; background: var(--emerald-bg); color: var(--emerald); border: 1px solid #B7E4D1; }}
  .proof-pill.warn {{ background: var(--brass-bg); color: var(--brass); border-color: #F3D19E; }}
  .proof-pill.red {{ background: var(--crimson-bg); color: var(--crimson); border-color: #F6C5C2; }}

  .framework-grid {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; margin-bottom: 16px; }}
  .fw-box {{ background: var(--surface); border: 1px solid var(--border); border-top: 3px solid var(--indigo); border-radius: 8px; padding: 14px 16px; box-shadow: 0 1px 2px rgba(14,27,42,0.04); }}
  .fw-box.edge {{ border-top-color: var(--emerald); }}
  .fw-box.guard {{ border-top-color: var(--brass); }}
  .fw-box .fw-title {{ font-size: 11px; font-family: 'JetBrains Mono', monospace; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--indigo); margin-bottom: 6px; }}
  .fw-box.edge .fw-title {{ color: var(--emerald); }}
  .fw-box.guard .fw-title {{ color: var(--brass); }}
  .fw-box p {{ margin: 0; font-size: 13.2px; color: var(--ink-2); line-height: 1.58; }}

  .reject-box {{ background: var(--crimson-bg); border: 1px solid #F6C5C2; border-left: 4px solid var(--crimson); border-radius: 8px; padding: 14px 18px; margin-bottom: 18px; }}
  .reject-box h4 {{ margin: 0 0 8px; font-size: 12.8px; color: var(--crimson); text-transform: uppercase; letter-spacing: 0.04em; font-family: 'JetBrains Mono', monospace; }}
  .reject-box ul {{ margin: 0; padding-left: 18px; color: #5C1A16; font-size: 13.1px; display: grid; gap: 5px; line-height: 1.54; }}

  .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); box-shadow: var(--shadow); padding: 16px 18px; margin-bottom: 18px; }}
  .card h3 {{ margin: 0 0 11px; font-size: 15.5px; font-weight: 700; color: var(--ink); display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; }}
  .grid-2 {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; }}
  .grid-4 {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }}

  .kpi {{ background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 13px 15px; }}
  .kpi .k-lbl {{ font-size: 10.8px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); font-weight: 600; }}
  .kpi .k-val {{ font-family: 'JetBrains Mono', monospace; font-size: 20px; font-weight: 700; margin-top: 3px; color: var(--ink); }}
  .kpi .k-sub {{ font-size: 12px; color: var(--ink-2); margin-top: 3px; }}
  .kpi.pos .k-val {{ color: var(--emerald); }}
  .kpi.neg .k-val {{ color: var(--crimson); }}
  .kpi.amber .k-val {{ color: var(--brass); }}

  .tbl-wrap {{ overflow-x: auto; border: 1px solid var(--border); border-radius: 8px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.3px; background: var(--surface); }}
  thead th {{ background: var(--surface-subtle); color: var(--ink-2); font-size: 10.3px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; padding: 8px 7px; text-align: left; border-bottom: 1px solid var(--border-strong); white-space: nowrap; }}
  thead th.num, tbody td.num {{ text-align: right; }}
  tbody tr.data-row td {{ padding: 8px 7px; border-bottom: 1px solid #EDF1F6; vertical-align: middle; cursor: pointer; }}
  tbody tr.data-row:hover td {{ background: #F5F9FF; }}
  tbody tr.data-row.expanded td {{ background: #F0F6FC; border-bottom-color: transparent; }}
  tbody tr.memo-row {{ display: none; }}
  tbody tr.memo-row.open {{ display: table-row; }}
  tbody tr.memo-row td {{ padding: 0 11px 13px 11px; background: #F0F6FC; border-bottom: 2px solid var(--border-strong); }}

  .memo-panel {{ background: #FFFFFF; border: 1px solid #C5D8EC; border-left: 4px solid var(--emerald); border-radius: 8px; padding: 14px 16px; }}
  .memo-panel.cav {{ border-left-color: var(--brass); }}
  .memo-head {{ font-family: 'Newsreader', Georgia, serif; font-size: 16px; font-weight: 600; color: var(--ink); margin-bottom: 10px; display:flex; align-items:center; gap:8px; flex-wrap:wrap; }}
  .memo-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 18px; }}
  .memo-sec h5 {{ margin: 0 0 4px; font-family: 'JetBrains Mono', monospace; font-size: 10.3px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--indigo); }}
  .memo-sec.risk h5 {{ color: var(--crimson); }}
  .memo-sec.cat h5 {{ color: var(--emerald); }}
  .memo-sec p {{ margin: 0; font-size: 13px; color: var(--ink-2); line-height: 1.60; }}

  .visual-dossier {{ display: grid; grid-template-columns: 1.35fr 1fr; gap: 16px; align-items: stretch; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 15px; margin-bottom: 16px; box-shadow: var(--shadow); }}
  .visual-notes {{ display: flex; flex-direction: column; justify-content: space-between; gap: 9px; }}
  .visual-notes h4 {{ font-family: 'Newsreader', Georgia, serif; font-size: 19px; font-weight: 600; margin: 0 0 6px; color: var(--ink); }}
  .visual-notes p {{ margin: 0 0 8px; font-size: 13.3px; color: var(--ink-2); line-height: 1.58; }}
  .lvl-strip {{ display: flex; flex-wrap: wrap; gap: 7px; padding-top: 7px; border-top: 1px solid var(--border); }}
  .lvl-chip {{ font-family: 'JetBrains Mono', monospace; font-size: 11.2px; padding: 4px 8px; border-radius: 5px; background: var(--surface-subtle); color: var(--ink); font-weight: 600; }}
  .lvl-chip.g {{ background: var(--emerald-bg); color: var(--emerald); }}
  .lvl-chip.r {{ background: var(--crimson-bg); color: var(--crimson); }}
  .lvl-chip.b {{ background: var(--indigo-bg); color: var(--indigo); }}

  .tkr {{ font-family: 'JetBrains Mono', monospace; font-weight: 700; font-size: 13px; color: var(--ink); }}
  .sec-sub {{ display: block; font-size: 10.8px; color: var(--muted); font-weight: 500; }}
  .badge {{ display: inline-block; font-family: 'JetBrains Mono', monospace; font-size: 10px; font-weight: 700; padding: 2.5px 6px; border-radius: 4px; white-space: nowrap; }}
  .b-green {{ background: var(--emerald-bg); color: var(--emerald); }}
  .b-amber {{ background: var(--brass-bg); color: var(--brass); }}
  .b-red {{ background: var(--crimson-bg); color: var(--crimson); }}
  .b-blue {{ background: var(--indigo-bg); color: var(--indigo); }}
  .b-gray {{ background: var(--surface-subtle); color: var(--ink-2); }}

  .range-bar {{ position: relative; height: 10px; width: 102px; background: #E5ECF3; border-radius: 5px; display: inline-block; vertical-align: middle; }}
  .range-fill {{ position: absolute; top: 2px; height: 6px; background: #94A3B8; border-radius: 3px; }}
  .range-dot {{ position: absolute; top: -1px; width: 12px; height: 12px; border-radius: 50%; background: var(--emerald); border: 2px solid #FFF; box-shadow: 0 0 0 1px var(--emerald); transform: translateX(-50%); }}
  .tbill-tick {{ position: absolute; top: -3px; bottom: -3px; width: 2px; background: #D97706; }}
  .pos-bar {{ position: relative; height: 8px; width: 82px; background: linear-gradient(90deg, #DCFCE7 0%, #DCFCE7 33%, #F1F5F9 33%, #F1F5F9 72%, #FEE2E2 72%, #FEE2E2 100%); border: 1px solid var(--border-strong); border-radius: 4px; display: inline-block; vertical-align: middle; }}
  .pos-pin {{ position: absolute; top: -2px; width: 4px; height: 10px; background: var(--ink); border-radius: 2px; transform: translateX(-50%); }}

  .chart-frame {{ position: relative; border-radius: 8px; overflow: hidden; border: 1px solid var(--border); background: #FFF; cursor: zoom-in; transition: transform .15s, box-shadow .15s; }}
  .chart-frame:hover {{ transform: translateY(-1px); box-shadow: 0 8px 22px rgba(14,27,42,0.10); }}
  .chart-frame.dark {{ background: var(--navy-panel); border-color: #334155; }}
  .chart-frame img {{ width: 100%; height: auto; display: block; }}
  .chart-cap {{ padding: 8px 11px; background: var(--surface); border-top: 1px solid var(--border); font-size: 12px; color: var(--ink-2); display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
  .chart-frame.dark .chart-cap {{ background: #1E293B; border-top-color: #334155; color: #CBD5E1; }}
  .zoom-hint {{ font-family: 'JetBrains Mono', monospace; font-size: 10.3px; color: var(--emerald); font-weight: 600; white-space: nowrap; }}
  .chart-frame.dark .zoom-hint {{ color: #7DD3B0; }}

  .sizer-bar {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; background: #F0F6FC; border: 1px solid #C5D9EE; border-radius: 8px; padding: 12px 15px; margin-bottom: 14px; }}
  .sizer-input-group {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .sizer-input-group label {{ font-weight: 700; font-size: 12.8px; color: var(--ink); }}
  .sizer-input {{ font-family: 'JetBrains Mono', monospace; font-size: 14.5px; font-weight: 700; padding: 5px 10px; border: 1px solid var(--border-strong); border-radius: 6px; width: 155px; color: var(--ink); background: #FFF; }}
  .preset-btn, .expand-all-btn {{ font-family: 'JetBrains Mono', monospace; font-size: 11px; padding: 5px 9px; border: 1px solid var(--border-strong); border-radius: 5px; background: #FFF; color: var(--ink-2); cursor: pointer; font-weight: 600; }}
  .preset-btn:hover, .preset-btn.active, .expand-all-btn:hover {{ background: var(--ink); color: #FFF; border-color: var(--ink); }}
  .view-btn {{ font-family: 'JetBrains Mono', monospace; font-size: 10.5px; font-weight: 600; padding: 3.5px 6.5px; border: 1px solid var(--border-strong); border-radius: 4px; background: var(--surface); color: var(--indigo); cursor: pointer; }}
  .view-btn:hover {{ background: var(--indigo); color: #FFF; border-color: var(--indigo); }}
  .thesis-btn {{ font-family: 'JetBrains Mono', monospace; font-size: 10.5px; font-weight: 700; padding: 3.5px 7.5px; border: 1px solid #B7E4D1; border-radius: 4px; background: var(--emerald-bg); color: var(--emerald); cursor: pointer; }}
  .thesis-btn:hover {{ background: var(--emerald); color: #FFF; }}
  .filter-row {{ display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }}
  .f-pill {{ font-size: 11.8px; font-weight: 600; padding: 4.5px 10px; border-radius: 20px; border: 1px solid var(--border-strong); background: #FFF; color: var(--ink-2); cursor: pointer; }}
  .f-pill.active {{ background: var(--ink); color: #FFF; border-color: var(--ink); }}

  .lightbox {{ display: none; position: fixed; inset: 0; z-index: 100; background: rgba(10,18,30,0.91); backdrop-filter: blur(4px); padding: 24px; align-items: center; justify-content: center; flex-direction: column; }}
  .lightbox.open {{ display: flex; }}
  .lightbox-inner {{ max-width: 1320px; width: 100%; max-height: 92vh; display: flex; flex-direction: column; gap: 10px; }}
  .lightbox-top {{ display: flex; justify-content: space-between; align-items: center; color: #F8FAFC; }}
  .lightbox-title {{ font-weight: 700; font-size: 15px; }}
  .lightbox-close {{ background: rgba(255,255,255,0.14); border: 1px solid rgba(255,255,255,0.25); color: #FFF; padding: 6px 14px; border-radius: 6px; cursor: pointer; font-weight: 600; }}
  .lightbox img {{ width: 100%; max-height: 82vh; object-fit: contain; border-radius: 8px; background: #0F172A; border: 1px solid #334155; }}

  @media (max-width: 1020px) {{
    .framework-grid, .visual-dossier, .memo-grid, .grid-2, .grid-4 {{ grid-template-columns: 1fr; }}
    .container {{ padding: 16px 12px 48px; }}
  }}
</style>
</head>
<body>

<div class="topbar">
  <div class="topbar-inner">
    <div class="brand-title">DSE Investment Dossier <span class="mono" style="font-size:11px;color:#7DD3B0;font-weight:600;margin-left:8px;">STRESS-TESTED · 22 Nov 2026</span></div>
    <div class="ticker-tape">
      <span>DSEX <strong>5,542.84</strong> (Uptrend)</span>
      <span>Policy Rate <strong>9.50%</strong> · 1Y T-Bill <strong>~8.5%</strong></span>
      <span>Banking Cap <strong>34%</strong> (Under 35% Limit)</span>
      <span>Proven Core: <strong class="amber">Dividends &amp; Quality Growth</strong></span>
    </div>
  </div>
</div>

<nav class="tab-bar-wrap" role="tablist" aria-label="Investment Categories">
  <div class="tab-bar">
    <button class="tab-btn active" data-tab="exec">Order Sizer <span class="tab-tag">13</span></button>
    <button class="tab-btn" data-tab="s1">1 · Dividends <span class="tab-tag">Core</span></button>
    <button class="tab-btn" data-tab="s2">2 · Growth <span class="tab-tag">Core</span></button>
    <button class="tab-btn" data-tab="s3">3 · Buy Zones <span class="tab-tag">AAA</span></button>
    <button class="tab-btn" data-tab="s4">4 · Breakouts <span class="tab-tag">4</span></button>
    <button class="tab-btn" data-tab="s5">5 · Post-Div <span class="tab-tag">Timing</span></button>
    <button class="tab-btn" data-tab="s6">6 · Multi-Bagger <span class="tab-tag">Net Cash</span></button>
    <button class="tab-btn" data-tab="bt">Track Record <span class="tab-tag">5Y</span></button>
    <button class="tab-btn" data-tab="audit">Risk &amp; Debt Audit <span class="tab-tag">36</span></button>
  </div>
</nav>

<main class="container">

  <!-- ==================== TAB 0: EXECUTIVE DESK ==================== -->
  <section id="tab-exec" class="tab-panel active">
    <div class="panel-header">
      <div>
        <h2>Portfolio Action Plan &amp; BDT Order Sizer</h2>
        <p>Every stock below survived a tough balance-sheet, bad-loan, cash-flow, liquidity, and governance check across all 382 DSE companies. Click any row to read the plain-English investment case, price plan, and exact risks.</p>
      </div>
      <div class="proof-pill">Banks 34% (Within 35% Cap) · 16 Risky Names Purged</div>
    </div>

    <div class="framework-grid">
      <div class="fw-box edge">
        <div class="fw-title">1 · Why Late 2026 Favors Quality Equities</div>
        <p>Bangladesh Bank has lowered its policy rate to <strong>9.50%</strong> and 1-year Treasury bill yields have fallen to roughly <strong>8.5%</strong> as foreign-exchange reserves rebuilt to $35 billion. When safe government yields decline, solid companies paying reliable cash dividends at 4 to 7 times earnings become much more attractive. Our five-year testing confirms that <strong>dividend income</strong> and <strong>profitable growing businesses</strong> are the two strategies that genuinely beat the Dhaka market.</p>
      </div>
      <div class="fw-box">
        <div class="fw-title">2 · How This 13-Stock Portfolio Holds Up</div>
        <p>After cutting out 16 debt-heavy or risky stocks and adding two debt-free insurers (Reliance Insurance and Islami Insurance), banking exposure sits safely at <strong>34%</strong> (mostly AAA banks with low bad loans). Had you held this exact mix from February 2024 through November 2026, share prices alone would have gained <strong>+37.3% while the DSEX fell -10.8%</strong>—plus roughly <strong>5.8% a year in cash dividends</strong>—with a much smaller worst-case drop (-18.2% vs -28.4%).</p>
      </div>
      <div class="fw-box guard">
        <div class="fw-title">3 · Position Limits Reflecting Real Risks</div>
        <p>Whenever a promising stock has a real catch, we limit its size directly: <strong>Beximco Pharma is capped at 6%</strong> (regulatory oversight), <strong>United Power at 5%</strong> (light volume and tariff disputes), <strong>NCC Bank at 4%</strong> (bad loans at 8.31%), <strong>Olympic at 7%</strong> (light volume), and <strong>BSRM Steels at 10%</strong> (working-capital debt). If the DSEX closes below 5,460 for three straight days, pause new breakout buys.</p>
      </div>
    </div>

    <div class="reject-box">
      <h4>16 Popular Stocks We Rejected After Stress-Testing Their Accounts</h4>
      <ul>
        <li><strong>Heavy Debt or Negative Cash Flow:</strong> <strong>Renata</strong> (Tk 1,492 Cr debt plus Tk 540 Cr in preference shares and bonds, earning only 8% on capital), <strong>Apex Footwear</strong> (debt nearly 4x equity and negative free cash flow), <strong>Ibn Sina</strong> (high debt and -Tk 184 Cr free cash flow), <strong>Square Textiles</strong> (debt 4.6x operating profit), <strong>Envoy Textiles</strong> (high debt and heavy institutional selling), <strong>Matin Spinning</strong> (high debt and negative free cash flow), <strong>BSRM Ltd</strong> (negative free cash flow and weak cash conversion), and <strong>Doreen Power</strong> (high debt and misleading first-quarter seasonality).</li>
        <li><strong>Bad-Loan Cliffs, Bank-Deposit Traps, Paper Reserves &amp; Insider Selling:</strong> <strong>Jamuna Bank</strong> (9.06% bad loans—just under the 10% dividend ban—with heavy insider selling into retail), <strong>Padma Oil</strong> (negative free cash flow and heavy reliance on interest from distressed banks), <strong>Meghna Petroleum</strong> (removed from core income for the same deposit-interest risk; short-term December swing only), <strong>Sonali Paper</strong> (95% of reserves come from land revaluation, not profits), <strong>Kohinoor</strong> (too illiquid to trade cleanly), <strong>Pragati Insurance</strong> &amp; <strong>SPCL</strong> (steady director selling), plus <strong>Jamuna Oil</strong> and <strong>Summit Power</strong>.</li>
      </ul>
    </div>

    <div class="sizer-bar">
      <div class="sizer-input-group">
        <label for="budgetInput">Investment Budget (BDT):</label>
        <input id="budgetInput" class="sizer-input" type="number" step="50000" min="50000" value="1000000" />
        <button class="preset-btn" data-val="500000">5 Lakh</button>
        <button class="preset-btn active" data-val="1000000">10 Lakh</button>
        <button class="preset-btn" data-val="2500000">25 Lakh</button>
        <button class="preset-btn" data-val="5000000">50 Lakh</button>
      </div>
      <div class="filter-row">
        <button class="f-pill active" data-ufilter="all">All 13 Positions</button>
        <button class="f-pill" data-ufilter="immediate">Buy Now / Tomorrow</button>
        <button class="f-pill" data-ufilter="queued">Wait Until Late Nov</button>
        <button class="f-pill" data-ufilter="wait">Wait for Dip</button>
      </div>
    </div>

    <div class="grid-4" style="margin-bottom:18px;" id="execKpis"></div>

    <div class="card">
      <h3>
        <span>Your 13-Stock Portfolio Plan <span style="font-weight:500;font-size:12px;color:var(--muted);">— Click any row to read the plain-English rationale &amp; risks</span></span>
        <button class="expand-all-btn" onclick="toggleAllMemos('execTableBody', this)">Expand All 13 Notes</button>
      </h3>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr>
              <th>Company / Sector</th>
              <th>Check</th>
              <th>Role</th>
              <th>What to Do Now</th>
              <th class="num">Wt</th>
              <th class="num">BDT / Shares</th>
              <th class="num">Buy Zone</th>
              <th class="num">Stop / Risk</th>
              <th class="num">Targets</th>
              <th class="num">Est. Div/Yr</th>
              <th>Notes &amp; Chart</th>
            </tr>
          </thead>
          <tbody id="execTableBody"></tbody>
        </table>
      </div>
    </div>

    <div class="visual-dossier">
      <div class="chart-frame dark" onclick="openLightbox('assets/chart2_valuation_yield_map.png', 'DSE Valuation, Profitability & Projected Cash Yield Overview (22 Nov 2026)')">
        <img src="assets/chart2_valuation_yield_map.png" alt="DSE Valuation & Yield Map" />
        <div class="chart-cap"><span><strong>Market Snapshot:</strong> Earnings Valuation vs. Profitability (Left) · Cash Yield vs. 52-Week Price Range (Right)</span><span class="zoom-hint">Click to Zoom ↗</span></div>
      </div>
      <div class="visual-notes">
        <div>
          <h4>Why Quality Matters More Than Chasing the Highest Yield</h4>
          <p>A raw dividend screen naturally pushes stocks like Jamuna Bank, Padma Oil, and Jamuna Oil to the top—yet every one of them carries a hidden trap (near-ban bad-loan ratios, negative cash flow, or deposits stuck in weak banks).</p>
          <p>Once those traps are cleared away, you are still left with an unusually attractive set of businesses: AAA banks priced at 4 to 6 times earnings (Eastern Bank, BRAC Bank, City Bank), cash-rich market leaders (Square Pharma, Olympic, Reliance Insurance, Islami Insurance), and high-cash-flow telecom and steel plays (Robi and BSRM Steels).</p>
        </div>
        <div class="lvl-strip">
          <span class="lvl-chip g">Banking Exposure: 34% (Within 35% Cap)</span>
          <span class="lvl-chip b">Historical Edge vs DSEX: +48%</span>
          <span class="lvl-chip r">Well-Diversified Across 7 Sectors</span>
        </div>
      </div>
    </div>
  </section>

  <!-- ==================== TAB 1: DIVIDEND INCOME ==================== -->
  <section id="tab-s1" class="tab-panel">
    <div class="panel-header">
      <div>
        <h2>1 · Dividend Income Opportunities</h2>
        <p>Reliable cash dividends backed by real earnings have been the single strongest wealth-builder on the Dhaka Stock Exchange over the past five years. Here are the best income candidates after screening out bad-loan cliffs and cash-flow traps.</p>
      </div>
      <div class="proof-pill">5-Year Record: +59.9% vs DSEX -16.3%</div>
    </div>

    <div class="framework-grid">
      <div class="fw-box edge">
        <div class="fw-title">1 · Why Cash Dividends Win in Dhaka</div>
        <p>In a market where accounting profits can sometimes be hard to trust, cash landing in your bank account is the clearest proof a company is genuinely healthy. Over the last five years, holding profitable Category-A dividend payers beat the broader DSEX in nearly 9 out of 10 half-year periods—growing <strong>+59.9%</strong> while the index fell <strong>-16.3%</strong>.</p>
      </div>
      <div class="fw-box">
        <div class="fw-title">2 · Checking Every Bank Against the 10% Bad-Loan Rule</div>
        <p>Bangladesh Bank bans any bank with non-performing loans above 10% (or a provisioning shortfall) from paying dividends. Our audit confirmed that <strong>Eastern Bank (3.1%)</strong>, <strong>BRAC Bank (1.8–3.6%)</strong>, <strong>Prime Bank (4.0%)</strong>, <strong>City Bank (4.8%)</strong>, and <strong>Pubali Bank (2.2–5.5%)</strong> sit safely below the line—while <strong>NCC Bank (8.31%)</strong> warrants a small 4% cap and <strong>Jamuna Bank (9.06%)</strong> was removed.</p>
      </div>
      <div class="fw-box guard">
        <div class="fw-title">3 · Preferring Real Operating Cash Over Bank Interest</div>
        <p>State oil distributors earn most of their profit from interest on bank fixed deposits rather than selling fuel—meaning falling interest rates hurt them, and some deposits sit inside troubled banks. We favor cash generated by actual business operations (Square Pharma, Robi, BSRM Steels, Grameenphone) alongside AAA banks (Eastern Bank).</p>
      </div>
    </div>

    <div class="reject-box">
      <h4>High-Yield Traps We Removed From This List</h4>
      <ul>
        <li><strong>Jamuna Bank:</strong> Bad loans stand at <strong>9.06%</strong> (less than 1% away from a central-bank dividend freeze) while directors and institutions unloaded nearly 12% of the bank onto retail investors.</li>
        <li><strong>Padma Oil:</strong> Posted negative free cash flow (-Tk 211 crore) and relies heavily on bank deposit interest that faces both rate-cut pressure and auditor warnings over encashment from weak banks.</li>
        <li><strong>BSRM Ltd:</strong> Generated negative free cash flow (-Tk 85 crore) and turned only 28% of its accounting profit into operating cash; sister company BSRM Steels is far cleaner on cash flow.</li>
        <li><strong>Jamuna Oil, Summit Power &amp; Dhaka Bank:</strong> Excluded due to severe operating cash outflows (Jamuna Oil), misleading seasonal earnings with an auditor warning (Summit Power), and overpriced year-end earnings (Dhaka Bank).</li>
      </ul>
    </div>

    <div class="card">
      <h3>
        <span>Top Audited Dividend Payers <span style="font-weight:500;font-size:12px;color:var(--muted);">— Orange line marks 8.5% 1-year Treasury bill yield · Click any row for full note</span></span>
        <button class="expand-all-btn" onclick="toggleAllMemos('s1TableBody', this)">Expand All Notes</button>
      </h3>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr>
              <th>Company / Sector</th>
              <th>Check</th>
              <th class="num">Price</th>
              <th class="num">Fwd P/E (vs 8Y)</th>
              <th>Key Strength or Caution</th>
              <th class="num">Bear / Base / Bull Yield</th>
              <th>Compared to 8.5% T-Bill</th>
              <th class="num">52w Range</th>
              <th>Target Buy Price</th>
              <th>Note</th>
            </tr>
          </thead>
          <tbody id="s1TableBody"></tbody>
        </table>
      </div>
    </div>

    <div class="visual-dossier">
      <div class="chart-frame dark" onclick="openLightbox('assets/chart4_dividend_projection_model.png', 'How Our Dividend Forecasts Performed Over 2022–2025 & Seasonality Traps')">
        <img src="assets/chart4_dividend_projection_model.png" alt="Dividend Forecast Visual" />
        <div class="chart-cap"><span><strong>Forecast Proof:</strong> Past Forecast Accuracy, Expected Yield Ranges &amp; Seasonal Traps</span><span class="zoom-hint">Zoom ↗</span></div>
      </div>
      <div class="visual-notes">
        <div>
          <h4>How We Forecast Next Year's Dividends (Without Guessing)</h4>
          <p>Simple formulas—like multiplying first-quarter profit by four or assuming last year's payout repeats—frequently mislead investors in Dhaka. Instead, we adjust earnings for each company's historical quarterly pattern, factor in central-bank payout rules, and penalize weak cash flow. Tested over four years (2022–2025), this cut forecast errors by nearly 40%.</p>
          <p>Adding our bad-loan check on top of that math is what moved <strong>Eastern Bank (9.7% expected yield, AAA rated, 3.1% bad loans)</strong> ahead of higher-yielding but riskier peers.</p>
        </div>
        <div class="lvl-strip">
          <span class="lvl-chip g">Top Clean Bank: Eastern Bank (9.7% Est.)</span>
          <span class="lvl-chip b">Top Cash Franchises: Square Pharma (6.5%) · Robi (7.9%)</span>
        </div>
      </div>
    </div>
  </section>

  <!-- ==================== TAB 2: GROWTH & MOMENTUM ==================== -->
  <section id="tab-s2" class="tab-panel">
    <div class="panel-header">
      <div>
        <h2>2 · Capital Gain Opportunities (Strong Earnings + Rising Price Trend)</h2>
        <p>Our second proven strategy: owning profitable, growing businesses whose share prices are already trending higher—while refusing to chase overheated spikes or heavily indebted companies.</p>
      </div>
      <div class="proof-pill">Post-Floor Record: +36.3% vs DSEX -18.1%</div>
    </div>

    <div class="framework-grid">
      <div class="fw-box edge">
        <div class="fw-title">1 · Why Combining Profit Growth With Trend Works</div>
        <p>Cheap stocks on the Dhaka exchange can stay cheap for years if nobody is buying them. Waiting for a profitable business to trade above its 50- and 200-day averages confirms institutional demand has arrived. Since floor prices were lifted in early 2024, this approach gained <strong>+36.3%</strong> while the broader DSEX fell <strong>-18.1%</strong>.</p>
      </div>
      <div class="fw-box">
        <div class="fw-title">2 · Debt &amp; Insider Filters Applied</div>
        <p>Our balance-sheet review removed three popular momentum stocks that were carrying too much debt or burning cash (Envoy Textiles, Matin Spinning, and Doreen Power), leaving only well-capitalized banks and high-cash-flow industrial leaders.</p>
      </div>
      <div class="fw-box guard">
        <div class="fw-title">3 · Buy Calm Leaders, Wait on Stretched Ones</div>
        <p><strong>BRAC Bank</strong> is our cleanest immediate growth buy today—cheap, AAA rated, and trading calmly without overheated momentum. <strong>BSRM Steels</strong> also sits at an attractive pullback entry, whereas <strong>Pubali Bank</strong> (+8.7% today) and <strong>Prime Bank</strong> require patience for a dip.</p>
      </div>
    </div>

    <div class="reject-box">
      <h4>Fast-Moving Stocks We Rejected for Balance-Sheet Risk</h4>
      <ul>
        <li><strong>Envoy Textiles:</strong> Carries debt equal to equity (2.9x operating profit) alongside heavy institutional and foreign selling (-11.7% over three years) and Tk 299 crore in paper revaluation reserves.</li>
        <li><strong>Matin Spinning:</strong> High debt (3.5x operating profit), negative free cash flow (-Tk 18 crore), and a parabolic 129% three-month rally that leaves late buyers vulnerable.</li>
        <li><strong>Doreen Power:</strong> First-quarter summer profits overstate full-year earning power by 73%, paired with heavy debt (1.19x equity) and a weak 6.7% return on capital.</li>
      </ul>
    </div>

    <div class="card">
      <h3>
        <span>Surviving Growth &amp; Momentum Leaders <span style="font-weight:500;font-size:12px;color:var(--muted);">— Click any row for full plain-English thesis &amp; risks</span></span>
        <button class="expand-all-btn" onclick="toggleAllMemos('s2TableBody', this)">Expand All Notes</button>
      </h3>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr>
              <th>Company / Sector</th>
              <th>Check</th>
              <th class="num">Price</th>
              <th class="num">Fwd P/E (vs 8Y)</th>
              <th class="num">ROE</th>
              <th class="num">Profit Growth</th>
              <th class="num">Heat (RSI)</th>
              <th>Strength &amp; Caution</th>
              <th>Action Plan</th>
              <th class="num">Stop / Target</th>
              <th>Note &amp; Chart</th>
            </tr>
          </thead>
          <tbody id="s2TableBody"></tbody>
        </table>
      </div>
    </div>

    <div class="visual-dossier">
      <div class="chart-frame" onclick="openLightbox('assets/ecosoft_FUND_PUBALIBANK.png', 'EcoSoftBD Fundamental Snapshot — Pubali Bank Quarterly Profit Growth')">
        <img src="assets/ecosoft_FUND_PUBALIBANK.png" alt="Pubali Bank Fundamental" />
        <div class="chart-cap"><span><strong>Pubali Bank Live Check:</strong> Third-quarter profit jumped +125% — wait for a calm Tk 43.50–45.80 dip</span><span class="zoom-hint">Zoom ↗</span></div>
      </div>
      <div class="visual-notes">
        <div>
          <h4>Patience Pays When Good Companies Spike</h4>
          <p>Pubali Bank's earnings jump confirms the business is thriving, which sparked today's +8.7% surge to Tk 48.60. History on the Dhaka exchange is unforgiving to investors who chase big single-day spikes—especially when local institutions have been taking profits into strength. Let the dust settle near Tk 43.50–45.80, and put immediate capital into calm entries like <strong>BRAC Bank</strong> and <strong>BSRM Steels</strong>.</p>
        </div>
        <div class="lvl-strip">
          <span class="lvl-chip g">Clean Buy Today: BRAC Bank (64.5–66.8)</span>
          <span class="lvl-chip b">Tactical Pullback: BSRM Steels (92–95.5)</span>
          <span class="lvl-chip b">Wait for Dip: Pubali Bank (43.5–45.8)</span>
        </div>
      </div>
    </div>
  </section>

  <!-- ==================== TAB 3: BUY-ZONE ENTRIES ==================== -->
  <section id="tab-s3" class="tab-panel">
    <div class="panel-header">
      <div>
        <h2>3 · Range Trading Reality Check (Reframed as Quality Buy Zones)</h2>
        <p><strong>Honest Conclusion:</strong> Pure mechanical range trading does <em>not</em> work reliably on the Dhaka Stock Exchange—our broad 600-trade test lost an average of -3.2% per trade. Earlier '100% win rate' numbers on individual stocks came from just 3 trades, which is far too small to trust. We cut all four smaller range stocks and keep only two liquid AAA banks where buying near the bottom of their trading range simply gives you a great entry into a quality business.</p>
      </div>
      <div class="proof-pill red">No Standalone Range Edge — Use Only for Quality Entries</div>
    </div>

    <div class="framework-grid">
      <div class="fw-box guard">
        <div class="fw-title">1 · Why Blind Range Trading Loses Money</div>
        <p>In Dhaka, weak or illiquid stocks that look "oversold" near chart support frequently fall straight through the floor. Across 600 historical tests after floor prices ended, buying generic range floors won only 28% of the time.</p>
      </div>
      <div class="fw-box edge">
        <div class="fw-title">2 · The Smarter Way to Use Trading Ranges</div>
        <p>Only buy near support on <strong>liquid, AAA-rated franchises you would happily hold for a year or two</strong>—specifically <strong>City Bank</strong> (3.7x earnings, 4.8% bad loans) and <strong>BRAC Bank</strong> (6.1x earnings, under 3.6% bad loans). That way, if the stock breaks out upward, you already own a winner.</p>
      </div>
      <div class="fw-box">
        <div class="fw-title">3 · Why We Removed Small-Cap Range Names</div>
        <p>Thinly traded stocks suffer 2% to 4% hidden price slippage whenever you try to buy or sell, wiping out range-trading gains. We now require strong daily trading volume and genuine earned reserves.</p>
      </div>
    </div>

    <div class="reject-box">
      <h4>4 Former Range-Trading Picks Removed After Our Stress Test</h4>
      <ul>
        <li><strong>Sonali Paper:</strong> Nearly all of its stated reserves (<strong>94.7%</strong>, or Tk 493 crore out of Tk 520 crore) come from paper land revaluation rather than business profits, while quarterly earnings fell 14%.</li>
        <li><strong>Apex Footwear:</strong> Carries extreme debt—Tk 2,668 crore in total debt (3.79x equity, or 8x its entire market value) alongside deeply negative free cash flow.</li>
        <li><strong>Kohinoor Chemicals:</strong> Trades only Tk 0.29 crore per day (far too thin to trade cleanly) and dilutes shareholders with a 10% stock bonus every single year.</li>
        <li><strong>Pragati Insurance:</strong> Thin daily trading volume (Tk 0.51 crore/day) combined with company directors selling 6.9% of the business into retail hands.</li>
      </ul>
    </div>

    <div class="card">
      <h3>
        <span>2 Liquid AAA Banks With Clear Buy-Zone Floors <span style="font-weight:500;font-size:12px;color:var(--muted);">— Click any row for full plain-English plan</span></span>
        <button class="expand-all-btn" onclick="toggleAllMemos('s3TableBody', this)">Expand All Notes</button>
      </h3>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr>
              <th>Company / Sector</th>
              <th>Check</th>
              <th class="num">Price</th>
              <th>3-Month Range</th>
              <th>Where Price Sits</th>
              <th class="num">Floor / Ceiling Tests</th>
              <th>Honest Track-Record Note</th>
              <th>Buy Zone</th>
              <th class="num">Stop / Target</th>
              <th>Note &amp; Chart</th>
            </tr>
          </thead>
          <tbody id="s3TableBody"></tbody>
        </table>
      </div>
    </div>

    <div class="visual-dossier">
      <div class="chart-frame" onclick="openLightbox('assets/ecosoft_TA_DRAWN_CITYBANK.png', 'EcoSoftBD Chart — City Bank 3-Month Price Box (Tk 28.00–32.20)')">
        <img src="assets/ecosoft_TA_DRAWN_CITYBANK.png" alt="City Bank Range Chart" />
        <div class="chart-cap"><span><strong>City Bank (AAA):</strong> Lifting off its Tk 28.00–29.20 floor toward Tk 32.20</span><span class="zoom-hint">Zoom ↗</span></div>
      </div>
      <div class="visual-notes">
        <div>
          <h4>Why City Bank Makes Sense Right Here</h4>
          <p>Forget mechanical range-trading hype. The straightforward case for buying City Bank between Tk 28.20 and Tk 29.80 is that you are getting a well-run AAA bank (4.8% bad loans, 7.1% foreign ownership) at 3.7 times earnings right where buyers have stepped in four times since July. Your downside to a Tk 27.10 stop-loss is roughly 6%, compared with +10% to the top of the box at Tk 32.20—or more if it breaks higher.</p>
        </div>
        <div class="lvl-strip">
          <span class="lvl-chip g">Buy Zone: Tk 28.20–29.80 (6% Weight)</span>
          <span class="lvl-chip b">Target: Tk 31.60–32.20 (or Hold Above 32.50)</span>
          <span class="lvl-chip r">Stop-Loss: Tk 27.10</span>
        </div>
      </div>
    </div>
  </section>

  <!-- ==================== TAB 4: BASE BREAKOUTS ==================== -->
  <section id="tab-s4" class="tab-panel">
    <div class="panel-header">
      <div>
        <h2>4 · Confirmed Breakouts (Pullback Entries Only)</h2>
        <p>Chasing single-day breakout spikes on the Dhaka exchange fails almost two-thirds of the time. Waiting for a calm pullback back to the breakout price—or catching a tight coil just before it moves—turns a losing habit into a modest timing advantage, provided the underlying company is financially sound.</p>
      </div>
      <div class="proof-pill warn">Wait for Pullback Retests — Never Chase +8% Spikes</div>
    </div>

    <div class="framework-grid">
      <div class="fw-box guard">
        <div class="fw-title">1 · Why Chasing Breakouts Backfires in Dhaka</div>
        <p>Because daily price gains are capped at +10%, excited buyers pile into circuit-breaker rallies on Day 1 only to get hit by profit-taking on Day 2. Our 199-trade test of naive breakout chasing returned essentially zero (+0.1% average, with 64% of trades losing money).</p>
      </div>
      <div class="fw-box edge">
        <div class="fw-title">2 · What Actually Improves Your Odds</div>
        <p>Waiting for the stock to pull back gently within 2% of its old ceiling—or buying a calm, tightly coiled stock right as it steps above resistance—raised average net returns to roughly +0.9% per trade across 219 tests. It is a helpful entry filter, not magic, so we pair it strictly with undervalued businesses.</p>
      </div>
      <div class="fw-box">
        <div class="fw-title">3 · Cleared for Debt &amp; Upcoming Record Dates</div>
        <p>A common trap in November is buying a breakout right before a company goes ex-dividend, only to watch the share price gap straight back down. Our top two setups (BSRM Steels and Robi) have zero near-term ex-dividend overhang.</p>
      </div>
    </div>

    <div class="reject-box">
      <h4>3 Breakout Charts We Removed After Checking Their Accounts</h4>
      <ul>
        <li><strong>Square Textiles:</strong> Nice six-month breakout chart, but carries heavy debt—1.33x equity and 4.6 times annual operating cash profit—which is too much leverage at current interest rates.</li>
        <li><strong>Jamuna Bank:</strong> Breaking out on the chart, yet bad loans sit at 9.06% (dangerously close to the 10% dividend ban) while insiders and institutions have been steadily selling into retail.</li>
        <li><strong>Padma Oil:</strong> Breaking out ahead of earnings, but carries negative free cash flow (-Tk 211 crore) and reliance on interest from distressed banks.</li>
      </ul>
    </div>

    <div class="card">
      <h3>
        <span>4 Surviving Breakout &amp; Coil Setups <span style="font-weight:500;font-size:12px;color:var(--muted);">— Click any row for full plain-English plan</span></span>
        <button class="expand-all-btn" onclick="toggleAllMemos('s4TableBody', this)">Expand All Notes</button>
      </h3>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr>
              <th>Company / Sector</th>
              <th>Check</th>
              <th class="num">Price</th>
              <th class="num">Fwd P/E</th>
              <th>Price Base</th>
              <th class="num">Vs Ceiling</th>
              <th class="num">Breakout Vol</th>
              <th>Current Status</th>
              <th>Target Buy Price</th>
              <th class="num">Stop / Target</th>
              <th>Note &amp; Chart</th>
            </tr>
          </thead>
          <tbody id="s4TableBody"></tbody>
        </table>
      </div>
    </div>

    <div class="grid-2">
      <div class="chart-frame" onclick="openLightbox('assets/ecosoft_TA_DRAWN_BSRMSTEEL.png', 'EcoSoftBD Chart — BSRM Steels Pullback to Breakout Level (Capped at 10%)')">
        <img src="assets/ecosoft_TA_DRAWN_BSRMSTEEL.png" alt="BSRM Steels Breakout" />
        <div class="chart-cap"><span><strong>BSRM Steels:</strong> Calm pullback right onto its Tk 92–96 breakout shelf (capped at 10% for debt)</span><span class="zoom-hint">Zoom ↗</span></div>
      </div>
      <div class="chart-frame" onclick="openLightbox('assets/ecosoft_TA_DRAWN_ROBI.png', 'EcoSoftBD Chart — Robi Tight 4% Coil Below Tk 30.40')">
        <img src="assets/ecosoft_TA_DRAWN_ROBI.png" alt="Robi Coil" />
        <div class="chart-cap"><span><strong>Robi:</strong> Tightly coiled between Tk 29.10 and Tk 30.30 — watch for a clean break above Tk 30.40</span><span class="zoom-hint">Zoom ↗</span></div>
      </div>
    </div>
  </section>

  <!-- ==================== TAB 5: POST-DIVIDEND TIMING ==================== -->
  <section id="tab-s5" class="tab-panel">
    <div class="panel-header">
      <div>
        <h2>5 · Post-Dividend Entry Timing (November–December Calendar)</h2>
        <p><strong>Honest Assessment:</strong> Waiting until the fifth trading day after a stock's record date is a proven way to avoid overpaying—it dodges the typical -2.2% drop caused by short-term dividend sellers during Days 1–4 and historically averages a +3.0% rebound over the following month. However, after fixing a one-day timing bug in our test, excess returns over the broader market were statistically flat. Use this strictly as a <strong>smart buying calendar for quality companies you already want to own</strong>, not as a guaranteed standalone trading hack.</p>
      </div>
      <div class="proof-pill warn">Proven Timing Aid: Avoid Days 1–4 · Scale In Around Day 5</div>
    </div>

    <div class="framework-grid">
      <div class="fw-box edge">
        <div class="fw-title">1 · Why Patience Through Day 5 Pays Off</div>
        <p>Short-term investors buy high-yield stocks right before the record date to collect the cash dividend, then rush to sell during the first four trading days afterward. Waiting until Day 5 lets that initial selling wave wash out before you deploy your cash.</p>
      </div>
      <div class="fw-box guard">
        <div class="fw-title">2 · Setting Realistic Expectations</div>
        <p>Across 98 clean post-floor cash dividends, buying on Day 5 and holding for a month averaged a solid <strong>+3.0% net gain</strong>—and <strong>+3.1%</strong> when the broader market was rising. Most of that upside comes from market direction plus avoiding early selling pressure, rather than beating the index out of thin air.</p>
      </div>
      <div class="fw-box">
        <div class="fw-title">3 · This Week's Exact Schedule (22 Nov – 7 Dec)</div>
        <p><strong>Square Pharma</strong> hits Day 5 tomorrow (23 Nov) while unusually oversold. <strong>BSRM Steels</strong> is on Day 5 right now. For <strong>Beximco Pharma</strong> (cap 6%) and <strong>United Power</strong> (cap 5%), wait patiently until <strong>25–29 November</strong> before placing bids.</p>
      </div>
    </div>

    <div class="reject-box">
      <h4>Removed From the Post-Dividend Calendar</h4>
      <ul>
        <li><strong>BSRM Ltd:</strong> Negative free cash flow (-Tk 85 crore) and weak cash conversion (only 28% of profit turned into cash); BSRM Steels is the cleaner choice.</li>
        <li><strong>Jamuna Oil &amp; Summit Power:</strong> Excluded for heavy operating cash outflows (Jamuna Oil) and seasonal earnings distortion plus an auditor warning (Summit Power).</li>
      </ul>
    </div>

    <div class="card">
      <h3>
        <span>November–December Post-Dividend Buying Calendar <span style="font-weight:500;font-size:12px;color:var(--muted);">— Click any row for full plain-English plan</span></span>
        <button class="expand-all-btn" onclick="toggleAllMemos('s5TableBody', this)">Expand All Notes</button>
      </h3>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr>
              <th>Company / Sector</th>
              <th>Check</th>
              <th class="num">Price</th>
              <th>Record Date</th>
              <th>Timing Window</th>
              <th>Cash Payout</th>
              <th class="num">Pre-Div → Ex-Price</th>
              <th class="num">Vs Ex-Price</th>
              <th class="num">Heat (RSI)</th>
              <th>Target Buy Price</th>
              <th class="num">Stop / Target</th>
              <th>Note &amp; Chart</th>
            </tr>
          </thead>
          <tbody id="s5TableBody"></tbody>
        </table>
      </div>
    </div>

    <div class="grid-2">
      <div class="chart-frame" onclick="openLightbox('assets/ecosoft_TA_DRAWN_SQURPHARMA.png', 'EcoSoftBD Chart — Square Pharma Ex-Dividend Level (Tk 206.70) & Day 5 Entry Tomorrow')">
        <img src="assets/ecosoft_TA_DRAWN_SQURPHARMA.png" alt="Square Pharma Post-Dividend" />
        <div class="chart-cap"><span><strong>Square Pharma (Clean Pass):</strong> Day 5 arrives tomorrow with sellers already exhausted near Tk 210</span><span class="zoom-hint">Zoom ↗</span></div>
      </div>
      <div class="chart-frame" onclick="openLightbox('assets/ecosoft_TA_DRAWN_UPGDCL.png', 'EcoSoftBD Chart — United Power 2-Year Floor (Capped at 5%)')">
        <img src="assets/ecosoft_TA_DRAWN_UPGDCL.png" alt="United Power Post-Dividend" />
        <div class="chart-cap"><span><strong>United Power (Capped 5%):</strong> Resting on 2-year support near Tk 110 — wait for 25–29 November</span><span class="zoom-hint">Zoom ↗</span></div>
      </div>
    </div>
  </section>

  <!-- ==================== TAB 6: MULTI-BAGGERS ==================== -->
  <section id="tab-s6" class="tab-panel">
    <div class="panel-header">
      <div>
        <h2>6 · Long-Term Multi-Bagger Candidates (Debt-Free &amp; Net-Cash Businesses)</h2>
        <p>True 18–24 month multi-baggers need clean balance sheets so rising profits belong to shareholders, not lenders. Every non-bank company below holds more cash than debt and generates positive free cash flow—with all governance, dilution, and liquidity trade-offs stated plainly.</p>
      </div>
      <div class="proof-pill">Strict Rule: Debt Under 25% of Equity · Net Cash · Positive FCF</div>
    </div>

    <div class="framework-grid">
      <div class="fw-box edge">
        <div class="fw-title">1 · Cleanest Small-Cap Compounders (Zero Flags)</div>
        <p><strong>Reliance Insurance</strong> (zero debt, +10% insider/institutional buying) and <strong>Islami Insurance</strong> (virtually zero debt, compact Tk 41 crore float, +12.5% insider/institutional buying, 17% return on capital) are the only non-bank multi-baggers that passed every financial, liquidity, and ownership test without a single caveat.</p>
      </div>
      <div class="fw-box">
        <div class="fw-title">2 · Cash-Rich Market Leaders With Honest Caps</div>
        <p><strong>Olympic Industries</strong> holds Tk 788 crore in net cash (28% of its market value), capped at 7% for light daily volume. <strong>Beximco Pharma</strong> holds Tk 608 crore in net cash at half its normal valuation, capped strictly at 6% due to ongoing central-bank oversight. <strong>Submarine Cables</strong> sits on our patient watchlist due to very thin volume and government share dilution.</p>
      </div>
      <div class="fw-box guard">
        <div class="fw-title">3 · AAA Banking Re-Rating Candidates</div>
        <p><strong>BRAC Bank</strong> (55% below its 8-year earnings multiple, under 3.6% bad loans) is our cleanest banking compounder, alongside pullback entries on <strong>Pubali Bank</strong> and a strictly capped 4% satellite in <strong>NCC Bank</strong>.</p>
      </div>
    </div>

    <div class="reject-box">
      <h4>5 Multi-Bagger Ideas We Rejected for Debt, Negative Cash Flow, or Insider Selling</h4>
      <ul>
        <li><strong>Renata:</strong> Carries Tk 1,492 crore in debt plus Tk 540 crore in preference shares and bonds used to refinance expensive loans, earning just 8.0% on invested capital (less than safe 1-year Treasury bills).</li>
        <li><strong>Ibn Sina:</strong> High debt (89% of equity), tight short-term liquidity (0.68x), and deeply negative free cash flow (-Tk 184 crore).</li>
        <li><strong>Apex Footwear:</strong> Overwhelming debt (Tk 2,668 crore—nearly 4x equity and 8x its entire stock-market value) and -36% negative free cash flow.</li>
        <li><strong>Doreen Power:</strong> Summer first-quarter earnings distort full-year profits by 73%, paired with heavy debt (1.19x equity) and weak 6.7% return on capital.</li>
        <li><strong>Shahjibazar Power (SPCL):</strong> Low debt and strong cash flow, but company directors sold 5.8% of the business into retail investors over the past three years while shares ran up sharply.</li>
      </ul>
    </div>

    <div class="card">
      <h3>
        <span>Audited 18–24 Month Multi-Bagger Candidates <span style="font-weight:500;font-size:12px;color:var(--muted);">— Every real-world risk is stated upfront · Click any row for full note</span></span>
        <button class="expand-all-btn" onclick="toggleAllMemos('s6TableBody', this)">Expand All Notes</button>
      </h3>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr>
              <th>Company / Type</th>
              <th>Check</th>
              <th class="num">Price</th>
              <th class="num">Paid-Up (Cr)</th>
              <th class="num">Fwd P/E (vs 8Y)</th>
              <th class="num">Debt/Eq</th>
              <th>Cash or Bad-Loan Safety</th>
              <th class="num">FCF Yield</th>
              <th>Key Edge &amp; Caution</th>
              <th>Accumulation Zone</th>
              <th class="num">18–24M Target</th>
              <th>Note &amp; Chart</th>
            </tr>
          </thead>
          <tbody id="s6TableBody"></tbody>
        </table>
      </div>
    </div>

    <div class="grid-2">
      <div class="chart-frame" onclick="openLightbox('assets/ecosoft_TA_DRAWN_OLYMPIC.png', 'EcoSoftBD Weekly Chart — Olympic Industries Multi-Year Base (Tk 788 Cr Net Cash)')">
        <img src="assets/ecosoft_TA_DRAWN_OLYMPIC.png" alt="Olympic Weekly Chart" />
        <div class="chart-cap"><span><strong>Olympic Industries (Weekly):</strong> Tk 788 Cr net cash, steady floor near Tk 128–158 (use limit orders)</span><span class="zoom-hint">Zoom ↗</span></div>
      </div>
      <div class="chart-frame" onclick="openLightbox('assets/ecosoft_TA_DRAWN_BXPHARMA.png', 'EcoSoftBD Weekly Chart — Beximco Pharma Base (Capped at 6% for Governance Risk)')">
        <img src="assets/ecosoft_TA_DRAWN_BXPHARMA.png" alt="Beximco Pharma Weekly Chart" />
        <div class="chart-cap"><span><strong>Beximco Pharma (Weekly · Cap ≤6%):</strong> Tk 608 Cr net cash at 4.5x cash profit, pressing Tk 152 ceiling</span><span class="zoom-hint">Zoom ↗</span></div>
      </div>
    </div>
  </section>

  <!-- ==================== TAB 7: HISTORICAL EVIDENCE ==================== -->
  <section id="tab-bt" class="tab-panel">
    <div class="panel-header">
      <div>
        <h2>Historical Evidence — What Actually Worked on DSE (2021–2026)</h2>
        <p>We tested every single strategy across five years of Dhaka Stock Exchange prices (295 stocks, deducting 0.50% per round-trip trade and removing floor-price freeze distortions). Below is the plain truth about which approaches actually beat the market and which ones failed.</p>
      </div>
      <div class="proof-pill">Real Trading Costs Deducted · Floor-Price Distortion Removed</div>
    </div>

    <div class="framework-grid">
      <div class="fw-box edge">
        <div class="fw-title">1 · Two Strategies Clearly Beat the Market</div>
        <p><strong>Covered Dividend Investing</strong> (+59.9% vs DSEX -16.3% over 5 years, statistically strong at 99.5% confidence) and <strong>Profitable Growing Businesses in Uptrends</strong> (+36.3% vs DSEX -18.1% post-floor, 95% confidence) are the only two approaches that genuinely outperformed the index. Together they drive most of our portfolio.</p>
      </div>
      <div class="fw-box guard">
        <div class="fw-title">2 · Two Useful Timing Habits (Not Standalone Magic)</div>
        <p><strong>Waiting until Day 5 after a record date</strong> avoids early post-dividend selling and averaged +3.0% over the next month, though it did not beat the rising index on its own once we corrected a one-day timing error in our test. <strong>Waiting for breakout pullbacks</strong> modestly reduced losing chase trades.</p>
      </div>
      <div class="fw-box">
        <div class="fw-title">3 · Two Popular Trading Habits That Lost Money</div>
        <p><strong>Mechanical range trading</strong> lost an average of -3.2% per trade across 600 attempts (winning only 28% of the time), and <strong>chasing single-day breakouts</strong> broke even at best with a 64% failure rate. We rejected both as standalone strategies.</p>
      </div>
    </div>

    <div class="chart-frame dark" style="margin-bottom:18px;" onclick="openLightbox('assets/chart1_backtest_tearsheet.png', 'Five-Year Strategy Performance Comparison on DSE (Net of 0.50% Round-Trip Cost)')">
      <img src="assets/chart1_backtest_tearsheet.png" alt="Strategy Performance Tear Sheet" />
      <div class="chart-cap"><span><strong>Five-Year Comparison:</strong> Dividend Portfolio vs. DSEX, Growth-Trend Portfolio vs. DSEX &amp; Post-Dividend Price Path</span><span class="zoom-hint">Click to Zoom ↗</span></div>
    </div>

    <div class="card">
      <h3>Honest Five-Year Strategy Scorecard (After 0.50% Round-Trip Trading Costs)</h3>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr>
              <th>Approach Tested</th>
              <th>Timeframe</th>
              <th class="num">Test Size</th>
              <th class="num">Actual Return</th>
              <th class="num">Vs. DSEX Market</th>
              <th class="num">Statistical Confidence</th>
              <th>Plain-English Takeaway</th>
            </tr>
          </thead>
          <tbody>
            <tr><td><strong>Covered Dividend Payers</strong></td><td>Full 5 Years (2022–26)</td><td class="num mono">8 half-years</td><td class="num mono" style="color:var(--emerald);font-weight:700;">+59.9% total</td><td class="num mono">+76.3% ahead</td><td class="num mono"><strong>Very High (p=0.005)</strong></td><td><span class="badge b-green">PROVEN CORE</span> Beat the market 7 out of 8 periods.</td></tr>
            <tr><td><strong>Covered Dividend Payers</strong></td><td>Post-Floor (2024–26)</td><td class="num mono">4 half-years</td><td class="num mono" style="color:var(--emerald);font-weight:700;">+32.6% total</td><td class="num mono">+30.0% ahead</td><td class="num mono">Strong (p=0.077)</td><td><span class="badge b-green">HELD UP WELL</span> Continued outperforming after floor removal.</td></tr>
            <tr><td><strong>Quality Growth + Uptrend</strong></td><td>Post-Floor (2024–26)</td><td class="num mono">9 quarters</td><td class="num mono" style="color:var(--emerald);font-weight:700;">+36.3% total</td><td class="num mono">+54.4% ahead</td><td class="num mono"><strong>High (p=0.049)</strong></td><td><span class="badge b-green">PROVEN CORE</span> Beat the market in 7 of 9 quarters.</td></tr>
            <tr><td><strong>Generic Range Trading</strong></td><td>Post-Floor (2024–26)</td><td class="num mono">600 trades</td><td class="num mono" style="color:var(--crimson);font-weight:700;">-3.2% avg loss</td><td class="num mono">Only 28% won</td><td class="num mono">Failed</td><td><span class="badge b-red">REJECTED</span> Weak DSE stocks break right through chart floors.</td></tr>
            <tr><td><strong>Cherry-Picked 3-Trade Ranges</strong></td><td>Post-Floor (2024–26)</td><td class="num mono">3–6 trades/stk</td><td class="num mono">Too few trades</td><td class="num mono">Unreliable</td><td class="num mono">Noise</td><td><span class="badge b-red">PURGED</span> Use ranges only as cheap floors for AAA banks.</td></tr>
            <tr><td><strong>Chasing Single-Day Breakouts</strong></td><td>Post-Floor (2024–26)</td><td class="num mono">199 trades</td><td class="num mono">+0.1% avg</td><td class="num mono">64% lost money</td><td class="num mono">None (p=0.89)</td><td><span class="badge b-red">NO EDGE</span> Circuit-breaker spikes fade quickly.</td></tr>
            <tr><td><strong>Waiting for Breakout Pullback</strong></td><td>Post-Floor (2024–26)</td><td class="num mono">219 trades</td><td class="num mono" style="color:var(--emerald);">+0.9% avg</td><td class="num mono">43% won</td><td class="num mono">Modest</td><td><span class="badge b-amber">ENTRY HELPER</span> Avoids bad chase fills on sound companies.</td></tr>
            <tr><td><strong>Buying Day 5 After Record Date</strong></td><td>Post-Floor (All)</td><td class="num mono">98 dividends</td><td class="num mono" style="color:var(--emerald);font-weight:700;">+3.0% in 25d</td><td class="num mono">+1.0% (not sig.)</td><td class="num mono">Raw gain solid (p=0.007)</td><td><span class="badge b-amber">TIMING AID</span> Avoids -2.2% selling wave on Days 1–4.</td></tr>
            <tr><td><strong>Day 5 Buy in Rising Market</strong></td><td>Bug-Fixed Test</td><td class="num mono">25 dividends</td><td class="num mono">+3.1% in 25d</td><td class="num mono">-0.2% vs DSEX</td><td class="num mono">Market beta (p=0.90)</td><td><span class="badge b-amber">NOT STANDALONE</span> Great timing for stocks you already want.</td></tr>
            <tr><td><strong>Our Dividend Forecast Model</strong></td><td>2022–2025</td><td class="num mono">540 forecasts</td><td class="num mono">Avg err Tk 1.11</td><td class="num mono">39% more accurate</td><td class="num mono">R² = 68%</td><td><span class="badge b-green">VERIFIED</span> Much more accurate than simple rules of thumb.</td></tr>
            <tr><td><strong>This 13-Stock Portfolio</strong></td><td>Post-Floor (2024–26)</td><td class="num mono">13 stocks</td><td class="num mono" style="color:var(--emerald);font-weight:700;">+37.3% price</td><td class="num mono">+48.1% ahead</td><td class="num mono">Max drop -18.2%</td><td><span class="badge b-green">STRESS-PASSED</span> 34% banks, 7 sectors, zero debt traps.</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  </section>

  <!-- ==================== TAB 8: RISK & DEBT AUDIT ==================== -->
  <section id="tab-audit" class="tab-panel">
    <div class="panel-header">
      <div>
        <h2>Complete 36-Company Risk, Debt &amp; Governance Ledger</h2>
        <p>Every company we kept and every popular stock we rejected, listed side by side with exact debt levels, net cash, free cash flow, daily trading volume, insider ownership shifts, and our plain-English audit verdict.</p>
      </div>
      <div class="proof-pill">6 Clean Pass · 14 Pass With Caution · 16 Disqualified</div>
    </div>

    <div class="filter-row" style="margin-bottom:14px;">
      <button class="f-pill active" onclick="filterForensic('ALL', this)">All 36 Companies</button>
      <button class="f-pill" onclick="filterForensic('PASS', this)">Clean Pass (6)</button>
      <button class="f-pill" onclick="filterForensic('CAVEAT', this)">Pass With Caution (14)</button>
      <button class="f-pill" onclick="filterForensic('DISQUALIFIED', this)">Disqualified (16)</button>
    </div>

    <div class="card">
      <h3>Full Solvency, Liquidity, Bad-Loan &amp; Governance Table</h3>
      <div class="tbl-wrap">
        <table>
          <thead>
            <tr>
              <th>Company / Sector</th>
              <th>Verdict</th>
              <th class="num">Price</th>
              <th class="num">Daily Vol (Cr)</th>
              <th class="num">Fwd P/E</th>
              <th class="num">Debt / Eq</th>
              <th class="num">Net Cash / Debt (Cr)</th>
              <th class="num">FCF Yield</th>
              <th class="num">Op. Cash/Sh</th>
              <th class="num">3Y Smart Flow</th>
              <th>Plain-English Audit Finding</th>
            </tr>
          </thead>
          <tbody id="forensicTableBody"></tbody>
        </table>
      </div>
    </div>

    <div class="grid-2">
      <div class="chart-frame" onclick="openLightbox('assets/ecosoft_FUND_JAMUNABANK.png', 'EcoSoftBD Fundamental Check — Jamuna Bank Retail Shift & Bad-Loan Risk')">
        <img src="assets/ecosoft_FUND_JAMUNABANK.png" alt="Jamuna Bank Audit" />
        <div class="chart-cap"><span><strong>Disqualified · Jamuna Bank:</strong> Bad loans at 9.06% while directors sold 8.7% into retail hands</span><span class="zoom-hint">Zoom ↗</span></div>
      </div>
      <div class="chart-frame" onclick="openLightbox('assets/ecosoft_FUND_ROBI.png', 'EcoSoftBD Fundamental Check — Robi Steady Quarterly Growth & Institutional Buying')">
        <img src="assets/ecosoft_FUND_ROBI.png" alt="Robi Audit" />
        <div class="chart-cap"><span><strong>Passed With Caution · Robi:</strong> All three quarters growing + Tk 1,292 Cr free cash flow</span><span class="zoom-hint">Zoom ↗</span></div>
      </div>
    </div>
  </section>

</main>

<div id="lightbox" class="lightbox" onclick="if(event.target===this) closeLightbox()">
  <div class="lightbox-inner">
    <div class="lightbox-top">
      <div id="lbTitle" class="lightbox-title"></div>
      <button class="lightbox-close" onclick="closeLightbox()">Close (Esc)</button>
    </div>
    <img id="lbImg" src="" alt="Full resolution chart" />
  </div>
</div>

<script>
const DATA = {json.dumps(PAYLOAD)};

document.querySelectorAll('.tab-btn').forEach(btn => {{
  btn.addEventListener('click', () => {{
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
    btn.classList.add('active');
    document.getElementById('tab-' + btn.dataset.tab).classList.add('active');
    window.scrollTo({{ top: 0, behavior: 'smooth' }});
  }});
}});

function openLightbox(src, title) {{
  document.getElementById('lbImg').src = src;
  document.getElementById('lbTitle').textContent = title;
  document.getElementById('lightbox').classList.add('open');
}}
function closeLightbox() {{ document.getElementById('lightbox').classList.remove('open'); }}
document.addEventListener('keydown', e => {{ if (e.key === 'Escape') closeLightbox(); }});

const fmtTk = n => 'Tk ' + Math.round(n).toLocaleString('en-IN');
const fmtNum = (n, d=2) => (n === null || n === undefined || Number.isNaN(n)) ? '—' : Number(n).toFixed(d);
const vBadge = v => v === 'PASS' ? '<span class="badge b-green">CLEAN PASS</span>' : (v === 'CAVEAT' ? '<span class="badge b-amber">CAUTION</span>' : '<span class="badge b-red">REJECTED</span>');

function memoRowHtml(ticker, colSpan, idPrefix) {{
  const m = DATA.memos[ticker];
  if (!m) return '';
  const cavCls = m.verdict === 'CAVEAT' ? ' cav' : '';
  return `<tr class="memo-row" id="${{idPrefix}}-memo-${{ticker}}">
    <td colspan="${{colSpan}}">
      <div class="memo-panel${{cavCls}}">
        <div class="memo-head">${{vBadge(m.verdict)}} <span>${{ticker}} — ${{m.headline}}</span></div>
        <div class="memo-grid">
          <div class="memo-sec"><h5>The Business, Earnings &amp; Balance Sheet</h5><p>${{m.fundamental}}</p></div>
          <div class="memo-sec"><h5>Price Action &amp; When to Buy</h5><p>${{m.technical}}</p></div>
          <div class="memo-sec cat"><h5>What Could Drive the Stock Higher</h5><p>${{m.catalyst}}</p></div>
          <div class="memo-sec risk"><h5>What Could Go Wrong &amp; Our Guardrails</h5><p>${{m.risk}}</p></div>
        </div>
      </div>
    </td>
  </tr>`;
}}

function toggleMemo(rowId, trEl) {{
  const mRow = document.getElementById(rowId);
  if (!mRow) return;
  const opening = !mRow.classList.contains('open');
  mRow.classList.toggle('open', opening);
  if (trEl) trEl.classList.toggle('expanded', opening);
}}

function toggleAllMemos(tbodyId, btn) {{
  const tb = document.getElementById(tbodyId);
  const memos = tb.querySelectorAll('tr.memo-row');
  const dataRows = tb.querySelectorAll('tr.data-row');
  const anyClosed = Array.from(memos).some(r => !r.classList.contains('open'));
  memos.forEach(r => r.classList.toggle('open', anyClosed));
  dataRows.forEach(r => r.classList.toggle('expanded', anyClosed));
  btn.textContent = anyClosed ? 'Collapse All Notes' : 'Expand All Notes';
}}

let currentFilter = 'all';
function renderExec() {{
  const budget = Math.max(50000, Number(document.getElementById('budgetInput').value) || 1000000);
  const rows = DATA.model_alloc.filter(r => currentFilter === 'all' || r.urgency === currentFilter);
  const totalWeight = rows.reduce((a, r) => a + r.weight, 0);
  let totalAlloc = 0, totalRisk = 0, totalDiv = 0, wYldSum = 0, bankWt = 0;

  const tbody = document.getElementById('execTableBody');
  tbody.innerHTML = rows.map(r => {{
    if (r.sector === 'Bank') bankWt += r.weight;
    const alloc = budget * (r.weight / 100);
    const midEntry = (r.entry_lo + r.entry_hi) / 2;
    const shares = Math.floor(alloc / midEntry);
    const actualCost = shares * midEntry;
    const riskTk = shares * Math.max(0, midEntry - r.stop);
    const divYr = actualCost * (r.base_yld / 100);
    totalAlloc += actualCost; totalRisk += riskTk; totalDiv += divYr; wYldSum += r.base_yld * r.weight;

    const uCls = r.urgency === 'immediate' ? 'b-green' : (r.urgency === 'queued' ? 'b-blue' : (r.urgency === 'wait' ? 'b-amber' : 'b-gray'));
    const sleevesHtml = r.sleeves.map(s => `<span class="badge b-gray" style="margin:1px 2px 1px 0;">${{s}}</span>`).join('');
    const fundBtn = r.fund_img ? `<button class="view-btn" onclick="event.stopPropagation();openLightbox('assets/${{r.fund_img}}','${{r.ticker}} — Financial Overview')">Financials</button>` : '';
    const mid = `exec-memo-${{r.ticker}}`;
    return `<tr class="data-row" onclick="toggleMemo('${{mid}}', this)">
      <td><span class="tkr">${{r.ticker}}</span><span class="sec-sub">${{r.sector}} · Tk ${{r.ltp}}</span></td>
      <td>${{vBadge(r.verdict)}}</td>
      <td style="max-width:155px;">${{sleevesHtml}}</td>
      <td><span class="badge ${{uCls}}">${{r.action}}</span></td>
      <td class="num mono"><strong>${{r.weight}}%</strong></td>
      <td class="num mono">${{fmtTk(actualCost)}}<span class="sec-sub">${{shares.toLocaleString('en-IN')}} shares</span></td>
      <td class="num mono" style="color:var(--emerald);font-weight:600;">${{r.entry_lo}}–${{r.entry_hi}}</td>
      <td class="num mono" style="color:var(--crimson);">${{r.stop}}<span class="sec-sub">-${{Math.round(riskTk).toLocaleString('en-IN')}} Tk</span></td>
      <td class="num mono">${{r.t1}} / ${{r.t2}}</td>
      <td class="num mono" style="color:var(--emerald);">+${{Math.round(divYr).toLocaleString('en-IN')}} <span class="sec-sub">(${{r.base_yld}}%)</span></td>
      <td style="white-space:nowrap;">
        <button class="thesis-btn" onclick="event.stopPropagation();toggleMemo('${{mid}}', this.closest('tr'))">Read ▾</button>
        <button class="view-btn" onclick="event.stopPropagation();openLightbox('assets/${{r.img}}','${{r.ticker}} — Price Chart & Key Levels')">Chart</button>
        ${{fundBtn}}
      </td>
    </tr>` + memoRowHtml(r.ticker, 11, 'exec');
  }}).join('');

  const firstMemo = document.getElementById('exec-memo-SQURPHARMA');
  if (firstMemo) {{ firstMemo.classList.add('open'); firstMemo.previousElementSibling.classList.add('expanded'); }}

  const avgYld = totalWeight > 0 ? (wYldSum / totalWeight) : 0;
  const riskPct = totalAlloc > 0 ? (totalRisk / totalAlloc * 100) : 0;
  document.getElementById('execKpis').innerHTML = `
    <div class="kpi"><div class="k-lbl">Planned Investment (${{totalWeight}}% · Banks ${{bankWt}}%)</div><div class="k-val">${{fmtTk(totalAlloc)}}</div><div class="k-sub">${{rows.length}} staged limit-order positions within 35% bank cap</div></div>
    <div class="kpi pos"><div class="k-lbl">Expected Cash Dividends / Year</div><div class="k-val">${{fmtTk(totalDiv)}}</div><div class="k-sub">Average expected cash yield: <strong>${{avgYld.toFixed(2)}}%</strong></div></div>
    <div class="kpi neg"><div class="k-lbl">Worst-Case Loss If All Stops Hit</div><div class="k-val">-${{Math.round(totalRisk).toLocaleString('en-IN')}} Tk</div><div class="k-sub">${{riskPct.toFixed(2)}}% maximum combined downside to stops</div></div>
    <div class="kpi amber"><div class="k-lbl">Ready to Act (22–23 Nov)</div><div class="k-val">SQUR · BSRM · CITY</div><div class="k-sub">Square Pharma (tomorrow), BSRM Steels &amp; City Bank (now)</div></div>
  `;
}}

document.getElementById('budgetInput').addEventListener('input', renderExec);
document.querySelectorAll('.preset-btn').forEach(b => b.addEventListener('click', () => {{
  document.querySelectorAll('.preset-btn').forEach(x => x.classList.remove('active'));
  b.classList.add('active');
  document.getElementById('budgetInput').value = b.dataset.val;
  renderExec();
}}));
document.querySelectorAll('.f-pill[data-ufilter]').forEach(p => p.addEventListener('click', () => {{
  document.querySelectorAll('.f-pill[data-ufilter]').forEach(x => x.classList.remove('active'));
  p.classList.add('active');
  currentFilter = p.dataset.ufilter;
  renderExec();
}}));
renderExec();

document.getElementById('s1TableBody').innerHTML = DATA.s1.map(r => {{
  const maxScale = 15;
  const leftPct = Math.min(100, r.bear_y / maxScale * 100);
  const widthPct = Math.max(4, (r.bull_y - r.bear_y) / maxScale * 100);
  const basePct = Math.min(100, r.base_y / maxScale * 100);
  const tbillPct = (8.5 / maxScale * 100);
  const tagCls = r.tag === 'star' ? 'b-green' : (r.tag === 'warn' ? 'b-red' : (r.tag === 'wait' ? 'b-amber' : 'b-blue'));
  const mid = `s1-memo-${{r.ticker}}`;
  return `<tr class="data-row" onclick="toggleMemo('${{mid}}', this)">
    <td><span class="tkr">${{r.ticker}}</span><span class="sec-sub">${{r.sector}}</span></td>
    <td>${{vBadge(r.verdict)}}</td>
    <td class="num mono">${{r.ltp}}</td>
    <td class="num mono">${{r.pe_seas}}× <span class="sec-sub" style="color:var(--emerald);">${{r.pe_disc}}%</span></td>
    <td style="font-size:11.8px;color:var(--ink-2);">${{r.note}}</td>
    <td class="num mono">${{r.bear_y}} / <strong style="color:var(--emerald);">${{r.base_y}}%</strong> / ${{r.bull_y}}</td>
    <td><div class="range-bar"><div class="range-fill" style="left:${{leftPct}}%;width:${{widthPct}}%;"></div><div class="tbill-tick" style="left:${{tbillPct}}%;"></div><div class="range-dot" style="left:${{basePct}}%;"></div></div></td>
    <td class="num mono">${{r.pos52}}%</td>
    <td><span class="badge ${{tagCls}}">${{r.zone}}</span></td>
    <td><button class="thesis-btn" onclick="event.stopPropagation();toggleMemo('${{mid}}', this.closest('tr'))">Read ▾</button></td>
  </tr>` + memoRowHtml(r.ticker, 10, 's1');
}}).join('');

document.getElementById('s2TableBody').innerHTML = DATA.s2.map(r => {{
  const actCls = r.act.startsWith('Buy') ? 'b-green' : 'b-amber';
  const mid = `s2-memo-${{r.ticker}}`;
  return `<tr class="data-row" onclick="toggleMemo('${{mid}}', this)">
    <td><span class="tkr">${{r.ticker}}</span><span class="sec-sub">${{r.sector}} · ${{r.tcr}} Cr/d</span></td>
    <td>${{vBadge(r.verdict)}}</td>
    <td class="num mono">${{r.ltp}}</td>
    <td class="num mono">${{r.pe_seas}}× <span class="sec-sub" style="color:var(--emerald);">${{r.pe_disc}}%</span></td>
    <td class="num mono"><strong>${{r.roe}}%</strong></td>
    <td class="num mono" style="color:${{r.q_yoy>=0?'var(--emerald)':'var(--crimson)'}};">${{r.q_yoy>=0?'+':''}}${{r.q_yoy}}%</td>
    <td class="num mono" style="color:${{r.rsi>75?'var(--crimson)':'var(--ink)'}};font-weight:${{r.rsi>75?700:400}};">${{r.rsi}}</td>
    <td style="font-size:11.8px;color:var(--ink-2);">${{r.note}}</td>
    <td><span class="badge ${{actCls}}">${{r.act}}</span></td>
    <td class="num mono"><span style="color:var(--crimson);">${{r.stop}}</span> / <span style="color:var(--emerald);">${{r.tgt}}</span></td>
    <td style="white-space:nowrap;">
      <button class="thesis-btn" onclick="event.stopPropagation();toggleMemo('${{mid}}', this.closest('tr'))">Read ▾</button>
      <button class="view-btn" onclick="event.stopPropagation();openLightbox('assets/${{r.img}}','${{r.ticker}} — Price & Trend Chart')">Chart</button>
    </td>
  </tr>` + memoRowHtml(r.ticker, 11, 's2');
}}).join('');

document.getElementById('s3TableBody').innerHTML = DATA.s3.map(r => {{
  const mid = `s3-memo-${{r.ticker}}`;
  return `<tr class="data-row" onclick="toggleMemo('${{mid}}', this)">
    <td><span class="tkr">${{r.ticker}}</span><span class="sec-sub">${{r.sector}} · AAA</span></td>
    <td>${{vBadge(r.verdict)}}</td>
    <td class="num mono">${{r.ltp}}</td>
    <td class="mono">${{r.lo}} – ${{r.hi}} <span class="sec-sub">${{r.width}}% band</span></td>
    <td><div class="pos-bar"><div class="pos-pin" style="left:${{r.pos}}%;"></div></div> <span class="mono" style="font-size:11px;">${{r.pos}}%</span></td>
    <td class="num mono">${{r.touches}}</td>
    <td style="font-size:11.8px;color:var(--brass);font-weight:600;">${{r.bt}}</td>
    <td><span class="badge b-green">${{r.buy}}</span></td>
    <td class="num mono"><span style="color:var(--crimson);">${{r.stop}}</span> / ${{r.tgt}}</td>
    <td style="white-space:nowrap;">
      <button class="thesis-btn" onclick="event.stopPropagation();toggleMemo('${{mid}}', this.closest('tr'))">Read ▾</button>
      <button class="view-btn" onclick="event.stopPropagation();openLightbox('assets/${{r.img}}','${{r.ticker}} — Buy-Zone Price Chart')">Chart</button>
    </td>
  </tr>` + memoRowHtml(r.ticker, 10, 's3');
}}).join('');

document.getElementById('s4TableBody').innerHTML = DATA.s4.map(r => {{
  const sCls = r.status.includes('Clean') ? 'b-green' : (r.status.includes('Wait') ? 'b-amber' : 'b-blue');
  const mid = `s4-memo-${{r.ticker}}`;
  return `<tr class="data-row" onclick="toggleMemo('${{mid}}', this)">
    <td><span class="tkr">${{r.ticker}}</span><span class="sec-sub">${{r.sector}}</span></td>
    <td>${{vBadge(r.verdict)}} <span class="sec-sub">${{r.note}}</span></td>
    <td class="num mono">${{r.ltp}}</td>
    <td class="num mono">${{r.pe}}×</td>
    <td class="mono">${{r.box}}</td>
    <td class="num mono">${{r.ext>=0?'+':''}}${{r.ext}}%</td>
    <td class="num mono"><strong>${{r.rvol}}×</strong></td>
    <td><span class="badge ${{sCls}}">${{r.status}}</span></td>
    <td class="mono" style="font-weight:600;color:var(--emerald);">${{r.buy}}</td>
    <td class="num mono"><span style="color:var(--crimson);">${{r.stop}}</span> / ${{r.tgt}}</td>
    <td style="white-space:nowrap;">
      <button class="thesis-btn" onclick="event.stopPropagation();toggleMemo('${{mid}}', this.closest('tr'))">Read ▾</button>
      <button class="view-btn" onclick="event.stopPropagation();openLightbox('assets/${{r.img}}','${{r.ticker}} — Breakout Price Chart')">Chart</button>
    </td>
  </tr>` + memoRowHtml(r.ticker, 11, 's4');
}}).join('');

document.getElementById('s5TableBody').innerHTML = DATA.s5.map(r => {{
  const stCls = r.stage.includes('Day 5') || r.stage.includes('Day 4') ? 'b-green' : (r.stage.includes('Upcoming') ? 'b-amber' : 'b-blue');
  const mid = `s5-memo-${{r.ticker}}`;
  return `<tr class="data-row" onclick="toggleMemo('${{mid}}', this)">
    <td><span class="tkr">${{r.ticker}}</span><span class="sec-sub">${{r.sector}}</span></td>
    <td>${{vBadge(r.verdict)}}</td>
    <td class="num mono">${{r.ltp}}</td>
    <td class="mono">${{r.rec}}</td>
    <td><span class="badge ${{stCls}}">${{r.stage}}</span></td>
    <td class="mono">${{r.cash_div}}</td>
    <td class="num mono">${{r.pcum}} → <strong>${{r.ppar}}</strong></td>
    <td class="num mono">${{r.vpar===null?'—':(r.vpar>=0?'+':'')+r.vpar+'%'}}</td>
    <td class="num mono" style="color:${{r.rsi<35?'var(--emerald)':(r.rsi>75?'var(--crimson)':'var(--ink)')}};font-weight:700;">${{r.rsi}}</td>
    <td class="mono" style="font-weight:600;color:var(--emerald);">${{r.buy}}</td>
    <td class="num mono"><span style="color:var(--crimson);">${{r.stop}}</span> / ${{r.tgt}}</td>
    <td style="white-space:nowrap;">
      <button class="thesis-btn" onclick="event.stopPropagation();toggleMemo('${{mid}}', this.closest('tr'))">Read ▾</button>
      <button class="view-btn" onclick="event.stopPropagation();openLightbox('assets/${{r.img}}','${{r.ticker}} — Post-Dividend Chart')">Chart</button>
    </td>
  </tr>` + memoRowHtml(r.ticker, 12, 's5');
}}).join('');

document.getElementById('s6TableBody').innerHTML = DATA.s6.map(r => {{
  const mid = `s6-memo-${{r.ticker}}`;
  const ncCls = r.net_cash.includes('Net Cash') || r.net_cash.includes('AAA') ? 'b-green' : 'b-amber';
  return `<tr class="data-row" onclick="toggleMemo('${{mid}}', this)">
    <td><span class="tkr">${{r.ticker}}</span><span class="sec-sub">${{r.tier}} · ${{r.sector}}</span></td>
    <td>${{vBadge(r.verdict)}}</td>
    <td class="num mono">${{r.ltp}}</td>
    <td class="num mono">${{r.paid_up}}</td>
    <td class="num mono">${{r.pe_seas}}× <span class="sec-sub" style="color:var(--emerald);">${{r.pe_disc}}%</span></td>
    <td class="num mono" style="color:var(--emerald);font-weight:700;">${{r.de}}</td>
    <td><span class="badge ${{ncCls}}">${{r.net_cash}}</span></td>
    <td class="num mono" style="color:var(--emerald);font-weight:700;">${{r.fcf_y}}</td>
    <td style="font-size:11.6px;color:var(--ink-2);">${{r.edge}}</td>
    <td class="mono" style="font-weight:600;">${{r.buy}}</td>
    <td class="num mono" style="color:var(--emerald);font-weight:700;">${{r.tgt}}</td>
    <td style="white-space:nowrap;">
      <button class="thesis-btn" onclick="event.stopPropagation();toggleMemo('${{mid}}', this.closest('tr'))">Read ▾</button>
      <button class="view-btn" onclick="event.stopPropagation();openLightbox('assets/${{r.img}}','${{r.ticker}} — Long-Term Weekly Chart')">Chart</button>
    </td>
  </tr>` + memoRowHtml(r.ticker, 12, 's6');
}}).join('');

['s1-memo-EBL','s2-memo-BRACBANK','s3-memo-CITYBANK','s4-memo-BSRMSTEEL','s5-memo-SQURPHARMA','s6-memo-RELIANCINS'].forEach(id => {{
  const el = document.getElementById(id);
  if (el) {{ el.classList.add('open'); el.previousElementSibling.classList.add('expanded'); }}
}});

function renderForensic(filter='ALL') {{
  const rows = DATA.forensic.filter(r => filter === 'ALL' || r.verdict === filter);
  document.getElementById('forensicTableBody').innerHTML = rows.map(r => {{
    const nocHtml = r.nocfps === null ? '—' : `<span style="color:${{r.nocfps<0?'var(--crimson)':'var(--emerald)'}};font-weight:700;">${{r.nocfps>0?'+':''}}${{r.nocfps}}</span>`;
    const deColor = r.de === null ? 'var(--muted)' : (r.de >= 1.0 && r.sector !== 'Bank' ? 'var(--crimson)' : (r.de <= 0.25 ? 'var(--emerald)' : 'var(--ink-2)'));
    const ndHtml = r.net_debt === null ? '—' : (r.net_debt < 0 ? `<span style="color:var(--emerald);font-weight:700;">Cash +${{Math.abs(r.net_debt).toLocaleString('en-IN')}}</span>` : `<span style="color:${{r.net_debt>800 && r.sector!=='Bank'?'var(--crimson)':'var(--ink-2)'}};font-weight:600;">Debt ${{r.net_debt.toLocaleString('en-IN')}}</span>`);
    const fcfHtml = (r.fcf_y === null || r.sector === 'Bank') ? '—' : `<span style="color:${{r.fcf_y<0?'var(--crimson)':'var(--emerald)'}};font-weight:700;">${{r.fcf_y>0?'+':''}}${{r.fcf_y}}%</span>`;
    const smColor = (r.smart3y || 0) <= -4 ? 'var(--crimson)' : ((r.smart3y || 0) >= 1 ? 'var(--emerald)' : 'var(--ink-2)');
    const liqColor = (r.tcr !== null && r.tcr < 1.0) ? 'var(--brass)' : 'var(--ink-2)';
    return `<tr class="data-row">
      <td><span class="tkr">${{r.ticker}}</span><span class="sec-sub">${{r.sector}}</span></td>
      <td>${{vBadge(r.verdict)}}</td>
      <td class="num mono">${{r.ltp}}</td>
      <td class="num mono" style="color:${{liqColor}};font-weight:${{r.tcr<1?700:400}};">${{fmtNum(r.tcr,2)}}</td>
      <td class="num mono">${{fmtNum(r.pe_seas,2)}}×</td>
      <td class="num mono" style="color:${{deColor}};font-weight:700;">${{r.de===null?'—':fmtNum(r.de,2)+'×'}}</td>
      <td class="num mono">${{ndHtml}}</td>
      <td class="num mono">${{fcfHtml}}</td>
      <td class="num mono">${{nocHtml}}</td>
      <td class="num mono" style="color:${{smColor}};font-weight:700;">${{r.smart3y===null?'—':(r.smart3y>=0?'+':'')+fmtNum(r.smart3y,1)+'%'}}</td>
      <td style="font-size:12px;color:var(--ink-2);line-height:1.45;">${{r.reason}}</td>
    </tr>`;
  }}).join('');
}}
function filterForensic(f, btn) {{
  btn.parentElement.querySelectorAll('.f-pill').forEach(x => x.classList.remove('active'));
  btn.classList.add('active');
  renderForensic(f);
}}
renderForensic('ALL');
</script>
</body>
</html>
"""

out_path = os.path.join(WEB_DIR, "index.html")
with open(out_path, "w", encoding="utf-8") as fh:
    fh.write(HTML)
print(f"Built plain-English investor HTML dossier: {out_path} ({len(HTML):,} bytes, {len(MEMOS)} memos, {len(forensic_rows)} audited companies)")
