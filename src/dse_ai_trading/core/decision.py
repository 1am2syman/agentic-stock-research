"""Deterministic Persistent-Plan 2D Decision Matrix, strict integer-tick invariants, and net blended P&L."""

from __future__ import annotations

import math
from datetime import datetime

from ..contracts import (
    Diagnostic,
    DiagnosticSeverity,
    ExitStep,
    ForensicLedger,
    IndicatorBundle,
    IntradayAnalysis,
    MarketRegime,
    PeerBenchmark,
    PositionState,
    RegulatoryProfile,
    SnapshotQuote,
    StructuralProfile,
    TradeDecision,
    VerdictCode,
    is_forensic_verified,
)
from ..storage.memory import is_dse_market_open
from .intraday import dse_time_phase

from .costs import DSE_ROUND_TRIP_COST_PCT

# Plain-English regime descriptions strictly passing `lint_plain_english_alert` (never emitting "consolidation"!)
PLAIN_REGIME_LABELS: dict[MarketRegime, str] = {
    MarketRegime.PARABOLIC_RUN: "a stretched vertical surge",
    MarketRegime.BASE_BREAKOUT: "a fresh breakout",
    MarketRegime.UPTREND_PULLBACK: "a healthy pullback",
    MarketRegime.RANGE_CONSOLIDATION: "a flat sideways range",
    MarketRegime.OVERSOLD_SELLOFF: "a heavy slide",
    MarketRegime.DOWNTREND: "a downward trend",
}


def _to_ticks(price: float) -> int:
    """Convert BDT price to integer DSE ticks (1 tick = ৳0.10, minimum 1 tick)."""
    return max(1, int(round(float(price) * 10.0)))


def _floor_ticks(price: float) -> int:
    """Floor BDT price to integer DSE ticks so ceiling caps NEVER round up above statutory cutoffs (MAJOR-R4-1)."""
    return max(1, int(math.floor(float(price) * 10.0 + 1e-9)))


def _from_ticks(ticks: int) -> float:
    return round(max(1, ticks) / 10.0, 2)


def _round_tick(price: float) -> float:
    return _from_ticks(_to_ticks(price))


def _compute_net_blended_pnl(pos: PositionState | None, rem_exit_price: float) -> float | None:
    if pos is None or pos.avg_cost <= 0:
        return None
    sold_f = max(0.0, min(1.0, pos.sold_fraction))
    if sold_f > 0 and pos.realized_sell_price is None:
        raise ValueError(f"Position for {pos.ticker} has sold_fraction={sold_f} without realized_sell_price.")
    rem_f = 1.0 - sold_f
    eff_exit = (
        (sold_f * pos.realized_sell_price + rem_f * rem_exit_price)
        if (sold_f > 0 and pos.realized_sell_price is not None)
        else rem_exit_price
    )
    gross_pct = (eff_exit / pos.avg_cost - 1.0) * 100.0
    return round(gross_pct - DSE_ROUND_TRIP_COST_PCT, 2)


def _select_active_ceiling_above_spot(
    close: float,
    reg: RegulatoryProfile,
) -> tuple[float | None, str]:
    """Select the nearest applicable regulatory/valuation ceiling STRICTLY ABOVE current spot (B02/B05).

    - Never applies to already margin-disqualified or non-marginable categories.
    - Life insurers use ONLY their statutory 3.0x P/B ceiling (never audited 40x P/E).
    - When spot has already exceeded the conservative audited 40x cap (e.g. EIL at ৳48.00 > ৳47.20),
      automatically selects the still-active higher statutory TTM 40x ceiling (৳49.60)!
    """
    if not reg.margin_eligible_by_category or reg.margin_disqualified_now:
        return None, ""
    is_life = reg.life_insurer_pb3_ceiling is not None or "life insurer" in reg.statutory_margin_rule.lower()
    candidates: list[tuple[float, str]] = []
    if reg.statutory_margin_ceiling is not None and reg.statutory_margin_ceiling > close + 0.05:
        candidates.append((reg.statutory_margin_ceiling, "statutory margin-loan cutoff"))
    if (
        not is_life
        and reg.pe40_audited_ceiling is not None
        and reg.pe40_audited_ceiling > close + 0.05
    ):
        candidates.append((reg.pe40_audited_ceiling, "40x audited P/E cap"))
    if not candidates:
        return None, ""
    return min(candidates, key=lambda x: x[0])


