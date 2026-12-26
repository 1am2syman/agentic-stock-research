"""Multi-year chart structure, Myopia Gate #2 (true 52-week pre-impulse high), overhead supply, and float churn."""

from __future__ import annotations

import math
from datetime import date, timedelta
from statistics import median
import pandas as pd

from ..contracts import Diagnostic, DiagnosticSeverity, OHLCVBar, StructuralProfile, SupplyZone


def _detect_active_impulse(df: pd.DataFrame) -> tuple[int, int, float, int]:
    """Identify the start and peak indices of any active recent rally impulse.

    Searches the last 10 sessions for the impulse peak high, then walks back up to 12 sessions
    to locate the true breakout base:
    - Skips flat pre-breakout drift days ONLY while cumulative drift from `orig_trough_close` < 3%
      (prevents truncating staircase rallies that advance 2.5-3.9%/day before an ignition bar).
    - Requires `current_close > trough_close * 1.05` so fully round-tripped collapses are not labelled active.
    Returns (impulse_start_idx, peak_idx, gain_pct, session_count).
    """
    n = len(df)
    if n < 10:
        return max(0, n - 1), max(0, n - 1), 0.0, 0

    closes = df["close"].to_numpy(dtype=float)
    highs = df["high"].to_numpy(dtype=float)
    peak_idx = n - 10 + int(highs[-10:].argmax())
    pre_peak = df.iloc[max(0, peak_idx - 12) : peak_idx]
    if pre_peak.empty:
        return peak_idx, peak_idx, 0.0, 0

    orig_trough_idx = max(0, peak_idx - 12) + int(pre_peak["close"].argmin())
    orig_trough_close = closes[orig_trough_idx]
    trough_idx = orig_trough_idx

    # Advance trough_idx past flat pre-ignition drift days ONLY while cumulative move from orig trough < 3%
    if orig_trough_close > 0:
        for k in range(orig_trough_idx + 1, peak_idx):
            prev_c = closes[k - 1]
            cur_c = closes[k]
            if (prev_c / orig_trough_close - 1.0) >= 0.03:
                break
            if prev_c > 0 and (cur_c / prev_c - 1.0) >= 0.04:
                trough_idx = k - 1
                break

    trough_close = closes[trough_idx]
    peak_close = closes[peak_idx]
    peak_high = highs[peak_idx]
    current_close = float(df["close"].iloc[-1])
    if trough_close <= 0:
        return trough_idx, peak_idx, 0.0, 0

    close_gain = (peak_close / trough_close - 1.0) * 100.0
    high_gain = (peak_high / trough_close - 1.0) * 100.0
    sessions = peak_idx - trough_idx
    still_elevated = current_close > trough_close * 1.05
    if still_elevated and (close_gain >= 15.0 or high_gain >= 18.0) and sessions >= 1:
        return trough_idx, peak_idx, round(close_gain if close_gain >= 15.0 else high_gain, 2), sessions
    return n - 1, n - 1, round(close_gain, 2), 0


def _bucket_step(price: float) -> float:
    if price < 20:
        return 1.0
    if price < 80:
        return 2.0
    if price < 250:
        return 5.0
    if price < 600:
        return 10.0
    return 25.0


def _date_52w_slice(df: pd.DataFrame, end_idx: int) -> pd.DataFrame:
    """Return exact calendar 52-week (365-day) slice ending at `end_idx` inclusive."""
    end_dt = date.fromisoformat(str(df.loc[end_idx, "date"])[:10])
    cutoff = (end_dt - timedelta(days=365)).isoformat()
    sub = df.iloc[: end_idx + 1]
    sliced = sub[sub["date"].str.slice(0, 10) >= cutoff]
    return sliced if not sliced.empty else sub.iloc[max(0, end_idx - 251) : end_idx + 1]


