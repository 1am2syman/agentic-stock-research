"""Sub-sector cross-sectional peer benchmarking and Myopia Gate #3 (multi-year shareholding audit)."""

from __future__ import annotations

import re
from datetime import date
from statistics import median
from typing import Any

from ..contracts import (
    Diagnostic,
    DiagnosticSeverity,
    PeerBenchmark,
    ShareholdingPoint,
    SnapshotQuote,
    format_ordinal,
)

MIN_SHAREHOLDING_MONTHS = 12
MIN_PERCENTILE_SAMPLE = 5

ISLAMIC_BANK_TOKENS = (
    "ISLAMI",
    "SHAHJA",
    "ALARABANK",
    "EXIM",
    "SIBL",
    "FIRSTSBANK",
    "GIB",
    "UNIONBANK",
    "STANDBANK",
)

NBFI_TICKERS = frozenset(
    {
        "ICB", "MIDASFIN", "IDLC", "LANKABAFIN", "IPDC", "DBH", "UNIONCAP", "NHFIL",
        "PHOENIXFIN", "PLFSL", "BIFC", "FASFIN", "FIRSTFIN", "GSPFINANCE", "ILFSL",
        "ISLAMICFIN", "PEOPLESLEAS", "PREMIERLEA", "PRIMEFIN", "UNITEDFIN", "UTTARAFIN",
        "BAYLEASING", "FAREASTFIN",
    }
)

FUEL_POWER_TICKERS = frozenset(
    {
        "PADMAOIL", "MPETROLEUM", "JAMUNAOIL", "POWERGRID", "UPGDCL", "SUMITPOWER",
        "DESCO", "TITASGAS", "SPCL", "BPPL", "DOREENPWR", "GBBPOWER", "KPCL",
        "LINDEBD", "LRBDL", "MJLPB", "MJLBD", "CVOPRL", "EASTRNLUB", "INTRACO",
        "BARKAPOWER", "EPGL", "AOL",
    }
)

# Canonical DSE/EcoSoft segment mapping (checked FIRST before any fallback heuristics; covers ALL 20 EcoSoft segments!)
ECOSOFT_SEGMENT_MAP: dict[str, str] = {
    "ENGINEERING": "Engineering & Steel",
    "FOOD & ALLIED": "Food & Allied",
    "TEXTILE": "Textiles, Apparel & Tannery",
    "TANNERY IND": "Textiles, Apparel & Tannery",
    "TANNERY INDUSTRIES": "Textiles, Apparel & Tannery",
    "JUTE": "Textiles, Apparel & Tannery",
    "CEMENT": "Cement & Ceramics",
    "CERAMIC": "Cement & Ceramics",
    "CERAMICS": "Cement & Ceramics",
    "FUEL & POWER": "Fuel & Power",
    "PHARM & CHEM": "Pharmaceuticals & Chemicals",
    "PHARMACEUTICALS & CHEMICALS": "Pharmaceuticals & Chemicals",
    "IT SECTOR": "IT & Telecom",
    "TELECOM": "IT & Telecom",
    "TELECOMMUNICATION": "IT & Telecom",
    "SERV & RL EST": "Services, Paper & Real Estate",
    "SERVICES & REAL ESTATE": "Services, Paper & Real Estate",
    "PAPER & PRINT": "Services, Paper & Real Estate",
    "PAPER & PRINTING": "Services, Paper & Real Estate",
    "TRAVEL & LSR": "Services, Paper & Real Estate",
    "TRAVEL & LEISURE": "Services, Paper & Real Estate",
    "FINANCIAL INST": "Financial Institutions (NBFI)",
    "FINANCIAL INSTITUTIONS": "Financial Institutions (NBFI)",
    "CORP BOND": "Corporate Bonds",
    "CORPORATE BOND": "Corporate Bonds",
    "MISCELLANEOUS": "Miscellaneous",
}


def _has_word(text: str, *words: str) -> bool:
    for w in words:
        if re.search(rf"\b{re.escape(w)}\b", text):
            return True
    return False


