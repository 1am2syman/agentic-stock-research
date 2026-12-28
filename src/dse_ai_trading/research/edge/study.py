"""Expanding annual selection, followed by one continuous cash account."""

from statistics import NormalDist

import numpy as np
import pandas as pd

from .events import describe
from .execution import RULES, SETUPS, Market, levels


def rank(trades, cutoff):
    net = pd.Series(
        np.array([t["net"] for t in trades if t["exit"] <= cutoff], dtype=float),
        index=[t["signal"].to_period("M") for t in trades if t["exit"] <= cutoff],
        dtype=float,
    )
    months = net.groupby(level=0).size()
    if len(net) < 50 or len(months) < 12:
        return len(net), len(months), None, None
    residual = (net - net.mean()).groupby(level=0).sum()
    se = np.linalg.norm(residual) / len(net) * np.sqrt(len(months) / (len(months) - 1))
    return (
        len(net),
        len(months),
        float(net.mean()),
        float(net.mean() - NormalDist().inv_cdf(1 - 0.025 / len(RULES)) * se),
    )


def selection(market, output):
    days = market.days
    years = sorted(set(days.year))
    dates = {y: days[days.year < y][-1] for y in years if (days.year < y).sum() >= 700}
    dates[years[-1] + 1] = days[-1]
    winners, scores, rows = {}, {}, []
    for rule in RULES:
        trades, _, _ = market.simulate(dict.fromkeys(years, rule))
        for year, cutoff in dates.items():
            n, m, mean, lower = rank(trades, cutoff)
            rows.append((year, cutoff, rule, n, m, mean, lower))
            if lower is not None and lower > scores.get(year, -np.inf):
                scores[year] = lower
                winners[year] = rule
    pd.DataFrame(
        rows,
        columns=[
            "test_year",
            "trained_through",
            "rule",
            "n",
            "months",
            "mean",
            "adjusted_lower",
        ],
    ).to_csv(output / "ranking.csv", index=False)
    candidate = winners.pop(years[-1] + 1, None)
    schedule = {int(y): winners.get(y) for y in dates if y <= years[-1]}
    return schedule, candidate, scores.get(years[-1] + 1)


def verify(trades, alternate):
    if alternate is None:
        return
    reference = alternate[0].set_index(["ticker", "date"]).open
    for t in trades:

        def price(day, ticker=t["ticker"]):
            return reference.get((ticker, day), np.nan)

        entry = price(t["entry"])
        exit_price = price(t["exit"])
        half = t["qty"] // 2 if t["partial_price"] else 0
        proceeds = (t["qty"] - half) * exit_price
        drift = abs(t["price"] / entry * exit_price / t["exit_price"] - 1)
        if half:
            sale = price(t["partial_date"])
            proceeds += half * sale
            drift = np.maximum(
                drift, abs(t["price"] / entry * sale / t["partial_price"] - 1)
            )
        t.update(
            scale_drift=100 * drift,
            consistent=bool(drift <= 0.02),
            alternate_net=100 * (proceeds / (entry * t["qty"]) * 0.9975 / 1.0025 - 1),
        )


def metrics(ledger, curve, independent):
    n = len(ledger)
    stats = {
        "trades": n,
        "drawdown": float(-curve.drawdown.min()) if len(curve) else 0.0,
        "return_pct": float((curve.equity.iloc[-1] / 1e6 - 1) * 100)
        if len(curve)
        else 0.0,
    }
    if not n:
        return stats, {"Completed trades": False}
    net = ledger.net
    months = ledger.groupby(ledger.signal.dt.to_period("M")).net.agg(["sum", "size"])
    sample = np.random.default_rng(42).integers(len(months), size=(10000, len(months)))
    means = months["sum"].to_numpy()[sample].sum(1) / months["size"].to_numpy()[
        sample
    ].sum(1)
    annual = curve.groupby(curve.date.dt.year).equity.last()
    yearly = annual / annual.shift(fill_value=1e6) - 1
    profit, loss = net[net > 0].sum(), -net[net < 0].sum()
    stats.update(
        mean=float(net.mean()),
        stress=float(ledger.stress.mean()),
        win=float((net > 0).mean() * 100),
        dates=int(ledger.signal.nunique()),
        months=len(months),
        lower=float(np.quantile(means, 0.025)),
        upper=float(np.quantile(means, 0.975)),
        pf=float(profit / loss) if loss else None,
        trimmed=float(net.sort_values().iloc[:-5].mean()) if n > 5 else None,
        positive_years=float((yearly > 0).mean() * 100),
        years=len(yearly),
        verified=0,
    )
    if independent:
        stats["verified"] = int(ledger.consistent.sum())
        if stats["verified"]:
            stats["checked_mean"] = float(net[ledger.consistent].mean())
            stats["alternate_mean"] = float(
                ledger.alternate_net[ledger.consistent].mean()
            )
    checks = {
        "150 trades": n >= 150,
        "75 signal dates": stats["dates"] >= 75,
        "Average ≥ 1%": stats["mean"] >= 1,
        "Profit factor ≥ 1.5": bool(profit > 0 and profit >= 1.5 * loss),
        "Drawdown ≤ 12%": stats["drawdown"] <= 12,
        "70% positive years": stats["positive_years"] >= 70,
        "Positive at 1% costs": stats["stress"] > 0,
        "Positive lower bound": stats["months"] >= 12 and stats["lower"] > 0,
        "Positive without best five": n > 5 and stats["trimmed"] > 0,
        "All trades corroborated": stats["verified"] == n
        and stats.get("alternate_mean", 0) > 0,
    }
    return stats, checks


