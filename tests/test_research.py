"""Integration boundaries for discovery, evidence, holdings and monitoring."""

from dataclasses import asdict, replace
from datetime import date, datetime, timedelta
import json
from unittest.mock import Mock

import pandas as pd
import pytest

from dse_ai_trading.adapters import tradingview
from dse_ai_trading.contracts import ForensicLedger, OHLCVBar, PositionState, SourceInfo
from dse_ai_trading.core.indicators import compute_indicators, market_features
from dse_ai_trading.core.regulatory import compute_regulatory_profile
from dse_ai_trading.research import collect, monitor, pipeline
from dse_ai_trading.research.audit import assess, dated_filing, revaluation_pct
from dse_ai_trading.research.cli import main
from dse_ai_trading.research.inputs import snapshot_date, load_daily, ownership_changes
from dse_ai_trading.research.portfolio import actual_weights, allocate, risk
from dse_ai_trading.research.rotation import weekly
from dse_ai_trading.storage.memory import BST, MemoryStore, normalize_ticker

DAY = date(2026, 11, 22)


def bars(n=300):
    return [
        OHLCVBar((DAY - timedelta(days=n - i - 1)).isoformat(), 100 + i, 102 + i, 99 + i, 101 + i, 1000)
        for i in range(n)
    ]


def test_snapshot_timezone_and_inputs(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "snapshot_full.json").write_text('{"as_of":"2026-11-21T22:00:00+00:00"}')
    assert snapshot_date(tmp_path).date() == DAY
    with pytest.raises(ValueError, match="Snapshot is dated"):
        snapshot_date(tmp_path, "2026-11-21")
    with pytest.raises(FileExistsError):
        pipeline.run(data, tmp_path, 8.5)
    with pytest.raises(ValueError):
        pipeline.run(data, tmp_path / "new", float("nan"))
    with pytest.raises(FileNotFoundError):
        pipeline.run(data, tmp_path / "new", 8.5)
    assert not (tmp_path / "new").exists()


@pytest.mark.parametrize("column", ["date", "datetime"])
def test_bar_cutoff_last_duplicate_and_symbol(tmp_path, column):
    folder = tmp_path / "data/history"
    folder.mkdir(parents=True)
    (folder / "AMCL(PRAN).csv").write_text(
        f"{column},open,high,low,close,volume\n2026-11-22,1,3,1,2,10\n2026-11-22,1,3,1,3,20\n2026-11-23,3,4,3,4,20\n"
    )
    df = load_daily(tmp_path, "amcl(pran)", pd.Timestamp(DAY))
    assert df is not None and df.close.tolist() == [3]
    assert normalize_ticker("kay&que") == "KAY&QUE"
    with pytest.raises(ValueError):
        load_daily(tmp_path, "../BAD", pd.Timestamp(DAY))


def test_ownership_requires_calendar_endpoint():
    def point(day, stake):
        return {
            "Date": day,
            "SharePercentageSponsorDirector": 30,
            "SharePercentageInstitute": stake,
            "SharePercentagePublic": 70 - stake,
        }

    change = ownership_changes(
        {
            "ShareHoldings": [
                point("2025-11-30", 10),
                point("2026-08-31", 11),
                point("2026-11-01", 12),
                point("2026-11-12", 14),
                point("2026-12-10", 50),
            ]
        },
        pd.Timestamp(DAY),
    )
    assert change[:2] == (3, 4) and pd.isna(change[2]) and change[3] == 4


def test_shared_feature_math_and_partial_week():
    series = bars()
    frame = market_features(pd.DataFrame([asdict(b) for b in series]))
    ind = compute_indicators(series)
    assert (frame.rsi14.iloc[-1], frame.atr14.iloc[-1], frame.adx14.iloc[-1]) == pytest.approx(
        (ind.rsi_14, ind.atr_14, ind.adx_14)
    )
    assert weekly(series, DAY)[-1][-1].date == "2026-11-19"
    frozen = market_features(
        pd.DataFrame(dict(open=[20] * 30, close=[20] * 30, high=[20] * 30, low=[20] * 30, volume=[0] * 30))
    )
    assert frozen.rsi14.iloc[-1] == 50 and frozen.atr14.iloc[-1] == 0


