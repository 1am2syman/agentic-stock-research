"""Assess financial evidence separately from the technical entry decision."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta
import math
from pathlib import Path
import re

from ..contracts import AnalysisBundle, ForensicLedger, is_forensic_verified
from ..storage.memory import MemoryStore, compute_period_end


@dataclass(frozen=True)
class Assessment:
    quality: str
    reasons: list[str]


def number(value: object) -> float | None:
    try:
        n = float(str(value))
    except (ValueError, TypeError):
        return None
    return n if math.isfinite(n) else None


def dated_filing(root: Path, ticker: str, day: date, hurdle: float) -> ForensicLedger | None:
    ledger = MemoryStore(root).load_forensic(ticker)
    if (
        not ledger
        or ledger.ticker != ticker
        or not is_forensic_verified(ledger)
        or not ledger.filing_published_date
    ):
        return None
    published = date.fromisoformat(ledger.filing_published_date)
    end = compute_period_end(ledger.latest_filing_period, ledger.fiscal_year_end_month or 12)
    if not end or published < end or published > day or published < day - timedelta(days=180):
        return None
    if not ledger.updated_at or date.fromisoformat(ledger.updated_at[:10]) > day:
        return None
    return replace(ledger, tbill_hurdle_pct=hurdle)


def revaluation_pct(raw: dict) -> float | None:
    remark = str(raw.get("Remark") or "")
    reserves = number(raw.get("ReserveAndSurplusMN"))
    match = re.search(r"Tk\.?\s*([0-9,]+(?:\.[0-9]+)?)\s*Revaluation", remark, re.I)
    if not match:
        match = re.search(r"Revaluation[^0-9]*Tk\.?\s*([0-9,]+(?:\.[0-9]+)?)", remark, re.I)
    if not match or not reserves or reserves <= 0:
        return None
    return float(match.group(1).replace(",", "")) / 1e6 / reserves * 100


def assess(row: dict, bundle: AnalysisBundle, hurdle: float) -> Assessment:
    unknown, rejected, caution = [], [], []
    ledger = bundle.forensic
    if not is_forensic_verified(ledger):
        unknown.append("A recent verified filing with a publication date is required")
    if ledger and (
        ledger.fundamental_verdict.strip().upper()
        in {"AVOID", "WEAK_MOMENTUM_ONLY", "DISTRESSED", "DISQUALIFIED"}
        or ledger.going_concern_qualified
        or ledger.operations_suspended
    ):
        rejected.append("Primary filing fails the investment quality check")
    if ledger:
        if ledger.fundamental_verdict.strip().upper() == "WATCHLIST":
            caution.append("Filing review supports watchlist only")
        if ledger.going_concern_qualified is None or ledger.operations_suspended is None:
            unknown.append("Audit opinion or operating status needs confirmation")
        if ledger.roe_annualized_pct is None:
            unknown.append("Filing return on equity is missing")
        elif ledger.roe_annualized_pct < hurdle:
            caution.append("Return on equity is below the Treasury hurdle")
    codes = {item.code for item in bundle.diagnostics}
    for code, reason in {
        "BANK_NPL_UNVERIFIED": "Bank bad-loan ratio is unverified",
        "BANK_DIVIDEND_PREREQS_UNVERIFIED": "Bank provisions or capital are unverified",
        "MARKET_CATEGORY_UNVERIFIED": "Market category is unknown",
        "RULES_UNVERIFIED": "Historical rules are unavailable",
        "MYOPIA_SHORT_SHAREHOLDING_WINDOW": "Fewer than 12 ownership disclosures",
        "MYOPIA_MISSING_SHAREHOLDING": "Missing ownership disclosures",
        "OHLCV_HISTORY_STALE": "Stale price history",
    }.items():
        if code in codes:
            unknown.append(reason)
    if bundle.regulatory.bank_dividend_eligible is False:
        rejected.append("Bank cash dividend restrictions apply")
    if "BANK_NPL_NEAR_CLIFF" in codes:
        caution.append("Bank bad loans are close to the dividend limit")
    if "SPONSOR_SELLING_DETECTED" in codes:
        caution.append("Sponsor ownership fell from its peak")
    if "INSTITUTIONAL_EXODUS_DETECTED" in codes:
        caution.append("Institutional ownership fell sharply")
    if row.get("sector") == "Bank" and bundle.regulatory.bank_dividend_eligible is None:
        unknown.append("Dividend eligibility is unknown")
    if row.get("sector") not in {"Bank", "Financial Inst", "Financial Institutions", "Insurance"}:
        for key, label, threshold, upper in (
            ("debt_to_equity", "Debt to equity", 0.5, True),
            ("net_debt_ebitda", "Net debt to EBITDA", 2.5, True),
            ("current_ratio", "Current ratio", 1.1, False),
            ("fcf_yld_pct", "Free cash flow yield", 0, False),
            ("return_on_invested_capital", "Return on invested capital", hurdle, False),
        ):
            value = number(row.get(key))
            if value is None:
                unknown.append(label + " is missing")
            elif value > threshold if upper else value < threshold:
                caution.append(f"{label} {value:.2f} fails the {threshold:g} threshold")
        operating = number(row.get("operating_margin"))
        net = number(row.get("net_margin"))
        if operating is not None and net is not None and net > max(5, operating * 1.25):
            caution.append("Earnings depend on non-operating income")
    if (number(row.get("revaluation_pct")) or 0) >= 20:
        caution.append("Revaluation represents at least 20% of reserves")
    if row.get("audit_flag") and str(row["audit_flag"]) not in {"nan", "Clean", "CLEAN"}:
        caution.append("Review the auditor’s comments")
    cash, eps = number(row.get("nocfps")), number(row.get("last_fy_eps"))
    if cash is not None and (cash < 0 or (eps and eps > 0 and cash < 0.6 * eps)):
        caution.append("Operating cash flow is weak relative to earnings")
    if (number(row.get("tcr20")) or 0) < 1.5:
        caution.append("Average daily turnover is below Tk 1.5 crore")
    quality = "REJECTED" if rejected else "UNVERIFIED" if unknown else "CAUTION" if caution else "VERIFIED"
    return Assessment(quality, rejected + unknown + caution)
