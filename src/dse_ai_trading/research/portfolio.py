"""Separate model allocations and read-only personal portfolio risk."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import math

import numpy as np
import pandas as pd

from ..storage.memory import MemoryStore
from .inputs import load_daily


def allocate(candidates: list[dict]) -> list[dict]:
    """Equal tranches up to 10% per company, 35% aggregate banks. Keep unused cash."""
    result = []
    bank = used = 0.0
    for c in sorted(candidates, key=lambda x: (-(x.get("allocation_score", x["score"]) or 0), x["ticker"])):
        if not c["eligible"] or c["quality"] != "VERIFIED" or any(p["ticker"] == c["ticker"] for p in result):
            continue
        weight = min(10.0, 100.0 - used)
        if c["sector"] == "Bank":
            weight = min(weight, 35.0 - bank)
            bank += weight
        if weight > 0:
            result.append(dict(ticker=c["ticker"], price=c["price"], weight_pct=weight))
            used += weight
    return result


def actual_weights(store: MemoryStore) -> dict[str, float]:
    weights = {}
    for sym in store.list_tickers():
        p = store.load_position(sym)
        if p and p.sold_fraction < 1:
            if p.portfolio_weight_pct is None:
                raise ValueError(f"{sym} has no portfolio weight. Reconcile holdings first.")
            if p.portfolio_weight_pct > 0:
                weights[sym] = p.portfolio_weight_pct
    return weights


def risk(workdir: Path, day: pd.Timestamp, weights: dict[str, float], sectors: dict[str, str]) -> dict:
    if any(not math.isfinite(w) or w <= 0 for w in weights.values()) or sum(weights.values()) > 100.01:
        raise ValueError("Portfolio weights must be positive and total at most 100%")
    sector_weights = defaultdict(float)
    for sym, weight in weights.items():
        sector_weights[sectors.get(sym, "Unknown")] += weight
    result: dict = dict(
        sector_weights=dict(sector_weights),
        unallocated_pct=round(max(0.0, 100 - sum(weights.values())), 2),
        banking_cap="FAIL"
        if sector_weights["Bank"] > 35
        else "UNKNOWN"
        if sector_weights["Unknown"]
        else "PASS",
    )
    if not weights:
        return result
    series = {}
    for sym in [*weights, "DSEX"]:
        df = load_daily(workdir, sym, day)
        if df is None or df.empty:
            result["warning"] = f"Missing history for {sym}. Risk estimates withheld."
            return result
        series[sym] = df["close"]
    returns = pd.DataFrame(series).loc["2024-02-01":].pct_change(fill_method=None).dropna()
    if len(returns) < 15:
        result["warning"] = "Too few overlapping sessions for a risk estimate"
        return result
    stocks = returns[list(weights)]
    daily = stocks.to_numpy(dtype=float) @ (np.array(list(weights.values())) / 100)
    index = returns["DSEX"].to_numpy(dtype=float)
    curve = np.cumprod(np.r_[1.0, 1 + daily])
    corr = stocks.corr().to_numpy()[np.triu_indices(len(weights), 1)]
    result.update(
        sessions=len(daily),
        price_return_pct=round(float(curve[-1] - 1) * 100, 2),
        max_drawdown_pct=round(float(np.min(curve / np.maximum.accumulate(curve) - 1)) * 100, 2),
        beta=round(float(np.cov(index, daily)[0, 1] / np.var(index, ddof=1)), 3) if np.var(index) else None,
        mean_correlation=round(float(corr.mean()), 3) if len(corr) and np.isfinite(corr).all() else None,
    )
    return result
