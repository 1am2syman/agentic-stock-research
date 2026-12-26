"""Command-line interface (`dse-trade`) for analyzing DSE tickers, critiquing theses, and enriching memory."""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from dataclasses import asdict, replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from . import __version__, chart_runs, pattern_guide
from .adapters.ost_charts import VIEWS
from .adapters.ecosoft_local import load_ecosoft_company
from .adapters.lankabd import lankabd_urls
from .adapters.ost_ecosoft import OSTClient, OSTHolding, mask_bo_id, ost_credentials_available
from .contracts import ForensicLedger, ShareholdingPoint, SnapshotQuote, is_finite_number, validate_iso_date
from .core.indicators import compute_indicators
from .core.peers import classify_sub_sector
from .core.regulatory import compute_regulatory_profile
from .core.structure import compute_structure
from .orchestrator import analyze_ticker
from .renderers.alert import lint_plain_english_alert, render_plain_english_alert
from .renderers.dossier import render_institutional_dossier
from .storage.memory import MemoryStore, _period_rank, compute_period_end, normalize_ticker


def _default_memory_root() -> Path:
    if os.environ.get("DSE_MEMORY_DIR"):
        return Path(os.environ["DSE_MEMORY_DIR"]).expanduser()
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return base / "agentic-stock-research" / "memory"


