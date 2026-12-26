# Price × Volume × Sector Correlation Matrix & Scaling Playbook

Never judge a DSE candle on price alone. Always correlate **Price vs. Average Traded Price**, **Projected Full-Day Volume Pace**, **Multi-Day Candle Sequence**, **Sub-Sector Peer Rotation**, and **Time of Day**.

## 1. The 2D Decision & Scaling Matrix (Active Position)

Define ticker-specific benchmarks from `dse-trade analyze`:
- **`safety_line`:** Prior impulse candle low / `5-SMA` (`1.6× ATR` buffer in non-parabolic trends) — closing exit line (trails monotonically upward, never retreats).
- **`heavy_vol_mark`:** `~0.95 × 10d avg volume`.
- **`weak_bounce_max`:** `~0.60 × 10d avg volume` (strict `< weak_bounce_max` low-conviction bounce ceiling).
- **`Target 1`:** Lower half of the nearest multi-year broken floor / overhead supply wall (or `+7%–11%`).
- **`Target 2`:** Front-runs `0.5–2.5%` **below** the nearest applicable BSEC statutory ceiling (`40×` TTM P/E for equities, `3.0×` P/B for Life Insurers) or conservative `40×` Audited P/E cap strictly above spot.

| Live Tape Signature | Plain-English Diagnosis | Exact Action (% of REMAINING Shares) |
| :--- | :--- | :--- |
| **Quiet dip into defensive zone on LIGHT volume (`< heavy_vol_mark`)** while holding above `safety_line` | Normal cooling off after a sharp run; tight stops get whipsawed here. | **Hold — Sell 0%.** Watch closely if sector peers are green while ticker lags. |
| **Weak close near day low right above `safety_line` on MODERATE volume** while lagging most sector peers | Fragile; capital is rotating into stronger peers. | **Watch closely — Sell 0% right now.** Prepare to trim **50% of remaining** on a weak low-volume bounce, or exit **100%** if `safety_line` breaks. |
| **Weak green bounce stalling below today's average traded price on VERY LIGHT volume (`< weak_bounce_max`)** | Tired dead-cat bounce; buyers lack conviction. | **Defensive Trim — Sell 50% of remaining** into the bounce; hold last half strictly above `safety_line`. |
| **Breaks below `safety_line` (especially near close)** OR **drops below defensive line on HEAVY volume (`>= heavy_vol_mark`)** OR **sub-sector rolls over (`< 40%` green) while ticker falls** | True distribution or sector wave ending. | **Action: Sell 100% of remaining shares now.** Exit cleanly via limit order. |
| **Strong bounce above today's average traded price / clears prior peak on STRONG volume (`>= heavy_vol_mark`)** | Buyers back in control; Wave-2 push underway. | **Hold — Sell 0% yet.** Queue limit sells at `Target 1` and `Target 2`. |
| **Hits `Target 1` (overhead supply shelf)** | Entering historical trapped-seller zone. | **Action: Sell 50% of remaining** via limit sell; raise safety watch for the last piece. |
| **Hits `Target 2` (right under `40×` P/E margin cutoff)** | Peak-liquidity exit window before leveraged buyers lose margin financing. | **Action: Sell final 100% of remaining.** Trade complete. |

## 2. No-Position Entry Gate
- **`PARABOLIC_RUN` or `RSI >= 72`:** **Avoid chasing** (`NO_POSITION_AVOID_CHASING`). Wait for a multi-day reset toward `pre_impulse_52w_high` or `SMA20`.
- **`BASE_BREAKOUT` or `UPTREND_PULLBACK` (with clean forensics & margin eligibility):** **Scale in** in 2 tranches (`50%` initial, `50%` on volume confirmation) with an explicit `safety_line` closing stop before entry.
- **`DOWNTREND` / `OVERSOLD_SELLOFF` / Unverified Forensics:** **Wait on the sidelines** until a base forms and primary filings are verified.

## 3. DSE Time-of-Day Weighting (Sun–Thu, 10:00–14:20 BST Unified Session Window)
- **`10:15` Open (`10:00–10:15` PRE_OPEN):** First 15 minutes carry opening noise; ignore light-volume and normal volume-pace dips unless price gaps `>= 3%` below `safety_line` (emergency crash exit).
- **`12:00` Midday:** Evaluates true intraday intent — check whether morning rallies held above average traded price or formed lower highs.
- **`13:40` Pre-Close (`13:40–14:20` PRECLOSE_1340):** Highest-priority decision window for closing-stop rules. If `safety_line` is breached, trigger an immediate exit call so the user can fill before close.
- **`14:20` Close (`CLOSE_1405`):** Evaluate completed session candle and publish next-session exit plan. Off-hours, weekend, and pre-10:00 AM reviews ALWAYS use `CLOSE_1405` for deterministic output.