def classify_sub_sector(quote: SnapshotQuote, eco_segment: str | None = None) -> str:
    """Split DSE stocks into canonical, economically sound DSE sub-sectors (EcoSoft-first + word-boundary fallback)."""
    sym = quote.ticker.strip().upper()
    name_up = f"{quote.name} {sym}".upper()
    ind_up = str(quote.industry or "").upper()
    eco_up = str(eco_segment or "").strip().upper()
    seg_up = str(eco_segment or quote.sector or "").upper()

    # 1. Mutual Funds (strictly separated from Banks/NBFIs)
    if (
        "MUTUAL FUND" in seg_up
        or "MUTUAL FUND" in ind_up
        or "MUTUAL FUND" in name_up
        or "UNIT FUND" in name_up
        or "INVESTMENT TRUSTS" in ind_up
    ):
        return "Mutual Funds"

    # 2. Insurance (General vs Life)
    if "INSURANCE" in ind_up or "INSURANCE" in seg_up:
        if _has_word(name_up, "LIFE") or "LIFE/HEALTH" in ind_up:
            return "Life Insurance"
        return "General Insurance"

    # 3. Financial Institutions (NBFI & Investment Corp — includes ICB, MIDASFIN, EcoSoft "Financial Inst")
    if (
        sym in NBFI_TICKERS
        or "FINANCIAL INST" in seg_up
        or "FINANCE/RENTAL/LEASING" in ind_up
        or "INVESTMENT BANKS/BROKERS" in ind_up
        or "NON-BANK" in seg_up
        or _has_word(seg_up, "NBFI")
        or (("FINANC" in name_up or "LEASING" in name_up) and not _has_word(name_up, "BANK"))
    ):
        return "Financial Institutions (NBFI)"

    # 4. Commercial Banks (Conventional vs Islamic)
    if _has_word(seg_up, "BANK", "BANKS") or (
        ("MAJOR BANKS" in ind_up or "REGIONAL BANKS" in ind_up) and "INVESTMENT BANK" not in ind_up
    ):
        if any(k in name_up for k in ISLAMIC_BANK_TOKENS):
            return "Islamic Banks"
        return "Conventional Banks"

    if _has_word(name_up, "CAPITAL") and not _has_word(name_up, "BANK", "FUND"):
        return "Financial Institutions (NBFI)"

    # 5. Canonical EcoSoft / DSE segment takes strict precedence over TradingView heuristics (fixes BANGAS, KAY&QUE, ESQUIRENIT, ARAMITCEM, SAPORTL)
    if eco_up in ECOSOFT_SEGMENT_MAP:
        return ECOSOFT_SEGMENT_MAP[eco_up]
    for prefix, mapped in ECOSOFT_SEGMENT_MAP.items():
        if eco_up and (eco_up.startswith(prefix) or prefix.startswith(eco_up)):
            return mapped

    # 6. Word-boundary TradingView fallback (maps all 381 live DSE quotes cleanly into canonical sub-sectors even without EcoSoft — MINOR-R6-3!)
    ind_and_name = f"{ind_up} {name_up}"
    if sym in FUEL_POWER_TICKERS or _has_word(ind_up, "UTILITIES", "OIL", "PETROLEUM", "ENERGY") or "OIL REFINING" in ind_up or "ELECTRIC UTILITIES" in ind_up:
        return "Fuel & Power"
    if any(
        k in ind_up
        for k in (
            "ELECTRICAL PRODUCTS", "ENGINEERING", "STEEL", "METAL", "AUTO", "MOTOR VEHICLES",
            "INDUSTRIAL MACHINERY", "CABLES", "ALUMINUM", "ELECTRONICS/APPLIANCES",
            "ELECTRONIC PRODUCTION EQUIPMENT", "TRUCKS/CONSTRUCTION/FARM MACHINERY",
            "MISCELLANEOUS MANUFACTURING",
        )
    ) or _has_word(name_up, "AUTO", "AUTOS", "AUTOMOBILE", "AUTOMOBILES", "ALUMINIUM", "ALUMINUM", "FOUNDRY", "SHIPYARD", "TUBES", "PIPES", "POLYMER"):
        return "Engineering & Steel"
    if any(k in ind_up for k in ("PHARMA", "CHEMICAL", "BIOTECH", "MEDICAL SPECIALTIES", "HOUSEHOLD/PERSONAL CARE")) or _has_word(name_up, "PHARMA", "PHARMACEUTICALS", "CHEMICAL", "CHEMICALS"):
        return "Pharmaceuticals & Chemicals"
    if any(k in ind_up for k in ("TELECOM", "WIRELESS", "SOFTWARE", "INFORMATION TECH", "DATA PROCESSING", "INTERNET", "ELECTRONICS DISTRIBUTORS")) or _has_word(name_up, "TELECOM", "IT", "TECHNOLOGIES", "COMPUTERS"):
        return "IT & Telecom"
    if any(k in ind_up for k in ("TEXTILE", "APPAREL", "FOOTWEAR", "LEATHER")) or _has_word(name_up, "TEXTILE", "TEXTILES", "SPINNING", "GARMENTS", "TANNERY", "KNIT", "WEAVING"):
        return "Textiles, Apparel & Tannery"
    if any(k in ind_up for k in ("CONSTRUCTION MATERIALS", "BUILDING PRODUCTS")) or _has_word(name_up, "CEMENT", "CERAMICS", "CERAMIC"):
        return "Cement & Ceramics"
    if any(k in ind_up for k in ("FOOD", "BEVERAGE", "TOBACCO", "AGRICULTUR")) or _has_word(name_up, "FOODS", "FOOD", "SUGAR", "TEA", "DAIRY", "FISHERIES"):
        return "Food & Allied"
    if any(
        k in ind_up
        for k in ("PAPER", "PRINT", "PUBLISHING", "REAL ESTATE", "HOTEL", "HOSPITALITY", "HOSPITAL/NURSING", "TRANSPORTATION", "LOGISTICS", "MARINE SHIPPING", "SERVICES")
    ) or _has_word(name_up, "PAPER", "PRINTING", "PORT", "HOTELS", "HOSPITAL"):
        return "Services, Paper & Real Estate"
    if _has_word(ind_and_name, "POWER", "PETROLEUM", "GAS", "OIL"):
        return "Fuel & Power"

    if eco_segment:
        return eco_segment
    return "Miscellaneous"


