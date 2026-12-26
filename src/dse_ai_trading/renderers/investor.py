"""Dynamic investor HTML dashboard and synced Markdown renderer for DSE research runs.

Reads ``<workdir>/reports/research.json`` and writes:
- ``<workdir>/web/index.html`` (self-contained offline HTML, zero external dependencies)
- ``<workdir>/reports/investor.md`` (synced Markdown summary)
"""

from __future__ import annotations

import html
import json
import math
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import quote

DEFAULT_MODEL_BUDGET_BDT = 1_000_000
LOW_RANGE_SAMPLE_THRESHOLD = 15

ALLOWED_QUALITIES = frozenset({"VERIFIED", "CAUTION", "REJECTED", "UNVERIFIED"})
ALLOWED_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"})

CANONICAL_SLEEVE_ORDER: tuple[str, ...] = (
    "dividend",
    "growth",
    "buy_zone",
    "breakout",
    "post_div",
    "multibagger",
    "sector_rotation",
)

SLEEVE_LABELS: dict[str, str] = {
    "dividend": "Dividend Income",
    "dividends": "Dividend Income",
    "dividend_income": "Dividend Income",
    "income": "Dividend Income",
    "growth": "Growth & Trend",
    "capital_gain": "Growth & Trend",
    "growth_momentum": "Growth & Trend",
    "buy_zone": "Buy Zones",
    "buy_zones": "Buy Zones",
    "range": "Buy Zones",
    "breakout": "Base Breakouts",
    "breakouts": "Base Breakouts",
    "base_breakout": "Base Breakouts",
    "post_div": "Post-Dividend Timing",
    "post_dividend": "Post-Dividend Timing",
    "multibagger": "Multi-Baggers",
    "multi_bagger": "Multi-Baggers",
    "multi_baggers": "Multi-Baggers",
    "sector_rotation": "Sector Rotation",
}

SLEEVE_DESCRIPTIONS: dict[str, str] = {
    "sector_rotation": "Exploratory weekly catch-up watchlist. Compare remaining upside with downside to support.",
    "dividend": "Cash-dividend candidates evaluated against the 1-year Treasury bill hurdle and balance-sheet safety.",
    "growth": "Earnings-growth and trend candidates filtered for solvency and quality checks.",
    "buy_zone": "Range-floor entry candidates with explicit sample-size honesty checks.",
    "breakout": "Base breakouts and pullback retests with individual evidence checks.",
    "post_div": "Post-dividend entry timing candidates evaluated for ex-dividend stabilization.",
    "multibagger": "Long-horizon compounding candidates screened for solvency and valuation discipline.",
}


class InvestorRenderResult(NamedTuple):
    """Paths written by :func:`render_investor`."""

    html_path: Path
    markdown_path: Path


@dataclass(frozen=True)
class CandidateRecord:
    """Normalized candidate row from ``reports/research.json``."""

    cid: int
    scores: dict[str, float]
    ticker: str
    sector: str
    price: float | None
    sleeves: tuple[str, ...]
    quality: str
    reasons: tuple[str, ...]
    timing: str
    stop: float | None
    targets: tuple[float, ...]
    base_yield_pct: float | None
    debt_to_equity: float | None
    range_n: int | None
    score: float | None
    notes: tuple[str, ...]
    charts: tuple[str, ...]


@dataclass(frozen=True)
class PortfolioEntry:
    """Normalized model portfolio allocation row enriched with candidate metadata."""

    pid: int
    ticker: str
    weight_pct: float
    price: float | None
    sector: str
    quality: str
    sleeves: tuple[str, ...]
    timing: str
    stop: float | None
    targets: tuple[float, ...]
    base_yield_pct: float | None
    debt_to_equity: float | None
    range_n: int | None
    score: float | None
    reasons: tuple[str, ...]
    notes: tuple[str, ...]
    charts: tuple[str, ...]
    candidate_cid: int | None


@dataclass(frozen=True)
class SleeveInfo:
    """Normalized sleeve tab definition."""

    index: int
    key: str
    label: str
    description: str


@dataclass(frozen=True)
class ResearchPayload:
    """Validated and normalized research payload ready for HTML and Markdown rendering."""

    as_of: str
    tbill_pct: float | None
    candidates: tuple[CandidateRecord, ...]
    portfolio: tuple[PortfolioEntry, ...]
    backtests: tuple[tuple[str, str], ...]
    sleeves: tuple[SleeveInfo, ...]
    general_charts: tuple[str, ...]


def _coerce_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        f = float(value)
        return f if math.isfinite(f) else None
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        try:
            f = float(s)
        except ValueError:
            return None
        return f if math.isfinite(f) else None
    return None


def _coerce_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isfinite(value) and value.is_integer():
            return int(value)
        return None
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        try:
            return int(s)
        except ValueError:
            return None
    return None


def _coerce_str(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value).strip()


