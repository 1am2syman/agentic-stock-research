"""Tests for CLI commands (`enrich`, `critique`, `shareholding`, `memory`, `position`) and TradingView pagination."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from dse_ai_trading.adapters.tradingview import TV_COLUMNS, fetch_market_snapshot
from dse_ai_trading.cli import main
from dse_ai_trading.contracts import OHLCVBar
from dse_ai_trading.storage.memory import MemoryStore


def test_cli_enrich_critique_shareholding_memory_and_position_validation(tmp_path: Path, capsys) -> None:
    mem = tmp_path / "memory"

    # Read-only `memory NONEXISTENT` must return 0 and NOT create ANY directory (N06)
    rc = main(["--memory-dir", str(mem), "memory", "NONEXISTENT"])
    assert rc == 0
    assert not mem.exists()
    out = json.loads(capsys.readouterr().out)
    assert out["ohlcv_1d_bars"] == 0

    # `position` with sold_fraction > 0 and no realized_price must fail with exit code 2
    rc_bad_pos = main(["--memory-dir", str(mem), "position", "EIL", "--avg-cost", "34.31", "--sold-fraction", "0.5"])
    assert rc_bad_pos == 2
    assert "realized_sell_price" in capsys.readouterr().err

    # Half-specified discovery (--category without --finding) must fail with exit code 2 (MINOR-R2-1)
    rc_half = main(["--memory-dir", str(mem), "enrich", "BRACBANK", "--category", "npl", "--source", "PDF"])
    assert rc_half == 2
    assert "--category and --finding" in capsys.readouterr().err

    # Full structured `enrich` including all narrative notes & BB circular bank fields
    rc_enr = main([
        "--memory-dir", str(mem),
        "enrich", "BRACBANK",
        "--company-name", "BRAC Bank PLC",
        "--sector", "Bank",
        "--sub-sector", "Conventional Banks",
        "--market-category", "A",
        "--period", "2026-Q3",
        "--audited-eps", "9.12",
        "--ttm-eps", "10.30",
        "--bank-npl", "3.15",
        "--bank-provision-shortfall", "false",
        "--bank-crar-adequate", "true",
        "--bank-paid-up-cr", "2400",
        "--core-operating-note", "Strong SME & retail NIM expansion.",
        "--verdict", "CLEAN_COMPOUNDER",
        "--category", "npl",
        "--finding", "Consolidated NPL at 3.15%, well under BB 10% limit",
        "--source", "LankaBD Q3 2026 PDF p.12",
        "--impact", "bullish",
    ])
    assert rc_enr == 0
    enr_out = json.loads(capsys.readouterr().out)
    assert enr_out["structured_updated"] is True
    assert enr_out["discovery_added"] is True
    assert enr_out["latest_filing_period"] == "2026-Q3"

    store = MemoryStore(mem)
    led = store.load_forensic("BRACBANK")
    assert led is not None
    assert led.bank_npl_pct == 3.15
    assert led.bank_paid_up_capital_cr == 2400.0
    assert led.core_operating_note == "Strong SME & retail NIM expansion."

    # `shareholding` rejects bad sum with exit code 2, accepts valid ~100% sum
    rc_bad_sh = main(["--memory-dir", str(mem), "shareholding", "BRACBANK", "--date", "2026-11-30", "--sponsor", "46.0", "--inst", "19.0", "--public", "3.0"])
    assert rc_bad_sh == 2
    capsys.readouterr()

    rc_sh = main([
        "--memory-dir", str(mem),
        "shareholding", "BRACBANK",
        "--date", "2026-11-30",
        "--sponsor", "46.17",
        "--inst", "19.40",
        "--foreign", "31.10",
        "--public", "3.33",
    ])
    assert rc_sh == 0
    sh_out = json.loads(capsys.readouterr().out)
    assert sh_out["total_months"] == 1
    assert sh_out["latest"]["institute_pct"] == 19.40

    # `critique` subcommand audits 51-bar vs full-history ADX distortion & proposed stop/targets
    cur = date(2024, 1, 1)
    bars: list[OHLCVBar] = []
    closes = [30.0] * 260 + [32.0, 35.0, 36.1, 38.4, 40.4, 42.2]
    for i, c in enumerate(closes):
        while cur.weekday() in (4, 5):
            cur += timedelta(days=1)
        prev = closes[i - 1] if i > 0 else c
        bars.append(OHLCVBar(cur.isoformat(), prev, max(c, prev) * 1.015, min(c, prev) * 0.985, c, 2_000_000.0 if i >= 260 else 200_000.0))
        cur += timedelta(days=1)
    store.merge_ohlcv_1d("EIL", bars)
    rc_crit = main([
        "--memory-dir", str(mem),
        "critique", "EIL",
        "--window", "51",
        "--entry-price", "34.31",
        "--reference-price", "41.60",
        "--sold-fraction", "0.50",
        "--proposed-stop", "41.5",
        "--proposed-targets", "44.5,47.0",
    ])
    assert rc_crit == 0
    crit = json.loads(capsys.readouterr().out)
    assert crit["short_window_bars"] == 51
    assert crit["full_history_bars"] == len(bars)
    assert "adx_14" in crit["indicator_comparison"]
    assert "rolling_6d_momentum" in crit
    assert crit["proposed_stop_audit"]["whipsaw_risk"].startswith("HIGH")
    assert crit["proposed_stop_audit"]["marginal_return_risked_vs_structural_stop_pct"] is not None

    # MAJOR-R3-2 & Astra Sec 6: critique input validation, already-breached stop, and historical leakage block
    assert main(["--memory-dir", str(mem), "critique", "EIL", "--window", "0"]) == 2
    capsys.readouterr()
    assert main(["--memory-dir", str(mem), "critique", "EIL", "--as-of", "not-a-date"]) == 2
    capsys.readouterr()
    # Stop above reference price -> INVALID_OR_ALREADY_BREACHED
    rc_inv = main(["--memory-dir", str(mem), "critique", "EIL", "--reference-price", "40.0", "--proposed-stop", "41.0"])
    assert rc_inv == 0
    crit_inv = json.loads(capsys.readouterr().out)
    assert crit_inv["proposed_stop_audit"]["whipsaw_risk"].startswith("INVALID_OR_ALREADY_BREACHED")

    # Historical --as-of MUST block unpublished filings between quarter-end and release date (M4-17A!)
    store.upsert_forensic_fields(
        "EIL", company_name="Express Insurance", sector="Insurance", sub_sector="General Insurance",
        market_category="B", latest_filing_period="2026-Q3", filing_published_date="2026-10-28",
        audited_eps=1.18, ttm_eps=1.24, source="Q3 PDF (28 Oct 2026)",
    )
    as_of_old = bars[255].date
    rc_hist = main(["--memory-dir", str(mem), "critique", "EIL", "--as-of", as_of_old, "--proposed-targets", "50.0"])
    assert rc_hist == 0
    crit_hist = json.loads(capsys.readouterr().out)
    assert crit_hist["historical_forensic_leak_blocked"] is True
    assert crit_hist["regulatory_context"]["statutory_margin_ceiling"] is None
    assert crit_hist["proposed_targets_audit"][0]["above_statutory_margin_ceiling"] is None  # tri-state None when unverifiable (M4-17C)

    # M4-17B: Reject invalid --sold-fraction (nan, inf, -1, 1.5) and empty --proposed-targets ',,'
    for bad_sf in ("nan", "inf", "-1", "1.5"):
        assert main(["--memory-dir", str(mem), "critique", "EIL", "--entry-price", "34.31", "--proposed-stop", "40.40", "--sold-fraction", bad_sf]) == 2
        capsys.readouterr()
    assert main(["--memory-dir", str(mem), "critique", "EIL", "--proposed-targets", ",,"]) == 2
    capsys.readouterr()

    # N4-05: --read-only combined with --save or --persist-plan MUST exit 2
    assert main(["--memory-dir", str(mem), "analyze", "EIL", "--read-only", "--save"]) == 2
    capsys.readouterr()
    assert main(["--memory-dir", str(mem), "analyze", "EIL", "--read-only", "--persist-plan"]) == 2
    capsys.readouterr()

    # M4-17C: critique forwards going_concern_qualified / operations_suspended & supports --alternative-stop + agreement_scorecard
    rc_alt = main([
        "--memory-dir", str(mem), "critique", "EIL",
        "--entry-price", "34.31", "--reference-price", "41.60", "--sold-fraction", "0.50",
        "--proposed-stop", "40.40", "--alternative-stop", "39.50", "--claim-52w-high", "41.00",
        "--proposed-targets", "44.5,47.0,50.0",
    ])
    assert rc_alt == 0
    crit_alt = json.loads(capsys.readouterr().out)
    assert crit_alt["proposed_stop_audit"]["marginal_return_risked_vs_alternative_stop_pct"] == 1.31
    assert "agreement_scorecard" in crit_alt and "overall_pct" in crit_alt["agreement_scorecard"]

    # `enrich` regressive period must exit 2 cleanly (no uncaught traceback)
    rc_reg = main(["--memory-dir", str(mem), "enrich", "BRACBANK", "--period", "2024-Q1", "--audited-eps", "5.0", "--source", "Old Q1 PDF"])
    assert rc_reg == 2
    assert "Refused regressive" in capsys.readouterr().err


def test_tradingview_snapshot_paginates_deduplicates_and_orders_deterministically() -> None:
    def _row(idx: int) -> dict:
        vals = [None] * len(TV_COLUMNS)
        vals[0] = f"SYM{idx:04d}"
        vals[1] = f"Company {idx}"
        vals[2] = 50.0  # close
        vals[3] = 49.0  # open
        vals[4] = 51.0  # high
        vals[5] = 48.5  # low
        vals[6] = 1.5   # change
        vals[7] = 100_000.0  # volume
        return {"s": f"DSEBD:SYM{idx:04d}", "d": vals}

    calls: list[dict] = []

    def fake_tv_post(payload: dict, timeout: int = 15) -> dict:
        calls.append(payload)
        if "tickers" in payload.get("symbols", {}):
            return {"data": [{"s": "DSEBD:DSEX", "d": ["DSEX", 5654.0, 5680.0, 5690.0, 5640.0, -0.5]}]}
        lo, hi = payload["range"]
        if lo == 0:
            return {"totalCount": 620, "data": [_row(i) for i in range(500)]}
        # Include 1 duplicate symbol across page boundary to verify deduplication (N08)
        return {"totalCount": 620, "data": [_row(499)] + [_row(i) for i in range(500, 620)]}

    with patch("dse_ai_trading.adapters.tradingview._tv_post", side_effect=fake_tv_post):
        quotes, indices, _ = fetch_market_snapshot()

    assert len(quotes) == 620
    assert quotes[0].ticker == "SYM0000" and quotes[-1].ticker == "SYM0619"
    assert indices["DSEX"]["close"] == 5654.0
    assert len(calls) == 3
