"""Typed domain contracts, provenance records, diagnostics, and verdict enums for DSE trading analysis."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Any

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FILING_PERIOD_RE = re.compile(r"^(20\d{2})-(Q[1-4]|H[12]|9M|FY)$", re.IGNORECASE)
ALLOWED_FUNDAMENTAL_VERDICTS = frozenset(
    {
        "CLEAN_COMPOUNDER",
        "QUALITY_HOLD",
        "FAIR_VALUE",
        "WATCHLIST",
        "WEAK_MOMENTUM_ONLY",
        "AVOID",
        "DISTRESSED",
        "DISQUALIFIED",
    }
)


def is_finite_number(value: Any) -> bool:
    """Return True if value is a finite int/float (excluding bool/NaN/Inf)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def validate_iso_date(value: str, field_name: str = "date") -> str:
    """Validate strict YYYY-MM-DD calendar date string."""
    s = str(value).strip()
    if not ISO_DATE_RE.match(s):
        raise ValueError(f"{field_name} must be YYYY-MM-DD; got {value!r}")
    date.fromisoformat(s)
    return s


class DiagnosticSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class MarketCategory(str, Enum):
    A = "A"
    B = "B"
    Z = "Z"
    N = "N"
    G = "G"
    UNKNOWN = "UNKNOWN"


class MarketRegime(str, Enum):
    PARABOLIC_RUN = "PARABOLIC_RUN"
    BASE_BREAKOUT = "BASE_BREAKOUT"
    UPTREND_PULLBACK = "UPTREND_PULLBACK"
    RANGE_CONSOLIDATION = "RANGE_CONSOLIDATION"
    OVERSOLD_SELLOFF = "OVERSOLD_SELLOFF"
    DOWNTREND = "DOWNTREND"


class VerdictCode(str, Enum):
    EXIT_100_REMAINING = "EXIT_100_REMAINING"
    EXIT_FINAL_100_TARGET2 = "EXIT_FINAL_100_TARGET2"
    TRIM_50_OF_REMAINING_TARGET1 = "TRIM_50_OF_REMAINING_TARGET1"
    DEFENSIVE_TRIM_50_WEAK_BOUNCE = "DEFENSIVE_TRIM_50_WEAK_BOUNCE"
    WATCH_CLOSELY_DEFENSIVE = "WATCH_CLOSELY_DEFENSIVE"
    HOLD_BUT_WATCH_ROTATION = "HOLD_BUT_WATCH_ROTATION"
    HOLD_QUIET_CONSOLIDATION = "HOLD_QUIET_CONSOLIDATION"
    HOLD_MOMENTUM_RECOVERING = "HOLD_MOMENTUM_RECOVERING"
    HOLD_BULLISH_BREAKOUT = "HOLD_BULLISH_BREAKOUT"
    NO_POSITION_AVOID_CHASING = "NO_POSITION_AVOID_CHASING"
    NO_POSITION_WAIT_PULLBACK = "NO_POSITION_WAIT_PULLBACK"
    NO_POSITION_BUY_ZONE = "NO_POSITION_BUY_ZONE"


def format_ordinal(value: float | int | None) -> str:
    """Format an integer/percentile rank with the proper English ordinal suffix (1st, 2nd, 3rd, 4th)."""
    if value is None:
        return "—"
    n = int(round(float(value)))
    if 11 <= (n % 100) <= 13:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


@dataclass(frozen=True)
class SourceInfo:
    """Provenance record for any external or cached input."""

    source: str
    as_of: str
    scope: str
    delayed_minutes: int | None = None
    path_or_url: str | None = None
    cache_hit: bool = False


@dataclass(frozen=True)
class Diagnostic:
    """Non-fatal operational warning, myopia alert, or data caveat collected at boundaries."""

    code: str
    severity: DiagnosticSeverity
    message: str
    remediation: str | None = None


