"""Descriptive sampling uncertainty for overlapping historical strategy observations."""

from pathlib import Path
import math

import numpy as np
import pandas as pd
from scipy.stats import ttest_1samp

from ..core.backtest import LOW_SAMPLE_THRESHOLD
from ..core.costs import DSE_ROUND_TRIP_COST_PCT


def evidence(reports: Path) -> dict[str, str]:
    rows = {}
    for filename, column, label in [
        ("bt1_dividend_yield", "alpha_pct", "Income excess return"),
        ("bt2_quality_trend", "alpha_pct", "Growth excess return"),
        ("bt3_range_trading", "net_ret_pct", "Range net return"),
        ("bt4_breakout", "net_ret_pct", "Breakout net return"),
        ("bt5_post_dividend_events", "alpha_20d", "Post-dividend 20-session excess return"),
        ("bt5b_event_curve", "net", "Post-dividend day 5 to 30"),
    ]:
        frame = pd.read_csv(reports / (filename + ".csv"))
        if column == "net":
            frame["net"] = (frame["p_t29"] / frame["p_t4"] - 1) * 100 - DSE_ROUND_TRIP_COST_PCT
            frame["alpha"] = frame["net"] - (frame["dsex_t29"] / frame["dsex_t4"] - 1) * 100
            for name, group in [
                ("All", frame),
                ("DSEX above average", frame.loc[frame["dsex_bull_t5"].eq(True)]),
            ]:
                for field in ("net", "alpha"):
                    rows[f"{label}, {name}, {field}"] = group[field]
        else:
            rows[label] = frame[column]
            rows[label + ", post-floor"] = frame.loc[frame["regime"].eq("Post-Floor"), column]
    out = {}
    for name, sample in rows.items():
        values = sample.dropna().to_numpy(dtype=float)
        values = values[np.isfinite(values)]
        n = len(values)
        if not n:
            out[name] = "No observations"
            continue
        text = f"n={n}, mean {values.mean():+.2f}%, median {np.median(values):+.2f}%"
        if n >= 3 and values.std() > 0:
            t, p = np.asarray(ttest_1samp(values, 0), dtype=float).tolist()
            if math.isfinite(t) and math.isfinite(p):
                text += f", t={t:.2f}, p={p:.4g}"
        if n < LOW_SAMPLE_THRESHOLD:
            text += " (small sample)"
        out[name] = text
    out["Sampling"] = (
        "One-sample tests against zero are descriptive. Overlapping events and multiple comparisons limit inference."
    )
    return out
