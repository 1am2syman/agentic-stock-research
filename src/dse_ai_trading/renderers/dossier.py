"""Institutional Markdown Dossier renderer — always renders all 10 numbered sections with full provenance."""

from __future__ import annotations

from ..contracts import AnalysisBundle, format_ordinal


def _f(v: float | None, digits: int = 2, prefix: str = "", suffix: str = "") -> str:
    if v is None:
        return "—"
    return f"{prefix}{v:.{digits}f}{suffix}"


def _fs(v: float | None, digits: int = 2, suffix: str = "") -> str:
    if v is None:
        return "—"
    return f"{v:+.{digits}f}{suffix}"


def _ord_pct(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{format_ordinal(v)} pct"


def render_institutional_dossier(bundle: AnalysisBundle) -> str:
    """Render a comprehensive, strictly 10-section institutional DSE trading dossier."""
    q = bundle.quote
    ind = bundle.indicators
    st = bundle.structure
    reg = bundle.regulatory
    dec = bundle.decision
    pos = bundle.position

    section1_title = "## 1. Executive Call & Exit Ladder" if dec.has_position else "## 1. Executive Call & Entry Plan"
    lines: list[str] = [
        f"# DSE Deep Trading Dossier — {bundle.ticker} ({q.name})",
        f"**Generated:** {bundle.generated_at_bst} | **Regime:** `{dec.regime.value}` | **Verdict:** `{dec.verdict.value}`",
        "",
        section1_title,
        f"**{dec.headline_plain}**",
        "",
        dec.outlook_plain,
        "",
    ]

    if dec.plan_revision_note:
        lines.append(f"- **Plan Revision:** {dec.plan_revision_note}")

    if pos and dec.has_position:
        sold_pct = int(round(pos.sold_fraction * 100))
        real_str = f" @ `৳{pos.realized_sell_price:.2f}`" if pos.realized_sell_price else ""
        if pos.active_stop is not None and pos.active_stop == dec.hard_stop_price:
            plan_tag = f" | Committed Plan v{pos.plan_version} (Stop `৳{pos.active_stop:.2f}`)"
        elif pos.active_stop is not None:
            plan_tag = f" | Committed Plan v{pos.plan_version} (Stop `৳{pos.active_stop:.2f}` → Proposed `৳{dec.hard_stop_price:.2f}`)"
        else:
            plan_tag = f" | Proposed Stop `৳{dec.hard_stop_price:.2f}` (unpersisted)"
        lines.append(
            f"- **Position:** Avg Buy `৳{pos.avg_cost:.2f}` | Sold `{sold_pct}%`{real_str}{plan_tag} | "
            f"Net Blended P&L Now (after 0.50% round-trip DSE cost): **`{_fs(dec.blended_pnl_now_pct, 2, '%')}`** "
            f"(at `৳{dec.hard_stop_price:.2f}` stop: `{_fs(dec.blended_pnl_at_stop_pct, 2, '%')}`; "
            f"at scale-out targets: `{_fs(dec.blended_pnl_at_targets_pct, 2, '%')}`)"
        )
        lines.append("")

    if dec.has_position:
        lines.extend(
            [
                "| Direction | Trigger Condition | Sell % of Remaining | Sell % of Original | Rationale |",
                "| :--- | :--- | :---: | :---: | :--- |",
            ]
        )
        for step in dec.exit_ladder:
            orig = f"{step.sell_pct_of_original}%" if step.sell_pct_of_original is not None else "—"
            lines.append(
                f"| {step.direction.title()} | {step.condition_plain} | **{step.sell_pct_of_remaining}%** | {orig} | {step.rationale_plain} |"
            )
        if pos and pos.portfolio_weight_pct is None and bundle.forensic and "WEAK" in (bundle.forensic.fundamental_verdict or "").upper():
            lines.append(
                f"- **Portfolio-Weight Override (if >=20% of account):** Consider trimming an extra **25%** of original shares "
                f"on the next bounce toward `৳{dec.target1_zone[0]:.2f}` (or near today's average traded price) to reduce single-stock concentration."
            )
    else:
        lines.extend(
            [
                "| Phase | Condition | Action | Size % | Rationale |",
                "| :--- | :--- | :---: | :---: | :--- |",
            ]
        )
        for step in dec.exit_ladder:
            lines.append(
                f"| {step.direction.title()} | {step.condition_plain} | **{step.action_label}** | {step.sell_pct_of_remaining}% | {step.rationale_plain} |"
            )

    # Section 2: Full-History Technicals, Active Impulse Decomposition, & Warm-up Distortion Audit
    lines.extend(
        [
            "",
            "## 2. Full-History Technicals & Myopia Controls",
            f"- **History Depth:** `{ind.bars_used}` daily bars (`{st.first_date}` → `{st.last_date}`) | "
            f"**Myopia Gate #1 (≥250 bars):** `{'PASS' if ind.myopia_passed else 'FAIL'}`",
            f"- **True Pre-Rally 52W High (Myopia Gate #2, 365d):** `৳{st.pre_impulse_52w_high:.2f}` ({st.pre_impulse_52w_high_date}) "
            f"vs Rolling 52W High `৳{st.rolling_52w_high:.2f}` ({st.rolling_52w_high_date}) | "
            f"Fake 52W Artifact Detected: **`{st.fake_52w_breakout_detected}`**",
        ]
    )
    if st.impulse_sessions > 0 and st.impulse_start_date and st.impulse_peak_date:
        vol_txt = f" | Impulse Vol vs Prior 20d: **`{st.impulse_vol_multiple_vs_20d:.2f}×`**" if st.impulse_vol_multiple_vs_20d else ""
        lines.append(
            f"- **Active Impulse Decomposition:** `{st.impulse_start_date}` → `{st.impulse_peak_date}` "
            f"(`{st.impulse_sessions}` sessions, gain **`+{st.impulse_gain_pct:.2f}%`**, peak `৳{st.impulse_peak_high:.2f}`){vol_txt}"
        )
    if bundle.warmup_comparison:
        wc = bundle.warmup_comparison
        dist = wc.get("adx_distortion")
        dist_s = f" (Δ `{dist:+.2f}` pts warm-up inflation)" if dist is not None else ""
        lines.append(
            f"- **Myopia Gate #1 Warm-Up Check (`51` vs `{wc['full_history_bars']}` bars):** "
            f"RSI(14) `{_f(wc.get('rsi_51'))}` vs `{_f(wc.get('rsi_full'))}` | "
            f"ADX(14) `{_f(wc.get('adx_51'))}` vs `{_f(wc.get('adx_full'))}`{dist_s}"
        )

    lines.extend(
        [
            "",
            "| Metric | Value | Metric | Value |",
            "| :--- | :---: | :--- | :---: |",
            f"| Close / Change | ৳{q.close:.2f} ({q.change_pct:+.2f}%) | Rolling 6d / 20d Return | {_fs(ind.ret_6d_pct, 1, '%')} / {_fs(ind.ret_20d_pct, 1, '%')} |",
            f"| RSI (14) / Stoch %K | {_f(ind.rsi_14)} / {_f(ind.stoch_k)} | ADX (14) / +DI / -DI | {_f(ind.adx_14)} / {_f(ind.plus_di_14)} / {_f(ind.minus_di_14)} |",
            f"| ATR (14) / BB Upper (20) | {_f(ind.atr_14, 2, '৳')} / {_f(ind.bb_upper_20, 2, '৳')} | MACD / Signal / Hist | {_f(ind.macd)} / {_f(ind.macd_signal)} / {_f(ind.macd_hist)} |",
            f"| SMA 5 / 20 / 50 / 200 | {_f(ind.sma_5, 2, '৳')} / {_f(ind.sma_20, 2, '৳')} / {_f(ind.sma_50, 2, '৳')} / {_f(ind.sma_200, 2, '৳')} | Extension vs SMA20 / SMA200 | {_fs(ind.ext_above_sma20_pct, 1, '%')} / {_fs(ind.ext_above_sma200_pct, 1, '%')} |",
            f"| MFI (14) / CCI (20) / CMF (20) | {_f(ind.mfi_14)} / {_f(ind.cci_20, 1)} / {_f(ind.cmf_20)} | Rolling 6d Vol vs Prior 20d Avg | {_f(ind.rally_vol_multiple_vs_20d, 2, '', '×')} |",
        ]
    )

    # Section 3: Multi-Year Overhead Supply
    churn_txt = (
        f"**Impulse Float Churn ({st.impulse_sessions}d):** `{_f(st.rally_float_churn_pct, 1, '', '%')}`"
        if st.impulse_sessions > 0
        else "**Impulse Float Churn:** None (no active impulse)"
    )
    six_churn_txt = (
        f" | **Rolling 6d Float Churn:** `{st.six_session_float_churn_pct:.1f}%`"
        if st.six_session_float_churn_pct is not None
        else ""
    )
    lines.extend(
        [
            "",
            "## 3. Multi-Year Overhead Supply & Free-Float Microstructure",
            f"- **All-Time High:** `৳{st.all_time_high:.2f}` ({st.all_time_high_date})",
            f"- **Tradable Free Float (ex-Sponsor & Govt):** `{_f(st.free_float_lakh, 1, '', ' lakh shares')}` | "
            f"{churn_txt}{six_churn_txt} | "
            f"**Today Float Churn:** `{_f(st.today_float_churn_pct, 2, '', '%')}`",
        ]
    )
    if st.broken_floor_resistance:
        lines.append(
            f"- **Broken Historical Floor Turned Resistance:** **`৳{st.broken_floor_resistance[0]:.2f}–৳{st.broken_floor_resistance[1]:.2f}`**"
        )
    if st.overhead_supply_zones:
        lines.extend(
            [
                "",
                "| Pre-Rally Supply Zone (Est. via Typical Price) | Sessions | Historical Volume (Lakh) | Free-Float Multiple |",
                "| :--- | :---: | :---: | :---: |",
            ]
        )
        for z in st.overhead_supply_zones[:6]:
            lines.append(f"| ৳{z.low:.2f}–৳{z.high:.2f} | {z.sessions} | {z.volume_lakh:.1f} | {_f(z.float_multiple, 2, '', '×')} |")

    # Section 4: Effective-Dated DSE / BSEC / Bangladesh Bank Regulatory Profile
    lines.extend(
        [
            "",
            "## 4. DSE / BSEC Regulatory Profile & Hard Cliffs",
            f"- **Market Category:** `{reg.category.value}` | **Settlement:** `{reg.settlement_cycle}` | **Margin Disqualified Now:** `{reg.margin_disqualified_now}`",
            f"- **Statutory Margin Rule:** {reg.statutory_margin_rule} → **Statutory Ceiling:** **`{_f(reg.statutory_margin_ceiling, 2, '৳')}`** (Distance: `{_fs(reg.distance_to_margin_cliff_pct, 1, '%')}`)",
            f"- **Live Multiples:** TTM P/E `{_f(reg.ttm_pe_live, 2, '', '×')}` (40× TTM: `{_f(reg.pe40_ttm_ceiling, 2, '৳')}`) | "
            f"Audited FY P/E `{_f(reg.audited_pe_live, 2, '', '×')}` (Conservative 40× Audited Cap: `{_f(reg.pe40_audited_ceiling, 2, '৳')}`) | P/B `{_f(reg.pb_live, 2, '', '×')}`",
        ]
    )
    if reg.life_insurer_pb3_ceiling is not None:
        lines.append(f"- **Life Insurer Statutory 3.0× P/B Margin Cutoff:** **`৳{reg.life_insurer_pb3_ceiling:.2f}`**")
    if reg.bank_npl_cliff_risk:
        lines.append(f"- **Bangladesh Bank Dividend Cliffs (DOS-01 Mar 2025 & SPCD-06 May 2026):** `{reg.bank_npl_cliff_risk}`")

    # Section 5: Sub-Sector Peer Audit (always rendered)
    if bundle.peers:
        pr = bundle.peers
        top_s = ", ".join(f"{t} ({c:+.1f}%)" for t, c in pr.top_peers) or "—"
        bot_s = ", ".join(f"{t} ({c:+.1f}%)" for t, c in pr.lagging_peers) or "—"
        lines.extend(
            [
                "",
                f"## 5. Sub-Sector Peer Audit ({pr.sub_sector}, N={pr.peer_count})",
                f"- **Today Rotation:** `{pr.peers_green}` Green / `{pr.peers_red}` Red / `{pr.peers_flat}` Flat (`{pr.green_pct:.0f}%` green; median `{pr.sector_median_chg_pct:+.2f}%`) | **{bundle.ticker} Rank:** `{_ord_pct(pr.ticker_today_percentile)}`",
                f"- **Valuation & Ownership vs Peers:** TTM P/E median `{_f(pr.pe_median, 1, '', '×')}` ({_ord_pct(pr.pe_percentile)}) | P/B median `{_f(pr.pb_median, 2, '', '×')}` ({_ord_pct(pr.pb_percentile)}) | Div Yield median `{_f(pr.div_yield_median, 2, '', '%')}` ({_ord_pct(pr.div_yield_percentile)}) | Inst Own median `{_f(pr.inst_own_median, 1, '', '%')}` ({_ord_pct(pr.inst_own_percentile)})",
                f"- **Category Split in Sub-Sector:** Category A `{pr.category_a_count}` | Category B `{pr.category_b_count}`",
                f"- **Leaders:** {top_s} | **Laggards:** {bot_s}",
            ]
        )
    else:
        lines.extend(["", "## 5. Sub-Sector Peer Audit (UNAVAILABLE)", "- Peer snapshot unavailable for this run."])

    # Section 6: Shareholding Trajectory (always rendered)
    sh = bundle.shareholding_summary
    if sh.get("months", 0) > 0:
        sp_delta = sh.get("sponsor_delta_from_peak_pp", 0.0)
        d12 = sh.get("delta_12m_pp")
        d12_txt = f"12m Δ `{d12:+.2f} pp` vs {sh.get('lookback_12m_date')}" if d12 is not None else "12m Δ `n/a (<12m history)`"
        lines.extend(
            [
                "",
                f"## 6. Shareholding Trajectory ({sh['months']} Months / {sh.get('calendar_months', sh['months'])} Cal. Span: {sh['start_date']} → {sh['latest_date']})",
                f"- **Latest Mix:** Sponsor `{sh['sponsor_pct']:.2f}%` (peak Δ `{sp_delta:+.2f} pp`) | Govt `{sh.get('govt_pct', 0.0):.2f}%` | Institute `{sh['institute_pct']:.2f}%` | Foreign `{sh['foreign_pct']:.2f}%` | Public `{sh['public_pct']:.2f}%`",
                f"- **Institutional Peak-to-Current:** Peak `{sh['peak_institute_pct']:.2f}%` ({sh['peak_institute_date']}) → Current `{sh['institute_pct']:.2f}%` (`{sh['delta_from_peak_pp']:+.2f} pp`, {d12_txt}, Trend: `{sh['trend']}`)",
            ]
        )
    else:
        lines.extend(
            [
                "",
                "## 6. Shareholding Trajectory (UNAVAILABLE)",
                f"- No monthly shareholding disclosures cached. Enrich via `dse-trade shareholding {bundle.ticker} ...` (target >= 12 calendar months).",
            ]
        )

    # Section 7: Primary Filing Forensics (always rendered; includes live Tangible P/B & economic conclusion)
    if bundle.forensic:
        fn = bundle.forensic
        tangible_pb = round(q.close / fn.tangible_nav_ex_reval, 2) if (fn.tangible_nav_ex_reval and fn.tangible_nav_ex_reval > 0) else None
        credit_str = f" | Credit Rating `{fn.credit_rating}`" if fn.credit_rating else ""
        lines.extend(
            [
                "",
                f"## 7. Primary Filing Forensics (Period: {fn.latest_filing_period} | Verdict: {fn.fundamental_verdict})",
                f"- **Valuation & Returns:** Headline NAV `{_f(fn.headline_nav, 2, '৳')}` | Tangible NAV ex-Reval **`{_f(fn.tangible_nav_ex_reval, 2, '৳')}`** "
                f"(Live Tangible P/B **`{_f(tangible_pb, 2, '', '×')}`**) | Annualized ROE `{_f(fn.roe_annualized_pct, 2, '', '%')}` vs T-Bill Hurdle `{fn.tbill_hurdle_pct:.1f}%` | Last Cash Dividend `{_f(fn.last_cash_dividend_pct, 1, '', '%')}`{credit_str}",
                f"- **Cash Flow:** Latest NOCFPS `{_f(fn.nocfps_latest, 2, '৳')}` vs Prior `{_f(fn.nocfps_prior, 2, '৳')}`",
            ]
        )
        if fn.roe_annualized_pct is not None and tangible_pb is not None and fn.roe_annualized_pct < fn.tbill_hurdle_pct:
            lines.append(
                f"- **Economic Conclusion:** Trading at `{tangible_pb:.2f}×` tangible book while earning `{fn.roe_annualized_pct:.2f}%` ROE "
                f"(below Bangladesh's `{fn.tbill_hurdle_pct:.1f}%` risk-free T-bill hurdle) fails long-term value hurdles — treat strictly as a tactical trade."
            )
        for label, note in [
            ("Core Operations", fn.core_operating_note),
            ("Cash Flow Quality", fn.cash_flow_quality_note),
            ("Balance Sheet", fn.balance_sheet_note),
            ("Governance / Related-Party", fn.governance_and_related_party_note),
        ]:
            if note:
                lines.append(f"- **{label}:** {note}")
        if fn.discoveries:
            lines.append("- **Incremental Memory Discoveries:**")
            for disc in fn.discoveries[-8:]:
                lines.append(f"  - `[{disc.get('filing_period')}] [{disc.get('category')}]` {disc.get('finding')} *(src: {disc.get('source')})*")
    else:
        lines.extend(
            [
                "",
                "## 7. Primary Filing Forensics (UNVERIFIED — Missing Ledger)",
                f"- No durable quarterly forensic ledger cached for `{bundle.ticker}`. Run `dse-trade lankabd {bundle.ticker}`, verify primary filings, and persist via `dse-trade enrich {bundle.ticker} ...`.",
            ]
        )

    # Section 8: Intraday Tape Microstructure (always rendered)
    if bundle.intraday:
        it = bundle.intraday
        lines.extend(
            [
                "",
                f"## 8. Intraday Tape Microstructure (Session `{it.session_date}` | As of `{it.as_of_bst}` | Phase: `{it.time_phase}`)",
                f"- **Tape:** {it.swing_summary} | **Pattern:** `{it.swing_pattern}`",
                f"- **VWAP:** `৳{it.vwap:.2f}` ({it.vwap_source}) | LTP vs VWAP: `{it.price_vs_vwap:+.2f}` | Volume: `{it.volume_lakh:.2f}L` (Projected Full-Day: `{it.projected_full_day_lakh:.1f}L`) | Up / Down / Flat Bar Vol: `{it.up_vol_lakh:.2f}L / {it.down_vol_lakh:.2f}L / {it.flat_vol_lakh:.2f}L`",
            ]
        )
        if it.avg_trade_value_bdt is not None:
            lines.append(f"- **Ticket Microstructure:** Average trade size `৳{it.avg_trade_value_bdt:,.0f}`")
        if it.block_market_note:
            lines.append(f"- **Block Market:** {it.block_market_note}")
    else:
        lines.extend(["", "## 8. Intraday Tape Microstructure (UNAVAILABLE)", "- Intraday 5m tape was skipped or unavailable for this run."])

    # Section 9: Empirical DSE Regime Backtest (always rendered, with first-touch ordering & True MaxDD vs MAE)
    if bundle.backtest_all or bundle.backtest_sector:
        lines.extend(
            [
                "",
                "## 9. Empirical DSE Regime Backtest (Gross Forward Returns; Exit Strategies Net of 0.25% One-Way Cost, Stop-First)",
            ]
        )
        own_episodes: tuple[dict, ...] = ()
        own_total = 0
        for bt in (bundle.backtest_all, bundle.backtest_sector, bundle.backtest_extreme_all, bundle.backtest_extreme_sector):
            if not bt:
                continue
            warn = " ⚠️ LOW SAMPLE (N<15 — directional only)" if bt.low_sample_warning else ""
            meta_s = f" [{bt.corpus_tickers} tickers through {bt.corpus_as_of}]" if bt.corpus_as_of else ""
            lines.append(
                f"- **{bt.universe_label} (`{bt.regime.value}`, N={bt.sample_size}){meta_s}{warn}:** "
                f"Fwd Median 5d `{_fs(bt.fwd_5d_median_pct, 2, '%')}` | 10d `{_fs(bt.fwd_10d_median_pct, 2, '%')}` | "
                f"20d `{_fs(bt.fwd_20d_median_pct, 2, '%')}` | 10d MFE `{_fs(bt.mfe_10d_median_pct, 1, '%')}` | "
                f"20d MAE vs Entry `{_fs(bt.mae_20d_median_pct, 1, '%')}` | True 20d Peak-to-Trough MaxDD `{_fs(bt.true_max_dd_20d_median_pct, 1, '%')}`"
            )
            if bt.prob_target_before_stop_10d_pct is not None:
                lines.append(
                    f"  - **10d First-Touch (`{bt.target_upside_pct:+.1f}%` target vs `{bt.stop_drawdown_pct:+.1f}%` stop):** "
                    f"Target First `{bt.prob_target_before_stop_10d_pct:.1f}%` | Stop First `{bt.prob_stop_before_target_10d_pct:.1f}%` | "
                    f"Same-Bar Ambiguous `{bt.prob_both_same_bar_10d_pct:.1f}%` | Neither `{bt.prob_neither_10d_pct:.1f}%` "
                    f"*(Any-touch: Hit `{_f(bt.prob_hit_target1_10d_pct, 1, '', '%')}`, Stop `{_f(bt.prob_breach_stop_10d_pct, 1, '', '%')}`)*"
                )
            for s in bt.strategies:
                lines.append(f"  - `{s.name}`: median `{s.median_pct:+.2f}%` (mean `{s.mean_pct:+.2f}%`, IQR `[{s.p25_pct:+.1f}%, {s.p75_pct:+.1f}%]`)")
            if bt.ticker_own_episodes and not own_episodes:
                own_episodes = bt.ticker_own_episodes
                own_total = bt.ticker_own_total_episodes or len(bt.ticker_own_episodes)
        if own_episodes:
            shown = own_episodes[-4:]
            low_own = " *(low-N directional only)*" if own_total < 15 else ""
            ep_txt = "; ".join(
                f"{e['date']} (৳{e['close']}, RSI {e['rsi']} -> 10d {e['fwd_10d_pct']:+.1f}%, 20d {e['fwd_20d_pct']:+.1f}%, MFE {e['mfe_10d_pct']:+.1f}%)"
                for e in shown
            )
            lines.append(f"- **{bundle.ticker} Own Historical Episodes (showing latest {len(shown)} of {own_total}{low_own}):** {ep_txt}")
    else:
        lines.extend(["", "## 9. Empirical DSE Regime Backtest (UNAVAILABLE)", "- Backtest skipped or local historical corpus unavailable."])

    # Section 10: Diagnostics, Caveats & Data Provenance
    lines.extend(["", "## 10. Diagnostics, Caveats & Data Provenance"])
    for diag in bundle.diagnostics:
        lines.append(f"- **[{diag.severity.value.upper()}] `{diag.code}`:** {diag.message}")
    for cav in reg.caveats:
        lines.append(f"- **Caveat:** {cav}")
    for src in bundle.sources:
        delay = f", ~{src.delayed_minutes}m delay" if src.delayed_minutes else ""
        cache = " (cache hit)" if src.cache_hit else ""
        lines.append(f"- **Source:** {src.source} — `{src.scope}` as of `{src.as_of}`{delay}{cache}")

    return "\n".join(lines) + "\n"
