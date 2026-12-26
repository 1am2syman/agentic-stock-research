"""DSE AI Trading — deterministic trading-call engine, incremental ticker memory, and renderers."""

from .contracts import (
    AnalysisBundle,
    Diagnostic,
    DiagnosticSeverity,
    ForensicLedger,
    MarketCategory,
    MarketRegime,
    OHLCVBar,
    PositionState,
    SourceInfo,
    TradeDecision,
    VerdictCode,
)

__version__ = "1.1.0"

__all__ = [
    "__version__",
    "AnalysisBundle",
    "Diagnostic",
    "DiagnosticSeverity",
    "ForensicLedger",
    "MarketCategory",
    "MarketRegime",
    "OHLCVBar",
    "PositionState",
    "SourceInfo",
    "TradeDecision",
    "VerdictCode",
]
