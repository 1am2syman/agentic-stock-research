"""Offline unit tests for strictly read-only EcoSoftBD OST adapter, orchestrator integration, and CLI `ost`."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

from dse_ai_trading.adapters.ost_ecosoft import (
    OSTClient,
    OSTCredentials,
    OSTDepth,
    OSTHolding,
    OSTNewsItem,
    OSTSnapshot,
    mask_bo_id,
    _assert_read_only_endpoint,
    _parse_market_status,
    load_ost_credentials,
)
from dse_ai_trading.cli import main
from dse_ai_trading.contracts import OHLCVBar, PositionState, SnapshotQuote, SourceInfo
from dse_ai_trading.core.peers import classify_sub_sector
from dse_ai_trading.orchestrator import analyze_ticker
from dse_ai_trading.storage.memory import MemoryStore

BST = timezone(timedelta(hours=6))


def _make_daily_bars(n: int = 270, base_price: float = 40.0, vol: float = 1_500_000.0) -> list[OHLCVBar]:
    cur = date(2025, 9, 1)
    bars: list[OHLCVBar] = []
    while len(bars) < n:
        if cur.weekday() not in (4, 5):
            c = round(base_price + (len(bars) - n + 10) * 0.05 if len(bars) >= n - 10 else base_price, 2)
            bars.append(OHLCVBar(cur.isoformat(), c, round(c * 1.02, 2), round(c * 0.98, 2), c, vol))
        cur += timedelta(days=1)
    return bars


def test_ost_read_only_allowlist_blocks_all_order_and_mutation_routes() -> None:
    # Allowed read-only endpoints
    for ok_path in (
        "/Login",
        "/core/api/v1/Auth/Login",
        "/core/api/v1/Analysis/MarketStatus",
        "/core/api/v1/Analysis/IndexData",
        "/core/api/v1/Analysis/StockData",
        "/core/api/v1/Analysis/CompanyData/EIL",
        "/core/api/v1/Analysis/CompanyData/KAY%26QUE",
        "/core/api/v1/Order/MarketDepth?tradingCode=EIL",
        "/core/api/v1/Ta/history?symbol=EIL&resolution=5&from=1&to=2",
        "/core/api/v1/Analysis/NewsData",
        "/core/api/v1/Portfolio/AjaxBoAccounts",
        "/core/api/v1/Portfolio/AjaxSelect",
    ):
        _assert_read_only_endpoint(ok_path)

    # Forbidden order placement / modification / sell / external URL / traversal routes
    for bad_path in (
        "/core/api/v1/Order/PlaceOrder",
        "/core/api/v1/Order/Submit",
        "/core/api/v1/Order/Cancel",
        "/core/api/v1/Order/Modify",
        "/core/api/v1/Portfolio/QuickSell",
        "/Order/Buy",
        "https://ost.ecosoftbd.com/core/api/v1/Analysis/MarketStatus",
        "/core/api/v1/Analysis/CompanyData/../../Order/PlaceOrder",
    ):
        with pytest.raises(PermissionError):
            _assert_read_only_endpoint(bad_path)


def test_ost_credentials_loading_precedence_and_redaction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OST_ECOSOFT_USER", raising=False)
    monkeypatch.delenv("OST_ECOSOFT_PASS", raising=False)
    monkeypatch.delenv("OST_ECOSOFT_ENV_FILE", raising=False)

    env_f = tmp_path / ".env"
    assert load_ost_credentials(env_file=env_f) is None

    env_f.write_text("# comment\nOST_ECOSOFT_USER=file_user@example.com\nOST_ECOSOFT_PASS=secret123\n", encoding="utf-8")
    creds = load_ost_credentials(env_file=env_f)
    assert creds == OSTCredentials(username="file_user@example.com", password="secret123")
    assert "secret123" not in repr(creds)

    monkeypatch.setenv("OST_ECOSOFT_USER", "env_user@example.com")
    monkeypatch.setenv("OST_ECOSOFT_PASS", "env_secret")
    creds2 = load_ost_credentials(env_file=env_f)
    assert creds2 == OSTCredentials(username="env_user@example.com", password="env_secret")


def test_ost_snapshot_parsing_and_bst_timestamp_decoding() -> None:
    client = OSTClient(OSTCredentials("u", "p"))
    client.min_snapshot_quotes = 1  # tiny offline fixture

    def fake_req(method: str, path: str, *, form_data=None):
        if path == "/core/api/v1/Analysis/StockData":
            return {
                "data": [
                    {
                        "TradingCode": "EIL",
                        "MarketCategory": "B",
                        "BusinessSegment": "Insurance",
                        "ExtraSectors": ["Insurance (General)"],
                        "PeRatio": 29.71,
                        "InSpotMarket": False,
                        "Ycp": 42.2,
                        "CashDividend": 5.0,
                        "BoardText": "Main",
                        "FloorPrice": None,
                        "Date": "/Date(1797465600000)/",
                        "Ltp": 40.8,
                        "CloseOrLtp": 40.8,
                        "Open": 42.1,
                        "High": 42.7,
                        "Low": 39.7,
                        "Volume": 2050561,
                        "Trade": 2251,
                        "Value": 85.165,
                        "ChangePercentage": -3.32,
                    },
                    {
                        "TradingCode": "CLICL",
                        "MarketCategory": "A",
                        "BusinessSegment": "Insurance",
                        "ExtraSectors": ["Insurance (Life)"],
                        "PeRatio": None,
                        "InSpotMarket": True,
                        "Ycp": 50.0,
                        "CashDividend": 10.0,
                        "BoardText": "Main",
                        "FloorPrice": 49.9,
                        "Date": "/Date(1797465600000)/",
                        "Ltp": 50.0,
                        "CloseOrLtp": 50.0,
                        "Open": 50.0,
                        "High": 50.0,
                        "Low": 50.0,
                        "Volume": 1000,
                        "Trade": 5,
                        "Value": 0.05,
                        "ChangePercentage": 0.0,
                    },
                ]
            }
        if path == "/core/api/v1/Analysis/IndexData":
            return {"Success": True, "Data": {"TradingCode": "DSEX", "CloseOrLtp": 5650.52, "ChangePercentage": -0.60, "Gainer": 106, "Looser": 220, "Unchanged": 58}}
        if path == "/core/api/v1/Analysis/MarketStatus":
            return False
        if path.startswith("/core/api/v1/Ta/history"):
            # 2026-12-17 10:00 and 14:20 encoded as UTC epoch (BST wall-clock encoding)
            t1 = int(datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc).timestamp())
            t2 = int(datetime(2026, 12, 17, 14, 20, tzinfo=timezone.utc).timestamp())
            return {
                "s": "ok",
                "t": [t1, t2],
                "o": [42.1, 40.9],
                "h": [42.7, 40.9],
                "l": [41.5, 40.7],
                "c": [41.8, 40.8],
                "v": [500000, 120000],
            }
        raise AssertionError(f"Unexpected path {path}")

    with patch.object(client, "_request_json", side_effect=fake_req):
        snap = client.fetch_market_snapshot()
        bars_5m, src_5m, diag_5m = client.fetch_history("EIL", "5m", 120)

    assert snap.market_open is False
    assert snap.source.delayed_minutes == 0
    assert snap.indices["DSEX"]["close"] == 5650.52
    q_by_sym = {q.ticker: q for q in snap.quotes}
    assert classify_sub_sector(q_by_sym["EIL"], snap.ticker_meta["EIL"]["segment"]) == "General Insurance"
    assert classify_sub_sector(q_by_sym["CLICL"], snap.ticker_meta["CLICL"]["segment"]) == "Life Insurance"
    assert snap.ticker_meta["EIL"]["turnover_bdt"] == 85_165_000.0
    assert snap.ticker_meta["CLICL"]["in_spot_market"] is True

    assert diag_5m is None and src_5m is not None and src_5m.delayed_minutes == 0
    assert len(bars_5m) == 2
    assert bars_5m[0].date == "2026-12-17T10:00:00+06:00"
    assert bars_5m[1].date == "2026-12-17T14:20:00+06:00"


def test_orchestrator_uses_ost_zero_delay_holiday_override_and_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("dse_ai_trading.orchestrator.MIN_SNAPSHOT_QUOTES_CACHE", 1)  # tiny offline fixture
    store = MemoryStore(tmp_path / "memory")
    bars_1d = _make_daily_bars(270, base_price=40.0, vol=1_200_000.0)
    # The last COMPLETED session (what a closed-market StockData/MarketDepth still reports): close 40.8, vol 2,050,561
    lb = bars_1d[-1]
    bars_1d[-1] = OHLCVBar(lb.date, 42.1, 42.7, 39.7, 40.8, 2_050_561.0)
    last_date = bars_1d[-1].date
    # Holiday = the NEXT Sun-Thu calendar day after that session (no bar exists for it), 11:30 BST, MarketStatus=False
    d_hol = date.fromisoformat(last_date) + timedelta(days=1)
    while d_hol.weekday() in (4, 5):
        d_hol += timedelta(days=1)
    ts_holiday = datetime(d_hol.year, d_hol.month, d_hol.day, 11, 30, tzinfo=BST)

    class FakeOST:
        def fetch_market_snapshot(self) -> OSTSnapshot:
            q_eil = SnapshotQuote("EIL", "EIL", 40.8, 42.1, 42.7, 39.7, -3.32, 2_050_561.0, industry="Property/Casualty Insurance", sector="Insurance", pe_ttm=29.71)
            q_peer = SnapshotQuote("BGIC", "BGIC", 45.0, 44.0, 45.5, 43.8, 2.0, 300_000.0, industry="Property/Casualty Insurance", sector="Insurance", pe_ttm=22.0)
            return OSTSnapshot(
                quotes=[q_peer, q_eil],
                indices={"DSEX": {"close": 5650.52, "change": -0.60}},
                ticker_meta={
                    "EIL": {"segment": "Insurance", "category": "B", "trade": 2251, "turnover_bdt": 85_165_000.0, "volume": 2_050_561.0, "in_spot_market": True, "floor_price": None},
                    "BGIC": {"segment": "Insurance", "category": "A"},
                },
                market_open=False,
                source=SourceInfo("EcoSoftBD OST (DWS Zero-Delay)", ts_holiday.isoformat(), "whole_market_snapshot", delayed_minutes=0),
            )

        def fetch_company_data(self, ticker: str):
            return (
                {
                    "TradingCode": ticker,
                    "CompanyName": "Express Insurance Limited",
                    "BusinessSegment": "Insurance",
                    "MarketCategory": "B",
                    "TotalSecurities": 65197464,
                    "LastYearsEps": 1.18,
                    "NAV": 19.91,
                    "UpdateTime": f"{last_date}T20:00:00",
                    "ShareHoldings": [
                        {"Date": f"2026-{m:02d}-28T00:00:00", "SharePercentageSponsorDirector": 60.0, "SharePercentageGovt": 0.0, "SharePercentageInstitute": 3.15, "SharePercentageForeign": 0.0, "SharePercentagePublic": 36.85}
                        for m in range(1, 13)
                    ],
                },
                SourceInfo("EcoSoftBD OST CompanyData (Live)", f"{last_date}T20:00:00", "company_fundamentals_and_36m_shareholding", delayed_minutes=0),
            )

        def fetch_market_depth(self, ticker: str) -> OSTDepth:
            return OSTDepth(
                ticker=ticker, as_of=ts_holiday.isoformat(), source_feed="DWS", is_block=True,
                open=42.1, high=42.7, low=39.7, ltp=40.8, close=40.8, ycp=42.2,
                change=-1.4, change_pct=-3.32, volume=2_050_561.0, trade_count=2251,
                value_mn=85.165, turnover_bdt=85_165_000.0, vwap=41.53, avg_trade_value_bdt=37834.0,
                buy_levels=(), sell_levels=({"price": 46.4, "volume": 30500.0},),
            )

        def fetch_history(self, ticker: str, interval: str = "5m", bars: int = 120):
            if interval == "1D":
                return bars_1d, SourceInfo("EcoSoftBD OST (DWS Zero-Delay)", ts_holiday.isoformat(), "ohlcv_1D", delayed_minutes=0), None
            return (
                [
                    OHLCVBar(f"{last_date}T10:00:00+06:00", 42.1, 42.7, 41.5, 41.8, 500_000.0),
                    OHLCVBar(f"{last_date}T14:20:00+06:00", 41.0, 41.2, 39.7, 40.8, 400_000.0),
                ],
                SourceInfo("EcoSoftBD OST (DWS Zero-Delay)", ts_holiday.isoformat(), "ohlcv_5m_2bars", delayed_minutes=0),
                None,
            )

    # Return empty from dse-data CLI to verify automatic OST 1D fallback too!
    def empty_dse_cli(ticker: str, interval: str, bars: int):
        return [], None, None

    bundle = analyze_ticker(
        "EIL",
        store,
        include_backtest=False,
        now_bst=ts_holiday,
        history_fetcher=empty_dse_cli,
        ost_client=FakeOST(),  # type: ignore[arg-type]
    )

    assert bundle.quote.name == "Express Insurance Limited"
    # avg_volume_10d = the 10 completed sessions BEFORE today (never includes the bar being measured)
    assert bundle.quote.avg_volume_10d == 1_200_000.0
    assert bundle.quote.pb_ratio == round(40.8 / 19.91, 2)
    assert bundle.intraday is not None
    assert bundle.intraday.vwap == 41.53
    assert bundle.intraday.vwap_source == "official_turnover/official_vol"
    assert bundle.intraday.avg_trade_value_bdt == 37834.0
    assert bundle.intraday.time_phase == "CLOSE_1405"  # Holiday override!
    assert bundle.intraday.block_market_note is not None and "IsBlock=true" in bundle.intraday.block_market_note
    diag_codes = {d.code for d in bundle.diagnostics}
    assert "DSE_MARKET_CLOSED_HOLIDAY" in diag_codes
    assert "DSE_SPOT_MARKET_ACTIVE" in diag_codes
    assert len(bundle.shareholding_history) == 12

    # A cached holiday snapshot is reused within its live TTL (a pre-open snapshot can never get here: the cache is keyed
    # by market phase) and still reads as a confirmed holiday.
    bundle_reuse = analyze_ticker(
        "EIL",
        store,
        include_backtest=False,
        now_bst=ts_holiday + timedelta(minutes=1),
        history_fetcher=empty_dse_cli,
        ost_client=FakeOST(),  # type: ignore[arg-type]
    )
    snap_srcs = [s for s in bundle_reuse.sources if s.scope == "whole_market_snapshot"]
    assert snap_srcs and snap_srcs[0].cache_hit is True and snap_srcs[0].delayed_minutes == 0
    assert "DSE_MARKET_CLOSED_HOLIDAY" in {d.code for d in bundle_reuse.diagnostics}

    # Outside regular hours: fetch once (post-close cache boundary), then reuse the zero-delay OST snapshot
    analyze_ticker(
        "EIL",
        store,
        include_backtest=False,
        now_bst=ts_holiday.replace(hour=16, minute=0),
        history_fetcher=empty_dse_cli,
        ost_client=FakeOST(),  # type: ignore[arg-type]
    )
    bundle_cached = analyze_ticker(
        "EIL",
        store,
        include_backtest=False,
        now_bst=ts_holiday.replace(hour=16, minute=1),
        history_fetcher=empty_dse_cli,
        ost_client=FakeOST(),  # type: ignore[arg-type]
    )
    snap_srcs = [s for s in bundle_cached.sources if s.scope == "whole_market_snapshot"]
    assert snap_srcs and snap_srcs[0].cache_hit is True and snap_srcs[0].delayed_minutes == 0

    # Fail-soft fallback when OST snapshot throws
    class FailingOST(FakeOST):
        def fetch_market_snapshot(self):
            raise RuntimeError("OST network down")

    def fake_tv_snap():
        return (
            [SnapshotQuote("EIL", "Express Insurance", 40.8, 42.1, 42.7, 39.7, -3.32, 2_050_561.0, sector="Insurance")],
            {"DSEX": {"close": 5650.0, "change": -0.6}},
            SourceInfo("TradingView Bangladesh Scanner", ts_holiday.isoformat(), "whole_market_snapshot", delayed_minutes=10),
        )

    bundle_fb = analyze_ticker(
        "EIL",
        store,
        force_refresh=True,
        include_backtest=False,
        now_bst=ts_holiday,
        snapshot_fetcher=fake_tv_snap,
        history_fetcher=empty_dse_cli,
        ost_client=FailingOST(),  # type: ignore[arg-type]
    )
    assert "OST_SNAPSHOT_FALLBACK" in {d.code for d in bundle_fb.diagnostics}


def test_cli_ost_subcommands_and_safe_portfolio_sync(tmp_path: Path, capsys) -> None:
    mem = tmp_path / "memory"
    store = MemoryStore(mem)

    # Pre-seed EIL with partial exit already taken (sold_fraction=0.50) & committed stop/targets
    store.save_position(
        PositionState(
            ticker="EIL",
            avg_cost=34.31,
            original_shares=2000,
            sold_fraction=0.50,
            realized_sell_price=42.20,
            active_stop=39.50,
            active_vol_break_line=40.40,
            active_target1_low=44.50,
            active_target1_high=45.50,
            active_target2_low=47.00,
            active_target2_high=47.20,
        )
    )
    # Pre-seed GP with 0% sold + committed stop (sync should update shares/cost without clobbering stop)
    store.save_position(
        PositionState(
            ticker="GP",
            avg_cost=300.0,
            original_shares=100,
            active_stop=285.0,
            active_vol_break_line=290.0,
            active_target1_low=330.0,
            active_target1_high=340.0,
            active_target2_low=360.0,
            active_target2_high=370.0,
        )
    )

    class FakeCLIOST:
        def fetch_market_status(self) -> bool:
            return False

        def fetch_index_data(self):
            return {"DSEX": {"close": 5650.52, "change": -0.60}}

        def fetch_bo_accounts(self):
            return [{"id": "13654", "label": "D595933/Test"}]

        def fetch_market_depth(self, ticker: str) -> OSTDepth:
            return OSTDepth(
                ticker=ticker.upper(), as_of="2026-12-17T14:48:00Z", source_feed="DWS", is_block=False,
                open=42.1, high=42.7, low=39.7, ltp=40.8, close=40.8, ycp=42.2,
                change=-1.4, change_pct=-3.32, volume=2_050_561.0, trade_count=2251,
                value_mn=85.165, turnover_bdt=85_165_000.0, vwap=41.53, avg_trade_value_bdt=37834.0,
                buy_levels=(), sell_levels=(),
            )

        def fetch_news(self, ticker=None, *, limit: int = 15):
            return [OSTNewsItem(id=1, symbol=(ticker or "EXCH").upper(), post_date="2026-12-17", text="PSI test")]

        def fetch_portfolio_holdings(self, bo_account_id=None):
            return [
                OSTHolding("13654", "EIL", "B", "Insurance", 1000, 1000, 1000, 34.31, 40.8, 34310.0, 40.0, 6490.0, 18.9),
                OSTHolding("13654", "GP", "A", "Telecom", 150, 150, 150, 305.0, 320.0, 45750.0, 35.0, 2250.0, 4.9),
                OSTHolding("13654", "IDLC", "A", "Financial Inst", 1000, 1000, 1000, 42.0, 44.7, 42000.0, 25.0, 2700.0, 6.4),
            ]

    with patch("dse_ai_trading.cli.OSTClient.from_env", return_value=None):
        assert main(["--memory-dir", str(mem), "ost", "status"]) == 2
        capsys.readouterr()
        assert main(["--memory-dir", str(mem), "analyze", "EIL", "--source", "ost"]) == 2
        capsys.readouterr()

    with patch("dse_ai_trading.cli.OSTClient.from_env", return_value=FakeCLIOST()):
        assert main(["--memory-dir", str(mem), "ost", "status"]) == 0
        st_out = json.loads(capsys.readouterr().out)
        assert st_out["read_only"] is True and st_out["market_open"] is False

        assert main(["--memory-dir", str(mem), "ost", "depth", "EIL"]) == 0
        dp_out = json.loads(capsys.readouterr().out)
        assert dp_out["vwap"] == 41.53 and dp_out["trade_count"] == 2251

        assert main(["--memory-dir", str(mem), "ost", "news", "EIL", "--limit", "5"]) == 0
        nw_out = json.loads(capsys.readouterr().out)
        assert nw_out[0]["symbol"] == "EIL"

        assert main(["--memory-dir", str(mem), "ost", "portfolio", "--sync"]) == 0
        pf_out = json.loads(capsys.readouterr().out)
        assert pf_out["holdings_count"] == 3

    # Verify EIL preserved original_shares=2000 (did NOT double-count partial sale!), updated weight to 40.0
    eil_pos = store.load_position("EIL")
    assert eil_pos is not None
    assert eil_pos.original_shares == 2000
    assert eil_pos.sold_fraction == 0.50
    assert eil_pos.portfolio_weight_pct == 40.0
    assert eil_pos.active_stop == 39.50

    # Verify GP updated original_shares=150 and avg_cost=305.0 while preserving committed active_stop=285.0
    gp_pos = store.load_position("GP")
    assert gp_pos is not None
    assert gp_pos.original_shares == 150
    assert gp_pos.avg_cost == 305.0
    assert gp_pos.active_stop == 285.0

    # Verify IDLC newly created cleanly
    idlc_pos = store.load_position("IDLC")
    assert idlc_pos is not None
    assert idlc_pos.original_shares == 1000
    assert idlc_pos.avg_cost == 42.0
    assert idlc_pos.portfolio_weight_pct == 25.0


def test_market_status_parsing_is_strict_and_unknown_is_never_closed() -> None:
    assert _parse_market_status(True) is True
    assert _parse_market_status(False) is False
    assert _parse_market_status({"Data": True}) is True
    assert _parse_market_status({"Data": "false"}) is False
    assert _parse_market_status({"IsOpen": "True"}) is True
    for junk in ({"Success": False, "Message": "err"}, {"Data": None}, {"Data": "Open"}, {"Data": 1}, None, "oops", [], {}):
        assert _parse_market_status(junk) is None


def test_company_data_allowlist_rejects_traversal_encoded_slashes_and_newlines() -> None:
    _assert_read_only_endpoint("/core/api/v1/Analysis/CompanyData/EIL")
    _assert_read_only_endpoint("/core/api/v1/Analysis/CompanyData/BRAC.BANK%26X")
    for bad in (
        "/core/api/v1/Analysis/CompanyData/..",
        "/core/api/v1/Analysis/CompanyData/..%2F..%2FOrder%2FPlaceOrder",
        "/core/api/v1/Analysis/CompanyData/%2e%2e%2fPortfolio%2fQuickSell",
        "/core/api/v1/Analysis/CompanyData/EIL\n",
        "/core/api/v1/Analysis/CompanyData/A..B",
    ):
        with pytest.raises(PermissionError):
            _assert_read_only_endpoint(bad)


def test_empty_or_truncated_stockdata_raises_instead_of_poisoning_cache() -> None:
    client = OSTClient(OSTCredentials("u", "p"))
    with patch.object(client, "_request_json", return_value={"data": []}):
        with pytest.raises(ValueError, match="empty/truncated"):
            client.fetch_market_snapshot()


def test_extra_sectors_string_does_not_explode_into_characters() -> None:
    client = OSTClient(OSTCredentials("u", "p"))
    client.min_snapshot_quotes = 1
    row = {"TradingCode": "EIL", "CloseOrLtp": 40.8, "Ycp": 42.2, "ExtraSectors": "Insurance (General)"}

    def fake_req(method: str, path: str, *, form_data=None):
        if path.endswith("StockData"):
            return {"data": [row]}
        raise RuntimeError("skip")

    with patch.object(client, "_request_json", side_effect=fake_req):
        snap = client.fetch_market_snapshot()
    assert snap.ticker_meta["EIL"]["extra_sectors"] == ["Insurance (General)"]
    assert snap.market_open is None


def _holding(bo: str, sym: str, qty: int, cost: float, pct: float | None = 10.0) -> OSTHolding:
    return OSTHolding(bo, sym, "A", "Bank", qty, qty, qty, cost, cost, cost * qty, pct, 0.0, 0.0)


def test_sync_bo_holding_reentry_unrecorded_sale_and_addon(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    # Fully exited -> BO shows shares again: reset, old plan cleared, plan_version bumped
    store.save_position(PositionState(ticker="AAA", avg_cost=10.0, original_shares=500, sold_fraction=1.0,
                                      realized_sell_price=12.0, active_stop=9.0, active_vol_break_line=9.5,
                                      updated_at="2026-01-01T00:00:00+06:00"))
    pos, action, warn = store.sync_bo_holding("AAA", quantity=200, avg_cost=11.0, portfolio_weight_pct=5.0, note="n")
    assert action == "reentry_reset" and warn and "REENTRY" in warn
    assert pos.sold_fraction == 0.0 and pos.original_shares == 200 and pos.active_stop is None and pos.plan_version == 2
    archived = (tmp_path / "memory" / "tickers" / "AAA" / "position_history.jsonl").read_text()
    assert '"realized_sell_price": 12.0' in archived and '"sold_fraction": 1.0' in archived

    # Fresh full exit + BO still shows shares (T+2 settlement) -> untouched, no reset
    store.save_position(PositionState(ticker="SET", avg_cost=10.0, original_shares=500, sold_fraction=1.0,
                                      realized_sell_price=12.0, updated_at=datetime.now(BST).isoformat()))
    pos, action, warn = store.sync_bo_holding("SET", quantity=500, avg_cost=10.0, portfolio_weight_pct=None, note="n")
    assert action == "pending_settlement" and warn and "SOLD_SHARES_STILL_IN_BO" in warn
    assert pos.sold_fraction == 1.0 and pos.realized_sell_price == 12.0

    # Legacy full BO id in notes gets masked on update
    store.save_position(PositionState(ticker="LEG", avg_cost=10.0, original_shares=100, notes="Synced read-only from OST BO 1234567"))
    pos, _, _ = store.sync_bo_holding("LEG", quantity=100, avg_cost=10.0, portfolio_weight_pct=None, note="n")
    assert pos.notes == "Synced read-only from OST BO ****4567"

    # sold_fraction==0 and BO quantity SMALLER -> unrecorded sale: shares kept, warning surfaced
    store.save_position(PositionState(ticker="BBB", avg_cost=20.0, original_shares=1000, active_stop=18.0))
    pos, action, warn = store.sync_bo_holding("BBB", quantity=600, avg_cost=20.0, portfolio_weight_pct=None, note="n")
    assert pos.original_shares == 1000 and warn and "UNRECORDED_SALE_SUSPECTED" in warn and pos.active_stop == 18.0
    # add-on buy raises original_shares silently
    pos, action, warn = store.sync_bo_holding("BBB", quantity=1500, avg_cost=21.0, portfolio_weight_pct=None, note="n")
    assert pos.original_shares == 1500 and warn is None and action == "updated"

    # partial exit with mismatching BO quantity -> preserved + warning
    store.save_position(PositionState(ticker="CCC", avg_cost=30.0, original_shares=1000, sold_fraction=0.5, realized_sell_price=35.0))
    pos, action, warn = store.sync_bo_holding("CCC", quantity=900, avg_cost=30.0, portfolio_weight_pct=None, note="n")
    assert pos.original_shares == 1000 and warn and "QUANTITY_MISMATCH" in warn


def test_cli_portfolio_sync_aggregates_multiple_bo_accounts_and_masks_ids(tmp_path: Path, capsys) -> None:
    mem = tmp_path / "memory"

    class MultiBO:
        def fetch_bo_accounts(self):
            return [{"id": "1111111", "label": "A"}, {"id": "2222222", "label": "B"}]

        def fetch_portfolio_holdings(self, bo_account_id=None):
            if bo_account_id == "1111111":
                return [_holding("1111111", "XYZ", 100, 10.0, 10.0)]
            return [_holding("2222222", "XYZ", 300, 20.0, 30.0), _holding("2222222", "ABC", 50, 5.0, 1.25)]

    with patch("dse_ai_trading.cli.OSTClient.from_env", return_value=MultiBO()):
        assert main(["--memory-dir", str(mem), "ost", "portfolio", "--sync"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["bo_accounts"] == ["****1111", "****2222"]
    xyz = MemoryStore(mem).load_position("XYZ")
    assert xyz is not None and xyz.original_shares == 400 and xyz.avg_cost == 17.5
    # combined weight = (1000 + 6000) / (10000 + 20000) = 23.33% -- NOT the per-account percentages summed (40%)
    assert xyz.portfolio_weight_pct == pytest.approx(23.3333, abs=1e-3)
    blob = "".join(p.read_text() for p in mem.rglob("*") if p.is_file())
    assert "1111111" not in blob and "2222222" not in blob
    assert mask_bo_id("13654") == "****3654"


def test_source_modes_tradingview_ignores_cached_ost_and_ost_does_not_fall_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dse_ai_trading.orchestrator.MIN_SNAPSHOT_QUOTES_CACHE", 1)
    store = MemoryStore(tmp_path / "memory")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_200_000.0)
    d_last = date.fromisoformat(bars[-1].date)
    ts = datetime(d_last.year, d_last.month, d_last.day, 16, 0, tzinfo=BST)
    store.merge_ohlcv_1d("EIL", bars)
    quote = SnapshotQuote("EIL", "EIL", 40.8, 42.1, 42.7, 39.7, -3.32, 2_050_561.0, sector="Insurance")
    store.save_market_snapshot([quote], {}, ts.isoformat(), now_bst=ts, source_name="OST", delayed_minutes=0)

    def empty_hist(sym, iv, n):
        return [], None, None

    def tv_snap():
        return ([quote], {}, SourceInfo("TradingView Bangladesh Scanner", ts.isoformat(), "whole_market_snapshot", delayed_minutes=10))

    b = analyze_ticker("EIL", store, include_backtest=False, now_bst=ts + timedelta(minutes=1), history_fetcher=empty_hist,
                       snapshot_fetcher=tv_snap, source_mode="tradingview")
    snap = [s for s in b.sources if s.scope == "whole_market_snapshot"][0]
    assert snap.cache_hit is False and snap.delayed_minutes == 10

    class DeadOST:
        def fetch_market_snapshot(self):
            raise RuntimeError("down")

    with pytest.raises(RuntimeError, match="no TradingView fallback"):
        analyze_ticker("EIL", store, force_refresh=True, include_backtest=False, now_bst=ts, history_fetcher=empty_hist,
                       snapshot_fetcher=tv_snap, ost_client=DeadOST(), source_mode="ost")  # type: ignore[arg-type]


def test_ost_daily_history_rejects_weekend_dated_series_and_drops_stray_bars() -> None:
    client = OSTClient(OSTCredentials("u", "p"))

    def series(days: list[str]):
        ts = [int(datetime.fromisoformat(d + "T00:00:00+00:00").timestamp()) for d in days]
        n = len(ts)
        return {"s": "ok", "t": ts, "o": [10.0] * n, "h": [11.0] * n, "l": [9.0] * n, "c": [10.5] * n, "v": [1000] * n}

    # 2026-12-17 is Thursday; 18/19 are Fri/Sat. Entirely shifted (+1 day) series is mis-dated.
    shifted = ["2026-12-18", "2026-12-19", "2026-12-20", "2026-12-21", "2026-12-22"][:2] + ["2026-12-25", "2026-12-26"]
    with patch.object(client, "_request_json", return_value=series(shifted)):
        bars, src, diag = client.fetch_history("EIL", "1D", 10)
    assert bars == [] and diag is not None and diag.code == "OST_HISTORY_DATE_ENCODING_SUSPECT"

    # A 1-day whole-series shift lands exactly 20% on Fri/Sat -> must be rejected (threshold is 5%)
    base = date(2026, 12, 6)  # Sunday
    sessions = [d for d in (base + timedelta(days=i) for i in range(40)) if d.weekday() not in (4, 5)][:20]
    shifted_back = [(d - timedelta(days=1)).isoformat() for d in sessions]
    with patch.object(client, "_request_json", return_value=series(shifted_back)):
        bars, src, diag = client.fetch_history("EIL", "1D", 40)
    assert bars == [] and diag is not None and diag.code == "OST_HISTORY_DATE_ENCODING_SUSPECT"

    # One stray Saturday among 24 sessions (<5%) is dropped with an INFO diagnostic
    sess24 = [d for d in (base + timedelta(days=i) for i in range(60)) if d.weekday() not in (4, 5)][:24]
    days = [d.isoformat() for d in sess24] + ["2026-12-26"]
    with patch.object(client, "_request_json", return_value=series(days)):
        bars, src, diag = client.fetch_history("EIL", "1D", 40)
    assert len(bars) == 24 and diag is not None and diag.code == "OST_HISTORY_WEEKEND_BARS_DROPPED"


def test_loose_env_file_permissions_warn_without_leaking_secret(tmp_path: Path, capsys) -> None:
    env_f = tmp_path / "loose.env"
    env_f.write_text("OST_ECOSOFT_USER=u@example.com\nOST_ECOSOFT_PASS=topsecret\n")
    env_f.chmod(0o644)
    assert load_ost_credentials(env_file=env_f) is not None
    err = capsys.readouterr().err
    assert "chmod 600" in err and "topsecret" not in err


def test_http_method_allowlist_and_redirect_guard() -> None:
    _assert_read_only_endpoint("/core/api/v1/Analysis/StockData", "POST")
    _assert_read_only_endpoint("/core/api/v1/Analysis/MarketStatus", "GET")
    for path, method in (
        ("/core/api/v1/Analysis/MarketStatus", "POST"),
        ("/core/api/v1/Order/MarketDepth?tradingCode=EIL", "POST"),
        ("/core/api/v1/Analysis/StockData", "PUT"),
        ("/core/api/v1/Analysis/StockData", "DELETE"),
    ):
        with pytest.raises(PermissionError):
            _assert_read_only_endpoint(path, method)

    import urllib.request
    from dse_ai_trading.adapters.ost_ecosoft import _ReadOnlyRedirectHandler

    h = _ReadOnlyRedirectHandler()
    req = urllib.request.Request("https://ost.ecosoftbd.com/Login", method="GET")
    for bad in ("https://evil.example/", "https://ost.ecosoftbd.com/core/api/v1/Order/PlaceOrder", "https://ost.ecosoftbd.com/Portfolio/QuickSell"):
        with pytest.raises(PermissionError):
            h.redirect_request(req, None, 302, "Found", {}, bad)  # type: ignore[arg-type]
    assert h.redirect_request(req, None, 302, "Found", {}, "https://ost.ecosoftbd.com/") is not None  # type: ignore[arg-type]


def test_cli_sync_rejects_bo_id_and_status_masks_ids(tmp_path: Path, capsys) -> None:
    class C:
        def fetch_market_status(self): return True
        def fetch_index_data(self): return {}
        def fetch_bo_accounts(self): return [{"id": "13654321", "label": "D595933/Test"}]

    with patch("dse_ai_trading.cli.OSTClient.from_env", return_value=C()):
        assert main(["--memory-dir", str(tmp_path / "m"), "ost", "portfolio", "--bo-id", "13654321", "--sync"]) == 2
        capsys.readouterr()
        assert main(["--memory-dir", str(tmp_path / "m"), "ost", "status"]) == 0
    out = capsys.readouterr().out
    assert "13654321" not in out and "D595933" not in out and "****4321" in out


def test_avg_volume_excludes_measured_session_on_non_trading_day(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dse_ai_trading.orchestrator.MIN_SNAPSHOT_QUOTES_CACHE", 1)
    store = MemoryStore(tmp_path / "memory")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    last = bars[-1]
    bars[-1] = OHLCVBar(last.date, last.open, last.high, last.low, 40.8, 1_400_000.0)  # measured session
    store.merge_ohlcv_1d("EIL", bars)
    d_last = date.fromisoformat(bars[-1].date)
    fri = d_last + timedelta((4 - d_last.weekday()) % 7 or 7)  # a Friday after the last session
    ts = datetime(fri.year, fri.month, fri.day, 12, 0, tzinfo=BST)
    quote = SnapshotQuote("EIL", "EIL", 40.8, 42.1, 42.7, 39.7, -3.32, 1_400_000.0, sector="Insurance")

    def tv():
        return ([quote], {}, SourceInfo("TV", ts.isoformat(), "whole_market_snapshot", delayed_minutes=10))

    b = analyze_ticker("EIL", store, include_backtest=False, include_intraday=False, now_bst=ts,
                       snapshot_fetcher=tv, history_fetcher=lambda s, i, n: ([], None, None))
    assert b.quote.avg_volume_10d == 1_000_000.0


def test_ohlcv_source_tagging_ost_only_appends_and_never_rewrites_dse_data_history(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", bars, bar_source="dse-data")
    assert (tmp_path / "memory/tickers/EIL/ohlcv_1d.source").read_text().strip() == "dse-data"

    # OST pull: same history restated differently (different adjustment) + one new session -> conflict refused
    skewed = [OHLCVBar(b.date, b.open * 1.5, b.high * 1.5, b.low * 1.5, b.close * 1.5, b.volume) for b in bars]
    merged, diags = store.merge_ohlcv_1d("EIL", skewed[-60:], bar_source="ost")
    assert [d.code for d in diags] == ["OHLCV_SOURCE_CONFLICT"] and merged == store.load_ohlcv_1d("EIL") and len(merged) == 270

    # OST pull that agrees on overlap and adds a new date -> append only, finalized bars untouched
    nxt = date.fromisoformat(bars[-1].date) + timedelta(days=1)
    while nxt.weekday() in (4, 5):
        nxt += timedelta(days=1)
    new_bar = OHLCVBar(nxt.isoformat(), 41.0, 41.5, 40.5, 41.2, 900_000.0)
    merged, diags = store.merge_ohlcv_1d("EIL", bars[-30:] + [new_bar], bar_source="ost")
    assert [d.code for d in diags] == ["OHLCV_SOURCE_APPEND_ONLY"]
    assert len(merged) == 271 and merged[-1] == new_bar and merged[:270] == store.load_ohlcv_1d("EIL")[:270]
    assert (tmp_path / "memory/tickers/EIL/ohlcv_1d.source").read_text().strip() == "dse-data"


def test_holiday_fixture_has_no_bar_or_session_for_the_holiday_date(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("dse_ai_trading.orchestrator.MIN_SNAPSHOT_QUOTES_CACHE", 1)
    store = MemoryStore(tmp_path / "memory")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_200_000.0)
    d_hol = date.fromisoformat(bars[-1].date) + timedelta(days=1)
    while d_hol.weekday() in (4, 5):
        d_hol += timedelta(days=1)
    store.merge_ohlcv_1d("EIL", bars, bar_source="dse-data")
    ts = datetime(d_hol.year, d_hol.month, d_hol.day, 11, 30, tzinfo=BST)

    class ClosedOST:
        def fetch_market_snapshot(self) -> OSTSnapshot:
            q = SnapshotQuote("EIL", "EIL", bars[-1].close, bars[-1].open, bars[-1].high, bars[-1].low, 0.0, bars[-1].volume, sector="Insurance")
            return OSTSnapshot([q], {}, {}, False, SourceInfo("EcoSoftBD OST (DWS Zero-Delay)", ts.isoformat(), "whole_market_snapshot", delayed_minutes=0))

        def fetch_history(self, ticker, interval="5m", bars=120):
            return [], None, None

        def fetch_company_data(self, ticker):
            return None, None

    b = analyze_ticker("EIL", store, include_backtest=False, include_intraday=False, now_bst=ts,
                       history_fetcher=lambda s, i, n: ([], None, None), ost_client=ClosedOST())  # type: ignore[arg-type]
    assert "DSE_MARKET_CLOSED_HOLIDAY" in {d.code for d in b.diagnostics}
    assert all(x.date != d_hol.isoformat() for x in store.load_ohlcv_1d("EIL"))


def test_settlement_window_counts_dse_sessions_and_handles_naive_timestamps() -> None:
    from dse_ai_trading.storage.memory import _within_settlement_window as w

    thu = "2026-12-17T10:35:00+06:00"  # Thursday exit
    assert w(thu, "2026-12-21T10:36:00+06:00")  # Monday midday: only Sun+Mon sessions elapsed (2 < 4) -> still settling
    assert w(thu, "2026-12-22T09:00:00+06:00")  # Tue: Sun,Mon,Tue = 3 sessions (< 4) -> still settling
    assert not w(thu, "2026-12-23T09:00:00+06:00")  # Wed: 4 sessions elapsed -> settled
    assert w("2026-12-17T10:35:00", "2026-12-18T10:00:00+06:00")  # naive updated_at must not raise
    assert not w(None, "2026-12-18T10:00:00+06:00") and not w("garbage", "2026-12-18T10:00:00+06:00")


def test_reentry_archive_masks_legacy_bo_ids_and_four_digit_ids(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    store.save_position(PositionState(ticker="ARC", avg_cost=10.0, original_shares=100, sold_fraction=1.0, realized_sell_price=11.0,
                                      notes="Synced read-only from OST BO 1234567", updated_at="2026-01-01T00:00:00+06:00"))
    store.sync_bo_holding("ARC", quantity=50, avg_cost=10.0, portfolio_weight_pct=None, note="n")
    hist = (tmp_path / "memory/tickers/ARC/position_history.jsonl").read_text()
    assert "1234567" not in hist and "****4567" in hist
    from dse_ai_trading.storage.memory import _mask_bo_ids_in_text

    assert _mask_bo_ids_in_text("OST BO 1234") == "OST BO ****"


def test_source_guard_requires_verified_overlap_legacy_cache_is_primary_and_provisional_finalize(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", bars)  # legacy: no bar_source -> no sidecar written
    assert not (tmp_path / "memory/tickers/EIL/ohlcv_1d.source").exists()

    # Legacy cache + OST pull that disagrees -> refused (legacy counts as dse-data), history untouched, no full wipe
    skew = [OHLCVBar(b.date, b.open * 2, b.high * 2, b.low * 2, b.close * 2, b.volume) for b in bars]
    merged, diags = store.merge_ohlcv_1d("EIL", skew, bar_source="ost")
    assert [d.code for d in diags] == ["OHLCV_SOURCE_CONFLICT"] and merged == bars

    # Zero finalized overlap (OST pull of only far-newer dates) -> OHLCV_SOURCE_DISJOINT, no splice
    last = date.fromisoformat(bars[-1].date)
    far = [OHLCVBar((last + timedelta(days=60 + i)).isoformat(), 41, 42, 40, 41, 1000.0) for i in range(5)]
    merged, diags = store.merge_ohlcv_1d("EIL", far, bar_source="ost")
    assert [d.code for d in diags] == ["OHLCV_SOURCE_DISJOINT"] and len(merged) == 270

    # Provisional session: OST morning partial appended, then replaced by the post-close final (even >1% different)
    nxt = last + timedelta(days=1)
    while nxt.weekday() in (4, 5):
        nxt += timedelta(days=1)
    iso = nxt.isoformat()
    partial = OHLCVBar(iso, 42.0, 42.2, 41.9, 42.1, 200_000.0)
    store.merge_ohlcv_1d("EIL", bars[-30:] + [partial], bar_source="ost", live_today_iso=iso, provisional_from=iso)
    final = OHLCVBar(iso, 42.1, 42.7, 39.7, 40.8, 2_050_561.0)
    merged, diags = store.merge_ohlcv_1d("EIL", bars[-30:] + [final], bar_source="ost", provisional_from=iso)
    assert merged[-1] == final and [d.code for d in diags] == ["OHLCV_SOURCE_APPEND_ONLY"]


def test_partial_dse_pull_onto_ost_tagged_cache_keeps_ost_tag(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", bars, bar_source="ost")
    merged, diags = store.merge_ohlcv_1d("EIL", bars[-30:], bar_source="dse-data")
    assert "OHLCV_SOURCE_PARTIAL_UPGRADE" in {d.code for d in diags}
    assert (tmp_path / "memory/tickers/EIL/ohlcv_1d.source").read_text().strip() == "ost"
    store.merge_ohlcv_1d("EIL", bars, bar_source="dse-data")  # full pull upgrades the tag
    assert (tmp_path / "memory/tickers/EIL/ohlcv_1d.source").read_text().strip() == "dse-data"


def test_aggregate_holdings_cost_basis_duplicate_rows_and_over_100_guard() -> None:
    from dse_ai_trading.cli import _aggregate_holdings

    # Single account, cost-based pct, asymmetric P&L: raw reported percentages stay authoritative
    rows = [
        OSTHolding("9", "WIN", "A", "x", 100, 100, 100, 10.0, 100.0, 1000.0, 10.0, 0.0, 0.0),   # big winner (ltp 10x cost)
        OSTHolding("9", "LOS", "A", "x", 100, 100, 100, 100.0, 50.0, 10000.0, 90.0, 0.0, 0.0),
    ]
    out = {h.ticker: h for h in _aggregate_holdings(rows)}
    assert out["WIN"].portion_pct == 10.0 and out["LOS"].portion_pct == 90.0

    # Duplicate board rows of one symbol in one account add up and the masked id is not repeated
    dup = [_holding("1111111", "XYZ", 100, 10.0, 6.0), _holding("1111111", "XYZ", 50, 12.0, 4.0), _holding("1111111", "ABC", 100, 10.0, 90.0)]
    m = {h.ticker: h for h in _aggregate_holdings(dup)}
    assert m["XYZ"].portion_pct == 10.0 and m["XYZ"].bo_account_id == "****1111" and m["XYZ"].quantity == 150

    # Two accounts, cost-based pct with asymmetric P&L -> weight stays within 0-100 and never inflated by median-of-values
    two = [
        OSTHolding("A1", "WIN", "A", "x", 100, 100, 100, 10.0, 100.0, 1000.0, 1000 / 110.0, 0.0, 0.0),
        OSTHolding("A1", "LOS", "A", "x", 100, 100, 100, 100.0, 50.0, 10000.0, 10000 / 110.0, 0.0, 0.0),
        OSTHolding("B2", "LOS", "A", "x", 100, 100, 100, 100.0, 50.0, 10000.0, 100.0, 0.0, 0.0),
    ]
    t = {h.ticker: h for h in _aggregate_holdings(two)}
    assert t["LOS"].portion_pct is not None and 0 < t["LOS"].portion_pct <= 100
    assert t["WIN"].portion_pct == pytest.approx(1000 / 21000 * 100, abs=1e-2)  # cost basis: (1000)/(11000+10000)


def test_redirect_handler_is_an_allowlist_and_tradingview_truncation_is_not_cached(tmp_path: Path) -> None:
    import urllib.request
    from dse_ai_trading.adapters.ost_ecosoft import _ReadOnlyRedirectHandler

    h = _ReadOnlyRedirectHandler()
    req = urllib.request.Request("https://ost.ecosoftbd.com/Login", method="POST")
    for bad in ("/core/api/v1/%4frder/%50laceOrder", "/OrderBook/CancelAll", "/Portfolio/Withdraw"):
        with pytest.raises(PermissionError):
            h.redirect_request(req, None, 302, "Found", {}, "https://ost.ecosoftbd.com" + bad)  # type: ignore[arg-type]
    for ok in ("/", "/Analysis", "/core/api/v1/Analysis/MarketStatus"):
        assert h.redirect_request(req, None, 302, "Found", {}, "https://ost.ecosoftbd.com" + ok) is not None  # type: ignore[arg-type]

    store = MemoryStore(tmp_path / "memory")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", bars)
    ts = datetime(2026, 12, 20, 16, 0, tzinfo=BST)
    good = [SnapshotQuote(f"T{i:03d}", f"T{i}", 10.0, 10.0, 10.5, 9.5, 0.0, 1000.0) for i in range(120)]
    store.save_market_snapshot(good, {}, ts.isoformat(), now_bst=ts, source_name="TV", delayed_minutes=10)
    tiny = [SnapshotQuote("EIL", "EIL", 40.8, 42.1, 42.7, 39.7, -3.3, 2_000_000.0, sector="Insurance")]
    b = analyze_ticker("EIL", store, include_backtest=False, include_intraday=False, force_refresh=True,
                       now_bst=ts + timedelta(minutes=1), history_fetcher=lambda s, i, n: ([], None, None),
                       snapshot_fetcher=lambda: (tiny, {}, SourceInfo("TV", ts.isoformat(), "whole_market_snapshot", delayed_minutes=10)))
    assert "SNAPSHOT_TRUNCATED_NOT_CACHED" in {d.code for d in b.diagnostics}
    cached, _ = store.load_market_snapshot(now_bst=ts + timedelta(minutes=2))
    assert cached is not None and len(cached["quotes"]) == 120


# ---- R12 regressions (v0.9.6) -------------------------------------------------------------------------------------


def _next_session(d: date) -> date:
    d += timedelta(days=1)
    while d.weekday() in (4, 5):
        d += timedelta(days=1)
    return d


_PEERS = [SnapshotQuote(f"P{i:03d}", f"P{i}", 10.0, 10.0, 10.1, 9.9, 0.0, 10_000.0) for i in range(110)]


def _ost_src(ts: datetime, scope: str = "whole_market_snapshot") -> SourceInfo:
    return SourceInfo("EcoSoftBD OST (DWS Zero-Delay)", ts.isoformat(), scope, delayed_minutes=0)


class _FakeOST:
    def __init__(self, quotes, history, session_date=None, market_open=True, ts=None):
        self.quotes, self.history, self.ts = quotes, history, ts
        self.meta = {"EIL": {"session_date": session_date}} if session_date else {}
        self.market_open = market_open

    def fetch_market_snapshot(self):
        from dse_ai_trading.adapters.ost_ecosoft import OSTSnapshot

        return OSTSnapshot(self.quotes, {}, self.meta, self.market_open, _ost_src(self.ts))

    def fetch_history(self, sym, iv="1D", count=60):
        if iv != "1D" or self.history is None:
            return [], None, None
        h = self.history(count) if callable(self.history) else self.history
        return h, _ost_src(self.ts, "ohlcv_1D"), None

    def fetch_company_data(self, sym):
        return None, None

    def fetch_market_depth(self, sym):
        raise RuntimeError("skip")


def _run(store, ts, ost, **kw):
    return analyze_ticker("EIL", store, include_backtest=False, include_intraday=False, now_bst=ts,
                          history_fetcher=kw.pop("history_fetcher", lambda s, i, n: ([], None, None)), ost_client=ost, **kw)


def test_intraday_partial_bar_is_tracked_and_next_session_ost_run_is_not_wedged(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", bars, bar_source="dse-data")
    d0 = _next_session(date.fromisoformat(bars[-1].date))
    d1 = _next_session(d0)
    ts0 = datetime(d0.year, d0.month, d0.day, 11, 0, tzinfo=BST)
    p0 = OHLCVBar(d0.isoformat(), 42.0, 42.2, 41.9, 42.1, 200_000.0)
    q0 = [SnapshotQuote("EIL", "EIL", 42.1, 42.0, 42.2, 41.9, 0.5, 200_000.0, sector="Insurance")] + _PEERS
    _run(store, ts0, _FakeOST(q0, bars[-30:] + [p0], ts=ts0))
    assert store.load_provisional_dates("EIL") == [d0.isoformat()]

    ts1 = datetime(d1.year, d1.month, d1.day, 11, 0, tzinfo=BST)
    f0 = OHLCVBar(d0.isoformat(), 42.0, 42.7, 39.7, 40.8, 2_050_561.0)
    p1 = OHLCVBar(d1.isoformat(), 40.8, 41.3, 40.6, 41.1, 300_000.0)
    q1 = [SnapshotQuote("EIL", "EIL", 41.1, 40.8, 41.3, 40.6, 0.7, 300_000.0, sector="Insurance")] + _PEERS
    for refresh in (False, True):
        b1 = _run(store, ts1, _FakeOST(q1, bars[-58:] + [f0, p1], ts=ts1), force_refresh=refresh)
        codes = {d.code for d in b1.diagnostics}
        assert not {"OHLCV_SOURCE_CONFLICT", "OHLCV_SOURCE_UNRECONCILED"} & codes, (refresh, codes)
    assert store.load_provisional_dates("EIL") == [d1.isoformat()]
    assert {b.date: b for b in store.load_ohlcv_1d("EIL")}[d0.isoformat()].close == 40.8


def test_primary_postclose_finalization_does_not_trigger_false_split_wipe(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", bars, bar_source="dse-data")
    iso = _next_session(date.fromisoformat(bars[-1].date)).isoformat()
    morning = OHLCVBar(iso, 42.0, 42.2, 41.9, 42.1, 200_000.0)
    store.merge_ohlcv_1d("EIL", bars[-30:] + [morning], bar_source="dse-data", live_today_iso=iso)
    final = OHLCVBar(iso, 42.1, 42.7, 39.7, 40.8, 2_050_561.0)
    merged, diags = store.merge_ohlcv_1d("EIL", bars[-30:] + [final], bar_source="dse-data")
    assert merged[-1] == final and len(merged) == 271
    assert not [d for d in diags if "RESTATEMENT" in d.code]
    assert store.load_provisional_dates("EIL") == []


def test_refused_recovery_fallback_is_not_attributed_and_live_bar_not_spliced(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    pre = _make_daily_bars(270, base_price=80.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", pre, bar_source="dse-data")
    d0 = _next_session(date.fromisoformat(pre[-1].date))
    ts = datetime(d0.year, d0.month, d0.day, 11, 0, tzinfo=BST)
    q = [SnapshotQuote("EIL", "EIL", 40.0, 40.2, 40.5, 39.8, 0.0, 1_500_000.0, sector="Insurance")] + _PEERS
    post_60 = [OHLCVBar(b.date, b.open * .5, b.high * .5, b.low * .5, b.close * .5, b.volume * 2) for b in pre[-60:]]

    def dse(sym, iv, count):
        if iv == "1D" and count <= 60:
            return post_60, SourceInfo("TradingView via dse-data CLI", ts.isoformat(), "ohlcv_1D_60bars", delayed_minutes=10), None
        return [], None, None

    bad = [OHLCVBar(b.date, b.open * .75, b.high * .75, b.low * .75, b.close * .75, b.volume) for b in pre]
    b = _run(store, ts, _FakeOST(q, bad, ts=ts), history_fetcher=dse)
    codes = {d.code for d in b.diagnostics}
    assert {"OHLCV_SOURCE_CONFLICT", "OHLCV_SOURCE_UNRECONCILED", "OHLCV_LIVE_BAR_NOT_SPLICED"} <= codes
    assert not any(s.source.startswith("EcoSoftBD OST") and s.scope.startswith("ohlcv_1D") for s in b.sources)
    assert any(s.source == "Memory Daily OHLCV Cache" for s in b.sources)
    assert b.indicators.ret_6d_pct is None or b.indicators.ret_6d_pct > -20


def test_aggregate_weights_ignore_oddlot_rounding_and_never_mix_numeraires() -> None:
    from dse_ai_trading.cli import _aggregate_holdings

    rows = [
        OSTHolding("1111111", "GP", "A", "Telecom", 25000, 25000, 25000, 399.976, 399.976, 9_999_400.0, 99.99, 0.0, 0.0),
        OSTHolding("1111111", "ODD", "A", "Misc", 15, 15, 15, 40.0, 40.0, 600.0, 0.01, 0.0, 0.0),
        OSTHolding("2222222", "EIL", "A", "Insurance", 2500, 2500, 2500, 40.0, 40.0, 100_000.0, 100.0, 0.0, 0.0),
    ]
    out = {h.ticker: h.portion_pct for h in _aggregate_holdings(rows)}
    assert out["GP"] == pytest.approx(99.004, abs=0.01) and out["EIL"] == pytest.approx(0.99, abs=0.01)

    # One account lacking total_cost -> value basis for all (no cost+market-value sums)
    mixed = [
        OSTHolding("A1", "X", "A", "x", 100, 100, 100, 10.0, 100.0, 1000.0, 50.0, 0.0, 0.0),
        OSTHolding("A1", "Y", "A", "x", 100, 100, 100, 10.0, 100.0, 1000.0, 50.0, 0.0, 0.0),
        OSTHolding("B2", "X", "A", "x", 100, 100, 100, 10.0, 100.0, None, 100.0, 0.0, 0.0),
    ]
    x = {h.ticker: h.portion_pct for h in _aggregate_holdings(mixed)}["X"]
    assert x == pytest.approx(66.667, abs=0.01)  # 20,000 of 30,000 on market value; cost never mixed in


def test_short_dse_cache_is_not_overwritten_by_partial_ost_pull_and_bo_id_regex(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    ipo = _make_daily_bars(120, base_price=30.0, vol=500_000.0)
    store.merge_ohlcv_1d("IPO", ipo, bar_source="dse-data")
    ost_60 = [OHLCVBar(b.date, b.open, b.high, b.low, round(b.close * 1.008, 2), b.volume) for b in ipo[-60:]]
    merged, diags = store.merge_ohlcv_1d("IPO", ost_60, bar_source="ost")
    assert merged[-1].close == ipo[-1].close and [d.code for d in diags] == ["OHLCV_SOURCE_APPEND_ONLY"]
    ost_far = [OHLCVBar(b.date, b.open, b.high, b.low, round(b.close * 1.05, 2), b.volume) for b in ipo[-60:]]
    merged, diags = store.merge_ohlcv_1d("IPO", ost_far, bar_source="ost")
    assert merged[-1].close == ipo[-1].close and "OHLCV_SOURCE_CONFLICT" in {d.code for d in diags}

    from dse_ai_trading.storage.memory import _mask_bo_ids_in_text as m

    assert m("Synced read-only from OST BO 452") == "Synced read-only from OST BO ****"
    assert m("from OST BO D595933 ok") == "from OST BO ****5933 ok"
    assert m("OST BO ****3654 and OST BO account") == "OST BO ****3654 and OST BO account"


def test_holiday_with_current_cache_does_not_refetch_and_session_date_excludes_measured_session(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_200_000.0)
    store.merge_ohlcv_1d("EIL", bars, bar_source="dse-data")
    d_hol = _next_session(date.fromisoformat(bars[-1].date))
    ts = datetime(d_hol.year, d_hol.month, d_hol.day, 11, 30, tzinfo=BST)
    lb = bars[-1]
    q = [SnapshotQuote("EIL", "EIL", lb.close, lb.open, lb.high, lb.low, 0.0, lb.volume, sector="Insurance")] + _PEERS
    b = _run(store, ts, _FakeOST(q, None, session_date=lb.date, market_open=False, ts=ts))
    codes = {d.code for d in b.diagnostics}
    assert "DSE_MARKET_CLOSED_HOLIDAY" in codes and "OHLCV_REFRESH_FAILED" not in codes

    # Off-hours: OST main-board volume differs >1% from the dse-data bar (block trades) -> still excluded via session_date
    bars2 = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    last = bars2[-1]
    bars2[-1] = OHLCVBar(last.date, last.open, last.high, last.low, 40.8, 2_100_000.0)
    store2 = MemoryStore(tmp_path / "mem2")
    store2.merge_ohlcv_1d("EIL", bars2, bar_source="dse-data")
    d_last = date.fromisoformat(last.date)
    fri = d_last + timedelta((4 - d_last.weekday()) % 7 or 7)
    ts2 = datetime(fri.year, fri.month, fri.day, 12, 0, tzinfo=BST)
    q2 = [SnapshotQuote("EIL", "EIL", 40.8, last.open, last.high, last.low, 0.0, 2_050_000.0, sector="Insurance")] + _PEERS
    b2 = _run(store2, ts2, _FakeOST(q2, None, session_date=last.date, market_open=False, ts=ts2))
    assert b2.quote.avg_volume_10d == pytest.approx(1_000_000.0, rel=0.01)


# ---- R13 regressions (v0.9.7) -------------------------------------------------------------------------------------


def _tv_src(ts: datetime, scope: str = "ohlcv_1D") -> SourceInfo:
    return SourceInfo("TradingView via dse-data CLI", ts.isoformat(), scope, delayed_minutes=10)


def _tv_snapshot(q, ts):
    return lambda: (q, {}, SourceInfo("TV", ts.isoformat(), "whole_market_snapshot", delayed_minutes=10))


def test_read_only_run_reconciles_history_in_memory_and_never_splices_post_split_quote(tmp_path: Path) -> None:
    from dse_ai_trading.contracts import VerdictCode

    store = MemoryStore(tmp_path / "mem")
    pre = _make_daily_bars(270, base_price=80.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", pre, bar_source="dse-data")
    store.save_position(PositionState("EIL", avg_cost=70.0, original_shares=1000, active_stop=76.0, active_vol_break_line=77.5))
    d0 = _next_session(date.fromisoformat(pre[-1].date))
    ts = datetime(d0.year, d0.month, d0.day, 11, 0, tzinfo=BST)
    q = [SnapshotQuote("EIL", "EIL", 40.0, 40.0, 40.4, 39.8, 0.0, 1_500_000.0, sector="Insurance")] + _PEERS
    post_60 = [OHLCVBar(b.date, 40.0, 40.4, 39.6, 40.0, 2_000_000.0) for b in pre[-60:]]
    before = (tmp_path / "mem/tickers/EIL/ohlcv_1d.csv").read_bytes()
    b = analyze_ticker("EIL", store, read_only=True, include_backtest=False, include_intraday=False, now_bst=ts,
                       snapshot_fetcher=_tv_snapshot(q, ts), history_fetcher=lambda s, iv, n: (post_60, _tv_src(ts), None))
    assert "OHLCV_RESTATEMENT_RECOVERY_FAILED" in {d.code for d in b.diagnostics} or "OHLCV_SPLIT_RESTATEMENT_REPLACED" in {d.code for d in b.diagnostics}
    assert b.indicators.ret_6d_pct != -50.0 and b.decision.verdict != VerdictCode.EXIT_100_REMAINING
    assert (tmp_path / "mem/tickers/EIL/ohlcv_1d.csv").read_bytes() == before  # read-only really did not write
    assert not (tmp_path / "mem/tickers/EIL/ohlcv_1d.provisional").exists()


def test_overlap_only_on_provisional_bar_is_not_a_verified_splice(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    pre = _make_daily_bars(270, base_price=80.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", pre, bar_source="dse-data")
    d0 = _next_session(date.fromisoformat(pre[-1].date))
    d1 = _next_session(d0)
    store.merge_ohlcv_1d("EIL", [pre[-1], OHLCVBar(d0.isoformat(), 80, 80.5, 79.5, 80.2, 200_000.0)],
                         bar_source="dse-data", live_today_iso=d0.isoformat())
    merged, diags = store.merge_ohlcv_1d(
        "EIL",
        [OHLCVBar(d0.isoformat(), 40, 40.5, 39.5, 40.1, 2_000_000.0), OHLCVBar(d1.isoformat(), 40.1, 41, 40, 40.5, 1_800_000.0)],
        bar_source="dse-data",
    )
    assert [d.code for d in diags] == ["OHLCV_DISJOINT_NEEDS_FULL_REFRESH"] and merged[-1].date == d0.isoformat()
    assert merged[-1].close == 80.2


def test_closing_window_run_keeps_the_bar_provisional_so_next_day_ost_is_not_wedged(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", bars, bar_source="dse-data")
    d0 = _next_session(date.fromisoformat(bars[-1].date))
    d1 = _next_session(d0)
    for hh, mm, px, vol in ((11, 0, 40.1, 200_000.0), (14, 22, 40.2, 500_000.0)):
        ts = datetime(d0.year, d0.month, d0.day, hh, mm, tzinfo=BST)
        b0 = OHLCVBar(d0.isoformat(), 40.0, 40.5, 39.9, px, vol)
        q = [SnapshotQuote("EIL", "EIL", px, 40.0, 40.5, 39.9, 0.5, vol, sector="Insurance")] + _PEERS
        analyze_ticker("EIL", store, include_backtest=False, include_intraday=False, now_bst=ts,
                       snapshot_fetcher=_tv_snapshot(q, ts), history_fetcher=lambda s, iv, n, b0=b0, ts=ts: (bars[-30:] + [b0], _tv_src(ts), None))
        assert store.load_provisional_dates("EIL") == [d0.isoformat()]
    ts1 = datetime(d1.year, d1.month, d1.day, 11, 0, tzinfo=BST)
    f0 = OHLCVBar(d0.isoformat(), 40.0, 41.6, 39.9, 41.5, 950_000.0)
    p1 = OHLCVBar(d1.isoformat(), 41.5, 42.0, 41.3, 41.8, 300_000.0)
    q1 = [SnapshotQuote("EIL", "EIL", 41.8, 41.5, 42.0, 41.3, 0.7, 300_000.0, sector="Insurance")] + _PEERS
    b1 = _run(store, ts1, _FakeOST(q1, bars[-30:] + [f0, p1], ts=ts1))
    assert not {"OHLCV_SOURCE_CONFLICT", "OHLCV_SOURCE_UNRECONCILED"} & {d.code for d in b1.diagnostics}


def test_missing_completed_session_is_fetched_on_friday_and_holiday_after_close_skips_refetch(tmp_path: Path) -> None:
    bars = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    s1 = MemoryStore(tmp_path / "m1")
    s1.merge_ohlcv_1d("EIL", bars, bar_source="dse-data")
    last = date.fromisoformat(bars[-1].date)
    thu = _next_session(last)
    while thu.weekday() != 3:
        thu = _next_session(thu)
    # the cache lacks the Thursday session (and any Sun-Wed sessions before it)
    thu_bar = OHLCVBar(thu.isoformat(), 40.2, 42.0, 40.0, 41.5, 2_000_000.0)
    fri = thu + timedelta(days=1)
    ts_fri = datetime(fri.year, fri.month, fri.day, 14, 0, tzinfo=BST)
    q = [SnapshotQuote("EIL", "EIL", 41.5, 40.2, 42.0, 40.0, 3.75, 2_000_000.0, sector="Insurance")] + _PEERS
    gap = [OHLCVBar(b.date, b.open, b.high, b.low, b.close, b.volume) for b in bars[-30:]]
    d = _next_session(last)
    fill = []
    while d < thu:
        fill.append(OHLCVBar(d.isoformat(), 40.0, 40.4, 39.6, 40.0, 1_000_000.0))
        d = _next_session(d)
    b = analyze_ticker("EIL", s1, include_backtest=False, include_intraday=False, now_bst=ts_fri,
                       snapshot_fetcher=_tv_snapshot(q, ts_fri),
                       history_fetcher=lambda s, iv, n: (gap + fill + [thu_bar], _tv_src(ts_fri), None))
    assert "OHLCV_HISTORY_STALE" not in {d.code for d in b.diagnostics}
    assert s1.load_ohlcv_1d("EIL")[-1].date == thu.isoformat()

    # Public holiday, 15:00 (after close): OST quote carries the cached session -> no refetch / no REFRESH_FAILED
    s2 = MemoryStore(tmp_path / "m2")
    b2bars = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    s2.merge_ohlcv_1d("EIL", b2bars, bar_source="dse-data")
    d_hol = _next_session(date.fromisoformat(b2bars[-1].date))
    ts_h = datetime(d_hol.year, d_hol.month, d_hol.day, 15, 0, tzinfo=BST)
    lb = b2bars[-1]
    qh = [SnapshotQuote("EIL", "EIL", lb.close, lb.open, lb.high, lb.low, 0.0, lb.volume, sector="Insurance")] + _PEERS
    bh = _run(s2, ts_h, _FakeOST(qh, None, session_date=lb.date, market_open=False, ts=ts_h))
    assert "OHLCV_REFRESH_FAILED" not in {d.code for d in bh.diagnostics}


def test_provisional_lifecycle_skipped_dates_orphans_and_missing_file(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", bars, bar_source="dse-data")
    d0 = _next_session(date.fromisoformat(bars[-1].date))
    d1 = _next_session(d0)
    store.merge_ohlcv_1d("EIL", bars[-30:] + [OHLCVBar(d0.isoformat(), 40, 40, 40, 40, 0.0)], bar_source="ost",
                         live_today_iso=d0.isoformat(), provisional_from=d0.isoformat())
    assert store.load_provisional_dates("EIL") == [d0.isoformat()]
    # Final series advances to d1 and simply skips the zero-trade d0 -> no longer provisional
    store.merge_ohlcv_1d("EIL", bars + [OHLCVBar(d1.isoformat(), 40, 40.8, 39.8, 40.5, 1_100_000.0)], bar_source="dse-data")
    assert store.load_provisional_dates("EIL") == []
    # Orphan mark (bar removed from csv) is ignored; absent file is fine
    (tmp_path / "mem/tickers/EIL/ohlcv_1d.provisional").write_text("2030-01-01\n")
    assert store.load_provisional_dates("EIL") == []
    (tmp_path / "mem/tickers/EIL/ohlcv_1d.provisional").unlink()
    assert store.load_provisional_dates("EIL") == []


def test_rejected_recovery_pull_is_not_credited_and_short_caches_can_fully_replace(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    pre = _make_daily_bars(270, base_price=80.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", pre, bar_source="dse-data")
    d0 = _next_session(date.fromisoformat(pre[-1].date))
    ts = datetime(d0.year, d0.month, d0.day, 11, 0, tzinfo=BST)
    q = [SnapshotQuote("EIL", "EIL", 40.0, 40.0, 40.5, 39.5, 0.0, 1_500_000.0, sector="Insurance")] + _PEERS
    trunc = [OHLCVBar(b.date, 40.0, 40.5, 39.5, 40.0, 2_000_000.0) for b in pre[-150:]]
    b = analyze_ticker("EIL", store, include_backtest=False, include_intraday=False, now_bst=ts,
                       snapshot_fetcher=_tv_snapshot(q, ts), history_fetcher=lambda s, iv, n: (trunc, _tv_src(ts, "ohlcv_1D_150bars"), None))
    assert [s.source for s in b.sources if s.scope.startswith("ohlcv_1D")] == ["Memory Daily OHLCV Cache"]

    ipo = _make_daily_bars(120, base_price=60.0, vol=500_000.0)
    s2 = MemoryStore(tmp_path / "ipo")
    s2.merge_ohlcv_1d("IPO", ipo, bar_source="ost")
    s2.merge_ohlcv_1d("IPO", ipo, bar_source="dse-data")
    assert (tmp_path / "ipo/tickers/IPO/ohlcv_1d.source").read_text().strip() == "dse-data"
    split = [OHLCVBar(x.date, 30.0, 30.3, 29.7, 30.0, 1_000_000.0) for x in ipo]
    _, diags = s2.merge_ohlcv_1d("IPO", split, bar_source="dse-data", replace_on_restatement=True)
    assert "OHLCV_SPLIT_RESTATEMENT_REPLACED" in {d.code for d in diags}


def test_aggregate_never_mixes_numeraires_when_a_row_lacks_cost_or_pct_and_bo_masks_joined_ids() -> None:
    from dse_ai_trading.cli import _aggregate_holdings
    from dse_ai_trading.storage.memory import _mask_bo_ids_in_text as m

    rows = [
        OSTHolding("A1", "WIN", "A", "x", 100, 100, 100, 10.0, 100.0, 1000.0, 1000 / 110.0, 0.0, 0.0),
        OSTHolding("A1", "LOS", "A", "x", 100, 100, 100, 100.0, 50.0, 10000.0, 10000 / 110.0, 0.0, 0.0),
        OSTHolding("B2", "LOS", "A", "x", 100, 100, 100, 100.0, 50.0, 10000.0, 100.0, 0.0, 0.0),
        OSTHolding("B2", "WIN", "A", "x", 100, 100, 100, 10.0, 100.0, None, None, 0.0, 0.0),
    ]
    out = {h.ticker: h.portion_pct for h in _aggregate_holdings(rows)}
    assert out == {"LOS": None, "WIN": None}  # account B2 total is unknowable -> no invented combined weights

    assert m("from OST BO 1111111+2222222") == "from OST BO ****1111+****2222"
    assert m("OST BO ****1111+2222222") == "OST BO ****1111+****2222"
    assert m("OST BO 12019500-59593312 x") == "OST BO ****9500-****3312 x"


# ---- R14 regressions (v0.9.8) -------------------------------------------------------------------------------------


def test_closing_window_with_ost_active_keeps_bar_provisional(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", bars, bar_source="dse-data")
    d0 = _next_session(date.fromisoformat(bars[-1].date))
    d1 = _next_session(d0)
    for hh, mm, m_open, px in ((11, 0, True, 40.1), (14, 22, False, 41.5)):
        ts = datetime(d0.year, d0.month, d0.day, hh, mm, tzinfo=BST)
        tv_b = OHLCVBar(d0.isoformat(), 40, 40.5, 39.9, 40.1 if hh == 11 else 40.2, 500_000.0)
        q = [SnapshotQuote("EIL", "EIL", px, 40, max(40.5, px), 39.9, 0.5, 500_000.0, sector="Insurance")] + _PEERS
        _run(store, ts, _FakeOST(q, None, session_date=d0.isoformat(), market_open=m_open, ts=ts),
             history_fetcher=lambda s, iv, n, b=tv_b, t=ts: (bars[-30:] + [b], _tv_src(t), None))
    assert store.load_provisional_dates("EIL") == [d0.isoformat()]
    ts1 = datetime(d1.year, d1.month, d1.day, 11, 0, tzinfo=BST)
    f0 = OHLCVBar(d0.isoformat(), 40, 41.6, 39.9, 41.5, 950_000.0)
    p1 = OHLCVBar(d1.isoformat(), 41.5, 42.0, 41.3, 41.8, 300_000.0)
    q1 = [SnapshotQuote("EIL", "EIL", 41.8, 41.5, 42.0, 41.3, 0.7, 300_000.0, sector="Insurance")] + _PEERS
    b1 = _run(store, ts1, _FakeOST(q1, bars[-30:] + [f0, p1], session_date=d1.isoformat(), ts=ts1))
    assert not {"OHLCV_SOURCE_CONFLICT", "OHLCV_SOURCE_UNRECONCILED"} & {d.code for d in b1.diagnostics}


def test_snapshot_cache_is_never_reused_across_market_phase_boundaries(tmp_path: Path) -> None:
    from dse_ai_trading.storage.memory import market_phase

    store = MemoryStore(tmp_path / "mem")
    sun = date(2026, 6, 14)  # a Sunday
    assert sun.weekday() == 6
    at = lambda h, m: datetime(sun.year, sun.month, sun.day, h, m, tzinfo=BST)  # noqa: E731
    assert [market_phase(at(*t)).split(":")[1] for t in ((9, 59), (10, 0), (14, 19), (14, 20), (14, 34), (14, 35))] == [
        "pre", "open", "open", "closing", "closing", "final"]
    q = [SnapshotQuote(f"T{i:03d}", f"T{i}", 10.0, 10.0, 10.5, 9.5, 0.0, 1000.0) for i in range(120)]
    for saved_at, loaded_at, fresh in (
        (at(9, 30), at(15, 0), False),     # pre-open snapshot carries the previous session
        (at(14, 22), at(15, 0), False),    # closing-window snapshot is an unfinished delayed print
        (at(15, 0), at(20, 0), True),      # same final phase -> still reusable
        (at(9, 30), at(9, 50), True),
        (at(15, 0), at(15, 0) + timedelta(days=1), False),  # new calendar day
    ):
        store.save_market_snapshot(q, {}, saved_at.isoformat(), now_bst=saved_at, source_name="TV", delayed_minutes=10)
        _, ok = store.load_market_snapshot(now_bst=loaded_at)
        assert ok is fresh, (saved_at, loaded_at)


def test_clean_gap_fill_recovery_is_accepted_not_reported_failed(tmp_path: Path) -> None:
    from dse_ai_trading.contracts import VerdictCode

    store = MemoryStore(tmp_path / "mem")
    bars = _make_daily_bars(340, base_price=40.0, vol=1_000_000.0)
    bars[-1] = OHLCVBar(bars[-1].date, 39.5, 39.5, 36.8, 37.0, 2_000_000.0)
    store.merge_ohlcv_1d("EIL", bars[:270], bar_source="dse-data")  # 70 sessions behind (> the 60-bar pull)
    store.save_position(PositionState("EIL", avg_cost=35.0, original_shares=1000, active_stop=39.0, active_vol_break_line=39.5))
    d = date.fromisoformat(bars[-1].date)
    ts = datetime(d.year, d.month, d.day, 15, 0, tzinfo=BST)
    q = [SnapshotQuote("EIL", "EIL", 37.0, 39.5, 39.5, 36.8, -6.3, 2_000_000.0, sector="Insurance")] + _PEERS
    for ro in (True, False):
        b = analyze_ticker("EIL", store, read_only=ro, include_backtest=False, include_intraday=False, now_bst=ts,
                           snapshot_fetcher=_tv_snapshot(q, ts),
                           history_fetcher=lambda s, iv, n: (bars[-n:], _tv_src(ts, f"ohlcv_1D_{len(bars[-n:])}bars"), None))
        codes = {c.code for c in b.diagnostics}
        assert "OHLCV_RESTATEMENT_RECOVERY_FAILED" not in codes and "OHLCV_LIVE_BAR_NOT_SPLICED" not in codes, (ro, codes)
        assert b.decision.verdict == VerdictCode.EXIT_100_REMAINING
        assert any(s.scope.startswith("ohlcv_1D_") and s.source.startswith("TradingView") for s in b.sources)
    assert store.load_ohlcv_1d("EIL")[-1].date == bars[-1].date  # the non-read-only pass persisted the recovery


def test_skipped_provisional_bar_is_pruned_from_cache(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", bars, bar_source="dse-data")
    d0 = _next_session(date.fromisoformat(bars[-1].date))
    d1 = _next_session(d0)
    store.merge_ohlcv_1d("EIL", bars[-30:] + [OHLCVBar(d0.isoformat(), 40, 40, 40, 40, 0.0)], bar_source="ost",
                         live_today_iso=d0.isoformat(), provisional_from=d0.isoformat())
    store.merge_ohlcv_1d("EIL", bars + [OHLCVBar(d1.isoformat(), 40, 40.8, 39.8, 40.5, 1_100_000.0)], bar_source="dse-data")
    out = store.load_ohlcv_1d("EIL")
    assert len(out) == 271 and all(b.date != d0.isoformat() for b in out)
    assert store.load_provisional_dates("EIL") == []


def test_holiday_expected_session_and_zero_trade_morning_do_not_fabricate_stale_or_bars(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    bars = _make_daily_bars(270, base_price=40.0, vol=2_100_000.0)
    store.merge_ohlcv_1d("EIL", bars, bar_source="dse-data")
    last = bars[-1]
    d_hol = _next_session(date.fromisoformat(last.date))
    ts_hol = datetime(d_hol.year, d_hol.month, d_hol.day, 11, 30, tzinfo=BST)
    q = [SnapshotQuote("EIL", "EIL", last.close, last.open, last.high, last.low, 0.0, last.volume, sector="Insurance")] + _PEERS
    b1 = _run(store, ts_hol, _FakeOST(q, None, session_date=None, market_open=False, ts=ts_hol), read_only=True)
    assert {"OHLCV_REFRESH_FAILED", "OHLCV_HISTORY_STALE"}.isdisjoint({d.code for d in b1.diagnostics})
    q2 = [SnapshotQuote("EIL", "EIL", last.close * 1.0175, last.open, last.high, last.low, 0.0, last.volume, sector="Insurance")] + _PEERS
    b2 = _run(store, ts_hol, _FakeOST(q2, None, session_date=last.date, market_open=False, ts=ts_hol), read_only=True)
    assert {"OHLCV_REFRESH_FAILED", "OHLCV_HISTORY_STALE"}.isdisjoint({d.code for d in b2.diagnostics})

    ts_open = datetime(d_hol.year, d_hol.month, d_hol.day, 10, 5, tzinfo=BST)
    q3 = [SnapshotQuote("EIL", "EIL", last.close, last.open, last.high, last.low, 0.0, 2_050_000.0, sector="Insurance")] + _PEERS
    b3 = analyze_ticker("EIL", store, read_only=True, include_backtest=False, include_intraday=False, now_bst=ts_open,
                        snapshot_fetcher=lambda: (q3, {}, _ost_src(ts_open)),
                        history_fetcher=lambda s, iv, n: (bars[-30:], _tv_src(ts_open), None),
                        ost_client=_FakeOST(q3, None, session_date=last.date, market_open=True, ts=ts_open))
    assert b3.structure.last_date == last.date and b3.indicators.bars_used == 270


def test_cost_based_percentages_stay_cost_based_when_a_row_lacks_total_cost() -> None:
    from dse_ai_trading.cli import _aggregate_holdings

    rows = [
        OSTHolding("A1", "WIN", "A", "x", 100, 100, 100, 10.0, 100.0, 1000.0, 5.0, 0.0, 0.0),
        OSTHolding("A1", "MID", "A", "x", 100, 100, 100, 10.0, 10.0, 1000.0, 5.0, 0.0, 0.0),
        OSTHolding("B2", "EIL", "A", "x", 500, 500, 500, 40.0, 40.0, None, 100.0, 0.0, 0.0),
    ]
    out = {h.ticker: h.portion_pct for h in _aggregate_holdings(rows)}
    assert out["EIL"] == pytest.approx(50.0, abs=0.01)  # 20,000 of (20,000 + 20,000) cost; never a diluted 15%


# ---- R15 regressions (v0.9.9) -------------------------------------------------------------------------------------


def _codes(b) -> set[str]:
    return {d.code for d in b.diagnostics}


def test_split_recovery_never_accepts_unadjusted_ost_append(tmp_path: Path) -> None:
    from dse_ai_trading.contracts import VerdictCode

    store = MemoryStore(tmp_path / "mem")
    pre = _make_daily_bars(270, base_price=80.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", pre, bar_source="dse-data")
    store.save_position(PositionState("EIL", avg_cost=70.0, original_shares=1000, active_stop=76.0, active_vol_break_line=77.5))
    d0 = _next_session(date.fromisoformat(pre[-1].date))
    ts = datetime(d0.year, d0.month, d0.day, 15, 0, tzinfo=BST)
    today = OHLCVBar(d0.isoformat(), 40.2, 40.5, 39.8, 40.0, 1_500_000.0)
    post_60 = [OHLCVBar(b.date, 40.0, 40.5, 39.5, 40.0, 2_000_000.0) for b in pre[-60:]] + [today]
    q = [SnapshotQuote("EIL", "EIL", 40.0, 40.2, 40.5, 39.8, 0.0, 1_500_000.0, sector="Insurance")] + _PEERS
    for ro in (True, False):
        b = analyze_ticker(
            "EIL", store, read_only=ro, include_backtest=False, include_intraday=False, now_bst=ts,
            history_fetcher=lambda s, iv, n: (post_60, _tv_src(ts), None) if n <= 60 else ([], None, None),
            ost_client=_FakeOST(q, pre + [today], session_date=d0.isoformat(), market_open=False, ts=ts),
        )
        assert "OHLCV_RESTATEMENT_RECOVERY_FAILED" in _codes(b), ro
        assert b.decision.verdict != VerdictCode.EXIT_100_REMAINING and b.indicators.ret_6d_pct != -50.0
    assert store.load_ohlcv_1d("EIL")[-1].date == pre[-1].date  # the corrupted -50% series was never persisted


def test_zero_trade_morning_quote_does_not_drive_live_pace(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    bars[-1] = OHLCVBar(bars[-1].date, 40.5, 40.6, 39.2, 39.4, 2_050_000.0)
    store.merge_ohlcv_1d("EIL", bars, bar_source="dse-data")
    store.save_position(PositionState("EIL", avg_cost=35.0, original_shares=1000, active_stop=39.0, active_vol_break_line=39.5))
    d0 = _next_session(date.fromisoformat(bars[-1].date))
    ts = datetime(d0.year, d0.month, d0.day, 10, 16, tzinfo=BST)
    q = [SnapshotQuote("EIL", "EIL", 39.4, 40.5, 40.6, 39.2, -2.7, 2_050_000.0, sector="Insurance")] + _PEERS
    b = analyze_ticker("EIL", store, read_only=True, include_backtest=False, include_intraday=True, now_bst=ts,
                       history_fetcher=lambda s, iv, n: (bars[-30:] if iv == "1D" else [], None, None),
                       ost_client=_FakeOST(q, None, session_date=bars[-1].date, market_open=True, ts=ts))
    # (yesterday's own bar legitimately broke the volume line; what must not happen is yesterday's full-day volume
    # being divided by 16 elapsed minutes into a fabricated ~230L "projection")
    assert b.intraday is not None and b.intraday.time_phase == "CLOSE_1405"
    assert b.intraday.projected_full_day_lakh in (None, 0.0) or b.intraday.projected_full_day_lakh < 40.0


def test_holiday_expected_session_holds_in_every_phase(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    bars: list[OHLCVBar] = []
    cur = date(2025, 9, 1)
    while len(bars) < 270 or date.fromisoformat(bars[-1].date).weekday() != 2:  # end on a Wednesday
        if cur.weekday() not in (4, 5):
            bars.append(OHLCVBar(cur.isoformat(), 40.0, 40.5, 39.5, 40.0, 2_100_000.0))
        cur += timedelta(days=1)
    store.merge_ohlcv_1d("EIL", bars, bar_source="dse-data")
    last = bars[-1]
    thu = date.fromisoformat(last.date) + timedelta(days=1)  # Thursday = public holiday
    q = [SnapshotQuote("EIL", "EIL", last.close * 1.0175, last.open, last.high, last.low, 0.0, last.volume, sector="Insurance")] + _PEERS
    for label, dt in (
        ("thu-1005", datetime(thu.year, thu.month, thu.day, 10, 5, tzinfo=BST)),
        ("thu-1422", datetime(thu.year, thu.month, thu.day, 14, 22, tzinfo=BST)),
        ("thu-1500", datetime(thu.year, thu.month, thu.day, 15, 0, tzinfo=BST)),
        ("fri", datetime(thu.year, thu.month, thu.day, 12, 0, tzinfo=BST) + timedelta(days=1)),
        ("sun-pre", datetime(thu.year, thu.month, thu.day, 9, 30, tzinfo=BST) + timedelta(days=3)),
    ):
        ost = _FakeOST(q, None, session_date=last.date, market_open=False, ts=dt)
        b = analyze_ticker("EIL", store, read_only=True, include_backtest=False, include_intraday=False, now_bst=dt,
                           history_fetcher=lambda s, iv, n: ([], None, None), ost_client=ost)
        assert {"OHLCV_REFRESH_FAILED", "OHLCV_HISTORY_STALE"}.isdisjoint(_codes(b)), (label, _codes(b))


def test_closing_window_counts_as_session_in_progress_for_splice_and_stale_gate(tmp_path: Path) -> None:
    from dse_ai_trading.contracts import VerdictCode

    store = MemoryStore(tmp_path / "mem")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", bars, bar_source="dse-data")
    store.save_position(PositionState("EIL", avg_cost=35.0, original_shares=1000, active_stop=39.0, active_vol_break_line=39.5))
    d0 = _next_session(date.fromisoformat(bars[-1].date))
    q = [SnapshotQuote("EIL", "EIL", 37.2, 40.0, 40.2, 37.0, -7.0, 1_800_000.0, sector="Insurance")] + _PEERS
    out = {}
    for hh, mm in ((14, 19), (14, 22)):
        ts = datetime(d0.year, d0.month, d0.day, hh, mm, tzinfo=BST)
        b = analyze_ticker("EIL", store, read_only=True, include_backtest=False, include_intraday=False, now_bst=ts,
                           snapshot_fetcher=_tv_snapshot(q, ts), history_fetcher=lambda s, iv, n, t=ts: (bars[-60:], _tv_src(t), None))
        out[(hh, mm)] = (b.decision.verdict, b.structure.last_date, "OHLCV_HISTORY_STALE" in _codes(b))
    assert out[(14, 19)] == out[(14, 22)] == (VerdictCode.EXIT_100_REMAINING, d0.isoformat(), False)


def test_closing_phase_snapshot_keeps_the_short_live_ttl(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    sun = date(2026, 6, 14)
    at = lambda h, m: datetime(sun.year, sun.month, sun.day, h, m, tzinfo=BST)  # noqa: E731
    q = [SnapshotQuote(f"T{i:03d}", f"T{i}", 10.0, 10.0, 10.5, 9.5, 0.0, 1000.0) for i in range(120)]
    store.save_market_snapshot(q, {}, at(14, 20).isoformat(), now_bst=at(14, 20), source_name="TV", delayed_minutes=10)
    assert store.load_market_snapshot(now_bst=at(14, 22))[1] is True
    assert store.load_market_snapshot(now_bst=at(14, 32))[1] is False  # 12 min old unfinished closing-rush print


def test_cached_holiday_flag_survives_without_ost_client(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    bars = _make_daily_bars(270, base_price=40.0, vol=1_000_000.0)
    store.merge_ohlcv_1d("EIL", bars, bar_source="dse-data")
    last = bars[-1]
    d = _next_session(date.fromisoformat(last.date))
    t1 = datetime(d.year, d.month, d.day, 11, 29, tzinfo=BST)
    q = [SnapshotQuote("EIL", "EIL", 40.0, 40.0, 40.5, 39.5, 0.0, 1_000_000.0, sector="Insurance")] + _PEERS
    store.save_market_snapshot(q, {}, t1.isoformat(), now_bst=t1, source_name="EcoSoftBD OST", delayed_minutes=0,
                               ticker_meta={"EIL": {"session_date": last.date}}, market_open=False)
    b = analyze_ticker("EIL", store, read_only=True, include_backtest=False, include_intraday=True,
                       now_bst=t1 + timedelta(minutes=1), history_fetcher=lambda s, iv, n: ([], None, None), ost_client=None)
    assert "DSE_MARKET_CLOSED_HOLIDAY" in _codes(b) and b.intraday.time_phase == "CLOSE_1405"


def test_tradingview_quote_equal_to_previous_bar_is_not_spliced_as_today(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "mem")
    bars = _make_daily_bars(270, base_price=40.0, vol=2_000_000.0)
    store.merge_ohlcv_1d("EIL", bars, bar_source="ost")
    d0 = _next_session(date.fromisoformat(bars[-1].date))
    ts = datetime(d0.year, d0.month, d0.day, 10, 5, tzinfo=BST)
    q = [SnapshotQuote("EIL", "EIL", bars[-1].close, 40.0, 40.5, 39.5, 0.0, 2_050_000.0, sector="Insurance")] + _PEERS
    b = analyze_ticker("EIL", store, read_only=True, include_backtest=False, include_intraday=False, now_bst=ts,
                       snapshot_fetcher=_tv_snapshot(q, ts), history_fetcher=lambda s, iv, n: (bars[-30:], _tv_src(ts), None),
                       source_mode="tradingview")
    assert b.structure.last_date == bars[-1].date and b.indicators.bars_used == 270


def test_non_bst_timestamps_and_naive_cache_stamp_are_normalized(tmp_path: Path) -> None:
    from dse_ai_trading.storage.memory import is_dse_market_open

    store = MemoryStore(tmp_path / "mem")
    q = [SnapshotQuote(f"T{i:03d}", f"T{i}", 10.0, 10.0, 10.5, 9.5, 0.0, 1000.0) for i in range(120)]
    t0 = datetime(2026, 6, 14, 6, 0, tzinfo=timezone.utc)  # 12:00 BST Sunday
    assert is_dse_market_open(t0)
    store.save_market_snapshot(q, {}, t0.isoformat(), now_bst=t0)
    assert store.load_market_snapshot(now_bst=t0 + timedelta(minutes=10))[1] is False  # live TTL (3m) applies in UTC too
    (tmp_path / "mem/market/snapshot_cache.json").write_text('{"cached_at": "2026-06-14T12:00:00", "quotes": []}')
    store.load_market_snapshot(now_bst=t0 + timedelta(minutes=10))  # naive stamp must not raise


def test_zero_total_cost_falls_back_to_avg_buy_rate_times_quantity() -> None:
    from dse_ai_trading.cli import _aggregate_holdings

    rows = [
        OSTHolding("A1", "WIN", "A", "x", 100, 100, 100, 10.0, 100.0, 1000.0, 5.0, 0.0, 0.0),
        OSTHolding("A1", "MID", "A", "x", 100, 100, 100, 10.0, 10.0, 1000.0, 5.0, 0.0, 0.0),
        OSTHolding("B2", "EIL", "A", "x", 500, 500, 500, 40.0, 40.0, 0.0, 100.0, 0.0, 0.0),
    ]
    assert {h.ticker: h.portion_pct for h in _aggregate_holdings(rows)}["EIL"] == pytest.approx(50.0, abs=0.01)
