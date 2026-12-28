"""Descriptive event study. Forward labels never enter the signal or selection code."""

import numpy as np
import pandas as pd

from .execution import SETUPS


def describe(features, index, output):
    profiles, cohorts = [], []
    for ticker, group in features.groupby("ticker"):
        g = group.set_index("date").reindex(index.index)
        active = g.eligible.eq(True) & (g.value >= 7e6)
        close = g.close
        entry = g.open.shift(-1)
        high = g.high.shift(-1)
        low = g.low.shift(-1)
        valid = (
            active
            & (high > low)
            & (g.volume.shift(-1) > 0)
            & (entry.div(close).sub(1).abs() <= 0.03)
        )
        measurements = pd.DataFrame(index=g.index)
        for length in (5, 10, 20, 60, 120):
            measurements[f"return_{length}"] = 100 * (close / close.shift(length) - 1)
            measurements[f"volume_{length}"] = g.volume / g.volume.shift().rolling(
                length
            ).mean().replace(0, np.nan)
            measurements[f"width_{length}"] = 100 * (
                g.high.rolling(length).max() / g.low.rolling(length).min() - 1
            )
        measurements["to_resistance"] = 100 * (g.resistance / close - 1)
        measurements["leading_share"] = g.leading.eq(True).astype(float)
        measurements["rising_share"] = g.regime.eq("rising").astype(float)
        masks = {s: g[s].eq(True) for s in SETUPS}
        masks["ordinary"] = ~g[list(SETUPS)].eq(True).any(axis=1)
        masks["breakout"] = close > g.resistance
        masks["support_test"] = (g.low <= g.support * 1.01) & (close >= g.support)
        masks["all"] = active
        prices = np.stack([close.shift(-i).to_numpy() for i in range(1, 31)])
        returns = 100 * (prices / entry.to_numpy() - 1)
        valid_days = (g.volume > 0) & (g.high > g.low)
        observed = np.stack(
            [valid_days.shift(-i, fill_value=False).to_numpy() for i in range(1, 31)]
        )
        for sessions, target in ((5, 5), (10, 10), (15, 15), (30, 25)):
            path = returns[:sessions]
            usable = (
                valid.to_numpy()
                & np.isfinite(path).all(axis=0)
                & observed[:sessions].all(axis=0)
            )
            win = path >= target
            loss = path <= -5

            def first(x):
                return np.where(x.any(axis=0), x.argmax(axis=0) + 1, len(x) + 1)

            up, down = first(win), first(loss)
            outcomes = np.select(
                [up < down, down < up, np.abs(path[-1]) <= 0.5],
                ["winner", "failure", "flat"],
                default="other",
            )
            for name, mask in masks.items():
                take = usable & mask.to_numpy(dtype=bool)
                n = int(take.sum())
                if not n:
                    continue
                p = path[:, take]
                result = outcomes[take]
                hit = up[take][result == "winner"]
                profiles.append(
                    (
                        ticker,
                        name,
                        sessions,
                        target,
                        n,
                        len(hit),
                        int((result == "failure").sum()),
                        int((result == "flat").sum()),
                        np.median(p.max(axis=0)),
                        np.median(p.min(axis=0)),
                        np.median(hit) if len(hit) else np.nan,
                        np.mean(p[-1]) - 0.5,
                        np.median(g.value.to_numpy()[take & (path[-1] < 0)])
                        if (take & (path[-1] < 0)).any()
                        else np.nan,
                        int((take & (prices[2] < g.resistance.to_numpy())).sum())
                        if name == "breakout"
                        else None,
                    )
                )
            for name in ("ordinary", "setups"):
                take = usable & (masks["ordinary"].to_numpy() == (name == "ordinary"))
                if take.any():
                    data = measurements.iloc[take].assign(n=1, outcome=outcomes[take])
                    sums = data.groupby("outcome").sum()
                    counts = data.groupby("outcome").count().add_suffix("_count")
                    cohorts.append(
                        sums.join(counts)
                        .assign(sessions=sessions, sample=name)
                        .reset_index()
                    )
    columns = [
        "ticker",
        "setup",
        "sessions",
        "target",
        "n",
        "wins",
        "failures",
        "flat",
        "median_mfe",
        "median_mae",
        "days_to_target",
        "horizon_net",
        "decline_turnover",
        "rejected_by_day3",
    ]
    profiles = pd.DataFrame(profiles, columns=columns)
    profiles.to_csv(output / "profiles.csv", index=False, float_format="%.5f")
    keys = ["sessions", "sample", "outcome"]
    summary = pd.DataFrame(columns=[*keys, "n"])
    if cohorts:
        summary = pd.concat(cohorts).groupby(keys).sum()
        for col in list(summary):
            if col.endswith("_count"):
                denom = summary.pop(col)
                if col != "n_count":
                    summary[col[:-6]] /= denom.replace(0, np.nan)
        summary = summary.reset_index()
    summary.to_csv(output / "events.csv", index=False, float_format="%.5f")
    return profiles
