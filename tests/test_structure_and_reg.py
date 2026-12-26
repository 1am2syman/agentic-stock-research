"""Tests for multi-year overhead supply, DSE regulatory cliffs (BSEC 40x P/E, Bank 10% NPL), and peer/intraday logic."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from dse_ai_trading.contracts import MarketCategory, OHLCVBar, ShareholdingPoint, SnapshotQuote, format_ordinal
from dse_ai_trading.core.intraday import analyze_intraday_tape
from dse_ai_trading.core.peers import audit_shareholding_trajectory, classify_sub_sector, compute_peer_benchmark
from dse_ai_trading.core.regulatory import compute_regulatory_profile
from dse_ai_trading.core.structure import compute_structure

BST = timezone(timedelta(hours=6))


def test_bsec_pe40_margin_cliff_and_category_b_rules() -> None:
    # BSEC Aug 2026 Margin Rules: statutory cap is Trailing 4Q (TTM) P/E <= 40x; audited FY 40x is conservative warning
    reg = compute_regulatory_profile(
        close=41.50,
        raw_category="B",
        audited_eps=1.18,
        ttm_eps=1.24,
        sector="Insurance",
    )
    assert reg.category == MarketCategory.B
    assert reg.margin_eligible_by_category is True
    assert reg.pe40_audited_ceiling == pytest.approx(47.20, abs=0.01)
    assert reg.pe40_ttm_ceiling == pytest.approx(49.60, abs=0.01)
    assert reg.statutory_margin_ceiling == pytest.approx(49.60, abs=0.01)
    assert reg.margin_disqualified_now is False
    assert any(d.code == "APPROACHING_PE40_MARGIN_CLIFF" for d in reg.diagnostics)

    # Between 47.20 (audited 40x) and 49.60 (statutory TTM 40x): conservative warning ONLY, not statutory disqualification
    reg_between = compute_regulatory_profile(close=48.00, raw_category="B", audited_eps=1.18, ttm_eps=1.24)
    assert reg_between.margin_disqualified_now is False
    assert any(d.code == "AUDITED_PE40_CONSERVATIVE_CEILING_EXCEEDED" for d in reg_between.diagnostics)

    # Unrounded TTM P/E = 49.605 / 1.24 = 40.004x > 40.0 -> MUST breach statutory margin rule (N01)
    reg_breached = compute_regulatory_profile(close=49.605, raw_category="B", audited_eps=1.18, ttm_eps=1.24)
    assert reg_breached.margin_disqualified_now is True
    assert any(d.code == "PE40_TTM_MARGIN_CUTOFF_BREACHED" for d in reg_breached.diagnostics)

    # Life Insurer statutory rule: P/B <= 3.0x & positive NAV (B05)
    reg_life = compute_regulatory_profile(
        close=65.0, raw_category="A", audited_eps=2.0, ttm_eps=2.0, sub_sector="Life Insurance", headline_nav=20.0
    )
    assert reg_life.margin_disqualified_now is True
    assert reg_life.life_insurer_pb3_ceiling == pytest.approx(60.0, abs=0.01)
    assert any(d.code == "LIFE_INSURER_PB3_MARGIN_CUTOFF_BREACHED" for d in reg_life.diagnostics)


def test_bank_10pct_npl_dividend_ban_cliff() -> None:
    reg_unverified = compute_regulatory_profile(close=25.0, raw_category="A", audited_eps=2.5, ttm_eps=2.6, sector="Bank")
    assert any(d.code == "BANK_NPL_UNVERIFIED" for d in reg_unverified.diagnostics)

    # NaN NPL must NEVER pass as CLEAN (B07) — tri-state UNVERIFIED (None) when no verified ban exists (M4-02)
    reg_nan = compute_regulatory_profile(
        close=25.0, raw_category="A", audited_eps=2.5, ttm_eps=2.6, sector="Bank", bank_npl_pct=float("nan")
    )
    assert any(d.code == "BANK_NPL_UNVERIFIED" for d in reg_nan.diagnostics)
    assert reg_nan.bank_dividend_eligible is None

    # BB DOS-01 (Mar 2025): "must not exceed 10%" -> 10.00% is CAUTION (not breached), 10.01% is BREACHED (B06)
    reg_exact_10 = compute_regulatory_profile(
        close=25.0, raw_category="A", audited_eps=2.5, ttm_eps=2.6, sector="Bank", bank_npl_pct=10.0
    )
    assert not any(d.code == "BANK_NPL_CLIFF_BREACHED" for d in reg_exact_10.diagnostics)
    assert any(d.code == "BANK_NPL_NEAR_CLIFF" for d in reg_exact_10.diagnostics)

    reg_breached = compute_regulatory_profile(
        close=25.0, raw_category="A", audited_eps=2.5, ttm_eps=2.6, sector="Bank", bank_npl_pct=10.01
    )
    assert any(d.code == "BANK_NPL_CLIFF_BREACHED" for d in reg_breached.diagnostics)
    assert reg_breached.bank_dividend_eligible is False

    # BB SPCD-06 (May 2026) paid-up capital < 2,000 Cr & provisioning shortfall / CRAR checks (B06)
    reg_spcd = compute_regulatory_profile(
        close=25.0, raw_category="A", audited_eps=2.5, ttm_eps=2.6, sub_sector="Conventional Banks",
        bank_npl_pct=3.5, bank_provision_shortfall=True, bank_crar_adequate=False, bank_paid_up_capital_cr=1500.0,
    )
    codes = {d.code for d in reg_spcd.diagnostics}
    assert {"BANK_PROVISION_DIVIDEND_BAN", "BANK_CAPITAL_ADEQUACY_DEFICIT", "BANK_FY2026_PAIDUP_CASH_DIV_BAN"} <= codes
    assert reg_spcd.bank_dividend_eligible is False

    # ICB (Investment Banks/Brokers) must NEVER receive commercial bank NPL warning (MAJOR-R2-5)
    reg_icb = compute_regulatory_profile(
        close=55.0, raw_category="B", audited_eps=1.0, ttm_eps=1.0, sector="Finance",
        industry="Investment Banks/Brokers", sub_sector="Financial Institutions (NBFI)",
    )
    assert not any(d.code == "BANK_NPL_UNVERIFIED" for d in reg_icb.diagnostics)


def test_broken_floor_resistance_and_overhead_supply_in_float_multiples() -> None:
    # Simulate 2024-25 8-month shelf holding 43..55, then crashing to 28, then rallying to 41
    bars: list[OHLCVBar] = []
    cur = date(2024, 1, 2)
    closes = [48.0] * 170 + [30.0] * 140 + [32.0, 35.0, 37.0, 39.0, 41.0]
    for c in closes:
        while cur.weekday() in (4, 5):
            cur += timedelta(days=1)
        bars.append(OHLCVBar(date=cur.isoformat(), open=c, high=c * 1.03, low=c * 0.92, close=c, volume=600_000.0))
        cur += timedelta(days=1)

    st = compute_structure(bars, total_shares=65_000_000, sponsor_pct=60.0)
    assert st.broken_floor_resistance is not None
    assert 42.0 <= st.broken_floor_resistance[0] <= 46.0
    assert len(st.overhead_supply_zones) >= 1
    assert st.overhead_supply_zones[0].float_multiple is not None


def test_sub_sector_split_general_vs_life_insurance_and_shareholding_exodus() -> None:
    eil = SnapshotQuote(ticker="EIL", name="Express Insurance Ltd.", close=40.0, open=42.1, high=42.7, low=39.7, change_pct=-5.21, volume=1_900_000, industry="Multi-Line Insurance", pe_ttm=33.4, pb_ratio=2.08, dividend_yield_pct=1.18)
    peers = [eil] + [
        SnapshotQuote(ticker=f"INS{i}", name=f"General Peer {i} Insurance", close=50.0, open=49.0, high=51.0, low=48.8, change_pct=2.5, volume=500_000, industry="Multi-Line Insurance", pe_ttm=25.0, pb_ratio=2.2, dividend_yield_pct=2.3)
        for i in range(12)
    ] + [
        SnapshotQuote(ticker="FAREASTLIF", name="Fareast Islami Life Insurance", close=30.0, open=30.5, high=30.6, low=29.8, change_pct=-2.0, volume=100_000, industry="Life/Health Insurance")
    ]
    assert classify_sub_sector(peers[-1]) == "Life Insurance"
    bench = compute_peer_benchmark(eil, peers, meta_by_ticker={"EIL": {"category": "B", "inst_pct": 3.15}, **{f"INS{i}": {"category": "A", "inst_pct": 15.0} for i in range(12)}})
    assert bench.sub_sector == "General Insurance"
    assert bench.peer_count == 13  # Life insurer excluded
    assert bench.ticker_today_percentile == 0.0
    assert any(d.code == "BEARISH_SECTOR_DIVERGENCE" for d in bench.diagnostics)
    assert any(d.code == "LOW_INSTITUTIONAL_SPONSORSHIP" for d in bench.diagnostics)

    # Myopia Gate #3 on 2-month vs 18-month shareholding
    short_sh = [
        ShareholdingPoint("2026-10-31", 60.0, 0.0, 3.17, 0.0, 36.83),
        ShareholdingPoint("2026-11-30", 60.0, 0.0, 3.15, 0.0, 36.85),
    ]
    _, diags_short = audit_shareholding_trajectory(short_sh)
    assert any(d.code == "MYOPIA_SHORT_SHAREHOLDING_WINDOW" for d in diags_short)

    long_sh = [
        ShareholdingPoint(f"2025-{m:02d}-28", 60.0, 0.0, 14.34 - (m - 1) * 0.9, 0.0, 25.66 + (m - 1) * 0.9)
        for m in range(1, 13)
    ]
    summary, diags_long = audit_shareholding_trajectory(long_sh)
    assert summary["trend"] == "INSTITUTIONAL_EXODUS"
    assert any(d.code == "INSTITUTIONAL_EXODUS_DETECTED" for d in diags_long)


def test_intraday_vwap_and_lower_highs_detection() -> None:
    q = SnapshotQuote(ticker="EIL", name="Express Insurance", close=41.0, open=42.1, high=42.7, low=40.9, change_pct=-2.84, volume=1_500_000)
    intra = [
        OHLCVBar("2026-12-17T10:15:00+06:00", 42.1, 42.7, 42.0, 42.5, 400_000),
        OHLCVBar("2026-12-17T10:45:00+06:00", 42.5, 42.5, 41.6, 41.7, 350_000),
        OHLCVBar("2026-12-17T12:15:00+06:00", 41.7, 42.3, 41.4, 42.0, 350_000),
        OHLCVBar("2026-12-17T13:30:00+06:00", 42.0, 42.0, 40.9, 41.0, 400_000),
    ]
    res = analyze_intraday_tape(q, intra, now_bst=datetime(2026, 12, 17, 13, 45, tzinfo=BST))
    assert res.time_phase == "PRECLOSE_1340"
    assert res.swing_pattern == "LOWER_HIGHS_AND_LOWER_LOWS"
    assert res.price_vs_vwap < 0


def test_regulatory_tradingview_bank_industry_and_unknown_category_still_checks_pe40() -> None:
    # TradingView reports banks as sector='Finance', industry='Major Banks'
    reg_tv_bank = compute_regulatory_profile(
        close=65.0,
        raw_category="A",
        audited_eps=9.0,
        ttm_eps=10.0,
        sector="Finance",
        industry="Major Banks",
    )
    assert any(d.code == "BANK_NPL_UNVERIFIED" for d in reg_tv_bank.diagnostics)

    # UNKNOWN category must emit MARKET_CATEGORY_UNVERIFIED, NOT force margin_disqualified_now=True,
    # and MUST still compute & flag the BSEC 40x P/E cliff!
    reg_unknown = compute_regulatory_profile(
        close=45.0,
        raw_category=None,
        audited_eps=1.18,
        ttm_eps=1.24,
        sector="Insurance",
    )
    assert reg_unknown.category == MarketCategory.UNKNOWN
    assert reg_unknown.margin_disqualified_now is False
    assert any(d.code == "MARKET_CATEGORY_UNVERIFIED" for d in reg_unknown.diagnostics)
    assert any(d.code == "APPROACHING_PE40_MARGIN_CLIFF" for d in reg_unknown.diagnostics)


def test_sub_sector_classification_islamic_bank_nbfi_mutual_fund_and_ordinals() -> None:
    assert classify_sub_sector(SnapshotQuote("STANDBANK", "Standard Bank PLC", 8.0, 8.0, 8.1, 7.9, 0.0, 1000, industry="Major Banks", sector="Finance")) == "Islamic Banks"
    assert classify_sub_sector(SnapshotQuote("UNIONCAP", "Union Capital Ltd.", 8.0, 8.0, 8.1, 7.9, 0.0, 1000, industry="Major Banks", sector="Finance")) == "Financial Institutions (NBFI)"
    assert classify_sub_sector(SnapshotQuote("ICB", "Investment Corporation of Bangladesh", 55.0, 55.0, 56.0, 54.0, 0.0, 1000, industry="Investment Banks/Brokers", sector="Finance")) == "Financial Institutions (NBFI)"
    assert classify_sub_sector(SnapshotQuote("MIDASFIN", "MIDAS Financing PLC", 10.0, 10.0, 10.2, 9.9, 0.0, 1000, industry="Finance/Rental/Leasing", sector="Finance")) == "Financial Institutions (NBFI)"
    assert classify_sub_sector(SnapshotQuote("EBL1STMF", "EBL First Mutual Fund", 5.0, 5.0, 5.1, 4.9, 0.0, 1000, industry="Investment Trusts/Mutual Funds", sector="Finance")) == "Mutual Funds"
    # Cohesive non-financial DSE sector grouping (PADMAOIL & JAMUNAOIL together in Fuel & Power)
    assert classify_sub_sector(SnapshotQuote("PADMAOIL", "Padma Oil Co.", 200.0, 200.0, 201.0, 199.0, 0.0, 1000, industry="Wholesale Distributors")) == "Fuel & Power"
    assert classify_sub_sector(SnapshotQuote("JAMUNAOIL", "Jamuna Oil Co.", 180.0, 180.0, 181.0, 179.0, 0.0, 1000, industry="Oil Refining/Marketing")) == "Fuel & Power"

    # Single-sample institutional ownership must NOT fire false 0th percentile LOW_INSTITUTIONAL_SPONSORSHIP (MAJOR-R2-4)
    solo_q = SnapshotQuote("SOLO", "Solo Co", 50.0, 50.0, 51.0, 49.0, -1.0, 1000, industry="Pharmaceuticals")
    bench_solo = compute_peer_benchmark(solo_q, [solo_q], meta_by_ticker={"SOLO": {"inst_pct": 45.0}})
    assert bench_solo.inst_own_percentile is None
    assert not any(d.code == "LOW_INSTITUTIONAL_SPONSORSHIP" for d in bench_solo.diagnostics)

    assert [format_ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 23)] == [
        "1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "23rd"
    ]


def test_shareholding_calendar_span_true_12m_and_peak_sponsor_exit() -> None:
    # 13 monthly snapshots from Nov 2025 to Nov 2026: sponsor peaks at 60% mid-year then dumps to 54%
    pts = [
        ShareholdingPoint("2025-11-30", 55.0, 0.0, 10.0, 0.0, 35.0),
        ShareholdingPoint("2025-12-31", 56.0, 0.0, 9.5, 0.0, 34.5),
        ShareholdingPoint("2026-01-31", 57.0, 0.0, 9.0, 0.0, 34.0),
        ShareholdingPoint("2026-02-28", 58.0, 0.0, 8.5, 0.0, 33.5),
        ShareholdingPoint("2026-03-31", 59.0, 0.0, 8.0, 0.0, 33.0),
        ShareholdingPoint("2026-04-30", 60.0, 0.0, 7.5, 0.0, 32.5),  # sponsor peak
        ShareholdingPoint("2026-05-31", 59.0, 0.0, 7.0, 0.0, 34.0),
        ShareholdingPoint("2026-06-30", 58.0, 0.0, 6.5, 0.0, 35.5),
        ShareholdingPoint("2026-07-31", 57.0, 0.0, 6.0, 0.0, 37.0),
        ShareholdingPoint("2026-08-31", 56.0, 0.0, 5.5, 0.0, 38.5),
        ShareholdingPoint("2026-09-30", 55.5, 0.0, 5.0, 0.0, 39.5),
        ShareholdingPoint("2026-10-31", 54.5, 0.0, 4.5, 0.0, 41.0),
        ShareholdingPoint("2026-11-30", 54.0, 0.0, 4.0, 0.0, 42.0),
    ]
    summary, diags = audit_shareholding_trajectory(pts)
    assert summary["delta_12m_pp"] == pytest.approx(-6.0, abs=0.01)  # 4.0 - 10.0 (exact 12m ago)
    assert summary["sponsor_delta_from_peak_pp"] == pytest.approx(-6.0, abs=0.01)  # 54.0 - 60.0
    assert any(d.code == "SPONSOR_SELLING_DETECTED" for d in diags)
    assert not any(d.code == "MYOPIA_SHORT_SHAREHOLDING_WINDOW" for d in diags)


def test_intraday_flat_vol_and_offhours_last_session_preservation() -> None:
    q = SnapshotQuote(ticker="EIL", name="Express Insurance", close=40.8, open=42.1, high=42.7, low=39.7, change_pct=-3.32, volume=2_051_000)
    intra = [
        OHLCVBar("2026-12-17T10:15:00+06:00", 42.1, 42.7, 42.0, 42.5, 400_000),  # up
        OHLCVBar("2026-12-17T10:30:00+06:00", 42.5, 42.5, 42.5, 42.5, 300_000),  # flat
        OHLCVBar("2026-12-17T13:30:00+06:00", 42.5, 42.5, 40.5, 40.8, 500_000),  # down
    ]
    # Run on Friday 11:00 (off-hours) AND Sunday 09:30 (pre-market of prior close) -> BOTH must be CLOSE_1405 (MAJOR-R2-1)
    res_fri = analyze_intraday_tape(q, intra, now_bst=datetime(2026, 12, 18, 11, 0, tzinfo=BST))
    res_sun_pre = analyze_intraday_tape(q, intra, now_bst=datetime(2026, 12, 20, 9, 30, tzinfo=BST))
    assert res_fri.time_phase == "CLOSE_1405"
    assert res_sun_pre.time_phase == "CLOSE_1405"
    assert res_fri.flat_vol_lakh == pytest.approx(3.0, abs=0.01)
    assert res_fri.up_vol_lakh == pytest.approx(4.0, abs=0.01)
    assert res_fri.down_vol_lakh == pytest.approx(5.0, abs=0.01)
    assert res_fri.vwap > 0

    # Mismatched official turnover vs delayed TV volume producing impossible 46.33 VWAP must be rejected (M20)
    res_bad_vwap = analyze_intraday_tape(
        q, intra, now_bst=datetime(2026, 12, 17, 15, 0, tzinfo=BST), official_turnover_bdt=95_000_000.0
    )
    assert any(d.code == "INCONSISTENT_TURNOVER_VOLUME" for d in res_bad_vwap.diagnostics)
    assert 39.7 <= res_bad_vwap.vwap <= 42.7

    # Live trading hour (11:00 BST) with stale yesterday 5m bars MUST NOT report CLOSE_1405 (M19/M22)
    res_live_stale = analyze_intraday_tape(q, intra, now_bst=datetime(2026, 12, 20, 11, 0, tzinfo=BST))
    assert res_live_stale.time_phase == "OPEN_1015"
    assert any(d.code == "INTRADAY_TAPE_STALE_OR_MISSING" for d in res_live_stale.diagnostics)


def test_v4_regulatory_none_ttm_life_negative_nav_negative_npl_and_word_boundary_taxonomy() -> None:
    """B05, B06, M15, M16, M17: Zero NoneType crashes, negative NAV/NPL handling, word-boundary taxonomy, exact 12m shareholding."""
    # 1. Missing ttm_eps with audited P/E > 40 MUST NOT crash and MUST NOT fabricate statutory ceiling from audited EPS
    reg_no_ttm = compute_regulatory_profile(close=50.0, raw_category="A", audited_eps=1.0, ttm_eps=None, sector="Pharmaceuticals")
    assert reg_no_ttm.statutory_margin_ceiling is None
    assert any(d.code == "STATUTORY_TTM_EPS_UNVERIFIED" for d in reg_no_ttm.diagnostics)

    # 2. PRIMELIFE-like negative NAV Life Insurer MUST NOT crash and MUST disqualify margin
    reg_neg_life = compute_regulatory_profile(close=35.0, raw_category="A", audited_eps=None, ttm_eps=None, sub_sector="Life Insurance", headline_nav=-12.5)
    assert reg_neg_life.margin_disqualified_now is True
    assert reg_neg_life.life_insurer_pb3_ceiling is None
    assert any(d.code == "NEGATIVE_NAV_NO_MARGIN" for d in reg_neg_life.diagnostics)

    # 3. Negative bank NPL (-1.0) MUST be rejected as BANK_NPL_UNVERIFIED -> tri-state None (NOT False — M4-02!)
    reg_neg_npl = compute_regulatory_profile(close=25.0, raw_category="A", audited_eps=2.5, ttm_eps=2.6, sub_sector="Conventional Banks", bank_npl_pct=-1.0)
    assert any(d.code == "BANK_NPL_UNVERIFIED" for d in reg_neg_npl.diagnostics)
    assert reg_neg_npl.bank_dividend_eligible is None

    # 3b. Exact Decimal statutory boundaries: 18.80 / 0.47 == 40.00x and 2.10 / 0.70 == 3.00x MUST NOT be disqualified (M4-01)
    reg_exact_pe = compute_regulatory_profile(close=18.80, raw_category="A", audited_eps=0.47, ttm_eps=0.47, sector="Pharmaceuticals")
    assert reg_exact_pe.margin_disqualified_now is False
    reg_exact_pb = compute_regulatory_profile(close=2.10, raw_category="A", audited_eps=None, ttm_eps=None, sub_sector="Life Insurance", headline_nav=0.70)
    assert reg_exact_pb.margin_disqualified_now is False

    # 3c. Sub-sector metadata aliases MUST NEVER bypass Bank or Non-Life/Life Insurance rules (B4-05)
    reg_bank_alias = compute_regulatory_profile(close=25.0, raw_category="A", audited_eps=2.5, ttm_eps=2.6, sector="Bank", sub_sector="Commercial Banks", bank_npl_pct=3.0, bank_paid_up_capital_cr=1000.0)
    assert reg_bank_alias.bank_dividend_eligible is False
    reg_nonlife = compute_regulatory_profile(close=40.80, raw_category="A", audited_eps=0.50, ttm_eps=0.50, sub_sector="Non-Life Insurance", headline_nav=30.0)
    assert reg_nonlife.margin_disqualified_now is True  # 81.6x TTM P/E MUST disqualify Non-Life Insurer!
    reg_life_sec_only = compute_regulatory_profile(close=35.0, raw_category="A", audited_eps=None, ttm_eps=None, sector="Life Insurance", headline_nav=-10.0)
    assert reg_life_sec_only.margin_disqualified_now is True
    reg_life_no_nav = compute_regulatory_profile(close=30.0, raw_category="A", audited_eps=None, ttm_eps=None, sub_sector="Life Insurance", headline_nav=None, pb_ratio=2.0)
    assert any(d.code == "STATUTORY_LIFE_NAV_UNVERIFIED" for d in reg_life_no_nav.diagnostics)

    # 4. Word-boundary & EcoSoft abbreviated segment taxonomy fixes (MAJOR-R4-2 / M4-11)
    assert classify_sub_sector(SnapshotQuote("BANGAS", "Bangas Ltd.", 100, 100, 101, 99, 0, 1000, industry="Food: Specialty/Candy")) == "Food & Allied"
    assert classify_sub_sector(SnapshotQuote("KAY&QUE", "Kay & Que (Bangladesh) Ltd.", 200, 200, 201, 199, 0, 1000, industry="Industrial Machinery")) == "Engineering & Steel"
    assert classify_sub_sector(SnapshotQuote("BBSCABLES", "BBS Cables PLC", 20, 20, 20.5, 19.5, 0, 1000, industry="Electrical Products")) == "Engineering & Steel"
    assert classify_sub_sector(SnapshotQuote("ECABLES", "Eastern Cables Ltd.", 120, 120, 121, 119, 0, 1000, industry="Electrical Products")) == "Engineering & Steel"
    assert classify_sub_sector(SnapshotQuote("ESQUIRENIT", "Esquire Knit Composite PLC", 20, 20, 20.5, 19.5, 0, 1000, industry="Apparel/Footwear")) == "Textiles, Apparel & Tannery"
    assert classify_sub_sector(SnapshotQuote("ARAMITCEM", "Aramit Cement Ltd.", 15, 15, 15.5, 14.5, 0, 1000, industry="Construction Materials")) == "Cement & Ceramics"
    assert classify_sub_sector(SnapshotQuote("SAPORTL", "Summit Alliance Port Ltd.", 25, 25, 25.5, 24.5, 0, 1000, industry="Marine Shipping")) == "Services, Paper & Real Estate"
    assert classify_sub_sector(SnapshotQuote("MARICO", "Marico Bangladesh", 2500, 2500, 2510, 2490, 0, 1000, industry="Household/Personal Care"), "Pharm & Chem") == "Pharmaceuticals & Chemicals"
    assert classify_sub_sector(SnapshotQuote("SAMORITA", "Samorita Hospital", 60, 60, 61, 59, 0, 1000, industry="Hospital/Nursing Management"), "Serv & Rl Est") == "Services, Paper & Real Estate"
    assert classify_sub_sector(SnapshotQuote("BESTHLDNG", "Best Holdings", 20, 20, 21, 19, 0, 1000, industry="Engineering"), "Travel & Lsr") == "Services, Paper & Real Estate"
    assert classify_sub_sector(SnapshotQuote("IFADAUTOS", "IFAD Autos PLC", 20, 20, 21, 19, 0, 1000, industry="Specialty Stores")) == "Engineering & Steel"

    # 5. SECTOR_ROLLOVER must NOT fire when green > red EVEN when target ticker itself is down (negative control — M15)
    q0 = SnapshotQuote("P0", "Peer 0", 50, 50, 51, 49, -1.5, 1000, industry="Multi-Line Insurance")
    mix = (
        [SnapshotQuote(f"G{i}", f"G {i} Insurance", 50, 50, 51, 49, 1.0, 1000, industry="Multi-Line Insurance") for i in range(5)]
        + [SnapshotQuote(f"R{i}", f"R {i} Insurance", 50, 50, 51, 49, -1.0, 1000, industry="Multi-Line Insurance") for i in range(3)]
        + [SnapshotQuote(f"F{i}", f"F {i} Insurance", 50, 50, 50, 50, 0.0, 1000, industry="Multi-Line Insurance") for i in range(11)]
    )
    bench_mix = compute_peer_benchmark(q0, [q0] + mix)
    assert bench_mix.peers_green == 5 and bench_mix.peers_red == 4
    assert not any(d.code == "SECTOR_ROLLOVER" for d in bench_mix.diagnostics)

    # 6. Exact 12m shareholding lookback: 2m, 11m, and 13m MUST ALL return delta_12m_pp = None (M4-12!)
    for earlier in ("2026-10-31", "2025-12-31", "2025-10-31"):
        sh_x, _ = audit_shareholding_trajectory([
            ShareholdingPoint(earlier, 60.0, 0.0, 3.20, 0.0, 36.80),
            ShareholdingPoint("2026-11-30", 60.0, 0.0, 6.20, 0.0, 33.80),
        ])
        assert sh_x["delta_12m_pp"] is None

    # 7. Intraday clock consistency at 14:20 (N4-01), stale same-day 5m bar rejection (M4-13), & invalid official volume rejection (M4-14)
    from dse_ai_trading.core.intraday import dse_time_phase
    from dse_ai_trading.storage.memory import is_dse_market_open
    t_close = datetime(2026, 12, 17, 14, 20, 41, tzinfo=BST)
    assert is_dse_market_open(t_close) is False
    assert dse_time_phase(t_close) == "CLOSE_1405"

    q_live = SnapshotQuote("EIL", "Express Insurance", 40.20, 40.50, 40.70, 40.10, -1.0, 100_000)
    stale_bar = [OHLCVBar("2026-12-17T10:00:00+06:00", 40.0, 40.0, 40.0, 40.0, 50_000)]
    res_stale_same = analyze_intraday_tape(q_live, stale_bar, now_bst=datetime(2026, 12, 17, 13, 20, tzinfo=BST))
    assert any(d.code == "INTRADAY_TAPE_STALE_OR_MISSING" for d in res_stale_same.diagnostics)
    assert res_stale_same.vwap_source == "HLC/3_fallback"

    res_bad_pair = analyze_intraday_tape(q_live, [], now_bst=datetime(2026, 12, 17, 11, 30, tzinfo=BST), official_turnover_bdt=100.0, official_volume=9_000_000.0)
    assert any(d.code == "INCONSISTENT_TURNOVER_VOLUME" for d in res_bad_pair.diagnostics)
    assert res_bad_pair.volume_lakh == pytest.approx(1.0, abs=0.05)  # Must NOT adopt invalid 90L official volume!