def bank(**changes):
    data = dict(
        close=20,
        raw_category="A",
        audited_eps=2,
        ttm_eps=2,
        sector="Bank",
        bank_npl_pct=4,
        bank_crar_adequate=True,
        bank_provision_shortfall=False,
        bank_provision_deferral=False,
        bank_paid_up_capital_cr=2200,
        as_of=DAY,
    )
    return compute_regulatory_profile(**{**data, **changes})


def filing():
    return ForensicLedger(
        "TEST",
        "Test Bank",
        "Bank",
        "Conventional Banks",
        "A",
        "2026-Q3",
        "2026-11-10",
        fundamental_verdict="QUALITY_HOLD",
        sources=("Interim report",),
        filing_published_date="2026-10-31",
        roe_annualized_pct=16,
        going_concern_qualified=False,
        operations_suspended=False,
    )


def test_rules_effective_dates():
    old = bank(as_of=date(2026, 8, 19))
    assert old.statutory_margin_ceiling is None and old.diagnostics[0].code == "RULES_UNVERIFIED"
    assert bank(as_of=date(2026, 8, 20)).statutory_margin_ceiling == 80
    assert bank(bank_paid_up_capital_cr=1999, dividend_year_end=date(2025, 12, 31)).bank_dividend_eligible
    assert (
        bank(bank_paid_up_capital_cr=1999, dividend_year_end=date(2026, 12, 31)).bank_dividend_eligible
        is False
    )


@pytest.mark.parametrize(
    "npl,expected", [(None, "UNVERIFIED"), (4, "VERIFIED"), (9, "CAUTION"), (10.01, "REJECTED")]
)
def test_audit_evidence_states(npl, expected):
    profile = bank(bank_npl_pct=npl)
    bundle = Mock(forensic=filing(), regulatory=profile, diagnostics=profile.diagnostics)
    assert assess({"sector": "Bank", "tcr20": 2}, bundle, 8.5).quality == expected
    assert revaluation_pct({"Remark": "Revaluation Tk. 30,000,000", "ReserveAndSurplusMN": 100}) == 30


def test_filings_do_not_leak_future_or_mutate_positions(tmp_path):
    store = MemoryStore(tmp_path)
    store.save_position(PositionState("TEST", 20, portfolio_weight_pct=20))
    store.save_forensic(filing())
    accepted = dated_filing(tmp_path, "TEST", DAY, 8.5)
    assert accepted and accepted.tbill_hurdle_pct == 8.5
    assert store.load_forensic("TEST") == filing() and actual_weights(store) == {"TEST": 20}
    for key, value in [
        ("updated_at", "2026-12-01"),
        ("filing_published_date", "2026-09-01"),
        ("filing_published_date", "2026-12-01"),
        ("filing_published_date", None),
    ]:
        store.save_forensic(replace(filing(), **{key: value}))
        assert dated_filing(tmp_path, "TEST", DAY, 8.5) is None


def test_bank_cap_cash_and_ineligible_candidates(tmp_path):
    candidates = [
        dict(ticker=f"B{i}", sector="Bank", score=90 - i, quality="VERIFIED", price=20, eligible=True)
        for i in range(6)
    ]
    candidates.extend(
        [
            {**candidates[0], "quality": "UNVERIFIED", "score": 100, "ticker": "UNK"},
            {**candidates[0], "eligible": False, "score": 99, "ticker": "WAIT"},
            candidates[0],
        ]
    )
    result = allocate(candidates)
    assert [r["ticker"] for r in result] == ["B0", "B1", "B2", "B3"] and sum(
        r["weight_pct"] for r in result
    ) == 35
    # A high exploratory score must not displace a qualifying bank at the cap.
    extra = {**candidates[0], "ticker": "EXTRA", "score": 100, "allocation_score": 25}
    assert allocate([extra, *candidates]) == result
    assert risk(tmp_path, pd.Timestamp(DAY), {}, {})["unallocated_pct"] == 100
    assert risk(tmp_path, pd.Timestamp(DAY), {"B0": 40}, {"B0": "Bank"})["banking_cap"] == "FAIL"
    with pytest.raises(ValueError):
        risk(tmp_path, pd.Timestamp(DAY), {"B0": 101}, {})


