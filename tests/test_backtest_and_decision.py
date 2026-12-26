"""Tests for unified backtester, persistent-plan decision lifecycle, price-band invariants, entry gates, and alerts."""

from __future__ import annotations

import os
import re
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from dse_ai_trading.contracts import (
    Diagnostic,
    DiagnosticSeverity,
    ForensicLedger,
    MarketRegime,
    OHLCVBar,
    PositionState,
    ShareholdingPoint,
    SnapshotQuote,
    SourceInfo,
    VerdictCode,
    is_forensic_verified,
)
from dse_ai_trading.core.backtest import classify_regime, classify_regime_point, run_regime_backtest
from dse_ai_trading.core.decision import build_trade_decision
from dse_ai_trading.core.indicators import compute_indicators
from dse_ai_trading.core.intraday import analyze_intraday_tape
from dse_ai_trading.core.peers import compute_peer_benchmark
from dse_ai_trading.core.regulatory import compute_regulatory_profile
from dse_ai_trading.core.structure import compute_structure
from dse_ai_trading.orchestrator import analyze_ticker
from dse_ai_trading.renderers.alert import lint_plain_english_alert, render_plain_english_alert
from dse_ai_trading.renderers.dossier import render_institutional_dossier
from dse_ai_trading.storage.memory import MemoryStore

BST = timezone(timedelta(hours=6))


def _valid_dse_dates(count: int, start: date = date(2024, 1, 1)) -> list[str]:
    out: list[str] = []
    cur = start
    while len(out) < count:
        if cur.weekday() not in (4, 5):
            out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def _parabolic_series(start: date = date(2024, 1, 1)) -> list[OHLCVBar]:
    closes = [48.0] * 140 + [29.0] * 130 + [29.0, 31.9, 35.0, 36.1, 38.4, 40.4, 42.2, 40.8]
    dates = _valid_dse_dates(len(closes), start=start)
    bars: list[OHLCVBar] = []
    for i, (d, c) in enumerate(zip(dates, closes)):
        prev = closes[i - 1] if i > 0 else c
        hi = max(c, prev) * 1.015
        lo = min(c, prev) * 0.985
        vol = 3_000_000.0 if i >= len(closes) - 7 else 300_000.0
        bars.append(OHLCVBar(d, round(prev, 2), round(hi, 2), round(lo, 2), round(c, 2), vol))
    return bars


def _uptrend_bars(count: int = 270, start_px: float = 60.0, step: float = 0.03) -> list[OHLCVBar]:
    """Realistic uptrend with alternating minor pullbacks (RSI ~ 50-55, close > SMA50 > SMA200)."""
    dates = _valid_dse_dates(count, start=date(2024, 6, 2))
    out: list[OHLCVBar] = []
    px = start_px
    for i, d in enumerate(dates):
        delta = step * 2.2 if (i % 3 != 2) else -step * 2.0
        if i >= count - 4:
            delta = -step * 0.8  # Gentle pullback near SMA20
        prev = px
        px = round(max(1.0, px + delta), 2)
        hi = round(max(prev, px) * 1.008, 2)
        lo = round(min(prev, px) * 0.992, 2)
        out.append(OHLCVBar(d, prev, hi, lo, px, 2_000_000.0))
    return out


def test_backtest_low_sample_honesty_gate_first_touch_and_true_max_dd() -> None:
    # Build 295 bars with 1 clean parabolic event after 250-bar warmup -> triggers BACKTEST_LOW_SAMPLE_SIZE & first-touch stats
    tail_dates = _valid_dse_dates(25, start=date(2026, 2, 1))
    bars = _parabolic_series() + [
        OHLCVBar(d, 40.0 - idx * 0.4, 41.0 - idx * 0.3, 38.0 - idx * 0.5, 39.0 - idx * 0.4, 200_000.0)
        for idx, d in enumerate(tail_dates)
    ]
    res = run_regime_backtest(
        MarketRegime.PARABOLIC_RUN, {"TEST": bars}, "Tiny Test Universe", target_ticker="TEST", min_warmup_bars=250
    )
    assert res.low_sample_warning is True
    assert any(d.code == "BACKTEST_LOW_SAMPLE_SIZE" for d in res.diagnostics)
    assert res.sample_size >= 1
    assert res.true_max_dd_20d_median_pct is not None
    assert res.prob_target_before_stop_10d_pct is not None
    # First-touch probabilities must partition 100%
    total_p = (
        (res.prob_target_before_stop_10d_pct or 0.0)
        + (res.prob_stop_before_target_10d_pct or 0.0)
        + (res.prob_both_same_bar_10d_pct or 0.0)
        + (res.prob_neither_10d_pct or 0.0)
    )
    assert total_p == pytest.approx(100.0, abs=0.3)


def test_unified_live_vs_historical_regime_equivalence() -> None:
    bars = _parabolic_series()
    ind = compute_indicators(bars)
    st = compute_structure(bars)
    live_reg = classify_regime(ind, st)
    hist_reg = classify_regime_point(
        close=ind.close,
        rsi=ind.rsi_14,
        ret6_pct=ind.ret_6d_pct,
        ext20_pct=ind.ext_above_sma20_pct,
        sma20=ind.sma_20,
        sma50=ind.sma_50,
        sma200=ind.sma_200,
        prior_52w_high=st.pre_impulse_52w_high,
    )
    assert live_reg == hist_reg == MarketRegime.PARABOLIC_RUN


def test_sequential_eil_persistent_plan_lifecycle_and_decision_rendering_equivalence(tmp_path: Path) -> None:
    """B01, B03, B04: Published plan stays authoritative — stops never retreat, targets never run away, vol_break_line fires EXIT."""
    store = MemoryStore(tmp_path / "memory")
    bars = _parabolic_series()
    store.merge_ohlcv_1d("EIL", bars)
    store.save_position(PositionState(ticker="EIL", avg_cost=34.31, sold_fraction=0.5, realized_sell_price=41.60))
    store.save_forensic(
        ForensicLedger(
            ticker="EIL",
            company_name="Express Insurance Ltd.",
            sector="Insurance",
            sub_sector="General Insurance",
            market_category="B",
            latest_filing_period="2026-Q3",
            updated_at="2026-12-17T14:00:00+06:00",
            total_shares=65_197_464,
            audited_eps=1.18,
            ttm_eps=1.24,
            headline_nav=20.40,
            tangible_nav_ex_reval=18.90,
            roe_annualized_pct=6.7,
            last_cash_dividend_pct=5.0,
            fundamental_verdict="WEAK_MOMENTUM_ONLY",
        )
    )

    last_d = date.fromisoformat(bars[-1].date)

    def _run_step(close: float, chg: float, vol: float, peers_green_chg: float = 2.0, hour: int = 14, minute: int = 5):
        eil_q = SnapshotQuote(
            ticker="EIL", name="Express Insurance Ltd.", close=close, open=41.5, high=max(close, 42.0), low=min(close, 39.7),
            change_pct=chg, volume=vol, avg_volume_10d=2_200_000, industry="Multi-Line Insurance", pe_ttm=round(close / 1.24, 2),
        )
        peers = [eil_q] + [
            SnapshotQuote(f"GEN{i}", f"Peer {i} Insurance", 50.0, 49.0, 51.0, 48.5, peers_green_chg, 400_000, industry="Multi-Line Insurance")
            for i in range(15)
        ]
        return analyze_ticker(
            "EIL",
            store,
            force_refresh=True,
            include_backtest=False,
            persist_plan=True,
            now_bst=datetime(last_d.year, last_d.month, last_d.day, hour, minute, tzinfo=BST),
            snapshot_fetcher=lambda: (peers, {"DSEX": {"close": 5654.0, "change": -0.48}}, SourceInfo("faux", last_d.isoformat(), "snap")),
            history_fetcher=lambda sym, interval, count: ([], None, None) if interval == "5m" else (bars, SourceInfo("faux", last_d.isoformat(), "1D"), None),
            quant_data_dir=tmp_path / "no_eco",
        )

    # 1. Initial publish at 40.80 -> commits active_stop, vol_break_line, Target 1, Target 2 to position.json
    b0 = _run_step(40.80, -3.32, 1_900_000)
    assert b0.decision.verdict in (VerdictCode.WATCH_CLOSELY_DEFENSIVE, VerdictCode.HOLD_BUT_WATCH_ROTATION)
    committed_stop = b0.decision.hard_stop_price
    committed_vb = b0.decision.vol_break_line
    committed_t1 = b0.decision.target1_zone
    committed_t2 = b0.decision.target2_zone
    assert committed_stop < committed_vb < 40.80 < committed_t1[0] <= committed_t1[1] < committed_t2[0] <= committed_t2[1]

    # Dossier has ALL 10 numbered sections & alert passes zero-jargon < 1,200 char linter
    dossier = render_institutional_dossier(b0)
    for sec_num in range(1, 11):
        assert f"## {sec_num}. " in dossier
    alert = render_plain_english_alert(b0)
    assert lint_plain_english_alert(alert) == []

    # 2. Drop to exact published vol_break_line on heavy volume (>= heavy_vol_mark) -> MUST fire EXIT_100_REMAINING (B03)
    b_vb = _run_step(committed_vb, -1.0, 2_900_000, peers_green_chg=0.5, hour=12, minute=30)
    assert b_vb.decision.verdict == VerdictCode.EXIT_100_REMAINING

    # 3. Closing breach 10 paisa below committed stop on moderate volume -> stop MUST NOT retreat; MUST fire EXIT_100_REMAINING (B04)
    b_stop = _run_step(round(committed_stop - 0.10, 2), -3.5, 1_500_000, hour=14, minute=5)
    assert b_stop.decision.hard_stop_price == committed_stop
    assert b_stop.decision.verdict == VerdictCode.EXIT_100_REMAINING

    # 4. Rally to published Target 1 -> Target 1 MUST NOT move away; MUST fire TRIM_50_OF_REMAINING_TARGET1 (B01)
    b_t1 = _run_step(committed_t1[0], 7.5, 2_800_000)
    assert b_t1.decision.target1_zone == committed_t1
    assert b_t1.decision.verdict == VerdictCode.TRIM_50_OF_REMAINING_TARGET1

    # 5. Rally to published Target 2 -> MUST fire EXIT_FINAL_100_TARGET2 (B01)
    b_t2 = _run_step(committed_t2[0], 5.0, 3_000_000)
    assert b_t2.decision.verdict == VerdictCode.EXIT_FINAL_100_TARGET2