def _parse_optional_bool(val: str | None) -> bool | None:
    if val is None:
        return None
    s = val.strip().lower()
    if s in ("true", "1", "yes"):
        return True
    if s in ("false", "0", "no"):
        return False
    raise argparse.ArgumentTypeError(f"Expected true/false; got {val!r}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dse-trade", description="Deterministic DSE trading-call engine & incremental ticker memory")
    p.add_argument("--memory-dir", type=Path, default=_default_memory_root(), help="Private ticker memory directory")
    sub = p.add_subparsers(dest="cmd", required=True)

    pa = sub.add_parser("analyze", help="Run full deterministic analysis for any DSE ticker")
    pa.add_argument("ticker", help="DSE trading code (e.g., EIL, GP, BRACBANK, KAY&QUE)")
    pa.add_argument("--mode", choices=["dossier", "alert", "json"], default="dossier")
    pa.add_argument(
        "--source",
        choices=["auto", "ost", "tradingview"],
        default="auto",
        help="Market data source: auto (prefer OST DWS zero-delay when configured, else TradingView), ost, or tradingview",
    )
    pa.add_argument("--refresh", action="store_true", help="Force bypass of TTL caches")
    pa.add_argument("--no-intraday", action="store_true", help="Skip 5m intraday tape fetch")
    pa.add_argument("--no-backtest", action="store_true", help="Skip 5-year regime backtest")
    pa.add_argument("--turnover-bdt", type=float, default=None, help="Official DSE turnover (BDT) matching --official-volume")
    pa.add_argument("--official-volume", type=float, default=None, help="Official DSE share volume matching --turnover-bdt")
    pa.add_argument("--trades", type=int, default=None, help="Official DSE trade count matching --turnover-bdt")
    pa.add_argument("--block-note", default=None, help="Live Block Market observation")
    pa.add_argument("--persist-plan", action="store_true", help="Persist newly created or monotonically trailed plan to position.json")
    pa.add_argument("--read-only", action="store_true", help="Run without writing snapshot/OHLCV/shareholding/plan updates to memory/")
    pa.add_argument("--save", action="store_true", help="Persist output artifact and append immutable run manifest to journal.jsonl")

    pc = sub.add_parser("critique", help="Deterministically audit a third-party trade thesis (short-window vs full-history & proposed stop/targets)")
    pc.add_argument("ticker", help="DSE trading code")
    pc.add_argument("--as-of", default=None, help="Historical cutoff date YYYY-MM-DD (default: latest cached bar)")
    pc.add_argument("--window", type=int, default=51, help="Short window bar count claimed by third party (default: 51, min 20)")
    pc.add_argument("--entry-price", type=float, default=None, help="User's average cost basis (BDT) for blended P&L / return-at-risk math")
    pc.add_argument("--reference-price", type=float, default=None, help="Live/intraday reference price when the stop was proposed (default: as-of close)")
    pc.add_argument("--sold-fraction", type=float, default=0.0, help="Fraction already sold (e.g. 0.50) for blended return-at-risk math")
    pc.add_argument("--realized-price", type=float, default=None, help="Realized sale price for sold fraction (default: reference price)")
    pc.add_argument("--proposed-stop", type=float, default=None, help="Third-party proposed stop-loss price")
    pc.add_argument("--alternative-stop", type=float, default=None, help="Direct alternative structural stop to compare against --proposed-stop (e.g. 39.50)")
    pc.add_argument("--claim-52w-high", type=float, default=None, help="Optional third-party claimed prior 52W breakout level (e.g. 41.00)")
    pc.add_argument("--proposed-targets", default=None, help="Comma-separated third-party target prices (e.g. 44.5,47.0)")
    pc.add_argument("--allow-short-history", action="store_true", help="Allow running critique when < 250 bars exist before --as-of")

    patterns = sub.add_parser("patterns", help="Search the offline pattern guide by ID, name or topic")
    patterns.add_argument("query", nargs="*", help="Omit for the index. Quote multiword pattern names")
    charts = sub.add_parser("charts", help="Capture raw and annotated EcoSoft OST chart evidence into ticker memory")
    charts.add_argument("ticker")
    charts.add_argument("--view", action="append", choices=VIEWS.keys(), help="Repeat to limit the default full matrix")
    review = sub.add_parser("chart-review", help="Record one visual review of a captured chart run")
    review.add_argument("ticker")
    review.add_argument("file", type=Path, help="Completed copy of review-template.json")

    pm = sub.add_parser("memory", help="Inspect cached memory status for a ticker or list all tracked tickers")
    pm.add_argument("ticker", nargs="?", help="Optional ticker symbol")

    pe = sub.add_parser("enrich", help="Update structured forensic metrics and/or append an incremental discovery")
    pe.add_argument("ticker", help="DSE trading code")
    pe.add_argument("--category", default=None, help="Discovery category (underwriting, npl, cashflow, governance, dividend, catalyst)")
    pe.add_argument("--finding", default=None, help="Self-contained factual finding (must pair with --category)")
    pe.add_argument("--source", required=True, help="Primary source (e.g. LankaBD Q3 2026 PDF p.3)")
    pe.add_argument("--period", default=None, help="Filing period (e.g. 2026-Q3); also updates latest_filing_period when structured fields are passed")
    pe.add_argument("--impact", choices=["bullish", "bearish", "neutral", "risk"], default="neutral")
    # Complete structured forensic fields (matches every field on ForensicLedger)
    pe.add_argument("--company-name", default=None)
    pe.add_argument("--sector", default=None)
    pe.add_argument("--sub-sector", default=None)
    pe.add_argument("--market-category", choices=["A", "B", "Z", "N", "G"], default=None)
    pe.add_argument("--filing-period", default=None, help="Explicitly set structured ledger latest_filing_period")
    pe.add_argument("--total-shares", type=int, default=None)
    pe.add_argument("--paid-up-capital-mn", type=float, default=None)
    pe.add_argument("--audited-eps", type=float, default=None)
    pe.add_argument("--audited-year", default=None)
    pe.add_argument("--ttm-eps", type=float, default=None)
    pe.add_argument("--annualized-eps", type=float, default=None)
    pe.add_argument("--headline-nav", type=float, default=None)
    pe.add_argument("--tangible-nav", type=float, default=None)
    pe.add_argument("--revaluation-surplus-mn", type=float, default=None)
    pe.add_argument("--roe", type=float, default=None, help="Annualized ROE (pct)")
    pe.add_argument("--tbill-hurdle", type=float, default=None, help="Risk-free T-bill hurdle (pct, default 11.5)")
    pe.add_argument("--nocfps", type=float, default=None)
    pe.add_argument("--nocfps-prior", type=float, default=None)
    pe.add_argument("--cash-dividend", type=float, default=None, help="Last cash dividend (pct)")
    pe.add_argument("--core-operating-note", default=None)
    pe.add_argument("--cash-flow-note", default=None)
    pe.add_argument("--balance-sheet-note", default=None)
    pe.add_argument("--governance-note", default=None)
    pe.add_argument("--bank-npl", type=float, default=None, help="Bank NPL (pct) vs Bangladesh Bank 10%% limit")
    pe.add_argument("--bank-provision-shortfall", type=_parse_optional_bool, default=None)
    pe.add_argument("--bank-provision-deferral", type=_parse_optional_bool, default=None)
    pe.add_argument("--bank-crar-adequate", type=_parse_optional_bool, default=None)
    pe.add_argument("--bank-paid-up-cr", type=float, default=None, help="Bank paid-up capital in BDT Crore (BB May 2026 2,000 Cr test)")
    pe.add_argument("--going-concern-qualified", type=_parse_optional_bool, default=None)
    pe.add_argument("--operations-suspended", type=_parse_optional_bool, default=None)
    pe.add_argument("--credit-rating", default=None)
    pe.add_argument("--published-date", default=None, help="Filing public release/signature date YYYY-MM-DD (prevents historical PIT leakage)")
    pe.add_argument("--fiscal-year-end-month", type=int, choices=range(1, 13), metavar="1..12", default=None, help="Issuer fiscal year-end month (e.g. 6 for June-30 Pharma/Eng/Power, 12 for Banks/Insurers, 3 for Marico)")
    pe.add_argument("--verdict", default=None, help="Fundamental verdict label (e.g. CLEAN_COMPOUNDER, WEAK_MOMENTUM_ONLY)")

    ps = sub.add_parser("shareholding", help="Append/merge a monthly shareholding disclosure point into ticker memory")
    ps.add_argument("ticker", help="DSE trading code")
    ps.add_argument("--date", required=True, help="Month-end date YYYY-MM-DD (e.g. 2026-11-30)")
    ps.add_argument("--sponsor", type=float, required=True)
    ps.add_argument("--govt", type=float, default=0.0)
    ps.add_argument("--inst", type=float, required=True)
    ps.add_argument("--foreign", type=float, default=0.0)
    ps.add_argument("--public", type=float, required=True)

    pp = sub.add_parser("position", help="Set or merge live holding, partial realized exits, and committed plan levels")
    pp.add_argument("ticker", help="DSE trading code")
    pp.add_argument("--avg-cost", type=float, default=None, help="Average purchase price (BDT; required on initial create)")
    pp.add_argument("--sold-fraction", type=float, default=None, help="Fraction already sold (0.0 to 1.0)")
    pp.add_argument("--realized-price", type=float, default=None, help="Required when --sold-fraction > 0")
    pp.add_argument("--shares", type=int, default=None, help="Original share count")
    pp.add_argument("--weight-pct", type=float, default=None, help="Portfolio weight (pct)")
    pp.add_argument("--active-stop", type=float, default=None, help="Explicitly set/amend committed closing stop (BDT)")
    pp.add_argument("--vol-break-line", type=float, default=None, help="Explicitly set/amend committed heavy-volume breakdown line (BDT)")
    pp.add_argument("--target1-low", type=float, default=None)
    pp.add_argument("--target1-high", type=float, default=None)
    pp.add_argument("--target2-low", type=float, default=None)
    pp.add_argument("--target2-high", type=float, default=None)
    pp.add_argument("--target1-executed", type=_parse_optional_bool, default=None)
    pp.add_argument("--notes", default=None)

    pj = sub.add_parser("journal", help="Read or append a trade journal entry for a ticker")
    pj.add_argument("ticker", help="DSE trading code")
    pj.add_argument("--note", default=None, help="Append a freeform trade/observation note")
    pj.add_argument("--limit", type=int, default=15)

    pl = sub.add_parser("lankabd", help="Print canonical LankaBD portal URLs for a ticker")
    pl.add_argument("ticker", help="DSE trading code")

    po = sub.add_parser("ost", help="Strictly read-only EcoSoftBD OST (DWS) queries: status, depth, news, portfolio")
    po_sub = po.add_subparsers(dest="ost_cmd", required=True)
    po_sub.add_parser("status", help="Check OST auth, live DSE MarketStatus, DSEX index, and BO accounts")
    po_depth = po_sub.add_parser("depth", help="Fetch live zero-delay L2 market depth, VWAP, and ticket stats")
    po_depth.add_argument("ticker", help="DSE trading code")
    po_news = po_sub.add_parser("news", help="Fetch latest official DSE PSI / exchange announcements")
    po_news.add_argument("ticker", nargs="?", default=None, help="Optional DSE trading code filter")
    po_news.add_argument("--limit", type=int, default=15, help="Max news items to return (default: 15)")
    po_port = po_sub.add_parser("portfolio", help="Fetch read-only BO portfolio holdings (optionally sync into memory)")
    po_port.add_argument("--bo-id", default=None, help="Optional BO account ID to display (default: ALL configured BO accounts, merged); not allowed with --sync")
    po_port.add_argument("--sync", action="store_true", help="Safely sync BO holdings into memory/tickers/<SYM>/position.json without clobbering plans or partial-sale history")

    return p


