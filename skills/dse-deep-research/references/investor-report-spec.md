# Plain-English Investor Dossier Architecture, Styling & Publishing Spec

## 1. Plain-English Investor Narration Rules (Mandatory Pass)

Every narrative sentence in the HTML dossier and Markdown report must read like a senior portfolio manager advising a thoughtful private investor — **never** like cryptic quant shorthand. Keep every exact number, ratio, BDT level, and risk cap, but translate all jargon into clear English:

| Cryptic Analyst Jargon (Replace) | Natural Investor English (Use) |
| :--- | :--- |
| `4 tight absorption sessions on shrinking volume at RSI(14) 27.5 on lower BB` | `Over the past four sessions, trading volume has dried up and the price has barely moved, showing short-term sellers are running out of shares while the stock is unusually oversold (RSI 27.5).` |
| `empirically clean T+5 timing window — avoiding -2.15% T+0/T+1 harvester flush` | `Tomorrow marks the fifth trading day after the record date, which is historically the sweet spot to start buying without getting caught in the initial wave of post-dividend selling.` |
| `D/E 0.97× (ND/EB 2.59×) + 783 Cr Reval; Self-funded FCF +19.5%` | `Strong 19.5% free cash flow funds operations, but debt equals equity (Tk 3,820 Cr net debt) — kept strictly tactical at 10% or less.` |
| `AA+ · NPL 8.31% (1.69% below 10% BB Cliff! Cap ≤4%)` | `Attractive 11.5% projected yield and insider buying, but bad loans sit at 8.31% (close to Bangladesh Bank's 10% dividend ban) — capped at 4%.` |
| `B4 Pullback-Retest (PF 1.35)` | `Waiting for a calm pullback back to the breakout price modestly improves entry fills compared to chasing spikes.` |
| `EoM / CR 0.25× / VCP / OBV ATH` | `Auditor warning (Emphasis of Matter) / short-term asset coverage of 0.25x / tight price coil / rising buying volume` |

### Four-Section Expandable Memo Template (Required for Every Recommended Stock)
1. **The Business, Earnings & Balance Sheet** — plain-English earnings quality, cash vs debt, bad-loan safety (for banks), dividend reliability, and insider/institutional ownership trend.
2. **Price Action & When to Buy** — what the EcoSoftBD chart actually shows, liquidity note, and exact price/timing window.
3. **What Could Drive the Stock Higher** — concrete 1–24 month catalysts.
4. **What Could Go Wrong & Our Guardrails** — explicit adversarial caveats, exact position-size cap, and hard stop-loss level.

---

## 2. Visual Layout & Anti-Fluff UI Specification

- **Compact `~43px` Top Utility Strip (Zero Hero Banner Fluff):** Single dark header strip showing Dossier Title, Stress-Tested Date, DSEX level, Policy Rate / 1Y T-Bill, Banking Cap status, and Proven Core Engines.
- **Sticky 9-Tab Navigation (Single Row, Zero Horizontal Scroll at `1440px`):**
  `Order Sizer` · `1 · Dividends` · `2 · Growth` · `3 · Buy Zones` · `4 · Breakouts` · `5 · Post-Div` · `6 · Multi-Bagger` · `Track Record` · `Risk & Debt Audit`.
- **Every Thematic Tab Contains:**
  1. Compact Header + Honest Proof Pill (`green` for proven alpha, `amber` for timing aids, `red` for rejected standalone claims).
  2. 3-Box Framework Summary Cards.
  3. **Red Rejection Box** explicitly naming disqualified traps and the exact numbers that killed them.
  4. Interactive Data Table with `CLEAN PASS` / `CAUTION` / `REJECTED` badges, clickable rows + `Expand All Notes` button, and lightbox `Chart` / `Financials` buttons.
  5. Side-by-side Visual Dossier (EcoSoftBD drawn chart + plain-English reading).
- **Zero Horizontal Table Clipping at `1440px`:** On the Order Sizer table, stack related figures (`BDT Amount` + `Shares` in one column; `Stop-Loss` + `Max Loss Tk` in one column) so total columns `≤ 11` and `tblWrap.scrollWidth <= tblWrap.clientWidth` (`execTblOverflow === false`).
- **Subpath Asset Protection (`<head>` inline script):**
  ```html
  <script>
    if (!location.pathname.endsWith('/') && !location.pathname.endsWith('.html')) {
      location.replace(location.pathname + '/' + location.search + location.hash);
    }
  </script>
  ```
  Prevents relative `assets/*.png` links from 404ing when accessed at `/dse-investor-report` without a trailing slash.

---

## 3. Tailscale Preview Deploy & Automated DOM/Visual QA

1. Serve `$WORKDIR/web` locally on a free loopback port (e.g., `8892`) as a background daemon and publish **tailnet-only** via `tailscale serve`:
   ```bash
   python3 -m http.server 8892 --bind 127.0.0.1 --directory "$WORKDIR/web"
   tailscale serve --bg --set-path=/dse-investor-report http://127.0.0.1:8892
   ```
2. Inspect live on tab `t2` with `agent-browser --session dse`:
   - Assert `headerH <= 50`, `tabOverflow === false`, `execTblOverflow === false`, `brokenImgs === 0`.
   - Take screenshots of: (1) top Order Sizer, (2) scrolled-to-center expanded Stock Memo, and (3) Risk & Debt Audit tab.
   - Visually inspect all 3 screenshots via `read_file` before delivering the final report.