def test_property_price_band_invariants_across_scales_and_narrow_cliffs() -> None:
    """B02 & BLOCKER-R2-1: Zero inverted targets, zero T1/T2 overlap, zero quiet-dip band touching stop or spot."""
    bars = _parabolic_series()
    ind = compute_indicators(bars)
    st = compute_structure(bars)

    # Test narrow BSEC cliff boundaries (44.50, 45.00, 45.80, 46.40, 48.00, 50.50) AND penny/bluechip scales
    for close in (40.00, 40.80, 44.50, 45.00, 45.80, 46.40, 48.00, 50.50):
        q = SnapshotQuote("EIL", "Express Insurance", close, close, close * 1.01, close * 0.99, 1.0, 1_500_000, avg_volume_10d=2_000_000, industry="Multi-Line Insurance")
        reg = compute_regulatory_profile(close=close, raw_category="B", audited_eps=1.18, ttm_eps=1.24, sector="Insurance")
        dec = build_trade_decision(q, ind, st, reg, MarketRegime.PARABOLIC_RUN, position=PositionState("EIL", 34.31, sold_fraction=0.5, realized_sell_price=41.60))
        assert dec.target1_zone[0] <= dec.target1_zone[1], f"Inverted T1 at {close}: {dec.target1_zone}"
        assert dec.target2_zone[0] <= dec.target2_zone[1], f"Inverted T2 at {close}: {dec.target2_zone}"
        assert dec.target1_zone == dec.target2_zone or dec.target1_zone[1] < dec.target2_zone[0], (
            f"Overlapping/inverted T1 vs T2 at {close}: {dec.target1_zone} vs {dec.target2_zone}"
        )
        for step in dec.exit_ladder:
            if "Quiet dip" in step.condition_plain:
                assert step.trigger_price_low is not None and step.trigger_price_high is not None
                assert dec.hard_stop_price < step.trigger_price_low <= step.trigger_price_high < close

    # Penny stock (4 BDT) & blue chip (3,000 BDT) scale invariance
    for sym, price in (("PENNY", 4.0), ("BLUECHIP", 3000.0)):
        sbars = _uptrend_bars(260, start_px=price * 0.95, step=price * 0.0002)
        sind = compute_indicators(sbars)
        sst = compute_structure(sbars)
        sq = SnapshotQuote(sym, sym, price, price, price * 1.01, price * 0.99, 0.2, 500_000, avg_volume_10d=500_000, industry="Pharmaceuticals")
        sreg = compute_regulatory_profile(price, "A", audited_eps=price / 15.0, ttm_eps=price / 14.0, sector="Pharmaceuticals")
        sdec = build_trade_decision(sq, sind, sst, sreg, MarketRegime.UPTREND_PULLBACK, position=PositionState(sym, price * 0.9))
        assert sdec.hard_stop_price < price < sdec.target1_zone[0] <= sdec.target1_zone[1] < sdec.target2_zone[0] <= sdec.target2_zone[1] < price * 1.30


def test_entry_readiness_gate_blocks_unverified_stub_weak_fundamentals_and_regulatory_risks(tmp_path: Path) -> None:
    """BLOCKER-R2-2, MAJOR-R3-3, B06, B07: Stub/garbage ledger, missing bank prereqs, paid-up <2000 Cr ban, 9% NPL, or missing shareholding MUST block BUY_ZONE."""
    bars = _uptrend_bars(270, start_px=60.0, step=0.03)
    last_c = bars[-1].close
    ind = compute_indicators(bars)
    st = compute_structure(bars)
    q = SnapshotQuote("BRACBANK", "BRAC Bank PLC", last_c, last_c, last_c + 0.5, last_c - 0.5, 0.4, 2_000_000, avg_volume_10d=2_000_000, industry="Major Banks", sector="Finance")
    peers = compute_peer_benchmark(q, [q] + [SnapshotQuote(f"B{i}", f"Bank {i}", 20.0, 20.0, 20.5, 19.8, 1.0, 500_000, industry="Major Banks", sector="Finance") for i in range(12)])
    sh_clean = {"trend": "INSTITUTIONAL_ACCUMULATION", "months_count": 13, "delta_12m_pp": 2.5, "sponsor_delta_from_peak_pp": 0.0}

    # 1. Stub ledger (latest_filing_period="UNVERIFIED") & garbage period/verdict -> MUST block BUY_ZONE
    stub = ForensicLedger("BRACBANK", "BRAC Bank PLC", "Bank", "Conventional Banks", "A", "UNVERIFIED", "2026-12-17", bank_npl_pct=3.0)
    garbage = ForensicLedger("BRACBANK", "BRAC Bank PLC", "Bank", "Conventional Banks", "A", "garbage", "2026-12-17", roe_annualized_pct=16.0, bank_npl_pct=3.0, fundamental_verdict="SELL", sources=("PDF",))
    assert not is_forensic_verified(stub)
    assert not is_forensic_verified(garbage)
    reg_clean = compute_regulatory_profile(
        last_c, "A", 9.0, 10.0, sub_sector="Conventional Banks",
        bank_npl_pct=3.0, bank_provision_shortfall=False, bank_provision_deferral=False,
        bank_crar_adequate=True, bank_paid_up_capital_cr=2400.0,
    )
    assert reg_clean.bank_dividend_eligible is True
    dec_stub = build_trade_decision(q, ind, st, reg_clean, MarketRegime.UPTREND_PULLBACK, peers=peers, forensic=stub)
    assert dec_stub.verdict == VerdictCode.NO_POSITION_WAIT_PULLBACK
    assert "below today's average" not in dec_stub.outlook_plain  # Not below VWAP!
    dec_garbage = build_trade_decision(q, ind, st, reg_clean, MarketRegime.UPTREND_PULLBACK, peers=peers, forensic=garbage)
    assert dec_garbage.verdict == VerdictCode.NO_POSITION_WAIT_PULLBACK

    # 2. Verified ledger with 9% Bank NPL (near 10% cliff) OR missing bank prereqs OR paid-up < 2,000 Cr -> MUST block BUY_ZONE
    verified_9npl = ForensicLedger("BRACBANK", "BRAC Bank PLC", "Bank", "Conventional Banks", "A", "2026-Q3", "2026-12-17", roe_annualized_pct=16.0, bank_npl_pct=9.0, fundamental_verdict="QUALITY_HOLD", sources=("Q3 PDF",))
    reg_9npl = compute_regulatory_profile(last_c, "A", 9.0, 10.0, sub_sector="Conventional Banks", bank_npl_pct=9.0, bank_provision_shortfall=False, bank_provision_deferral=False, bank_crar_adequate=True, bank_paid_up_capital_cr=2400.0)
    dec_9npl = build_trade_decision(q, ind, st, reg_9npl, MarketRegime.UPTREND_PULLBACK, peers=peers, forensic=verified_9npl)
    assert dec_9npl.verdict == VerdictCode.NO_POSITION_WAIT_PULLBACK

    verified_ok = ForensicLedger("BRACBANK", "BRAC Bank PLC", "Bank", "Conventional Banks", "A", "2026-Q3", "2026-12-17", roe_annualized_pct=16.0, bank_npl_pct=3.0, fundamental_verdict="QUALITY_HOLD", sources=("Q3 PDF",))
    reg_unverified_prereqs = compute_regulatory_profile(last_c, "A", 9.0, 10.0, sub_sector="Conventional Banks", bank_npl_pct=3.0)
    assert reg_unverified_prereqs.bank_dividend_eligible is None
    dec_unv = build_trade_decision(q, ind, st, reg_unverified_prereqs, MarketRegime.UPTREND_PULLBACK, peers=peers, forensic=verified_ok)
    assert dec_unv.verdict == VerdictCode.NO_POSITION_WAIT_PULLBACK

    reg_low_paidup = compute_regulatory_profile(last_c, "A", 9.0, 10.0, sub_sector="Conventional Banks", bank_npl_pct=3.0, bank_provision_shortfall=False, bank_provision_deferral=False, bank_crar_adequate=True, bank_paid_up_capital_cr=1500.0)
    assert reg_low_paidup.bank_dividend_eligible is False
    dec_low_paidup = build_trade_decision(q, ind, st, reg_low_paidup, MarketRegime.UPTREND_PULLBACK, peers=peers, forensic=verified_ok)
    assert dec_low_paidup.verdict == VerdictCode.NO_POSITION_WAIT_PULLBACK

    # 3. Verified ledger + clean 3% NPL + all BB prereqs verified + shareholding + clean sector + 270 bars -> UNLOCKS NO_POSITION_BUY_ZONE!
    dec_ok = build_trade_decision(q, ind, st, reg_clean, MarketRegime.UPTREND_PULLBACK, peers=peers, forensic=verified_ok)
    assert dec_ok.verdict == VerdictCode.NO_POSITION_BUY_ZONE
    # Missing shareholding diagnostic blocks BUY_ZONE (MYOPIA_MISSING_SHAREHOLDING)
    miss_sh = (Diagnostic("MYOPIA_MISSING_SHAREHOLDING", DiagnosticSeverity.WARNING, "Missing shareholding"),)
    dec_no_sh = build_trade_decision(q, ind, st, reg_clean, MarketRegime.UPTREND_PULLBACK, peers=peers, shareholding_diagnostics=miss_sh, forensic=verified_ok)
    assert dec_no_sh.verdict == VerdictCode.NO_POSITION_WAIT_PULLBACK