def screen(features, profiles, rule, day, mapping):
    setup, policy = rule.split("/") if rule else ("", "fixed")
    rows = []
    groups = profiles[profiles.sessions == 10].set_index(["ticker", "setup"])
    for r in features[features.date == day].itertuples():
        active = r.eligible and r.value >= 7e6
        matches = [s for s in SETUPS if getattr(r, s)] if active else []
        chosen = setup if setup in matches else next(iter(matches), "all")
        stop, target = levels(policy, r.close, r.atr, r.support, r.resistance)
        label = "Insufficient evidence"
        if active:
            label = "No setup"
            if r.close < r.support or (r.rvol >= 3 and r.close < r.open):
                label = "Exit warning"
            elif setup in matches:
                label = "Paper match"
            elif matches:
                label = chosen.replace("_", " ").title()
            elif abs(r.close / r.resistance - 1) < 0.02:
                label = "Near resistance"
            elif abs(r.close / r.support - 1) < 0.02:
                label = "Near support"
        row = {
            "ticker": r.ticker,
            "sector": r.sector,
            "regime": r.regime,
            "state": label,
            "matches": ",".join(matches),
            "close": r.close,
            "support": r.support,
            "resistance": r.resistance,
            "rvol": r.rvol,
            "turnover": r.value,
            "low_entry": r.close * 0.97,
            "high_entry": r.close * 1.03,
            "stop": stop if policy != "time" else None,
            "target": target
            if policy in ("fixed", "atr", "resistance", "extension", "partial")
            else None,
            "profile": chosen,
            "live_weight": 0,
        }
        if (r.ticker, chosen) in groups.index:
            g = groups.loc[(r.ticker, chosen)]
            row.update(n=int(g.n), hit=100 * g.wins / g.n, horizon_net=g.horizon_net)
        rows.append(row)
    seen = {r["ticker"] for r in rows}
    rows.extend(
        {"ticker": s, "sector": mapping[s], "state": "Missing bar", "live_weight": 0}
        for s in sorted(set(mapping) - seen)
    )
    return pd.DataFrame(rows).sort_values("turnover", ascending=False)


def evaluate(features, index, alternate, mapping, output, frozen):
    market = Market(features, index)
    days = market.days
    if frozen:
        candidate = frozen["rule"]
        if candidate not in RULES:
            raise ValueError("Unknown rule")
        start = days.get_loc(pd.Timestamp(frozen["cutoff"]))
        schedule = dict.fromkeys(map(int, days[start:].year), candidate)
        lower = frozen["adjusted_lower"]
    else:
        schedule, candidate, lower = selection(market, output)
        start = (
            int(days.searchsorted(pd.Timestamp(min(schedule), 1, 1)))
            if schedule
            else len(days)
        )
    trades, curve, opened = market.simulate(schedule, start)
    verify(trades, alternate)
    ledger = (
        pd.DataFrame(trades)
        if trades
        else pd.DataFrame(columns=["signal", "ticker", "entry", "exit", "net"])
    )
    equity = pd.DataFrame(
        curve, columns=["date", "equity", "cash", "slots", "drawdown"]
    )
    ledger.to_csv(output / "trades.csv", index=False)
    equity.to_csv(output / "equity.csv", index=False)
    pd.DataFrame(opened or [], columns=None if opened else ["ticker", "signal"]).to_csv(
        output / "open.csv", index=False
    )
    stats, checks = metrics(ledger, equity, alternate is not None)
    if frozen:
        checks["Historical criteria passed"] = all(frozen["historical_checks"].values())
    else:
        checks["Adjusted discovery bound positive"] = lower is not None and lower > 0
    checks["12 months and 60 prospective trades"] = bool(
        frozen
        and len(trades) >= 60
        and days[-1] >= days[start] + pd.DateOffset(years=1)
    )
    profiles = describe(features, index, output)
    today = screen(features, profiles, candidate, days[-1], mapping)
    today["portfolio"] = today.ticker.map(
        {p["ticker"]: ("Held" if "entry" in p else "Pending") for p in opened}
    ).fillna("")
    today.to_csv(output / "screen.csv", index=False)
    return {
        "rule": candidate,
        "adjusted_lower": lower,
        "schedule": schedule,
        "stats": stats,
        "checks": checks,
        "matched": int((today.state == "Paper match").sum()),
        "open_slots": len(opened),
        "held_matches": int(
            ((today.state == "Paper match") & (today.portfolio == "Held")).sum()
        ),
        "regime": str(features.loc[features.date == days[-1], "regime"].iloc[0]),
        "sessions": len(days),
        "first": str(days[0].date()),
        "alternate": alternate is not None,
    }
