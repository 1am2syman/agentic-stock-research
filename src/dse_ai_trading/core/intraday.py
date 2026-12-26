"""Intraday tape microstructure: VWAP, up/down/flat bar-volume balance, U-shaped DSE pace, & unified session clock."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..contracts import Diagnostic, DiagnosticSeverity, IntradayAnalysis, OHLCVBar, SnapshotQuote
from ..storage.memory import DSE_CLOSE_MINUTE, DSE_OPEN_MINUTE, as_bst, is_dse_market_open

BST = timezone(timedelta(hours=6))


def dse_time_phase(now_bst: datetime, *, is_live_session: bool | None = None) -> str:
    """Map Dhaka wall-clock time to DSE's unified trading lifecycle (Sun–Thu 10:00–14:20 BST).

    - During live market hours (`Sun–Thu 10:00–14:20 BST`), NEVER returns `CLOSE_1405` early even if
      5m intraday bars are missing or delayed (prevents false closing-stop liquidations at 11:00 AM!).
    - Outside live market hours (weekends, pre-10:00 AM, or post-14:20 BST), ALWAYS returns `CLOSE_1405`
      so identical static post-close data produces deterministic results regardless of run hour.
    """
    now_bst = as_bst(now_bst)
    live = is_dse_market_open(now_bst) if is_live_session is None else is_live_session
    if not live or now_bst.weekday() in (4, 5):
        return "CLOSE_1405"
    hm = now_bst.hour * 60 + now_bst.minute
    if hm < DSE_OPEN_MINUTE:
        return "CLOSE_1405"
    if hm < 10 * 60 + 15:
        return "PRE_OPEN"
    if hm < 12 * 60:
        return "OPEN_1015"
    if hm < 13 * 60 + 40:
        return "MIDDAY_1200"
    if hm < DSE_CLOSE_MINUTE:
        return "PRECLOSE_1340"
    return "CLOSE_1405"


def dse_u_shaped_cumulative_fraction(effective_elapsed_min: float) -> float:
    """Approximate cumulative fraction of daily DSE volume elapsed by minute `t` (0..260, 10:00–14:20 BST)."""
    t = max(10.0, min(260.0, effective_elapsed_min))
    if t <= 45.0:
        return 0.25 * (t / 45.0)
    if t <= 195.0:
        return 0.25 + 0.50 * ((t - 45.0) / 150.0)
    return 0.75 + 0.25 * ((t - 195.0) / 65.0)


def analyze_intraday_tape(
    quote: SnapshotQuote,
    intraday_bars: list[OHLCVBar],
    now_bst: datetime | None = None,
    official_turnover_bdt: float | None = None,
    official_volume: float | None = None,
    trade_count: int | None = None,
    block_market_note: str | None = None,
    feed_delay_minutes: int = 10,
    is_live_session: bool | None = None,
) -> IntradayAnalysis:
    """Reconstruct session VWAP, up/down/flat bar-volume balance, swing sequence, and U-shaped volume pace."""
    ts = as_bst(now_bst or datetime.now(BST))
    today_str = ts.strftime("%Y-%m-%d")
    hm_min = ts.hour * 60 + ts.minute
    diagnostics: list[Diagnostic] = []

    market_open_now = is_dse_market_open(ts) if is_live_session is None else is_live_session
    phase = dse_time_phase(ts, is_live_session=market_open_now)

    # Separate current-session bars from historical prior-session bars & reject stale same-day tape (>45m old — M4-13)
    same_day_bars = [b for b in intraday_bars if b.date.startswith(today_str)]
    if market_open_now:
        active_bars = same_day_bars
        session_date = today_str
        if active_bars:
            try:
                last_bar_dt = datetime.fromisoformat(active_bars[-1].date)
                if last_bar_dt.tzinfo is None:
                    last_bar_dt = last_bar_dt.replace(tzinfo=BST)
                stale_mins = (ts - last_bar_dt).total_seconds() / 60.0
                if stale_mins > 45.0:
                    diagnostics.append(
                        Diagnostic(
                            code="INTRADAY_TAPE_STALE_OR_MISSING",
                            severity=DiagnosticSeverity.WARNING,
                            message=(
                                f"Latest 5m intraday bar ({active_bars[-1].date}) is {stale_mins:.0f}m stale vs live clock "
                                f"{ts.strftime('%H:%M BST')}; ignoring stale tape for VWAP and falling back to live quote HLC/3."
                            ),
                        )
                    )
                    active_bars = []
            except ValueError:
                pass
        elif intraday_bars:
            diagnostics.append(
                Diagnostic(
                    code="INTRADAY_TAPE_STALE_OR_MISSING",
                    severity=DiagnosticSeverity.WARNING,
                    message=f"No 5m intraday bars received yet for active session {today_str}; using live quote & HLC/3 average price.",
                )
            )
    else:
        if same_day_bars:
            active_bars = same_day_bars
            session_date = today_str
        elif intraday_bars:
            latest_session = max(b.date[:10] for b in intraday_bars)
            active_bars = [b for b in intraday_bars if b.date.startswith(latest_session)]
            session_date = latest_session
        else:
            active_bars = []
            session_date = today_str

    # Validate official turnover/volume pair BEFORE using official_volume for EITHER VWAP or pace (M4-14!)
    vwap: float | None = None
    vwap_src = ""
    official_pair_valid = False
    if official_turnover_bdt and official_turnover_bdt > 0:
        if not (official_volume and official_volume > 0):
            diagnostics.append(
                Diagnostic(
                    code="INCONSISTENT_TURNOVER_VOLUME",
                    severity=DiagnosticSeverity.WARNING,
                    message=(
                        "Supplied --turnover-bdt without matching --official-volume; refused dividing official turnover "
                        "by delayed snapshot volume and fell back to intraday bars."
                    ),
                )
            )
        else:
            cand_vwap = round(official_turnover_bdt / official_volume, 2)
            lo_bound = quote.low * 0.995
            hi_bound = quote.high * 1.005
            if lo_bound <= cand_vwap <= hi_bound:
                vwap = cand_vwap
                vwap_src = "official_turnover/official_vol"
                official_pair_valid = True
            else:
                diagnostics.append(
                    Diagnostic(
                        code="INCONSISTENT_TURNOVER_VOLUME",
                        severity=DiagnosticSeverity.WARNING,
                        message=(
                            f"Supplied turnover (৳{official_turnover_bdt:,.0f}) / official volume ({official_volume:,.0f}) implies "
                            f"৳{cand_vwap:.2f}, outside session range ৳{quote.low:.2f}–৳{quote.high:.2f}; rejected official volume & fell back to snapshot/bars."
                        ),
                    )
                )

    eff_vol_shares = float(official_volume) if (official_pair_valid and official_volume) else quote.volume
    vol_lakh = round(eff_vol_shares / 1e5, 2)

    if market_open_now and hm_min < DSE_CLOSE_MINUTE:
        effective_elapsed = max(10.0, (hm_min - DSE_OPEN_MINUTE) - (0 if official_pair_valid else feed_delay_minutes))
        frac = dse_u_shaped_cumulative_fraction(effective_elapsed)
        proj_vol_lakh = round(vol_lakh / frac, 2)
    else:
        proj_vol_lakh = vol_lakh

    avg_trade_val: float | None = None
    if official_turnover_bdt and trade_count and trade_count > 0:
        avg_trade_val = round(official_turnover_bdt / trade_count, 0)
        if avg_trade_val < 50_000:
            diagnostics.append(
                Diagnostic(
                    code="RETAIL_DOMINATED_FLOW",
                    severity=DiagnosticSeverity.INFO,
                    message=f"Average trade ticket is ~৳{avg_trade_val:,.0f} ({trade_count} trades) — predominantly small retail flow.",
                )
            )

    if vwap is None:
        if active_bars:
            pv = sum(((b.high + b.low + b.close) / 3.0) * b.volume for b in active_bars)
            vv = sum(b.volume for b in active_bars)
            if vv > 0:
                vwap = round(pv / vv, 2)
                vwap_src = f"intraday_bars({len(active_bars)})"
        if vwap is None:
            vwap = round((quote.high + quote.low + quote.close) / 3.0, 2)
            vwap_src = "HLC/3_fallback"

    up_vol = 0.0
    dn_vol = 0.0
    flat_vol = 0.0
    if len(active_bars) >= 2:
        for i, bar in enumerate(active_bars):
            prev_c = active_bars[i - 1].close if i > 0 else bar.open
            if bar.close > prev_c:
                up_vol += bar.volume
            elif bar.close < prev_c:
                dn_vol += bar.volume
            else:
                flat_vol += bar.volume

        mid = len(active_bars) // 2
        h1 = max(b.high for b in active_bars[:mid])
        h2 = max(b.high for b in active_bars[mid:])
        l1 = min(b.low for b in active_bars[:mid])
        l2 = min(b.low for b in active_bars[mid:])
        if h2 < h1 and l2 < l1:
            pattern = "LOWER_HIGHS_AND_LOWER_LOWS"
        elif h2 > h1 and l2 >= l1:
            pattern = "HIGHER_HIGHS_AND_HIGHER_LOWS"
        elif h2 <= h1 and l2 >= l1:
            pattern = "TIGHTENING_CONSOLIDATION"
        else:
            pattern = "TWO_SIDED_CHOP"

        peak = max(active_bars, key=lambda b: b.high)
        trough = min(active_bars, key=lambda b: b.low)
        peak_hm = peak.date[11:16] if "T" in peak.date and len(peak.date) >= 16 else peak.date[-5:]
        trough_hm = trough.date[11:16] if "T" in trough.date and len(trough.date) >= 16 else trough.date[-5:]
        summary = (
            f"Open ৳{active_bars[0].open:.2f} -> Peak ৳{peak.high:.2f} ({peak_hm}) "
            f"/ Trough ৳{trough.low:.2f} ({trough_hm}) -> Last ৳{quote.close:.2f}"
        )
    else:
        if quote.close < quote.open and quote.close <= (quote.low + (quote.high - quote.low) * 0.25):
            pattern = "WEAK_CLOSE_NEAR_LOW"
        elif quote.close > quote.open and quote.close >= (quote.low + (quote.high - quote.low) * 0.75):
            pattern = "STRONG_CLOSE_NEAR_HIGH"
        else:
            pattern = "SNAPSHOT_ONLY"
        summary = f"Open ৳{quote.open:.2f} | High ৳{quote.high:.2f} | Low ৳{quote.low:.2f} | Last ৳{quote.close:.2f}"

    return IntradayAnalysis(
        session_date=session_date,
        as_of_bst=ts.strftime("%Y-%m-%d %H:%M BST"),
        time_phase=phase,
        bars_count=len(active_bars),
        open=round(quote.open, 2),
        high=round(quote.high, 2),
        low=round(quote.low, 2),
        last=round(quote.close, 2),
        vwap=vwap,
        vwap_source=vwap_src,
        price_vs_vwap=round(quote.close - vwap, 2),
        volume_lakh=vol_lakh,
        projected_full_day_lakh=proj_vol_lakh,
        up_vol_lakh=round(up_vol / 1e5, 2),
        down_vol_lakh=round(dn_vol / 1e5, 2),
        flat_vol_lakh=round(flat_vol / 1e5, 2),
        swing_pattern=pattern,
        swing_summary=summary,
        avg_trade_value_bdt=avg_trade_val,
        block_market_note=block_market_note,
        diagnostics=tuple(diagnostics),
    )
