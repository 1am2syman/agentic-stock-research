import pandas as pd
import pytest

from dse_ai_trading.research.edge.phase4 import Costs, Replay, mature


def market(closes, regime="rising"):
    days = pd.date_range("2026-01-01", periods=len(closes))
    frame = pd.DataFrame(
        {
            "date": days,
            "ticker": "X",
            "regime": regime,
            "open": 100.0,
            "high": 110.0,
            "low": 89.0,
            "close": closes,
            "volume": 100000,
            "atr": 2.0,
            "resistance": 103.0,
            "ac": True,
            "cr": True,
            "value": 30000000,
            "score": 1.0,
        }
    )
    return Replay(frame, frame.iloc[:1], days, days)


def test_commission_and_calendar():
    c = Costs(0)
    assert c.net(100, 100 * 1.004 / 0.996) == pytest.approx(0)
    days = pd.to_datetime(["2026-12-24", "2026-12-27", "2026-12-29"])
    assert mature(days, days[0], 2) == days[2]
    assert pd.isna(mature(days, days[1], 2))
    with pytest.raises(ValueError):
        Costs(sale=0)


def test_stop_waits_then_proceeds_wait_again():
    m = market([100, 90, 100, 100, 100, 100])
    trades, path, _ = m.run("rank", Costs())
    assert trades.iloc[0]["exit"] == m.days[3]
    assert trades.iloc[0].blocked == 1
    assert path.cash[2] == path.cash[4] < path.cash[5]
    assert path.unsettled[3] == pytest.approx(trades.proceeds[0])
    assert path.equity[5] == pytest.approx(1e6 + trades.proceeds[0] - trades.paid[0])
    assert m.run("rank", Costs(cash=0))[1].cash[3] == path.cash[5]


def test_resistance_half_and_final_sale():
    m = market([100, 104, 104, 99, 99, 99])
    t = m.run("resistance", Costs())[0].iloc[0]
    assert t.partial == m.days[3] and t["exit"] == m.days[4]
    assert t.net == pytest.approx(Costs().net(100, 100))
    assert pd.isna(m.run("partial", Costs())[0].partial[0])


def test_regime_and_missing_future_session():
    m = market([100, 90, 100], "falling")
    assert not m.run("regime", Costs())[2]
    assert m.run("rank", Costs())[2][0]["order"] == "stop"
    assert market([100, 100], "mixed").run("regime", Costs())[2][0]["paid"] <= 100000
