"""TradingView Bangladesh scanner & dse-data CLI history adapter."""

from __future__ import annotations

import json
import math
import os
import subprocess
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..contracts import Diagnostic, DiagnosticSeverity, OHLCVBar, SnapshotQuote, SourceInfo

BST = timezone(timedelta(hours=6))
TV_SCAN_URL = "https://scanner.tradingview.com/bangladesh/scan"
TV_COLUMNS = [
    "name",
    "description",
    "close",
    "open",
    "high",
    "low",
    "change",
    "volume",
    "industry",
    "sector",
    "average_volume_10d_calc",
    "relative_volume_10d_calc",
    "market_cap_basic",
    "price_earnings_ttm",
    "price_book_ratio",
    "dividends_yield_current",
    "earnings_per_share_basic_ttm",
    "Perf.W",
    "Perf.1M",
    "Perf.YTD",
    "price_52_week_high",
    "price_52_week_low",
    "RSI",
    "ADX",
    "ATR",
    "SMA5",
    "SMA20",
    "SMA50",
    "SMA200",
    "MACD.macd",
    "MACD.signal",
    "BB.upper",
    "Recommend.All",
]


def _f(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        val = float(v)
        return val if math.isfinite(val) else None
    except Exception:
        return None


def _tv_post(payload: dict[str, Any], timeout: int = 15) -> dict[str, Any]:
    req = urllib.request.Request(
        TV_SCAN_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def scan_rows(columns: list[str], timeout: int = 25, *, exchange: str | None = None) -> list[dict[str, Any]]:
    raw_items: list[dict[str, Any]] = []
    page_size = 500
    offset = 0
    while True:
        raw = _tv_post(
            {
                "columns": columns,
                **({"filter": [{"left": "exchange", "operation": "equal", "right": exchange}]} if exchange else {}),
                "sort": {"sortBy": "name", "sortOrder": "asc"},
                "range": [offset, offset + page_size],
            },
            timeout=timeout,
        )
        chunk = raw.get("data", [])
        raw_items.extend(chunk)
        total_count = int(raw.get("totalCount") or len(raw_items))
        offset += page_size
        if not chunk or len(raw_items) >= total_count or offset >= 2500:
            break

    if len(raw_items) < total_count:
        raise RuntimeError("Incomplete TradingView scan")
    return raw_items


def fetch_market_snapshot(timeout: int = 15) -> tuple[list[SnapshotQuote], dict[str, dict[str, Any]], SourceInfo]:
    """Fetch whole-market DSE snapshot (paginated if totalCount > 500) + DSEX/DSES."""
    as_of = datetime.now(BST).isoformat()
    raw_items = scan_rows(TV_COLUMNS, timeout)

    quotes_by_ticker: dict[str, SnapshotQuote] = {}
    for item in raw_items:
        row = dict(zip(TV_COLUMNS, item.get("d", [])))
        ticker = str(row.get("name") or item.get("s", "").split(":")[-1]).strip().upper()
        close = _f(row.get("close"))
        if not ticker or close is None or close <= 0:
            continue
        o_val = _f(row.get("open")) or close
        h_val = _f(row.get("high")) or close
        l_val = _f(row.get("low")) or close
        if h_val < l_val:
            h_val, l_val = max(o_val, close, h_val, l_val), min(o_val, close, h_val, l_val)
        quotes_by_ticker[ticker] = SnapshotQuote(
            ticker=ticker,
            name=str(row.get("description") or ticker),
            close=close,
            open=o_val,
            high=h_val,
            low=l_val,
            change_pct=_f(row.get("change")) or 0.0,
            volume=max(0.0, _f(row.get("volume")) or 0.0),
            industry=row.get("industry"),
            sector=row.get("sector"),
            avg_volume_10d=_f(row.get("average_volume_10d_calc")),
            relative_volume_10d=_f(row.get("relative_volume_10d_calc")),
            market_cap_bdt=_f(row.get("market_cap_basic")),
            pe_ttm=_f(row.get("price_earnings_ttm")),
            pb_ratio=_f(row.get("price_book_ratio")),
            dividend_yield_pct=_f(row.get("dividends_yield_current")),
            eps_ttm=_f(row.get("earnings_per_share_basic_ttm")),
            perf_1w=_f(row.get("Perf.W")),
            perf_1m=_f(row.get("Perf.1M")),
            perf_ytd=_f(row.get("Perf.YTD")),
            price_52w_high=_f(row.get("price_52_week_high")),
            price_52w_low=_f(row.get("price_52_week_low")),
            rsi_tv=_f(row.get("RSI")),
            adx_tv=_f(row.get("ADX")),
            atr_tv=_f(row.get("ATR")),
            sma5_tv=_f(row.get("SMA5")),
            sma20_tv=_f(row.get("SMA20")),
            sma50_tv=_f(row.get("SMA50")),
            sma200_tv=_f(row.get("SMA200")),
            macd_tv=_f(row.get("MACD.macd")),
            macd_signal_tv=_f(row.get("MACD.signal")),
            bb_upper_tv=_f(row.get("BB.upper")),
            recommend_all=_f(row.get("Recommend.All")),
        )
    quotes = [quotes_by_ticker[k] for k in sorted(quotes_by_ticker)]

    idx_cols = ["name", "close", "open", "high", "low", "change"]
    idx_raw = _tv_post({"symbols": {"tickers": ["DSEBD:DSEX", "DSEBD:DSES"]}, "columns": idx_cols}, timeout=timeout)
    indices: dict[str, dict[str, Any]] = {}
    for item in idx_raw.get("data", []):
        sym = item.get("s", "").split(":")[-1]
        indices[sym] = dict(zip(idx_cols, item.get("d", [])))

    src = SourceInfo(
        source="TradingView Bangladesh Scanner",
        as_of=as_of,
        scope="whole_market_snapshot",
        delayed_minutes=10,
        path_or_url=TV_SCAN_URL,
        cache_hit=False,
    )
    return quotes, indices, src


def discover_dse_data_cli() -> Path | None:
    """Locate local `dse-data` skill CLI if installed on this machine."""
    env_override = os.environ.get("DSE_DATA_CLI")
    if env_override and Path(env_override).is_file():
        return Path(env_override)
    for cand in (
        Path.home() / ".pi/agent/skills/dse-data/dse.py",
        Path.home() / ".gemini/config/skills/dse-data/dse.py",
        Path.home() / ".agents/skills/dse-data/dse.py",
    ):
        if cand.is_file():
            return cand
    return None


def fetch_history_via_dse_cli(
    ticker: str,
    interval: str = "1D",
    bars: int = 1500,
    timeout: int = 45,
) -> tuple[list[OHLCVBar], SourceInfo | None, Diagnostic | None]:
    """Fetch split-adjusted daily or intraday OHLCV via local `dse-data` CLI."""
    cli = discover_dse_data_cli()
    if cli is None:
        return (
            [],
            None,
            Diagnostic(
                code="DSE_DATA_CLI_MISSING",
                severity=DiagnosticSeverity.WARNING,
                message="Local `dse-data` CLI not found; falling back to cached memory OHLCV if available.",
                remediation="Install `dse-data` skill or set DSE_DATA_CLI=/path/to/dse.py.",
            ),
        )

    try:
        proc = subprocess.run(
            [str(cli), "history", ticker.upper(), "--interval", interval, "--bars", str(bars)],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return (
            [],
            None,
            Diagnostic(
                code="DSE_DATA_HISTORY_TIMEOUT",
                severity=DiagnosticSeverity.WARNING,
                message=f"dse-data history {ticker} ({interval}) timed out after {timeout}s.",
            ),
        )
    if proc.returncode != 0:
        return (
            [],
            None,
            Diagnostic(
                code="DSE_DATA_HISTORY_FAILED",
                severity=DiagnosticSeverity.WARNING,
                message=f"dse-data history {ticker} ({interval}) failed: {proc.stderr.strip()[:160]}",
            ),
        )

    try:
        payload = json.loads(proc.stdout)
        rows = payload.get("data", [])
    except Exception as exc:
        return (
            [],
            None,
            Diagnostic(
                code="DSE_DATA_HISTORY_PARSE_ERROR",
                severity=DiagnosticSeverity.WARNING,
                message=f"Could not parse dse-data JSON output for {ticker}: {exc}",
            ),
        )

    out: list[OHLCVBar] = []
    for r in rows:
        try:
            dt = datetime.fromisoformat(str(r["datetime"])).astimezone(BST)
            date_key = dt.strftime("%Y-%m-%d") if interval == "1D" else dt.isoformat()
            o_v, h_v, l_v, c_v, vol_v = _f(r.get("open")), _f(r.get("high")), _f(r.get("low")), _f(r.get("close")), _f(r.get("volume"))
            if c_v is None or c_v <= 0 or None in (o_v, h_v, l_v):
                continue
            assert o_v is not None and h_v is not None and l_v is not None and c_v is not None
            h_clean = max(o_v, h_v, l_v, c_v)
            l_clean = min(o_v, h_v, l_v, c_v)
            out.append(
                OHLCVBar(
                    date=date_key,
                    open=o_v,
                    high=h_clean,
                    low=l_clean,
                    close=c_v,
                    volume=max(0.0, vol_v or 0.0),
                )
            )
        except Exception:
            continue
    out.sort(key=lambda b: b.date)
    src = SourceInfo(
        source="TradingView via dse-data CLI",
        as_of=datetime.now(BST).isoformat(),
        scope=f"ohlcv_{interval}_{len(out)}bars",
        delayed_minutes=10,
        path_or_url=str(cli),
        cache_hit=False,
    )
    return out, src, None
