"""DSE, BSEC (Consolidated 2025 Margin Rules w/ Aug 2026 Amendments), and Bangladesh Bank (DOS-01 & SPCD-06) gates."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from ..contracts import Diagnostic, DiagnosticSeverity, MarketCategory, RegulatoryProfile, is_finite_number

# BSEC Consolidated 2025 Margin Rules (with Aug 2026 amendments, Rules 10 & 11):
# - Excludes G, N, Z categories & non-main-board platforms (SME/ATB/OTC).
# - Main-board equities: Trailing 4-quarter (TTM) P/E <= 40.0x (measured on closing price).
# - Listed Life Insurers: P/B <= 3.0x and positive NAV.
# - Going-concern audit qualification or complete cessation of operations disqualify margin eligibility.
BSEC_MARGIN_TTM_PE_CAP = 40.0
BSEC_LIFE_INSURER_PB_CAP = 3.0

# Bangladesh Bank Bank Dividend Circulars:
# - DOS Circular 01 (13 Mar 2025): classified loan/investment ratio MUST NOT EXCEED 10% (strict `> 10.0%` ban),
#   plus no provisioning shortfall, no provisioning deferral, and adequate capital (CRAR).
# - SPCD Circular 06 (23 May 2026, effective FY ending 31 Dec 2026+): paid-up capital < BDT 2,000 Cr bars cash
#   dividends; eligible banks may distribute at most 50% of total declared dividend in cash.
BB_BANK_NPL_DIVIDEND_BAN_PCT = 10.0
BB_BANK_PAIDUP_CASH_DIV_MIN_CR = 2000.0


def parse_market_category(raw: str | None) -> MarketCategory:
    if not raw:
        return MarketCategory.UNKNOWN
    cleaned = raw.strip().upper()
    for member in MarketCategory:
        if member.value == cleaned:
            return member
    return MarketCategory.UNKNOWN


def _dec(val: float) -> Decimal:
    return Decimal(str(val))


def _is_life_insurer_text(sub_low: str, ind_low: str, sec_low: str) -> bool:
    """Match genuine Life Insurers while NEVER matching 'Non-Life Insurance' (B4-05)."""
    if "life/health" in ind_low:
        return True
    for txt in (sub_low, sec_low, ind_low):
        if not txt:
            continue
        cleaned = re.sub(r"\bnon[-\s]?life\b", "", txt)
        if re.search(r"\blife\b", cleaned) and ("insur" in cleaned or cleaned.strip() == "life"):
            return True
    return False


def _is_commercial_bank_text(sub_low: str, ind_low: str, sec_low: str) -> bool:
    """Identify commercial banks robustly across metadata aliases without catching ICB/NBFIs/Mutual Funds (B4-05)."""
    non_bank_exclusions = ("investment bank", "broker", "non-bank", "nbfi", "mutual fund", "leasing", "financial inst")
    if any(ex in sub_low for ex in non_bank_exclusions):
        return False
    if sub_low:
        if re.search(r"\bbanks?\b", sub_low):
            return True
        if sub_low in ("general insurance", "life insurance", "insurance"):
            return False
    if any(ex in f"{sec_low} {ind_low}" for ex in non_bank_exclusions):
        return False
    return bool(
        re.search(r"\bbanks?\b", sec_low)
        or "major banks" in ind_low
        or "regional banks" in ind_low
    )


def _clean_finite(val: float | None) -> float | None:
    if val is None or not is_finite_number(val):
        return None
    return float(val)


def compute_regulatory_profile(
    close: float,
    raw_category: str | None,
    audited_eps: float | None,
    ttm_eps: float | None,
    sector: str | None = None,
    industry: str | None = None,
    sub_sector: str | None = None,
    *,
    pb_ratio: float | None = None,
    headline_nav: float | None = None,
    bank_npl_pct: float | None = None,
    bank_provision_shortfall: bool | None = None,
    bank_provision_deferral: bool | None = None,
    bank_crar_adequate: bool | None = None,
    bank_paid_up_capital_cr: float | None = None,
    going_concern_qualified: bool | None = None,
    operations_suspended: bool | None = None,
    is_intraday_price: bool = False,
    as_of: date | None = None,
    dividend_year_end: date | None = None,
) -> RegulatoryProfile:
    """Compute effective-dated DSE/BSEC/Bangladesh Bank regulatory constraints safely (zero NoneType format errors)."""
    if not is_finite_number(close) or close <= 0:
        raise ValueError(f"close must be finite and positive; got {close!r}")

    # Only the current margin rule book is available. Do not backcast it.
    if as_of is not None and as_of < date(2026, 8, 20):
        return RegulatoryProfile(
            category=parse_market_category(raw_category), margin_eligible_by_category=False,
            settlement_cycle="Unverified", audited_eps=audited_eps, ttm_eps=ttm_eps,
            audited_pe_live=None, ttm_pe_live=None, pe40_audited_ceiling=None,
            pe40_ttm_ceiling=None, distance_to_margin_cliff_pct=None,
            margin_disqualified_now=False, statutory_margin_rule="Historical rules unavailable",
            diagnostics=(Diagnostic(code="RULES_UNVERIFIED", severity=DiagnosticSeverity.WARNING,
                                    message="No verified rule set for this date."),),
        )
    apply_capital_rule = dividend_year_end is None or dividend_year_end >= date(2026, 12, 31)
    aud_eps = _clean_finite(audited_eps)
    t_eps = _clean_finite(ttm_eps)
    nav = _clean_finite(headline_nav)
    pb_in = _clean_finite(pb_ratio)
    pb_raw = (close / nav) if (nav is not None and nav > 0) else (pb_in if (pb_in is not None and pb_in > 0) else None)
    pb_live = round(pb_raw, 2) if (pb_raw is not None and pb_raw > 0) else None

    cat = parse_market_category(raw_category)
    diagnostics: list[Diagnostic] = []
    caveats: list[str] = [
        "DSE retail OMS platforms generally do not offer guaranteed server-side trailing stop-loss orders; execute exits via limit orders.",
        "DSE main-board trades settle on a T+2 cycle (Category Z settles on T+3 with cash-netting restrictions and zero margin financing).",
    ]
    if is_intraday_price:
        caveats.append(
            "Statutory BSEC Margin Rules P/E and P/B tests are evaluated officially on closing prices; intraday margin-cliff readings are provisional."
        )

    margin_eligible_by_cat = cat in (MarketCategory.A, MarketCategory.B)
    settlement = "T+3 (Cash/No-Netting)" if cat == MarketCategory.Z else "T+2"

    if cat == MarketCategory.B:
        caveats.append(
            "Category B status (<10% cash dividend): lower institutional mandate eligibility and sensitive to BSEC Margin Rules (Aug 2026 amendments)."
        )
    elif cat in (MarketCategory.Z, MarketCategory.N, MarketCategory.G):
        diagnostics.append(
            Diagnostic(
                code="NON_MARGINABLE_CATEGORY",
                severity=DiagnosticSeverity.WARNING,
                message=f"Category {cat.value} shares are strictly excluded from BSEC margin financing (Margin Rules, Rule 10).",
            )
        )
    elif cat == MarketCategory.UNKNOWN:
        diagnostics.append(
            Diagnostic(
                code="MARKET_CATEGORY_UNVERIFIED",
                severity=DiagnosticSeverity.WARNING,
                message="DSE Market Category (A/B/Z) is unverified in memory; verify category before sizing.",
                remediation="Run `dse-trade enrich <TICKER> --market-category <A|B|Z>` after checking DSE/LankaBD.",
            )
        )

    # Exact Decimal boundary comparisons so 18.80 / 0.47 == 40.00x and 2.10 / 0.70 == 3.00x are NEVER misclassified (M4-01)
    close_d = _dec(close)
    aud_eps_d = _dec(aud_eps) if (aud_eps is not None and aud_eps > 0) else None
    t_eps_d = _dec(t_eps) if (t_eps is not None and t_eps > 0) else None
    nav_d = _dec(nav) if (nav is not None and nav > 0) else None

    audited_pe_raw = (close / aud_eps) if (aud_eps is not None and aud_eps > 0) else None
    ttm_pe_raw = (close / t_eps) if (t_eps is not None and t_eps > 0) else None
    audited_pe = round(audited_pe_raw, 2) if audited_pe_raw is not None else None
    ttm_pe = round(ttm_pe_raw, 2) if ttm_pe_raw is not None else None
    pe40_aud = round(float(aud_eps_d * Decimal("40")), 2) if aud_eps_d is not None else None
    pe40_ttm = round(float(t_eps_d * Decimal("40")), 2) if t_eps_d is not None else None

    sub_low = (sub_sector or "").strip().lower()
    ind_low = (industry or "").strip().lower()
    sec_low = (sector or "").strip().lower()
    is_life_insurer = _is_life_insurer_text(sub_low, ind_low, sec_low)

    margin_disq_now = cat in (MarketCategory.Z, MarketCategory.N, MarketCategory.G)
    if going_concern_qualified is True or operations_suspended is True:
        margin_disq_now = True
        diagnostics.append(
            Diagnostic(
                code="REGULATORY_MARGIN_DISQUALIFIED",
                severity=DiagnosticSeverity.CRITICAL,
                message="Going-concern audit qualification or suspended operations disqualify margin financing under BSEC Margin Rules.",
            )
        )

    statutory_ceiling: float | None = None
    life_pb3_ceiling: float | None = None
    statutory_rule = "BSEC Consolidated Margin Rules (Aug 2026 amendments): Trailing 4Q (TTM) P/E <= 40x"

    if is_life_insurer:
        statutory_rule = "BSEC Consolidated Margin Rules (Aug 2026 amendments): Listed Life Insurer P/B <= 3.0x & positive NAV"
        if nav is not None and nav <= 0:
            margin_disq_now = True
            diagnostics.append(
                Diagnostic(
                    code="NEGATIVE_NAV_NO_MARGIN",
                    severity=DiagnosticSeverity.CRITICAL,
                    message=f"Negative/zero NAV (৳{nav:.2f}) disqualifies this life insurer from BSEC margin financing.",
                )
            )
        elif nav_d is not None:
            life_pb3_ceiling = round(float(nav_d * Decimal("3")), 2)
            statutory_ceiling = life_pb3_ceiling
        else:
            # Missing verified headline NAV MUST emit STATUTORY_LIFE_NAV_UNVERIFIED even if a third-party P/B is supplied (B4-05)
            diagnostics.append(
                Diagnostic(
                    code="STATUTORY_LIFE_NAV_UNVERIFIED",
                    severity=DiagnosticSeverity.WARNING,
                    message="Life insurer headline NAV is unavailable; statutory positive-NAV & 3.0x P/B margin eligibility cannot be independently verified.",
                )
            )

        life_pb_exceeded = (
            (nav_d is not None and close_d > nav_d * Decimal("3"))
            or (nav_d is None and pb_in is not None and _dec(pb_in) > Decimal("3"))
        )
        if life_pb_exceeded:
            margin_disq_now = True
            ceil_txt = f" (ceiling ৳{life_pb3_ceiling:.2f})" if life_pb3_ceiling is not None else ""
            pb_disp = pb_raw if pb_raw is not None else (pb_in or 0.0)
            diagnostics.append(
                Diagnostic(
                    code="LIFE_INSURER_PB3_MARGIN_CUTOFF_BREACHED",
                    severity=DiagnosticSeverity.CRITICAL,
                    message=f"Life insurer P/B ({pb_disp:.2f}x) exceeds BSEC's 3.0x statutory margin cap{ceil_txt}.",
                )
            )
    else:
        # Statutory equity test: Trailing 4-quarter (TTM) EPS <= 40x (exact Decimal check, never promote audited EPS!)
        statutory_ceiling = pe40_ttm
        ttm_exceeded = t_eps_d is not None and close_d > t_eps_d * Decimal("40")
        aud_exceeded = aud_eps_d is not None and close_d > aud_eps_d * Decimal("40")
        if t_eps is not None and t_eps <= 0:
            margin_disq_now = True
            diagnostics.append(
                Diagnostic(
                    code="NEGATIVE_EPS_NO_MARGIN",
                    severity=DiagnosticSeverity.WARNING,
                    message="Non-positive trailing 4Q EPS disqualifies the stock from BSEC margin financing.",
                )
            )
        elif ttm_exceeded:
            margin_disq_now = True
            ceil_s = f"৳{pe40_ttm:.2f}" if pe40_ttm is not None else "unavailable"
            diagnostics.append(
                Diagnostic(
                    code="PE40_TTM_MARGIN_CUTOFF_BREACHED",
                    severity=DiagnosticSeverity.CRITICAL,
                    message=(
                        f"Trailing 4Q P/E ({ttm_pe_raw:.2f}x) exceeds BSEC's 40x statutory margin cap "
                        f"(TTM ceiling {ceil_s}). Margin eligibility is suspended."
                    ),
                )
            )
        elif t_eps is None:
            diagnostics.append(
                Diagnostic(
                    code="STATUTORY_TTM_EPS_UNVERIFIED",
                    severity=DiagnosticSeverity.WARNING,
                    message="Trailing 4-quarter (TTM) EPS is unavailable; statutory BSEC 40x P/E margin eligibility is unverified.",
                )
            )
            if aud_eps is not None and aud_eps <= 0:
                margin_disq_now = True
                diagnostics.append(
                    Diagnostic(
                        code="NEGATIVE_EPS_NO_MARGIN",
                        severity=DiagnosticSeverity.WARNING,
                        message="Non-positive audited EPS (with TTM EPS unavailable) disqualifies margin financing.",
                    )
                )

        # Conservative internal audited P/E=40x warning (exact Decimal check, safe when TTM EPS is None!)
        if aud_exceeded and not ttm_exceeded:
            ttm_note = (
                f", though statutory BSEC TTM 40x ceiling is ৳{pe40_ttm:.2f} (TTM P/E {ttm_pe:.2f}x)"
                if (pe40_ttm is not None and ttm_pe is not None)
                else " (statutory TTM EPS unavailable)"
            )
            aud_s = f"৳{pe40_aud:.2f}" if pe40_aud is not None else "n/a"
            diagnostics.append(
                Diagnostic(
                    code="AUDITED_PE40_CONSERVATIVE_CEILING_EXCEEDED",
                    severity=DiagnosticSeverity.WARNING,
                    message=f"Audited FY P/E ({audited_pe_raw:.2f}x) exceeds 40x conservative valuation cap ({aud_s}){ttm_note}.",
                )
            )

    dist_cliff = round((statutory_ceiling / close - 1.0) * 100.0, 2) if (statutory_ceiling and statutory_ceiling > 0) else None
    if (
        not margin_disq_now
        and cat not in (MarketCategory.Z, MarketCategory.N, MarketCategory.G)
        and statutory_ceiling is not None
        and dist_cliff is not None
        and 0.0 <= dist_cliff <= 22.0
    ):
        aud_note = (
            f" (conservative Audited 40x valuation cap sits earlier at ৳{pe40_aud:.2f})"
            if (not is_life_insurer and pe40_aud is not None and close < pe40_aud < statutory_ceiling)
            else ""
        )
        diagnostics.append(
            Diagnostic(
                code="APPROACHING_PE40_MARGIN_CLIFF",
                severity=DiagnosticSeverity.WARNING,
                message=(
                    f"Only {dist_cliff:+.1f}% below statutory BSEC margin ceiling (৳{statutory_ceiling:.2f}){aud_note}. "
                    "Front-run scale-out limit orders below this resistance zone."
                ),
            )
        )

    # Commercial Bank Check ONLY (never Investment Banks/Brokers like ICB, NBFIs, or Mutual Funds; resilient to aliases — B4-05)
    is_commercial_bank = _is_commercial_bank_text(sub_low, ind_low, sec_low)

    bank_cliff_risk: str | None = None
    bank_div_eligible: bool | None = None
    clean_npl = _clean_finite(bank_npl_pct)
    if clean_npl is not None and (clean_npl < 0.0 or clean_npl > 100.0):
        clean_npl = None  # Reject impossible negative or >100% NPL

    if is_commercial_bank:
        explicit_ban = False
        if bank_npl_pct is not None and clean_npl is None:
            # Invalid/out-of-range NPL is UNVERIFIED (None unless another verified ban applies), NEVER falsely verified banned (M4-02)
            bank_cliff_risk = "INVALID NPL INPUT — VERIFICATION REQUIRED"
            diagnostics.append(
                Diagnostic(
                    code="BANK_NPL_UNVERIFIED",
                    severity=DiagnosticSeverity.CRITICAL,
                    message=f"Invalid/out-of-range bank NPL value ({bank_npl_pct!r}); treat as unverified until corrected.",
                )
            )
        elif clean_npl is None:
            bank_cliff_risk = "UNVERIFIED — MANDATORY NPL CHECK REQUIRED (BB DOS-01 10% limit)"
            diagnostics.append(
                Diagnostic(
                    code="BANK_NPL_UNVERIFIED",
                    severity=DiagnosticSeverity.CRITICAL,
                    message="Commercial bank missing verified NPL %. Check latest classified loan/investment ratio vs Bangladesh Bank's 10% hard cash-dividend limit (DOS Circular 01, Mar 2025).",
                    remediation="Run `dse-trade enrich <TICKER> --bank-npl <pct>` after verifying latest quarterly/annual report.",
                )
            )
        elif _dec(clean_npl) > Decimal("10"):  # Strict > 10.0% per BB DOS Circular 01 ("must not exceed 10%")
            bank_cliff_risk = f"BREACHED ({clean_npl:.2f}% > 10.00% BB DOS-01 cash-dividend ban)"
            explicit_ban = True
            diagnostics.append(
                Diagnostic(
                    code="BANK_NPL_CLIFF_BREACHED",
                    severity=DiagnosticSeverity.CRITICAL,
                    message=f"Classified loan ratio {clean_npl:.2f}% exceeds Bangladesh Bank's 10.00% hard cash-dividend ban (DOS Circular 01, 13 Mar 2025).",
                )
            )
        elif clean_npl >= 8.0:
            bank_cliff_risk = f"CAUTION ({clean_npl:.2f}% near 10.00% BB limit — verify provisioning/CRAR & cap sizing)"
            diagnostics.append(
                Diagnostic(
                    code="BANK_NPL_NEAR_CLIFF",
                    severity=DiagnosticSeverity.WARNING,
                    message=f"NPL {clean_npl:.2f}% sits in the 8–10% caution band near Bangladesh Bank's 10.00% cash-dividend limit.",
                )
            )
        else:
            bank_cliff_risk = f"NPL_OK ({clean_npl:.2f}% <= 10.00%; verify provisioning, CRAR & FY2026 Tk 2,000 Cr paid-up capital)"

        # Additional Bangladesh Bank DOS-01 (Mar 2025) & SPCD-06 (May 2026) dividend restrictions
        if bank_provision_shortfall is True or bank_provision_deferral is True:
            explicit_ban = True
            diagnostics.append(
                Diagnostic(
                    code="BANK_PROVISION_DIVIDEND_BAN",
                    severity=DiagnosticSeverity.CRITICAL,
                    message="Bank has provisioning shortfall or deferral — cash dividend restricted under BB DOS Circular 01 (Mar 2025).",
                )
            )
        if bank_crar_adequate is False:
            explicit_ban = True
            diagnostics.append(
                Diagnostic(
                    code="BANK_CAPITAL_ADEQUACY_DEFICIT",
                    severity=DiagnosticSeverity.CRITICAL,
                    message="Bank fails post-dividend CRAR/Tier-1 capital adequacy — dividend restricted under BB DOS Circular 01 (Mar 2025).",
                )
            )
        clean_paidup = _clean_finite(bank_paid_up_capital_cr)
        if apply_capital_rule and clean_paidup is not None and clean_paidup < BB_BANK_PAIDUP_CASH_DIV_MIN_CR:
            explicit_ban = True
            diagnostics.append(
                Diagnostic(
                    code="BANK_FY2026_PAIDUP_CASH_DIV_BAN",
                    severity=DiagnosticSeverity.WARNING,
                    message=(
                        f"Paid-up capital (৳{clean_paidup:,.0f} Cr) is below ৳2,000 Cr — barred from FY2026+ cash dividends "
                        "under Bangladesh Bank SPCD Circular 06 (23 May 2026)."
                    ),
                )
            )

        # Bank dividend eligibility is ONLY True when EVERY statutory prerequisite is explicitly verified clean (B06)
        all_prereqs_verified = (
            clean_npl is not None
            and bank_provision_shortfall is False
            and bank_provision_deferral is False
            and bank_crar_adequate is True
            and (not apply_capital_rule or clean_paidup is not None)
        )
        if explicit_ban:
            bank_div_eligible = False
        elif all_prereqs_verified:
            bank_div_eligible = True
        else:
            bank_div_eligible = None
            if clean_npl is not None and clean_npl <= BB_BANK_NPL_DIVIDEND_BAN_PCT:
                diagnostics.append(
                    Diagnostic(
                        code="BANK_DIVIDEND_PREREQS_UNVERIFIED",
                        severity=DiagnosticSeverity.WARNING,
                        message=(
                            "Bank provisioning shortfall/deferral, post-dividend CRAR, or Tk 2,000 Cr paid-up capital "
                            "is unverified; cash-dividend eligibility remains UNKNOWN."
                        ),
                    )
                )

        caveats.append(
            "Bangladesh Bank SPCD Circular 06 (23 May 2026): from FY ending 31 Dec 2026 onward, banks need >= Tk 2,000 Cr paid-up capital for cash dividends and cash payout is capped at 50% of total declared dividend."
        )

    return RegulatoryProfile(
        category=cat,
        margin_eligible_by_category=margin_eligible_by_cat,
        settlement_cycle=settlement,
        audited_eps=aud_eps,
        ttm_eps=t_eps,
        audited_pe_live=audited_pe,
        ttm_pe_live=ttm_pe,
        pe40_audited_ceiling=pe40_aud,
        pe40_ttm_ceiling=pe40_ttm,
        distance_to_margin_cliff_pct=dist_cliff,
        margin_disqualified_now=margin_disq_now,
        statutory_margin_ceiling=statutory_ceiling,
        statutory_margin_rule=statutory_rule,
        pb_live=pb_live,
        life_insurer_pb3_ceiling=life_pb3_ceiling,
        bank_npl_pct=clean_npl,
        bank_npl_cliff_risk=bank_cliff_risk,
        bank_dividend_eligible=bank_div_eligible,
        caveats=tuple(caveats),
        diagnostics=tuple(diagnostics),
    )