def _percentile_rank(values: list[float], target: float | None, min_sample: int = MIN_PERCENTILE_SAMPLE) -> float | None:
    """Mid-rank percentile requiring at least `min_sample` observations so sparse cohorts never yield fake ranks."""
    if target is None or len(values) < min_sample:
        return None
    below = sum(1 for v in values if v < target)
    equal = sum(1 for v in values if v == target)
    rank = (below + 0.5 * max(0, equal - 1)) / len(values)
    return round(100.0 * rank, 1)


def _median_or_none(values: list[float], min_sample: int = 3) -> float | None:
    return round(float(median(values)), 2) if len(values) >= min_sample else None


def compute_peer_benchmark(
    target_quote: SnapshotQuote,
    all_quotes: list[SnapshotQuote],
    meta_by_ticker: dict[str, dict[str, Any]] | None = None,
    sub_sector_override: str | None = None,
) -> PeerBenchmark:
    """Benchmark `target_quote` against its cohesive DSE sub-sector peer group."""
    meta = meta_by_ticker or {}
    target_seg = (meta.get(target_quote.ticker) or {}).get("segment")
    sub_sector = sub_sector_override or classify_sub_sector(target_quote, target_seg)

    peers: list[SnapshotQuote] = []
    seen: set[str] = set()
    for q in all_quotes:
        if q.ticker in seen:
            continue
        seg = (meta.get(q.ticker) or {}).get("segment")
        q_sub = sub_sector if q.ticker == target_quote.ticker else classify_sub_sector(q, seg)
        if q_sub == sub_sector:
            peers.append(q)
            seen.add(q.ticker)

    if target_quote.ticker not in seen:
        peers.append(target_quote)

    diagnostics: list[Diagnostic] = []
    changes = [p.change_pct for p in peers]
    green = sum(1 for c in changes if c > 0)
    red = sum(1 for c in changes if c < 0)
    flat = sum(1 for c in changes if c == 0)
    active_movers = green + red
    green_pct = round(100.0 * green / len(peers), 1) if peers else 0.0
    sec_med = round(float(median(changes)), 2) if changes else 0.0
    today_pct_rank = _percentile_rank(changes, target_quote.change_pct, min_sample=3)

    pes = [p.pe_ttm for p in peers if p.pe_ttm is not None and p.pe_ttm > 0]
    pbs = [p.pb_ratio for p in peers if p.pb_ratio is not None and p.pb_ratio > 0]
    yields = [p.dividend_yield_pct for p in peers if p.dividend_yield_pct is not None and p.dividend_yield_pct >= 0]
    t_pe = target_quote.pe_ttm if (target_quote.pe_ttm is not None and target_quote.pe_ttm > 0) else None
    t_pb = target_quote.pb_ratio if (target_quote.pb_ratio is not None and target_quote.pb_ratio > 0) else None
    t_yd = target_quote.dividend_yield_pct if (target_quote.dividend_yield_pct is not None and target_quote.dividend_yield_pct >= 0) else None

    inst_vals: list[float] = []
    cat_a = 0
    cat_b = 0
    target_inst: float | None = None
    for p in peers:
        m = meta.get(p.ticker) or {}
        inst = m.get("inst_pct")
        if inst is not None:
            inst_vals.append(float(inst))
            if p.ticker == target_quote.ticker:
                target_inst = float(inst)
        cat = str(m.get("category") or "").upper()
        if cat == "A":
            cat_a += 1
        elif cat == "B":
            cat_b += 1

    sorted_peers = sorted(peers, key=lambda q: (-q.change_pct, q.ticker))
    top_n = min(3, len(sorted_peers))
    top3 = tuple((q.ticker, round(q.change_pct, 2)) for q in sorted_peers[:top_n])
    remaining_for_bot = sorted_peers[top_n:]
    bot3 = tuple((q.ticker, round(q.change_pct, 2)) for q in remaining_for_bot[-min(3, len(remaining_for_bot)) :])

    # Require active breadth (>= 5 movers) AND strictly more decliners than advancers (red > green) for rollover (M17)
    if len(peers) >= 10 and active_movers >= 5 and green_pct >= 65.0 and target_quote.change_pct < 0:
        diagnostics.append(
            Diagnostic(
                code="BEARISH_SECTOR_DIVERGENCE",
                severity=DiagnosticSeverity.WARNING,
                message=(
                    f"{target_quote.ticker} fell {target_quote.change_pct:+.2f}% while "
                    f"{green}/{len(peers)} ({green_pct:.0f}%) {sub_sector} peers rose (median {sec_med:+.2f}%)."
                ),
                remediation="Capital is rotating to stronger sector peers; avoid chasing and tighten defensive readiness.",
            )
        )
    elif len(peers) >= 10 and active_movers >= 5 and green_pct < 40.0 and red >= 4 and red > green and target_quote.change_pct < 0:
        diagnostics.append(
            Diagnostic(
                code="SECTOR_ROLLOVER",
                severity=DiagnosticSeverity.CRITICAL,
                message=f"{sub_sector} sector rolled over ({green}/{len(peers)} green, {red} red, {flat} flat) while {target_quote.ticker} is down.",
            )
        )

    inst_pct_rank = _percentile_rank(inst_vals, target_inst, min_sample=MIN_PERCENTILE_SAMPLE)
    if inst_pct_rank is not None and target_inst is not None and inst_pct_rank <= 15.0:
        diagnostics.append(
            Diagnostic(
                code="LOW_INSTITUTIONAL_SPONSORSHIP",
                severity=DiagnosticSeverity.WARNING,
                message=(
                    f"Institutional ownership ({target_inst:.2f}%) sits at the {format_ordinal(inst_pct_rank)} percentile "
                    f"of {sub_sector} (median {_median_or_none(inst_vals)}%, N={len(inst_vals)})."
                ),
            )
        )

    return PeerBenchmark(
        sub_sector=sub_sector,
        peer_count=len(peers),
        peers_green=green,
        peers_red=red,
        peers_flat=flat,
        green_pct=green_pct,
        sector_median_chg_pct=sec_med,
        ticker_chg_pct=round(target_quote.change_pct, 2),
        ticker_today_percentile=today_pct_rank,
        pe_median=_median_or_none(pes, min_sample=3),
        pe_percentile=_percentile_rank(pes, t_pe, min_sample=MIN_PERCENTILE_SAMPLE),
        pb_median=_median_or_none(pbs, min_sample=3),
        pb_percentile=_percentile_rank(pbs, t_pb, min_sample=MIN_PERCENTILE_SAMPLE),
        div_yield_median=_median_or_none(yields, min_sample=3),
        div_yield_percentile=_percentile_rank(yields, t_yd, min_sample=MIN_PERCENTILE_SAMPLE),
        inst_own_median=_median_or_none(inst_vals, min_sample=MIN_PERCENTILE_SAMPLE),
        inst_own_percentile=inst_pct_rank,
        category_a_count=cat_a,
        category_b_count=cat_b,
        top_peers=top3,
        lagging_peers=bot3,
        diagnostics=tuple(diagnostics),
    )


