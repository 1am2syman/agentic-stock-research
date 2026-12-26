"""Incremental, TTL-tiered, interprocess-locked atomic memory store for DSE tickers and market caches."""

from __future__ import annotations

import csv
import fcntl
import hashlib
import json
import math
import os
import re
import tempfile
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import asdict, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..contracts import (
    Diagnostic,
    DiagnosticSeverity,
    ForensicLedger,
    OHLCVBar,
    PositionState,
    ShareholdingPoint,
    SnapshotQuote,
    validate_iso_date,
)

BST = timezone(timedelta(hours=6))
# Supports all live DSE trading codes including ampersand tickers like KAY&QUE while blocking traversal/shell chars
VALID_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9._&()-]{0,23}$")
PERIOD_RE = re.compile(r"^(20\d{2})-(Q[1-4]|H[12]|9M|FY)$", re.IGNORECASE)
DSE_OPEN_MINUTE = 10 * 60
DSE_CLOSE_MINUTE = 14 * 60 + 20  # Unified canonical DSE session end (14:20 BST)


class StalePlanVersionError(RuntimeError):
    """Raised when a concurrent/delayed writer tries to commit a trade plan against a stale plan_version."""


def _fsync_dir(directory: Path) -> None:
    try:
        dir_fd = os.open(str(directory), os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError:
        pass


def _atomic_write_text(path: Path, text: str) -> None:
    """Write via unique temp file in same directory + fsync file + atomic os.replace + fsync parent dir."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
        _fsync_dir(path.parent)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _atomic_write_json(path: Path, obj: Any) -> None:
    _atomic_write_text(path, json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True) + "\n")


_BAR_SOURCE_RANK = {"ost": 1, "dse-data": 2}
_BO_ID_IN_TEXT_RE = re.compile(r"(OST BO )(?=[A-Za-z0-9*]*[0-9*])([A-Za-z0-9*]+(?:[+\-][A-Za-z0-9*]+)*)")


def _mask_digits(digits: str) -> str:
    return f"****{digits[-4:]}" if len(digits) > 4 else "****"


def _mask_bo_ids_in_text(text: str | None) -> str | None:
    """Mask legacy full BO account IDs embedded in free-text notes (`OST BO 13654` -> `OST BO ****3654`)."""
    if not text:
        return text
    def _sub(m: re.Match[str]) -> str:
        parts = re.split(r"([+\-])", m.group(2))
        # Mask each id that carries a digit and is not already masked; leave words / `****1234` tokens alone.
        return m.group(1) + "".join(
            _mask_digits(p) if (re.search(r"\d", p) and "*" not in p) else p for p in parts
        )

    return _BO_ID_IN_TEXT_RE.sub(_sub, text)


def _within_settlement_window(updated_at: str | None, now_iso: str, trading_days: int = 4) -> bool:
    """True while fewer than `trading_days` DSE sessions (Sun-Thu) have passed since the exit was recorded.

    DSE settles T+2 (Category Z: T+3), so sold shares can legitimately linger in the BO for up to 3 sessions; 4 gives
    margin. Counting sessions (not 96h) keeps the Fri/Sat closure from expiring the window early. Naive timestamps are
    taken as BST; unparseable ones count as outside the window."""
    if not updated_at:
        return False
    try:
        t0 = datetime.fromisoformat(updated_at)
        t1 = datetime.fromisoformat(now_iso)
    except ValueError:
        return False
    if t0.tzinfo is None:
        t0 = t0.replace(tzinfo=BST)
    if t1.tzinfo is None:
        t1 = t1.replace(tzinfo=BST)
    d0, d1 = t0.astimezone(BST).date(), t1.astimezone(BST).date()
    if d1 < d0:
        return True  # clock skew: be conservative
    n = 0
    d = d0
    while d < d1:
        d += timedelta(days=1)
        if d.weekday() not in (4, 5):
            n += 1
    return n < trading_days


_MAX_PLAUSIBLE_DAILY_MOVE = 0.15  # DSE circuit limits are +/-10% (some categories 5%); 15% leaves room for rounding/gap days

# Minutes after the 14:20 close during which a delayed daily/snapshot feed may still serve the unfinished closing-rush print.
FEED_FINALITY_MARGIN_MINUTES = 15


def _cal_gap(d0: str, d1: str) -> int:
    return (date.fromisoformat(d1) - date.fromisoformat(d0)).days


def as_bst(ts: datetime) -> datetime:
    """Normalize to Asia/Dhaka (BST): aware datetimes are converted, naive ones are taken to already be BST."""
    return ts.replace(tzinfo=BST) if ts.tzinfo is None else ts.astimezone(BST)


def market_phase(ts: datetime) -> str:
    """Calendar-day + intraday phase key (`pre`, `open`, `closing`, `final`, or `closed` on Fri/Sat).

    Data captured in one phase must never be reused in another: the pre-open snapshot carries the previous session,
    the closing-window snapshot carries a delayed unfinished print, and only `final` data is the official close.
    """
    ts = as_bst(ts)
    if ts.weekday() in (4, 5):
        return f"{ts.date().isoformat()}:closed"
    hm = ts.hour * 60 + ts.minute
    if hm < DSE_OPEN_MINUTE:
        phase = "pre"
    elif hm < DSE_CLOSE_MINUTE:
        phase = "open"
    elif hm < DSE_CLOSE_MINUTE + FEED_FINALITY_MARGIN_MINUTES:
        phase = "closing"
    else:
        phase = "final"
    return f"{ts.date().isoformat()}:{phase}"


def is_dse_market_open(now_bst: datetime | None = None) -> bool:
    """Return True during standard DSE trading hours (Sun–Thu, 10:00 <= t < 14:20 BST)."""
    ts = as_bst(now_bst or datetime.now(BST))
    if ts.weekday() in (4, 5):  # Friday, Saturday
        return False
    hm = ts.hour * 60 + ts.minute
    return DSE_OPEN_MINUTE <= hm < DSE_CLOSE_MINUTE


def normalize_ticker(ticker: str) -> str:
    """Validate and normalize a DSE trading code."""
    sym = ticker.strip().upper()
    if not sym or sym in (".", "..") or ".." in sym or not VALID_TICKER_RE.match(sym):
        raise ValueError(f"Invalid DSE ticker symbol: {ticker!r}")
    return sym


def _period_rank(period: str | None) -> tuple[int, int]:
    """Return comparable (year, subperiod) rank so filing periods are strictly monotonic."""
    if not period:
        return (0, 0)
    m = PERIOD_RE.match(period.strip().upper())
    if not m:
        return (0, 0)
    yr = int(m.group(1))
    tag = m.group(2).upper()
    order = {"Q1": 1, "Q2": 2, "H1": 2, "Q3": 3, "9M": 3, "Q4": 4, "H2": 4, "FY": 4}
    return (yr, order.get(tag, 0))


def compute_period_end(period: str | None, fy_end_month: int = 12) -> date | None:
    """Return calendar end date for `period` (e.g. `2026-Q3`, `2026-FY`) under fiscal year-end month `1..12`."""
    yr, sub = _period_rank(period)
    if yr == 0:
        return None
    fy_m = fy_end_month if (not isinstance(fy_end_month, bool) and isinstance(fy_end_month, int) and 1 <= fy_end_month <= 12) else 12
    months_back = (4 - sub) * 3
    total_m = yr * 12 + (fy_m - 1) - months_back
    end_yr, end_m0 = divmod(total_m, 12)
    end_m = end_m0 + 1
    next_m_first = date(end_yr + (1 if end_m == 12 else 0), 1 if end_m == 12 else end_m + 1, 1)
    return next_m_first - timedelta(days=1)


_NON_PUB_DATE_PREFIX_RE = re.compile(
    r"(?:ended|ending|as\s+at|as\s+of|for\s+the\s+period|restating|vs\.?|compared\s+to|comparatives?)\s*(?:on\s*)?$",
    re.IGNORECASE,
)


def _extract_source_date_iso(
    source_text: str | None,
    *,
    min_date_iso: str | None = None,
    exclude_date_iso: str | None = None,
) -> str | None:
    """Parse the latest valid publication date from a single filing `--source` string, skipping period-end/comparative dates (MAJOR-R7-1)."""
    if not source_text or not isinstance(source_text, str):
        return None
    candidates: list[str] = []
    for m_iso in re.finditer(r"\b(20\d{2}-\d{2}-\d{2})\b", source_text):
        prefix = source_text[max(0, m_iso.start() - 40) : m_iso.start()]
        if _NON_PUB_DATE_PREFIX_RE.search(prefix):
            continue
        try:
            d_iso = validate_iso_date(m_iso.group(1), "source_date")
        except ValueError:
            continue
        if min_date_iso and d_iso < min_date_iso:
            continue
        if exclude_date_iso and d_iso == exclude_date_iso:
            continue
        candidates.append(d_iso)

    for m_dmy in re.finditer(
        r"\b(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+20\d{2})\b",
        source_text,
        re.IGNORECASE,
    ):
        prefix = source_text[max(0, m_dmy.start() - 40) : m_dmy.start()]
        if _NON_PUB_DATE_PREFIX_RE.search(prefix):
            continue
        d_iso = None
        for fmt in ("%d %b %Y", "%d %B %Y"):
            try:
                d_iso = datetime.strptime(m_dmy.group(1), fmt).date().isoformat()
                break
            except ValueError:
                continue
        if d_iso is None:
            continue
        if min_date_iso and d_iso < min_date_iso:
            continue
        if exclude_date_iso and d_iso == exclude_date_iso:
            continue
        candidates.append(d_iso)

    return max(candidates) if candidates else None


def _norm_discovery_key(category: str, finding: str) -> str:
    cat = re.sub(r"\s+", " ", category.strip().lower())
    fnd = re.sub(r"\s+", " ", finding.strip().lower())
    return f"{cat}|{fnd}"


def _round_bar(b: OHLCVBar) -> OHLCVBar:
    """Standardize numeric precision to exact persisted CSV representation."""
    return OHLCVBar(
        date=b.date,
        open=round(float(b.open), 4),
        high=round(float(b.high), 4),
        low=round(float(b.low), 4),
        close=round(float(b.close), 4),
        volume=round(float(b.volume), 2),
    )


class MemoryStore:
    """Manages incremental per-ticker & market-wide memory inside a repository `memory/` directory."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.market_dir = self.root / "market"
        self.tickers_dir = self.root / "tickers"
        # Lazy directory creation: never mutate filesystem on read-only construction

    @contextmanager
    def _file_lock(self, lock_path: Path) -> Iterator[None]:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+", encoding="utf-8") as lock_f:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)

    def _ticker_lock(self, ticker: str) -> AbstractContextManager[None]:
        sym = normalize_ticker(ticker)
        return self._file_lock(self.tickers_dir / sym / ".lock")

    def _market_lock(self) -> AbstractContextManager[None]:
        return self._file_lock(self.market_dir / ".lock")

    def ticker_dir(self, ticker: str, *, create: bool = False) -> Path:
        """Return ticker directory path; never mutates filesystem on read-only calls (`create=False`)."""
        sym = normalize_ticker(ticker)
        d = self.tickers_dir / sym
        if create:
            d.mkdir(parents=True, exist_ok=True)
        return d

    # --- Market-wide Snapshot Cache (TTL & session-boundary aware) ---

    def load_market_snapshot(
        self,
        now_bst: datetime | None = None,
        live_ttl_minutes: int = 3,
        offhours_ttl_minutes: int = 720,
    ) -> tuple[dict[str, Any] | None, bool]:
        p = self.market_dir / "snapshot_cache.json"
        if not p.exists():
            return None, False
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
            cached_at = as_bst(datetime.fromisoformat(payload["cached_at"]))
        except Exception:
            return None, False

        ts = as_bst(now_bst or datetime.now(BST))
        age_min = (ts - cached_at).total_seconds() / 60.0
        # Reject future clock skew
        if age_min < -1.0:
            return payload, False
        # Invalidate an intraday snapshot once the market has closed so post-close fetches final closing prints
        cached_during_open = is_dse_market_open(cached_at)
        now_open = is_dse_market_open(ts)
        if cached_during_open and not now_open:
            return payload, False
        # Never reuse a snapshot across a market-phase boundary (pre-open -> open -> closing window -> final, or a new day).
        phase_now = market_phase(ts)
        if market_phase(cached_at) != phase_now:
            return payload, False

        # The closing window still moves (delayed feeds finish the closing rush), so it keeps the short live TTL.
        ttl = live_ttl_minutes if (now_open or phase_now.endswith(":closing")) else offhours_ttl_minutes
        return payload, age_min <= ttl

    def save_market_snapshot(
        self,
        quotes: list[SnapshotQuote],
        indices: dict[str, dict[str, Any]],
        as_of: str,
        now_bst: datetime | None = None,
        *,
        source_name: str | None = None,
        delayed_minutes: int | None = 10,
        ticker_meta: dict[str, dict[str, Any]] | None = None,
        market_open: bool | None = None,
    ) -> None:
        ts = now_bst or datetime.now(BST)
        payload: dict[str, Any] = {
            "cached_at": ts.isoformat(),
            "as_of": as_of,
            "source_name": source_name or "TradingView Bangladesh Scanner",
            "delayed_minutes": delayed_minutes,
            "market_open": market_open,
            "indices": indices,
            "quotes": [asdict(q) for q in quotes],
        }
        if ticker_meta is not None:
            payload["ticker_meta"] = ticker_meta
        with self._market_lock():
            _atomic_write_json(self.market_dir / "snapshot_cache.json", payload)

    # --- Daily OHLCV Incremental History with Safe Split/Disjoint/Truncation Guards ---

    def load_ohlcv_1d(self, ticker: str) -> list[OHLCVBar]:
        p = self.ticker_dir(ticker, create=False) / "ohlcv_1d.csv"
        if not p.exists():
            return []
        bars: list[OHLCVBar] = []
        with p.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                bars.append(
                    _round_bar(
                        OHLCVBar(
                            date=row["date"],
                            open=float(row["open"]),
                            high=float(row["high"]),
                            low=float(row["low"]),
                            close=float(row["close"]),
                            volume=float(row["volume"]),
                        )
                    )
                )
        bars.sort(key=lambda b: b.date)
        return bars

    def merge_ohlcv_1d(
        self,
        ticker: str,
        incoming: list[OHLCVBar],
        replace_on_restatement: bool = True,
        live_today_iso: str | None = None,
        bar_source: str | None = None,
        provisional_from: str | None = None,
        persist: bool = True,
    ) -> tuple[list[OHLCVBar], list[Diagnostic]]:
        """Incrementally merge incoming bars under an exclusive per-ticker lock without corrupting history.

        `bar_source` (`"dse-data"` primary or `"ost"` fallback) is recorded in `ohlcv_1d.source` (untagged legacy caches count as
        dse-data). A LOWER-ranked source (OST) may only APPEND onto a cache of a higher-ranked source (dse-data), and only
        after >=1 verified finalized overlapping bar: it never rewrites finalized history, a >1% overlap disagreement is
        refused as `OHLCV_SOURCE_CONFLICT`, and zero overlap as `OHLCV_SOURCE_DISJOINT`. `provisional_from` marks the
        in-progress/just-closed session date, which a fallback pull may (re)write and which is excluded from checks.

        Safety invariants:
        1. Checks ALL finalized overlapping dates (including single-bar overlap; skips only live in-progress `live_today_iso`).
        2. Refuses disjoint appends (zero overlap against non-empty cache) unless incoming is a complete history replacement.
        3. Accepts full replacement ONLY when coverage >= max(200, ceil(98% of existing)) AND original dates/range are preserved without regression.
        """
        sym = normalize_ticker(ticker)
        norm_incoming = [_round_bar(b) for b in incoming]
        if not norm_incoming:
            return self.load_ohlcv_1d(sym), []

        # `persist=False` runs the identical reconciliation purely in memory (read-only analyses): no lock/dir/file writes.
        with self._ticker_lock(sym) if persist else nullcontext():
            existing = self.load_ohlcv_1d(sym)
            diagnostics: list[Diagnostic] = []
            existing_map = {b.date: b for b in existing}
            incoming_map = {b.date: b for b in norm_incoming}
            inc_sorted = sorted(incoming_map.values(), key=lambda b: b.date)
            overlap_dates = sorted(set(existing_map).intersection(incoming_map))
            src_path = self.ticker_dir(sym, create=persist) / "ohlcv_1d.source"
            recorded_src = src_path.read_text(encoding="utf-8").strip() if src_path.exists() else None
            # Caches written before source tagging (v0.9.4) were dse-data unless proven otherwise.
            effective_src = recorded_src or ("dse-data" if existing else None)
            # In-progress (provisional) bars: recorded on disk by earlier live runs + this call's live/provisional dates.
            # They are freely overwritten by any newer pull and never count as "verified finalized" overlap.
            prov_set = set(self.load_provisional_dates(sym))
            if live_today_iso:
                prov_set.add(live_today_iso)
            if provisional_from:
                prov_set.add(provisional_from)
            # In-progress bars the final series has since skipped (zero-trade / cancelled prints): once the source has
            # advanced past such a date without supplying it, the bar was never real and must not stay in the cache.
            skipped_provisional = {
                d
                for d in self.load_provisional_dates(sym)
                if d not in incoming_map and inc_sorted[0].date <= d < inc_sorted[-1].date and d != live_today_iso
            }
            if (
                existing
                and any(d not in prov_set for d in existing_map)  # a cache of only in-progress bars has nothing to protect
                and bar_source is not None
                and effective_src is not None
                and _BAR_SOURCE_RANK.get(bar_source, 0) < _BAR_SOURCE_RANK.get(effective_src, 0)
            ):
                verified = [d for d in overlap_dates if d not in prov_set]
                if not verified:
                    diagnostics.append(
                        Diagnostic(
                            code="OHLCV_SOURCE_DISJOINT",
                            severity=DiagnosticSeverity.WARNING,
                            message=(
                                f"{bar_source} bars for {sym} have no finalized overlap with cached {effective_src} history "
                                f"(cache ends {existing[-1].date}); refused to append across an unverified adjustment boundary."
                            ),
                            remediation=f"Re-run when {effective_src} is available to refresh history.",
                        )
                    )
                    return existing, diagnostics
                for d in verified:
                    old_c, new_c = existing_map[d].close, incoming_map[d].close
                    if old_c > 0 and abs(new_c - old_c) / old_c > 0.01:
                        diagnostics.append(
                            Diagnostic(
                                code="OHLCV_SOURCE_CONFLICT",
                                severity=DiagnosticSeverity.WARNING,
                                message=(
                                    f"{bar_source} bars for {sym} disagree with cached {effective_src} history "
                                    f"(bar {d}: {old_c:.2f} vs {new_c:.2f}); refused to splice fallback data onto it."
                                ),
                                remediation=f"Re-run when {effective_src} is available to refresh history.",
                            )
                        )
                        return existing, diagnostics
                cutoff = existing[-1].date
                fresh = {d: b for d, b in incoming_map.items() if d > cutoff or d in prov_set}
                # DSE enforces +/-10% daily price limits, so a bigger close-to-close jump across the splice point can only
                # be an unadjusted corporate action (split / bonus / rights) the fallback source has not back-adjusted.
                chain = sorted({**{d: existing_map[d] for d in existing_map if d not in fresh}, **fresh}.values(), key=lambda b: b.date)
                for prev_b, cur_b in zip(chain, chain[1:]):
                    if cur_b.date in fresh and prev_b.close > 0 and _cal_gap(prev_b.date, cur_b.date) <= 5 and abs(cur_b.close - prev_b.close) / prev_b.close > _MAX_PLAUSIBLE_DAILY_MOVE:
                        diagnostics.append(
                            Diagnostic(
                                code="OHLCV_SOURCE_CONFLICT",
                                severity=DiagnosticSeverity.WARNING,
                                message=(
                                    f"{bar_source} bars for {sym} jump {prev_b.close:.2f} -> {cur_b.close:.2f} on {cur_b.date} "
                                    f"(beyond DSE price limits): likely an unadjusted corporate action; refused to splice onto "
                                    f"cached {effective_src} history."
                                ),
                                remediation=f"Re-run when {effective_src} is available to refresh history.",
                            )
                        )
                        return existing, diagnostics
                merged_map = {**existing_map, **fresh}
                diagnostics.append(
                    Diagnostic(
                        code="OHLCV_SOURCE_APPEND_ONLY",
                        severity=DiagnosticSeverity.INFO,
                        message=f"{bar_source} bars appended onto cached {effective_src} history for {sym} (no rewrite of finalized bars).",
                    )
                )
                for d in skipped_provisional:
                    merged_map.pop(d, None)
                merged = sorted(merged_map.values(), key=lambda b: b.date)
                if persist:
                    lines = ["date,open,high,low,close,volume"]
                    for b in merged:
                        lines.append(f"{b.date},{b.open:.4f},{b.high:.4f},{b.low:.4f},{b.close:.4f},{b.volume:.2f}")
                    _atomic_write_text(self.ticker_dir(sym, create=True) / "ohlcv_1d.csv", "\n".join(lines) + "\n")
                    if recorded_src is None:
                        _atomic_write_text(src_path, effective_src + "\n")
                    self._update_provisional(sym, live_today_iso, incoming_map, merged_map)
                return merged, diagnostics

            if existing:
                window_existing = [b for b in existing if b.date >= inc_sorted[0].date]
                min_overlap_floor = min(200, math.ceil(len(existing) * 0.98))
                if not overlap_dates:
                    # Zero-overlap against non-empty cache (e.g. multi-year hole or disjoint future pull) is NEVER accepted (MINOR-R6-1!)
                    is_full_replacement = False
                elif len(inc_sorted) >= 1500 and inc_sorted[-1].date >= existing[-1].date:
                    # Full 1,500-bar sliding-window refresh (handles BOTH forward-shifted AND same-day restatements on >1,530-bar caches — MAJOR-R5-1 & MINOR-R6-1)
                    is_full_replacement = (
                        len(overlap_dates) >= min_overlap_floor
                        and len(overlap_dates) >= math.ceil(len(window_existing) * 0.98)
                    )
                else:
                    min_required = max(200, math.ceil(len(existing) * 0.98))
                    # A pull that spans the ENTIRE cached history is a full replacement whatever its size (young listings
                    # have <200 sessions in total); a truncated pull of a longer cache never starts at its first date.
                    covers_all = inc_sorted[0].date <= existing[0].date
                    is_full_replacement = (
                        (len(inc_sorted) >= min_required or covers_all)
                        and inc_sorted[-1].date >= existing[-1].date
                        and len(overlap_dates) >= math.ceil(len(existing) * 0.98)
                    )
            else:
                is_full_replacement = False
            restatement_detected = False
            restatement_detail = ""

            # Check finalized overlapping bars (exclude only in-progress live session bar)
            check_dates = [d for d in overlap_dates if d not in prov_set]
            for d in check_dates:
                old_c = existing_map[d].close
                new_c = incoming_map[d].close
                if old_c > 0 and abs(new_c - old_c) / old_c > 0.01:
                    restatement_detected = True
                    restatement_detail = f"bar {d} shifted ৳{old_c:.2f} -> ৳{new_c:.2f}"
                    break

            # Disjoint pull (or one overlapping ONLY in-progress bars) cannot verify the adjustment boundary
            unverifiable = bool(existing) and not check_dates and any(d not in prov_set for d in existing_map)
            if existing and (not overlap_dates or unverifiable):
                if replace_on_restatement and is_full_replacement:
                    diagnostics.append(
                        Diagnostic(
                            code="OHLCV_SPLIT_RESTATEMENT_REPLACED",
                            severity=DiagnosticSeverity.WARNING,
                            message=f"Disjoint full history supplied for {sym}; replaced cache cleanly ({len(inc_sorted)} bars).",
                        )
                    )
                    merged_map = incoming_map
                else:
                    diagnostics.append(
                        Diagnostic(
                            code="OHLCV_DISJOINT_NEEDS_FULL_REFRESH",
                            severity=DiagnosticSeverity.WARNING,
                            message=(
                                f"Incoming OHLCV for {sym} ({len(inc_sorted)} bars) has zero overlap with cached history "
                                f"(ends {existing[-1].date}); refused blind concatenation across unverified adjustment boundary."
                            ),
                            remediation="Re-fetch full 1,500-bar history before updating cache.",
                        )
                    )
                    return existing, diagnostics
            elif restatement_detected:
                if replace_on_restatement and is_full_replacement:
                    diagnostics.append(
                        Diagnostic(
                            code="OHLCV_SPLIT_RESTATEMENT_REPLACED",
                            severity=DiagnosticSeverity.WARNING,
                            message=(
                                f"Corporate-action restatement detected for {sym} ({restatement_detail}); "
                                f"replaced full history ({len(inc_sorted)} bars)."
                            ),
                        )
                    )
                    merged_map = incoming_map
                else:
                    diagnostics.append(
                        Diagnostic(
                            code="OHLCV_SPLIT_RESTATEMENT_NEEDS_FULL_REFRESH",
                            severity=DiagnosticSeverity.WARNING,
                            message=(
                                f"Corporate-action restatement detected for {sym} ({restatement_detail}) during "
                                f"partial/regressing pull ({len(inc_sorted)} bars ending {inc_sorted[-1].date} vs "
                                f"{len(existing)} cached ending {existing[-1].date}). Refused unsafe splice/truncation."
                            ),
                            remediation="Re-fetch full 1,500-bar history before updating cache.",
                        )
                    )
                    return existing, diagnostics
            else:
                merged_map = {**existing_map, **incoming_map}

            for d in skipped_provisional:
                merged_map.pop(d, None)
            merged = sorted(merged_map.values(), key=lambda b: b.date)
            if persist:
                p = self.ticker_dir(sym, create=True) / "ohlcv_1d.csv"
                lines = ["date,open,high,low,close,volume"]
                for b in merged:
                    lines.append(f"{b.date},{b.open:.4f},{b.high:.4f},{b.low:.4f},{b.close:.4f},{b.volume:.2f}")
                _atomic_write_text(p, "\n".join(lines) + "\n")
            if bar_source is not None:
                if not existing or is_full_replacement or effective_src is None:
                    new_tag = bar_source
                else:
                    new_tag = effective_src  # partial pull never changes the provenance of the bulk of the history
                    if effective_src != bar_source:
                        diagnostics.append(
                            Diagnostic(
                                code="OHLCV_SOURCE_PARTIAL_UPGRADE",
                                severity=DiagnosticSeverity.INFO,
                                message=(
                                    f"Partial {bar_source} pull merged onto {effective_src}-tagged history for {sym}; "
                                    f"cache stays tagged {effective_src} until a full {bar_source} refresh (--refresh)."
                                ),
                            )
                        )
                if persist:
                    _atomic_write_text(src_path, new_tag + "\n")
            if persist:
                self._update_provisional(sym, live_today_iso, incoming_map, merged_map)
            return merged, diagnostics

    def load_provisional_dates(self, ticker: str) -> list[str]:
        """Dates of cached daily bars that were written mid-session and not yet superseded by a finalized pull."""
        sym = normalize_ticker(ticker)
        p = self.ticker_dir(sym, create=False) / "ohlcv_1d.provisional"
        try:
            raw = p.read_text(encoding="utf-8")
        except FileNotFoundError:  # absent, or removed by a concurrent run between check and read
            return []
        marked = {ln.strip() for ln in raw.splitlines() if re.fullmatch(r"\d{4}-\d{2}-\d{2}", ln.strip())}
        if not marked:
            return []
        # A mark only means something while that bar still exists in the cache (manual repair / deletion orphans it).
        return sorted(marked & {b.date for b in self.load_ohlcv_1d(sym)})

    def _update_provisional(
        self, sym: str, live_today_iso: str | None, incoming_map: dict[str, OHLCVBar], merged_map: dict[str, OHLCVBar]
    ) -> None:
        """Caller holds the ticker lock. Keep marking a date provisional until a later pull supplies its bar."""
        newest_incoming = max(incoming_map) if incoming_map else ""
        # Still provisional only while no pull has superseded it: a date the final series simply skips (zero-trade
        # print, cancelled session) is settled once the source has advanced past it.
        keep = {
            d for d in self.load_provisional_dates(sym) if d not in incoming_map and d in merged_map and d >= newest_incoming
        }
        if live_today_iso and live_today_iso in merged_map:
            keep.add(live_today_iso)
        p = self.ticker_dir(sym, create=True) / "ohlcv_1d.provisional"
        if keep:
            _atomic_write_text(p, "\n".join(sorted(keep)) + "\n")
        else:
            p.unlink(missing_ok=True)

    # --- Durable Forensic Ledger (Locked, Monotonic Period, Canonical Discovery Dedup) ---

    def load_forensic(self, ticker: str) -> ForensicLedger | None:
        p = self.ticker_dir(ticker, create=False) / "forensic_ledger.json"
        if not p.exists():
            return None
        raw = json.loads(p.read_text(encoding="utf-8"))
        raw["discoveries"] = tuple(raw.get("discoveries") or ())
        raw["sources"] = tuple(raw.get("sources") or ())
        valid_fields = set(ForensicLedger.__dataclass_fields__.keys())
        filtered = {k: v for k, v in raw.items() if k in valid_fields}
        return ForensicLedger(**filtered)

    def _write_forensic_unlocked(self, ledger: ForensicLedger) -> None:
        p = self.ticker_dir(ledger.ticker, create=True) / "forensic_ledger.json"
        data = asdict(ledger)
        data["discoveries"] = list(ledger.discoveries)
        data["sources"] = list(ledger.sources)
        _atomic_write_json(p, data)

    def save_forensic(self, ledger: ForensicLedger) -> None:
        sym = normalize_ticker(ledger.ticker)
        with self._ticker_lock(sym):
            self._write_forensic_unlocked(ledger)

    def upsert_forensic_fields(
        self,
        ticker: str,
        *,
        allow_period_regression: bool = False,
        **updates: Any,
    ) -> ForensicLedger:
        """Create or update structured forensic fields under lock without clobbering or regressing filing period."""
        sym = normalize_ticker(ticker)
        with self._ticker_lock(sym):
            existing = self.load_forensic(sym)
            now_iso = datetime.now(BST).isoformat()
            if existing is None:
                base: dict[str, Any] = asdict(
                    ForensicLedger(
                        ticker=sym,
                        company_name=sym,
                        sector="",
                        sub_sector="",
                        market_category="",
                        latest_filing_period="UNVERIFIED",
                        updated_at=now_iso,
                    )
                )
            else:
                base = asdict(existing)

            # Reject ENTIRE regressive or malformed period update before mutating ANY financial field (M23 / M4-05 / MAJOR-R7-1)
            cur_rank = _period_rank(base.get("latest_filing_period"))
            new_period_raw = updates.get("latest_filing_period")
            new_rank = (0, 0)
            period_advanced = False
            if new_period_raw is not None:
                p_str = str(new_period_raw).strip().upper()
                if p_str == "UNVERIFIED":
                    if not allow_period_regression and cur_rank > (0, 0):
                        raise ValueError(
                            f"Refused regressive forensic update for {sym}: cannot overwrite verified period "
                            f"{base.get('latest_filing_period')} with UNVERIFIED."
                        )
                    updates["latest_filing_period"] = "UNVERIFIED"
                else:
                    new_rank = _period_rank(p_str)
                    if new_rank == (0, 0):
                        raise ValueError(
                            f"Invalid filing period format: {new_period_raw!r} (expected YYYY-Q1..Q4|H1|H2|9M|FY)"
                        )
                    if not allow_period_regression and cur_rank > (0, 0) and new_rank < cur_rank:
                        raise ValueError(
                            f"Refused regressive forensic update for {sym}: submitted period {p_str} is older than "
                            f"cached verified period {base.get('latest_filing_period')}."
                        )
                    updates["latest_filing_period"] = p_str
                    # Transitioning from UNVERIFIED (0,0) OR from an older quarter BOTH advance the filing period (MAJOR-R7-1!)
                    if new_rank > cur_rank:
                        period_advanced = True

            if updates.get("fiscal_year_end_month") is not None:
                fym = updates["fiscal_year_end_month"]
                if isinstance(fym, bool) or not isinstance(fym, int) or not (1 <= fym <= 12):
                    raise ValueError(f"fiscal_year_end_month must be an integer in 1..12; got {fym!r}")

            if updates.get("filing_published_date") is not None:
                updates["filing_published_date"] = validate_iso_date(
                    str(updates["filing_published_date"]), "filing_published_date"
                )

            # Advancing to a newer filing period MUST clear prior-quarter/stub publication date & verification (MAJOR-R7-1)
            new_src_clean = str(updates.get("source") or "").strip()
            if period_advanced:
                base["filing_published_date"] = None
                if cur_rank > (0, 0) and (updates.get("fundamental_verdict") is None or not new_src_clean):
                    base["fundamental_verdict"] = "UNVERIFIED"

            # Period-scoped publication date auto-extraction: ONLY when an explicit verified `--period` is supplied (`new_rank > (0, 0)`)!
            # Never stamp unrelated dates from period-less metadata updates (e.g. `--credit-rating` or UNVERIFIED profile stubs — MAJOR-R7-1!)
            if new_rank > (0, 0) and updates.get("filing_published_date") is None and new_src_clean:
                eff_period = updates["latest_filing_period"]
                eff_fym = updates.get("fiscal_year_end_month") if updates.get("fiscal_year_end_month") is not None else base.get("fiscal_year_end_month")
                min_end = compute_period_end(eff_period, eff_fym if eff_fym is not None else 1)
                exact_end = compute_period_end(eff_period, eff_fym) if eff_fym is not None else None
                parsed_pub = _extract_source_date_iso(
                    new_src_clean,
                    min_date_iso=min_end.isoformat() if min_end else None,
                    exclude_date_iso=exact_end.isoformat() if exact_end else None,
                )
                if parsed_pub is not None:
                    updates["filing_published_date"] = parsed_pub

            for k, v in updates.items():
                if v is None or k not in base or k in ("ticker", "discoveries", "sources"):
                    continue
                base[k] = v

            if new_src_clean:
                src_list = [s for s in (base.get("sources") or ()) if isinstance(s, str) and s.strip()]
                if new_src_clean not in src_list:
                    src_list.append(new_src_clean)
                base["sources"] = tuple(src_list)
            else:
                base["sources"] = tuple(s for s in (base.get("sources") or ()) if isinstance(s, str) and s.strip())

            base["discoveries"] = tuple(base.get("discoveries") or ())
            base["updated_at"] = now_iso
            updated = ForensicLedger(**base)
            self._write_forensic_unlocked(updated)
            return updated

    def append_discovery(
        self,
        ticker: str,
        category: str,
        finding: str,
        source: str,
        filing_period: str | None = None,
        impact: str = "neutral",
    ) -> tuple[ForensicLedger, bool]:
        """Idempotently append a forensic discovery under lock using canonical text+category dedup."""
        sym = normalize_ticker(ticker)
        with self._ticker_lock(sym):
            ledger = self.load_forensic(sym)
            now_iso = datetime.now(BST).isoformat()
            if ledger is None:
                ledger = ForensicLedger(
                    ticker=sym,
                    company_name=sym,
                    sector="",
                    sub_sector="",
                    market_category="",
                    latest_filing_period="UNVERIFIED",
                    updated_at=now_iso,
                )

            eff_period = (filing_period or ledger.latest_filing_period or "").strip().upper()
            norm_key = _norm_discovery_key(category, finding)
            scoped_key = f"{eff_period}|{norm_key}"
            sig = hashlib.sha256(scoped_key.encode("utf-8")).hexdigest()[:12]
            discoveries = list(ledger.discoveries)
            for existing_d in discoveries:
                ex_period = str(existing_d.get("filing_period", "")).strip().upper()
                existing_key = _norm_discovery_key(str(existing_d.get("category", "")), str(existing_d.get("finding", "")))
                if existing_d.get("id") == sig or (ex_period == eff_period and existing_key == norm_key):
                    return ledger, False

            discoveries.append(
                {
                    "id": sig,
                    "recorded_at": now_iso,
                    "category": category.strip(),
                    "filing_period": filing_period or ledger.latest_filing_period,
                    "impact": impact.strip().lower(),
                    "finding": finding.strip(),
                    "source": source.strip(),
                }
            )
            sources = list(ledger.sources)
            if source.strip() and source.strip() not in sources:
                sources.append(source.strip())

            # Note: appending a raw discovery NEVER promotes latest_filing_period off UNVERIFIED on its own
            # unless structured verification was explicitly recorded via upsert_forensic_fields.
            updated = ForensicLedger(
                **{
                    **asdict(ledger),
                    "updated_at": now_iso,
                    "discoveries": tuple(discoveries),
                    "sources": tuple(sources),
                }
            )
            self._write_forensic_unlocked(updated)
            return updated, True

    # --- Monthly Shareholding History (Locked, Normalized by YYYY-MM) ---

    def load_shareholding(self, ticker: str) -> list[ShareholdingPoint]:
        p = self.ticker_dir(ticker, create=False) / "shareholding_history.json"
        if not p.exists():
            return []
        raw = json.loads(p.read_text(encoding="utf-8"))
        pts = [ShareholdingPoint(**x) for x in raw.get("points", [])]
        pts.sort(key=lambda x: x.date)
        return pts

    def merge_shareholding(self, ticker: str, incoming: list[ShareholdingPoint]) -> list[ShareholdingPoint]:
        sym = normalize_ticker(ticker)
        with self._ticker_lock(sym):
            existing = self.load_shareholding(sym)
            # Deduplicate by calendar month YYYY-MM (keeping latest date within the same month)
            by_month: dict[str, ShareholdingPoint] = {}
            for p in existing + incoming:
                ym = p.date[:7]
                if ym not in by_month or p.date >= by_month[ym].date:
                    by_month[ym] = p
            merged = sorted(by_month.values(), key=lambda x: x.date)
            _atomic_write_json(
                self.ticker_dir(sym, create=True) / "shareholding_history.json",
                {"ticker": sym, "updated_at": datetime.now(BST).isoformat(), "points": [asdict(x) for x in merged]},
            )
            return merged

    # --- User Position State & Persistent Trade Plan (Locked, Non-Clobbering) ---

    def load_position(self, ticker: str) -> PositionState | None:
        p = self.ticker_dir(ticker, create=False) / "position.json"
        if not p.exists():
            return None
        raw = json.loads(p.read_text(encoding="utf-8"))
        raw["fills"] = tuple(raw.get("fills") or ())
        valid_fields = set(PositionState.__dataclass_fields__.keys())
        return PositionState(**{k: v for k, v in raw.items() if k in valid_fields})

    def _write_position_unlocked(self, pos: PositionState) -> None:
        sym = normalize_ticker(pos.ticker)
        data = asdict(pos)
        data["ticker"] = sym
        data["fills"] = list(pos.fills)
        if not data.get("updated_at"):
            data["updated_at"] = datetime.now(BST).isoformat()
        _atomic_write_json(self.ticker_dir(sym, create=True) / "position.json", data)

    def save_position(self, pos: PositionState) -> None:
        sym = normalize_ticker(pos.ticker)
        with self._ticker_lock(sym):
            self._write_position_unlocked(pos)

    def update_position(self, ticker: str, **updates: Any) -> PositionState:
        """Merge position/plan updates onto existing PositionState under lock without erasing omitted fields."""
        sym = normalize_ticker(ticker)
        with self._ticker_lock(sym):
            existing = self.load_position(sym)
            now_iso = datetime.now(BST).isoformat()
            if existing is None:
                if "avg_cost" not in updates or updates["avg_cost"] is None:
                    raise ValueError(f"Cannot create new PositionState for {sym} without avg_cost")
                base: dict[str, Any] = asdict(PositionState(ticker=sym, avg_cost=float(updates["avg_cost"])))
            else:
                base = asdict(existing)

            # Require updated weighted-average realized_sell_price when increasing sold_fraction (M4-08)
            if (
                existing is not None
                and updates.get("sold_fraction") is not None
                and float(updates["sold_fraction"]) > existing.sold_fraction + 1e-9
                and updates.get("realized_sell_price") is None
            ):
                raise ValueError(
                    f"Cannot increase sold_fraction for {sym} from {existing.sold_fraction} to {updates['sold_fraction']} "
                    "without providing updated weighted-average realized_sell_price."
                )

            plan_fields = (
                "active_stop",
                "active_vol_break_line",
                "active_target1_low",
                "active_target1_high",
                "active_target2_low",
                "active_target2_high",
                "target1_executed",
                "sold_fraction",
                "realized_sell_price",
            )
            plan_mutated = False
            for k, v in updates.items():
                if v is not None and k in base and k != "ticker":
                    if k in plan_fields and base.get(k) != v:
                        plan_mutated = True
                    base[k] = v
            # Auto-repair dependent active_vol_break_line when active_stop is raised without specifying vol_break_line
            if (
                updates.get("active_stop") is not None
                and updates.get("active_vol_break_line") is None
                and base.get("active_vol_break_line") is not None
                and float(base["active_vol_break_line"]) < float(base["active_stop"])
            ):
                base["active_vol_break_line"] = float(base["active_stop"])
                plan_mutated = True
            # Every material plan amendment advances plan_version so stale concurrent commits cannot overwrite it (B4-01)
            if existing is not None and plan_mutated and updates.get("plan_version") is None:
                base["plan_version"] = existing.plan_version + 1
            base["fills"] = tuple(base.get("fills") or ())
            base["updated_at"] = now_iso
            updated = PositionState(**base)
            self._write_position_unlocked(updated)
            return updated

    def _archive_closed_position_unlocked(self, sym: str, pos: PositionState, now_iso: str) -> None:
        """Append the pre-reset (fully exited) position to `position_history.jsonl` before a re-entry reset wipes it."""
        snap = {**asdict(pos), "fills": list(pos.fills), "notes": _mask_bo_ids_in_text(pos.notes)}
        rec = {"archived_at": now_iso, "reason": "reentry_reset", "position": snap}
        path = self.ticker_dir(sym, create=True) / "position_history.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def sync_bo_holding(
        self,
        ticker: str,
        *,
        quantity: int,
        avg_cost: float,
        portfolio_weight_pct: float | None,
        note: str,
    ) -> tuple[PositionState, str, str | None]:
        """Reconcile a read-only BO holding into `position.json` atomically (decision + write under one flock).

        Returns `(position, action, warning)`; `warning` is `None` when the BO quantity agrees with recorded history.
        Never silently rewrites share history:
        - no record -> `created`
        - fully exited (`sold_fraction >= 1`) and BO shows shares again -> `reentry_reset` (new position, old plan cleared)
        - partial exits -> keeps `original_shares`; warns if BO quantity != remaining shares (> 2% off)
        - unsold -> raises `original_shares` if BO shows more (add-on buy); a SMALLER BO quantity is an unrecorded
          sale: `original_shares` is kept and `UNRECORDED_SALE_SUSPECTED` is returned for the user to record explicitly.
        """
        sym = normalize_ticker(ticker)
        with self._ticker_lock(sym):
            now_iso = datetime.now(BST).isoformat()
            existing = self.load_position(sym)
            warning: str | None = None
            if existing is None:
                pos = PositionState(
                    ticker=sym,
                    avg_cost=float(avg_cost),
                    original_shares=int(quantity),
                    portfolio_weight_pct=portfolio_weight_pct,
                    notes=note,
                    updated_at=now_iso,
                )
                action = "created"
            elif existing.sold_fraction >= 1.0 - 1e-9 and _within_settlement_window(existing.updated_at, now_iso):
                # DSE T+2 settlement: sold shares can linger in BO for a couple of days -- do NOT treat as a re-buy yet.
                return (
                    existing,
                    "pending_settlement",
                    "SOLD_SHARES_STILL_IN_BO: full exit recorded <4 days ago and BO still shows shares (T+2 settlement?); "
                    "position left untouched. Re-run after settlement if this is a genuine re-buy.",
                )
            elif existing.sold_fraction >= 1.0 - 1e-9:
                self._archive_closed_position_unlocked(sym, existing, now_iso)
                pos = PositionState(
                    ticker=sym,
                    avg_cost=float(avg_cost),
                    original_shares=int(quantity),
                    portfolio_weight_pct=portfolio_weight_pct,
                    notes=note,
                    updated_at=now_iso,
                    plan_version=existing.plan_version + 1,
                )
                action = "reentry_reset"
                warning = "REENTRY_AFTER_FULL_EXIT: prior trade plan cleared; re-commit a plan with `analyze --persist-plan`."
            else:
                changes: dict[str, Any] = {
                    "avg_cost": float(avg_cost),
                    "portfolio_weight_pct": portfolio_weight_pct if portfolio_weight_pct is not None else existing.portfolio_weight_pct,
                    "updated_at": now_iso,
                    "notes": _mask_bo_ids_in_text(existing.notes) or note,
                }
                if existing.sold_fraction > 0.0:
                    action = "updated_cost_and_weight_only"
                    orig = existing.original_shares
                    if orig:
                        remaining = orig * (1.0 - existing.sold_fraction)
                        if remaining > 0 and abs(quantity - remaining) / remaining > 0.02:
                            warning = (
                                f"QUANTITY_MISMATCH: BO shows {quantity} shares but memory implies ~{remaining:.0f} remaining "
                                f"(original {orig}, sold {existing.sold_fraction:.0%}); original_shares preserved."
                            )
                else:
                    orig = existing.original_shares
                    if orig is None or quantity >= orig:
                        changes["original_shares"] = int(quantity)
                        action = "updated"
                    else:
                        action = "updated_cost_and_weight_only"
                        warning = (
                            f"UNRECORDED_SALE_SUSPECTED: BO shows {quantity} shares but memory has original_shares={orig} "
                            "with sold_fraction=0; original_shares preserved. Record the sale explicitly "
                            "(sold_fraction + realized_sell_price)."
                        )
                pos = replace(existing, **changes)
            self._write_position_unlocked(pos)
            return pos, action, warning

    def commit_plan(
        self,
        ticker: str,
        *,
        expected_version: int,
        active_stop: float,
        active_vol_break_line: float,
        active_target1_low: float,
        active_target1_high: float,
        active_target2_low: float,
        active_target2_high: float,
        now_iso: str | None = None,
    ) -> tuple[PositionState, bool]:
        """Atomically commit or trail an active trade plan under lock with optimistic generation check (B04/B09).

        Re-reads `position.json` under `flock`:
        - Rejects stale generations (`existing.plan_version != expected_version`) with `StalePlanVersionError`.
        - Enforces monotonic automatic stop trailing (`new_stop >= existing.active_stop`).
        - Guarantees `new_vol_break_line >= new_stop`.
        - Increments `plan_version` inside the lock only when plan fields change.
        """
        sym = normalize_ticker(ticker)
        ts_iso = now_iso or datetime.now(BST).isoformat()
        with self._ticker_lock(sym):
            existing = self.load_position(sym)
            if existing is None:
                raise ValueError(f"Cannot commit plan for {sym}: no existing PositionState")
            if existing.plan_version != expected_version:
                raise StalePlanVersionError(
                    f"Stale plan commit rejected for {sym}: expected v{expected_version}, found v{existing.plan_version}"
                )
            eff_stop = max(existing.active_stop, active_stop) if existing.active_stop is not None else active_stop
            eff_vb = max(eff_stop, active_vol_break_line)
            if existing.active_vol_break_line is not None:
                eff_vb = max(eff_vb, existing.active_vol_break_line)
            if eff_stop >= active_target2_low:
                raise ValueError(f"Committed stop ({eff_stop}) must remain below Target 2 ({active_target2_low})")

            unchanged = (
                existing.active_stop == eff_stop
                and existing.active_vol_break_line == eff_vb
                and existing.active_target1_low == active_target1_low
                and existing.active_target1_high == active_target1_high
                and existing.active_target2_low == active_target2_low
                and existing.active_target2_high == active_target2_high
            )
            if unchanged:
                return existing, False

            base = asdict(existing)
            base.update(
                {
                    "active_stop": eff_stop,
                    "active_vol_break_line": eff_vb,
                    "active_target1_low": active_target1_low,
                    "active_target1_high": active_target1_high,
                    "active_target2_low": active_target2_low,
                    "active_target2_high": active_target2_high,
                    "plan_version": existing.plan_version + 1,
                    "plan_created_at": existing.plan_created_at or ts_iso,
                    "updated_at": ts_iso,
                    "fills": tuple(existing.fills),
                }
            )
            updated = PositionState(**base)
            self._write_position_unlocked(updated)
            return updated, True

    # --- Append-Only Trade & Decision Journal (Locked & Malformed-Line Resilient) ---

    def append_journal(self, ticker: str, event_type: str, payload: dict[str, Any]) -> None:
        sym = normalize_ticker(ticker)
        with self._ticker_lock(sym):
            p = self.ticker_dir(sym, create=True) / "journal.jsonl"
            entry = {
                "timestamp": datetime.now(BST).isoformat(),
                "ticker": sym,
                "event": event_type,
                **payload,
            }
            with p.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())

    def read_journal(self, ticker: str, limit: int = 20) -> list[dict[str, Any]]:
        """Bounded tail-read of journal.jsonl skipping any partial/malformed trailing lines safely."""
        if limit <= 0:
            return []
        p = self.ticker_dir(ticker, create=False) / "journal.jsonl"
        if not p.exists():
            return []
        chunk_size = 8192
        buf = b""
        with p.open("rb") as f:
            f.seek(0, os.SEEK_END)
            pos = f.tell()
            while pos > 0 and buf.count(b"\n") <= limit + 2:
                step = min(chunk_size, pos)
                pos -= step
                f.seek(pos)
                buf = f.read(step) + buf
        lines = [line for line in buf.decode("utf-8", errors="replace").splitlines() if line.strip()]
        out: list[dict[str, Any]] = []
        for line in lines[-limit:]:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out

    def save_dossier(self, ticker: str, markdown: str) -> Path:
        sym = normalize_ticker(ticker)
        with self._ticker_lock(sym):
            p = self.ticker_dir(sym, create=True) / "last_dossier.md"
            _atomic_write_text(p, markdown)
            return p

    def list_tickers(self) -> list[str]:
        if not self.tickers_dir.exists():
            return []
        return sorted(d.name for d in self.tickers_dir.iterdir() if d.is_dir())