def _forensic_available_as_of(ledger: ForensicLedger, cutoff_iso: str) -> bool:
    """Return True ONLY when a filing was publicly available on or before `cutoff_iso` (MAJOR-R6-1, MAJOR-R6-2, MAJOR-R7-1).

    1. Enforces a physical lower-bound sanity check on `ledger.filing_published_date`:
       - When `fiscal_year_end_month` is set (`1..12`), `pub >= compute_period_end(period, fiscal_year_end_month)`.
       - When unset, `pub >= compute_period_end(period, 1)` (earliest physically possible end across all `1..12` FYs —
         accepts March-31, June-30, and Dec-31 issuers while strictly blocking prior-year comparative dates like `2025-12-31` on `2026-FY`).
    2. NEVER scans unscoped `ledger.sources`.
    3. When `filing_published_date` is absent or fails lower-bound sanity check, falls back to conservative
       period-end + lag (`+45d` Q1–Q3 / `+120d` FY).
    """
    yr, sub = _period_rank(ledger.latest_filing_period)
    if yr == 0:
        return False

    fy_m = ledger.fiscal_year_end_month if ledger.fiscal_year_end_month in range(1, 13) else None
    min_possible_end = compute_period_end(ledger.latest_filing_period, fy_m if fy_m is not None else 1)

    if ledger.filing_published_date:
        try:
            pub = validate_iso_date(ledger.filing_published_date, "filing_published_date")
            if min_possible_end is None or pub >= min_possible_end.isoformat():
                return pub <= cutoff_iso
        except ValueError:
            pass

    fallback_end = compute_period_end(ledger.latest_filing_period, fy_m if fy_m is not None else 12)
    if fallback_end is None:
        return False
    lag_days = 120 if sub == 4 else 45
    est_pub = (fallback_end + timedelta(days=lag_days)).isoformat()
    return est_pub <= cutoff_iso


