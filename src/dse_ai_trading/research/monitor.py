"""Read-only watchlist alerts and forward observations of saved trade calls."""

from __future__ import annotations

from datetime import datetime
from ..contracts import OHLCVBar
from ..core.costs import DSE_ROUND_TRIP_COST_PCT
from ..storage.memory import BST, MemoryStore, normalize_ticker
from ..adapters.ost_ecosoft import OSTClient
from ..orchestrator import analyze_ticker
from ..renderers.alert import render_plain_english_alert, lint_plain_english_alert


def watch(symbols: list[str], store: MemoryStore, source: str) -> list[str]:
    client = OSTClient.from_env() if source != "tradingview" else None
    messages = []
    for ticker in dict.fromkeys(map(normalize_ticker, symbols)):
        bundle = analyze_ticker(
            ticker,
            store,
            source_mode=source,
            ost_client=client,
            force_refresh=True,
            include_backtest=False,
            read_only=True,
        )
        message = render_plain_english_alert(bundle)
        if lint_plain_english_alert(message):
            raise ValueError(f"Invalid alert for {ticker}")
        messages.append(message)
    return messages


def first_touch(bars: list[OHLCVBar], stop: float, target: float) -> str:
    for bar in bars:
        if bar.open <= stop:
            return "stop"
        if bar.open >= target:
            return "target"
        if bar.low <= stop and bar.high >= target:
            return "ambiguous"
        if bar.low <= stop:
            return "stop"
        if bar.high >= target:
            return "target"
    return "neither"


def outcomes(store: MemoryStore, ticker: str, limit: int = 100) -> list[dict]:
    """Price paths after calls. Never assume a fill or grade an unclosed session."""
    if limit < 1:
        raise ValueError("Use a positive journal limit")
    provisional = set(store.load_provisional_dates(ticker))
    bars = [b for b in store.load_ohlcv_1d(ticker) if b.volume > 0 and b.date not in provisional]
    rows = []
    for call in store.read_journal(ticker, limit=limit):
        if call.get("event") not in {"analysis_run", "alert_run"}:
            continue
        stamp = datetime.fromisoformat(call["timestamp"])
        day = (stamp.astimezone(BST) if stamp.tzinfo else stamp).date().isoformat()
        future = [bar for bar in bars if bar.date > day]
        row = dict(timestamp=call["timestamp"], verdict=call.get("verdict"), available_sessions=len(future))
        rows.append(row)
        if not future:
            continue
        entry = future[0].open
        row.update(entry_date=future[0].date, next_open=entry)
        for n in (1, 5, 10, 20):
            if len(future) < n:
                continue
            path = future[:n]
            change = 100 * (path[-1].close / entry - 1)
            row[f"net_long_{n}d_pct"] = round(change - DSE_ROUND_TRIP_COST_PCT, 2)
            if call.get("hard_stop") and call.get("target1_zone"):
                row[f"first_touch_{n}d"] = first_touch(path, call["hard_stop"], call["target1_zone"][0])
    return rows
