"""High-level analysis orchestrator wiring MemoryStore, adapters, pure core engines, and atomic trade plans."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .adapters.ecosoft_local import (
    extract_shareholding_points,
    load_ecosoft_company,
    load_history_corpus,
    load_peer_metadata_map,
)
from .adapters.ost_ecosoft import OSTClient
from .adapters.tradingview import fetch_history_via_dse_cli, fetch_market_snapshot
from .contracts import (
    AnalysisBundle,
    Diagnostic,
    DiagnosticSeverity,
    MarketRegime,
    OHLCVBar,
    SnapshotQuote,
    SourceInfo,
    VerdictCode,
    is_forensic_verified,
)
from .core.backtest import classify_regime, run_regime_backtest
from .core.decision import build_trade_decision
from .core.indicators import compute_indicators
from .core.intraday import analyze_intraday_tape
from .core.peers import audit_shareholding_trajectory, classify_sub_sector, compute_peer_benchmark
from .core.regulatory import compute_regulatory_profile
from .core.structure import compute_structure
from .storage.memory import (
    DSE_CLOSE_MINUTE,
    FEED_FINALITY_MARGIN_MINUTES,
    MemoryStore,
    as_bst,
    StalePlanVersionError,
    is_dse_market_open,
    normalize_ticker,
)


BST = timezone(timedelta(hours=6))

# Cached snapshots with fewer symbols than this are treated as poisoned (empty/truncated provider reply).
MIN_SNAPSHOT_QUOTES_CACHE = 100


def _dict_to_quote(d: dict[str, Any]) -> SnapshotQuote:
    return SnapshotQuote(**d)


def _clean_text(val: str | None) -> str | None:
    if not val:
        return None
    cleaned = val.strip()
    if cleaned.upper() in ("UNKNOWN", "UNVERIFIED", "N/A", "-"):
        return None
    return cleaned


# Merge outcomes meaning "the incoming pull was NOT applied to the cache".
_MERGE_REFUSAL_CODES = frozenset(
    {
        "OHLCV_SPLIT_RESTATEMENT_NEEDS_FULL_REFRESH",
        "OHLCV_DISJOINT_NEEDS_FULL_REFRESH",
        "OHLCV_SOURCE_CONFLICT",
        "OHLCV_SOURCE_DISJOINT",
    }
)


def _first_not_none(*vals: Any) -> Any:
    for v in vals:
        if v is not None:
            return v
    return None


def _quote_matches_bar(q: SnapshotQuote, b: OHLCVBar) -> bool:
    """True when a snapshot quote is (within cross-provider rounding) just a restatement of the given daily bar.

    Used when no provider says which session a quote carries (TradingView): a quote that still equals the previous
    session's bar (no trade yet today / holiday) must not be mistaken for today's live bar."""
    return (
        q.volume > 0
        and abs(b.volume - q.volume) <= 0.05 * q.volume
        and q.close > 0
        and abs(b.close - q.close) <= 0.005 * q.close
    )


def _expected_latest_dse_trading_date(ts: datetime) -> str:
    """Return the most recent completed or active DSE trading date (Sun–Thu) expected at `ts`."""
    d = ts.date()
    hm = ts.hour * 60 + ts.minute
    if d.weekday() in (4, 5) or hm < 10 * 60:
        d -= timedelta(days=1)
        while d.weekday() in (4, 5):
            d -= timedelta(days=1)
    return d.isoformat()


def analyze_ticker(
    ticker: str,
    store: MemoryStore,
    *,
    force_refresh: bool = False,
    include_intraday: bool = True,
    include_backtest: bool = True,
    official_turnover_bdt: float | None = None,
    official_volume: float | None = None,
    trade_count: int | None = None,
    block_market_note: str | None = None,
    persist_plan: bool = False,
    read_only: bool = False,
    now_bst: datetime | None = None,
    snapshot_fetcher: Callable[[], tuple[list[SnapshotQuote], dict[str, dict[str, Any]], SourceInfo]] = fetch_market_snapshot,
    history_fetcher: Callable[[str, str, int], tuple[list[OHLCVBar], SourceInfo | None, Diagnostic | None]] = fetch_history_via_dse_cli,
    quant_data_dir: Path | None = None,
    peer_metadata: dict[str, dict[str, Any]] | None = None,
    ost_client: OSTClient | None = None,
    source_mode: str = "auto",
) -> AnalysisBundle:
    """Run the full deterministic analysis pipeline for any DSE ticker."""
    sym = normalize_ticker(ticker)
    if source_mode not in ("auto", "ost", "tradingview"):
        raise ValueError(f"source_mode must be auto|ost|tradingview; got {source_mode!r}")
    if source_mode == "tradingview":
        ost_client = None  # forced delayed TradingView: never touch OST, never serve a cached zero-delay OST snapshot
    ts = as_bst(now_bst or datetime.now(BST))
    sources: list[SourceInfo] = []
    diagnostics: list[Diagnostic] = []

    def _cache_delayed_snapshot(
        quotes: list[SnapshotQuote], idx: dict[str, dict[str, Any]], src: SourceInfo, delay: int
    ) -> None:
        """Persist a delayed (TradingView) snapshot only when it is complete; a truncated reply must not clobber a good cache."""
        if len(quotes) < MIN_SNAPSHOT_QUOTES_CACHE:
            diagnostics.append(
                Diagnostic(
                    code="SNAPSHOT_TRUNCATED_NOT_CACHED",
                    severity=DiagnosticSeverity.WARNING,
                    message=f"Market snapshot has only {len(quotes)} symbols (< {MIN_SNAPSHOT_QUOTES_CACHE}); used for this run but NOT cached.",
                )
            )
        elif not read_only:
            store.save_market_snapshot(quotes, idx, src.as_of, now_bst=ts, source_name=src.source, delayed_minutes=delay)

    # 1. Market-wide snapshot (TTL & session-boundary cached; prefers OST zero-delay DWS when `ost_client` is provided)
    cached_snap, snap_fresh = store.load_market_snapshot(now_bst=ts)
    ost_ticker_meta: dict[str, dict[str, Any]] = {}
    ost_market_open: bool | None = None
    snap_delay_minutes = 10
    # (A snapshot cached before the open can never be reused after it: the cache is keyed by market phase.)
    cache_usable = bool(
        cached_snap is not None
        and snap_fresh
        and not force_refresh
        and len(cached_snap.get("quotes") or []) >= MIN_SNAPSHOT_QUOTES_CACHE
        and not (ost_client is not None and cached_snap.get("delayed_minutes", 10) != 0)
        and not (source_mode == "tradingview" and cached_snap.get("delayed_minutes", 10) == 0)
    )
    if cache_usable and cached_snap is not None:
        all_quotes = [_dict_to_quote(x) for x in cached_snap["quotes"]]
        indices = cached_snap.get("indices", {})
        ost_ticker_meta = dict(cached_snap.get("ticker_meta") or {})
        raw_mo = cached_snap.get("market_open")
        ost_market_open = raw_mo if isinstance(raw_mo, bool) else None
        cached_delay = cached_snap.get("delayed_minutes")
        snap_delay_minutes = int(cached_delay) if isinstance(cached_delay, int) else 10
        sources.append(
            SourceInfo(
                source=f"Memory Market Snapshot Cache ({cached_snap.get('source_name') or 'TradingView'})",
                as_of=str(cached_snap.get("as_of") or cached_snap.get("cached_at")),
                scope="whole_market_snapshot",
                delayed_minutes=snap_delay_minutes,
                cache_hit=True,
            )
        )
    elif ost_client is not None:
        try:
            ost_snap = ost_client.fetch_market_snapshot()
            all_quotes = ost_snap.quotes
            indices = ost_snap.indices
            ost_ticker_meta = ost_snap.ticker_meta
            ost_market_open = ost_snap.market_open
            snap_src = ost_snap.source
            snap_delay_minutes = 0
            if not read_only:
                store.save_market_snapshot(
                    all_quotes,
                    indices,
                    snap_src.as_of,
                    now_bst=ts,
                    source_name=snap_src.source,
                    delayed_minutes=0,
                    ticker_meta=ost_ticker_meta,
                    market_open=ost_market_open,
                )
            sources.append(snap_src)
        except Exception as exc:
            if source_mode == "ost":
                raise RuntimeError(f"--source ost: OST zero-delay snapshot failed ({exc}); no TradingView fallback.") from exc
            diagnostics.append(
                Diagnostic(
                    code="OST_SNAPSHOT_FALLBACK",
                    severity=DiagnosticSeverity.WARNING,
                    message=f"OST zero-delay snapshot failed ({exc}); fell back to delayed TradingView scanner.",
                )
            )
            all_quotes, indices, snap_src = snapshot_fetcher()
            snap_delay_minutes = snap_src.delayed_minutes if snap_src.delayed_minutes is not None else 10
            _cache_delayed_snapshot(all_quotes, indices, snap_src, snap_delay_minutes)
            sources.append(snap_src)
    else:
        all_quotes, indices, snap_src = snapshot_fetcher()
        snap_delay_minutes = snap_src.delayed_minutes if snap_src.delayed_minutes is not None else 10
        _cache_delayed_snapshot(all_quotes, indices, snap_src, snap_delay_minutes)
        sources.append(snap_src)

    target_quote = next((q for q in all_quotes if q.ticker == sym), None)
    if target_quote is None:
        raise KeyError(f"Ticker {sym!r} not found in DSE market snapshot ({len(all_quotes)} symbols).")

    ost_sym_meta = ost_ticker_meta.get(sym) or {}
    if ost_sym_meta.get("in_spot_market"):
        diagnostics.append(
            Diagnostic(
                code="DSE_SPOT_MARKET_ACTIVE",
                severity=DiagnosticSeverity.WARNING,
                message=f"{sym} is currently trading in the DSE Spot Market (cash-only settlement, no margin/netting).",
            )
        )
    floor_px = ost_sym_meta.get("floor_price")
    if isinstance(floor_px, (int, float)) and floor_px > 0 and target_quote.close <= floor_px * 1.005:
        diagnostics.append(
            Diagnostic(
                code="DSE_FLOOR_PRICE_ACTIVE",
                severity=DiagnosticSeverity.WARNING,
                message=f"{sym} is pinned at/near its DSE floor price (৳{floor_px:.2f}); exit liquidity may be severely impaired.",
            )
        )

    # 2. Daily OHLCV history (incremental append; auto full re-sync; post-close finalization; OST fallback if dse-data missing)
    cached_bars = store.load_ohlcv_1d(sym)
    today_str = ts.strftime("%Y-%m-%d")
    wall_open = is_dse_market_open(ts)
    if ost_market_open is False and wall_open:
        live_open = False
        diagnostics.append(
            Diagnostic(
                code="DSE_MARKET_CLOSED_HOLIDAY",
                severity=DiagnosticSeverity.INFO,
                message="OST MarketStatus reports DSE is closed during regular hours (public holiday/halt); treating session as closed.",
            )
        )
    else:
        live_open = wall_open
    # A delayed daily feed (TradingView ~10-15 min) still serves the unfinished closing-rush bar for a while after
    # 14:20, so the session counts as "in progress" for bar-finality purposes until DSE_CLOSE + margin.
    hm_now = ts.hour * 60 + ts.minute
    # OST says which session its quote carries; a quote still carrying an earlier session means the ticker has not
    # traded today (zero-trade morning, or a public holiday), so there is no in-progress bar to wait for.
    quote_session = ost_sym_meta.get("session_date")
    quote_session_is_today = not quote_session or str(quote_session) >= today_str
    # (OST reports MarketStatus=False throughout this window, so it must not gate it.)
    closing_window = (
        not live_open
        and quote_session_is_today
        and ts.weekday() not in (4, 5)
        and DSE_CLOSE_MINUTE <= hm_now < DSE_CLOSE_MINUTE + FEED_FINALITY_MARGIN_MINUTES
    )
    session_in_progress = live_open or closing_window
    live_today_iso = today_str if (live_open or closing_window) else None
    # Bars written mid-session are tracked on disk (ohlcv_1d.provisional) until a later pull supplies the final bar.
    provisional_dates = store.load_provisional_dates(sym)
    needs_postclose_finalize = bool(
        not live_open
        and cached_bars
        and cached_bars[-1].date == today_str
        and (
            today_str in provisional_dates
            or target_quote.volume > cached_bars[-1].volume * 1.01
            or (target_quote.close > 0 and abs(cached_bars[-1].close - target_quote.close) / target_quote.close > 0.005)
        )
    )
    # The cache is stale when it lacks the latest completed session. When OST says which session its quote carries,
    # that is authoritative (on a public holiday nothing newer exists); otherwise use the Sun-Thu calendar.
    expected_latest_date = _expected_latest_dse_trading_date(ts)
    if quote_session and str(quote_session) < expected_latest_date:
        # The quote's own session is older than the calendar guess: a public holiday (any phase / following weekend /
        # next pre-open) or a ticker with no trade yet. Nothing newer than the quoted session exists to be missing.
        expected_latest_date = str(quote_session)
    elif ost_market_open is False and wall_open and not quote_session:
        # Confirmed public holiday/halt during regular hours with no session hint: today produces no session.
        expected_latest_date = _expected_latest_dse_trading_date(ts.replace(hour=0, minute=0) - timedelta(minutes=1))
    cache_current_vs_ost = bool(
        quote_session and cached_bars and cached_bars[-1].date >= str(quote_session) and not provisional_dates
    )
    needs_full_history = force_refresh or len(cached_bars) < 250
    needs_incremental_bar = (
        not cached_bars
        or bool(provisional_dates)
        or (cached_bars[-1].date < expected_latest_date and not cache_current_vs_ost)
        or live_open
        or closing_window
        or needs_postclose_finalize
    )

    def _fetch_daily_with_ost_fallback(count: int) -> tuple[list[OHLCVBar], SourceInfo | None, Diagnostic | None]:
        inc, src, diag = history_fetcher(sym, "1D", count)
        if inc or ost_client is None:
            return inc, src, diag
        ost_inc, ost_src, ost_diag = ost_client.fetch_history(sym, "1D", count)
        if ost_inc:
            extra = f" {ost_diag.message}" if ost_diag else ""
            return ost_inc, ost_src, Diagnostic(
                code="OHLCV_SOURCE_OST_FALLBACK",
                severity=DiagnosticSeverity.INFO,
                message=(
                    f"{sym} daily bars came from EcoSoftBD OST (dse-data unavailable); split-adjustment conventions may "
                    f"differ from dse-data, so a later source switch can trigger restatement recovery.{extra}"
                ),
            )
        return [], None, ost_diag or diag

    history_reconciled_ok = True
    source_refused = False
    sources_before_history = len(sources)
    if needs_full_history or needs_incremental_bar:  # read-only runs reconcile identically, in memory only
        pull_bars = max(1500, len(cached_bars) + 60) if needs_full_history else 60
        incoming, h_src, h_diag = _fetch_daily_with_ost_fallback(pull_bars)
        if h_diag:
            diagnostics.append(h_diag)
        if incoming:
            bar_source = "ost" if (h_src is not None and h_src.source.startswith("EcoSoftBD OST")) else "dse-data"
            provisional_from = today_str if (session_in_progress or needs_postclose_finalize) else None
            bars, merge_diags = store.merge_ohlcv_1d(
                sym,
                incoming,
                live_today_iso=live_today_iso,
                bar_source=bar_source,
                provisional_from=provisional_from,
                persist=not read_only,
            )
            diagnostics.extend(merge_diags)
            if any(d.code in ("OHLCV_SOURCE_CONFLICT", "OHLCV_SOURCE_DISJOINT") for d in merge_diags):
                # Fallback bars were refused: the cache is unverified against today's (possibly restated) prices.
                source_refused = True
                history_reconciled_ok = False
                diagnostics.append(
                    Diagnostic(
                        code="OHLCV_SOURCE_UNRECONCILED",
                        severity=DiagnosticSeverity.CRITICAL,
                        message=f"Daily history for {sym} could not be reconciled with the fallback source; actionable BUY/auto-commits blocked until the primary source is available.",
                    )
                )
            needs_recovery = any(
                d.code in ("OHLCV_SPLIT_RESTATEMENT_NEEDS_FULL_REFRESH", "OHLCV_DISJOINT_NEEDS_FULL_REFRESH")
                for d in merge_diags
            )
            if needs_recovery:
                if pull_bars < 1500:
                    full_in, full_src, full_diag = _fetch_daily_with_ost_fallback(max(1500, len(cached_bars) + 60))
                    if full_diag:
                        diagnostics.append(full_diag)
                    if full_in:
                        full_bar_source = (
                            "ost" if (full_src is not None and full_src.source.startswith("EcoSoftBD OST")) else "dse-data"
                        )
                        bars, full_merge_diags = store.merge_ohlcv_1d(
                            sym,
                            full_in,
                            replace_on_restatement=True,
                            live_today_iso=live_today_iso,
                            bar_source=full_bar_source,
                            provisional_from=provisional_from,
                            persist=not read_only,
                        )
                        diagnostics.extend(full_merge_diags)
                        if any(d.code in ("OHLCV_SOURCE_CONFLICT", "OHLCV_SOURCE_DISJOINT") for d in full_merge_diags):
                            source_refused = True
                            diagnostics.append(
                                Diagnostic(
                                    code="OHLCV_SOURCE_UNRECONCILED",
                                    severity=DiagnosticSeverity.CRITICAL,
                                    message=f"Daily history for {sym} could not be reconciled with the fallback source; actionable BUY/auto-commits blocked until the primary source is available.",
                                )
                            )
                        # A clean gap-fill / append is fine, but a pull that must repair a PROVEN split restatement is
                        # only accepted when it actually replaced the series (never a lower-ranked append).
                        split_proven = any(d.code == "OHLCV_SPLIT_RESTATEMENT_NEEDS_FULL_REFRESH" for d in merge_diags)
                        recovery_accepted = not any(d.code in _MERGE_REFUSAL_CODES for d in full_merge_diags) and (
                            not split_proven or any(d.code == "OHLCV_SPLIT_RESTATEMENT_REPLACED" for d in full_merge_diags)
                        )
                        if recovery_accepted and not source_refused and full_src:
                            sources.append(full_src)  # only a pull that was actually accepted is credited
                        if not recovery_accepted:
                            history_reconciled_ok = False
                            diagnostics.append(
                                Diagnostic(
                                    code="OHLCV_RESTATEMENT_RECOVERY_FAILED",
                                    severity=DiagnosticSeverity.CRITICAL,
                                    message=f"Automatic 1,500-bar restatement recovery for {sym} did not produce a valid full replacement; action blocked until refreshed.",
                                )
                            )
                    else:
                        history_reconciled_ok = False
                        diagnostics.append(
                            Diagnostic(
                                code="OHLCV_RESTATEMENT_RECOVERY_FAILED",
                                severity=DiagnosticSeverity.CRITICAL,
                                message=f"Automatic 1,500-bar restatement recovery failed for {sym}; action blocked until refreshed.",
                            )
                        )
                else:
                    # Even a forced 1,500-bar pull was rejected as incomplete/regressing -> flag critical failure (B08)
                    history_reconciled_ok = False
                    diagnostics.append(
                        Diagnostic(
                            code="OHLCV_RESTATEMENT_RECOVERY_FAILED",
                            severity=DiagnosticSeverity.CRITICAL,
                            message=f"Full 1,500-bar restatement refresh for {sym} failed coverage/date checks; action blocked until reconciled.",
                        )
                    )
            elif h_src and not source_refused:
                sources.append(h_src)
        else:
            bars = cached_bars
            # Empty daily refresh when refresh was needed means history could NOT be reconciled (B4-04!)
            history_reconciled_ok = False
            diagnostics.append(
                Diagnostic(
                    code="OHLCV_REFRESH_FAILED",
                    severity=DiagnosticSeverity.CRITICAL,
                    message=f"Daily OHLCV refresh for {sym} returned no bars; cached history may be stale and actionable BUY/auto-commits are blocked.",
                )
            )
    else:
        bars = cached_bars
        if not bars:
            incoming, h_src, h_diag = _fetch_daily_with_ost_fallback(1500)
            if h_diag:
                diagnostics.append(h_diag)
            if h_src:
                sources.append(h_src)
            bars = incoming
            if not bars:
                history_reconciled_ok = False
        else:
            sources.append(
                SourceInfo(
                    source="Memory Daily OHLCV Cache",
                    as_of=cached_bars[-1].date,
                    scope=f"ohlcv_1D_{len(cached_bars)}bars",
                    cache_hit=True,
                )
            )

    if cached_bars and not any(s.scope.startswith("ohlcv_1D") for s in sources[sources_before_history:]):
        # No pull was accepted this run (refused / failed / rejected recovery): the series in use IS the cache.
        sources.append(
            SourceInfo(
                source="Memory Daily OHLCV Cache",
                as_of=cached_bars[-1].date,
                scope=f"ohlcv_1D_{len(cached_bars)}bars",
                cache_hit=True,
            )
        )

    # Stale terminal-date / close-mismatch safety gate (handles 5–9d DSE Eid closures when quote matches close — MINOR-R5-3!)
    if bars:
        last_d = date.fromisoformat(bars[-1].date)
        exp_d = date.fromisoformat(expected_latest_date)
        cal_lag = (exp_d - last_d).days
        close_diverged = target_quote.close > 0 and abs(bars[-1].close - target_quote.close) / target_quote.close > 0.015
        if cal_lag > 12 or (cal_lag > 4 and close_diverged) or (not session_in_progress and bars[-1].date < expected_latest_date and close_diverged):
            history_reconciled_ok = False
            diagnostics.append(
                Diagnostic(
                    code="OHLCV_HISTORY_STALE",
                    severity=DiagnosticSeverity.CRITICAL,
                    message=(
                        f"Cached daily history for {sym} ends {bars[-1].date} (close ৳{bars[-1].close:.2f}) vs "
                        f"expected session {expected_latest_date} (live quote ৳{target_quote.close:.2f}); blocking unsafe BUY/auto-commits."
                    ),
                )
            )

    # Reflect live quote onto today's bar ONLY during active session (or matching today's date)
    # A quote that still carries an earlier session (e.g. no trade yet today) is not today's bar.
    quote_is_today = (
        quote_session_is_today
        if quote_session
        else not (bool(bars) and bars[-1].date < today_str and _quote_matches_bar(target_quote, bars[-1]))
    )
    live_quote = live_open and quote_is_today  # in-progress session whose quote really is today's
    would_splice = bool(
        bars
        and target_quote.volume > 0
        and quote_is_today
        and (
            bars[-1].date == today_str
            or (
                session_in_progress
                and bars[-1].date < today_str
                and (target_quote.volume != bars[-1].volume or target_quote.close != bars[-1].close)
            )
        )
    )
    if would_splice and not history_reconciled_ok:
        # Never graft today's quote onto history that failed reconciliation (e.g. a post-split price on pre-split bars
        # would fabricate a crash for every downstream indicator, regime and backtest).
        diagnostics.append(
            Diagnostic(
                code="OHLCV_LIVE_BAR_NOT_SPLICED",
                severity=DiagnosticSeverity.WARNING,
                message=f"Today's quote for {sym} was not merged into the daily series because cached history is unreconciled.",
            )
        )
    elif would_splice:
        live_bar = OHLCVBar(
            date=today_str,
            open=target_quote.open,
            high=max(target_quote.open, target_quote.high, target_quote.close),
            low=min(target_quote.open, target_quote.low, target_quote.close),
            close=target_quote.close,
            volume=target_quote.volume,
        )
        if bars[-1].date == today_str:
            bars = bars[:-1] + [live_bar]
        elif session_in_progress and bars[-1].date < today_str and (
            target_quote.volume != bars[-1].volume or target_quote.close != bars[-1].close
        ):
            bars = bars + [live_bar]

    # Fill 10-day average volume from finalized daily bars when snapshot provider omits it (e.g. OST StockData)
    if target_quote.avg_volume_10d is None and len(bars) >= 10:
        # Always the 10 sessions BEFORE the session being measured (today's bar, or -- on weekends/holidays/pre-open --
        # the last session whose volume/close the quote still carries), so relative volume never includes itself.
        last_bar = bars[-1]
        measured_is_last = last_bar.date >= today_str or (
            ost_sym_meta.get("session_date") == last_bar.date
        ) or _quote_matches_bar(target_quote, last_bar)
        vol_win = (bars[:-1] if measured_is_last else bars)[-10:]
        avg10 = round(sum(b.volume for b in vol_win) / len(vol_win), 2) if len(vol_win) == 10 else 0.0
        if avg10 > 0:
            rel10 = round(target_quote.volume / avg10, 2) if target_quote.volume > 0 else None
            target_quote = replace(target_quote, avg_volume_10d=avg10, relative_volume_10d=rel10)

    # 3. Durable forensic ledger & multi-year shareholding (memory-first; live OST CompanyData or local EcoSoft cache)
    forensic = store.load_forensic(sym)
    sh_points = store.load_shareholding(sym)
    eco_raw: dict[str, Any] | None = None
    eco_src: SourceInfo | None = None
    if ost_client is not None:
        try:
            eco_raw, eco_src = ost_client.fetch_company_data(sym)
        except Exception as exc:
            diagnostics.append(
                Diagnostic(
                    code="OST_COMPANY_DATA_FALLBACK",
                    severity=DiagnosticSeverity.WARNING if source_mode == "ost" else DiagnosticSeverity.INFO,
                    message=f"OST live CompanyData for {sym} failed ({exc}); falling back to local cache if present.",
                )
            )
    if eco_raw is None:
        eco_raw, eco_src = load_ecosoft_company(sym, data_dir=quant_data_dir)
    if eco_raw and eco_src:
        sources.append(eco_src)
        eco_sh = extract_shareholding_points(eco_raw)
        if eco_sh and (len(sh_points) < 12 or eco_sh[-1].date > (sh_points[-1].date if sh_points else "")):
            if read_only:
                by_m = {p.date[:7]: p for p in sh_points}
                for p in eco_sh:
                    if p.date[:7] not in by_m or p.date >= by_m[p.date[:7]].date:
                        by_m[p.date[:7]] = p
                sh_points = sorted(by_m.values(), key=lambda x: x.date)
            else:
                sh_points = store.merge_shareholding(sym, eco_sh)

    resolved_name = _first_not_none(
        _clean_text(eco_raw.get("CompanyName")) if eco_raw else None,
        _clean_text(forensic.company_name) if (forensic and forensic.company_name.upper() != sym) else None,
    )
    if target_quote.name.upper() == sym and resolved_name:
        target_quote = replace(target_quote, name=resolved_name)

    if forensic is None:
        diagnostics.append(
            Diagnostic(
                code="FORENSIC_LEDGER_MISSING",
                severity=DiagnosticSeverity.WARNING,
                message=(
                    f"No durable quarterly forensic ledger cached for {sym}. "
                    "Fundamental quality (underwriting/NPL/cash-flow quality/revaluation) is unverified."
                ),
                remediation=f"Inspect LankaBD quarterly PDF for {sym} and run `dse-trade enrich {sym}` to persist it in memory.",
            )
        )
    elif not is_forensic_verified(forensic):
        diagnostics.append(
            Diagnostic(
                code="FORENSIC_LEDGER_UNVERIFIED",
                severity=DiagnosticSeverity.WARNING,
                message=(
                    f"Forensic ledger for {sym} is an unverified stub (period={forensic.latest_filing_period!r}, "
                    f"verdict={forensic.fundamental_verdict!r}). Fresh entry remains blocked until verified."
                ),
                remediation=f"Run `dse-trade enrich {sym} --period <YYYY-QN> --verdict <LABEL> --source <PDF>` after reading filings.",
            )
        )

    sh_summary, sh_diags = audit_shareholding_trajectory(sh_points)
    diagnostics.extend(sh_diags)

    # 4. Pure core analysis: indicators (+ automated 51-bar warm-up distortion audit), structure, regulatory, peers
    indicators = compute_indicators(bars)
    diagnostics.extend(indicators.diagnostics)

    warmup_comparison: dict[str, Any] | None = None
    if len(bars) >= 250:
        short_ind = compute_indicators(bars[-51:])
        warmup_comparison = {
            "short_window_bars": 51,
            "full_history_bars": len(bars),
            "rsi_51": short_ind.rsi_14,
            "rsi_full": indicators.rsi_14,
            "adx_51": short_ind.adx_14,
            "adx_full": indicators.adx_14,
            "adx_distortion": round((short_ind.adx_14 - indicators.adx_14), 2)
            if (short_ind.adx_14 is not None and indicators.adx_14 is not None)
            else None,
        }

    total_shares = _first_not_none(
        forensic.total_shares if forensic else None,
        int(eco_raw["TotalSecurities"]) if (eco_raw and eco_raw.get("TotalSecurities")) else None,
    )
    sponsor_pct = _first_not_none(
        sh_summary.get("sponsor_pct"),
        float(eco_raw["SharePercentageSponsorDirector"])
        if (eco_raw and eco_raw.get("SharePercentageSponsorDirector") is not None)
        else None,
    )
    govt_pct = _first_not_none(
        sh_summary.get("govt_pct"),
        float(eco_raw["SharePercentageGovt"]) if (eco_raw and eco_raw.get("SharePercentageGovt") is not None) else 0.0,
    )

    structure = compute_structure(bars, total_shares=total_shares, sponsor_pct=sponsor_pct, govt_pct=float(govt_pct or 0.0))
    diagnostics.extend(structure.diagnostics)

    raw_cat = _first_not_none(
        _clean_text(forensic.market_category) if forensic else None,
        _clean_text(eco_raw.get("MarketCategory")) if eco_raw else None,
        _clean_text(ost_sym_meta.get("category")),
    )
    audited_eps = _first_not_none(
        forensic.audited_eps if forensic else None,
        float(eco_raw["LastYearsEps"]) if (eco_raw and eco_raw.get("LastYearsEps") is not None) else None,
    )
    ttm_eps = _first_not_none(
        forensic.ttm_eps if forensic else None,
        target_quote.eps_ttm,
    )
    headline_nav = _first_not_none(
        forensic.headline_nav if forensic else None,
        float(eco_raw["NAV"]) if (eco_raw and eco_raw.get("NAV") is not None) else None,
    )
    if target_quote.pb_ratio is None and headline_nav is not None and headline_nav > 0:
        target_quote = replace(target_quote, pb_ratio=round(target_quote.close / headline_nav, 2))
    sector_str = _first_not_none(
        _clean_text(forensic.sector) if forensic else None,
        _clean_text(eco_raw.get("BusinessSegment")) if eco_raw else None,
        _clean_text(ost_sym_meta.get("segment")),
        _clean_text(target_quote.sector),
    )

    canonical_sub_sector = classify_sub_sector(target_quote, sector_str)
    target_sub_sector = _first_not_none(
        _clean_text(forensic.sub_sector) if forensic else None,
        canonical_sub_sector,
    )

    regulatory = compute_regulatory_profile(
        close=target_quote.close,
        raw_category=raw_cat,
        audited_eps=audited_eps,
        ttm_eps=ttm_eps,
        sector=sector_str,
        industry=target_quote.industry,
        sub_sector=target_sub_sector,
        pb_ratio=target_quote.pb_ratio,
        headline_nav=headline_nav,
        bank_npl_pct=forensic.bank_npl_pct if forensic else None,
        bank_provision_shortfall=forensic.bank_provision_shortfall if forensic else None,
        bank_provision_deferral=forensic.bank_provision_deferral if forensic else None,
        bank_crar_adequate=forensic.bank_crar_adequate if forensic else None,
        bank_paid_up_capital_cr=forensic.bank_paid_up_capital_cr if forensic else None,
        going_concern_qualified=forensic.going_concern_qualified if forensic else None,
        operations_suspended=forensic.operations_suspended if forensic else None,
        is_intraday_price=live_quote,
        as_of=ts.date(),
        dividend_year_end=date(ts.year, 12, 31),
    )
    diagnostics.extend(regulatory.diagnostics)

    peer_meta = dict(peer_metadata) if peer_metadata is not None else load_peer_metadata_map(data_dir=quant_data_dir)
    for m_sym, m_ost in ost_ticker_meta.items():
        merged_m = dict(peer_meta.get(m_sym) or {})
        if m_ost.get("segment"):
            merged_m["segment"] = m_ost["segment"]
        if m_ost.get("category"):
            merged_m["category"] = m_ost["category"]
        if m_ost.get("board"):
            merged_m["board"] = m_ost["board"]
        peer_meta[m_sym] = merged_m

    merged_sym_meta = dict(peer_meta.get(sym) or {})
    if sector_str:
        merged_sym_meta["segment"] = sector_str
    if raw_cat:
        merged_sym_meta["category"] = raw_cat
    if sh_summary.get("institute_pct") is not None:
        merged_sym_meta["inst_pct"] = sh_summary["institute_pct"]
    if headline_nav is not None:
        merged_sym_meta["nav"] = headline_nav
    if merged_sym_meta:
        peer_meta[sym] = merged_sym_meta

    # Enrich peer P/B from NAV metadata when snapshot provider (e.g. OST StockData) omits P/B
    enriched_quotes: list[SnapshotQuote] = []
    for q in all_quotes:
        if q.ticker == sym:
            enriched_quotes.append(target_quote)
        elif q.pb_ratio is None:
            q_nav = (peer_meta.get(q.ticker) or {}).get("nav")
            if isinstance(q_nav, (int, float)) and q_nav > 0:
                enriched_quotes.append(replace(q, pb_ratio=round(q.close / float(q_nav), 2)))
            else:
                enriched_quotes.append(q)
        else:
            enriched_quotes.append(q)
    all_quotes = enriched_quotes

    peers = compute_peer_benchmark(
        target_quote,
        all_quotes,
        meta_by_ticker=peer_meta,
        sub_sector_override=target_sub_sector,
    )
    diagnostics.extend(peers.diagnostics)

    # 5. Intraday microstructure (session-clock aware; auto-populates zero-delay OST turnover/volume/trades/L2 depth)
    eff_turnover_bdt = official_turnover_bdt
    eff_official_vol = official_volume
    eff_trade_count = trade_count
    eff_block_note = block_market_note
    eff_delay_minutes = snap_delay_minutes

    if ost_client is not None and eff_turnover_bdt is None and eff_official_vol is None:
        try:
            depth = ost_client.fetch_market_depth(sym)
            depth_in_range = (
                depth.vwap is not None
                and target_quote.low * 0.995 <= depth.vwap <= target_quote.high * 1.005
            )
            if depth.volume > 0 and depth.turnover_bdt > 0 and depth_in_range:
                eff_turnover_bdt = depth.turnover_bdt
                eff_official_vol = depth.volume
                if eff_trade_count is None and depth.trade_count > 0:
                    eff_trade_count = depth.trade_count
                eff_delay_minutes = 0
            if depth.is_block and eff_block_note is None:
                eff_block_note = "OST DWS reports active Block Market trading (IsBlock=true)."
            sources.append(
                SourceInfo(
                    source=f"EcoSoftBD OST MarketDepth ({depth.source_feed})",
                    as_of=depth.as_of,
                    scope="l2_depth_and_official_turnover",
                    delayed_minutes=0,
                    cache_hit=False,
                )
            )
        except Exception as exc:
            diagnostics.append(
                Diagnostic(
                    code="OST_DEPTH_UNAVAILABLE",
                    severity=DiagnosticSeverity.INFO,
                    message=f"OST MarketDepth for {sym} failed ({exc}); using StockData/intraday fallback.",
                )
            )
    if eff_turnover_bdt is None and eff_official_vol is None:
        meta_turn = ost_sym_meta.get("turnover_bdt")
        meta_vol = ost_sym_meta.get("volume")
        meta_trades = ost_sym_meta.get("trade")
        if isinstance(meta_turn, (int, float)) and meta_turn > 0 and isinstance(meta_vol, (int, float)) and meta_vol > 0:
            eff_turnover_bdt = float(meta_turn)
            eff_official_vol = float(meta_vol)
            if eff_trade_count is None and isinstance(meta_trades, int) and meta_trades > 0:
                eff_trade_count = meta_trades

    intraday = None
    if include_intraday:
        intra_bars: list[OHLCVBar] = []
        intra_src: SourceInfo | None = None
        intra_diag: Diagnostic | None = None
        if ost_client is not None:
            intra_bars, intra_src, intra_diag = ost_client.fetch_history(sym, "5m", 120)
            if not intra_bars:
                if intra_diag:
                    diagnostics.append(intra_diag)
                if source_mode == "ost":
                    diagnostics.append(
                        Diagnostic(
                            code="OST_5M_UNAVAILABLE_NO_FALLBACK",
                            severity=DiagnosticSeverity.WARNING,
                            message="--source ost: OST 5m bars unavailable; NOT falling back to delayed TradingView bars.",
                        )
                    )
                    intra_diag = None
                else:
                    intra_bars, intra_src, intra_diag = history_fetcher(sym, "5m", 120)
        else:
            intra_bars, intra_src, intra_diag = history_fetcher(sym, "5m", 120)
        if intra_diag:
            diagnostics.append(intra_diag)
        if intra_src:
            sources.append(intra_src)
        intraday = analyze_intraday_tape(
            target_quote,
            intra_bars,
            now_bst=ts,
            official_turnover_bdt=eff_turnover_bdt,
            official_volume=eff_official_vol,
            trade_count=eff_trade_count,
            block_market_note=eff_block_note,
            feed_delay_minutes=eff_delay_minutes,
            is_live_session=live_quote,
        )
        diagnostics.extend(intraday.diagnostics)

    # 6. Unified regime classification, persistent-plan decision, and atomic plan commitment
    regime = classify_regime(indicators, structure)
    position = store.load_position(sym)
    decision = build_trade_decision(
        quote=target_quote,
        ind=indicators,
        struct=structure,
        reg=regulatory,
        regime=regime,
        peers=peers,
        intraday=intraday,
        forensic=forensic,
        position=position,
        shareholding_diagnostics=sh_diags,
        peer_diagnostics=peers.diagnostics,
        now_bst=ts,
        history_reconciled_ok=history_reconciled_ok,
        is_live_session=live_quote,
    )
    diagnostics.extend(decision.diagnostics)

    if (
        persist_plan
        and not read_only
        and history_reconciled_ok
        and position is not None
        and decision.has_position
        and decision.verdict not in (VerdictCode.EXIT_100_REMAINING, VerdictCode.EXIT_FINAL_100_TARGET2)
        and decision.hard_stop_price < decision.target2_zone[0]
    ):
        needs_plan_init = (
            position.active_stop is None
            or position.active_vol_break_line is None
            or position.active_target1_low is None
            or position.active_target2_high is None
        )
        trailed_stop = position.active_stop is not None and decision.hard_stop_price > position.active_stop
        if needs_plan_init or trailed_stop:
            try:
                position, _ = store.commit_plan(
                    sym,
                    expected_version=position.plan_version,
                    active_stop=decision.hard_stop_price,
                    active_vol_break_line=decision.vol_break_line,
                    active_target1_low=decision.target1_zone[0],
                    active_target1_high=decision.target1_zone[1],
                    active_target2_low=decision.target2_zone[0],
                    active_target2_high=decision.target2_zone[1],
                    now_iso=ts.isoformat(),
                )
            except StalePlanVersionError as exc:
                diagnostics.append(
                    Diagnostic(
                        code="STALE_PLAN_COMMIT_CONFLICT",
                        severity=DiagnosticSeverity.WARNING,
                        message=f"{exc}. Reloaded latest committed plan and rebuilt authoritative decision.",
                    )
                )
                # Rebuild decision strictly from the reloaded authoritative position (B4-02!)
                position = store.load_position(sym)
                decision = build_trade_decision(
                    quote=target_quote,
                    ind=indicators,
                    struct=structure,
                    reg=regulatory,
                    regime=regime,
                    peers=peers,
                    intraday=intraday,
                    forensic=forensic,
                    position=position,
                    shareholding_diagnostics=sh_diags,
                    peer_diagnostics=peers.diagnostics,
                    now_bst=ts,
                    history_reconciled_ok=history_reconciled_ok,
                    is_live_session=live_quote,
                )
                diagnostics.extend(decision.diagnostics)
            except ValueError as exc:
                diagnostics.append(
                    Diagnostic(
                        code="PLAN_COMMIT_SKIPPED",
                        severity=DiagnosticSeverity.WARNING,
                        message=f"Skipped automatic plan persistence for {sym}: {exc}",
                    )
                )

    # 7. Empirical 5-year DSE backtest with ticker-specific levels (+ extreme parabolic sensitivity cohorts!)
    bt_all = None
    bt_sector = None
    bt_ext_all = None
    bt_ext_sector = None
    if include_backtest:
        corpus = load_history_corpus(data_dir=quant_data_dir)
        corpus[sym] = bars
        target_up_ratio = max(0.04, (decision.target1_zone[0] / target_quote.close) - 1.0)
        stop_dn_ratio = min(-0.025, (decision.hard_stop_price / target_quote.close) - 1.0)
        if len(corpus) >= 5:
            bt_all = run_regime_backtest(
                regime,
                corpus,
                "All DSE Corpus",
                target_ticker=sym,
                target_upside_pct=target_up_ratio,
                stop_drawdown_pct=stop_dn_ratio,
            )
            diagnostics.extend(bt_all.diagnostics)
            sub_tickers = {
                q.ticker
                for q in all_quotes
                if (q.ticker == sym)
                or (classify_sub_sector(q, (peer_meta.get(q.ticker) or {}).get("segment")) == target_sub_sector)
            }
            sub_corpus = {k: v for k, v in corpus.items() if k in sub_tickers}
            if sub_corpus:
                bt_sector = run_regime_backtest(
                    regime,
                    sub_corpus,
                    f"DSE {target_sub_sector}",
                    target_ticker=sym,
                    target_upside_pct=target_up_ratio,
                    stop_drawdown_pct=stop_dn_ratio,
                )
                diagnostics.extend(bt_sector.diagnostics)
            if regime == MarketRegime.PARABOLIC_RUN:
                bt_ext_all = run_regime_backtest(
                    regime,
                    corpus,
                    "All DSE Extreme (6d>=+30%, RSI>=82)",
                    target_upside_pct=target_up_ratio,
                    stop_drawdown_pct=stop_dn_ratio,
                    extreme_ret6_min_pct=30.0,
                    extreme_rsi_min=82.0,
                )
                diagnostics.extend(bt_ext_all.diagnostics)
                if sub_corpus:
                    bt_ext_sector = run_regime_backtest(
                        regime,
                        sub_corpus,
                        f"DSE {target_sub_sector} Extreme (6d>=+30%, RSI>=82)",
                        target_upside_pct=target_up_ratio,
                        stop_drawdown_pct=stop_dn_ratio,
                        extreme_ret6_min_pct=30.0,
                        extreme_rsi_min=82.0,
                    )
                    diagnostics.extend(bt_ext_sector.diagnostics)
        else:
            diagnostics.append(
                Diagnostic(
                    code="BACKTEST_CORPUS_UNAVAILABLE",
                    severity=DiagnosticSeverity.INFO,
                    message="Multi-ticker DSE history corpus not found locally; skipped cross-market backtest.",
                    remediation="Point DSE_QUANT_DATA_DIR to a directory containing `history/*.csv`.",
                )
            )

    dsex = indices.get("DSEX", {})
    return AnalysisBundle(
        ticker=sym,
        generated_at_bst=ts.strftime("%Y-%m-%d %H:%M BST"),
        quote=target_quote,
        dsex_close=float(dsex["close"]) if dsex.get("close") is not None else None,
        dsex_change_pct=float(dsex["change"]) if dsex.get("change") is not None else None,
        indicators=indicators,
        structure=structure,
        regulatory=regulatory,
        forensic=forensic,
        shareholding_history=tuple(sh_points),
        shareholding_summary=sh_summary,
        peers=peers,
        intraday=intraday,
        backtest_all=bt_all,
        backtest_sector=bt_sector,
        position=position,
        decision=decision,
        sources=tuple(sources),
        diagnostics=tuple(diagnostics),
        warmup_comparison=warmup_comparison,
        backtest_extreme_all=bt_ext_all,
        backtest_extreme_sector=bt_ext_sector,
    )