def test_risk_with_cash_and_private_cli(tmp_path, capsys):
    folder = tmp_path / "data/history"
    folder.mkdir(parents=True)
    for sym in ("DSEX", "TEST"):
        pd.DataFrame([asdict(b) for b in bars(30)]).to_csv(folder / f"{sym}.csv", index=False)
    (folder.parent / "snapshot_full.json").write_text('{"as_of":"2026-11-22"}')
    (folder.parent / "master_fundamentals.csv").write_text("ticker,sector\nTEST,Bank\n")
    store = MemoryStore(tmp_path / "memory")
    store.save_position(PositionState("TEST", 20, portfolio_weight_pct=25))
    assert main(["portfolio", "--memory-dir", str(tmp_path / "memory"), "--workdir", str(tmp_path)]) == 0
    actual = json.loads(capsys.readouterr().out)
    assert actual["beta"] == 0.25 and actual["unallocated_pct"] == 75 and not (tmp_path / "web").exists()


def test_outcomes_use_next_open_and_exclude_provisional(tmp_path):
    store = MemoryStore(tmp_path)
    series = bars(12)
    store.merge_ohlcv_1d("TEST", series, live_today_iso=series[-1].date)
    store.append_journal(
        "TEST",
        "analysis_run",
        dict(
            timestamp=series[0].date + "T15:00:00+06:00",
            verdict="WAIT",
            hard_stop=95,
            target1_zone=[105, 107],
        ),
    )
    (result,) = monitor.outcomes(store, "TEST")
    assert (
        result["available_sessions"] == 10
        and result["next_open"] == 101
        and result["net_long_1d_pct"] == round(100 * (102 / 101 - 1) - 0.5, 2)
        and result["first_touch_5d"] == "target"
    )
    assert (
        result["net_long_5d_pct"] == round(100 * (106 / 101 - 1) - 0.5, 2)
        and "net_long_20d_pct" not in result
    )
    assert monitor.first_touch(series, 99, 102) == "ambiguous"
    assert monitor.first_touch(series, 101, 102) == "stop"


def test_watch_read_only_and_deduplicated(tmp_path, monkeypatch):
    calls = []

    def analyze(ticker, store, **kwargs):
        calls.append((ticker, kwargs["read_only"], kwargs["force_refresh"]))
        return ticker

    monkeypatch.setattr(monitor, "analyze_ticker", analyze)
    monkeypatch.setattr(monitor, "render_plain_english_alert", lambda ticker: f"{ticker} wait")
    assert monitor.watch(["abc", "ABC"], MemoryStore(tmp_path), "tradingview") == ["ABC wait"]
    assert calls == [("ABC", True, True)] and not (tmp_path / "tickers").exists()


def test_collection_and_pagination(tmp_path, monkeypatch):
    pages = []

    def post(payload, timeout):
        pages.append(payload["range"])
        return {"data": [{}] * (500 if len(pages) == 1 else 1), "totalCount": 501}

    monkeypatch.setattr(tradingview, "_tv_post", post)
    assert len(tradingview.scan_rows(["close"])) == 501 and pages == [[0, 500], [500, 1000]]

    def fetch(*args):
        return bars(), SourceInfo("fake", DAY.isoformat(), "history"), None

    monkeypatch.setattr(collect, "fetch_history_via_dse_cli", fetch)
    assert collect.history(
        MemoryStore(tmp_path / "cache"), "TEST", datetime(2026, 11, 22, 16, tzinfo=BST), tmp_path
    )
    assert len(pd.read_csv(tmp_path / "TEST.csv")) == 300