def _build_fresh_targets(
    close: float,
    atr: float,
    struct: StructuralProfile,
    reg: RegulatoryProfile,
) -> tuple[tuple[float, float], tuple[float, float], bool, float | None, str]:
    """Compute strictly ordered integer-tick upside targets (`close < t1_low <= t1_high < t2_low <= t2_high`)."""
    close_t = _to_ticks(close)
    atr_t = max(1, _to_ticks(atr))

    effective_cliff, cliff_label = _select_active_ceiling_above_spot(close, reg)
    cliff_in_range = bool(effective_cliff is not None and close < effective_cliff <= close * 1.25)

    peak_floor = (
        struct.impulse_peak_high * 1.015
        if (struct.impulse_peak_high and close < struct.impulse_peak_high <= close * 1.10)
        else close * 1.07
    )
    t1_lo_t = max(close_t + 2, _to_ticks(max(close * 1.07, peak_floor)))
    t1_hi_t = max(t1_lo_t + max(1, atr_t // 2), _to_ticks(close * 1.11))

    if struct.broken_floor_resistance:
        bf_lo, bf_hi = struct.broken_floor_resistance
        if bf_hi > close * 1.03 and bf_lo <= close * 1.15:
            t1_lo_t = max(close_t + 2, _to_ticks(max(bf_lo, peak_floor, close * 1.06)))
            t1_hi_t = min(max(_to_ticks(bf_hi), t1_lo_t + max(1, atr_t // 2)), _to_ticks(close * 1.13))
            if t1_hi_t < t1_lo_t:
                t1_hi_t = t1_lo_t

    cliff_caps_t2 = False
    if cliff_in_range and effective_cliff is not None:
        cliff_t = _floor_ticks(effective_cliff)
        if cliff_t <= close_t:
            # Zero full DSE tick strictly below ceiling (e.g. SINOBANGLA ৳54.10 vs ৳54.18 ceiling): exit on next uptick
            t2_hi_t = close_t + 1
            t2_lo_t = t2_hi_t
            t1_lo_t, t1_hi_t = t2_lo_t, t2_hi_t
            cliff_caps_t2 = False
        elif cliff_t == close_t + 1:
            # Exactly 1 tick strictly at/below ceiling: place single immediate exit at cliff_t (<= effective_cliff)
            t2_hi_t = cliff_t
            t2_lo_t = t2_hi_t
            t1_lo_t, t1_hi_t = t2_lo_t, t2_hi_t
            cliff_caps_t2 = True
        else:
            t2_hi_t = max(close_t + 1, min(cliff_t - 1, _floor_ticks(effective_cliff * 0.995)))
            t2_lo_t = max(close_t + 1, min(t2_hi_t, _floor_ticks(effective_cliff * 0.975)))
            max_t1_hi_t = min(_floor_ticks(effective_cliff * 0.96), t2_lo_t - 1)
            if max_t1_hi_t <= close_t:
                t1_lo_t, t1_hi_t = t2_lo_t, t2_hi_t
            else:
                t1_hi_t = min(t1_hi_t, max_t1_hi_t)
                t1_lo_t = min(t1_lo_t, t1_hi_t)
                if t1_lo_t <= close_t:
                    t1_lo_t = min(t1_hi_t, close_t + 1)
            cliff_caps_t2 = True
    else:
        t2_lo_t = max(t1_hi_t + max(1, (atr_t * 6) // 10), _to_ticks(close * 1.14))
        t2_lo_t = min(t2_lo_t, max(t1_hi_t + 1, _to_ticks(close * 1.16)))
        t2_hi_t = max(t2_lo_t + max(1, (atr_t * 8) // 10), _to_ticks(close * 1.20))
        t2_hi_t = min(t2_hi_t, max(t2_lo_t + 1, _to_ticks(close * 1.22)))
        if t2_lo_t <= t1_hi_t:
            t2_lo_t = t1_hi_t + 1
        if t2_hi_t < t2_lo_t:
            t2_hi_t = t2_lo_t

    return (_from_ticks(t1_lo_t), _from_ticks(t1_hi_t)), (_from_ticks(t2_lo_t), _from_ticks(t2_hi_t)), cliff_caps_t2, effective_cliff, cliff_label


def build_trade_decision(
    quote: SnapshotQuote,
    ind: IndicatorBundle,
    struct: StructuralProfile,
    reg: RegulatoryProfile,
    regime: MarketRegime,
    peers: PeerBenchmark | None = None,
    intraday: IntradayAnalysis | None = None,
    forensic: ForensicLedger | None = None,
    position: PositionState | None = None,
    shareholding_diagnostics: tuple[Diagnostic, ...] = (),
    peer_diagnostics: tuple[Diagnostic, ...] = (),
    *,
    now_bst: datetime | None = None,
    history_reconciled_ok: bool = True,
    is_live_session: bool | None = None,
) -> TradeDecision:
    """Synthesize a deterministic, persistent-plan trading call with strict integer-tick invariants."""
    close = quote.close
    close_t = _to_ticks(close)
    atr = ind.atr_14 if (ind.atr_14 is not None and ind.atr_14 > 0) else max(0.10, close * 0.04)
    sma5 = ind.sma_5 or close
    diagnostics: list[Diagnostic] = []

    if position is None:
        has_position = False
    elif position.original_shares is not None:
        rem_shares = int(round(position.original_shares * (1.0 - position.sold_fraction)))
        has_position = rem_shares > 0
    else:
        has_position = position.sold_fraction < 1.0 - 1e-9

    vwap = intraday.vwap if intraday else round((quote.high + quote.low + close) / 3.0, 2)
    vwap_exec = _round_tick(vwap)

    # Live session wall clock (or authoritative OST MarketStatus) takes precedence over stale IntradayAnalysis (M4-13!)
    live_override = is_live_session
    if now_bst is not None:
        effective_live = is_dse_market_open(now_bst) if live_override is None else live_override
        if effective_live:
            phase = dse_time_phase(now_bst, is_live_session=True)
        elif live_override is False:
            phase = "CLOSE_1405"
        elif intraday is not None:
            phase = intraday.time_phase
        else:
            phase = dse_time_phase(now_bst, is_live_session=False)
    elif intraday is not None:
        phase = intraday.time_phase
    else:
        phase = "CLOSE_1405"

    avg10_lakh = (quote.avg_volume_10d / 1e5) if quote.avg_volume_10d else max(1.0, quote.volume / 1e5)
    heavy_vol_mark = round(max(avg10_lakh * 0.95, 1.0), 1)
    weak_bounce_max = round(max(avg10_lakh * 0.60, 0.5), 1)
    proj_vol_lakh = intraday.projected_full_day_lakh if intraday else round(quote.volume / 1e5, 2)

    # 1. Profit Targets FIRST (so trailed stop can be safely bounded below Target 2!)
    using_committed_targets = bool(
        has_position
        and position is not None
        and position.active_target1_low is not None
        and position.active_target1_high is not None
        and position.active_target2_low is not None
        and position.active_target2_high is not None
    )
    if using_committed_targets and position is not None:
        assert position.active_target1_low is not None and position.active_target1_high is not None
        assert position.active_target2_low is not None and position.active_target2_high is not None
        t1_low = _round_tick(position.active_target1_low)
        t1_high = _round_tick(max(position.active_target1_high, t1_low))
        # Preserve collapsed single-band committed targets (t1 == t2) identically across reloads (BLOCKER-R5-1!)
        is_collapsed_committed = (
            _to_ticks(position.active_target1_low) == _to_ticks(position.active_target2_low)
            and _to_ticks(position.active_target1_high) == _to_ticks(position.active_target2_high)
        )
        if is_collapsed_committed:
            t2_low, t2_high = t1_low, t1_high
        else:
            t2_low = _round_tick(max(position.active_target2_low, _from_ticks(_to_ticks(t1_high) + 1)))
            t2_high = _round_tick(max(position.active_target2_high, t2_low))
        effective_cliff, cliff_label = _select_active_ceiling_above_spot(close, reg)
        cliff_caps_t2 = bool(effective_cliff is not None and t2_high <= effective_cliff <= t2_high * 1.05)
    else:
        (t1_low, t1_high), (t2_low, t2_high), cliff_caps_t2, effective_cliff, cliff_label = _build_fresh_targets(
            close, atr, struct, reg
        )

    # 2. Structural Safety Line (Hard Stop) & Co-Trailed Volume-Break Line (BLOCKER-R3-1!)
    prior_low = next((v for k, v in struct.structural_support_levels if k == "prior_session_low"), None)
    if regime == MarketRegime.PARABOLIC_RUN and prior_low:
        computed_stop = _round_tick(min(prior_low, sma5))
    elif prior_low and prior_low < close:
        computed_stop = _round_tick(max(close - 1.6 * atr, min(prior_low, sma5 * 0.98)))
    else:
        computed_stop = _round_tick(max(close - 1.6 * atr, sma5 * 0.97))

    actively_breaking = quote.change_pct < 0 and (close < vwap or (prior_low is not None and close < prior_low))
    if computed_stop >= close and (not actively_breaking or not has_position):
        computed_stop = _from_ticks(max(1, close_t - max(1, _to_ticks(max(0.20, 1.2 * atr)))))

    plan_note: str | None = None
    trailed_stop = False
    if has_position and position is not None and position.active_stop is not None:
        # Monotonic trailing rule: NEVER retreat stop downward on a selloff; bound trailed stop strictly < Target 2!
        max_trailed_stop = _from_ticks(max(1, _to_ticks(t2_low) - 1))
        cand_stop = min(computed_stop, max_trailed_stop)
        if close > position.active_stop and cand_stop > position.active_stop and cand_stop < close:
            hard_stop = cand_stop
            trailed_stop = True
            plan_note = f"Trailed closing safety line up from ৳{position.active_stop:.2f} to ৳{hard_stop:.2f}."
        else:
            hard_stop = _round_tick(position.active_stop)
    else:
        hard_stop = computed_stop

    stop_t = _to_ticks(hard_stop)

    # Fresh tick-ordered vol_break_line (`stop_t < vb_t < close_t` when room exists, else `hard_stop`)
    if close_t > stop_t + 1:
        gap_t = close_t - stop_t
        computed_vb_t = min(close_t - 1, max(stop_t + 1, stop_t + max(1, (gap_t * 65) // 100)))
        computed_vb = _from_ticks(computed_vb_t)
    else:
        computed_vb = hard_stop

    if has_position and position is not None and position.active_vol_break_line is not None:
        old_vb = _round_tick(position.active_vol_break_line)
        if trailed_stop or old_vb < hard_stop:
            # Co-trail vol_break_line strictly monotonically: NEVER retreat below committed old_vb (BLOCKER-R4-1 / B4-03!)
            new_vb_cand = min(computed_vb, _from_ticks(close_t - 1)) if close_t > stop_t + 1 else hard_stop
            if using_committed_targets:
                max_vb_t2 = _from_ticks(max(stop_t, _to_ticks(t2_low) - 1))
                new_vb_cand = min(new_vb_cand, max_vb_t2)
            vol_break_line = max(hard_stop, old_vb, new_vb_cand)
        else:
            vol_break_line = max(hard_stop, old_vb)
    else:
        vol_break_line = max(hard_stop, computed_vb)

    has_quiet_dip_room = close_t >= stop_t + 3
    if has_quiet_dip_room:
        gap_t = close_t - stop_t
        def_lo_t = max(stop_t + 1, min(close_t - 1, stop_t + max(1, (gap_t * 35) // 100)))
        def_hi_t = max(def_lo_t, min(close_t - 1, stop_t + max(1, (gap_t * 75) // 100)))
        defensive_low = _from_ticks(def_lo_t)
        defensive_high = _from_ticks(def_hi_t)
    else:
        defensive_low = hard_stop
        defensive_high = hard_stop

    # Clamp weak_bounce_top strictly below the NEXT ACTIVE upside target (T1 before T1 fill, else T2); suppress if <= 1 tick headroom (MAJOR-R4-1 / B4-06!)
    t1_done = bool(position and position.target1_executed)
    active_upside_low = t2_low if (t1_done or t1_low >= t2_low) else t1_low
    active_up_t = _to_ticks(active_upside_low)
    raw_wb_top = _round_tick(close + max(0.20, min(0.60 * atr, close * 0.03)))
    if active_up_t > close_t + 1:
        weak_bounce_top = _from_ticks(max(close_t, min(_to_ticks(raw_wb_top), active_up_t - 1)))
    else:
        weak_bounce_top = close

    near_stop_trigger = _round_tick(hard_stop + max(0.30, 0.45 * atr))

    # 3. Sector breadth, concentration, and fundamental guardrails
    sector_green_pct = peers.green_pct if peers else 50.0
    sector_count = peers.peer_count if peers else 0
    active_peers = (peers.peers_green + peers.peers_red) if peers else 0
    sector_red = peers.peers_red if peers else 0
    sector_green = peers.peers_green if peers else 0
    peer_codes = {d.code for d in peer_diagnostics} | ({d.code for d in peers.diagnostics} if peers else set())
    sector_rollover_active = (
        "SECTOR_ROLLOVER" in peer_codes
        or (sector_count >= 10 and active_peers >= 5 and sector_red >= 4 and sector_red > sector_green and sector_green_pct < 40.0 and quote.change_pct < 0)
    )
    sector_rollover_exit = sector_rollover_active and close < vwap
    bearish_divergence = (
        sector_count >= 10
        and active_peers >= 5
        and sector_green_pct >= 65.0
        and quote.change_pct < 0
    )

    is_concentrated = bool(position and position.portfolio_weight_pct is not None and position.portfolio_weight_pct >= 20.0)
    if is_concentrated and position is not None and position.portfolio_weight_pct is not None:
        diagnostics.append(
            Diagnostic(
                code="CONCENTRATED_POSITION_SIZING",
                severity=DiagnosticSeverity.WARNING,
                message=(
                    f"Position weight is {position.portfolio_weight_pct:.1f}% of portfolio (>= 20%). "
                    "Favor trimming 25% into the next bounce to reduce single-stock concentration."
                ),
            )
        )

    verdict_up = (forensic.fundamental_verdict or "").upper() if forensic else ""
    weak_fundamentals = bool(
        forensic
        and (
            (forensic.roe_annualized_pct is not None and forensic.roe_annualized_pct < forensic.tbill_hurdle_pct * 0.75)
            or any(tok in verdict_up for tok in ("WEAK", "MOMENTUM", "AVOID", "DISTRESSED", "DISQUALIFIED"))
        )
    )
    if weak_fundamentals and forensic is not None:
        diagnostics.append(
            Diagnostic(
                code="MOMENTUM_ONLY_GUARDRAIL",
                severity=DiagnosticSeverity.INFO,
                message=(
                    f"{quote.ticker} fails fundamental investment hurdles (ROE {forensic.roe_annualized_pct}% vs "
                    f"{forensic.tbill_hurdle_pct}% T-bill). Treat strictly as a tactical trade; never average down or buy back sold shares."
                ),
            )
        )

    # 4. Complete Entry-Readiness Assessment (B07 + MAJOR-R3-3 + B08)
    forensic_ok = is_forensic_verified(forensic)
    floor_frozen = any(d.code == "FLOOR_PRICE_FREEZE_DETECTED" for d in ind.diagnostics)
    reg_codes = {d.code for d in reg.diagnostics}
    sh_codes = {d.code for d in shareholding_diagnostics}

    entry_blockers: list[str] = []
    if "RULES_UNVERIFIED" in reg_codes:
        entry_blockers.append("historical regulatory evidence is unavailable")
    if not history_reconciled_ok:
        entry_blockers.append("corporate-action price history refresh failed — data unreconciled")
    if floor_frozen:
        entry_blockers.append("stock is frozen/illiquid with zero recent price range")
    if not ind.myopia_passed:
        entry_blockers.append(f"history is too short ({ind.bars_used} < 250 bars)")
    if not forensic_ok:
        entry_blockers.append("quarterly filings are not yet verified in memory")
    elif weak_fundamentals:
        entry_blockers.append("fundamentals fail quality/return hurdles")
    if "MYOPIA_MISSING_SHAREHOLDING" in sh_codes:
        entry_blockers.append("monthly shareholding history is missing")
    if "MYOPIA_SHORT_SHAREHOLDING_WINDOW" in sh_codes:
        entry_blockers.append("shareholding history covers fewer than 12 calendar months")
    if "STATUTORY_TTM_EPS_UNVERIFIED" in reg_codes or "STATUTORY_LIFE_NAV_UNVERIFIED" in reg_codes:
        entry_blockers.append("statutory margin valuation inputs (TTM EPS/NAV) are missing")
    if "BANK_NPL_UNVERIFIED" in reg_codes:
        entry_blockers.append("bank bad-loan ratio is unverified against the 10% limit")
    if "BANK_NPL_CLIFF_BREACHED" in reg_codes:
        entry_blockers.append("bank bad-loan ratio exceeds the 10% cash-dividend ban")
    if "BANK_NPL_NEAR_CLIFF" in reg_codes:
        entry_blockers.append("bank bad-loan ratio sits in the 8–10% danger zone")
    if "BANK_PROVISION_DIVIDEND_BAN" in reg_codes or "BANK_CAPITAL_ADEQUACY_DEFICIT" in reg_codes:
        entry_blockers.append("bank faces Bangladesh Bank provisioning/capital dividend restrictions")
    if "BANK_FY2026_PAIDUP_CASH_DIV_BAN" in reg_codes:
        entry_blockers.append("bank paid-up capital (<৳2,000 Cr) bars FY2026+ cash dividends under BB SPCD-06")
    if "BANK_DIVIDEND_PREREQS_UNVERIFIED" in reg_codes:
        entry_blockers.append("bank provisioning, CRAR, or paid-up capital prerequisites are unverified")
    if "NON_MARGINABLE_CATEGORY" in reg_codes:
        entry_blockers.append(f"Category {reg.category.value} is excluded from margin financing")
    if "MARKET_CATEGORY_UNVERIFIED" in reg_codes:
        entry_blockers.append("DSE market category (A/B/Z) is unverified")
    if reg.margin_disqualified_now and "NON_MARGINABLE_CATEGORY" not in reg_codes:
        entry_blockers.append("stock is currently disqualified from BSEC margin financing")
    if reg.distance_to_margin_cliff_pct is not None and 0.0 <= reg.distance_to_margin_cliff_pct <= 3.0:
        entry_blockers.append("price is within 3% of the statutory margin ceiling")
    if "SPONSOR_SELLING_DETECTED" in sh_codes:
        entry_blockers.append("sponsors/directors have reduced their stake")
    if sector_rollover_active and peers:
        entry_blockers.append(f"{peers.sub_sector} stocks are broadly falling ({sector_green_pct:.0f}% rising)")
    # Reject BUY when structural stop leaves < 2 ticks below entry OR upside target leaves < 3 ticks above entry (B4-06A!)
    buy_stop_room_ok = _to_ticks(hard_stop) <= close_t - 2
    buy_upside_room_ok = _to_ticks(t1_low) >= close_t + 3

    hard_disqualified_entry = bool(
        not history_reconciled_ok
        or floor_frozen
        or "BANK_NPL_CLIFF_BREACHED" in reg_codes
        or "NON_MARGINABLE_CATEGORY" in reg_codes
        or "BANK_PROVISION_DIVIDEND_BAN" in reg_codes
        or "BANK_CAPITAL_ADEQUACY_DEFICIT" in reg_codes
        or "BANK_FY2026_PAIDUP_CASH_DIV_BAN" in reg_codes
        or reg.bank_dividend_eligible is False
        or reg.margin_disqualified_now
    )

    # 5. Deterministic Verdict Selection — EXACTLY MATCHING published trigger conditions
    if not has_position:
        if regime == MarketRegime.PARABOLIC_RUN or (ind.rsi_14 is not None and ind.rsi_14 >= 72.0):
            verdict = VerdictCode.NO_POSITION_AVOID_CHASING
            headline = f"Do not chase right now — {quote.ticker} ৳{close:.2f} ({quote.change_pct:+.2f}%)"
            outlook = (
                f"{quote.ticker} is stretched after a sharp run; buying here gives poor reward-to-risk. "
                f"Wait for a calmer reset toward ৳{struct.pre_impulse_52w_high:.2f} or a fresh base."
            )
        elif regime in (MarketRegime.UPTREND_PULLBACK, MarketRegime.BASE_BREAKOUT) and not entry_blockers and buy_stop_room_ok and buy_upside_room_ok:
            verdict = VerdictCode.NO_POSITION_BUY_ZONE
            headline = f"Constructive setup to scale in — {quote.ticker} ৳{close:.2f} ({quote.change_pct:+.2f}%)"
            outlook = (
                f"{quote.ticker} sits in a healthy trend with verified filings and clean regulatory headroom. "
                f"Scale in over two tranches with a closing exit below ৳{hard_stop:.2f}."
            )
        else:
            verdict = VerdictCode.NO_POSITION_WAIT_PULLBACK
            headline = f"Wait on the sidelines — {quote.ticker} ৳{close:.2f} ({quote.change_pct:+.2f}%)"
            if not buy_stop_room_ok and not entry_blockers:
                entry_blockers.append(f"safety line (৳{hard_stop:.2f}) sits too close to current price for clean entry")
            if not buy_upside_room_ok and not entry_blockers:
                entry_blockers.append(f"upside target (৳{t1_low:.2f}) sits too close to current price for clean entry")
            if not entry_blockers:
                if close < vwap:
                    entry_blockers.append(f"price sits below today's average traded price (৳{vwap:.2f})")
                else:
                    entry_blockers.append(f"setup is in {PLAIN_REGIME_LABELS[regime]} without a fresh entry trigger")
            reason_txt = "; ".join(entry_blockers[:3])
            if hard_disqualified_entry:
                outlook = f"Stay in cash on {quote.ticker} ({reason_txt}). Stand aside until regulatory/risk blockers resolve."
            elif not forensic_ok:
                outlook = f"Hold off on buying {quote.ticker} ({reason_txt}). Verify primary filings before risking capital."
            elif close < vwap:
                outlook = f"Hold off on buying {quote.ticker} ({reason_txt}). Re-check once buyers hold above ৳{vwap_exec:.2f}."
            else:
                outlook = f"Hold off on buying {quote.ticker} ({reason_txt}). Wait for a cleaner pullback or breakout."
    elif not history_reconciled_ok:
        verdict = VerdictCode.WATCH_CLOSELY_DEFENSIVE
        headline = f"Hold / verify data first — {quote.ticker} ৳{close:.2f} ({quote.change_pct:+.2f}%)"
        outlook = (
            f"Daily price history refresh/reconciliation failed for {quote.ticker}. "
            "Verify live chart prices manually before placing automated exit orders."
        )
    else:
        is_closing_window = phase in ("PRECLOSE_1340", "CLOSE_1405")
        closing_stop_breached = close <= hard_stop and is_closing_window
        # Emergency >=3% gap crash below safety line executes EVEN during 10:00–10:15 PRE_OPEN (matches price-volume-scaling.md!)
        emergency_crash_breach = close <= _round_tick(hard_stop * 0.97)
        heavy_vol_selloff = (
            close <= vol_break_line
            and proj_vol_lakh >= heavy_vol_mark
            and (quote.change_pct < 0 or close < vwap)
            and phase != "PRE_OPEN"
        )
        conc_suffix = " >=20% weight: trim 25% on bounce." if is_concentrated else ""
        no_buyback_suffix = " Do not buy back sold shares." if (weak_fundamentals and not is_concentrated) else ""

        if closing_stop_breached or emergency_crash_breach:
            verdict = VerdictCode.EXIT_100_REMAINING
            headline = f"Action: Sell 100% of remaining shares now — {quote.ticker} ৳{close:.2f} ({quote.change_pct:+.2f}%)"
            outlook = (
                f"{quote.ticker} broke your ৳{hard_stop:.2f} safety line. Protect your gains now rather than "
                f"risking a deeper slide toward ৳{struct.pre_impulse_52w_high:.2f}."
            )
        elif heavy_vol_selloff:
            verdict = VerdictCode.EXIT_100_REMAINING
            headline = f"Action: Sell 100% of remaining shares now — {quote.ticker} ৳{close:.2f} ({quote.change_pct:+.2f}%)"
            outlook = (
                f"Sellers pushed {quote.ticker} to/below ৳{vol_break_line:.2f} on heavy trading "
                f"({proj_vol_lakh:.1f}L pace vs {heavy_vol_mark:.1f}L mark) — exit remaining shares now."
            )
        elif sector_rollover_exit:
            verdict = VerdictCode.EXIT_100_REMAINING
            headline = f"Action: Sell 100% of remaining shares now — {quote.ticker} ৳{close:.2f} ({quote.change_pct:+.2f}%)"
            outlook = (
                f"Most {peers.sub_sector if peers else 'sector'} stocks turned red ({sector_green_pct:.0f}% rising) "
                f"while {quote.ticker} trades below today's average price (৳{vwap:.2f}). Lock in your result now."
            )
        elif close >= t2_low:
            verdict = VerdictCode.EXIT_FINAL_100_TARGET2
            headline = f"Action: Sell final 100% of what's left — {quote.ticker} ৳{close:.2f} ({quote.change_pct:+.2f}%)"
            if effective_cliff is not None and close >= effective_cliff:
                cliff_txt = f" above the ৳{effective_cliff:.2f} {cliff_label}"
            elif cliff_caps_t2 and effective_cliff is not None:
                cliff_txt = f" right below the ৳{effective_cliff:.2f} {cliff_label}"
            else:
                cliff_txt = ""
            outlook = f"{quote.ticker} reached your upper profit target{cliff_txt}. Exit cleanly into strong liquidity."
        elif close >= t1_low and not t1_done:
            verdict = VerdictCode.TRIM_50_OF_REMAINING_TARGET1
            headline = f"Action: Sell 50% of remaining shares — {quote.ticker} ৳{close:.2f} ({quote.change_pct:+.2f}%)"
            outlook = (
                f"{quote.ticker} reached Target 1 (৳{t1_low:.2f}–৳{t1_high:.2f}) where prior holders unload. "
                f"Book half of what's left now and let the final piece try for ৳{t2_low:.2f}–৳{t2_high:.2f}."
            )
        elif weak_bounce_top > close and quote.change_pct > 0 and close < vwap and proj_vol_lakh < weak_bounce_max and close <= weak_bounce_top:
            verdict = VerdictCode.DEFENSIVE_TRIM_50_WEAK_BOUNCE
            headline = f"Consider trimming 50% of remaining shares — {quote.ticker} ৳{close:.2f} ({quote.change_pct:+.2f}%)"
            outlook = (
                f"This bounce is on light trading ({proj_vol_lakh:.1f}L pace < {weak_bounce_max:.1f}L) and stalling under "
                f"today's avg price (৳{vwap:.2f}). Locking in half of what's left lowers risk."
            )
        elif close <= near_stop_trigger or (close <= hard_stop and not is_closing_window):
            verdict = VerdictCode.WATCH_CLOSELY_DEFENSIVE
            headline = f"Watch closely, sell 0% for now — {quote.ticker} ৳{close:.2f} ({quote.change_pct:+.2f}%)"
            div_txt = f" while {sector_green_pct:.0f}% of peers rose" if bearish_divergence else ""
            outlook = (
                f"{quote.ticker} sits near your ৳{hard_stop:.2f} safety line{div_txt} on light/moderate trading "
                f"({proj_vol_lakh:.1f}L vs {heavy_vol_mark:.1f}L mark). Exit 100% if ৳{hard_stop:.2f} breaks at close.{conc_suffix}"
            )
        elif close > struct.prior_52w_high and proj_vol_lakh >= heavy_vol_mark:
            verdict = VerdictCode.HOLD_BULLISH_BREAKOUT
            headline = f"Hold for higher targets — {quote.ticker} ৳{close:.2f} ({quote.change_pct:+.2f}%)"
            outlook = (
                f"Buyers broke above the prior 52-week high (৳{struct.prior_52w_high:.2f}) on strong trading "
                f"({proj_vol_lakh:.1f}L pace). Let remaining shares work toward ৳{t1_low:.2f}–৳{t2_high:.2f}.{conc_suffix}"
            )
        elif close >= vwap and quote.change_pct >= 0:
            verdict = VerdictCode.HOLD_MOMENTUM_RECOVERING
            headline = f"Hold for now — {quote.ticker} ৳{close:.2f} ({quote.change_pct:+.2f}%)"
            outlook = f"Buyers are holding {quote.ticker} above today's average traded price (৳{vwap:.2f}); stay patient for your targets.{conc_suffix}"
        elif bearish_divergence and peers:
            verdict = VerdictCode.HOLD_BUT_WATCH_ROTATION
            headline = f"Hold for now, watch closely — {quote.ticker} ৳{close:.2f} ({quote.change_pct:+.2f}%)"
            outlook = (
                f"{quote.ticker} holds above your ৳{hard_stop:.2f} safety line on moderate trading, "
                f"but lags while {sector_green_pct:.0f}% of {peers.sub_sector} stocks rise.{conc_suffix}{no_buyback_suffix}"
            )
        else:
            verdict = VerdictCode.HOLD_QUIET_CONSOLIDATION
            headline = f"Hold for now — no action needed. {quote.ticker} ৳{close:.2f} ({quote.change_pct:+.2f}%)"
            outlook = f"Calm sideways trading above your ৳{hard_stop:.2f} safety line on moderate volume ({proj_vol_lakh:.1f}L pace).{conc_suffix}"

    # 6. Build Coherent, Non-Overlapping Plan (including dedicated TRIM_50 & DEFENSIVE_TRIM ladders — BLOCKER-R3-2!)
    rem_ratio = (1.0 - position.sold_fraction) if position else 1.0
    all_orig: int | None = max(1, int(round(rem_ratio * 100))) if rem_ratio > 0 else 0
    if all_orig is not None and all_orig <= 1:
        # Avoid claiming 1% + 1% = 2% of original when only <=1% remains (M4-07)
        half_orig: int | None = None
        final_orig: int | None = None
    else:
        half_orig = int(round(rem_ratio * 50))
        final_orig = max(1, (all_orig or 0) - half_orig)

    cliff_note = (
        f"Right before ৳{effective_cliff:.2f} ({cliff_label}), where rallies routinely stall."
        if (cliff_caps_t2 and effective_cliff is not None)
        else (
            f"At/above ৳{effective_cliff:.2f} ({cliff_label}) — take full profits on next uptick."
            if (effective_cliff is not None and close >= _from_ticks(_floor_ticks(effective_cliff)))
            else "Upper tactical target — take full profits into strength."
        )
    )

    if not has_position:
        if verdict == VerdictCode.NO_POSITION_BUY_ZONE:
            # Strict disjoint tick ordering guaranteed: hard_stop < entry_lo <= close < entry2_lo <= entry2_hi < t1_low <= t2_high (B4-06A!)
            entry_lo = _from_ticks(max(stop_t + 1, min(close_t, _to_ticks(defensive_low))))
            max_e2_t = max(close_t + 1, _to_ticks(t1_low) - 1)
            entry2_lo_t = min(max(close_t + 1, _to_ticks(vwap_exec)), max_e2_t)
            entry2_hi_t = min(max(entry2_lo_t, _to_ticks(close * 1.03)), max_e2_t)
            entry2_lo = _from_ticks(entry2_lo_t)
            entry2_hi = _from_ticks(entry2_hi_t)
            ladder: tuple[ExitStep, ...] = (
                ExitStep("entry", f"Entry tranche 1 near ৳{entry_lo:.2f}–৳{close:.2f}", entry_lo, close, 50, 50, "Scale in calmly without chasing spikes.", action_label="Buy"),
                ExitStep("entry", f"Entry tranche 2 above ৳{entry2_lo:.2f} on strong buying (>={heavy_vol_mark:.1f}L pace)", entry2_lo, entry2_hi, 50, 50, "Add only when buyers confirm control.", action_label="Buy"),
                ExitStep("downside", f"Planned closing exit if price finishes <= ৳{hard_stop:.2f}", None, hard_stop, 100, 100, "Pre-committed risk cap before buying.", action_label="Sell"),
                ExitStep("upside", f"Profit target zone ৳{t1_low:.2f}–৳{t2_high:.2f}", t1_low, t2_high, 100, 100, cliff_note, action_label="Sell"),
            )
        elif hard_disqualified_entry:
            ladder = (
                ExitStep("entry", f"Stay in cash right now (buy 0% at ৳{close:.2f})", None, close, 0, 0, "Disqualified by active regulatory or liquidity blocker.", action_label="Wait"),
            )
        else:
            pullback_support = _round_tick(min(struct.pre_impulse_52w_high, defensive_low))
            if pullback_support >= close:
                pullback_support = _from_ticks(max(1, min(close_t - 1, _to_ticks(max(hard_stop, close * 0.96)))))
            reclaim_level = _from_ticks(max(close_t + 1, _to_ticks(vwap_exec)))
            ladder = (
                ExitStep("entry", f"Stay in cash right now (buy 0% at ৳{close:.2f})", None, close, 0, 0, "Wait for blockers to clear or a healthier pullback.", action_label="Wait"),
                ExitStep("entry", f"Re-check entry only near ৳{pullback_support:.2f} support or above ৳{reclaim_level:.2f} once verified", pullback_support, reclaim_level, 0, 0, "Zero immediate allocation until blockers clear.", action_label="Wait"),
            )
    elif not history_reconciled_ok:
        # Never emit executable sell orders when history reconciliation failed (M4-04!)
        ladder = (
            ExitStep(
                "downside",
                f"Verify live chart & corporate-action prices manually near ৳{close:.2f} before placing orders",
                None,
                close,
                0,
                0,
                "Automated daily price reconciliation failed; automated sell triggers are paused until verified.",
                action_label="Wait",
            ),
        )
    elif verdict in (VerdictCode.EXIT_100_REMAINING, VerdictCode.EXIT_FINAL_100_TARGET2):
        ladder = (
            ExitStep(
                "immediate",
                f"Exit remaining shares now via limit sell near ৳{close:.2f}",
                close,
                close,
                100,
                all_orig,
                "Triggered decisive exit rule — lock in your outcome cleanly without averaging down.",
                action_label="Sell",
            ),
        )
    elif verdict == VerdictCode.TRIM_50_OF_REMAINING_TARGET1:
        t1_exec_hi = min(max(close, t1_high), _from_ticks(max(close_t, _to_ticks(t2_low) - 1)))
        ladder = (
            ExitStep(
                "immediate",
                f"Sell 50% of remaining now into Target 1 strength near ৳{close:.2f} (৳{t1_low:.2f}–৳{t1_high:.2f} zone)",
                close,
                t1_exec_hi,
                50,
                half_orig,
                "Target 1 reached — lock in half of your remaining stake into trapped-seller liquidity.",
                action_label="Sell",
            ),
            ExitStep(
                "upside",
                f"Reaches ৳{t2_low:.2f}–৳{t2_high:.2f} (limit sell final piece)",
                t2_low,
                t2_high,
                100,
                final_orig,
                cliff_note,
                action_label="Sell",
            ),
            ExitStep(
                "downside",
                f"Closes <= ৳{hard_stop:.2f}, OR drops <= ৳{vol_break_line:.2f} on heavy selling (>={heavy_vol_mark:.1f}L pace)",
                None,
                hard_stop,
                100,
                final_orig,
                "Protects remaining runner if momentum fails after Target 1 trim.",
                action_label="Sell",
            ),
        )
    elif verdict == VerdictCode.DEFENSIVE_TRIM_50_WEAK_BOUNCE:
        t_steps: list[ExitStep] = [
            ExitStep(
                "immediate",
                f"Trim 50% of remaining now into this light-volume bounce near ৳{close:.2f} (<{weak_bounce_max:.1f}L pace)",
                close,
                weak_bounce_top,
                50,
                half_orig,
                "Locks in gains into a tired bounce while keeping a smaller runner above the safety line.",
                action_label="Sell",
            ),
            ExitStep(
                "downside",
                f"Closes <= ৳{hard_stop:.2f}, OR drops <= ৳{vol_break_line:.2f} on heavy selling (>={heavy_vol_mark:.1f}L pace)",
                None,
                hard_stop,
                100,
                final_orig,
                "Exits remaining runner if support breaks.",
                action_label="Sell",
            ),
            ExitStep(
                "upside",
                f"Reaches ৳{t2_low:.2f}–৳{t2_high:.2f} (limit sell remaining piece)",
                t2_low,
                t2_high,
                100,
                final_orig,
                cliff_note,
                action_label="Sell",
            ),
        ]
        ladder = tuple(t_steps)
    else:
        steps: list[ExitStep] = []
        if has_quiet_dip_room:
            steps.append(
                ExitStep(
                    "downside",
                    f"Quiet dip around ৳{defensive_low:.2f}–৳{defensive_high:.2f} on light trading (<{heavy_vol_mark:.1f}L pace)",
                    defensive_low,
                    defensive_high,
                    0,
                    0,
                    "Normal cooling off; tight stops on light volume get whipsawed.",
                    action_label="Sell",
                )
            )
        if weak_bounce_top > close:
            steps.append(
                ExitStep(
                    "downside",
                    f"Weak green bounce into ৳{close:.2f}–৳{weak_bounce_top:.2f} stalling below avg price on light trading (<{weak_bounce_max:.1f}L pace)",
                    close,
                    weak_bounce_top,
                    50,
                    half_orig,
                    "Locks in gains into a tired bounce while keeping a smaller piece above the safety line.",
                    action_label="Sell",
                )
            )
        steps.append(
            ExitStep(
                "downside",
                f"Closes <= ৳{hard_stop:.2f}, OR drops <= ৳{vol_break_line:.2f} on heavy selling (>={heavy_vol_mark:.1f}L pace), OR sector rolls over (more red than green, <40% rising) below avg price",
                None,
                hard_stop,
                100,
                all_orig,
                "Trend support or sector wave broke; never turn a short-term trade into a long-term hold.",
                action_label="Sell",
            )
        )
        if not t1_done and t1_low < t2_low:
            steps.append(
                ExitStep(
                    "upside",
                    f"Reaches ৳{t1_low:.2f}–৳{t1_high:.2f} (limit sell into strength)",
                    t1_low,
                    t1_high,
                    50,
                    half_orig,
                    "Prior trapped-seller zone where rallies routinely face profit-taking.",
                    action_label="Sell",
                )
            )
            upside_final_orig = final_orig
        else:
            upside_final_orig = all_orig
        steps.append(
            ExitStep(
                "upside",
                f"Reaches ৳{t2_low:.2f}–৳{t2_high:.2f} (limit sell final piece)",
                t2_low,
                t2_high,
                100,
                upside_final_orig,
                cliff_note,
                action_label="Sell",
            )
        )
        ladder = tuple(steps)

    # 7. Net Blended P&L Scenarios (accurate immediate-trim & post-Target-1 remaining accounting — M4-08 & MAJOR-R3-4!)
    pnl_now = _compute_net_blended_pnl(position, close)
    pnl_stop = _compute_net_blended_pnl(position, hard_stop)
    t1_done_or_collapsed = bool(t1_done or t1_low >= t2_low)
    t2_mid = (t2_low + t2_high) / 2.0
    if verdict in (VerdictCode.DEFENSIVE_TRIM_50_WEAK_BOUNCE, VerdictCode.TRIM_50_OF_REMAINING_TARGET1):
        # Immediate 50% fill at current price + remaining 50% runner at Target 2 midpoint (M4-08!)
        avg_target_exit = 0.5 * close + 0.5 * t2_mid
    elif t1_done_or_collapsed:
        avg_target_exit = t2_mid
    else:
        avg_target_exit = 0.5 * ((t1_low + t1_high) / 2.0) + 0.5 * t2_mid
    pnl_targets = _compute_net_blended_pnl(position, avg_target_exit)

    return TradeDecision(
        ticker=quote.ticker,
        regime=regime,
        verdict=verdict,
        has_position=has_position,
        headline_plain=headline,
        outlook_plain=outlook,
        hard_stop_price=hard_stop,
        defensive_watch_low=defensive_low,
        defensive_watch_high=defensive_high,
        heavy_volume_mark_lakh=heavy_vol_mark,
        weak_bounce_max_lakh=weak_bounce_max,
        target1_zone=(t1_low, t1_high),
        target2_zone=(t2_low, t2_high),
        exit_ladder=ladder,
        blended_pnl_now_pct=pnl_now,
        blended_pnl_at_stop_pct=pnl_stop,
        blended_pnl_at_targets_pct=pnl_targets,
        vol_break_line=vol_break_line,
        plan_revision_note=plan_note,
        diagnostics=tuple(diagnostics),
    )