def _detect_broken_floor_resistance(pre_df: pd.DataFrame, current_close: float) -> tuple[float, float] | None:
    """Detect a clustered multi-month historical support floor STRICTLY ABOVE current price that broke down."""
    if len(pre_df) < 120:
        return None

    m = pre_df.copy()
    m["ym"] = m["date"].str.slice(0, 7)
    monthly = m.groupby("ym", sort=True).agg(low=("low", "min"), high=("high", "max"), close=("close", "last"))
    if len(monthly) < 6:
        return None

    candidate_lows: list[float] = []
    closes = monthly["close"].tolist()
    lows = monthly["low"].tolist()
    for i in range(len(monthly) - 2):
        lo = float(lows[i])
        if current_close * 1.005 <= lo <= current_close * 1.25:
            future_min = min(closes[i + 1 :])
            if future_min <= lo * 0.85:
                candidate_lows.append(lo)

    if len(candidate_lows) < 2:
        return None

    candidate_lows.sort()
    # Find tightest cluster within 8% band so two unrelated historical lows don't form a fake floor
    best_cluster: list[float] = []
    for i in range(len(candidate_lows)):
        cluster = [x for x in candidate_lows if candidate_lows[i] <= x <= candidate_lows[i] * 1.08]
        if len(cluster) > len(best_cluster):
            best_cluster = cluster
    if len(best_cluster) < 2:
        return None

    zone_low = round(best_cluster[0], 2)
    med_low = float(median(best_cluster))
    zone_high = round(min(best_cluster[-1], zone_low * 1.06, med_low * 1.03), 2)
    if zone_high <= zone_low:
        zone_high = round(zone_low * 1.04, 2)
    if zone_high <= current_close * 1.01:
        return None
    return (zone_low, zone_high)