def _run_critique(args: argparse.Namespace, store: MemoryStore) -> int:
    try:
        sym = normalize_ticker(args.ticker)
        as_of_iso = validate_iso_date(args.as_of, "--as-of") if args.as_of else None
    except ValueError as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 2

    all_bars = store.load_ohlcv_1d(sym)
    bars = [b for b in all_bars if b.date <= as_of_iso] if as_of_iso else list(all_bars)
    if not bars:
        sys.stderr.write(f"ERROR: no cached daily bars found for {sym} on/before {as_of_iso or 'latest'}.\n")
        return 2

    # Enforce Myopia Gate #1 (>= 250 bars) AFTER applying --as-of cutoff (MAJOR-R3-2)
    if len(bars) < 250 and not args.allow_short_history:
        sys.stderr.write(
            f"ERROR: only {len(bars)} daily bars exist for {sym} on/before {as_of_iso or bars[-1].date} "
            "(< 250 Myopia Gate #1). Pass --allow-short-history to inspect unconverged short history explicitly.\n"
        )
        return 2

    if args.window < 20 or args.window >= len(bars):
        sys.stderr.write(
            f"ERROR: --window must satisfy 20 <= window < {len(bars)} (got {args.window}).\n"
        )
        return 2

    for flag_name, val in (
        ("--entry-price", args.entry_price),
        ("--reference-price", args.reference_price),
        ("--realized-price", args.realized_price),
        ("--proposed-stop", args.proposed_stop),
        ("--alternative-stop", args.alternative_stop),
        ("--claim-52w-high", args.claim_52w_high),
    ):
        if val is not None and (not is_finite_number(val) or val <= 0):
            sys.stderr.write(f"ERROR: {flag_name} must be finite and positive; got {val!r}\n")
            return 2

    if args.sold_fraction is not None and (not is_finite_number(args.sold_fraction) or not (0.0 <= float(args.sold_fraction) <= 1.0)):
        sys.stderr.write(f"ERROR: --sold-fraction must be finite and in [0.0, 1.0]; got {args.sold_fraction!r}\n")
        return 2

    full_ind = compute_indicators(bars)
    short_bars = bars[-args.window :]
    short_ind = compute_indicators(short_bars)
    last_bar = bars[-1]
    effective_as_of = last_bar.date

    # Point-in-time leakage guard: checks ACTUAL publication availability date, not quarter-end (M4-17A!)
    sh_all = store.load_shareholding(sym)
    sh_pit = [p for p in sh_all if p.date <= effective_as_of]
    raw_forensic = store.load_forensic(sym)
    forensic_pit = (
        raw_forensic
        if (raw_forensic is not None and (as_of_iso is None or _forensic_available_as_of(raw_forensic, effective_as_of)))
        else None
    )
    historical_forensic_leak_blocked = bool(raw_forensic is not None and forensic_pit is None)

    struct = compute_structure(
        bars,
        total_shares=forensic_pit.total_shares if forensic_pit else None,
        sponsor_pct=sh_pit[-1].sponsor_pct if sh_pit else None,
        govt_pct=sh_pit[-1].govt_pct if sh_pit else 0.0,
    )

    ref_price = args.reference_price if args.reference_price is not None else last_bar.close
    adx_dist = (
        round((short_ind.adx_14 - full_ind.adx_14), 2)
        if (short_ind.adx_14 is not None and full_ind.adx_14 is not None)
        else None
    )
    report: dict[str, Any] = {
        "ticker": sym,
        "as_of_date": effective_as_of,
        "close": last_bar.close,
        "reference_price": ref_price,
        "short_window_bars": len(short_bars),
        "full_history_bars": len(bars),
        "full_myopia_passed": full_ind.myopia_passed,
        "historical_forensic_available": forensic_pit is not None,
        "historical_forensic_leak_blocked": historical_forensic_leak_blocked,
        "indicator_comparison": {
            "rsi_14": {"short": short_ind.rsi_14, "full": full_ind.rsi_14},
            "adx_14": {
                "short": short_ind.adx_14,
                "full": full_ind.adx_14,
                "distortion": adx_dist,
            },
            "atr_14": {"short": short_ind.atr_14, "full": full_ind.atr_14},
            "cci_20": {"short": short_ind.cci_20, "full": full_ind.cci_20},
            "mfi_14": {"short": short_ind.mfi_14, "full": full_ind.mfi_14},
            "bb_upper_20": {"short": short_ind.bb_upper_20, "full": full_ind.bb_upper_20},
        },
        "rolling_6d_momentum": {
            "ret_6d_pct": full_ind.ret_6d_pct,
            "vol_multiple_vs_prior_20d": full_ind.rally_vol_multiple_vs_20d,
            "six_session_float_churn_pct": struct.six_session_float_churn_pct,
        },
        "myopia_gate_2": {
            "rolling_52w_high": struct.rolling_52w_high,
            "rolling_52w_high_date": struct.rolling_52w_high_date,
            "pre_impulse_52w_high": struct.pre_impulse_52w_high,
            "pre_impulse_52w_high_date": struct.pre_impulse_52w_high_date,
            "fake_52w_breakout_detected": struct.fake_52w_breakout_detected,
            "claimed_52w_high_disputed": bool(
                args.claim_52w_high is not None
                and struct.pre_impulse_52w_high > 0
                and abs(args.claim_52w_high - struct.pre_impulse_52w_high) / struct.pre_impulse_52w_high > 0.03
            )
            if args.claim_52w_high is not None
            else None,
            "broken_floor_resistance": list(struct.broken_floor_resistance) if struct.broken_floor_resistance else None,
            "impulse_start_date": struct.impulse_start_date,
            "impulse_peak_date": struct.impulse_peak_date,
            "impulse_gain_pct": struct.impulse_gain_pct,
            "impulse_vol_multiple_vs_20d": struct.impulse_vol_multiple_vs_20d,
            "rally_float_churn_pct": struct.rally_float_churn_pct,
        },
    }

    stop_whipsaw_high = False
    if args.proposed_stop is not None:
        atr_val = full_ind.atr_14 if (full_ind.atr_14 is not None and full_ind.atr_14 > 0) else None
        if args.proposed_stop >= ref_price:
            stop_whipsaw_high = True
            stop_audit: dict[str, Any] = {
                "proposed_stop": args.proposed_stop,
                "reference_price": ref_price,
                "distance_pct_vs_ref": round((args.proposed_stop / ref_price - 1.0) * 100.0, 2),
                "distance_in_atr_vs_ref": round((ref_price - args.proposed_stop) / atr_val, 2) if atr_val else None,
                "whipsaw_risk": "INVALID_OR_ALREADY_BREACHED (>= reference price)",
            }
        else:
            dist_atr_ref = round((ref_price - args.proposed_stop) / atr_val, 2) if atr_val else None
            dist_atr_close = round((last_bar.close - args.proposed_stop) / atr_val, 2) if atr_val else None
            stop_whipsaw_high = bool(dist_atr_ref is not None and dist_atr_ref < 1.0)
            stop_audit = {
                "proposed_stop": args.proposed_stop,
                "reference_price": ref_price,
                "distance_pct_vs_ref": round((args.proposed_stop / ref_price - 1.0) * 100.0, 2),
                "distance_in_atr_vs_ref": dist_atr_ref,
                "distance_in_atr_vs_close": dist_atr_close,
                "whipsaw_risk": (
                    "UNAVAILABLE (zero ATR / floor-frozen history)"
                    if dist_atr_ref is None
                    else ("HIGH (<1.0x ATR — inside normal intraday noise)" if dist_atr_ref < 1.0 else "MODERATE/LOW")
                ),
            }
        if args.entry_price is not None:
            sold_f = float(args.sold_fraction or 0.0)
            real_px = args.realized_price if args.realized_price is not None else ref_price
            rem_f = 1.0 - sold_f
            struct_stop = round(
                min(full_ind.sma_5 or (ref_price - 1.5 * (atr_val or 0.0)), ref_price - 1.2 * (atr_val or 0.0)),
                2,
            )
            eff_ref = sold_f * real_px + rem_f * ref_price
            eff_prop = sold_f * real_px + rem_f * args.proposed_stop
            eff_struct = sold_f * real_px + rem_f * struct_stop
            stop_audit["entry_price"] = args.entry_price
            stop_audit["net_blended_pnl_at_ref_pct"] = round((eff_ref / args.entry_price - 1.0) * 100.0 - 0.50, 2)
            stop_audit["net_blended_pnl_at_proposed_stop_pct"] = round((eff_prop / args.entry_price - 1.0) * 100.0 - 0.50, 2)
            stop_audit["structural_stop_benchmark"] = struct_stop
            stop_audit["marginal_return_risked_vs_structural_stop_pct"] = round(
                ((eff_prop - eff_struct) / args.entry_price) * 100.0, 2
            )
            if args.alternative_stop is not None:
                eff_alt = sold_f * real_px + rem_f * args.alternative_stop
                stop_audit["alternative_stop"] = args.alternative_stop
                stop_audit["net_blended_pnl_at_alternative_stop_pct"] = round(
                    (eff_alt / args.entry_price - 1.0) * 100.0 - 0.50, 2
                )
                stop_audit["marginal_return_risked_vs_alternative_stop_pct"] = round(
                    ((eff_prop - eff_alt) / args.entry_price) * 100.0, 2
                )
        report["proposed_stop_audit"] = stop_audit

    targets_breach_cliff = False
    if args.proposed_targets is not None:
        raw_parts = [x.strip() for x in args.proposed_targets.split(",") if x.strip()]
        if not raw_parts:
            sys.stderr.write("ERROR: --proposed-targets must contain at least one finite positive target price.\n")
            return 2
        try:
            targets = [float(x) for x in raw_parts]
            if any(not is_finite_number(t) or t <= 0 for t in targets):
                raise ValueError("Targets must be finite positive numbers")
        except ValueError as exc:
            sys.stderr.write(f"ERROR: invalid --proposed-targets: {exc}\n")
            return 2

        eco_raw, _ = load_ecosoft_company(sym) if as_of_iso is None else (None, None)
        sector_val = forensic_pit.sector if forensic_pit else (eco_raw.get("BusinessSegment") if eco_raw else None)
        sub_val = forensic_pit.sub_sector if (forensic_pit and forensic_pit.sub_sector) else None
        if not sub_val:
            comp_name = (
                (forensic_pit.company_name if forensic_pit else None)
                or (str(eco_raw.get("CompanyName")) if eco_raw and eco_raw.get("CompanyName") else None)
                or sym
            )
            fake_q = SnapshotQuote(sym, comp_name, ref_price, ref_price, ref_price, ref_price, 0.0, 0.0, sector=sector_val)
            sub_val = classify_sub_sector(fake_q, sector_val)
        reg = compute_regulatory_profile(
            close=ref_price,
            as_of=date.fromisoformat(as_of_iso) if as_of_iso else None,
            raw_category=forensic_pit.market_category if forensic_pit else (eco_raw.get("MarketCategory") if eco_raw else None),
            audited_eps=forensic_pit.audited_eps if forensic_pit else (float(eco_raw["LastYearsEps"]) if (eco_raw and eco_raw.get("LastYearsEps") is not None) else None),
            ttm_eps=forensic_pit.ttm_eps if forensic_pit else None,
            sector=sector_val,
            sub_sector=sub_val,
            headline_nav=forensic_pit.headline_nav if forensic_pit else (float(eco_raw["NAV"]) if (eco_raw and eco_raw.get("NAV") is not None) else None),
            bank_npl_pct=forensic_pit.bank_npl_pct if forensic_pit else None,
            bank_provision_shortfall=forensic_pit.bank_provision_shortfall if forensic_pit else None,
            bank_provision_deferral=forensic_pit.bank_provision_deferral if forensic_pit else None,
            bank_crar_adequate=forensic_pit.bank_crar_adequate if forensic_pit else None,
            bank_paid_up_capital_cr=forensic_pit.bank_paid_up_capital_cr if forensic_pit else None,
            going_concern_qualified=forensic_pit.going_concern_qualified if forensic_pit else None,
            operations_suspended=forensic_pit.operations_suspended if forensic_pit else None,
        )
        report["regulatory_context"] = {
            "category": reg.category.value,
            "sub_sector": sub_val,
            "statutory_margin_rule": reg.statutory_margin_rule,
            "statutory_margin_ceiling": reg.statutory_margin_ceiling,
            "conservative_40x_audited_ceiling": reg.pe40_audited_ceiling,
            "margin_disqualified_at_ref": reg.margin_disqualified_now,
            "bank_dividend_eligible": reg.bank_dividend_eligible,
        }
        is_life_reg = reg.life_insurer_pb3_ceiling is not None or "life insurer" in reg.statutory_margin_rule.lower()
        target_audits = []
        for t in targets:
            above_stat = (t > reg.statutory_margin_ceiling) if reg.statutory_margin_ceiling is not None else None
            # Life Insurers are governed by 3.0x P/B, NOT 40x Audited P/E (MINOR-R5-1)
            above_aud = None if is_life_reg else ((t > reg.pe40_audited_ceiling) if reg.pe40_audited_ceiling is not None else None)
            if above_stat is True or above_aud is True:
                targets_breach_cliff = True
            target_audits.append(
                {
                    "target": t,
                    "upside_pct_vs_ref": round((t / ref_price - 1.0) * 100.0, 2),
                    "above_statutory_margin_ceiling": above_stat,
                    "above_conservative_40x_audited": above_aud,
                }
            )
        report["proposed_targets_audit"] = target_audits

    # Deterministic Claim-by-Claim Agreement Scorecard (Observations / Strategy / Conclusion / Overall)
    obs_score = 100
    obs_notes: list[str] = []
    if adx_dist is not None and abs(adx_dist) >= 5.0:
        obs_score -= 12
        obs_notes.append(f"{args.window}-bar truncation inflated ADX(14) by {adx_dist:+.2f} pts")
    if struct.fake_52w_breakout_detected or report["myopia_gate_2"]["claimed_52w_high_disputed"] is True:
        obs_score -= 12
        obs_notes.append(f"rolling/claimed 52W high was an active-impulse artifact vs true pre-rally ৳{struct.pre_impulse_52w_high:.2f}")
    if struct.broken_floor_resistance:
        obs_score -= 8
        obs_notes.append(f"short window hid multi-year broken-floor supply at ৳{struct.broken_floor_resistance[0]:.2f}–৳{struct.broken_floor_resistance[1]:.2f}")
    strategy_audited = args.proposed_stop is not None or args.proposed_targets is not None
    if strategy_audited:
        strat_score: int | None = 100
        strat_notes: list[str] = []
        if stop_whipsaw_high:
            strat_score -= 18
            strat_notes.append("proposed stop sits inside <1.0x ATR noise (high whipsaw risk)")
        if targets_breach_cliff:
            strat_score -= 10
            strat_notes.append("upper target exceeds statutory/conservative margin ceiling")
        strat_findings = strat_notes or ["Proposed stop and targets respect volatility and regulatory cliffs."]
    else:
        strat_score = None
        strat_findings = ["No proposed stop or targets supplied to audit."]
    conc_score = 90 if (forensic_pit and "WEAK" in (forensic_pit.fundamental_verdict or "").upper()) else 80
    scored_dims = [max(0, obs_score), conc_score] + ([max(0, strat_score)] if strat_score is not None else [])
    overall_score = round(sum(scored_dims) / len(scored_dims))
    report["agreement_scorecard"] = {
        "overall_pct": overall_score,
        "observations_pct": max(0, obs_score),
        "observations_findings": obs_notes or ["Full-history checks align with short-window observations."],
        "strategy_pct": max(0, strat_score) if strat_score is not None else None,
        "strategy_findings": strat_findings,
        "conclusion_pct": conc_score,
        "conclusion_basis": (
            f"Verified filing ({forensic_pit.latest_filing_period}, verdict={forensic_pit.fundamental_verdict}) validates tactical-only exit discipline."
            if forensic_pit
            else "Point-in-time primary filing unavailable at cutoff; conclusion scored conservatively on price structure only."
        ),
    }

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def _run_ost(args: argparse.Namespace, store: MemoryStore) -> int:
    client = OSTClient.from_env()
    if client is None:
        sys.stderr.write(
            "ERROR: OST credentials not configured. Set OST_ECOSOFT_USER/OST_ECOSOFT_PASS "
            "or create ~/.config/dse-ai-trading/.env (chmod 600).\n"
        )
        return 2

    try:
        if args.ost_cmd == "status":
            market_open = client.fetch_market_status()
            indices = client.fetch_index_data()
            accounts = client.fetch_bo_accounts()
            print(
                json.dumps(
                    {
                        "authenticated": True,
                        "read_only": True,
                        "market_open": market_open,
                        "indices": indices,
                        "bo_accounts": [{"id": mask_bo_id(str(a.get("id", "")))} for a in accounts],
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            )
            return 0

        if args.ost_cmd == "depth":
            depth = client.fetch_market_depth(args.ticker)
            print(json.dumps(asdict(depth), indent=2, ensure_ascii=False))
            return 0

        if args.ost_cmd == "news":
            if args.limit <= 0:
                sys.stderr.write(f"ERROR: --limit must be positive; got {args.limit!r}\n")
                return 2
            items = client.fetch_news(args.ticker, limit=args.limit)
            print(json.dumps([asdict(x) for x in items], indent=2, ensure_ascii=False))
            return 0

        if args.ost_cmd == "portfolio":
            if args.sync and args.bo_id:
                sys.stderr.write("ERROR: --sync merges ALL BO accounts; omit --bo-id (a single-account sync would overwrite combined cost/quantity).\n")
                return 2
            if args.bo_id:
                account_ids = [args.bo_id]
            else:
                account_ids = [str(a["id"]) for a in client.fetch_bo_accounts() if a.get("id")]
            raw_holdings: list[OSTHolding] = []
            for acc_id in account_ids:
                raw_holdings.extend(client.fetch_portfolio_holdings(bo_account_id=acc_id))
            holdings = _aggregate_holdings(raw_holdings)
            out: dict[str, Any] = {
                "read_only_bo_sync": bool(args.sync),
                "bo_accounts": [mask_bo_id(a) for a in account_ids],
                "holdings_count": len(holdings),
                "holdings": [{**asdict(h), "bo_account_id": h.bo_account_id} for h in holdings],
            }
            if args.sync:
                synced: list[dict[str, Any]] = []
                warnings: list[str] = []
                bo_tickers = {h.ticker for h in holdings}
                for h in holdings:
                    weight = h.portion_pct if (h.portion_pct is not None and 0.0 < h.portion_pct <= 100.0) else None
                    pos, action, warning = store.sync_bo_holding(
                        h.ticker,
                        quantity=h.quantity,
                        avg_cost=h.avg_buy_rate,
                        portfolio_weight_pct=weight,
                        note=f"Synced read-only from OST BO {h.bo_account_id}",
                    )
                    entry: dict[str, Any] = {
                        "ticker": h.ticker,
                        "action": action,
                        "avg_cost": pos.avg_cost,
                        "original_shares": pos.original_shares,
                        "sold_fraction": pos.sold_fraction,
                        "portfolio_weight_pct": pos.portfolio_weight_pct,
                    }
                    if warning:
                        entry["warning"] = warning
                        warnings.append(f"{h.ticker}: {warning}")
                    synced.append(entry)
                    store.append_journal(
                        h.ticker,
                        "ost_bo_portfolio_sync",
                        {
                            "bo_accounts": h.bo_account_id,
                            "bo_quantity": h.quantity,
                            "avg_buy_rate": h.avg_buy_rate,
                            "portion_pct": weight,
                            "action": action,
                            **({"warning": warning} if warning else {}),
                        },
                    )
                tracked_with_pos = [t for t in store.list_tickers() if store.load_position(t) is not None and t not in bo_tickers]
                out["synced"] = synced
                out["warnings"] = warnings
                out["memory_positions_not_in_bo"] = tracked_with_pos
            print(json.dumps(out, indent=2, ensure_ascii=False))
            return 0
    except ValueError as exc:
        sys.stderr.write(f"ERROR: {exc}\n")
        return 2
    except Exception as exc:
        sys.stderr.write(f"ERROR: OST read-only request failed: {exc}\n")
        return 1
    return 1


_MIN_RELIABLE_PCT = 0.1  # EcoSoft rounds PortionPercentage to 2 decimals: below ~0.1% the rounding error exceeds ~5%


def _row_amount(r: OSTHolding, basis: str) -> float:
    """Row amount on `basis`; cost falls back to avg_buy_rate*quantity when EcoSoft omits `TotalCost`."""
    if basis == "cost":
        return float(r.total_cost) if (r.total_cost is not None and r.total_cost > 0) else r.avg_buy_rate * r.quantity
    return r.ltp * r.quantity


def _account_total(rows: list[OSTHolding], basis: str) -> float | None:
    """Account portfolio total on `basis` = sum(row amounts) / (sum(row pct) / 100), i.e. pct-weighted, so rounding
    noise on tiny odd-lot rows cannot distort it. Unknowable when any row reports no share at all."""
    if any(r.portion_pct is None for r in rows):
        return None
    usable = [r for r in rows if r.portion_pct and r.portion_pct > 0]
    if not usable:
        return None
    pct_sum = sum(float(r.portion_pct) for r in usable if r.portion_pct)
    amt_sum = sum(_row_amount(r, basis) for r in usable)
    return amt_sum / (pct_sum / 100.0) if pct_sum > 0 and amt_sum > 0 else None


def _dispersion(v: list[float]) -> float:
    m = statistics.fmean(v)
    return statistics.pstdev(v) / m if m > 0 and len(v) > 1 else 0.0


def _pick_pct_basis(by_acct: dict[str, list[OSTHolding]]) -> str:
    """EcoSoft's `PortionPercentage` may be market-value- or cost-based. Choose the basis whose implied account totals
    (`amount / pct`) are most self-consistent across ALL multi-row accounts (single-row accounts cannot discriminate);
    default `value`. One basis is then applied to every account, never a mixture."""
    score = {"value": 0.0, "cost": 0.0}
    informative = 0
    for rows in by_acct.values():
        reliable = [r for r in rows if r.portion_pct and r.portion_pct >= _MIN_RELIABLE_PCT]
        if len(reliable) < 2:
            continue
        informative += 1
        for basis in score:
            score[basis] += _dispersion([_row_amount(r, basis) / (float(r.portion_pct) / 100.0) for r in reliable if r.portion_pct])
    return "cost" if informative and score["cost"] < score["value"] else "value"


def _aggregate_holdings(holdings: list[OSTHolding]) -> list[OSTHolding]:
    """Merge the same ticker across rows/BO accounts: summed quantity, quantity-weighted avg cost, combined weight.

    Combined weight = ticker amount / sum of per-account totals (never per-account percentages added together);
    a result above 100% means the basis was misjudged, so it is dropped (`None`) rather than reported.
    `bo_account_id` of the merged row lists the MASKED, de-duplicated contributing accounts (e.g. `****3654+****1234`).
    """
    by_sym: dict[str, list[OSTHolding]] = {}
    by_acct: dict[str, list[OSTHolding]] = {}
    for h in holdings:
        by_sym.setdefault(h.ticker, []).append(h)
        by_acct.setdefault(h.bo_account_id, []).append(h)
    basis = _pick_pct_basis(by_acct)
    acct_total = {a_id: _account_total(rows, basis) for a_id, rows in by_acct.items()}
    total_all: float | None = (
        sum(t for t in acct_total.values() if t is not None) if all(t is not None for t in acct_total.values()) else None
    )

    merged: list[OSTHolding] = []
    for sym in sorted(by_sym):
        rows = by_sym[sym]
        qty = sum(r.quantity for r in rows)
        cost = sum(r.avg_buy_rate * r.quantity for r in rows) / qty
        weight: float | None = None
        if len(by_acct) == 1:
            # One account: its own reported percentages are authoritative (duplicate board rows of a symbol add up).
            if all(r.portion_pct is not None for r in rows):
                weight = round(sum(float(r.portion_pct) for r in rows if r.portion_pct is not None), 4)
        elif total_all:
            weight = round(sum(_row_amount(r, basis) for r in rows) / total_all * 100.0, 4)
        if weight is not None and not (0.0 < weight <= 100.0):
            weight = None
        masked: list[str] = []
        for r in rows:
            m = mask_bo_id(r.bo_account_id)
            if m not in masked:
                masked.append(m)
        merged.append(
            replace(
                rows[0],
                bo_account_id="+".join(masked),
                quantity=qty,
                matured_shares=sum(r.matured_shares for r in rows),
                saleable_shares=sum(r.saleable_shares for r in rows),
                avg_buy_rate=round(cost, 4),
                portion_pct=weight,
                total_cost=None if any(r.total_cost is None for r in rows) else sum(r.total_cost for r in rows if r.total_cost is not None),
                profit_bdt=None if any(r.profit_bdt is None for r in rows) else sum(r.profit_bdt for r in rows if r.profit_bdt is not None),
                profit_pct=rows[0].profit_pct if len(rows) == 1 else None,
            )
        )
    return merged


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    store = MemoryStore(args.memory_dir)

    if args.cmd == "analyze":
        if args.read_only and (args.save or args.persist_plan):
            sys.stderr.write("ERROR: --read-only cannot be combined with --save or --persist-plan.\n")
            return 2
        ost_client: OSTClient | None = None
        if args.source == "ost":
            ost_client = OSTClient.from_env()
            if ost_client is None:
                sys.stderr.write(
                    "ERROR: --source ost requested but OST credentials are not configured. "
                    "Set OST_ECOSOFT_USER/OST_ECOSOFT_PASS or create ~/.config/dse-ai-trading/.env (chmod 600).\n"
                )
                return 2
        elif args.source == "auto" and ost_credentials_available():
            ost_client = OSTClient.from_env()

        try:
            bundle = analyze_ticker(
                args.ticker,
                store,
                force_refresh=args.refresh,
                include_intraday=not args.no_intraday,
                include_backtest=not args.no_backtest,
                official_turnover_bdt=args.turnover_bdt,
                official_volume=args.official_volume,
                trade_count=args.trades,
                block_market_note=args.block_note,
                persist_plan=args.persist_plan,
                read_only=args.read_only,
                ost_client=ost_client,
                source_mode=args.source,
            )
        except RuntimeError as exc:
            if args.source == "ost":
                sys.stderr.write(f"ERROR: {exc}\n")
                return 1
            raise
        manifest = {
            "engine_version": __version__,
            "mode": args.mode,
            "close": bundle.quote.close,
            "regime": bundle.decision.regime.value,
            "verdict": bundle.decision.verdict.value,
            "hard_stop": bundle.decision.hard_stop_price,
            "target1_zone": list(bundle.decision.target1_zone),
            "target2_zone": list(bundle.decision.target2_zone),
            "blended_pnl_pct": bundle.decision.blended_pnl_now_pct,
            "plan_version": bundle.position.plan_version if bundle.position else None,
        }
        if args.mode == "json":
            if args.save:
                store.append_journal(bundle.ticker, "analysis_run", manifest)
            print(json.dumps(asdict(bundle), indent=2, default=str, ensure_ascii=False))
        elif args.mode == "alert":
            text = render_plain_english_alert(bundle)
            violations = lint_plain_english_alert(text)
            if violations:
                sys.stderr.write(f"ERROR: plain-English alert linter failed: {violations}\n")
                return 2
            if args.save:
                store.append_journal(bundle.ticker, "alert_run", {**manifest, "char_count": len(text)})
            print(text, end="")
        else:
            md = render_institutional_dossier(bundle)
            if args.save:
                saved = store.save_dossier(bundle.ticker, md)
                store.append_journal(bundle.ticker, "analysis_run", {**manifest, "dossier_path": str(saved)})
            print(md, end="")
        return 0

    if args.cmd == "critique":
        return _run_critique(args, store)

    if args.cmd == "patterns":
        try:
            print(pattern_guide.lookup(" ".join(args.query)))
        except ValueError as exc:
            sys.stderr.write(f"{exc}\n")
            return 2
        return 0

    if args.cmd in ("charts", "chart-review"):
        try:
            if args.cmd == "charts":
                evidence = chart_runs.capture(store, args.ticker, args.view)
            else:
                evidence = chart_runs.review(store, args.ticker, json.loads(args.file.read_text()))
        except (ValueError, OSError, KeyError, TypeError) as exc:
            sys.stderr.write(f"Chart evidence error: {exc}\n")
            return 2
        print(json.dumps(evidence, indent=2, ensure_ascii=False))
        return 1 if evidence["visual_review"] == "unavailable" else 0

    if args.cmd == "memory":
        if not args.ticker:
            print(json.dumps({"tracked_tickers": store.list_tickers()}, indent=2))
            return 0
        sym = normalize_ticker(args.ticker)
        bars = store.load_ohlcv_1d(sym)
        forensic = store.load_forensic(sym)
        sh = store.load_shareholding(sym)
        pos = store.load_position(sym)
        journal = store.read_journal(sym, limit=5)
        summary = {
            "ticker": sym,
            "ohlcv_1d_bars": len(bars),
            "ohlcv_range": [bars[0].date, bars[-1].date] if bars else None,
            "forensic_period": forensic.latest_filing_period if forensic else None,
            "forensic_verdict": forensic.fundamental_verdict if forensic else None,
            "forensic_discoveries": len(forensic.discoveries) if forensic else 0,
            "shareholding_months": len(sh),
            "position": asdict(pos) if pos else None,
            "recent_journal_count": len(journal),
            "charts": chart_runs.inventory(store, sym),
            "lankabd_urls": lankabd_urls(sym),
        }
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "enrich":
        if bool(args.category) != bool(args.finding):
            sys.stderr.write("ERROR: --category and --finding must be provided together.\n")
            return 2

        structured_updates = {
            "company_name": args.company_name,
            "sector": args.sector,
            "sub_sector": args.sub_sector,
            "market_category": args.market_category,
            "latest_filing_period": args.filing_period or args.period,
            "total_shares": args.total_shares,
            "paid_up_capital_mn": args.paid_up_capital_mn,
            "audited_eps": args.audited_eps,
            "audited_year": args.audited_year,
            "ttm_eps": args.ttm_eps,
            "annualized_eps": args.annualized_eps,
            "headline_nav": args.headline_nav,
            "tangible_nav_ex_reval": args.tangible_nav,
            "revaluation_surplus_mn": args.revaluation_surplus_mn,
            "roe_annualized_pct": args.roe,
            "tbill_hurdle_pct": args.tbill_hurdle,
            "nocfps_latest": args.nocfps,
            "nocfps_prior": args.nocfps_prior,
            "last_cash_dividend_pct": args.cash_dividend,
            "core_operating_note": args.core_operating_note,
            "cash_flow_quality_note": args.cash_flow_note,
            "balance_sheet_note": args.balance_sheet_note,
            "governance_and_related_party_note": args.governance_note,
            "bank_npl_pct": args.bank_npl,
            "bank_provision_shortfall": args.bank_provision_shortfall,
            "bank_provision_deferral": args.bank_provision_deferral,
            "bank_crar_adequate": args.bank_crar_adequate,
            "bank_paid_up_capital_cr": args.bank_paid_up_cr,
            "going_concern_qualified": args.going_concern_qualified,
            "operations_suspended": args.operations_suspended,
            "credit_rating": args.credit_rating,
            "filing_published_date": args.published_date,
            "fiscal_year_end_month": args.fiscal_year_end_month,
            "fundamental_verdict": args.verdict,
            "source": args.source,
        }
        has_structured = any(
            v is not None for k, v in structured_updates.items() if k not in ("source", "latest_filing_period")
        ) or bool(args.filing_period)
        has_discovery = bool(args.category and args.finding)
        if not has_structured and not has_discovery:
            sys.stderr.write("ERROR: provide --category + --finding and/or at least one structured metric flag.\n")
            return 2

        try:
            ledger = None
            if has_structured:
                ledger = store.upsert_forensic_fields(args.ticker, **structured_updates)
            added = False
            if has_discovery:
                ledger, added = store.append_discovery(
                    args.ticker,
                    category=args.category,
                    finding=args.finding,
                    source=args.source,
                    filing_period=args.period or args.filing_period,
                    impact=args.impact,
                )
        except ValueError as exc:
            sys.stderr.write(f"ERROR: {exc}\n")
            return 2
        store.append_journal(
            args.ticker,
            "forensic_enrichment",
            {"structured": has_structured, "discovery_added": added, "category": args.category, "source": args.source},
        )
        assert ledger is not None
        print(
            json.dumps(
                {
                    "ticker": ledger.ticker,
                    "structured_updated": has_structured,
                    "discovery_added": added,
                    "latest_filing_period": ledger.latest_filing_period,
                    "total_discoveries": len(ledger.discoveries),
                },
                indent=2,
            )
        )
        return 0

    if args.cmd == "shareholding":
        try:
            pt = ShareholdingPoint(args.date, args.sponsor, args.govt, args.inst, args.foreign, args.public)
        except ValueError as exc:
            sys.stderr.write(f"ERROR: {exc}\n")
            return 2
        pts = store.merge_shareholding(args.ticker, [pt])
        print(json.dumps({"ticker": normalize_ticker(args.ticker), "total_months": len(pts), "latest": asdict(pts[-1])}, indent=2))
        return 0

    if args.cmd == "position":
        try:
            pos = store.update_position(
                args.ticker,
                avg_cost=args.avg_cost,
                original_shares=args.shares,
                sold_fraction=args.sold_fraction,
                realized_sell_price=args.realized_price,
                portfolio_weight_pct=args.weight_pct,
                active_stop=args.active_stop,
                active_vol_break_line=args.vol_break_line,
                active_target1_low=args.target1_low,
                active_target1_high=args.target1_high,
                active_target2_low=args.target2_low,
                active_target2_high=args.target2_high,
                target1_executed=args.target1_executed,
                notes=args.notes,
            )
        except ValueError as exc:
            sys.stderr.write(f"ERROR: {exc}\n")
            return 2
        store.append_journal(args.ticker, "position_updated", asdict(pos))
        print(json.dumps(asdict(pos), indent=2))
        return 0

    if args.cmd == "journal":
        if args.note:
            store.append_journal(args.ticker, "manual_note", {"note": args.note})
        print(json.dumps(store.read_journal(args.ticker, limit=args.limit), indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "lankabd":
        print(json.dumps(lankabd_urls(args.ticker), indent=2))
        return 0

    if args.cmd == "ost":
        return _run_ost(args, store)

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
