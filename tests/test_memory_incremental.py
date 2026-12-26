"""Tests for locked incremental memory store: OHLCV split/disjoint/truncation guards, concurrency, TTL, & KAY&QUE."""

from __future__ import annotations

import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from dse_ai_trading.contracts import OHLCVBar, PositionState, ShareholdingPoint, SnapshotQuote
from dse_ai_trading.storage.memory import MemoryStore

BST = timezone(timedelta(hours=6))


def _valid_dates(count: int, end: date = date(2026, 12, 17)) -> list[str]:
    out: list[str] = []
    cur = end
    while len(out) < count:
        if cur.weekday() not in (4, 5):
            out.append(cur.isoformat())
        cur -= timedelta(days=1)
    out.reverse()
    return out


def test_incremental_ohlcv_merge_split_disjoint_and_truncation_guards(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    dates = _valid_dates(220, end=date(2026, 12, 17))
    initial = [OHLCVBar(d, 38.0, 39.0, 37.5, 38.4, 2_000_000.0) for d in dates[:-2]]
    merged, diags = store.merge_ohlcv_1d("EIL", initial)
    assert len(merged) == 218
    assert diags == []

    # Incremental append with matching finalized overlap -> zero warnings
    inc = [
        OHLCVBar(dates[-3], 38.0, 39.0, 37.5, 38.4, 2_000_000.0),
        OHLCVBar(dates[-2], 40.2, 43.2, 39.6, 42.2, 4_053_000.0),
        OHLCVBar(dates[-1], 42.1, 42.7, 39.7, 40.0, 1_970_000.0),
    ]
    merged2, diags2 = store.merge_ohlcv_1d("EIL", inc)
    assert len(merged2) == 220
    assert diags2 == []

    # 1. Single-bar finalized overlap with halved price -> MUST refuse splice (B08)
    single_overlap = [OHLCVBar(dates[-1], 21.0, 21.3, 19.8, 20.0, 3_940_000.0)]
    kept1, d_single = store.merge_ohlcv_1d("EIL", single_overlap)
    assert any(d.code == "OHLCV_SPLIT_RESTATEMENT_NEEDS_FULL_REFRESH" for d in d_single)
    assert len(kept1) == 220 and store.load_ohlcv_1d("EIL")[-1].close == 40.0

    # 2. Stale/truncated replacement (older half of history ending before 2026-12-17) -> MUST refuse truncation (B08)
    stale_half = [OHLCVBar(d, 19.0, 19.5, 18.7, 19.2, 4_000_000.0) for d in dates[:150]]
    kept2, d_stale = store.merge_ohlcv_1d("EIL", stale_half)
    assert any(d.code == "OHLCV_SPLIT_RESTATEMENT_NEEDS_FULL_REFRESH" for d in d_stale)
    assert len(kept2) == 220 and store.load_ohlcv_1d("EIL")[-1].date == dates[-1]

    # 3. Disjoint future bars with zero overlap -> MUST refuse blind concatenation (B08)
    disjoint = [OHLCVBar("2027-01-05", 20.0, 20.5, 19.8, 20.1, 1_000_000.0)]
    kept3, d_disj = store.merge_ohlcv_1d("EIL", disjoint)
    assert any(d.code == "OHLCV_DISJOINT_NEEDS_FULL_REFRESH" for d in d_disj)
    assert len(kept3) == 220

    # 4. 97.6% partial truncation (< ceil(98%)) MUST STILL BE REFUSED (B08 / M4-03)
    # 220 bars -> ceil(220 * 0.98) = 216; 215 bars (97.73%) must be rejected!
    partial_97 = [OHLCVBar(d, 19.0, 19.5, 18.7, 19.2, 4_000_000.0) for d in dates[5:]]  # 215/220 = 97.73%
    kept4, d_part = store.merge_ohlcv_1d("EIL", partial_97)
    assert any(d.code == "OHLCV_SPLIT_RESTATEMENT_NEEDS_FULL_REFRESH" for d in d_part)
    assert len(kept4) == 220 and store.load_ohlcv_1d("EIL")[-1].close == 40.0

    # 5. Complete full replacement (>= 98% coverage AND latest date >= existing) -> cleanly replaces
    full_restated = [OHLCVBar(d, 19.0, 19.5, 18.7, 19.2, 4_000_000.0) for d in dates]
    replaced, d_full = store.merge_ohlcv_1d("EIL", full_restated)
    assert any(d.code == "OHLCV_SPLIT_RESTATEMENT_REPLACED" for d in d_full)
    assert len(replaced) == 220 and store.load_ohlcv_1d("EIL")[-1].close == 19.2


def test_forensic_discoveries_canonical_dedup_and_concurrent_writers_no_lost_updates(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    # Seed discovery with legacy custom ID
    store.upsert_forensic_fields(
        "EIL", company_name="Express Insurance", latest_filing_period="2026-Q3", fundamental_verdict="WEAK_MOMENTUM_ONLY"
    )
    led1, added1 = store.append_discovery(
        "EIL",
        category="underwriting",
        finding="Q3 2026 underwriting posted a loss of -Tk 1.13 mn",
        source="LankaBD Q3 2026 PDF p.3",
        filing_period="2026-Q3",
        impact="bearish",
    )
    assert added1 is True

    # Replaying same finding with different whitespace/casing is idempotent (M23)
    led2, added2 = store.append_discovery(
        "EIL",
        category="Underwriting",
        finding="  Q3 2026   underwriting posted a loss of -Tk 1.13 mn ",
        source="Another Source",
        filing_period="2026-Q3",
        impact="bearish",
    )
    assert added2 is False
    assert len(led2.discoveries) == 1

    # Concurrent writers with synchronization barrier must lose ZERO updates under per-ticker flock (B09)
    barrier = threading.Barrier(4)
    results: list[bool] = []

    def _writer(idx: int) -> None:
        barrier.wait()
        _, ok = store.append_discovery(
            "EIL",
            category=f"cat{idx}",
            finding=f"Concurrent forensic discovery number {idx}",
            source=f"PDF p.{idx}",
            filing_period="2026-Q3",
        )
        results.append(ok)

    threads = [threading.Thread(target=_writer, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert all(results)
    final_led = store.load_forensic("EIL")
    assert final_led is not None and len(final_led.discoveries) == 5


def test_snapshot_ttl_temporal_coherence_and_position_non_clobbering(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    # Lazy directory creation: constructing MemoryStore creates ZERO directories (N06)
    assert not (tmp_path / "memory").exists()

    q = SnapshotQuote(ticker="EIL", name="Express Insurance", close=40.0, open=42.1, high=42.7, low=39.7, change_pct=-5.21, volume=1_970_000)
    t_open = datetime(2026, 12, 17, 11, 0, tzinfo=BST)
    store.save_market_snapshot([q], {"DSEX": {"close": 5654.0, "change": -0.5}}, t_open.isoformat(), now_bst=t_open)

    _, fresh_2m = store.load_market_snapshot(now_bst=t_open + timedelta(minutes=2))
    _, fresh_10m = store.load_market_snapshot(now_bst=t_open + timedelta(minutes=10))
    # Negative age (future clock skew) and post-close review of intraday snapshot MUST be stale (M22)
    _, fresh_past = store.load_market_snapshot(now_bst=t_open - timedelta(minutes=5))
    _, fresh_postclose = store.load_market_snapshot(now_bst=datetime(2026, 12, 17, 15, 0, tzinfo=BST))
    assert fresh_2m is True
    assert fresh_10m is False
    assert fresh_past is False
    assert fresh_postclose is False

    # Non-clobbering update_position preserves omitted fields (M24)
    store.save_position(PositionState(ticker="EIL", avg_cost=34.31, sold_fraction=0.5, realized_sell_price=41.60, active_stop=39.60, notes="Initial"))
    updated_pos = store.update_position("EIL", portfolio_weight_pct=15.0)
    assert updated_pos.sold_fraction == 0.5
    assert updated_pos.realized_sell_price == 41.60
    assert updated_pos.active_stop == 39.60
    assert updated_pos.notes == "Initial"
    assert updated_pos.portfolio_weight_pct == 15.0

    # Real DSE ampersand ticker KAY&QUE works cleanly (M18)
    store.merge_shareholding("KAY&QUE", [ShareholdingPoint("2026-11-30", 50.0, 0.0, 10.0, 0.0, 40.0)])
    assert len(store.load_shareholding("KAY&QUE")) == 1

    # Journal limit=0 returns empty list & skips malformed trailing lines (N06)
    store.append_journal("EIL", "test_event", {"note": "booked 50%"})
    jpath = store.ticker_dir("EIL") / "journal.jsonl"
    jpath.write_text(jpath.read_text(encoding="utf-8") + "{corrupt json\n", encoding="utf-8")
    assert store.read_journal("EIL", limit=0) == []
    assert len(store.read_journal("EIL", limit=10)) == 1


def test_read_only_memory_creates_no_directories_and_rejects_traversal(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    assert store.load_ohlcv_1d("NONEXISTENT") == []
    assert store.load_forensic("NONEXISTENT") is None
    assert store.load_position("NONEXISTENT") is None
    assert not (tmp_path / "memory").exists()

    for bad in ("", ".", "..", "../etc", "A/B", "BAD TICKER"):
        with pytest.raises(ValueError, match="Invalid DSE ticker"):
            store.load_ohlcv_1d(bad)


def test_forensic_upsert_monotonic_period_and_invariants(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    led1 = store.upsert_forensic_fields(
        "BRACBANK",
        company_name="BRAC Bank PLC",
        sector="Bank",
        market_category="A",
        latest_filing_period="2026-Q3",
        audited_eps=9.12,
        bank_npl_pct=3.10,
        fundamental_verdict="CLEAN_COMPOUNDER",
        source="LankaBD Q3 2026 PDF",
    )
    assert isinstance(led1.discoveries, tuple)

    # Structured upsert with an OLDER period (2024-Q1) MUST raise ValueError and leave audited_eps/period UNTOUCHED (M23)
    with pytest.raises(ValueError, match="Refused regressive forensic update"):
        store.upsert_forensic_fields("BRACBANK", latest_filing_period="2024-Q1", audited_eps=99.99)
    still_cur = store.load_forensic("BRACBANK")
    assert still_cur is not None
    assert still_cur.latest_filing_period == "2026-Q3"
    assert still_cur.audited_eps == 9.12

    # Malformed period format & sentinel strings (UNKNOWN/UNVERIFIED/blank) MUST raise ValueError on verified ledger (M4-05)
    for bad_p in ("garbage", "UNKNOWN", "UNVERIFIED", "", "   "):
        with pytest.raises(ValueError):
            store.upsert_forensic_fields("BRACBANK", latest_filing_period=bad_p, audited_eps=99.99)
    assert store.load_forensic("BRACBANK").latest_filing_period == "2026-Q3"

    # Advancing period 2026-Q3 -> 2026-Q4 without new verdict/source resets fundamental_verdict to UNVERIFIED (M4-06)
    led_q4 = store.upsert_forensic_fields("BRACBANK", latest_filing_period="2026-Q4", headline_nav=55.0)
    assert led_q4.latest_filing_period == "2026-Q4"
    assert led_q4.fundamental_verdict == "UNVERIFIED"
    from dse_ai_trading.contracts import is_forensic_verified
    assert not is_forensic_verified(led_q4)

    # Atomic commit_plan on INITIAL empty plan: 8 concurrent writers reading v1 -> EXACTLY 1 succeeds, 7 rejected (B4-01!)
    from dse_ai_trading.storage.memory import StalePlanVersionError
    store.save_position(PositionState(ticker="INITCO", avg_cost=34.31))
    b_init = threading.Barrier(8)
    ok_init: list[int] = []
    stale_init: list[int] = []

    def _init_writer(idx: int) -> None:
        b_init.wait()
        try:
            store.commit_plan(
                "INITCO", expected_version=1, active_stop=39.60, active_vol_break_line=40.30,
                active_target1_low=43.80, active_target1_high=45.30, active_target2_low=46.00 + idx * 0.10, active_target2_high=47.00 + idx * 0.10,
            )
            ok_init.append(idx)
        except StalePlanVersionError:
            stale_init.append(idx)

    ts = [threading.Thread(target=_init_writer, args=(i,)) for i in range(8)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(ok_init) == 1 and len(stale_init) == 7
    assert store.load_position("INITCO").plan_version == 2

    # update_position on plan fields advances plan_version & blocks increasing sold_fraction without realized_sell_price (B4-01 & M4-08)
    p_amended = store.update_position("INITCO", active_target2_low=48.00, active_target2_high=49.00)
    assert p_amended.plan_version == 3
    with pytest.raises(StalePlanVersionError):
        store.commit_plan(
            "INITCO", expected_version=2, active_stop=39.60, active_vol_break_line=40.30,
            active_target1_low=43.80, active_target1_high=45.30, active_target2_low=46.00, active_target2_high=47.00,
        )

    store.save_position(PositionState(ticker="EIL", avg_cost=34.31, sold_fraction=0.5, realized_sell_price=41.60, active_stop=39.60, active_vol_break_line=40.30, plan_version=1))
    with pytest.raises(ValueError, match="realized_sell_price"):
        store.update_position("EIL", sold_fraction=0.75, target1_executed=True)

    p2, changed = store.commit_plan(
        "EIL", expected_version=1, active_stop=42.00, active_vol_break_line=42.50,
        active_target1_low=43.80, active_target1_high=45.30, active_target2_low=46.00, active_target2_high=47.00,
        now_iso="2026-12-17T12:00:00+06:00",
    )
    assert changed is True and p2.plan_version == 2 and p2.active_stop == 42.00 and p2.active_vol_break_line == 42.50
    with pytest.raises(StalePlanVersionError):
        store.commit_plan(
            "EIL", expected_version=1, active_stop=39.60, active_vol_break_line=40.30,
            active_target1_low=43.80, active_target1_high=45.30, active_target2_low=46.00, active_target2_high=47.00,
        )
    # Position invariants reject partial targets, vol_break_line >= T2, off-tick stops, target1_executed w/ 0 sold, & plan_version < 1 (M4-07)
    with pytest.raises(ValueError, match="active_vol_break_line"):
        PositionState(ticker="EIL", avg_cost=34.31, active_stop=42.00, active_vol_break_line=40.30)
    with pytest.raises(ValueError, match="active_vol_break_line"):
        PositionState(ticker="EIL", avg_cost=34.31, active_stop=45.90, active_vol_break_line=50.00, active_target1_low=43.80, active_target1_high=45.30, active_target2_low=46.00, active_target2_high=47.00)
    with pytest.raises(ValueError, match="0.10 tick"):
        PositionState(ticker="EIL", avg_cost=34.31, active_stop=39.64)
    with pytest.raises(ValueError, match="target1_executed"):
        PositionState(ticker="EIL", avg_cost=34.31, sold_fraction=0.0, target1_executed=True)
    with pytest.raises(ValueError, match="plan_version"):
        PositionState(ticker="EIL", avg_cost=34.31, plan_version=-1)
    with pytest.raises(ValueError, match="all-or-none"):
        PositionState(ticker="EIL", avg_cost=34.31, active_target1_low=43.80)

    # ShareholdingPoint rejects invalid totals and malformed dates (MINOR-R2-2)
    with pytest.raises(ValueError, match="sum near 100%"):
        ShareholdingPoint("2026-11-30", 50.0, 0.0, 10.0, 0.0, 10.0)
    with pytest.raises(ValueError):
        ShareholdingPoint("2026-13-40", 50.0, 0.0, 10.0, 0.0, 40.0)

    # PositionState rejects invalid avg_cost, sold_fraction > 0 without price, or bad weight
    with pytest.raises(ValueError, match="realized_sell_price"):
        PositionState(ticker="EIL", avg_cost=34.31, sold_fraction=0.5, realized_sell_price=None)
    with pytest.raises(ValueError, match="avg_cost"):
        PositionState(ticker="EIL", avg_cost=0.0)
    with pytest.raises(ValueError, match="portfolio_weight_pct"):
        PositionState(ticker="EIL", avg_cost=34.31, portfolio_weight_pct=120.0)
