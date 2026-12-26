import json
from contextlib import nullcontext
from datetime import UTC, datetime

import pytest

from dse_ai_trading import chart_runs
from dse_ai_trading.adapters import ost_charts as ost
from dse_ai_trading.adapters.ost_ecosoft import OST_BASE_URL
from dse_ai_trading.cli import main
from dse_ai_trading.core.backtest import classify_regime_point
from dse_ai_trading.core.chart_patterns import (
    Bar,
    analyze_window,
    breakout,
    candles,
    fibonacci,
)
from dse_ai_trading.storage.memory import MemoryStore


def test_matrix_and_calendar_boundaries():
    assert set(ost.VIEWS) == {
        "1m-1d",
        "1m-5d",
        "5m-5d",
        "5m-1mo",
        "15m-1mo",
        "15m-3mo",
        "1h-3mo",
        "1h-6mo",
        "1D-1mo",
        "1D-6mo",
        "1D-1y",
        "1D-2y",
        "1D-5y",
        "1W-2y",
        "1W-5y",
        "1W-10y",
        "1M-5y",
        "1M-10y",
    }
    last = int(datetime(2024, 3, 31, 10, tzinfo=UTC).timestamp())
    assert datetime.fromtimestamp(ost.window_start(last, "1mo"), UTC).date().isoformat() == "2024-02-29"
    assert ost.window_start(last, "1d") == last - 36000


def test_chart_route_is_read_only():
    assert ost.allowed(OST_BASE_URL + "/core/api/v1/Ta/history?symbol=GP", "GET")
    for path in ["/core/api/v1/Order/Buy", "/Portfolio", "/Scripts/../Order", "/Content/%2f../Order"]:
        assert not ost.allowed(OST_BASE_URL + path, "GET")
    assert not ost.allowed(OST_BASE_URL + "/Analysis", "POST")
    assert not ost.allowed("https://example.net/Scripts/x", "GET")


def test_widget_requires_matching_symbol_interval_and_loaded_bars():
    snap = {
        "ready": True,
        "symbol": "DSE:GP",
        "resolution": "5",
        "range": {"from": 0, "to": 1500},
        "rows": [[i * 300, 9, 10, 8, 9, 12] for i in range(5)],
    }
    assert len(ost.visible_bars(snap, "GP", "5", 0)) == 5
    for changed in [
        {"ready": False},
        {"symbol": "DSE:EIL"},
        {"resolution": "1"},
        {"range": {"from": 0, "to": 900}},
    ]:
        with pytest.raises(ValueError):
            ost.visible_bars({**snap, **changed}, "GP", "5", 0)
    with pytest.raises(ValueError, match="spacing"):
        ost.visible_bars({**snap, "resolution": "1"}, "GP", "1", 0)


def test_price_must_clear_prior_high():
    for price in (99.5, 100, 100.1):
        regime = classify_regime_point(
            close=price, prior_52w_high=100, sma20=95, sma50=91, sma200=80, rsi=60, ret6_pct=4, ext20_pct=5
        )
        assert (regime.value == "BASE_BREAKOUT") == (price > 100)


def test_confirmation_retest_failure_and_unfinished_bar():
    base = [Bar(i, 98, 100, 97, 99, 100) for i in range(55)]
    spike = Bar(55, 99, 104, 98, 103, 160)
    hold = Bar(56, 103, 106, 102, 105, 100)
    retest = Bar(57, 101, 104, 100, 103, 100)
    fail = Bar(58, 102, 103, 97, 98, 100)
    assert breakout(base)["state"] == "approaching resistance"
    assert breakout([*base, spike])["state"] == "volume breakout"
    assert breakout([*base, spike._replace(volume=90), hold])["state"] == "close above resistance"
    assert breakout([*base, spike, hold])["state"] == "confirmed breakout"
    assert breakout([*base, spike, hold, retest])["state"] == "successful retest"
    assert breakout([*base, spike, hold, retest, fail])["state"] == "failed breakout"
    assert breakout([*base, spike, hold._replace(close=100), retest])["state"] == "volume breakout"
    assert (
        breakout([*base, spike, hold, retest, fail, spike._replace(time=59)])["state"]
        == "reclaim after failure"
    )
    assert (
        breakout([*base, spike, hold, retest, hold._replace(time=58)])["state"] == "continuation after retest"
    )
    assert analyze_window([*base, spike, hold])["breakout"]["state"] == "volume breakout"
    assert analyze_window([*base, spike, hold])["support"] == 97
    with pytest.raises(ValueError):
        analyze_window([*base, base[-1]])


