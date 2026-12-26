"""Optional read-only adapter for cached local EcoSoftBD datasets and DSE historical backtest corpus."""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path
from typing import Any

from ..contracts import OHLCVBar, ShareholdingPoint, SourceInfo


def discover_quant_research_dir() -> Path | None:
    """Locate optional local `dse-quant-research/data` directory if present."""
    env_dir = os.environ.get("DSE_QUANT_DATA_DIR")
    if env_dir and Path(env_dir).is_dir():
        return Path(env_dir)
    for cand in (
        Path.home() / "GitHub/misc/dse-quant-research/data",
        Path.cwd() / "dse-quant-research/data",
    ):
        if cand.is_dir():
            return cand
    return None


def load_ecosoft_company(ticker: str, data_dir: Path | None = None) -> tuple[dict[str, Any] | None, SourceInfo | None]:
    base = data_dir or discover_quant_research_dir()
    if base is None:
        return None, None
    p = base / "ecosoft_company" / f"{ticker.upper()}.json"
    if not p.is_file():
        return None, None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    src = SourceInfo(
        source="Local EcoSoftBD Company Cache",
        as_of=str(raw.get("UpdateTime") or "cached"),
        scope="company_fundamentals_and_36m_shareholding",
        path_or_url=str(p),
        cache_hit=True,
    )
    return raw, src


def extract_shareholding_points(eco_raw: dict[str, Any]) -> list[ShareholdingPoint]:
    pts: list[ShareholdingPoint] = []
    for row in eco_raw.get("ShareHoldings", []):
        dt = str(row.get("Date") or "")[:10]
        if not dt:
            continue
        try:
            pts.append(
                ShareholdingPoint(
                    date=dt,
                    sponsor_pct=float(row.get("SharePercentageSponsorDirector") or 0.0),
                    govt_pct=float(row.get("SharePercentageGovt") or 0.0),
                    institute_pct=float(row.get("SharePercentageInstitute") or 0.0),
                    foreign_pct=float(row.get("SharePercentageForeign") or 0.0),
                    public_pct=float(row.get("SharePercentagePublic") or 0.0),
                )
            )
        except Exception:
            continue
    pts.sort(key=lambda x: x.date)
    return pts


def load_peer_metadata_map(data_dir: Path | None = None) -> dict[str, dict[str, Any]]:
    """Build {ticker: {segment, category, inst_pct, sponsor_pct, total_shares}} from cached EcoSoft JSONs."""
    base = data_dir or discover_quant_research_dir()
    if base is None:
        return {}
    eco_dir = base / "ecosoft_company"
    if not eco_dir.is_dir():
        return {}
    out: dict[str, dict[str, Any]] = {}
    for p in eco_dir.glob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            sym = str(d.get("TradingCode") or p.stem).upper()
            out[sym] = {
                "segment": d.get("BusinessSegment"),
                "category": d.get("MarketCategory"),
                "inst_pct": d.get("SharePercentageInstitute"),
                "sponsor_pct": d.get("SharePercentageSponsorDirector"),
                "total_shares": d.get("TotalSecurities"),
                "audited_eps": d.get("LastYearsEps"),
                "nav": d.get("NAV"),
            }
        except Exception:
            continue
    return out


def load_history_corpus(data_dir: Path | None = None) -> dict[str, list[OHLCVBar]]:
    """Load local 5-year DSE daily OHLCV CSV corpus for empirical regime backtesting."""
    base = data_dir or discover_quant_research_dir()
    if base is None:
        return {}
    hist_dir = base / "history"
    if not hist_dir.is_dir():
        return {}

    corpus: dict[str, list[OHLCVBar]] = {}
    for p in sorted(hist_dir.glob("*.csv")):
        sym = p.stem.upper()
        if sym in ("DSEX", "DSES", "DS30"):
            continue
        bars: list[OHLCVBar] = []
        try:
            with p.open("r", encoding="utf-8", newline="") as f:
                reader = csv.DictReader(f)
                cols = reader.fieldnames or []
                dcol = "datetime" if "datetime" in cols else ("date" if "date" in cols else cols[0])
                for r in reader:
                    try:
                        o_v = float(r["open"])
                        h_v = float(r["high"])
                        l_v = float(r["low"])
                        c_v = float(r["close"])
                        vol_v = float(r["volume"])
                        if c_v <= 0 or vol_v < 0:
                            continue
                        bars.append(
                            OHLCVBar(
                                date=str(r[dcol])[:10],
                                open=o_v if o_v > 0 else c_v,
                                high=max(o_v if o_v > 0 else c_v, h_v, l_v, c_v),
                                low=min(o_v if o_v > 0 else c_v, h_v, l_v, c_v),
                                close=c_v,
                                volume=vol_v,
                            )
                        )
                    except Exception:
                        continue
            if bars:
                unique = {bar.date: bar for bar in bars}
                corpus[sym] = [unique[d] for d in sorted(unique)]
        except Exception:
            continue
    return corpus