def _coerce_str_list(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        s = value.strip()
        return (s,) if s else ()
    if isinstance(value, (list, tuple)):
        out: list[str] = []
        for item in value:
            if item is None:
                continue
            s = str(item).strip()
            if s:
                out.append(s)
        return tuple(out)
    return ()


def _coerce_float_list(value: Any) -> tuple[float, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    out: list[float] = []
    for item in value:
        f = _coerce_float(item)
        if f is not None:
            out.append(f)
    return tuple(out)


def _normalize_quality(value: Any) -> str:
    s = _coerce_str(value, "UNVERIFIED").upper()
    if s in ALLOWED_QUALITIES:
        return s
    return "UNVERIFIED"


def _sleeve_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def _sleeve_canonical_id(raw_key: str) -> str:
    slug = _sleeve_slug(raw_key)
    if slug in SLEEVE_LABELS:
        return SLEEVE_LABELS[slug]
    return raw_key.strip() or "Other"


def _sleeve_label(raw_key: str) -> str:
    return _sleeve_canonical_id(raw_key)


def _sleeve_description(raw_key: str) -> str:
    slug = _sleeve_slug(raw_key)
    if slug in SLEEVE_DESCRIPTIONS:
        return SLEEVE_DESCRIPTIONS[slug]
    return f"Candidates assigned to the {raw_key.strip() or 'selected'} research sleeve."


def _discover_local_assets(
    assets_dir: Path,
    tickers: list[str],
) -> tuple[dict[str, list[str]], list[str]]:
    """Safely discover existing local chart images inside ``<workdir>/web/assets``."""
    per_ticker: dict[str, list[str]] = {t: [] for t in tickers}
    general: list[str] = []
    if not assets_dir.is_dir():
        return per_ticker, general

    resolved_root = assets_dir.resolve()
    files: list[Path] = []
    for entry in sorted(assets_dir.iterdir(), key=lambda p: p.name.lower()):
        if entry.suffix.lower() not in ALLOWED_IMAGE_SUFFIXES:
            continue
        try:
            resolved = entry.resolve()
            if not resolved.is_file():
                continue
            resolved.relative_to(resolved_root)
        except (OSError, ValueError):
            continue
        files.append(entry)

    # Precompute normalized tokens for candidate tickers (ignore non-identifier tickers)
    ticker_matchers: list[tuple[str, str]] = []
    for t in tickers:
        norm = t.strip().upper()
        if norm and any(ch.isalnum() for ch in norm):
            ticker_matchers.append((t, norm))

    for file_path in files:
        fname = file_path.name
        stem_upper = file_path.stem.upper()
        tokens_amp = set(tok for tok in re.split(r"[^A-Z0-9&]+", stem_upper) if tok)
        tokens_alnum = set(tok for tok in re.split(r"[^A-Z0-9]+", stem_upper) if tok)
        matched_any = False
        for raw_ticker, norm in ticker_matchers:
            if stem_upper == norm or norm in tokens_amp or norm in tokens_alnum:
                per_ticker[raw_ticker].append(fname)
                matched_any = True
        if not matched_any:
            general.append(fname)

    return per_ticker, general


def load_research_payload(workdir: Path | str) -> ResearchPayload:
    """Read and normalize ``<workdir>/reports/research.json`` plus optional local chart assets."""
    root_dir = Path(workdir)
    research_path = root_dir / "reports" / "research.json"
    if not research_path.is_file():
        raise FileNotFoundError(f"Missing research payload: {research_path}")

    try:
        raw = json.loads(research_path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise ValueError(f"Cannot load research report: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError("reports/research.json root must be a JSON object")

    as_of = _coerce_str(raw.get("as_of"), "Unspecified")
    tbill_pct = _coerce_float(raw.get("tbill_pct"))

    raw_candidates = raw.get("candidates")
    if raw_candidates is None:
        raw_candidates = []
    if not isinstance(raw_candidates, list):
        raise ValueError("reports/research.json 'candidates' must be a list")

    raw_portfolio = raw.get("portfolio")
    if raw_portfolio is None:
        raw_portfolio = []
    if not isinstance(raw_portfolio, list):
        raise ValueError("reports/research.json 'portfolio' must be a list")

    raw_backtests = raw.get("backtests")
    if raw_backtests is None:
        raw_backtests = {}
    if not isinstance(raw_backtests, dict):
        raise ValueError("reports/research.json 'backtests' must be an object")

    # Collect tickers first for optional local asset discovery
    all_tickers: list[str] = []
    seen_tickers: set[str] = set()
    for item in raw_candidates:
        if isinstance(item, dict):
            t = _coerce_str(item.get("ticker"))
            if t and t not in seen_tickers:
                all_tickers.append(t)
                seen_tickers.add(t)
    for item in raw_portfolio:
        if isinstance(item, dict):
            t = _coerce_str(item.get("ticker"))
            if t and t not in seen_tickers:
                all_tickers.append(t)
                seen_tickers.add(t)

    assets_dir = root_dir / "web" / "assets"
    ticker_charts, general_charts = _discover_local_assets(assets_dir, all_tickers)

    candidates: list[CandidateRecord] = []
    cand_by_ticker: dict[str, CandidateRecord] = {}
    sleeve_keys_seen: list[str] = []
    sleeve_id_to_raw: dict[str, str] = {}

    for idx, item in enumerate(raw_candidates):
        if not isinstance(item, dict):
            continue
        ticker = _coerce_str(item.get("ticker"), f"TICKER-{idx + 1}")
        raw_sleeves = _coerce_str_list(item.get("sleeves"))
        norm_sleeves: list[str] = []
        seen_c_sleeves: set[str] = set()
        for sl in raw_sleeves:
            cid_key = _sleeve_canonical_id(sl)
            if cid_key not in sleeve_id_to_raw:
                sleeve_id_to_raw[cid_key] = sl
                sleeve_keys_seen.append(cid_key)
            if cid_key not in seen_c_sleeves:
                seen_c_sleeves.add(cid_key)
                norm_sleeves.append(cid_key)

        raw_scores = item.get("scores")
        scores = {
            _sleeve_canonical_id(k): score
            for k, value in raw_scores.items()
            if isinstance(k, str) and (score := _coerce_float(value)) is not None
        } if isinstance(raw_scores, dict) else {}
        rec = CandidateRecord(
            cid=len(candidates), scores=scores,
            ticker=ticker,
            sector=_coerce_str(item.get("sector"), "Unclassified"),
            price=_coerce_float(item.get("price")),
            sleeves=tuple(norm_sleeves),
            quality=_normalize_quality(item.get("quality")),
            reasons=_coerce_str_list(item.get("reasons")),
            timing=_coerce_str(item.get("timing"), ""),
            stop=_coerce_float(item.get("stop")),
            targets=_coerce_float_list(item.get("targets")),
            base_yield_pct=_coerce_float(item.get("base_yield_pct")),
            debt_to_equity=_coerce_float(item.get("debt_to_equity")),
            range_n=_coerce_int(item.get("range_n")),
            score=_coerce_float(item.get("score")),
            notes=_coerce_str_list(item.get("notes")),
            charts=tuple(ticker_charts.get(ticker, ())),
        )
        candidates.append(rec)
        if ticker not in cand_by_ticker:
            cand_by_ticker[ticker] = rec

    # Stable sleeve ordering: canonical sleeves first, then any custom sleeves in encounter order
    canonical_rank = {SLEEVE_LABELS[slug]: i for i, slug in enumerate(CANONICAL_SLEEVE_ORDER)}
    ordered_sleeve_keys = sorted(
        sleeve_keys_seen,
        key=lambda k: (canonical_rank.get(k, len(CANONICAL_SLEEVE_ORDER)), sleeve_keys_seen.index(k)),
    )
    sleeves_info = tuple(
        SleeveInfo(
            index=i,
            key=key,
            label=key,
            description=_sleeve_description(sleeve_id_to_raw[key]),
        )
        for i, key in enumerate(ordered_sleeve_keys)
    )

    portfolio: list[PortfolioEntry] = []
    for idx, item in enumerate(raw_portfolio):
        if not isinstance(item, dict):
            continue
        ticker = _coerce_str(item.get("ticker"), f"ALLOC-{idx + 1}")
        weight_pct = _coerce_float(item.get("weight_pct"))
        if weight_pct is None or weight_pct < 0:
            weight_pct = 0.0
        cand = cand_by_ticker.get(ticker)
        row_price = _coerce_float(item.get("price"))
        if row_price is None and cand is not None:
            row_price = cand.price

        portfolio.append(
            PortfolioEntry(
                pid=len(portfolio),
                ticker=ticker,
                weight_pct=weight_pct,
                price=row_price,
                sector=cand.sector if cand else "Unclassified",
                quality=cand.quality if cand else "UNVERIFIED",
                sleeves=cand.sleeves if cand else (),
                timing=cand.timing if cand else "",
                stop=cand.stop if cand else None,
                targets=cand.targets if cand else (),
                base_yield_pct=cand.base_yield_pct if cand else None,
                debt_to_equity=cand.debt_to_equity if cand else None,
                range_n=cand.range_n if cand else None,
                score=cand.score if cand else None,
                reasons=cand.reasons if cand else (),
                notes=cand.notes if cand else (),
                charts=cand.charts if cand else tuple(ticker_charts.get(ticker, ())),
                candidate_cid=cand.cid if cand else None,
            )
        )

    backtests: list[tuple[str, str]] = []
    for k, v in raw_backtests.items():
        name = _coerce_str(k)
        if not name:
            continue
        if isinstance(v, (dict, list)):
            summary = json.dumps(v, ensure_ascii=False, sort_keys=True)
        elif v is None:
            summary = "No summary provided."
        else:
            summary = str(v).strip()
        backtests.append((name, summary))

    return ResearchPayload(
        as_of=as_of,
        tbill_pct=tbill_pct,
        candidates=tuple(candidates),
        portfolio=tuple(portfolio),
        backtests=tuple(backtests),
        sleeves=sleeves_info,
        general_charts=tuple(general_charts),
    )


# ---------------------------------------------------------------------------
# Formatting & Escaping Helpers
# ---------------------------------------------------------------------------


def _h(value: Any) -> str:
    """Escape text for safe inclusion in HTML text nodes and double-quoted attributes."""
    return html.escape("" if value is None else str(value), quote=True)


def _safe_json_for_script(obj: Any) -> str:
    """Serialize JSON safely for embedding inside a <script type='application/json'> block."""
    dumped = json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return (
        dumped.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _md_text(value: Any) -> str:
    """Sanitize arbitrary text for Markdown prose without executing raw HTML."""
    s = "" if value is None else str(value)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = s.replace("<", "&lt;").replace(">", "&gt;")
    return s.strip()


def _md_cell(value: Any) -> str:
    """Sanitize arbitrary text for a single Markdown table cell."""
    s = _md_text(value)
    s = re.sub(r"\s+", " ", s)
    s = s.replace("|", "\\|")
    return s if s else "—"


def _fmt_num(val: float | None, decimals: int = 2, suffix: str = "") -> str:
    if val is None or not math.isfinite(val):
        return "—"
    return f"{val:,.{decimals}f}{suffix}"


def _fmt_price(val: float | None) -> str:
    if val is None or not math.isfinite(val):
        return "—"
    return f"Tk {val:,.2f}"


def _fmt_bdt_int(val: float) -> str:
    return f"Tk {round(val):,}"


def _fmt_targets(targets: tuple[float, ...]) -> str:
    if not targets:
        return "—"
    return " / ".join(f"{t:,.2f}" for t in targets)


def _fmt_range_n(range_n: int | None) -> str:
    if range_n is None:
        return "—"
    if range_n < LOW_RANGE_SAMPLE_THRESHOLD:
        return f"N={range_n} (low sample)"
    return f"N={range_n}"


def _asset_url(filename: str) -> str:
    return "assets/" + quote(filename, safe="")


def _quality_badge_class(quality: str) -> str:
    return {
        "VERIFIED": "b-green",
        "CAUTION": "b-amber",
        "REJECTED": "b-red",
        "UNVERIFIED": "b-gray",
    }.get(quality, "b-gray")


def _members(payload: ResearchPayload, sleeve: SleeveInfo) -> list[CandidateRecord]:
    rows = [replace(c, score=c.scores.get(sleeve.key, c.score))
            for c in payload.candidates if sleeve.key in c.sleeves]
    return sorted(rows, key=lambda c: -c.score if c.score is not None else math.inf)


def _quality_counts(candidates: tuple[CandidateRecord, ...]) -> dict[str, int]:
    counts = {"VERIFIED": 0, "CAUTION": 0, "UNVERIFIED": 0, "REJECTED": 0}
    for c in candidates:
        counts[c.quality] = counts.get(c.quality, 0) + 1
    return counts


def _compute_order_row(entry: PortfolioEntry, budget: float) -> dict[str, Any]:
    alloc_target = budget * (entry.weight_pct / 100.0)
    if entry.price is not None and entry.price > 0:
        shares = int(math.floor(alloc_target / entry.price))
        cost = shares * entry.price
    else:
        shares = 0
        cost = 0.0

    if entry.stop is not None and entry.price is not None and entry.price > 0 and entry.stop < entry.price:
        risk_bdt = shares * (entry.price - entry.stop)
        stop_dist_pct = ((entry.stop - entry.price) / entry.price) * 100.0
    else:
        risk_bdt = 0.0
        stop_dist_pct = None

    if entry.base_yield_pct is not None and cost > 0:
        div_yr = cost * (entry.base_yield_pct / 100.0)
    else:
        div_yr = None

    return {
        "shares": shares,
        "cost": cost,
        "risk_bdt": risk_bdt,
        "stop_dist_pct": stop_dist_pct,
        "div_yr": div_yr,
    }


# ---------------------------------------------------------------------------
# Synced Markdown Renderer
# ---------------------------------------------------------------------------


def render_investor_markdown(payload: ResearchPayload) -> str:
    """Render the synced Markdown report matching ``web/index.html`` and ``reports/research.json``."""
    q_counts = _quality_counts(payload.candidates)
    tbill_str = _fmt_num(payload.tbill_pct, 2, "%")
    total_wt = sum(p.weight_pct for p in payload.portfolio)

    lines: list[str] = [
        "# DSE Investor Research Report",
        "",
        f"- **As of:** {_md_text(payload.as_of)}",
        f"- **1-Year T-Bill Benchmark:** {tbill_str}",
        (
            f"- **Candidates Audited:** {len(payload.candidates)} "
            f"(Verified: {q_counts['VERIFIED']}, Caution: {q_counts['CAUTION']}, "
            f"Unverified: {q_counts['UNVERIFIED']}, Rejected: {q_counts['REJECTED']})"
        ),
        f"- **Model Portfolio Positions:** {len(payload.portfolio)} (Total Model Weight: {total_wt:.1f}%)",
        "- **Scope Notice:** Model allocations and research-only sizing. Contains no personal holdings, credentials, or trade journals.",
        "",
    ]

    # Section 1: Model Portfolio & Reference BDT Sizing
    lines.extend(["## Model Portfolio & Reference BDT Order Sizing", ""])
    if not payload.portfolio:
        lines.extend(
            [
                "No model portfolio allocations were generated for this research run.",
                "",
            ]
        )
    else:
        budget = float(DEFAULT_MODEL_BUDGET_BDT)
        total_cost = 0.0
        total_risk = 0.0
        total_div = 0.0
        yld_wt_sum = 0.0
        yld_wt_denom = 0.0
        sector_weights: dict[str, float] = {}
        rows_md: list[str] = []

        for entry in payload.portfolio:
            calc = _compute_order_row(entry, budget)
            total_cost += calc["cost"]
            total_risk += calc["risk_bdt"]
            if calc["div_yr"] is not None:
                total_div += calc["div_yr"]
            if entry.base_yield_pct is not None and entry.weight_pct > 0:
                yld_wt_sum += entry.base_yield_pct * entry.weight_pct
                yld_wt_denom += entry.weight_pct
            sector_weights[entry.sector] = sector_weights.get(entry.sector, 0.0) + entry.weight_pct

            div_str = _fmt_bdt_int(calc["div_yr"]) if calc["div_yr"] is not None else "—"
            risk_str = f"-{_fmt_bdt_int(calc['risk_bdt'])}" if calc["risk_bdt"] > 0 else "—"
            rows_md.append(
                "| "
                + " | ".join(
                    [
                        f"**{_md_cell(entry.ticker)}**",
                        _md_cell(entry.sector),
                        _md_cell(entry.quality),
                        f"{entry.weight_pct:.1f}%",
                        _fmt_price(entry.price),
                        f"{calc['shares']:,}" if calc["shares"] > 0 else "—",
                        _fmt_bdt_int(calc["cost"]) if calc["cost"] > 0 else "—",
                        _fmt_price(entry.stop),
                        risk_str,
                        _fmt_targets(entry.targets),
                        _fmt_num(entry.base_yield_pct, 2, "%"),
                        div_str,
                        _md_cell(entry.timing),
                    ]
                )
                + " |"
            )

        top_sector = max(sector_weights.items(), key=lambda kv: kv[1]) if sector_weights else ("—", 0.0)
        avg_yld_str = f"{(yld_wt_sum / yld_wt_denom):.2f}%" if yld_wt_denom > 0 else "—"
        unallocated_pct = max(0.0, 100.0 - total_wt)
        lines.extend(
            [
                f"Reference model budget: **{_fmt_bdt_int(budget)}** (whole-share floor sizing for model weights only).",
                "",
                f"- **Deployed Model Capital:** {_fmt_bdt_int(total_cost)} ({total_wt:.1f}% allocated, {unallocated_pct:.1f}% unallocated cash)",
                f"- **Weighted Base Yield (covered rows):** {avg_yld_str} (Est. Annual Dividends: {_fmt_bdt_int(total_div)})",
                f"- **Modeled Downside to Stops:** -{_fmt_bdt_int(total_risk)}",
                f"- **Largest Sector Weight:** {_md_text(top_sector[0])} ({top_sector[1]:.1f}%)",
                "",
                "| Ticker | Sector | Quality | Weight | Price | Est. Shares | Est. Cost | Stop | Risk to Stop | Targets | Base Yield | Est. Div/Yr | Timing |",
                "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- | ---: | ---: | :--- |",
                *rows_md,
                "",
            ]
        )

    # Section 2: Sleeves
    lines.extend(["## Investment Sleeves", ""])
    if not payload.sleeves:
        lines.extend(["No sleeves were populated in this research run.", ""])
    else:
        for sleeve in payload.sleeves:
            members = _members(payload, sleeve)
            lines.extend([f"### {_md_text(sleeve.label)}", ""])
            lines.append(_md_text(sleeve.description))
            lines.append("")
            rejected = [c for c in members if c.quality == "REJECTED"]
            if rejected:
                lines.append("**Rejected in This Sleeve:**")
                for rc in rejected:
                    reason_txt = "; ".join(_md_text(r) for r in rc.reasons) if rc.reasons else "Flagged during audit."
                    lines.append(f"- **{_md_text(rc.ticker)}:** {reason_txt}")
                lines.append("")
            lines.extend(
                [
                    "| Ticker | Sector | Quality | Price | Score | Base Yield | Debt/Eq | Range N | Timing | Stop | Targets |",
                    "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | :--- | :--- | ---: | :--- |",
                ]
            )
            for c in members:
                lines.append(
                    "| "
                    + " | ".join(
                        [
                            f"**{_md_cell(c.ticker)}**",
                            _md_cell(c.sector),
                            _md_cell(c.quality),
                            _fmt_price(c.price),
                            _fmt_num(c.score, 2),
                            _fmt_num(c.base_yield_pct, 2, "%"),
                            _fmt_num(c.debt_to_equity, 2, "x"),
                            _md_cell(_fmt_range_n(c.range_n)),
                            _md_cell(c.timing),
                            _fmt_price(c.stop),
                            _fmt_targets(c.targets),
                        ]
                    )
                    + " |"
                )
            lines.append("")

    # Section 3: Backtest Summaries
    lines.extend(["## Backtest Summaries", ""])
    if not payload.backtests:
        lines.extend(["No backtest summaries were included in this research run.", ""])
    else:
        lines.extend(
            [
                "| Strategy | Summary |",
                "| :--- | :--- |",
            ]
        )
        for strat, summary in payload.backtests:
            lines.append(f"| **{_md_cell(strat)}** | {_md_cell(summary)} |")
        lines.append("")

    if payload.general_charts:
        lines.append("**Local Overview Charts (`web/assets/`):**")
        for fname in payload.general_charts:
            lines.append(f"- `{_md_text(fname)}` (`../web/{_asset_url(fname)}`)")
        lines.append("")

    # Section 4: Per-Ticker Memos
    lines.extend(["## Per-Ticker Research Memos", ""])
    if not payload.candidates:
        lines.extend(["No candidate tickers were present in this research run.", ""])
    else:
        for c in payload.candidates:
            lines.append(f"### {_md_text(c.ticker)} — {_md_text(c.sector)} ({_md_text(c.quality)})")
            lines.append("")
            sleeves_str = ", ".join(_md_text(_sleeve_label(s)) for s in c.sleeves) if c.sleeves else "None"
            lines.append(
                f"- **Price:** {_fmt_price(c.price)} | **Score:** {_fmt_num(c.score, 2)} | "
                f"**Base Yield:** {_fmt_num(c.base_yield_pct, 2, '%')} | "
                f"**Debt/Equity:** {_fmt_num(c.debt_to_equity, 2, 'x')} | "
                f"**Range Sample:** {_md_text(_fmt_range_n(c.range_n))}"
            )
            lines.append(
                f"- **Sleeves:** {sleeves_str} | **Timing:** {_md_text(c.timing) or '—'} | "
                f"**Stop:** {_fmt_price(c.stop)} | **Targets:** {_fmt_targets(c.targets)}"
            )
            if c.reasons:
                lines.append("- **Audit Reasons:**")
                for reason in c.reasons:
                    lines.append(f"  - {_md_text(reason)}")
            if c.notes:
                lines.append("- **Notes:**")
                for note in c.notes:
                    lines.append(f"  - {_md_text(note)}")
            if c.charts:
                chart_refs = ", ".join(f"`{_md_text(ch)}`" for ch in c.charts)
                lines.append(f"- **Local Charts:** {chart_refs}")
            lines.append("")

    # Section 5: Complete Risk & Audit Ledger
    lines.extend(["## Complete Risk & Audit Ledger", ""])
    if not payload.candidates:
        lines.extend(["No candidates recorded in the audit ledger.", ""])
    else:
        lines.extend(
            [
                "| Ticker | Sector | Quality | Price | Score | Base Yield | Debt/Eq | Range N | Sleeves | Audit Reasons |",
                "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | :--- | :--- | :--- |",
            ]
        )
        for c in payload.candidates:
            sl_txt = ", ".join(_sleeve_label(s) for s in c.sleeves) if c.sleeves else "—"
            rs_txt = "; ".join(c.reasons) if c.reasons else "—"
            lines.append(
                "| "
                + " | ".join(
                    [
                        f"**{_md_cell(c.ticker)}**",
                        _md_cell(c.sector),
                        _md_cell(c.quality),
                        _fmt_price(c.price),
                        _fmt_num(c.score, 2),
                        _fmt_num(c.base_yield_pct, 2, "%"),
                        _fmt_num(c.debt_to_equity, 2, "x"),
                        _md_cell(_fmt_range_n(c.range_n)),
                        _md_cell(sl_txt),
                        _md_cell(rs_txt),
                    ]
                )
                + " |"
            )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Self-Contained Offline HTML Renderer (SSR + Progressive JS Hydration)
# ---------------------------------------------------------------------------


def _render_memo_panel_html(
    *,
    memo_id: str,
    colspan: int,
    ticker: str,
    sector: str,
    quality: str,
    price: float | None,
    score: float | None,
    sleeves: tuple[str, ...],
    timing: str,
    stop: float | None,
    targets: tuple[float, ...],
    base_yield_pct: float | None,
    debt_to_equity: float | None,
    range_n: int | None,
    reasons: tuple[str, ...],
    notes: tuple[str, ...],
    charts: tuple[str, ...],
    tbill_pct: float | None,
) -> str:
    cav_cls = " cav" if quality == "CAUTION" else (" rej" if quality == "REJECTED" else "")
    badge = f'<span class="badge {_quality_badge_class(quality)}">{_h(quality)}</span>'
    sleeve_chips = "".join(f'<span class="badge b-gray">{_h(_sleeve_label(s))}</span>' for s in sleeves)

    if reasons:
        reasons_html = "<ul>" + "".join(f"<li>{_h(r)}</li>" for r in reasons) + "</ul>"
    else:
        reasons_html = '<p class="muted-note">No specific audit reasons recorded.</p>'

    if notes:
        notes_html = "<ul>" + "".join(f"<li>{_h(n)}</li>" for n in notes) + "</ul>"
    else:
        notes_html = '<p class="muted-note">No additional research notes recorded.</p>'

    spread_str = ""
    if base_yield_pct is not None and tbill_pct is not None:
        diff = base_yield_pct - tbill_pct
        sign = "+" if diff >= 0 else ""
        spread_str = f" ({sign}{diff:.2f}% vs T-Bill)"

    stop_str = _fmt_price(stop)
    if stop is not None and price is not None and price > 0:
        dist = ((stop - price) / price) * 100.0
        stop_str = f"{stop_str} ({dist:+.1f}%)"

    targets_parts: list[str] = []
    for idx, t in enumerate(targets, start=1):
        if price is not None and price > 0:
            up = ((t - price) / price) * 100.0
            targets_parts.append(f"T{idx}: Tk {t:,.2f} ({up:+.1f}%)")
        else:
            targets_parts.append(f"T{idx}: Tk {t:,.2f}")
    targets_html = ", ".join(targets_parts) if targets_parts else "—"

    charts_html = ""
    if charts:
        thumbs = []
        for ch in charts:
            src = _asset_url(ch)
            thumbs.append(
                f'<button type="button" class="chart-thumb-btn" data-lb-src="{_h(src)}" '
                f'data-lb-title="{_h(ticker)} — {_h(ch)}">'
                f'<img src="{_h(src)}" alt="{_h(ticker)} chart {_h(ch)}" loading="lazy" />'
                f'<span>{_h(ch)}</span></button>'
            )
        charts_html = f'<div class="memo-charts"><h5>Local Chart Assets</h5><div class="memo-chart-grid">{"".join(thumbs)}</div></div>'

    return (
        f'<tr class="memo-row" id="{_h(memo_id)}" hidden>'
        f'<td colspan="{colspan}">'
        f'<div class="memo-panel{cav_cls}">'
        f'<div class="memo-head">{badge} <strong>{_h(ticker)}</strong>'
        f'<span class="memo-sector">{_h(sector)}</span>'
        f'<span class="memo-sleeves">{sleeve_chips}</span></div>'
        f'<div class="memo-grid">'
        f'<div class="memo-sec"><h5>Audit Verdict &amp; Reasons</h5>{reasons_html}</div>'
        f'<div class="memo-sec"><h5>Valuation, Yield &amp; Balance Sheet</h5>'
        f'<dl class="kv-list">'
        f'<div><dt>Price</dt><dd class="mono">{_h(_fmt_price(price))}</dd></div>'
        f'<div><dt>Screen Score</dt><dd class="mono">{_h(_fmt_num(score, 2))}</dd></div>'
        f'<div><dt>Base Cash Yield</dt><dd class="mono">{_h(_fmt_num(base_yield_pct, 2, "%"))}{_h(spread_str)}</dd></div>'
        f'<div><dt>Debt / Equity</dt><dd class="mono">{_h(_fmt_num(debt_to_equity, 2, "x"))}</dd></div>'
        f'<div><dt>Range Sample</dt><dd class="mono">{_h(_fmt_range_n(range_n))}</dd></div>'
        f"</dl></div>"
        f'<div class="memo-sec cat"><h5>Timing &amp; Risk Levels</h5>'
        f'<dl class="kv-list">'
        f'<div><dt>Entry Timing</dt><dd>{_h(timing or "—")}</dd></div>'
        f'<div><dt>Stop Level</dt><dd class="mono">{_h(stop_str)}</dd></div>'
        f'<div><dt>Targets</dt><dd class="mono">{_h(targets_html)}</dd></div>'
        f"</dl></div>"
        f'<div class="memo-sec risk"><h5>Per-Ticker Notes</h5>{notes_html}</div>'
        f"</div>{charts_html}</div></td></tr>"
    )


def _render_portfolio_section_html(payload: ResearchPayload) -> str:
    budget = float(DEFAULT_MODEL_BUDGET_BDT)
    total_wt = sum(p.weight_pct for p in payload.portfolio)
    unallocated = max(0.0, 100.0 - total_wt)
    total_cost = 0.0
    total_risk = 0.0
    total_div = 0.0
    yld_sum = 0.0
    yld_wt = 0.0
    sector_wt: dict[str, float] = {}
    rows_html: list[str] = []

    for entry in payload.portfolio:
        calc = _compute_order_row(entry, budget)
        total_cost += calc["cost"]
        total_risk += calc["risk_bdt"]
        if calc["div_yr"] is not None:
            total_div += calc["div_yr"]
        if entry.base_yield_pct is not None and entry.weight_pct > 0:
            yld_sum += entry.base_yield_pct * entry.weight_pct
            yld_wt += entry.weight_pct
        sector_wt[entry.sector] = sector_wt.get(entry.sector, 0.0) + entry.weight_pct

        memo_id = f"memo-port-{entry.pid}"
        sleeves_badges = "".join(f'<span class="badge b-gray">{_h(_sleeve_label(s))}</span> ' for s in entry.sleeves) or "—"
        stop_sub = f'<span class="sec-sub">-{_h(_fmt_bdt_int(calc["risk_bdt"]))}</span>' if calc["risk_bdt"] > 0 else ""
        div_cell = (
            f'<span class="mono pos-txt">{_h(_fmt_bdt_int(calc["div_yr"]))}</span>'
            f'<span class="sec-sub">({_h(_fmt_num(entry.base_yield_pct, 2, "%"))})</span>'
            if calc["div_yr"] is not None
            else '<span class="mono muted-txt">—</span>'
        )
        chart_btns = "".join(
            f'<button type="button" class="view-btn" data-lb-src="{_h(_asset_url(ch))}" '
            f'data-lb-title="{_h(entry.ticker)} — {_h(ch)}">Chart</button> '
            for ch in entry.charts[:2]
        )
        rows_html.append(
            f'<tr class="data-row" data-memo-target="{_h(memo_id)}">'
            f'<td><span class="tkr">{_h(entry.ticker)}</span>'
            f'<span class="sec-sub">{_h(entry.sector)} · {_h(_fmt_price(entry.price))}</span></td>'
            f'<td><span class="badge {_quality_badge_class(entry.quality)}">{_h(entry.quality)}</span></td>'
            f'<td class="sleeves-cell">{sleeves_badges}</td>'
            f'<td>{_h(entry.timing or "—")}</td>'
            f'<td class="num mono"><strong>{entry.weight_pct:.1f}%</strong></td>'
            f'<td class="num mono">{_h(_fmt_bdt_int(calc["cost"]) if calc["cost"] > 0 else "—")}'
            f'<span class="sec-sub">{calc["shares"]:,} shares</span></td>'
            f'<td class="num mono neg-txt">{_h(_fmt_price(entry.stop))}{stop_sub}</td>'
            f'<td class="num mono">{_h(_fmt_targets(entry.targets))}</td>'
            f'<td class="num">{div_cell}</td>'
            f'<td class="actions-cell">'
            f'<button type="button" class="thesis-btn memo-toggle" aria-expanded="false" aria-controls="{_h(memo_id)}">Memo</button> '
            f"{chart_btns}</td></tr>"
            + _render_memo_panel_html(
                memo_id=memo_id,
                colspan=10,
                ticker=entry.ticker,
                sector=entry.sector,
                quality=entry.quality,
                price=entry.price,
                score=entry.score,
                sleeves=entry.sleeves,
                timing=entry.timing,
                stop=entry.stop,
                targets=entry.targets,
                base_yield_pct=entry.base_yield_pct,
                debt_to_equity=entry.debt_to_equity,
                range_n=entry.range_n,
                reasons=entry.reasons,
                notes=entry.notes,
                charts=entry.charts,
                tbill_pct=payload.tbill_pct,
            )
        )

    avg_yld = (yld_sum / yld_wt) if yld_wt > 0 else None
    risk_pct = (total_risk / total_cost * 100.0) if total_cost > 0 else 0.0
    top_sec = max(sector_wt.items(), key=lambda kv: kv[1]) if sector_wt else ("None", 0.0)

    kpis_html = (
        f'<div class="kpi"><div class="k-lbl">Model Deployed ({total_wt:.1f}% Wt)</div>'
        f'<div class="k-val">{_h(_fmt_bdt_int(total_cost))}</div>'
        f'<div class="k-sub">{len(payload.portfolio)} model positions · {unallocated:.1f}% unallocated cash</div></div>'
        f'<div class="kpi pos"><div class="k-lbl">Est. Annual Cash Dividends</div>'
        f'<div class="k-val">{_h(_fmt_bdt_int(total_div) if total_div > 0 else "—")}</div>'
        f'<div class="k-sub">Weighted base yield: <strong>{_h(_fmt_num(avg_yld, 2, "%"))}</strong></div></div>'
        f'<div class="kpi neg"><div class="k-lbl">Modeled Risk to Stops</div>'
        f'<div class="k-val">{_h("-" + _fmt_bdt_int(total_risk) if total_risk > 0 else "—")}</div>'
        f'<div class="k-sub">{risk_pct:.2f}% of deployed model capital</div></div>'
        f'<div class="kpi amber"><div class="k-lbl">Largest Sector Exposure</div>'
        f'<div class="k-val">{top_sec[1]:.1f}%</div>'
        f'<div class="k-sub">{_h(top_sec[0])}</div></div>'
    )

    if payload.portfolio:
        table_body = "".join(rows_html)
    else:
        table_body = (
            '<tr><td colspan="10" class="empty-state">'
            "No model portfolio allocations were generated for this research run. "
            "Adjust your research filters or inspect the Sleeve and Risk Ledger tabs."
            "</td></tr>"
        )

    return f"""
  <section id="panel-portfolio" class="tab-panel active" role="tabpanel" aria-labelledby="tab-btn-portfolio" tabindex="0">
    <div class="panel-header">
      <div>
        <h2>Model Portfolio &amp; BDT Order Sizer</h2>
        <p>Model allocations only — adjust the reference BDT budget below to calculate whole-share model sizing, expected annual cash dividends, and stop-loss risk. Click any row or press Memo to inspect per-ticker research notes.</p>
      </div>
      <div class="proof-pill">Model Weights: {total_wt:.1f}% · {len(payload.portfolio)} Positions</div>
    </div>

    <div class="sizer-bar">
      <div class="sizer-input-group">
        <label for="budgetInput">Model Budget (BDT):</label>
        <input id="budgetInput" class="sizer-input" type="number" step="50000" min="1000" value="{DEFAULT_MODEL_BUDGET_BDT}" inputmode="numeric" />
        <div class="preset-group" role="group" aria-label="Quick budget presets">
          <button type="button" class="preset-btn" data-budget="500000" aria-pressed="false">5 Lakh</button>
          <button type="button" class="preset-btn active" data-budget="1000000" aria-pressed="true">10 Lakh</button>
          <button type="button" class="preset-btn" data-budget="2500000" aria-pressed="false">25 Lakh</button>
          <button type="button" class="preset-btn" data-budget="5000000" aria-pressed="false">50 Lakh</button>
        </div>
      </div>
      <div class="filter-row" role="group" aria-label="Filter model positions by quality">
        <button type="button" class="f-pill active" data-pfilter="ALL" aria-pressed="true">All</button>
        <button type="button" class="f-pill" data-pfilter="VERIFIED" aria-pressed="false">Verified</button>
        <button type="button" class="f-pill" data-pfilter="CAUTION" aria-pressed="false">Caution</button>
        <button type="button" class="f-pill" data-pfilter="UNVERIFIED" aria-pressed="false">Unverified</button>
        <button type="button" class="f-pill" data-pfilter="REJECTED" aria-pressed="false">Rejected</button>
      </div>
    </div>

    <div class="grid-4" id="execKpis" aria-live="polite">{kpis_html}</div>

    <div class="card">
      <div class="card-head">
        <h3>Model Allocation Schedule <span class="card-sub">Whole-share reference sizing · Model allocations only</span></h3>
        <button type="button" class="expand-all-btn" data-expand-tbody="execTableBody">Expand All Memos</button>
      </div>
      <div class="tbl-wrap" tabindex="0" aria-label="Model portfolio allocation table">
        <table>
          <thead>
            <tr>
              <th>Company / Sector</th>
              <th>Quality</th>
              <th>Sleeves</th>
              <th>Timing</th>
              <th class="num">Weight</th>
              <th class="num">BDT / Shares</th>
              <th class="num">Stop / Risk</th>
              <th class="num">Targets</th>
              <th class="num">Est. Div/Yr</th>
              <th>Details</th>
            </tr>
          </thead>
          <tbody id="execTableBody">{table_body}</tbody>
        </table>
      </div>
    </div>
  </section>"""


def _render_sleeve_section_html(payload: ResearchPayload, sleeve: SleeveInfo) -> str:
    members = _members(payload, sleeve)
    q_counts = _quality_counts(tuple(members))
    rejected = [c for c in members if c.quality == "REJECTED"]

    rej_html = ""
    if rejected:
        items = []
        for rc in rejected:
            rs = "; ".join(rc.reasons) if rc.reasons else "Flagged during research audit."
            items.append(f"<li><strong>{_h(rc.ticker)}</strong>: {_h(rs)}</li>")
        rej_html = (
            f'<div class="reject-box">'
            f"<h4>Rejected Candidates in {_h(sleeve.label)} ({len(rejected)})</h4>"
            f'<ul>{"".join(items)}</ul></div>'
        )

    tbody_id = f"sleeveTableBody-{sleeve.index}"
    rows: list[str] = []
    for c in members:
        memo_id = f"memo-s{sleeve.index}-{c.cid}"
        low_sample_cls = " warn-txt" if (c.range_n is not None and c.range_n < LOW_RANGE_SAMPLE_THRESHOLD) else ""
        chart_btns = "".join(
            f'<button type="button" class="view-btn" data-lb-src="{_h(_asset_url(ch))}" '
            f'data-lb-title="{_h(c.ticker)} — {_h(ch)}">Chart</button> '
            for ch in c.charts[:2]
        )
        yield_sub = ""
        if c.base_yield_pct is not None and payload.tbill_pct is not None:
            spread = c.base_yield_pct - payload.tbill_pct
            s_cls = "pos-txt" if spread >= 0 else "muted-txt"
            yield_sub = f'<span class="sec-sub {s_cls}">{spread:+.2f}% vs T-Bill</span>'
        rows.append(
            f'<tr class="data-row" data-memo-target="{_h(memo_id)}">'
            f'<td><span class="tkr">{_h(c.ticker)}</span><span class="sec-sub">{_h(c.sector)}</span></td>'
            f'<td><span class="badge {_quality_badge_class(c.quality)}">{_h(c.quality)}</span></td>'
            f'<td class="num mono">{_h(_fmt_price(c.price))}</td>'
            f'<td class="num mono"><strong>{_h(_fmt_num(c.score, 2))}</strong></td>'
            f'<td class="num mono">{_h(_fmt_num(c.base_yield_pct, 2, "%"))}{yield_sub}</td>'
            f'<td class="num mono">{_h(_fmt_num(c.debt_to_equity, 2, "x"))}</td>'
            f'<td class="mono{low_sample_cls}">{_h(_fmt_range_n(c.range_n))}</td>'
            f'<td>{_h(c.timing or "—")}</td>'
            f'<td class="num mono"><span class="neg-txt">{_h(_fmt_price(c.stop))}</span>'
            f'<span class="sec-sub">{_h(_fmt_targets(c.targets))}</span></td>'
            f'<td class="actions-cell">'
            f'<button type="button" class="thesis-btn memo-toggle" aria-expanded="false" aria-controls="{_h(memo_id)}">Memo</button> '
            f"{chart_btns}</td></tr>"
            + _render_memo_panel_html(
                memo_id=memo_id,
                colspan=10,
                ticker=c.ticker,
                sector=c.sector,
                quality=c.quality,
                price=c.price,
                score=c.score,
                sleeves=c.sleeves,
                timing=c.timing,
                stop=c.stop,
                targets=c.targets,
                base_yield_pct=c.base_yield_pct,
                debt_to_equity=c.debt_to_equity,
                range_n=c.range_n,
                reasons=c.reasons,
                notes=c.notes,
                charts=c.charts,
                tbill_pct=payload.tbill_pct,
            )
        )

    body_html = "".join(rows) if rows else '<tr><td colspan="10" class="empty-state">No candidates in this sleeve.</td></tr>'
    pill_cls = "proof-pill" if q_counts["VERIFIED"] > 0 else ("proof-pill warn" if q_counts["CAUTION"] > 0 else "proof-pill red")

    return f"""
  <section id="panel-sleeve-{sleeve.index}" class="tab-panel" role="tabpanel" aria-labelledby="tab-btn-sleeve-{sleeve.index}" tabindex="0" hidden>
    <div class="panel-header">
      <div>
        <h2>{_h(sleeve.label)}</h2>
        <p>{_h(sleeve.description)}</p>
      </div>
      <div class="{pill_cls}">{q_counts["VERIFIED"]} Verified · {q_counts["CAUTION"]} Caution · {q_counts["REJECTED"]} Rejected</div>
    </div>
    {rej_html}
    <div class="card">
      <div class="card-head">
        <h3>{_h(sleeve.label)} Candidates ({len(members)}) <span class="card-sub">Click any row or press Memo for full ticker notes</span></h3>
        <button type="button" class="expand-all-btn" data-expand-tbody="{_h(tbody_id)}">Expand All Memos</button>
      </div>
      <div class="tbl-wrap" tabindex="0" aria-label="{_h(sleeve.label)} candidates table">
        <table>
          <thead>
            <tr>
              <th>Company / Sector</th>
              <th>Quality</th>
              <th class="num">Price</th>
              <th class="num">Score</th>
              <th class="num">Base Yield</th>
              <th class="num">Debt/Eq</th>
              <th>Range Sample</th>
              <th>Timing</th>
              <th class="num">Stop / Targets</th>
              <th>Details</th>
            </tr>
          </thead>
          <tbody id="{_h(tbody_id)}">{body_html}</tbody>
        </table>
      </div>
    </div>
  </section>"""


def _render_backtests_section_html(payload: ResearchPayload) -> str:
    if payload.backtests:
        cards_html = "".join(
            f'<article class="fw-box edge"><div class="fw-title">{_h(name)}</div><p>{_h(summary)}</p></article>'
            for name, summary in payload.backtests
        )
        rows_html = "".join(
            f'<tr><td><strong>{_h(name)}</strong></td><td>{_h(summary)}</td></tr>'
            for name, summary in payload.backtests
        )
        bt_content = f"""
    <div class="bt-grid">{cards_html}</div>
    <div class="card">
      <div class="card-head"><h3>Strategy Backtest Summary Table</h3></div>
      <div class="tbl-wrap" tabindex="0" aria-label="Backtest summary table">
        <table>
          <thead><tr><th>Strategy</th><th>Empirical Summary</th></tr></thead>
          <tbody>{rows_html}</tbody>
        </table>
      </div>
    </div>"""
    else:
        bt_content = '<div class="card"><p class="empty-state">No backtest summaries were included in this research run.</p></div>'

    charts_block = ""
    if payload.general_charts:
        frames = []
        for ch in payload.general_charts:
            src = _asset_url(ch)
            frames.append(
                f'<figure class="chart-frame">'
                f'<button type="button" class="chart-open-btn" data-lb-src="{_h(src)}" data-lb-title="{_h(ch)}">'
                f'<img src="{_h(src)}" alt="Local research chart {_h(ch)}" loading="lazy" />'
                f'<span class="chart-cap"><span>{_h(ch)}</span><span class="zoom-hint">Zoom</span></span>'
                f"</button></figure>"
            )
        charts_block = (
            '<div class="card">'
            '<div class="card-head"><h3>Local Research &amp; Backtest Charts</h3></div>'
            f'<div class="grid-2">{"".join(frames)}</div></div>'
        )

    return f"""
  <section id="panel-backtests" class="tab-panel" role="tabpanel" aria-labelledby="tab-btn-backtests" tabindex="0" hidden>
    <div class="panel-header">
      <div>
        <h2>Backtest Summaries</h2>
        <p>Historical results, sample sizes and limitations for this run.</p>
      </div>
      <div class="proof-pill">{len(payload.backtests)} summaries and notes</div>
    </div>
    {bt_content}
    {charts_block}
  </section>"""


def _render_ledger_section_html(payload: ResearchPayload) -> str:
    q_counts = _quality_counts(payload.candidates)
    sleeve_options = "".join(
        f'<option value="{_h(s.key)}">{_h(s.label)}</option>' for s in payload.sleeves
    )
    rows_html: list[str] = []
    for c in payload.candidates:
        memo_id = f"memo-ledger-{c.cid}"
        sl_badges = "".join(f'<span class="badge b-gray">{_h(_sleeve_label(s))}</span> ' for s in c.sleeves) or "—"
        reasons_txt = "; ".join(c.reasons) if c.reasons else "—"
        low_sample_cls = " warn-txt" if (c.range_n is not None and c.range_n < LOW_RANGE_SAMPLE_THRESHOLD) else ""
        chart_btns = "".join(
            f'<button type="button" class="view-btn" data-lb-src="{_h(_asset_url(ch))}" '
            f'data-lb-title="{_h(c.ticker)} — {_h(ch)}">Chart</button> '
            for ch in c.charts[:2]
        )
        rows_html.append(
            f'<tr class="data-row" data-memo-target="{_h(memo_id)}">'
            f'<td><span class="tkr">{_h(c.ticker)}</span><span class="sec-sub">{_h(c.sector)}</span></td>'
            f'<td><span class="badge {_quality_badge_class(c.quality)}">{_h(c.quality)}</span></td>'
            f'<td class="num mono">{_h(_fmt_price(c.price))}</td>'
            f'<td class="num mono"><strong>{_h(_fmt_num(c.score, 2))}</strong></td>'
            f'<td class="num mono">{_h(_fmt_num(c.base_yield_pct, 2, "%"))}</td>'
            f'<td class="num mono">{_h(_fmt_num(c.debt_to_equity, 2, "x"))}</td>'
            f'<td class="mono{low_sample_cls}">{_h(_fmt_range_n(c.range_n))}</td>'
            f'<td class="sleeves-cell">{sl_badges}</td>'
            f'<td class="reason-cell">{_h(reasons_txt)}</td>'
            f'<td class="actions-cell">'
            f'<button type="button" class="thesis-btn memo-toggle" aria-expanded="false" aria-controls="{_h(memo_id)}">Memo</button> '
            f"{chart_btns}</td></tr>"
            + _render_memo_panel_html(
                memo_id=memo_id,
                colspan=10,
                ticker=c.ticker,
                sector=c.sector,
                quality=c.quality,
                price=c.price,
                score=c.score,
                sleeves=c.sleeves,
                timing=c.timing,
                stop=c.stop,
                targets=c.targets,
                base_yield_pct=c.base_yield_pct,
                debt_to_equity=c.debt_to_equity,
                range_n=c.range_n,
                reasons=c.reasons,
                notes=c.notes,
                charts=c.charts,
                tbill_pct=payload.tbill_pct,
            )
        )

    body_html = "".join(rows_html) if rows_html else '<tr><td colspan="10" class="empty-state">No candidates available in this research run.</td></tr>'

    return f"""
  <section id="panel-ledger" class="tab-panel" role="tabpanel" aria-labelledby="tab-btn-ledger" tabindex="0" hidden>
    <div class="panel-header">
      <div>
        <h2>Search &amp; Risk Audit Ledger</h2>
        <p>Search every candidate by ticker, sector, timing, reason, or note. Select a sleeve to see its scores. All Sleeves shows each candidate’s highest score. Expand a row for the full memo.</p>
      </div>
      <div class="proof-pill">{q_counts["VERIFIED"]} Verified · {q_counts["CAUTION"]} Caution · {q_counts["UNVERIFIED"]} Unverified · {q_counts["REJECTED"]} Rejected</div>
    </div>

    <div class="ledger-controls">
      <div class="control-group">
        <label for="ledgerSearch">Search:</label>
        <input id="ledgerSearch" class="search-input" type="search" placeholder="Ticker, sector, reason, note..." autocomplete="off" />
      </div>
      <div class="control-group">
        <label for="ledgerSleeve">Sleeve:</label>
        <select id="ledgerSleeve" class="select-input">
          <option value="ALL">All Sleeves</option>
          {sleeve_options}
        </select>
      </div>
      <div class="control-group">
        <label for="ledgerSort">Sort:</label>
        <select id="ledgerSort" class="select-input">
          <option value="default">Default Order</option>
          <option value="score_desc">Score (High to Low)</option>
          <option value="yield_desc">Base Yield (High to Low)</option>
          <option value="de_asc">Debt/Equity (Low to High)</option>
          <option value="ticker_asc">Ticker (A to Z)</option>
        </select>
      </div>
      <div class="filter-row" role="group" aria-label="Filter candidates by quality">
        <button type="button" class="f-pill active" data-qfilter="ALL" aria-pressed="true">All ({len(payload.candidates)})</button>
        <button type="button" class="f-pill" data-qfilter="VERIFIED" aria-pressed="false">Verified ({q_counts["VERIFIED"]})</button>
        <button type="button" class="f-pill" data-qfilter="CAUTION" aria-pressed="false">Caution ({q_counts["CAUTION"]})</button>
        <button type="button" class="f-pill" data-qfilter="UNVERIFIED" aria-pressed="false">Unverified ({q_counts["UNVERIFIED"]})</button>
        <button type="button" class="f-pill" data-qfilter="REJECTED" aria-pressed="false">Rejected ({q_counts["REJECTED"]})</button>
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <h3>Audit Ledger <span id="ledgerCount" class="card-sub" aria-live="polite">Showing {len(payload.candidates)} of {len(payload.candidates)} candidates</span></h3>
        <button type="button" class="expand-all-btn" data-expand-tbody="ledgerTableBody">Expand All Memos</button>
      </div>
      <div class="tbl-wrap" tabindex="0" aria-label="Risk and audit ledger table">
        <table>
          <thead>
            <tr>
              <th>Company / Sector</th>
              <th>Quality</th>
              <th class="num">Price</th>
              <th class="num">Score</th>
              <th class="num">Base Yield</th>
              <th class="num">Debt/Eq</th>
              <th>Range Sample</th>
              <th>Sleeves</th>
              <th>Audit Reasons</th>
              <th>Details</th>
            </tr>
          </thead>
          <tbody id="ledgerTableBody">{body_html}</tbody>
        </table>
      </div>
    </div>
  </section>"""


def _build_client_payload(payload: ResearchPayload) -> dict[str, Any]:
    return {
        "as_of": payload.as_of,
        "tbill_pct": payload.tbill_pct,
        "low_range_threshold": LOW_RANGE_SAMPLE_THRESHOLD,
        "sleeves": [
            {"index": s.index, "key": s.key, "label": s.label, "description": s.description}
            for s in payload.sleeves
        ],
        "sleeve_labels": {s.key: s.label for s in payload.sleeves},
        "candidates": [
            {
                "cid": c.cid,
                "ticker": c.ticker,
                "sector": c.sector,
                "price": c.price,
                "sleeves": list(c.sleeves),
                "quality": c.quality,
                "reasons": list(c.reasons),
                "timing": c.timing,
                "stop": c.stop,
                "targets": list(c.targets),
                "base_yield_pct": c.base_yield_pct,
                "debt_to_equity": c.debt_to_equity,
                "range_n": c.range_n,
                "score": c.score,
                "scores": c.scores,
                "notes": list(c.notes),
                "charts": [{"name": ch, "url": _asset_url(ch)} for ch in c.charts],
            }
            for c in payload.candidates
        ],
        "portfolio": [
            {
                "pid": p.pid,
                "ticker": p.ticker,
                "weight_pct": p.weight_pct,
                "price": p.price,
                "sector": p.sector,
                "quality": p.quality,
                "sleeves": list(p.sleeves),
                "timing": p.timing,
                "stop": p.stop,
                "targets": list(p.targets),
                "base_yield_pct": p.base_yield_pct,
                "debt_to_equity": p.debt_to_equity,
                "range_n": p.range_n,
                "score": p.score,
                "reasons": list(p.reasons),
                "notes": list(p.notes),
                "charts": [{"name": ch, "url": _asset_url(ch)} for ch in p.charts],
            }
            for p in payload.portfolio
        ],
        "backtests": [{"name": k, "summary": v} for k, v in payload.backtests],
    }


def render_investor_html(payload: ResearchPayload) -> str:
    """Render the complete self-contained offline investor HTML dashboard."""
    q_counts = _quality_counts(payload.candidates)
    tbill_str = _fmt_num(payload.tbill_pct, 2, "%")

    # Build dynamic tab buttons
    tab_buttons: list[str] = [
        f'<button type="button" class="tab-btn active" role="tab" id="tab-btn-portfolio" '
        f'aria-selected="true" aria-controls="panel-portfolio" tabindex="0">'
        f'Model Portfolio <span class="tab-tag">{len(payload.portfolio)}</span></button>'
    ]
    for sl in payload.sleeves:
        count = sum(1 for c in payload.candidates if sl.key in c.sleeves)
        tab_buttons.append(
            f'<button type="button" class="tab-btn" role="tab" id="tab-btn-sleeve-{sl.index}" '
            f'aria-selected="false" aria-controls="panel-sleeve-{sl.index}" tabindex="-1">'
            f'{_h(sl.label)} <span class="tab-tag">{count}</span></button>'
        )
    tab_buttons.append(
        f'<button type="button" class="tab-btn" role="tab" id="tab-btn-backtests" '
        f'aria-selected="false" aria-controls="panel-backtests" tabindex="-1">'
        f'Backtests <span class="tab-tag">{len(payload.backtests)}</span></button>'
    )
    tab_buttons.append(
        f'<button type="button" class="tab-btn" role="tab" id="tab-btn-ledger" '
        f'aria-selected="false" aria-controls="panel-ledger" tabindex="-1">'
        f'Search &amp; Risk Ledger <span class="tab-tag">{len(payload.candidates)}</span></button>'
    )

    sections_html = [
        _render_portfolio_section_html(payload),
        *[_render_sleeve_section_html(payload, sl) for sl in payload.sleeves],
        _render_backtests_section_html(payload),
        _render_ledger_section_html(payload),
    ]

    embedded_json = _safe_json_for_script(_build_client_payload(payload))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>DSE Investor Dashboard — {_h(payload.as_of)}</title>
<script>
  if (location.protocol !== 'file:' && !location.pathname.endsWith('/') && !location.pathname.endsWith('.html')) {{
    location.replace(location.pathname + '/' + location.search + location.hash);
  }}
</script>
<style>
  :root {{
    --bg: #F5F7FA;
    --surface: #FFFFFF;
    --surface-subtle: #EDF2F7;
    --ink: #0E1B2A;
    --ink-2: #33455B;
    --muted: #526479;
    --border: #D9E2EC;
    --border-strong: #B8C7D9;
    --emerald: #0B6E4F;
    --emerald-bg: #E6F4EE;
    --brass: #8F4F00;
    --brass-bg: #FEF3DC;
    --crimson: #B42318;
    --crimson-bg: #FDECEC;
    --indigo: #1E3A5F;
    --indigo-bg: #EAF1FA;
    --focus: #0D5BD7;
    --radius: 10px;
    --shadow: 0 1px 3px rgba(14, 27, 42, 0.06), 0 6px 18px rgba(14, 27, 42, 0.04);
    --font-sans: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    --font-serif: Georgia, "Iowan Old Style", "Palatino Linotype", Palatino, serif;
    --font-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace;
  }}
  * {{ box-sizing: border-box; }}
  html {{ scroll-behavior: smooth; }}
  body {{
    margin: 0;
    background: var(--bg);
    color: var(--ink);
    font-family: var(--font-sans);
    font-size: 14px;
    line-height: 1.58;
    -webkit-font-smoothing: antialiased;
  }}
  .mono {{ font-family: var(--font-mono); font-variant-numeric: tabular-nums; }}
  .pos-txt {{ color: var(--emerald); font-weight: 600; }}
  .neg-txt {{ color: var(--crimson); font-weight: 600; }}
  .warn-txt {{ color: var(--brass); font-weight: 600; }}
  .muted-txt {{ color: var(--muted); }}

  .skip-link {{
    position: absolute;
    left: -9999px;
    top: 8px;
    background: var(--ink);
    color: #FFFFFF;
    padding: 8px 14px;
    border-radius: 6px;
    font-weight: 600;
    z-index: 200;
    text-decoration: none;
  }}
  .skip-link:focus {{ left: 12px; }}

  :focus-visible {{
    outline: 3px solid var(--focus);
    outline-offset: 2px;
  }}

  .topbar {{
    background: var(--ink);
    color: #E2E8F0;
    border-bottom: 2px solid var(--emerald);
  }}
  .topbar-inner {{
    max-width: 1420px;
    margin: 0 auto;
    padding: 9px 22px;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px 18px;
  }}
  .brand-title {{
    font-family: var(--font-serif);
    font-size: 16.5px;
    font-weight: 600;
    color: #FFFFFF;
    letter-spacing: -0.01em;
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
  }}
  .asof-pill {{
    font-family: var(--font-mono);
    font-size: 11px;
    font-weight: 600;
    color: #86EFAC;
    background: rgba(11, 110, 79, 0.35);
    border: 1px solid rgba(134, 239, 172, 0.35);
    padding: 2px 7px;
    border-radius: 4px;
  }}
  .ticker-tape {{
    display: flex;
    flex-wrap: wrap;
    gap: 14px;
    font-family: var(--font-mono);
    font-size: 11.5px;
    color: #CBD5E1;
  }}
  .ticker-tape strong {{ color: #86EFAC; }}

  .tab-bar-wrap {{
    position: sticky;
    top: 0;
    z-index: 40;
    background: rgba(255, 255, 255, 0.97);
    border-bottom: 1px solid var(--border);
    box-shadow: 0 2px 8px rgba(14, 27, 42, 0.05);
  }}
  .tab-bar {{
    max-width: 1420px;
    margin: 0 auto;
    padding: 0 18px;
    display: flex;
    gap: 2px;
    flex-wrap: wrap;
    justify-content: space-between;
  }}
  @media (max-width: 800px) {{
    .tab-bar {{ flex-wrap: nowrap; overflow-x: auto; scrollbar-width: thin; }}
  }}
  .tab-btn {{
    appearance: none;
    background: transparent;
    border: none;
    border-bottom: 3px solid transparent;
    padding: 9px 6px 7px;
    font-family: var(--font-sans);
    font-size: 12.6px;
    font-weight: 600;
    color: var(--muted);
    cursor: pointer;
    white-space: nowrap;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    transition: color 0.15s, border-color 0.15s, background 0.15s;
  }}
  .tab-btn:hover {{ color: var(--ink); background: var(--surface-subtle); }}
  .tab-btn.active {{ color: var(--ink); border-bottom-color: var(--emerald); background: #EFF8F4; }}
  .tab-tag {{
    font-family: var(--font-mono);
    font-size: 10.5px;
    padding: 1px 6px;
    border-radius: 4px;
    background: var(--surface-subtle);
    color: var(--ink-2);
  }}
  .tab-btn.active .tab-tag {{ background: var(--emerald); color: #FFFFFF; }}

  .container {{
    max-width: 1420px;
    margin: 0 auto;
    padding: 20px 22px 56px;
  }}
  .tab-panel[hidden] {{ display: none; }}

  .panel-header {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: flex-end;
    gap: 12px;
    margin-bottom: 16px;
    padding-bottom: 12px;
    border-bottom: 1px solid var(--border);
  }}
  .panel-header h2 {{
    font-family: var(--font-serif);
    font-size: 25px;
    font-weight: 600;
    margin: 0 0 4px;
    color: var(--ink);
  }}
  .panel-header p {{
    margin: 0;
    color: var(--ink-2);
    max-width: 82ch;
    font-size: 13.6px;
  }}
  .proof-pill {{
    font-family: var(--font-mono);
    font-size: 11.5px;
    font-weight: 600;
    padding: 6px 11px;
    border-radius: 6px;
    background: var(--emerald-bg);
    color: var(--emerald);
    border: 1px solid #B7E4D1;
  }}
  .proof-pill.warn {{ background: var(--brass-bg); color: var(--brass); border-color: #F3D19E; }}
  .proof-pill.red {{ background: var(--crimson-bg); color: var(--crimson); border-color: #F6C5C2; }}

  .sizer-bar, .ledger-controls {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    background: #EFF5FB;
    border: 1px solid #C6D9ED;
    border-radius: 8px;
    padding: 12px 15px;
    margin-bottom: 15px;
  }}
  .sizer-input-group, .control-group, .preset-group, .filter-row {{
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }}
  .sizer-input-group label, .control-group label {{
    font-weight: 700;
    font-size: 12.6px;
    color: var(--ink);
  }}
  .sizer-input {{
    font-family: var(--font-mono);
    font-size: 14px;
    font-weight: 700;
    padding: 6px 10px;
    border: 1px solid var(--border-strong);
    border-radius: 6px;
    width: 150px;
    color: var(--ink);
    background: #FFFFFF;
  }}
  .search-input, .select-input {{
    font-family: var(--font-sans);
    font-size: 13px;
    padding: 6px 10px;
    border: 1px solid var(--border-strong);
    border-radius: 6px;
    color: var(--ink);
    background: #FFFFFF;
  }}
  .search-input {{ min-width: 220px; }}

  .preset-btn, .expand-all-btn {{
    font-family: var(--font-mono);
    font-size: 11.2px;
    padding: 5px 10px;
    border: 1px solid var(--border-strong);
    border-radius: 5px;
    background: #FFFFFF;
    color: var(--ink-2);
    cursor: pointer;
    font-weight: 600;
  }}
  .preset-btn:hover, .preset-btn.active, .expand-all-btn:hover {{
    background: var(--ink);
    color: #FFFFFF;
    border-color: var(--ink);
  }}
  .f-pill {{
    font-size: 11.8px;
    font-weight: 600;
    padding: 5px 10px;
    border-radius: 20px;
    border: 1px solid var(--border-strong);
    background: #FFFFFF;
    color: var(--ink-2);
    cursor: pointer;
  }}
  .f-pill.active, .f-pill:hover {{
    background: var(--ink);
    color: #FFFFFF;
    border-color: var(--ink);
  }}

  .grid-4 {{
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 12px;
    margin-bottom: 16px;
  }}
  .grid-2 {{
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 16px;
  }}
  .bt-grid {{
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 14px;
    margin-bottom: 16px;
  }}

  .kpi {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 13px 15px;
    box-shadow: 0 1px 2px rgba(14, 27, 42, 0.04);
  }}
  .kpi .k-lbl {{
    font-size: 10.8px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--muted);
    font-weight: 700;
  }}
  .kpi .k-val {{
    font-family: var(--font-mono);
    font-size: 20px;
    font-weight: 700;
    margin-top: 4px;
    color: var(--ink);
  }}
  .kpi .k-sub {{ font-size: 12px; color: var(--ink-2); margin-top: 3px; }}
  .kpi.pos .k-val {{ color: var(--emerald); }}
  .kpi.neg .k-val {{ color: var(--crimson); }}
  .kpi.amber .k-val {{ color: var(--brass); }}

  .fw-box {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-top: 3px solid var(--indigo);
    border-radius: 8px;
    padding: 14px 16px;
    box-shadow: 0 1px 2px rgba(14, 27, 42, 0.04);
  }}
  .fw-box.edge {{ border-top-color: var(--emerald); }}
  .fw-title {{
    font-family: var(--font-mono);
    font-size: 11.4px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--emerald);
    margin-bottom: 6px;
  }}
  .fw-box p {{ margin: 0; font-size: 13.2px; color: var(--ink-2); }}

  .reject-box {{
    background: var(--crimson-bg);
    border: 1px solid #F6C5C2;
    border-left: 4px solid var(--crimson);
    border-radius: 8px;
    padding: 13px 17px;
    margin-bottom: 16px;
  }}
  .reject-box h4 {{
    margin: 0 0 7px;
    font-size: 12.2px;
    color: var(--crimson);
    text-transform: uppercase;
    letter-spacing: 0.04em;
    font-family: var(--font-mono);
  }}
  .reject-box ul {{
    margin: 0;
    padding-left: 18px;
    color: #5C1A16;
    font-size: 13px;
    display: grid;
    gap: 4px;
  }}

  .card {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    box-shadow: var(--shadow);
    padding: 16px 18px;
    margin-bottom: 18px;
  }}
  .card-head {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin-bottom: 12px;
  }}
  .card-head h3 {{
    margin: 0;
    font-size: 15.5px;
    font-weight: 700;
    color: var(--ink);
  }}
  .card-sub {{
    font-weight: 500;
    font-size: 12px;
    color: var(--muted);
    margin-left: 8px;
  }}

  .tbl-wrap {{
    overflow-x: auto;
    border: 1px solid var(--border);
    border-radius: 8px;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 12.5px;
    background: var(--surface);
  }}
  thead th {{
    background: var(--surface-subtle);
    color: var(--ink-2);
    font-size: 10.6px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    padding: 9px 8px;
    text-align: left;
    border-bottom: 1px solid var(--border-strong);
    white-space: nowrap;
  }}
  thead th.num, tbody td.num {{ text-align: right; }}
  tbody tr.data-row td {{
    padding: 9px 8px;
    border-bottom: 1px solid #EDF1F6;
    vertical-align: middle;
    cursor: pointer;
  }}
  tbody tr.data-row:hover td {{ background: #F5F9FF; }}
  tbody tr.data-row.expanded td {{ background: #EEF5FC; border-bottom-color: transparent; }}
  tbody tr.memo-row td {{
    padding: 0 11px 13px;
    background: #EEF5FC;
    border-bottom: 2px solid var(--border-strong);
  }}
  .empty-state {{
    text-align: center;
    color: var(--muted);
    padding: 24px 16px;
    font-size: 13.5px;
  }}

  .tkr {{
    font-family: var(--font-mono);
    font-weight: 700;
    font-size: 13px;
    color: var(--ink);
  }}
  .sec-sub {{
    display: block;
    font-size: 11px;
    color: var(--muted);
    font-weight: 500;
  }}
  .sleeves-cell {{ max-width: 185px; }}
  .reason-cell {{ max-width: 320px; color: var(--ink-2); }}
  .actions-cell {{ white-space: nowrap; }}

  .badge {{
    display: inline-block;
    font-family: var(--font-mono);
    font-size: 10.2px;
    font-weight: 700;
    padding: 2.5px 6.5px;
    border-radius: 4px;
    white-space: nowrap;
    margin: 1px 2px 1px 0;
  }}
  .b-green {{ background: var(--emerald-bg); color: var(--emerald); }}
  .b-amber {{ background: var(--brass-bg); color: var(--brass); }}
  .b-red {{ background: var(--crimson-bg); color: var(--crimson); }}
  .b-gray {{ background: var(--surface-subtle); color: var(--ink-2); }}

  .thesis-btn {{
    font-family: var(--font-mono);
    font-size: 10.8px;
    font-weight: 700;
    padding: 4px 8px;
    border: 1px solid #B7E4D1;
    border-radius: 4px;
    background: var(--emerald-bg);
    color: var(--emerald);
    cursor: pointer;
  }}
  .thesis-btn:hover, .thesis-btn[aria-expanded="true"] {{
    background: var(--emerald);
    color: #FFFFFF;
  }}
  .view-btn {{
    font-family: var(--font-mono);
    font-size: 10.8px;
    font-weight: 600;
    padding: 4px 8px;
    border: 1px solid var(--border-strong);
    border-radius: 4px;
    background: var(--surface);
    color: var(--indigo);
    cursor: pointer;
  }}
  .view-btn:hover {{ background: var(--indigo); color: #FFFFFF; border-color: var(--indigo); }}

  .memo-panel {{
    background: #FFFFFF;
    border: 1px solid #C5D8EC;
    border-left: 4px solid var(--emerald);
    border-radius: 8px;
    padding: 14px 16px;
  }}
  .memo-panel.cav {{ border-left-color: var(--brass); }}
  .memo-panel.rej {{ border-left-color: var(--crimson); }}
  .memo-head {{
    font-family: var(--font-serif);
    font-size: 16px;
    color: var(--ink);
    margin-bottom: 10px;
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }}
  .memo-sector {{ font-family: var(--font-sans); font-size: 12.5px; color: var(--muted); }}
  .memo-grid {{
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 12px 18px;
  }}
  .memo-sec h5, .memo-charts h5 {{
    margin: 0 0 6px;
    font-family: var(--font-mono);
    font-size: 10.5px;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--indigo);
  }}
  .memo-sec.cat h5 {{ color: var(--emerald); }}
  .memo-sec.risk h5 {{ color: var(--crimson); }}
  .memo-sec ul {{ margin: 0; padding-left: 17px; color: var(--ink-2); font-size: 13px; display: grid; gap: 4px; }}
  .muted-note {{ margin: 0; color: var(--muted); font-size: 12.6px; }}

  .kv-list {{ margin: 0; display: grid; gap: 5px; font-size: 12.6px; }}
  .kv-list > div {{ display: flex; justify-content: space-between; gap: 10px; border-bottom: 1px dashed #E4ECF3; padding-bottom: 3px; }}
  .kv-list dt {{ color: var(--muted); font-weight: 600; }}
  .kv-list dd {{ margin: 0; color: var(--ink); text-align: right; }}

  .memo-charts {{ margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--border); }}
  .memo-chart-grid {{ display: flex; flex-wrap: wrap; gap: 10px; }}
  .chart-thumb-btn {{
    display: flex;
    flex-direction: column;
    gap: 5px;
    width: 210px;
    padding: 6px;
    border: 1px solid var(--border);
    border-radius: 6px;
    background: var(--bg);
    cursor: pointer;
    text-align: left;
    font-family: var(--font-mono);
    font-size: 11px;
    color: var(--ink-2);
  }}
  .chart-thumb-btn img {{ width: 100%; height: 115px; object-fit: cover; border-radius: 4px; display: block; }}

  .chart-frame {{ margin: 0; border-radius: 8px; overflow: hidden; border: 1px solid var(--border); background: #FFFFFF; }}
  .chart-open-btn {{
    appearance: none;
    border: none;
    padding: 0;
    margin: 0;
    width: 100%;
    background: transparent;
    cursor: zoom-in;
    text-align: left;
    display: block;
  }}
  .chart-open-btn img {{ width: 100%; height: auto; display: block; }}
  .chart-cap {{
    padding: 8px 11px;
    background: var(--surface);
    border-top: 1px solid var(--border);
    font-size: 12px;
    color: var(--ink-2);
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
  }}
  .zoom-hint {{ font-family: var(--font-mono); font-size: 10.5px; color: var(--emerald); font-weight: 700; }}

  .lightbox {{
    position: fixed;
    inset: 0;
    z-index: 100;
    background: rgba(10, 18, 30, 0.92);
    padding: 24px;
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  .lightbox[hidden] {{ display: none; }}
  .lightbox-inner {{
    max-width: 1320px;
    width: 100%;
    max-height: 92vh;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }}
  .lightbox-top {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    color: #F8FAFC;
    gap: 12px;
  }}
  .lightbox-title {{ font-weight: 700; font-size: 15px; }}
  .lightbox-close {{
    background: rgba(255, 255, 255, 0.16);
    border: 1px solid rgba(255, 255, 255, 0.35);
    color: #FFFFFF;
    padding: 6px 14px;
    border-radius: 6px;
    cursor: pointer;
    font-weight: 600;
  }}
  .lightbox img {{
    width: 100%;
    max-height: 82vh;
    object-fit: contain;
    border-radius: 8px;
    background: #0F172A;
    border: 1px solid #334155;
  }}

  .site-footer {{
    max-width: 1420px;
    margin: 0 auto;
    padding: 0 22px 28px;
    color: var(--muted);
    font-size: 12px;
  }}

  @media (max-width: 1020px) {{
    .grid-4, .grid-2, .bt-grid, .memo-grid {{ grid-template-columns: 1fr; }}
    .container {{ padding: 14px 12px 42px; }}
    .topbar-inner {{ padding: 8px 12px; }}
  }}
  @media print {{
    .tab-bar-wrap, .sizer-bar, .ledger-controls, .expand-all-btn, .lightbox, .skip-link {{ display: none !important; }}
    .tab-panel[hidden], .memo-row[hidden] {{ display: block !important; }}
    .memo-row[hidden] {{ display: table-row !important; }}
    body {{ background: #FFFFFF; }}
    .card {{ box-shadow: none; break-inside: avoid; }}
  }}
</style>
</head>
<body>
<a href="#main-content" class="skip-link">Skip to main content</a>

<header class="topbar">
  <div class="topbar-inner">
    <div class="brand-title">
      <span>DSE Investor Research Dashboard</span>
      <span class="asof-pill">AS OF {_h(payload.as_of)}</span>
    </div>
    <div class="ticker-tape">
      <span>1Y T-Bill <strong>{_h(tbill_str)}</strong></span>
      <span>Audited <strong>{len(payload.candidates)}</strong> (V:{q_counts["VERIFIED"]} · C:{q_counts["CAUTION"]} · U:{q_counts["UNVERIFIED"]} · R:{q_counts["REJECTED"]})</span>
      <span>Model Portfolio <strong>{len(payload.portfolio)}</strong></span>
      <span>Offline · Model Allocations Only</span>
    </div>
  </div>
</header>

<nav class="tab-bar-wrap" aria-label="Dashboard sections">
  <div class="tab-bar" role="tablist" aria-label="Research tabs">
    {"".join(tab_buttons)}
  </div>
</nav>

<main id="main-content" class="container">
  {"".join(sections_html)}
</main>

<footer class="site-footer">
  Generated dynamically from <code>reports/research.json</code> (as of {_h(payload.as_of)}). Model allocations and research metrics only; no personal holdings, credentials, or external network assets.
</footer>

<div id="lightbox" class="lightbox" role="dialog" aria-modal="true" aria-labelledby="lbTitle" hidden>
  <div class="lightbox-inner">
    <div class="lightbox-top">
      <div id="lbTitle" class="lightbox-title"></div>
      <button type="button" id="lbCloseBtn" class="lightbox-close">Close (Esc)</button>
    </div>
    <img id="lbImg" alt="" />
  </div>
</div>

<script id="research-data" type="application/json">{embedded_json}</script>
<script>
(() => {{
  const dataEl = document.getElementById('research-data');
  if (!dataEl) return;
  const DATA = JSON.parse(dataEl.textContent || '{{}}');

  function el(tag, attrs, children) {{
    const node = document.createElement(tag);
    if (attrs) {{
      for (const [k, v] of Object.entries(attrs)) {{
        if (v === null || v === undefined || v === false) continue;
        if (k === 'className') node.className = String(v);
        else if (k === 'hidden' && v === true) node.hidden = true;
        else node.setAttribute(k, String(v));
      }}
    }}
    if (children !== undefined && children !== null) {{
      const list = Array.isArray(children) ? children : [children];
      for (const child of list) {{
        if (child === null || child === undefined || child === false) continue;
        if (child instanceof Node) node.appendChild(child);
        else node.appendChild(document.createTextNode(String(child)));
      }}
    }}
    return node;
  }}

  function fmtTkInt(n) {{
    if (typeof n !== 'number' || !Number.isFinite(n)) return '—';
    return 'Tk ' + Math.round(n).toLocaleString('en-US');
  }}
  function fmtPrice(n) {{
    if (typeof n !== 'number' || !Number.isFinite(n)) return '—';
    return 'Tk ' + n.toLocaleString('en-US', {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }});
  }}
  function fmtNum(n, dec, suffix) {{
    if (typeof n !== 'number' || !Number.isFinite(n)) return '—';
    return n.toLocaleString('en-US', {{ minimumFractionDigits: dec, maximumFractionDigits: dec }}) + (suffix || '');
  }}
  function fmtTargets(targets) {{
    if (!Array.isArray(targets) || targets.length === 0) return '—';
    return targets.map(t => Number(t).toLocaleString('en-US', {{ minimumFractionDigits: 2, maximumFractionDigits: 2 }})).join(' / ');
  }}
  function fmtRangeN(n) {{
    if (typeof n !== 'number' || !Number.isFinite(n)) return '—';
    const thresh = DATA.low_range_threshold || 15;
    return n < thresh ? ('N=' + n + ' (low sample)') : ('N=' + n);
  }}
  function sleeveLabel(key) {{
    return (DATA.sleeve_labels && DATA.sleeve_labels[key]) ? DATA.sleeve_labels[key] : String(key);
  }}
  function qualityBadge(q) {{
    const map = {{ VERIFIED: 'b-green', CAUTION: 'b-amber', REJECTED: 'b-red', UNVERIFIED: 'b-gray' }};
    return el('span', {{ className: 'badge ' + (map[q] || 'b-gray') }}, q || 'UNVERIFIED');
  }}

  // Accessible Tabs + Arrow/Home/End keyboard support
  const tabs = Array.from(document.querySelectorAll('[role="tab"]'));
  const panels = Array.from(document.querySelectorAll('[role="tabpanel"]'));

  function activateTab(tab, moveFocus) {{
    const targetId = tab.getAttribute('aria-controls');
    tabs.forEach(t => {{
      const active = t === tab;
      t.classList.toggle('active', active);
      t.setAttribute('aria-selected', active ? 'true' : 'false');
      t.setAttribute('tabindex', active ? '0' : '-1');
    }});
    panels.forEach(p => {{
      p.hidden = (p.id !== targetId);
    }});
    if (moveFocus) tab.focus();
    if (tab.parentElement.scrollWidth > tab.parentElement.clientWidth) {{
      tab.scrollIntoView({{ block: "nearest", inline: "nearest" }});
    }}
  }}

  tabs.forEach((tab, idx) => {{
    tab.addEventListener('click', () => activateTab(tab, false));
    tab.addEventListener('keydown', e => {{
      let next = null;
      if (e.key === 'ArrowRight') next = (idx + 1) % tabs.length;
      else if (e.key === 'ArrowLeft') next = (idx - 1 + tabs.length) % tabs.length;
      else if (e.key === 'Home') next = 0;
      else if (e.key === 'End') next = tabs.length - 1;
      if (next !== null) {{
        e.preventDefault();
        activateTab(tabs[next], true);
      }}
    }});
  }});

  // Accessible Lightbox with focus restoration
  const lightbox = document.getElementById('lightbox');
  const lbImg = document.getElementById('lbImg');
  const lbTitle = document.getElementById('lbTitle');
  const lbCloseBtn = document.getElementById('lbCloseBtn');
  let lastTrigger = null;

  function openLightbox(src, title, triggerEl) {{
    if (!lightbox || !lbImg || !src || !String(src).startsWith('assets/')) return;
    lastTrigger = triggerEl || document.activeElement;
    lbImg.setAttribute('src', src);
    lbImg.setAttribute('alt', title || 'Chart preview');
    if (lbTitle) lbTitle.textContent = title || 'Chart Preview';
    lightbox.hidden = false;
    if (lbCloseBtn) lbCloseBtn.focus();
  }}
  function closeLightbox() {{
    if (!lightbox || lightbox.hidden) return;
    lightbox.hidden = true;
    if (lbImg) lbImg.removeAttribute('src');
    if (lastTrigger && typeof lastTrigger.focus === 'function') lastTrigger.focus();
    lastTrigger = null;
  }}
  if (lbCloseBtn) lbCloseBtn.addEventListener('click', closeLightbox);
  if (lightbox) {{
    lightbox.addEventListener('click', e => {{
      if (e.target === lightbox) closeLightbox();
    }});
    lightbox.addEventListener('keydown', e => {{
      if (e.key === 'Escape') {{
        e.preventDefault();
        closeLightbox();
      }} else if (e.key === 'Tab') {{
        e.preventDefault();
        if (lbCloseBtn) lbCloseBtn.focus();
      }}
    }});
  }}
  document.addEventListener('keydown', e => {{
    if (e.key === 'Escape' && lightbox && !lightbox.hidden) closeLightbox();
  }});

  function toggleMemo(memoId, triggerRow) {{
    const mRow = document.getElementById(memoId);
    if (!mRow) return;
    const opening = mRow.hidden;
    mRow.hidden = !opening;
    if (triggerRow) {{
      triggerRow.classList.toggle('expanded', opening);
      const btn = triggerRow.querySelector('.memo-toggle');
      if (btn) btn.setAttribute('aria-expanded', opening ? 'true' : 'false');
    }}
  }}

  // Event delegation for memos, chart triggers, and expand-all buttons
  document.addEventListener('click', e => {{
    const target = e.target;
    if (!(target instanceof Element)) return;

    const lbBtn = target.closest('[data-lb-src]');
    if (lbBtn) {{
      e.stopPropagation();
      openLightbox(lbBtn.getAttribute('data-lb-src'), lbBtn.getAttribute('data-lb-title'), lbBtn);
      return;
    }}

    const expBtn = target.closest('[data-expand-tbody]');
    if (expBtn) {{
      const tbody = document.getElementById(expBtn.getAttribute('data-expand-tbody'));
      if (!tbody) return;
      const memos = Array.from(tbody.querySelectorAll('tr.memo-row'));
      if (memos.length === 0) return;
      const dataRows = Array.from(tbody.querySelectorAll('tr.data-row'));
      const anyClosed = memos.some(r => r.hidden);
      memos.forEach(r => {{ r.hidden = !anyClosed; }});
      dataRows.forEach(r => {{
        r.classList.toggle('expanded', anyClosed);
        const btn = r.querySelector('.memo-toggle');
        if (btn) btn.setAttribute('aria-expanded', anyClosed ? 'true' : 'false');
      }});
      expBtn.textContent = anyClosed ? 'Collapse All Memos' : 'Expand All Memos';
      return;
    }}

    const memoBtn = target.closest('.memo-toggle');
    if (memoBtn) {{
      e.stopPropagation();
      const memoId = memoBtn.getAttribute('aria-controls');
      toggleMemo(memoId, memoBtn.closest('tr.data-row'));
      return;
    }}

    const dataRow = target.closest('tr.data-row');
    if (dataRow && !target.closest('button, a, input, select')) {{
      const memoId = dataRow.getAttribute('data-memo-target');
      if (memoId) toggleMemo(memoId, dataRow);
    }}
  }});

  function buildMemoRowDom(item, memoId, colspan) {{
    const cavCls = item.quality === 'CAUTION' ? ' cav' : (item.quality === 'REJECTED' ? ' rej' : '');
    const reasonsNode = (item.reasons && item.reasons.length)
      ? el('ul', null, item.reasons.map(r => el('li', null, r)))
      : el('p', {{ className: 'muted-note' }}, 'No specific audit reasons recorded.');
    const notesNode = (item.notes && item.notes.length)
      ? el('ul', null, item.notes.map(n => el('li', null, n)))
      : el('p', {{ className: 'muted-note' }}, 'No additional research notes recorded.');

    let yldStr = fmtNum(item.base_yield_pct, 2, '%');
    if (typeof item.base_yield_pct === 'number' && typeof DATA.tbill_pct === 'number') {{
      const diff = item.base_yield_pct - DATA.tbill_pct;
      yldStr += ' (' + (diff >= 0 ? '+' : '') + diff.toFixed(2) + '% vs T-Bill)';
    }}
    let stopStr = fmtPrice(item.stop);
    if (typeof item.stop === 'number' && typeof item.price === 'number' && item.price > 0) {{
      const dist = ((item.stop - item.price) / item.price) * 100;
      stopStr += ' (' + (dist >= 0 ? '+' : '') + dist.toFixed(1) + '%)';
    }}
    const tgtStr = (Array.isArray(item.targets) && item.targets.length)
      ? item.targets.map((t, i) => {{
          let s = 'T' + (i + 1) + ': ' + fmtPrice(t);
          if (typeof item.price === 'number' && item.price > 0) {{
            const up = ((t - item.price) / item.price) * 100;
            s += ' (' + (up >= 0 ? '+' : '') + up.toFixed(1) + '%)';
          }}
          return s;
        }}).join(', ')
      : '—';

    function kvRow(label, val, mono) {{
      return el('div', null, [
        el('dt', null, label),
        el('dd', mono ? {{ className: 'mono' }} : null, val),
      ]);
    }}

    let chartsNode = null;
    if (Array.isArray(item.charts) && item.charts.length) {{
      chartsNode = el('div', {{ className: 'memo-charts' }}, [
        el('h5', null, 'Local Chart Assets'),
        el('div', {{ className: 'memo-chart-grid' }}, item.charts.map(ch =>
          el('button', {{
            type: 'button',
            className: 'chart-thumb-btn',
            'data-lb-src': ch.url,
            'data-lb-title': item.ticker + ' — ' + ch.name,
          }}, [
            el('img', {{ src: ch.url, alt: item.ticker + ' chart ' + ch.name, loading: 'lazy' }}),
            el('span', null, ch.name),
          ])
        )),
      ]);
    }}

    const panel = el('div', {{ className: 'memo-panel' + cavCls }}, [
      el('div', {{ className: 'memo-head' }}, [
        qualityBadge(item.quality),
        el('strong', null, item.ticker),
        el('span', {{ className: 'memo-sector' }}, item.sector),
        el('span', {{ className: 'memo-sleeves' }}, (item.sleeves || []).map(s =>
          el('span', {{ className: 'badge b-gray' }}, sleeveLabel(s))
        )),
      ]),
      el('div', {{ className: 'memo-grid' }}, [
        el('div', {{ className: 'memo-sec' }}, [el('h5', null, 'Audit Verdict & Reasons'), reasonsNode]),
        el('div', {{ className: 'memo-sec' }}, [
          el('h5', null, 'Valuation, Yield & Balance Sheet'),
          el('dl', {{ className: 'kv-list' }}, [
            kvRow('Price', fmtPrice(item.price), true),
            kvRow('Screen Score', fmtNum(item.score, 2), true),
            kvRow('Base Cash Yield', yldStr, true),
            kvRow('Debt / Equity', fmtNum(item.debt_to_equity, 2, 'x'), true),
            kvRow('Range Sample', fmtRangeN(item.range_n), true),
          ]),
        ]),
        el('div', {{ className: 'memo-sec cat' }}, [
          el('h5', null, 'Timing & Risk Levels'),
          el('dl', {{ className: 'kv-list' }}, [
            kvRow('Entry Timing', item.timing || '—', false),
            kvRow('Stop Level', stopStr, true),
            kvRow('Targets', tgtStr, true),
          ]),
        ]),
        el('div', {{ className: 'memo-sec risk' }}, [el('h5', null, 'Per-Ticker Notes'), notesNode]),
      ]),
      chartsNode,
    ]);

    return el('tr', {{ className: 'memo-row', id: memoId, hidden: true }}, [
      el('td', {{ colspan: String(colspan) }}, [panel]),
    ]);
  }}

  // Model Portfolio Dynamic Order Sizer
  const budgetInput = document.getElementById('budgetInput');
  const execBody = document.getElementById('execTableBody');
  const execKpis = document.getElementById('execKpis');
  let portfolioFilter = 'ALL';

  function renderPortfolio() {{
    if (!execBody || !execKpis) return;
    const expBtn = document.querySelector('[data-expand-tbody="execTableBody"]');
    if (expBtn) expBtn.textContent = 'Expand All Memos';
    const rawBudget = budgetInput ? Number(budgetInput.value) : 1000000;
    const budget = (Number.isFinite(rawBudget) && rawBudget > 0) ? rawBudget : 0;
    const allRows = Array.isArray(DATA.portfolio) ? DATA.portfolio : [];
    const rows = allRows.filter(r => portfolioFilter === 'ALL' || r.quality === portfolioFilter);

    let totalWt = 0, totalCost = 0, totalRisk = 0, totalDiv = 0, yldSum = 0, yldWt = 0;
    const sectorMap = Object.create(null);
    execBody.textContent = '';

    if (rows.length === 0) {{
      execBody.appendChild(el('tr', null, [
        el('td', {{ colspan: '10', className: 'empty-state' }},
          allRows.length === 0
            ? 'No model portfolio allocations were generated for this research run.'
            : 'No model portfolio positions match the selected quality filter.'
        ),
      ]));
    }} else {{
      rows.forEach(r => {{
        const wt = (typeof r.weight_pct === 'number' && Number.isFinite(r.weight_pct) && r.weight_pct > 0) ? r.weight_pct : 0;
        totalWt += wt;
        const alloc = budget * (wt / 100);
        const validPrice = (typeof r.price === 'number' && Number.isFinite(r.price) && r.price > 0);
        const shares = validPrice ? Math.floor(alloc / r.price) : 0;
        const cost = validPrice ? (shares * r.price) : 0;
        const riskTk = (validPrice && typeof r.stop === 'number' && r.stop < r.price) ? (shares * (r.price - r.stop)) : 0;
        const divYr = (typeof r.base_yield_pct === 'number' && cost > 0) ? (cost * r.base_yield_pct / 100) : null;

        totalCost += cost;
        totalRisk += riskTk;
        if (divYr !== null) totalDiv += divYr;
        if (typeof r.base_yield_pct === 'number' && wt > 0) {{
          yldSum += r.base_yield_pct * wt;
          yldWt += wt;
        }}
        sectorMap[r.sector] = (sectorMap[r.sector] || 0) + wt;

        const memoId = 'memo-port-' + r.pid;
        const chartBtns = (r.charts || []).slice(0, 2).map(ch =>
          el('button', {{
            type: 'button',
            className: 'view-btn',
            'data-lb-src': ch.url,
            'data-lb-title': r.ticker + ' — ' + ch.name,
          }}, 'Chart')
        );

        const sleevesCell = el('td', {{ className: 'sleeves-cell' }},
          (r.sleeves && r.sleeves.length)
            ? r.sleeves.map(s => el('span', {{ className: 'badge b-gray' }}, sleeveLabel(s)))
            : '—'
        );

        const divCell = divYr !== null
          ? el('td', {{ className: 'num' }}, [
              el('span', {{ className: 'mono pos-txt' }}, fmtTkInt(divYr)),
              el('span', {{ className: 'sec-sub' }}, '(' + fmtNum(r.base_yield_pct, 2, '%') + ')'),
            ])
          : el('td', {{ className: 'num mono muted-txt' }}, '—');

        const tr = el('tr', {{ className: 'data-row', 'data-memo-target': memoId }}, [
          el('td', null, [
            el('span', {{ className: 'tkr' }}, r.ticker),
            el('span', {{ className: 'sec-sub' }}, r.sector + ' · ' + fmtPrice(r.price)),
          ]),
          el('td', null, [qualityBadge(r.quality)]),
          sleevesCell,
          el('td', null, r.timing || '—'),
          el('td', {{ className: 'num mono' }}, [el('strong', null, wt.toFixed(1) + '%')]),
          el('td', {{ className: 'num mono' }}, [
            cost > 0 ? fmtTkInt(cost) : '—',
            el('span', {{ className: 'sec-sub' }}, shares.toLocaleString('en-US') + ' shares'),
          ]),
          el('td', {{ className: 'num mono neg-txt' }}, [
            fmtPrice(r.stop),
            riskTk > 0 ? el('span', {{ className: 'sec-sub' }}, '-' + fmtTkInt(riskTk)) : null,
          ]),
          el('td', {{ className: 'num mono' }}, fmtTargets(r.targets)),
          divCell,
          el('td', {{ className: 'actions-cell' }}, [
            el('button', {{
              type: 'button',
              className: 'thesis-btn memo-toggle',
              'aria-expanded': 'false',
              'aria-controls': memoId,
            }}, 'Memo'),
            ...chartBtns,
          ]),
        ]);
        execBody.appendChild(tr);
        execBody.appendChild(buildMemoRowDom(r, memoId, 10));
      }});
    }}

    const unallocated = Math.max(0, 100 - totalWt);
    const avgYld = yldWt > 0 ? (yldSum / yldWt) : null;
    const riskPct = totalCost > 0 ? (totalRisk / totalCost * 100) : 0;
    let topSecName = 'None', topSecWt = 0;
    for (const [sec, w] of Object.entries(sectorMap)) {{
      if (w > topSecWt) {{ topSecName = sec; topSecWt = w; }}
    }}

    execKpis.textContent = '';
    execKpis.appendChild(el('div', {{ className: 'kpi' }}, [
      el('div', {{ className: 'k-lbl' }}, 'Model Deployed (' + totalWt.toFixed(1) + '% Wt)'),
      el('div', {{ className: 'k-val' }}, fmtTkInt(totalCost)),
      el('div', {{ className: 'k-sub' }}, rows.length + ' model positions · ' + unallocated.toFixed(1) + '% unallocated cash'),
    ]));
    execKpis.appendChild(el('div', {{ className: 'kpi pos' }}, [
      el('div', {{ className: 'k-lbl' }}, 'Est. Annual Cash Dividends'),
      el('div', {{ className: 'k-val' }}, totalDiv > 0 ? fmtTkInt(totalDiv) : '—'),
      el('div', {{ className: 'k-sub' }}, [
        'Weighted base yield: ',
        el('strong', null, fmtNum(avgYld, 2, '%')),
      ]),
    ]));
    execKpis.appendChild(el('div', {{ className: 'kpi neg' }}, [
      el('div', {{ className: 'k-lbl' }}, 'Modeled Risk to Stops'),
      el('div', {{ className: 'k-val' }}, totalRisk > 0 ? ('-' + fmtTkInt(totalRisk)) : '—'),
      el('div', {{ className: 'k-sub' }}, riskPct.toFixed(2) + '% of deployed model capital'),
    ]));
    execKpis.appendChild(el('div', {{ className: 'kpi amber' }}, [
      el('div', {{ className: 'k-lbl' }}, 'Largest Sector Exposure'),
      el('div', {{ className: 'k-val' }}, topSecWt.toFixed(1) + '%'),
      el('div', {{ className: 'k-sub' }}, topSecName),
    ]));
  }}

  if (budgetInput) budgetInput.addEventListener('input', renderPortfolio);
  document.querySelectorAll('.preset-btn').forEach(btn => {{
    btn.addEventListener('click', () => {{
      document.querySelectorAll('.preset-btn').forEach(b => {{
        b.classList.remove('active');
        b.setAttribute('aria-pressed', 'false');
      }});
      btn.classList.add('active');
      btn.setAttribute('aria-pressed', 'true');
      if (budgetInput) budgetInput.value = btn.getAttribute('data-budget') || '1000000';
      renderPortfolio();
    }});
  }});
  document.querySelectorAll('[data-pfilter]').forEach(btn => {{
    btn.addEventListener('click', () => {{
      document.querySelectorAll('[data-pfilter]').forEach(b => {{
        b.classList.remove('active');
        b.setAttribute('aria-pressed', 'false');
      }});
      btn.classList.add('active');
      btn.setAttribute('aria-pressed', 'true');
      portfolioFilter = btn.getAttribute('data-pfilter') || 'ALL';
      renderPortfolio();
    }});
  }});

  // Search & Risk Ledger Filtering & Sorting
  const ledgerBody = document.getElementById('ledgerTableBody');
  const ledgerSearch = document.getElementById('ledgerSearch');
  const ledgerSleeve = document.getElementById('ledgerSleeve');
  const ledgerSort = document.getElementById('ledgerSort');
  const ledgerCount = document.getElementById('ledgerCount');
  let qualityFilter = 'ALL';

  function renderLedger() {{
    if (!ledgerBody) return;
    const expBtn = document.querySelector('[data-expand-tbody="ledgerTableBody"]');
    if (expBtn) expBtn.textContent = 'Expand All Memos';
    const all = Array.isArray(DATA.candidates) ? DATA.candidates : [];
    const q = (ledgerSearch ? ledgerSearch.value : '').trim().toLowerCase();
    const sl = ledgerSleeve ? ledgerSleeve.value : 'ALL';
    const sortBy = ledgerSort ? ledgerSort.value : 'default';

    let rows = all.filter(c => {{
      if (qualityFilter !== 'ALL' && c.quality !== qualityFilter) return false;
      if (sl !== 'ALL' && !(c.sleeves || []).includes(sl)) return false;
      if (q) {{
        const hay = [
          c.ticker, c.sector, c.quality, c.timing,
          ...(c.sleeves || []).map(sleeveLabel),
          ...(c.reasons || []),
          ...(c.notes || []),
        ].join(' ').toLowerCase();
        if (!hay.includes(q)) return false;
      }}
      return true;
    }});

    if (sl !== 'ALL') {{
      rows = rows.map(c => ({{ ...c, score: c.scores[sl] ?? c.score }}));
    }}
    const cmpNumDesc = (a, b) => {{
      const aOk = typeof a === 'number' && Number.isFinite(a);
      const bOk = typeof b === 'number' && Number.isFinite(b);
      if (!aOk && !bOk) return 0;
      if (!aOk) return 1;
      if (!bOk) return -1;
      return b - a;
    }};
    const cmpNumAsc = (a, b) => {{
      const aOk = typeof a === 'number' && Number.isFinite(a);
      const bOk = typeof b === 'number' && Number.isFinite(b);
      if (!aOk && !bOk) return 0;
      if (!aOk) return 1;
      if (!bOk) return -1;
      return a - b;
    }};

    if (sortBy === 'score_desc' || (sl !== 'ALL' && sortBy === 'default')) {{
      rows = rows.slice().sort((a, b) => cmpNumDesc(a.score, b.score));
    }} else if (sortBy === 'yield_desc') {{
      rows = rows.slice().sort((a, b) => cmpNumDesc(a.base_yield_pct, b.base_yield_pct));
    }} else if (sortBy === 'de_asc') {{
      rows = rows.slice().sort((a, b) => cmpNumAsc(a.debt_to_equity, b.debt_to_equity));
    }} else if (sortBy === 'ticker_asc') {{
      rows = rows.slice().sort((a, b) => String(a.ticker).localeCompare(String(b.ticker)));
    }}

    if (ledgerCount) {{
      ledgerCount.textContent = 'Showing ' + rows.length + ' of ' + all.length + ' candidates';
    }}
    ledgerBody.textContent = '';

    if (rows.length === 0) {{
      ledgerBody.appendChild(el('tr', null, [
        el('td', {{ colspan: '10', className: 'empty-state' }}, 'No candidates match the current search and filters.'),
      ]));
      return;
    }}

    const thresh = DATA.low_range_threshold || 15;
    rows.forEach(c => {{
      const memoId = 'memo-ledger-' + c.cid;
      const chartBtns = (c.charts || []).slice(0, 2).map(ch =>
        el('button', {{
          type: 'button',
          className: 'view-btn',
          'data-lb-src': ch.url,
          'data-lb-title': c.ticker + ' — ' + ch.name,
        }}, 'Chart')
      );
      const lowSample = (typeof c.range_n === 'number' && c.range_n < thresh);
      const tr = el('tr', {{ className: 'data-row', 'data-memo-target': memoId }}, [
        el('td', null, [
          el('span', {{ className: 'tkr' }}, c.ticker),
          el('span', {{ className: 'sec-sub' }}, c.sector),
        ]),
        el('td', null, [qualityBadge(c.quality)]),
        el('td', {{ className: 'num mono' }}, fmtPrice(c.price)),
        el('td', {{ className: 'num mono' }}, [el('strong', null, fmtNum(c.score, 2))]),
        el('td', {{ className: 'num mono' }}, fmtNum(c.base_yield_pct, 2, '%')),
        el('td', {{ className: 'num mono' }}, fmtNum(c.debt_to_equity, 2, 'x')),
        el('td', {{ className: 'mono' + (lowSample ? ' warn-txt' : '') }}, fmtRangeN(c.range_n)),
        el('td', {{ className: 'sleeves-cell' }},
          (c.sleeves && c.sleeves.length)
            ? c.sleeves.map(s => el('span', {{ className: 'badge b-gray' }}, sleeveLabel(s)))
            : '—'
        ),
        el('td', {{ className: 'reason-cell' }}, (c.reasons && c.reasons.length) ? c.reasons.join('; ') : '—'),
        el('td', {{ className: 'actions-cell' }}, [
          el('button', {{
            type: 'button',
            className: 'thesis-btn memo-toggle',
            'aria-expanded': 'false',
            'aria-controls': memoId,
          }}, 'Memo'),
          ...chartBtns,
        ]),
      ]);
      ledgerBody.appendChild(tr);
      ledgerBody.appendChild(buildMemoRowDom(c, memoId, 10));
    }});
  }}

  if (ledgerSearch) ledgerSearch.addEventListener('input', renderLedger);
  if (ledgerSleeve) ledgerSleeve.addEventListener('change', renderLedger);
  if (ledgerSort) ledgerSort.addEventListener('change', renderLedger);
  document.querySelectorAll('[data-qfilter]').forEach(btn => {{
    btn.addEventListener('click', () => {{
      document.querySelectorAll('[data-qfilter]').forEach(b => {{
        b.classList.remove('active');
        b.setAttribute('aria-pressed', 'false');
      }});
      btn.classList.add('active');
      btn.setAttribute('aria-pressed', 'true');
      qualityFilter = btn.getAttribute('data-qfilter') || 'ALL';
      renderLedger();
    }});
  }});
}})();
</script>
</body>
</html>
"""


def render_investor(workdir: Path | str) -> InvestorRenderResult:
    """Read ``<workdir>/reports/research.json`` and write ``web/index.html`` + ``reports/investor.md``."""
    root_dir = Path(workdir)
    payload = load_research_payload(root_dir)

    web_dir = root_dir / "web"
    reports_dir = root_dir / "reports"
    web_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    html_path = web_dir / "index.html"
    md_path = reports_dir / "investor.md"

    html_content = render_investor_html(payload)
    md_content = render_investor_markdown(payload)

    html_path.write_text(html_content, encoding="utf-8")
    md_path.write_text(md_content, encoding="utf-8")

    return InvestorRenderResult(html_path=html_path, markdown_path=md_path)