def test_candle_geometry_swing_direction_and_flow():
    a, b, c = Bar(1, 9, 10, 8, 9, 1), Bar(2, 10, 12, 8, 9, 1), Bar(3, 8, 11, 8, 11, 1)
    assert "bullish engulfing" in candles([a, b, c])
    assert "hammer shape" in candles([a, b, Bar(3, 10, 11, 6, 11, 1)])
    assert "doji" in candles([b, c, a])
    assert fibonacci([a, b, c])["retracement"]["0.5"] == 10
    assert fibonacci([Bar(1, 10, 14, 8, 9, 1), Bar(2, 8, 10, 6, 9, 1)])["extension"]["1.272"] < 6
    up = [Bar(i, i, i + 1, i, i + 1, 100) for i in range(1, 25)]
    assert analyze_window(up)["flow"] == "possible accumulation"
    down = [Bar(i, 30 - i, 30 - i, 29 - i, 29 - i, 100) for i in range(1, 25)]
    assert analyze_window(down)["flow"] == "possible distribution"


@pytest.fixture
def browser(monkeypatch):
    def raw(page, ticker, key):
        bars = [Bar(i, 9, 10, 8, 9, 500) for i in range(30)]
        return png(key), bars, {"partial": key == "1W-10y"}

    def png(text):
        return b"\x89PNG\r\n\x1a\n" + text.encode() + b"IEND\xaeB`\x82"

    monkeypatch.setattr(ost.OSTClient, "from_env", lambda: object())
    monkeypatch.setattr(ost, "chart_page", lambda _: nullcontext(object()))
    monkeypatch.setattr(ost, "select_chart", lambda *_: None)
    monkeypatch.setattr(ost, "set_interval", lambda *_: None)
    monkeypatch.setattr(ost, "capture_raw", raw)
    monkeypatch.setattr(ost, "annotate", lambda *_: png("marked"))


def test_cli_review_history_integrity_and_coverage(browser, tmp_path, capsys):
    args = ["--memory-dir", str(tmp_path)]
    store = MemoryStore(tmp_path)
    assert main([*args, "memory", "GP"]) == 0
    assert json.loads(capsys.readouterr().out)["charts"] == {}
    assert not store.ticker_dir("GP").exists()
    assert main([*args, "charts", "gp"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["complete"] == 17 and "1W-10y" in summary["gaps"]
    assert "not fully covered" in summary["gaps"]["1W-10y"]
    folder = (store.ticker_dir("GP") / summary["manifest"]).parent
    assert len(list(folder.glob("*.png"))) == 36
    data = json.loads((folder / "review-template.json").read_text())
    data.update(conclusion="wait", conflicts="mixed", invalidation="below 8")
    for item in data["views"].values():
        item.update(visual="sideways", verification="range verified", assessment="none")
    for change in [{"ticker": "EIL"}, {"run": "../other"}, {"views": {}}, {"conclusion": " "}]:
        with pytest.raises(ValueError):
            chart_runs.review(store, "GP", {**data, **change})
    shot = folder / "1D-5y-raw.png"
    original = shot.read_bytes()
    shot.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="mismatch"):
        chart_runs.review(store, "GP", data)
    shot.write_bytes(original)
    bars = folder / "1D-5y.json"
    original_rows = bars.read_bytes()
    bars.write_bytes(b"[]")
    with pytest.raises(ValueError, match="candle evidence mismatch"):
        chart_runs.review(store, "GP", data)
    bars.write_bytes(original_rows)
    notes = tmp_path / "notes.json"
    notes.write_text(json.dumps(data))
    assert main([*args, "chart-review", "GP", str(notes)]) == 0
    assert json.loads(capsys.readouterr().out)["conclusion"] == "wait"
    with pytest.raises(ValueError, match="already reviewed"):
        chart_runs.review(store, "GP", data)
    assert main([*args, "charts", "GP", "--view", "1D-5y"]) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["run"] != summary["run"] and shot.read_bytes() == original
    assert main([*args, "memory", "GP"]) == 0
    memory = json.loads(capsys.readouterr().out)["charts"]
    assert memory["latest_review"]["conclusion"] == "wait"
    assert memory["latest_capture"]["run"] == second["run"]
    assert [x["event"] for x in store.read_journal("GP")] == ["chart_capture", "chart_review", "chart_capture"]


def test_gaps_preserve_raw_and_never_log_session(browser, monkeypatch, tmp_path):
    def fail(*args):
        raise RuntimeError("sensitive browser details")

    monkeypatch.setattr(ost, "annotate", fail)
    store = MemoryStore(tmp_path)
    result = chart_runs.capture(store, "KAY&QUE", ["1D-1y"])
    assert result["complete"] == 0 and result["visual_review"] == "pending"
    manifest = (store.ticker_dir("KAY&QUE") / result["manifest"]).read_text()
    assert "sensitive" not in manifest and "1D-1y-raw.png" in manifest
    monkeypatch.setattr(ost.OSTClient, "from_env", lambda: None)
    assert main(["--memory-dir", str(tmp_path), "charts", "GP"]) == 1
    assert chart_runs.inventory(store, "GP")["latest_capture"]["visual_review"] == "unavailable"