def test_orchestrator_auto_full_refresh_and_failed_recovery_diagnostic(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    orig_bars = _parabolic_series()
    store.merge_ohlcv_1d("SPLITCO", orig_bars)

    halved_full = [
        OHLCVBar(b.date, round(b.open / 2, 2), round(b.high / 2, 2), round(b.low / 2, 2), round(b.close / 2, 2), b.volume * 2)
        for b in orig_bars
    ]
    fetched_counts: list[int] = []

    def fake_hist(sym: str, interval: str, count: int):
        if interval == "5m":
            return [], None, None
        fetched_counts.append(count)
        if count <= 100:
            return halved_full[-count:], SourceInfo("faux", "2026-12-17", "1D-short"), None
        return halved_full, SourceInfo("faux", "2026-12-17", "1D-full"), None

    q = SnapshotQuote("SPLITCO", "Split Co", halved_full[-1].close, halved_full[-1].open, halved_full[-1].high, halved_full[-1].low, -2.0, 2_000_000, industry="Pharmaceuticals")
    bundle = analyze_ticker(
        "SPLITCO",
        store,
        include_backtest=False,
        now_bst=datetime(2026, 12, 17, 14, 5, tzinfo=BST),
        snapshot_fetcher=lambda: ([q], {"DSEX": {"close": 5654.0, "change": 0.0}}, SourceInfo("faux", "2026-12-17", "snap")),
        history_fetcher=fake_hist,
        quant_data_dir=tmp_path / "no_eco",
    )
    assert fetched_counts == [60, 1500]
    assert any(d.code == "OHLCV_SPLIT_RESTATEMENT_REPLACED" for d in bundle.diagnostics)

    # Failed recovery (full 1500 fetch returns empty) MUST emit CRITICAL OHLCV_RESTATEMENT_RECOVERY_FAILED (B08)
    store2 = MemoryStore(tmp_path / "memory2")
    store2.merge_ohlcv_1d("FAILCO", orig_bars)

    def fail_full_hist(sym: str, interval: str, count: int):
        if interval == "5m":
            return [], None, None
        if count <= 100:
            return halved_full[-count:], SourceInfo("faux", "2026-12-17", "1D-short"), None
        return [], None, None

    q2 = SnapshotQuote("FAILCO", "Fail Co", halved_full[-1].close, halved_full[-1].open, halved_full[-1].high, halved_full[-1].low, -2.0, 2_000_000, industry="Pharmaceuticals")
    bundle_fail = analyze_ticker(
        "FAILCO",
        store2,
        include_backtest=False,
        now_bst=datetime(2026, 12, 17, 14, 5, tzinfo=BST),
        snapshot_fetcher=lambda: ([q2], {"DSEX": {"close": 5654.0, "change": 0.0}}, SourceInfo("faux", "2026-12-17", "snap")),
        history_fetcher=fail_full_hist,
        quant_data_dir=tmp_path / "no_eco",
    )
    assert any(d.code == "OHLCV_RESTATEMENT_RECOVERY_FAILED" for d in bundle_fail.diagnostics)


def test_all_verdicts_and_gold_examples_pass_strict_alert_linter_and_skill_bash_discovery(tmp_path: Path) -> None:
    """MAJOR-R2-3, N03, BLOCKER-R2-3: Strict <1200 char budget on worst-case 12-char tickers, all 6 gold examples, & SKILL.md bash."""
    # Exact boundary 1,200 chars MUST fail strict `< 1200` lint (N03)
    assert any("1200" in v for v in lint_plain_english_alert("A" * 1200))
    assert any("RSI" in v or "VWAP" in v for v in lint_plain_english_alert("Watch RSI and VWAP carefully."))

    # Stress-test WATCH_CLOSELY_DEFENSIVE + bearish divergence on a long 10-char ticker + longest sub-sector (MAJOR-R2-3)
    bars = _parabolic_series()
    ind = compute_indicators(bars)
    st = compute_structure(bars)
    q = SnapshotQuote("LANKABAFIN", "LankaBangla Finance PLC", 40.20, 42.10, 42.50, 39.80, -4.51, 1_800_000, avg_volume_10d=2_500_000, industry="Finance/Rental/Leasing")
    peers = compute_peer_benchmark(q, [q] + [SnapshotQuote(f"NBFI{i}", f"NBFI {i}", 20.0, 19.5, 20.5, 19.4, 3.0, 500_000, industry="Finance/Rental/Leasing") for i in range(15)])
    reg = compute_regulatory_profile(40.20, "B", 1.18, 1.24, sub_sector="Financial Institutions (NBFI)")
    pos = PositionState("LANKABAFIN", 45.00, sold_fraction=0.5, realized_sell_price=41.60, active_stop=39.60)
    dec = build_trade_decision(q, ind, st, reg, MarketRegime.PARABOLIC_RUN, peers=peers, position=pos)
    assert dec.verdict == VerdictCode.WATCH_CLOSELY_DEFENSIVE
    from dse_ai_trading.contracts import AnalysisBundle
    bundle = AnalysisBundle("LANKABAFIN", "2026-12-17 15:00 BST", q, 5654.0, -0.5, ind, st, reg, None, (), {}, peers, None, None, None, pos, dec, (), ())
    alert = render_plain_english_alert(bundle)
    assert lint_plain_english_alert(alert) == [], f"Overflow/jargon: len={len(alert)}, {lint_plain_english_alert(alert)}"
    assert "loss" in alert.lower()  # Negative blended P&L says 'loss', never 'profit' (N03)

    # All 6 Gold Examples in skills/dse-trade-analyst/references/gold-examples.md MUST pass lint_plain_english_alert!
    repo_root = Path(__file__).resolve().parents[1]
    gold_text = (repo_root / "skills/dse-trade-analyst/references/gold-examples.md").read_text(encoding="utf-8")
    blocks = re.findall(r"(?:^>.*\n)+", gold_text, flags=re.MULTILINE)
    assert len(blocks) == 6
    for idx, blk in enumerate(blocks, 1):
        plain = "\n".join(line[2:] if line.startswith("> ") else line[1:] for line in blk.strip().splitlines())
        assert lint_plain_english_alert(plain) == [], f"Gold example #{idx} failed linter: len={len(plain)}, {lint_plain_english_alert(plain)}"

    # Verify SKILL.md dynamic REPO discovery works in `bash -c` from BOTH repo root AND /tmp (BLOCKER-R2-3)
    skill_md = (repo_root / "skills/dse-trade-analyst/SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"```bash\n(REPO=.*?CLI=.*?)\n```", skill_md, flags=re.DOTALL)
    assert m is not None
    snippet = m.group(1) + '\necho "$REPO|$CLI"'
    # Simulate this checkout being installed, even on machines with another checkout in HOME.
    installed = tmp_path / '.pi/agent/skills/dse-trade-analyst'
    installed.parent.mkdir(parents=True)
    installed.symlink_to(repo_root / 'skills/dse-trade-analyst', target_is_directory=True)
    env = {**os.environ, 'HOME': str(tmp_path), 'DSE_AI_TRADING_REPO': ''}
    for cwd in (str(repo_root), "/tmp"):
        proc = subprocess.run(["bash", "-c", snippet], cwd=cwd, env=env, capture_output=True, text=True, check=True)
        resolved_repo, resolved_cli = proc.stdout.strip().split("|")
        assert Path(resolved_repo) == repo_root, f"Bad REPO from {cwd}: {resolved_repo}"
        assert Path(resolved_cli).is_file()


def test_v4_trailing_stop_cotrails_vol_break_line_and_partial_trim_ladders_and_post_t1_pnl() -> None:
    """BLOCKER-R3-1, BLOCKER-R3-2, MAJOR-R3-4: Co-trailing vol_break_line, coherent TRIM_50/DEFENSIVE_TRIM_50 ladders, post-T1 P&L."""
    bars = _parabolic_series()
    ind = compute_indicators(bars)
    st = compute_structure(bars)
    reg = compute_regulatory_profile(45.00, "B", audited_eps=1.18, ttm_eps=1.24, sector="Insurance")
    q_t1 = SnapshotQuote("EIL", "Express Insurance", 45.00, 43.00, 45.40, 42.80, 7.0, 3_000_000, avg_volume_10d=2_000_000, industry="Multi-Line Insurance")
    pos_committed = PositionState(
        ticker="EIL", avg_cost=34.31, sold_fraction=0.50, realized_sell_price=41.60,
        active_stop=39.60, active_vol_break_line=40.30,
        active_target1_low=43.80, active_target1_high=45.30,
        active_target2_low=46.00, active_target2_high=47.00,
    )
    dec_t1 = build_trade_decision(q_t1, ind, st, reg, MarketRegime.PARABOLIC_RUN, position=pos_committed)
    assert dec_t1.verdict == VerdictCode.TRIM_50_OF_REMAINING_TARGET1
    # BLOCKER-R3-1: Raised stop MUST co-trail vol_break_line so hard_stop <= vol_break_line < Target 2
    assert dec_t1.hard_stop_price <= dec_t1.vol_break_line < dec_t1.target2_zone[0]
    # BLOCKER-R3-2: Dedicated TRIM_50 ladder starts with immediate T1 sell, has ZERO quiet-dip or weak-bounce contradiction
    assert dec_t1.exit_ladder[0].direction == "immediate"
    assert "Sell 50% of remaining now" in dec_t1.exit_ladder[0].condition_plain
    assert all("Quiet dip" not in s.condition_plain and "Weak bounce" not in s.condition_plain for s in dec_t1.exit_ladder)

    # DEFENSIVE_TRIM_50_WEAK_BOUNCE at 43.40 (below VWAP 43.73) with weak volume -> dedicated defensive ladder, no overlap with T1
    q_wb = SnapshotQuote("EIL", "Express Insurance", 43.40, 43.10, 44.70, 43.10, 4.0, 900_000, avg_volume_10d=2_000_000, industry="Multi-Line Insurance")
    dec_wb = build_trade_decision(q_wb, ind, st, reg, MarketRegime.PARABOLIC_RUN, position=pos_committed)
    assert dec_wb.verdict == VerdictCode.DEFENSIVE_TRIM_50_WEAK_BOUNCE
    assert dec_wb.exit_ladder[0].direction == "immediate"
    assert "Trim 50% of remaining now" in dec_wb.exit_ladder[0].condition_plain
    assert all("Quiet dip" not in s.condition_plain for s in dec_wb.exit_ladder)
    assert dec_wb.hard_stop_price <= dec_wb.vol_break_line

    # MAJOR-R3-4: When target1_executed=True (already sold 50% at 41.60 + 25% at 44.50 -> sold_fraction=0.75, avg=42.57),
    # remaining 25% goes to Target 2 ONLY (never double-counted at Target 1!)
    pos_post_t1 = PositionState(
        ticker="EIL", avg_cost=34.31, sold_fraction=0.75, realized_sell_price=42.57,
        target1_executed=True, active_stop=42.00, active_vol_break_line=42.60,
        active_target1_low=43.80, active_target1_high=45.30,
        active_target2_low=46.00, active_target2_high=47.00,
    )
    q_hold = SnapshotQuote("EIL", "Express Insurance", 43.00, 43.20, 43.50, 42.80, -0.5, 1_400_000, avg_volume_10d=2_000_000, industry="Multi-Line Insurance")
    dec_post_t1 = build_trade_decision(q_hold, ind, st, reg, MarketRegime.PARABOLIC_RUN, position=pos_post_t1)
    t2_mid = (46.00 + 47.00) / 2.0
    expected_gross = 0.75 * 42.57 + 0.25 * t2_mid
    expected_net_pct = round((expected_gross / 34.31 - 1.0) * 100.0 - 0.50, 2)
    assert dec_post_t1.blended_pnl_at_targets_pct == pytest.approx(expected_net_pct, abs=0.05)


def test_v4_buy_band_clamping_live_missing_intraday_and_all_verdicts_zero_jargon() -> None:
    """SUMITPOWER BUY clamp, live-hour missing-intraday safety (M19/M22), RANGE_CONSOLIDATION zero-jargon, >=20% concentration."""
    # 1. Ultra-tight ATR stock (SUMITPOWER-like 16.30) MUST never emit inverted BUY band or stop >= close
    tight_bars = _uptrend_bars(270, start_px=15.0, step=0.005)
    t_close = tight_bars[-1].close
    t_ind = compute_indicators(tight_bars)
    t_st = compute_structure(tight_bars)
    t_q = SnapshotQuote("SUMITPOWER", "Summit Power", t_close, t_close, t_close + 0.1, t_close - 0.1, 0.2, 500_000, avg_volume_10d=500_000, industry="Electric Utilities")
    t_reg = compute_regulatory_profile(t_close, "A", audited_eps=2.0, ttm_eps=2.1, sector="Fuel & Power")
    t_peers = compute_peer_benchmark(t_q, [t_q] + [SnapshotQuote(f"P{i}", f"Power {i}", 20.0, 20.0, 20.2, 19.8, 0.8, 300_000, industry="Electric Utilities") for i in range(8)])
    t_for = ForensicLedger("SUMITPOWER", "Summit Power", "Fuel & Power", "Fuel & Power", "A", "2026-Q3", "2026-12-17", roe_annualized_pct=14.0, fundamental_verdict="QUALITY_HOLD", sources=("Q3 PDF",))
    dec_buy = build_trade_decision(t_q, t_ind, t_st, t_reg, MarketRegime.UPTREND_PULLBACK, peers=t_peers, forensic=t_for)
    if dec_buy.verdict == VerdictCode.NO_POSITION_BUY_ZONE:
        assert dec_buy.hard_stop_price < t_close
        for s in dec_buy.exit_ladder:
            if s.trigger_price_low is not None and s.trigger_price_high is not None:
                assert s.trigger_price_low <= s.trigger_price_high

    # 2. Live 11:00 AM missing intraday tape MUST NOT fall back to CLOSE_1405 and fire false EXIT_100 (M19/M22)
    pbars = _parabolic_series()
    pind = compute_indicators(pbars)
    pst = compute_structure(pbars)
    preg = compute_regulatory_profile(39.40, "B", audited_eps=1.18, ttm_eps=1.24, sector="Insurance")
    pq = SnapshotQuote("EIL", "Express Insurance", 39.40, 40.50, 40.60, 39.30, -3.4, 800_000, avg_volume_10d=2_000_000, industry="Multi-Line Insurance")
    pos = PositionState("EIL", 34.31, sold_fraction=0.5, realized_sell_price=41.60, active_stop=39.60, active_vol_break_line=40.30, portfolio_weight_pct=25.0)
    dec_open = build_trade_decision(pq, pind, pst, preg, MarketRegime.PARABOLIC_RUN, intraday=None, position=pos, now_bst=datetime(2026, 12, 17, 11, 0, tzinfo=BST))
    assert dec_open.verdict == VerdictCode.WATCH_CLOSELY_DEFENSIVE  # NOT EXIT_100_REMAINING at 11:00 AM on light volume!
    assert "25%" in dec_open.outlook_plain

    # 3. NO_POSITION_WAIT_PULLBACK in RANGE_CONSOLIDATION must NOT leak banned word "consolidation"
    from dse_ai_trading.contracts import AnalysisBundle
    dec_wait = build_trade_decision(t_q, t_ind, t_st, t_reg, MarketRegime.RANGE_CONSOLIDATION, peers=t_peers, forensic=None)
    assert dec_wait.verdict == VerdictCode.NO_POSITION_WAIT_PULLBACK
    bundle_wait = AnalysisBundle("SUMITPOWER", "2026-12-17 15:00 BST", t_q, 5654.0, -0.5, t_ind, t_st, t_reg, None, (), {}, t_peers, None, None, None, None, dec_wait, (), ())
    alert_wait = render_plain_english_alert(bundle_wait)
    assert lint_plain_english_alert(alert_wait) == [], f"Wait alert leaked jargon: {lint_plain_english_alert(alert_wait)}"


def test_v4_prefix_equivalent_base_breakout_opening_first_touch_and_cooldown() -> None:
    """MAJOR-R3-1, M01, M03, M04: 0 live-vs-historical divergences across 60 bars, opening-first touch, liquidation-aware cooldown."""
    # Build 310-bar series with base + breakout + parabolic surge
    closes = [30.0 + (i % 5) * 0.2 for i in range(255)] + [31.5 + i * 0.4 for i in range(25)] + [41.5 + i * 1.1 for i in range(10)] + [50.0 - i * 0.5 for i in range(20)]
    dates = _valid_dse_dates(len(closes), start=date(2024, 1, 1))
    bars = [
        OHLCVBar(d, round(closes[max(0, i - 1)], 2), round(max(c, closes[max(0, i - 1)]) * 1.01, 2), round(min(c, closes[max(0, i - 1)]) * 0.99, 2), round(c, 2), 1_000_000.0)
        for i, (d, c) in enumerate(zip(dates, closes))
    ]
    # Check 0 divergences across 40 consecutive prefixes ending from bar 260..300
    for end_idx in range(260, 300):
        prefix = bars[: end_idx + 1]
        ind = compute_indicators(prefix)
        st = compute_structure(prefix)
        live = classify_regime(ind, st)
        # Historical prior_52w_high uses calendar-365d strictly before end_idx
        d_cur = date.fromisoformat(prefix[-1].date)
        cut = (d_cur - timedelta(days=365)).isoformat()
        prior_52w = max(b.high for b in prefix[:-1] if b.date >= cut)
        hist = classify_regime_point(
            close=ind.close, rsi=ind.rsi_14, ret6_pct=ind.ret_6d_pct, ext20_pct=ind.ext_above_sma20_pct,
            sma20=ind.sma_20, sma50=ind.sma_50, sma200=ind.sma_200, prior_52w_high=prior_52w,
            floor_frozen=any(d.code == "FLOOR_PRICE_FREEZE_DETECTED" for d in ind.diagnostics),
        )
        assert live == hist, f"Prefix divergence at {end_idx}: live={live} vs hist={hist}"

    # Opening-price-first first-touch: exact boundary 100 * 1.10 = 110.00000000000001 at open 110.0 MUST resolve as TARGET_FIRST (M4-16!)
    base250 = _parabolic_series()
    # Scale base250 so last close is exactly 100.0 (testing exact floating-point 100 * 1.10 boundary!)
    scale = 100.0 / base250[-1].close
    scaled250 = [
        OHLCVBar(b.date, round(b.open * scale, 2), round(b.high * scale, 2), round(b.low * scale, 2), round(b.close * scale, 2), b.volume)
        for b in base250
    ]
    scaled250[-1] = OHLCVBar(scaled250[-1].date, scaled250[-1].open, max(scaled250[-1].high, 100.0), min(scaled250[-1].low, 100.0), 100.0, scaled250[-1].volume)
    d_next = _valid_dse_dates(25, start=date.fromisoformat(scaled250[-1].date) + timedelta(days=1))
    gap_bar = OHLCVBar(d_next[0], 110.0, 110.0, 94.0, 95.0, 1_000_000.0)
    tail = [gap_bar] + [OHLCVBar(d, 95.0, 96.0, 94.0, 95.0, 500_000.0) for d in d_next[1:]]
    bt = run_regime_backtest(
        MarketRegime.PARABOLIC_RUN, {"GAPCO": scaled250 + tail}, "Gap Test",
        target_upside_pct=0.10, stop_drawdown_pct=-0.05, min_warmup_bars=250,
    )
    assert bt.sample_size >= 1
    assert bt.prob_target_before_stop_10d_pct == pytest.approx(100.0, abs=0.1)
    assert bt.prob_both_same_bar_10d_pct == pytest.approx(0.0, abs=0.1)


def test_v5_monotonic_vol_break_line_stale_conflict_rebuild_and_stop_only_exit_no_crash(tmp_path: Path) -> None:
    """BLOCKER-R4-1/B4-03, B4-02, B4-04, B4-07, M4-04, M4-08, M4-13: All Round 4 P0/P1 safety invariants."""
    # 1. BLOCKER-R4-1 / B4-03: Co-trailing stop MUST NEVER retreat committed active_vol_break_line downward!
    bars = _parabolic_series()
    ind = compute_indicators(bars)
    st = compute_structure(bars)
    reg = compute_regulatory_profile(40.80, "B", audited_eps=1.18, ttm_eps=1.24, sector="Insurance")
    pos_vb = PositionState(
        "EIL", avg_cost=34.31, sold_fraction=0.50, realized_sell_price=41.60,
        active_stop=38.00, active_vol_break_line=41.00,
        active_target1_low=43.80, active_target1_high=45.30,
        active_target2_low=46.00, active_target2_high=47.00,
    )
    q_crash = SnapshotQuote("EIL", "Express Insurance", 40.80, 42.50, 42.50, 40.50, -4.0, 3_000_000, avg_volume_10d=2_000_000, industry="Multi-Line Insurance")
    dec_vb = build_trade_decision(q_crash, ind, st, reg, MarketRegime.PARABOLIC_RUN, position=pos_vb, now_bst=datetime(2026, 12, 17, 12, 30, tzinfo=BST))
    assert dec_vb.vol_break_line == 41.00
    assert dec_vb.verdict == VerdictCode.EXIT_100_REMAINING

    # 2. M4-08: Defensive trim P&L models immediate 50% fill at current close + 50% runner at Target 2 midpoint
    pos_eil = PositionState(
        "EIL", avg_cost=34.31, sold_fraction=0.50, realized_sell_price=41.60,
        active_stop=39.60, active_vol_break_line=40.30,
        active_target1_low=43.80, active_target1_high=45.30,
        active_target2_low=46.00, active_target2_high=47.00,
    )
    q_wb = SnapshotQuote("EIL", "Express Insurance", 43.40, 43.10, 44.70, 43.10, 4.0, 900_000, avg_volume_10d=2_000_000, industry="Multi-Line Insurance")
    dec_wb = build_trade_decision(q_wb, ind, st, reg, MarketRegime.PARABOLIC_RUN, position=pos_eil)
    assert dec_wb.verdict == VerdictCode.DEFENSIVE_TRIM_50_WEAK_BOUNCE
    expected_def_pnl = round(((0.50 * 41.60 + 0.25 * 43.40 + 0.25 * 46.50) / 34.31 - 1.0) * 100.0 - 0.50, 2)
    assert dec_wb.blended_pnl_at_targets_pct == pytest.approx(expected_def_pnl, abs=0.05)

    # 3. M4-04: Unreconciled history on held position suppresses executable sell ladder (0% Wait only!)
    dec_unrec = build_trade_decision(q_crash, ind, st, reg, MarketRegime.PARABOLIC_RUN, position=pos_eil, history_reconciled_ok=False)
    assert dec_unrec.verdict == VerdictCode.WATCH_CLOSELY_DEFENSIVE
    assert all(s.sell_pct_of_remaining == 0 and s.action_label == "Wait" for s in dec_unrec.exit_ladder)

    # 4. M4-13: Stale prior-session CLOSE_1405 IntradayAnalysis MUST NOT override live 11:00 BST clock!
    from dse_ai_trading.contracts import IntradayAnalysis
    stale_intra = IntradayAnalysis("2026-12-16", "2026-12-16 14:20 BST", "CLOSE_1405", 50, 40.5, 40.6, 39.3, 39.4, 40.0, "intraday_bars(50)", -0.6, 8.0, 8.0, 3.0, 5.0, 0.0, "LOWER_HIGHS_AND_LOWER_LOWS", "summary")
    q_soft = SnapshotQuote("EIL", "Express Insurance", 39.40, 40.50, 40.60, 39.30, -3.4, 800_000, avg_volume_10d=2_000_000, industry="Multi-Line Insurance")
    dec_live = build_trade_decision(q_soft, ind, st, reg, MarketRegime.PARABOLIC_RUN, intraday=stale_intra, position=pos_eil, now_bst=datetime(2026, 12, 17, 11, 0, tzinfo=BST))
    assert dec_live.verdict == VerdictCode.WATCH_CLOSELY_DEFENSIVE  # NOT EXIT_100_REMAINING at 11:00 AM!

    # 5. PRE_OPEN emergency >=3% crash below safety line MUST fire EXIT_100_REMAINING (matches price-volume-scaling.md!)
    q_gap_crash = SnapshotQuote("EIL", "Express Insurance", 38.00, 38.00, 38.20, 37.90, -6.8, 1_000_000, avg_volume_10d=2_000_000, industry="Multi-Line Insurance")
    dec_pre_crash = build_trade_decision(q_gap_crash, ind, st, reg, MarketRegime.PARABOLIC_RUN, position=pos_eil, now_bst=datetime(2026, 12, 17, 10, 10, tzinfo=BST))
    assert dec_pre_crash.verdict == VerdictCode.EXIT_100_REMAINING

    # 6. B4-07: Stop-only position already below stop (32.00 vs active_stop 39.60) with persist_plan=True MUST NOT crash!
    store = MemoryStore(tmp_path / "mem_b407")
    low_bars = [OHLCVBar(b.date, 32.0, 32.5, 31.5, 32.0, 500_000.0) for b in bars[:-1]] + [OHLCVBar("2026-12-17", 32.0, 32.5, 31.5, 32.0, 500_000.0)]
    store.merge_ohlcv_1d("EIL", low_bars)
    store.save_position(PositionState("EIL", avg_cost=34.31, active_stop=39.60))
    q_low = SnapshotQuote("EIL", "Express Insurance", 32.0, 32.0, 32.5, 31.5, -2.0, 500_000, avg_volume_10d=500_000, industry="Multi-Line Insurance")
    b_exit = analyze_ticker(
        "EIL", store, include_backtest=False, include_intraday=False, persist_plan=True,
        now_bst=datetime(2026, 12, 17, 15, 0, tzinfo=BST),
        snapshot_fetcher=lambda: ([q_low], {}, SourceInfo("f", "2026-12-17", "s")),
        history_fetcher=lambda s, iv, n: (low_bars, SourceInfo("f", "2026-12-17", "h"), None),
        quant_data_dir=tmp_path / "no_eco",
    )
    assert b_exit.decision.verdict == VerdictCode.EXIT_100_REMAINING

    # 7. B4-02: StalePlanVersionError during persist_plan MUST reload position AND rebuild authoritative decision!
    store2 = MemoryStore(tmp_path / "mem_b402")
    fresh_bars = bars[:-1] + [OHLCVBar("2026-12-17", 41.5, 42.0, 40.5, 40.8, 2_000_000.0)]
    store2.merge_ohlcv_1d("EIL", fresh_bars)
    store2.save_position(PositionState("EIL", avg_cost=34.31, active_stop=38.00, active_vol_break_line=38.50, plan_version=1))
    q_408 = SnapshotQuote("EIL", "Express Insurance", 40.80, 41.50, 42.00, 40.50, -3.3, 1_500_000, avg_volume_10d=2_000_000, industry="Multi-Line Insurance")
    orig_commit = store2.commit_plan

    def _race_commit(sym, **kw):
        # Simulate another process bumping stop to 41.00 (v2) right before our v1 commit lands!
        store2.save_position(PositionState("EIL", avg_cost=34.31, active_stop=41.00, active_vol_break_line=41.20, plan_version=2))
        return orig_commit(sym, **kw)

    store2.commit_plan = _race_commit  # type: ignore[method-assign]
    b_race = analyze_ticker(
        "EIL", store2, include_backtest=False, include_intraday=False, persist_plan=True,
        now_bst=datetime(2026, 12, 17, 15, 0, tzinfo=BST),
        snapshot_fetcher=lambda: ([q_408], {}, SourceInfo("f", "2026-12-17", "s")),
        history_fetcher=lambda s, iv, n: (fresh_bars, SourceInfo("f", "2026-12-17", "h"), None),
        quant_data_dir=tmp_path / "no_eco",
    )
    assert any(d.code == "STALE_PLAN_COMMIT_CONFLICT" for d in b_race.diagnostics)
    assert b_race.position is not None
    assert b_race.position.active_stop == 41.00
    assert b_race.decision.hard_stop_price == 41.00
    assert b_race.decision.verdict == VerdictCode.EXIT_100_REMAINING

    # 8. B4-04: Empty daily refresh on stale Oct history MUST block fresh BUY (BOTH read-write AND read-only!)
    store3 = MemoryStore(tmp_path / "mem_b404")
    stale_bars = _uptrend_bars(270, start_px=60.0, step=0.03)  # ends in 2025, >1yr stale vs Dec 17 2026!
    store3.merge_ohlcv_1d("BRACBANK", stale_bars)
    store3.save_forensic(ForensicLedger("BRACBANK", "BRAC Bank PLC", "Bank", "Conventional Banks", "A", "2026-Q3", "2026-12-17", roe_annualized_pct=16.0, bank_npl_pct=3.0, bank_provision_shortfall=False, bank_provision_deferral=False, bank_crar_adequate=True, bank_paid_up_capital_cr=2400.0, fundamental_verdict="QUALITY_HOLD", sources=("Q3 PDF",)))
    q_bb = SnapshotQuote("BRACBANK", "BRAC Bank PLC", stale_bars[-1].close, stale_bars[-1].close, stale_bars[-1].close + 0.5, stale_bars[-1].close - 0.5, 0.5, 2_000_000, avg_volume_10d=2_000_000, industry="Major Banks", sector="Finance", pe_ttm=8.0)
    b_stale_ro = analyze_ticker(
        "BRACBANK", store3, include_backtest=False, include_intraday=False, read_only=True,
        now_bst=datetime(2026, 12, 17, 15, 0, tzinfo=BST),
        snapshot_fetcher=lambda: ([q_bb], {}, SourceInfo("f", "2026-12-17", "s")),
        history_fetcher=lambda s, iv, n: ([], None, None),
        quant_data_dir=tmp_path / "no_eco",
    )
    assert any(d.code == "OHLCV_HISTORY_STALE" for d in b_stale_ro.diagnostics)
    assert b_stale_ro.decision.verdict == VerdictCode.NO_POSITION_WAIT_PULLBACK


def test_v6_collapsed_target_reload_sliding_1500_split_and_multiquarter_pit_guard(tmp_path: Path, capsys) -> None:
    """BLOCKER-R5-1, MAJOR-R5-1, MAJOR-R5-2, MINOR-R5-1..3: Collapsed target reload, 1500-bar sliding split, PIT source dates, Life Insurer critique."""
    # 1. BLOCKER-R5-1: Reloading collapsed committed target band (46.0, 46.9)==(46.0, 46.9) stays idempotent & trails stop cleanly!
    # This scenario requires the effective August 2026 margin ceiling.
    bars = _parabolic_series(start=date(2025, 12, 1))
    last_d = date.fromisoformat(bars[-1].date)
    store = MemoryStore(tmp_path / "mem_r51")
    b1 = bars[:-1] + [OHLCVBar(last_d.isoformat(), 45.0, 45.8, 44.8, 45.5, 2_000_000.0)]
    store.merge_ohlcv_1d("EIL", b1)
    store.save_forensic(
        ForensicLedger(
            "EIL", "Express Insurance", "Insurance", "General Insurance", "B", "2026-Q3", last_d.isoformat(),
            audited_eps=1.18, ttm_eps=1.24, fundamental_verdict="WEAK_MOMENTUM_ONLY", sources=("Q3 PDF",),
        )
    )
    store.save_position(PositionState("EIL", avg_cost=34.31, sold_fraction=0.5, realized_sell_price=41.60))
    q1 = SnapshotQuote("EIL", "Express Insurance", 45.5, 45.0, 45.8, 44.8, 2.0, 2_000_000, avg_volume_10d=2_000_000, industry="Multi-Line Insurance")
    r1 = analyze_ticker(
        "EIL", store, include_backtest=False, include_intraday=False, persist_plan=True,
        now_bst=datetime(last_d.year, last_d.month, last_d.day, 15, 0, tzinfo=BST),
        snapshot_fetcher=lambda: ([q1], {}, SourceInfo("f", last_d.isoformat(), "s")),
        history_fetcher=lambda s, iv, n: (b1, SourceInfo("f", last_d.isoformat(), "h"), None),
        quant_data_dir=tmp_path / "no_eco",
    )
    r2 = analyze_ticker(
        "EIL", store, include_backtest=False, include_intraday=False, persist_plan=True,
        now_bst=datetime(last_d.year, last_d.month, last_d.day, 15, 5, tzinfo=BST),
        snapshot_fetcher=lambda: ([q1], {}, SourceInfo("f", last_d.isoformat(), "s")),
        history_fetcher=lambda s, iv, n: (b1, SourceInfo("f", last_d.isoformat(), "h"), None),
        quant_data_dir=tmp_path / "no_eco",
    )
    assert r1.decision.target1_zone == r1.decision.target2_zone == r2.decision.target1_zone == r2.decision.target2_zone
    assert r1.decision.blended_pnl_at_targets_pct == r2.decision.blended_pnl_at_targets_pct
    # Advancing next day trails stop cleanly without PLAN_COMMIT_SKIPPED!
    next_d = last_d + timedelta(days=1)
    while next_d.weekday() in (4, 5):
        next_d += timedelta(days=1)
    b3 = b1 + [OHLCVBar(next_d.isoformat(), 45.5, 45.9, 45.2, 45.8, 2_000_000.0)]
    q3 = SnapshotQuote("EIL", "Express Insurance", 45.8, 45.5, 45.9, 45.2, 0.66, 2_000_000, avg_volume_10d=2_000_000, industry="Multi-Line Insurance")
    r3 = analyze_ticker(
        "EIL", store, include_backtest=False, include_intraday=False, persist_plan=True,
        now_bst=datetime(next_d.year, next_d.month, next_d.day, 15, 0, tzinfo=BST),
        snapshot_fetcher=lambda: ([q3], {}, SourceInfo("f", next_d.isoformat(), "s")),
        history_fetcher=lambda s, iv, n: (b3, SourceInfo("f", next_d.isoformat(), "h"), None),
        quant_data_dir=tmp_path / "no_eco",
    )
    assert not any(d.code == "PLAN_COMMIT_SKIPPED" for d in r3.diagnostics)
    assert r3.position is not None
    assert r3.position.active_stop == r3.decision.hard_stop_price

    # 2. MAJOR-R5-1: 1,500-bar sliding-window split replacement shifted forward by 35 sessions MUST succeed cleanly!
    dates_1535 = _valid_dse_dates(1535, start=date(2020, 1, 1))
    cached_1500 = [OHLCVBar(d, 40.0, 41.0, 39.5, 40.0, 500_000.0) for d in dates_1535[:1500]]
    restated_1500 = [OHLCVBar(d, 36.36, 37.27, 35.91, 36.36, 550_000.0) for d in dates_1535[35:]]
    store_sp = MemoryStore(tmp_path / "mem_r5_split")
    store_sp.merge_ohlcv_1d("EIL", cached_1500)
    merged_sp, diags_sp = store_sp.merge_ohlcv_1d("EIL", restated_1500, replace_on_restatement=True)
    assert any(d.code == "OHLCV_SPLIT_RESTATEMENT_REPLACED" for d in diags_sp)
    assert len(merged_sp) == 1500 and merged_sp[-1].date == dates_1535[-1]

    # 3. MAJOR-R5-2 & MINOR-R5-1: Multi-quarter PIT source date guard (never matches older Q2 source date for Q3!) & Life Insurer critique
    from dse_ai_trading.cli import main
    import json as _json
    store_pit = MemoryStore(tmp_path / "mem_r5_pit")
    pit_dates = _valid_dse_dates(270, start=date(2025, 11, 1))
    pit_bars = [OHLCVBar(d, 35.0, 36.0, 34.0, 35.0, 500_000.0) for d in pit_dates]
    store_pit.merge_ohlcv_1d("EIL", pit_bars)
    store_pit.upsert_forensic_fields("EIL", sector="Insurance", sub_sector="General Insurance", market_category="B", latest_filing_period="2026-Q2", audited_eps=1.18, ttm_eps=1.05, fundamental_verdict="QUALITY_HOLD", source="LankaBD EIL 2026 Q2 PDF (29 Jul 2026)")
    assert main(["--memory-dir", str(tmp_path / "mem_r5_pit"), "enrich", "EIL", "--period", "2026-Q3", "--ttm-eps", "1.24", "--verdict", "WEAK_MOMENTUM_ONLY", "--source", "LankaBD EIL 2026 Q3 PDF (28 Oct 2026)"]) == 0
    capsys.readouterr()
    # On 2026-08-17 (after Q2 release Jul 29, BEFORE Q3 even ended Sep 30), Q3 ledger MUST be blocked!
    as_of_aug = next(d for d in pit_dates if d >= "2026-08-17")
    assert main(["--memory-dir", str(tmp_path / "mem_r5_pit"), "critique", "EIL", "--as-of", as_of_aug, "--allow-short-history", "--proposed-targets", "48.0"]) == 0
    out_pit = _json.loads(capsys.readouterr().out)
    assert out_pit["historical_forensic_available"] is False
    assert out_pit["historical_forensic_leak_blocked"] is True
    # No strategy flags -> strategy_pct is None (MINOR-R5-1)
    assert main(["--memory-dir", str(tmp_path / "mem_r5_pit"), "critique", "EIL"]) == 0
    out_nostrat = _json.loads(capsys.readouterr().out)
    assert out_nostrat["agreement_scorecard"]["strategy_pct"] is None

    # 4. MINOR-R5-3: TradingView-only Motor Vehicles / Medical Specialties fallback
    from dse_ai_trading.core.peers import classify_sub_sector
    assert classify_sub_sector(SnapshotQuote("AFTABAUTO", "Aftab Automobiles Ltd.", 35, 35, 36, 34, 0, 1000, industry="Motor Vehicles")) == "Engineering & Steel"
    assert classify_sub_sector(SnapshotQuote("JHRML", "JMI Hospital Requisite Mfg.", 60, 60, 61, 59, 0, 1000, industry="Medical Specialties")) == "Pharmaceuticals & Chemicals"


def test_v7_june30_fy_published_date_discovery_isolation_same_day_1500_split_and_zero_overlap_hole(tmp_path: Path, capsys) -> None:
    """MAJOR-R6-1, MAJOR-R6-2, MINOR-R6-1, MINOR-R6-2, MINOR-R6-3: All Round 6 PIT, OHLCV, & taxonomy fixes."""
    import json as _json
    from dse_ai_trading.cli import main

    # 1. MAJOR-R6-1: June-30 FY issuer (SQURPHARMA 2026-FY & 2027-Q1) explicit --published-date MUST work in critique --as-of!
    mem_sq = tmp_path / "mem_sq"
    st_sq = MemoryStore(mem_sq)
    dates_sq = _valid_dse_dates(300, start=date(2025, 10, 1))
    st_sq.merge_ohlcv_1d("SQURPHARMA", [OHLCVBar(d, 210.0, 215.0, 208.0, 212.0, 500_000.0) for d in dates_sq])
    assert main([
        "--memory-dir", str(mem_sq), "enrich", "SQURPHARMA",
        "--sector", "Pharmaceuticals & Chemicals", "--market-category", "A",
        "--period", "2026-FY", "--published-date", "2026-10-25",
        "--audited-eps", "24.50", "--ttm-eps", "25.80", "--verdict", "CLEAN_COMPOUNDER",
        "--source", "LankaBD SQURPHARMA FY2025-26 Annual Report (25 Oct 2026)",
    ]) == 0
    capsys.readouterr()
    assert main(["--memory-dir", str(mem_sq), "critique", "SQURPHARMA", "--as-of", "2026-12-15", "--proposed-targets", "260.0"]) == 0
    out_sq = _json.loads(capsys.readouterr().out)
    assert out_sq["historical_forensic_available"] is True
    assert out_sq["historical_forensic_leak_blocked"] is False
    assert out_sq["regulatory_context"]["statutory_margin_ceiling"] == pytest.approx(1032.0, abs=0.1)

    # 2. MAJOR-R6-2: Appending later discovery MUST NOT poison earlier critique, AND undated future FY MUST NOT leak!
    mem_pit = tmp_path / "mem_pit"
    st_pit = MemoryStore(mem_pit)
    dates_pit = _valid_dse_dates(350, start=date(2025, 10, 1))
    st_pit.merge_ohlcv_1d("EIL", [OHLCVBar(d, 40.0, 41.0, 39.0, 40.0, 500_000.0) for d in dates_pit])
    assert main([
        "--memory-dir", str(mem_pit), "enrich", "EIL",
        "--sector", "Insurance", "--sub-sector", "General Insurance", "--market-category", "B",
        "--period", "2026-Q3", "--ttm-eps", "1.24", "--verdict", "WEAK_MOMENTUM_ONLY",
        "--source", "LankaBD EIL 2026 Q3 PDF (28 Oct 2026)",
    ]) == 0
    assert main([
        "--memory-dir", str(mem_pit), "enrich", "EIL",
        "--category", "catalyst", "--finding", "Zero block trades", "--source", "LankaBD Block Market (17 Dec 2026)",
    ]) == 0
    capsys.readouterr()
    assert main(["--memory-dir", str(mem_pit), "critique", "EIL", "--as-of", "2026-11-15"]) == 0
    out_nov = _json.loads(capsys.readouterr().out)
    assert out_nov["historical_forensic_available"] is True  # ZERO poisoning!

    assert main([
        "--memory-dir", str(mem_pit), "enrich", "EIL",
        "--category", "governance", "--finding", "Dec shareholding", "--source", "DSE Monthly Shareholding (05 Jan 2027)",
    ]) == 0
    assert main([
        "--memory-dir", str(mem_pit), "enrich", "EIL",
        "--period", "2026-FY", "--audited-eps", "1.40", "--ttm-eps", "1.40", "--verdict", "QUALITY_HOLD",
        "--source", "LankaBD EIL FY2026 Audited Annual Report PDF",
    ]) == 0
    capsys.readouterr()
    assert main(["--memory-dir", str(mem_pit), "critique", "EIL", "--as-of", "2027-01-10"]) == 0
    out_jan = _json.loads(capsys.readouterr().out)
    assert out_jan["historical_forensic_available"] is False  # ZERO future leakage!
    assert out_jan["historical_forensic_leak_blocked"] is True

    # 3. MINOR-R6-1: Same-day 1,500-bar split restatement on 1,540-bar cache SUCCEEDS; 0-overlap 6-year hole is REFUSED!
    dates_3500 = _valid_dse_dates(3500, start=date(2011, 1, 1))
    s_same = MemoryStore(tmp_path / "s_same")
    s_same.merge_ohlcv_1d("BRACBANK", [OHLCVBar(d, 40.0, 41.0, 39.0, 40.0, 100_000.0) for d in dates_3500[:1540]])
    _, d_same = s_same.merge_ohlcv_1d("BRACBANK", [OHLCVBar(d, 20.0, 21.0, 19.0, 20.0, 200_000.0) for d in dates_3500[40:1540]])
    assert any(d.code == "OHLCV_SPLIT_RESTATEMENT_REPLACED" for d in d_same)

    s_hole = MemoryStore(tmp_path / "s_hole")
    s_hole.merge_ohlcv_1d("GAP", [OHLCVBar(d, 40.0, 41.0, 39.0, 40.0, 100_000.0) for d in dates_3500[1500:3000]])
    hole_bars = [OHLCVBar(d, 20.0, 21.0, 19.0, 20.0, 200_000.0) for d in dates_3500[:1499]] + [OHLCVBar(dates_3500[3000], 20.0, 21.0, 19.0, 20.0, 200_000.0)]
    _, d_hole = s_hole.merge_ohlcv_1d("GAP", hole_bars)
    assert any(d.code == "OHLCV_DISJOINT_NEEDS_FULL_REFRESH" for d in d_hole)

    # 4. MINOR-R6-2: Two-sided claimed_52w_high_disputed (downside truncation) & --as-of Life Insurer classification without --sub-sector
    mem_life = tmp_path / "mem_life"
    st_life = MemoryStore(mem_life)
    life_bars = [OHLCVBar(d, 100.0, 250.0 if i == 100 else 105.0, 95.0, 100.0, 200_000.0) for i, d in enumerate(dates_sq[:280])]
    st_life.merge_ohlcv_1d("DELTALIFE", life_bars)
    assert main([
        "--memory-dir", str(mem_life), "enrich", "DELTALIFE",
        "--company-name", "Delta Life Insurance Co. Ltd.", "--sector", "Insurance", "--market-category", "A",
        "--period", "2026-Q2", "--published-date", "2026-07-30", "--headline-nav", "30.0",
        "--audited-eps", "0.50", "--ttm-eps", "0.50", "--verdict", "QUALITY_HOLD", "--source", "Q2 PDF",
    ]) == 0
    capsys.readouterr()
    assert main([
        "--memory-dir", str(mem_life), "critique", "DELTALIFE",
        "--as-of", dates_sq[279], "--claim-52w-high", "215.0", "--proposed-targets", "85.0",
    ]) == 0
    out_life = _json.loads(capsys.readouterr().out)
    assert out_life["myopia_gate_2"]["claimed_52w_high_disputed"] is True
    assert out_life["regulatory_context"]["sub_sector"] == "Life Insurance"
    assert out_life["regulatory_context"]["statutory_margin_ceiling"] == pytest.approx(90.0, abs=0.1)
    assert out_life["proposed_targets_audit"][0]["above_conservative_40x_audited"] is None


def test_v8_pit_unverified_transition_periodless_metadata_multidate_source_and_fy_end_month(tmp_path: Path, capsys) -> None:
    """MAJOR-R7-1 & MINOR-R7-1: UNVERIFIED->Q3 transition, period-less metadata isolation, multi-date/comparative source parsing, & --fiscal-year-end-month."""
    import json as _json
    from dse_ai_trading.cli import main

    dates = _valid_dse_dates(600, start=date(2025, 1, 1))

    def _run_cli(argv: list[str]) -> dict:
        assert main(argv) == 0
        return _json.loads(capsys.readouterr().out)

    # 1. UNVERIFIED stub with date in source -> verified 2026-Q3 MUST NOT retain stub date or leak into 2026-03-15
    m1 = tmp_path / "m1"
    MemoryStore(m1).merge_ohlcv_1d("TESTA", [OHLCVBar(d, 40.0, 41.0, 39.0, 40.0, 500_000.0) for d in dates])
    _run_cli(["--memory-dir", str(m1), "enrich", "TESTA", "--market-category", "A", "--sector", "Insurance", "--source", "DSE Profile (2026-01-10)"])
    _run_cli(["--memory-dir", str(m1), "enrich", "TESTA", "--period", "2026-Q3", "--ttm-eps", "1.24", "--verdict", "QUALITY_HOLD", "--source", "LankaBD Q3 PDF (28 Oct 2026)"])
    r1 = _run_cli(["--memory-dir", str(m1), "critique", "TESTA", "--as-of", "2026-03-15"])
    assert r1["historical_forensic_available"] is False
    # Same-period re-enrichment correcting publication date refreshes filing_published_date cleanly
    _run_cli(["--memory-dir", str(m1), "enrich", "TESTA", "--period", "2026-Q3", "--ttm-eps", "1.25", "--source", "Official PDF (02 Nov 2026)"])
    updated = MemoryStore(m1).load_forensic("TESTA")
    assert updated is not None
    assert updated.filing_published_date == "2026-11-02"

    # 2. Undated 2026-FY + period-less --credit-rating (05 Jan 2027) MUST NOT leak into 2027-01-10
    m2 = tmp_path / "m2"
    MemoryStore(m2).merge_ohlcv_1d("TESTB", [OHLCVBar(d, 40.0, 41.0, 39.0, 40.0, 500_000.0) for d in dates])
    _run_cli(["--memory-dir", str(m2), "enrich", "TESTB", "--sector", "Insurance", "--market-category", "A", "--period", "2026-FY", "--audited-eps", "1.40", "--ttm-eps", "1.40", "--verdict", "QUALITY_HOLD", "--source", "LankaBD FY2026 Audited Report PDF"])
    _run_cli(["--memory-dir", str(m2), "enrich", "TESTB", "--credit-rating", "AA+", "--source", "CRAB Surveillance (05 Jan 2027)"])
    r2 = _run_cli(["--memory-dir", str(m2), "critique", "TESTB", "--as-of", "2027-01-10"])
    assert r2["historical_forensic_available"] is False

    # 3. Multi-date & comparative filing sources MUST grab publication date (28 Oct 2026) and ignore ended/comparative dates!
    m3 = tmp_path / "m3"
    MemoryStore(m3).merge_ohlcv_1d("TESTC", [OHLCVBar(d, 40.0, 41.0, 39.0, 40.0, 500_000.0) for d in dates])
    _run_cli(["--memory-dir", str(m3), "enrich", "TESTC", "--sector", "Insurance", "--market-category", "B", "--period", "2026-Q3", "--ttm-eps", "1.24", "--verdict", "WEAK_MOMENTUM_ONLY", "--source", "EIL Q3 Statements ended 30 Sep 2026 (published 28 Oct 2026)"])
    r3_early = _run_cli(["--memory-dir", str(m3), "critique", "TESTC", "--as-of", "2026-10-05"])
    r3_after = _run_cli(["--memory-dir", str(m3), "critique", "TESTC", "--as-of", "2026-11-01"])
    assert r3_early["historical_forensic_available"] is False
    assert r3_after["historical_forensic_available"] is True

    m3b = tmp_path / "m3b"
    MemoryStore(m3b).merge_ohlcv_1d("TESTD", [OHLCVBar(d, 40.0, 41.0, 39.0, 40.0, 500_000.0) for d in dates])
    _run_cli(["--memory-dir", str(m3b), "enrich", "TESTD", "--sector", "Insurance", "--market-category", "A", "--period", "2026-FY", "--audited-eps", "1.40", "--verdict", "QUALITY_HOLD", "--source", "FY2026 Audited PDF (restating 2025-12-31 comparatives)"])
    r3b = _run_cli(["--memory-dir", str(m3b), "critique", "TESTD", "--as-of", "2026-01-15"])
    assert r3b["historical_forensic_available"] is False

    # 4. MINOR-R7-1: --fiscal-year-end-month 6 wired in CLI for undated June-30 2027-Q1 (ends 2026-09-30 -> est pub 2026-11-14)
    m4 = tmp_path / "m4"
    MemoryStore(m4).merge_ohlcv_1d("SQURPHARMA", [OHLCVBar(d, 210.0, 215.0, 208.0, 212.0, 500_000.0) for d in dates])
    _run_cli(["--memory-dir", str(m4), "enrich", "SQURPHARMA", "--sector", "Pharmaceuticals & Chemicals", "--market-category", "A", "--period", "2027-Q1", "--fiscal-year-end-month", "6", "--ttm-eps", "25.80", "--verdict", "CLEAN_COMPOUNDER", "--source", "LankaBD SQURPHARMA Q1 PDF"])
    r4 = _run_cli(["--memory-dir", str(m4), "critique", "SQURPHARMA", "--as-of", "2026-12-15"])
    assert r4["historical_forensic_available"] is True
    with pytest.raises(ValueError, match="fiscal_year_end_month"):
        MemoryStore(m4).upsert_forensic_fields("SQURPHARMA", fiscal_year_end_month=13)
