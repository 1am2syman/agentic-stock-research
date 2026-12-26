# Third-Party Trade Critique Rubric & Hermes/Discord Watcher Deployment

Use **Part 1** when asked to audit or critique a ChatGPT/broker/analyst DSE trade thesis. Use **Part 2** when asked to deploy an automated Hermes + Discord watcher for any DSE ticker.

---

## Part 1 — Claim-by-Claim Third-Party Critique Rubric

When evaluating an external thesis (e.g., a shared ChatGPT thread or brokerage note), score it explicitly across **Observations**, **Strategy**, and **Conclusion** (`% agreement` each) after verifying every claim mechanically:

1. **Replication & Window Audit:** Run `dse-trade critique <TICKER> --as-of <YYYY-MM-DD> --window <N> --proposed-stop <PX> --proposed-targets <PX1,PX2>` to mechanically recompute indicators on BOTH their stated window (e.g., 51 bars) AND full history (`>= 250` bars), quantifying ADX warm-up distortion, whipsaw stop distance in ATR, and target headroom vs statutory `40×` TTM & conservative `40×` Audited P/E ceilings.
2. **Structural & Breakout Audit:** Test whether their stated "52-week high" or "breakout support" is a genuine calendar-365d pre-impulse ceiling (`pre_impulse_52w_high`) or a 1–2 day intraday spike (`MYOPIA_FAKE_52W_BREAKOUT`), and map pre-rally overhead supply in free-float multiples.
3. **Regulatory & Ownership Audit:** Verify Market Category (`A/B/Z`), BSEC Margin Rules (Aug 2026: `40×` TTM P/E for equities, `3.0×` P/B for Life Insurers, conservative `40×` Audited cap), BB Bank dividend circulars (`> 10%` NPL, provisioning, CRAR, `Tk 2,000 Cr` paid-up capital), and 12–36 calendar-month shareholding trajectory.
4. **Primary Filing Forensic Audit:** Cross-check their fundamental summary against LankaBD's primary quarterly PDF (core underwriting/operating profit vs non-operating FDR/MTM swings, NOCFPS working-capital distortion, tangible NAV ex-revaluation, ROE vs 1Y T-Bill, related-party notes).
5. **Empirical Strategy Test:** Test their proposed stop-loss and profit-taking targets against `dse-trade analyze`'s 5-year DSE regime backtest (exposing tight `< 0.8× ATR` whipsaw stops or unprotected 20-day holds).
6. **Live Post-Call Tape Verification:** If intraday sessions elapsed after their call was written, test their exact price pivots against live tape and Block Market activity.

---

## Part 2 — Hermes + Discord Automated Watcher Deployment Playbook

Deploy a hybrid 5-minute event watcher + scheduled daily briefings for any DSE ticker on a Hermes host:

1. **Discover Connected Discord Profile & Channel First:**
   - Check `~/.hermes/gateway_state.json` to identify which Hermes profile actually owns the connected Discord adapter (`<profile>:discord: state: connected`). Never attach `--deliver discord:<channel_id>` to a profile without a connected Discord gateway.
   - Verify the target channel ID and bot `SEND_MESSAGES` permission.
2. **Pin a Healthy Model:**
   - Probe the profile's default LLM endpoint with a minimal completion before creating the cron; pin `--model` / `--provider` to a fast, verified model if the default stalls or times out.
3. **Enforce Hermes's Exact-Bytes `--monitor-script` Silence & Delivery-Ack Contract:**
   - Schedule: `*/5 10-14 * * 0-4` (DSE regular trading closes at `14:20 BST`; script exits silently after a 5-minute post-close settlement buffer at `14:25 BST`) with `--timezone Asia/Dhaka` and `--catch-up off`.
   - Maintain an `flock`-locked atomic local state file recording `last_emitted_payload`, session-scoped checkpoint IDs (`<ticker>:<YYYY-MM-DD>:OPEN_1015`, etc.), `fired_triggers`, `pending_delivery`, and `prev_day_bar_fp`. Mark a checkpoint consumed ONLY after lint-clean alert delivery succeeds (`lint_plain_english_alert(msg) == []`), retrying on failure.
   - **Holiday vs. Feed-Failure Guard:** Cross-check DSEX market-wide price movement (`DSEX` close/change) alongside the ticker before declaring a DSE holiday. If DSEX moved while the ticker stayed static, treat it as an illiquid/suspended/floor-locked ticker or stale feed and emit a separate data-health alert once. If BOTH DSEX and ticker are frozen on a regular non-holiday weekday past 10:30 BST, log a feed-health warning rather than silently assuming a holiday.
   - **Zero-Spam Gate:** When neither a new checkpoint nor a new/escalated trigger fires (and price moved `< ±3.5%` since the last alert), emit `last_emitted_payload` byte-for-byte so Hermes hashes `no_change` and suppresses the LLM call.
   - **Never Suppress Checkpoints:** Instruct the agent prompt never to reply `[SILENT]` once woken by the monitor script, and validate the rendered alert against `lint_plain_english_alert` (`< 1,200` chars, zero jargon).
4. **Equip the Watcher with a Dedicated Skill & Deterministic Verdict:**
   - Attach `--skill <ticker-or-dse-trade-analyst>` + `--continuity` + `--no-wrap-response`.
   - Pass `PRECOMPUTED_VERDICT` and exact blended P&L numbers in the monitor snapshot so smaller or different LLM models never hallucinate the wrong action or break jargon/length rules (`< 1,200` chars).
5. **End-to-End Verification Gate:**
   - Run `hermes -p <profile> cron run <job_id>`, verify `status=ok`, inspect the delivered Discord message for zero jargon and exact scaling percentages, confirm repeat runs hash identically (`no_change`), and verify `hermes -p <profile> cron doctor` reports zero issues.