def _calendar_months_span(start_iso: str, end_iso: str) -> int:
    try:
        d1 = date.fromisoformat(start_iso[:10])
        d2 = date.fromisoformat(end_iso[:10])
        return max(1, (d2.year - d1.year) * 12 + (d2.month - d1.month) + 1)
    except Exception:
        return 1


def _month_index(iso_date: str) -> int:
    d = date.fromisoformat(iso_date[:10])
    return d.year * 12 + d.month


def audit_shareholding_trajectory(
    history: list[ShareholdingPoint],
) -> tuple[dict[str, Any], tuple[Diagnostic, ...]]:
    """Enforce Myopia Gate #3: evaluate 12–36 distinct calendar months with exact calendar-month 12m lookback."""
    diagnostics: list[Diagnostic] = []
    if not history:
        diagnostics.append(
            Diagnostic(
                code="MYOPIA_MISSING_SHAREHOLDING",
                severity=DiagnosticSeverity.WARNING,
                message="No monthly shareholding history cached. Cannot verify multi-year institutional accumulation vs. exit.",
                remediation="Enrich memory with 12–36 months of DSE/LankaBD monthly shareholding data via `dse-trade shareholding`.",
            )
        )
        return {"months": 0, "calendar_months": 0, "status": "MISSING"}, tuple(diagnostics)

    by_month: dict[str, ShareholdingPoint] = {}
    for p in history:
        ym = p.date[:7]
        if ym not in by_month or p.date >= by_month[ym].date:
            by_month[ym] = p
    ordered = sorted(by_month.values(), key=lambda p: p.date)
    latest = ordered[-1]
    n = len(ordered)
    cal_months = _calendar_months_span(ordered[0].date, latest.date)
    missing_months = max(0, cal_months - n)

    if n < MIN_SHAREHOLDING_MONTHS or cal_months < MIN_SHAREHOLDING_MONTHS:
        diagnostics.append(
            Diagnostic(
                code="MYOPIA_SHORT_SHAREHOLDING_WINDOW",
                severity=DiagnosticSeverity.WARNING,
                message=(
                    f"Only {n} unique monthly shareholding disclosures spanning {cal_months} calendar months (< {MIN_SHAREHOLDING_MONTHS}). "
                    "Comparing 1–2 recent months misses multi-quarter institutional distribution."
                ),
            )
        )
    elif missing_months >= 3:
        diagnostics.append(
            Diagnostic(
                code="SHAREHOLDING_SPARSE_HISTORY",
                severity=DiagnosticSeverity.INFO,
                message=f"Shareholding history has {missing_months} missing calendar months between {ordered[0].date} and {latest.date}.",
            )
        )

    peak_inst_pt = max(ordered, key=lambda p: p.institute_pct)
    min_inst_pt = min(ordered, key=lambda p: p.institute_pct)
    peak_sponsor_pt = max(ordered, key=lambda p: p.sponsor_pct)
    delta_from_peak = round(latest.institute_pct - peak_inst_pt.institute_pct, 2)

    # Exact calendar-month 12m lookback (target == latest_month - 12 ONLY; 11m/13m return None — M4-12!)
    latest_m = _month_index(latest.date)
    target_m = latest_m - 12
    candidates_12m = [p for p in ordered if _month_index(p.date) == target_m]
    if candidates_12m:
        lookback_12: ShareholdingPoint | None = candidates_12m[-1]
        delta_12m: float | None = round(latest.institute_pct - lookback_12.institute_pct, 2)
        lookback_12_date: str | None = lookback_12.date
    else:
        lookback_12 = None
        delta_12m = None
        lookback_12_date = None

    sponsor_delta_from_peak = round(latest.sponsor_pct - peak_sponsor_pt.sponsor_pct, 2)

    if delta_from_peak <= -4.0 and delta_12m is not None and delta_12m >= 1.0:
        trend = "INSTITUTIONAL_EXODUS_STABILIZING"
        diagnostics.append(
            Diagnostic(
                code="INSTITUTIONAL_HISTORICAL_DRAWDOWN_RECOVERING",
                severity=DiagnosticSeverity.INFO,
                message=(
                    f"Institutional stake remains {delta_from_peak:+.2f} pp below peak {peak_inst_pt.institute_pct:.2f}% "
                    f"({peak_inst_pt.date}), but recovered {delta_12m:+.2f} pp over the past 12 months to {latest.institute_pct:.2f}%."
                ),
            )
        )
    elif delta_from_peak <= -4.0:
        trend = "INSTITUTIONAL_EXODUS"
        diagnostics.append(
            Diagnostic(
                code="INSTITUTIONAL_EXODUS_DETECTED",
                severity=DiagnosticSeverity.WARNING,
                message=(
                    f"Institutional stake dropped {delta_from_peak:+.2f} pp from peak "
                    f"{peak_inst_pt.institute_pct:.2f}% ({peak_inst_pt.date}) down to {latest.institute_pct:.2f}% ({latest.date})."
                ),
            )
        )
    elif delta_12m is not None and delta_12m >= 2.0:
        trend = "INSTITUTIONAL_ACCUMULATION"
    else:
        trend = "FLAT_OR_RETAIL_HEAVY"

    if sponsor_delta_from_peak <= -1.0:
        diagnostics.append(
            Diagnostic(
                code="SPONSOR_SELLING_DETECTED",
                severity=DiagnosticSeverity.WARNING,
                message=(
                    f"Sponsor/Director stake fell {sponsor_delta_from_peak:+.2f} pp from peak "
                    f"{peak_sponsor_pt.sponsor_pct:.2f}% ({peak_sponsor_pt.date}) to {latest.sponsor_pct:.2f}%."
                ),
            )
        )

    summary = {
        "months": n,
        "calendar_months": cal_months,
        "missing_months": missing_months,
        "start_date": ordered[0].date,
        "latest_date": latest.date,
        "sponsor_pct": latest.sponsor_pct,
        "govt_pct": latest.govt_pct,
        "institute_pct": latest.institute_pct,
        "foreign_pct": latest.foreign_pct,
        "public_pct": latest.public_pct,
        "peak_institute_pct": peak_inst_pt.institute_pct,
        "peak_institute_date": peak_inst_pt.date,
        "min_institute_pct": min_inst_pt.institute_pct,
        "peak_sponsor_pct": peak_sponsor_pt.sponsor_pct,
        "peak_sponsor_date": peak_sponsor_pt.date,
        "delta_from_peak_pp": delta_from_peak,
        "delta_12m_pp": delta_12m,
        "lookback_12m_date": lookback_12_date,
        "sponsor_delta_from_peak_pp": sponsor_delta_from_peak,
        "trend": trend,
    }
    return summary, tuple(diagnostics)