def compute_structure(
    bars: list[OHLCVBar],
    total_shares: int | None = None,
    sponsor_pct: float | None = None,
    govt_pct: float = 0.0,
) -> StructuralProfile:
    """Compute multi-year structural levels, calendar 52W Myopia Gate #2, overhead supply, and free-float churn."""
    if len(bars) < 20:
        raise ValueError(f"Need at least 20 daily bars for structural analysis; got {len(bars)}")

    diagnostics: list[Diagnostic] = []
    df = pd.DataFrame(
        {
            "date": [b.date for b in bars],
            "open": [b.open for b in bars],
            "high": [b.high for b in bars],
            "low": [b.low for b in bars],
            "close": [b.close for b in bars],
            "volume": [b.volume for b in bars],
        }
    )

    n = len(df)
    current_close = float(df["close"].iloc[-1])

    ath_idx = int(df["high"].argmax())
    ath = bars[ath_idx].high
    ath_date = str(df.loc[ath_idx, "date"])

    # Exact calendar 52-week high (including today for Day-1 breakout detection) AND prior-session 52W high
    w52_slice = _date_52w_slice(df, n - 1)
    r52_idx = int(w52_slice.index[int(w52_slice["high"].argmax())])
    r52_high = bars[r52_idx].high
    r52_date = str(df.loc[r52_idx, "date"])

    prior_52w_slice = _date_52w_slice(df, n - 2) if n >= 2 else w52_slice
    prior_52w_high = float(prior_52w_slice["high"].max())

    # Myopia Gate #2: Detect active impulse & compute true calendar PRE-IMPULSE 52-week high
    imp_idx, peak_idx, imp_gain, imp_sessions = _detect_active_impulse(df)
    imp_vol_mult: float | None = None
    if imp_sessions > 0 and imp_idx >= 5:
        pre_imp_slice = _date_52w_slice(df, imp_idx)
        p52_idx = int(pre_imp_slice.index[int(pre_imp_slice["high"].argmax())])
        p52_high = bars[p52_idx].high
        p52_date = str(df.loc[p52_idx, "date"])
        imp_start_date: str | None = str(df.loc[imp_idx, "date"])
        imp_peak_date: str | None = str(df.loc[peak_idx, "date"])
        imp_peak_high: float | None = round(bars[peak_idx].high, 2)
        if imp_idx >= 20:
            prior_20_avg = float(df.iloc[imp_idx - 20 : imp_idx]["volume"].mean())
            imp_avg_vol = float(df.iloc[imp_idx + 1 : peak_idx + 1]["volume"].mean())
            if prior_20_avg > 0:
                imp_vol_mult = round(imp_avg_vol / prior_20_avg, 2)
    else:
        p52_high = r52_high
        p52_date = r52_date
        imp_start_date = None
        imp_peak_date = None
        imp_peak_high = None

    fake_52w = (
        imp_sessions > 0
        and r52_idx > imp_idx
        and r52_high > p52_high * 1.03
    )
    if fake_52w:
        diagnostics.append(
            Diagnostic(
                code="MYOPIA_FAKE_52W_BREAKOUT",
                severity=DiagnosticSeverity.WARNING,
                message=(
                    f"Rolling 52W high (৳{r52_high:.2f} on {r52_date}) was set inside the active "
                    f"{imp_sessions}-session surge, NOT as prior multi-month resistance. "
                    f"True pre-rally 52W high was ৳{p52_high:.2f} ({p52_date})."
                ),
                remediation="Do not treat a 1-2 day old intraday peak as structural 52-week breakout support.",
            )
        )

    # Free-float calculation accounting for BOTH Sponsor/Director AND locked Government holdings (unrounded denominator)
    free_float_lakh: float | None = None
    free_float_lakh_raw: float | None = None
    rally_churn_pct: float | None = None
    six_session_churn_pct: float | None = None
    today_churn_pct: float | None = None
    locked_pct = (sponsor_pct if sponsor_pct is not None else 0.0) + max(0.0, govt_pct)
    if total_shares and total_shares > 0 and (sponsor_pct is not None or govt_pct > 0.0) and 0.0 <= locked_pct < 100.0:
        free_float_shares = total_shares * (100.0 - locked_pct) / 100.0
        if free_float_shares > 1.0:
            free_float_lakh_raw = free_float_shares / 1e5
            free_float_lakh = round(free_float_lakh_raw, 2)
            today_vol_lakh = float(df["volume"].iloc[-1]) / 1e5
            today_churn_pct = round((today_vol_lakh / free_float_lakh_raw) * 100.0, 2)
            if n >= 6:
                six_vol_lakh = float(df["volume"].iloc[-6:].sum()) / 1e5
                six_session_churn_pct = round((six_vol_lakh / free_float_lakh_raw) * 100.0, 2)
            if imp_sessions > 0:
                rally_vol_lakh = float(df.iloc[imp_idx + 1 : peak_idx + 1]["volume"].sum()) / 1e5
                rally_churn_pct = round((rally_vol_lakh / free_float_lakh_raw) * 100.0, 2)
                if rally_churn_pct >= 50.0:
                    diagnostics.append(
                        Diagnostic(
                            code="EXTREME_FLOAT_CHURN",
                            severity=DiagnosticSeverity.WARNING,
                            message=(
                                f"Active {imp_sessions}-session rally traded {rally_vol_lakh:.1f} lakh shares = {rally_churn_pct:.1f}% "
                                f"of the entire {free_float_lakh:.1f} lakh tradable free float."
                            ),
                            remediation="Expect sharp liquidity evaporation once momentum turns; scale out into strength.",
                        )
                    )

    # Pre-rally historical volume-by-price overhead supply zones (include_lowest=True so first lower boundary is captured)
    pre_history = df.iloc[: imp_idx + 1].copy() if imp_sessions > 0 else df.iloc[:-1].copy()
    step = _bucket_step(current_close)
    overhead_zones: list[SupplyZone] = []
    if not pre_history.empty:
        pre_history["tp"] = (pre_history["high"] + pre_history["low"] + pre_history["close"]) / 3.0
        above_now = pre_history[pre_history["tp"] >= current_close * 0.98]
        if not above_now.empty:
            start_b = math.floor((current_close * 0.98) / step) * step
            end_b = math.ceil(float(above_now["tp"].max()) / step) * step + step
            bins = []
            cur = start_b
            while cur <= end_b + 1e-9:
                bins.append(round(cur, 2))
                cur += step
            if len(bins) >= 2:
                above_now = above_now.copy()
                above_now["bucket"] = pd.cut(above_now["tp"], bins=bins, right=True, include_lowest=True)
                grouped = above_now.groupby("bucket", observed=False).agg(
                    sessions=("close", "count"),
                    vol_lakh=("volume", lambda s: float(s.sum()) / 1e5),
                )
                for interval, row in grouped.iterrows():
                    if not isinstance(interval, pd.Interval):
                        raise TypeError("Expected a price interval")
                    if int(row["sessions"]) > 0 and float(row["vol_lakh"]) > 0:
                        fm = round(float(row["vol_lakh"]) / free_float_lakh_raw, 2) if free_float_lakh_raw else None
                        overhead_zones.append(
                            SupplyZone(
                                low=round(float(interval.left), 2),
                                high=round(float(interval.right), 2),
                                sessions=int(row["sessions"]),
                                volume_lakh=round(float(row["vol_lakh"]), 2),
                                float_multiple=fm,
                            )
                        )

    broken_floor = _detect_broken_floor_resistance(pre_history, current_close)
    if broken_floor:
        diagnostics.append(
            Diagnostic(
                code="OVERHEAD_BROKEN_FLOOR",
                severity=DiagnosticSeverity.INFO,
                message=(
                    f"Historical multi-month support floor at ৳{broken_floor[0]:.2f}–৳{broken_floor[1]:.2f} "
                    "previously broke down and now acts as overhead supply resistance."
                ),
            )
        )

    supports: list[tuple[str, float]] = []
    if n >= 2:
        supports.append(("prior_session_low", round(float(df["low"].iloc[-2]), 2)))
    if n >= 5:
        supports.append(("sma5", round(float(df["close"].iloc[-5:].mean()), 2)))
    if imp_sessions > 0:
        supports.append(("true_pre_rally_52w_high", round(p52_high, 2)))
        supports.append(("impulse_base", round(bars[imp_idx].close, 2)))
    if n >= 20:
        supports.append(("sma20", round(float(df["close"].iloc[-20:].mean()), 2)))
    if n >= 200:
        supports.append(("sma200", round(float(df["close"].iloc[-200:].mean()), 2)))

    return StructuralProfile(
        total_bars=n,
        first_date=str(df["date"].iloc[0]),
        last_date=str(df["date"].iloc[-1]),
        all_time_high=round(ath, 2),
        all_time_high_date=ath_date,
        rolling_52w_high=round(r52_high, 2),
        rolling_52w_high_date=r52_date,
        prior_52w_high=round(prior_52w_high, 2),
        pre_impulse_52w_high=round(p52_high, 2),
        pre_impulse_52w_high_date=p52_date,
        fake_52w_breakout_detected=fake_52w,
        impulse_start_date=imp_start_date,
        impulse_peak_date=imp_peak_date,
        impulse_peak_high=imp_peak_high,
        impulse_gain_pct=imp_gain,
        impulse_vol_multiple_vs_20d=imp_vol_mult,
        impulse_sessions=imp_sessions,
        free_float_lakh=free_float_lakh,
        rally_float_churn_pct=rally_churn_pct,
        today_float_churn_pct=today_churn_pct,
        overhead_supply_zones=tuple(overhead_zones[:8]),
        broken_floor_resistance=broken_floor,
        structural_support_levels=tuple(supports),
        diagnostics=tuple(diagnostics),
        raw_prior_52w_high=prior_52w_high,
        six_session_float_churn_pct=six_session_churn_pct,
    )