@dataclass(frozen=True)
class OHLCVBar:
    date: str  # YYYY-MM-DD (daily) or ISO timestamp (intraday)
    open: float
    high: float
    low: float
    close: float
    volume: float

    def __post_init__(self) -> None:
        if not self.date or len(self.date) < 10:
            raise ValueError(f"Invalid OHLCVBar date: {self.date!r}")
        validate_iso_date(self.date[:10], "OHLCVBar.date")
        for fld in ("open", "high", "low", "close", "volume"):
            val = getattr(self, fld)
            if not is_finite_number(val):
                raise ValueError(f"OHLCVBar.{fld} must be finite; got {val!r}")
        if self.close < 0 or self.volume < 0 or self.high < self.low:
            raise ValueError(
                f"Invalid OHLCVBar values on {self.date}: o={self.open}, h={self.high}, l={self.low}, c={self.close}, v={self.volume}"
            )


@dataclass(frozen=True)
class SnapshotQuote:
    """Normalized live/delayed market snapshot for one DSE symbol."""

    ticker: str
    name: str
    close: float
    open: float
    high: float
    low: float
    change_pct: float
    volume: float
    industry: str | None = None
    sector: str | None = None
    avg_volume_10d: float | None = None
    relative_volume_10d: float | None = None
    market_cap_bdt: float | None = None
    pe_ttm: float | None = None
    pb_ratio: float | None = None
    dividend_yield_pct: float | None = None
    eps_ttm: float | None = None
    perf_1w: float | None = None
    perf_1m: float | None = None
    perf_ytd: float | None = None
    price_52w_high: float | None = None
    price_52w_low: float | None = None
    rsi_tv: float | None = None
    adx_tv: float | None = None
    atr_tv: float | None = None
    sma5_tv: float | None = None
    sma20_tv: float | None = None
    sma50_tv: float | None = None
    sma200_tv: float | None = None
    macd_tv: float | None = None
    macd_signal_tv: float | None = None
    bb_upper_tv: float | None = None
    recommend_all: float | None = None


@dataclass(frozen=True)
class IndicatorBundle:
    """Converged full-history technical indicator suite with myopia verification."""

    bars_used: int
    myopia_passed: bool
    close: float
    ret_6d_pct: float | None
    ret_20d_pct: float | None
    rsi_14: float | None
    stoch_k: float | None
    stoch_d: float | None
    williams_r_14: float | None
    cci_20: float | None
    mfi_14: float | None
    macd: float | None
    macd_signal: float | None
    macd_hist: float | None
    sma_5: float | None
    sma_10: float | None
    sma_20: float | None
    sma_50: float | None
    sma_100: float | None
    sma_200: float | None
    ema_9: float | None
    ema_20: float | None
    ema_200: float | None
    adx_14: float | None
    plus_di_14: float | None
    minus_di_14: float | None
    atr_14: float | None
    bb_upper_20: float | None
    bb_lower_20: float | None
    cmf_20: float | None
    ext_above_sma20_pct: float | None
    ext_above_sma200_pct: float | None
    rally_vol_multiple_vs_20d: float | None
    diagnostics: tuple[Diagnostic, ...] = ()
    # Exact unrounded values for 100% prefix parity between live classify_regime and historical backtest (M4-15)
    raw_close: float | None = None
    raw_rsi_14: float | None = None
    raw_ret_6d_pct: float | None = None
    raw_ext_above_sma20_pct: float | None = None
    raw_sma_20: float | None = None
    raw_sma_50: float | None = None
    raw_sma_200: float | None = None


@dataclass(frozen=True)
class SupplyZone:
    low: float
    high: float
    sessions: int
    volume_lakh: float
    float_multiple: float | None


@dataclass(frozen=True)
class StructuralProfile:
    """Multi-year structural ceiling/floor analysis, overhead supply, and float churn."""

    total_bars: int
    first_date: str
    last_date: str
    all_time_high: float
    all_time_high_date: str
    rolling_52w_high: float
    rolling_52w_high_date: str
    prior_52w_high: float
    pre_impulse_52w_high: float
    pre_impulse_52w_high_date: str
    fake_52w_breakout_detected: bool
    impulse_start_date: str | None
    impulse_peak_date: str | None
    impulse_peak_high: float | None
    impulse_gain_pct: float
    impulse_vol_multiple_vs_20d: float | None
    impulse_sessions: int
    free_float_lakh: float | None
    rally_float_churn_pct: float | None
    today_float_churn_pct: float | None
    overhead_supply_zones: tuple[SupplyZone, ...]
    broken_floor_resistance: tuple[float, float] | None
    structural_support_levels: tuple[tuple[str, float], ...]
    diagnostics: tuple[Diagnostic, ...] = ()
    raw_prior_52w_high: float | None = None
    six_session_float_churn_pct: float | None = None


@dataclass(frozen=True)
class RegulatoryProfile:
    """DSE / BSEC (Aug 2026 Margin Rules) / Bangladesh Bank (Mar 2025 & May 2026 Circulars) constraints."""

    category: MarketCategory
    margin_eligible_by_category: bool
    settlement_cycle: str
    audited_eps: float | None
    ttm_eps: float | None
    audited_pe_live: float | None
    ttm_pe_live: float | None
    pe40_audited_ceiling: float | None
    pe40_ttm_ceiling: float | None
    distance_to_margin_cliff_pct: float | None
    margin_disqualified_now: bool
    statutory_margin_ceiling: float | None = None
    statutory_margin_rule: str = "BSEC Margin Rules (Aug 2026): Trailing 4Q P/E <= 40x"
    pb_live: float | None = None
    life_insurer_pb3_ceiling: float | None = None
    bank_npl_pct: float | None = None
    bank_npl_cliff_risk: str | None = None
    bank_dividend_eligible: bool | None = None
    caveats: tuple[str, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()


@dataclass(frozen=True)
class ShareholdingPoint:
    date: str  # YYYY-MM-DD
    sponsor_pct: float
    govt_pct: float
    institute_pct: float
    foreign_pct: float
    public_pct: float

    def __post_init__(self) -> None:
        validate_iso_date(self.date, "ShareholdingPoint.date")
        stakes = (self.sponsor_pct, self.govt_pct, self.institute_pct, self.foreign_pct, self.public_pct)
        if not all(is_finite_number(x) and x >= 0.0 for x in stakes):
            raise ValueError(f"Shareholding percentages must be finite and non-negative; got {stakes}")
        total = sum(stakes)
        if not (98.5 <= total <= 101.5):
            raise ValueError(
                f"Shareholding percentages on {self.date} must sum near 100% (got {total:.2f}% — check omitted --foreign/--govt)"
            )


@dataclass(frozen=True)
class ForensicLedger:
    """Durable, quarterly-updated fundamental & forensic facts persisted in repo memory."""

    ticker: str
    company_name: str
    sector: str
    sub_sector: str
    market_category: str
    latest_filing_period: str  # e.g. "2026-Q3"
    updated_at: str
    total_shares: int | None = None
    paid_up_capital_mn: float | None = None
    audited_eps: float | None = None
    audited_year: str | None = None
    ttm_eps: float | None = None
    annualized_eps: float | None = None
    headline_nav: float | None = None
    tangible_nav_ex_reval: float | None = None
    revaluation_surplus_mn: float | None = None
    last_cash_dividend_pct: float | None = None
    roe_annualized_pct: float | None = None
    tbill_hurdle_pct: float = 11.5
    nocfps_latest: float | None = None
    nocfps_prior: float | None = None
    core_operating_note: str | None = None
    cash_flow_quality_note: str | None = None
    balance_sheet_note: str | None = None
    governance_and_related_party_note: str | None = None
    bank_npl_pct: float | None = None
    bank_provision_shortfall: bool | None = None
    bank_provision_deferral: bool | None = None
    bank_crar_adequate: bool | None = None
    bank_paid_up_capital_cr: float | None = None
    going_concern_qualified: bool | None = None
    operations_suspended: bool | None = None
    credit_rating: str | None = None
    filing_published_date: str | None = None  # ISO YYYY-MM-DD when filing became publicly available (prevents PIT leakage)
    fiscal_year_end_month: int | None = None  # Optional 1..12 (e.g. 6 for June-30 Pharma/Eng/Power, 12 for Banks/Insurers, 3 for Marico)
    fundamental_verdict: str = "UNVERIFIED"
    discoveries: tuple[dict[str, Any], ...] = ()
    sources: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.fiscal_year_end_month is not None and (
            isinstance(self.fiscal_year_end_month, bool)
            or not isinstance(self.fiscal_year_end_month, int)
            or not (1 <= self.fiscal_year_end_month <= 12)
        ):
            raise ValueError(f"fiscal_year_end_month must be an integer in 1..12; got {self.fiscal_year_end_month!r}")


def is_forensic_verified(ledger: ForensicLedger | None) -> bool:
    """Return True ONLY when period matches YYYY-(Q1..Q4|H1|H2|9M|FY), verdict is allowed, and non-empty provenance exists."""
    if ledger is None:
        return False
    period = (ledger.latest_filing_period or "").strip().upper()
    verdict = (ledger.fundamental_verdict or "").strip().upper()
    if not FILING_PERIOD_RE.match(period):
        return False
    if verdict not in ALLOWED_FUNDAMENTAL_VERDICTS:
        return False
    if not any(isinstance(s, str) and bool(s.strip()) for s in (ledger.sources or ())):
        return False
    return True


@dataclass(frozen=True)
class PeerBenchmark:
    """Cross-sectional sub-sector peer rankings & live sector rotation."""

    sub_sector: str
    peer_count: int
    peers_green: int
    peers_red: int
    peers_flat: int
    green_pct: float
    sector_median_chg_pct: float
    ticker_chg_pct: float
    ticker_today_percentile: float | None
    pe_median: float | None
    pe_percentile: float | None
    pb_median: float | None
    pb_percentile: float | None
    div_yield_median: float | None
    div_yield_percentile: float | None
    inst_own_median: float | None
    inst_own_percentile: float | None
    category_a_count: int
    category_b_count: int
    top_peers: tuple[tuple[str, float], ...]
    lagging_peers: tuple[tuple[str, float], ...]
    diagnostics: tuple[Diagnostic, ...] = ()


@dataclass(frozen=True)
class IntradayAnalysis:
    """Intraday tape microstructure: VWAP, up/down/flat volume, swing sequence, and DSE time weighting."""

    session_date: str
    as_of_bst: str
    time_phase: str  # PRE_OPEN | OPEN_1015 | MIDDAY_1200 | PRECLOSE_1340 | CLOSE_1405
    bars_count: int
    open: float
    high: float
    low: float
    last: float
    vwap: float
    vwap_source: str
    price_vs_vwap: float
    volume_lakh: float
    projected_full_day_lakh: float
    up_vol_lakh: float
    down_vol_lakh: float
    flat_vol_lakh: float
    swing_pattern: str
    swing_summary: str
    avg_trade_value_bdt: float | None = None
    block_market_note: str | None = None
    diagnostics: tuple[Diagnostic, ...] = ()


@dataclass(frozen=True)
class BacktestStrategyStat:
    name: str
    mean_pct: float
    median_pct: float
    p25_pct: float
    p75_pct: float


@dataclass(frozen=True)
class RegimeBacktestResult:
    """Empirical forward-return and exit-strategy simulation across historical DSE regimes."""

    regime: MarketRegime
    universe_label: str
    sample_size: int
    low_sample_warning: bool
    target_upside_pct: float
    stop_drawdown_pct: float
    fwd_5d_median_pct: float | None
    fwd_10d_median_pct: float | None
    fwd_20d_median_pct: float | None
    mfe_10d_median_pct: float | None
    mae_10d_median_pct: float | None
    mae_20d_median_pct: float | None
    prob_hit_target1_10d_pct: float | None
    prob_breach_stop_10d_pct: float | None
    strategies: tuple[BacktestStrategyStat, ...]
    true_max_dd_20d_median_pct: float | None = None
    prob_target_before_stop_10d_pct: float | None = None
    prob_stop_before_target_10d_pct: float | None = None
    prob_both_same_bar_10d_pct: float | None = None
    prob_neither_10d_pct: float | None = None
    ticker_own_episodes: tuple[dict[str, Any], ...] = ()
    ticker_own_total_episodes: int = 0
    corpus_as_of: str | None = None
    corpus_tickers: int = 0
    diagnostics: tuple[Diagnostic, ...] = ()


@dataclass(frozen=True)
class PositionState:
    """User's live holding state & persistent committed trade plan (supports partial fills & monotonic trailing stop)."""

    ticker: str
    avg_cost: float
    original_shares: int | None = None
    sold_fraction: float = 0.0
    realized_sell_price: float | None = None
    portfolio_weight_pct: float | None = None
    updated_at: str | None = None
    notes: str | None = None
    # Persistent committed trade plan (authoritative across runs until executed or explicitly amended)
    active_stop: float | None = None
    active_vol_break_line: float | None = None
    active_target1_low: float | None = None
    active_target1_high: float | None = None
    active_target2_low: float | None = None
    active_target2_high: float | None = None
    target1_executed: bool = False
    plan_version: int = 1
    plan_created_at: str | None = None
    fills: tuple[dict[str, Any], ...] = ()

    def __post_init__(self) -> None:
        if not is_finite_number(self.avg_cost) or self.avg_cost <= 0.0:
            raise ValueError(f"avg_cost must be finite and positive (got {self.avg_cost!r})")
        if not is_finite_number(self.sold_fraction) or not (0.0 <= self.sold_fraction <= 1.0):
            raise ValueError(f"sold_fraction must be between 0.0 and 1.0 (got {self.sold_fraction!r})")
        if self.sold_fraction > 0.0:
            if self.realized_sell_price is None or not is_finite_number(self.realized_sell_price) or self.realized_sell_price <= 0.0:
                raise ValueError("realized_sell_price must be finite and > 0 whenever sold_fraction > 0")
        elif self.realized_sell_price is not None and (not is_finite_number(self.realized_sell_price) or self.realized_sell_price <= 0.0):
            raise ValueError("realized_sell_price must be finite and > 0 when provided")
        if self.portfolio_weight_pct is not None and (
            not is_finite_number(self.portfolio_weight_pct) or not (0.0 < self.portfolio_weight_pct <= 100.0)
        ):
            raise ValueError(f"portfolio_weight_pct must be in (0, 100]; got {self.portfolio_weight_pct!r}")
        if self.original_shares is not None and (isinstance(self.original_shares, bool) or not isinstance(self.original_shares, int) or self.original_shares <= 0):
            raise ValueError(f"original_shares must be a positive integer; got {self.original_shares!r}")
        if isinstance(self.plan_version, bool) or not isinstance(self.plan_version, int) or self.plan_version < 1:
            raise ValueError(f"plan_version must be an integer >= 1; got {self.plan_version!r}")
        if self.target1_executed and self.sold_fraction <= 0.0:
            raise ValueError("target1_executed cannot be True when sold_fraction == 0.0")
        for fld in ("active_stop", "active_vol_break_line", "active_target1_low", "active_target1_high", "active_target2_low", "active_target2_high"):
            val = getattr(self, fld)
            if val is not None:
                if not is_finite_number(val) or val <= 0.0:
                    raise ValueError(f"{fld} must be finite and positive when provided; got {val!r}")
                if abs(round(float(val) * 10.0) - float(val) * 10.0) > 1e-6:
                    raise ValueError(f"{fld} must align to DSE ৳0.10 tick increments; got {val!r}")
        targets = (self.active_target1_low, self.active_target1_high, self.active_target2_low, self.active_target2_high)
        if any(t is not None for t in targets) and not all(t is not None for t in targets):
            raise ValueError("Committed target bounds must be all-or-none (active_target1_low/high and active_target2_low/high).")
        if all(t is not None for t in targets):
            t1l, t1h, t2l, t2h = targets
            assert t1l is not None and t1h is not None and t2l is not None and t2h is not None
            if t1l > t1h:
                raise ValueError(f"Inverted committed Target 1: {t1l} > {t1h}")
            if t2l > t2h:
                raise ValueError(f"Inverted committed Target 2: {t2l} > {t2h}")
            if (t1l, t1h) != (t2l, t2h) and t1h >= t2l:
                raise ValueError(f"Overlapping committed Target 1 ({t1l}-{t1h}) and Target 2 ({t2l}-{t2h})")
            if self.active_stop is not None and self.active_stop >= t2l:
                raise ValueError(f"Committed active_stop ({self.active_stop}) must sit strictly below Target 2 ({t2l})")
            if self.active_vol_break_line is not None and self.active_vol_break_line >= t2l:
                raise ValueError(
                    f"Committed active_vol_break_line ({self.active_vol_break_line}) must sit strictly below Target 2 ({t2l})"
                )
        if self.active_stop is not None and self.active_vol_break_line is not None and self.active_vol_break_line < self.active_stop:
            raise ValueError(
                f"Committed active_vol_break_line ({self.active_vol_break_line}) cannot be below active_stop ({self.active_stop})"
            )


@dataclass(frozen=True)
class ExitStep:
    direction: str  # "downside" | "upside" | "entry" | "immediate"
    condition_plain: str
    trigger_price_low: float | None
    trigger_price_high: float | None
    sell_pct_of_remaining: int
    sell_pct_of_original: int | None
    rationale_plain: str
    action_label: str = "Sell"  # "Sell" | "Buy" | "Wait"


@dataclass(frozen=True)
class TradeDecision:
    """Deterministic trading call synthesized from price, volume, sector, structure, and regulations."""

    ticker: str
    regime: MarketRegime
    verdict: VerdictCode
    has_position: bool
    headline_plain: str
    outlook_plain: str
    hard_stop_price: float
    defensive_watch_low: float
    defensive_watch_high: float
    heavy_volume_mark_lakh: float
    weak_bounce_max_lakh: float
    target1_zone: tuple[float, float]
    target2_zone: tuple[float, float]
    exit_ladder: tuple[ExitStep, ...]
    blended_pnl_now_pct: float | None
    blended_pnl_at_stop_pct: float | None
    blended_pnl_at_targets_pct: float | None
    vol_break_line: float = 0.0
    plan_revision_note: str | None = None
    diagnostics: tuple[Diagnostic, ...] = ()


@dataclass(frozen=True)
class AnalysisBundle:
    """Complete deterministic output for one ticker analysis run."""

    ticker: str
    generated_at_bst: str
    quote: SnapshotQuote
    dsex_close: float | None
    dsex_change_pct: float | None
    indicators: IndicatorBundle
    structure: StructuralProfile
    regulatory: RegulatoryProfile
    forensic: ForensicLedger | None
    shareholding_history: tuple[ShareholdingPoint, ...]
    shareholding_summary: dict[str, Any]
    peers: PeerBenchmark | None
    intraday: IntradayAnalysis | None
    backtest_all: RegimeBacktestResult | None
    backtest_sector: RegimeBacktestResult | None
    position: PositionState | None
    decision: TradeDecision
    sources: tuple[SourceInfo, ...]
    diagnostics: tuple[Diagnostic, ...]
    warmup_comparison: dict[str, Any] | None = None
    backtest_extreme_all: RegimeBacktestResult | None = None
    backtest_extreme_sector: RegimeBacktestResult | None = None
