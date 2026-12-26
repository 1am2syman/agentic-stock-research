"""Unified point-in-time regime classifier and 5-year empirical DSE backtester with Low-N Honesty Gate."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from ..contracts import (
    BacktestStrategyStat,
    Diagnostic,
    DiagnosticSeverity,
    IndicatorBundle,
    MarketRegime,
    OHLCVBar,
    RegimeBacktestResult,
    StructuralProfile,
)

from .costs import EXIT_ONE_WAY_COST

LOW_SAMPLE_THRESHOLD = 15

DEFAULT_MIN_WARMUP_BARS = 250  # Matches Myopia Gate #1
HORIZON_COOLDOWN_BARS = 21  # Conservative >= 21-session exclusion (eliminates day-21 closing-trail overlap — M03)


def classify_regime_point(
    *,
    close: float,
    rsi: float | None,
    ret6_pct: float | None,
    ext20_pct: float | None,
    sma20: float | None,
    sma50: float | None,
    sma200: float | None,
    prior_52w_high: float | None,
    floor_frozen: bool = False,
) -> MarketRegime:
    """Single point-in-time regime classifier shared identically by live execution and historical backtesting.

    NOTE: `prior_52w_high` MUST be the calendar-365d high strictly BEFORE the current session (`<= i-1`)
    in BOTH live and historical paths so live and backtest classifications achieve 100% prefix parity (`MAJOR-R3-1`).
    """
    if floor_frozen or close <= 0:
        return MarketRegime.RANGE_CONSOLIDATION

    r = rsi if rsi is not None else 50.0
    r6 = ret6_pct if ret6_pct is not None else 0.0
    e20 = ext20_pct if ext20_pct is not None else 0.0

    # Strict deterministic precedence shared identically across live & historical runs:
    if (r6 >= 20.0 and r >= 75.0) or e20 >= 22.0:
        return MarketRegime.PARABOLIC_RUN
    # A test of resistance is not a break. Volume and subsequent holds are separate chart evidence.
    if (
        prior_52w_high is not None
        and prior_52w_high > 0
        and close > prior_52w_high
        and sma50 is not None
        and close > sma50
        and r >= 58.0
    ):
        return MarketRegime.BASE_BREAKOUT
    if (
        sma20 is not None
        and sma50 is not None
        and sma200 is not None
        and close > sma50 > sma200
        and close <= sma20 * 1.03
        and 40.0 <= r <= 60.0
    ):
        return MarketRegime.UPTREND_PULLBACK
    if r <= 32.0:
        return MarketRegime.OVERSOLD_SELLOFF
    if sma50 is not None and close < sma50 and (sma200 is None or close < sma200):
        return MarketRegime.DOWNTREND
    return MarketRegime.RANGE_CONSOLIDATION


def classify_regime(ind: IndicatorBundle, struct: StructuralProfile) -> MarketRegime:
    """Classify the stock's live price/momentum regime using EXACT unrounded inputs identical to backtest (0/271,549 drift!)."""
    floor_frozen = any(d.code == "FLOOR_PRICE_FREEZE_DETECTED" for d in ind.diagnostics)
    return classify_regime_point(
        close=ind.raw_close if ind.raw_close is not None else ind.close,
        rsi=ind.raw_rsi_14 if ind.raw_rsi_14 is not None else ind.rsi_14,
        ret6_pct=ind.raw_ret_6d_pct if ind.raw_ret_6d_pct is not None else ind.ret_6d_pct,
        ext20_pct=ind.raw_ext_above_sma20_pct if ind.raw_ext_above_sma20_pct is not None else ind.ext_above_sma20_pct,
        sma20=ind.raw_sma_20 if ind.raw_sma_20 is not None else ind.sma_20,
        sma50=ind.raw_sma_50 if ind.raw_sma_50 is not None else ind.sma_50,
        sma200=ind.raw_sma_200 if ind.raw_sma_200 is not None else ind.sma_200,
        prior_52w_high=struct.raw_prior_52w_high if struct.raw_prior_52w_high is not None else struct.prior_52w_high,
        floor_frozen=floor_frozen,
    )


def _fast_rsi_atr(c: np.ndarray, h: np.ndarray, l: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    n = len(c)
    rsi = np.full(n, np.nan)
    atr = np.full(n, np.nan)
    if n < 25:
        return rsi, atr
    delta = np.diff(c, prepend=c[0])
    up = np.maximum(delta, 0.0)
    dn = np.maximum(-delta, 0.0)
    au = float(np.mean(up[1:15]))
    ad = float(np.mean(dn[1:15]))
    rsi[14] = 50.0 if (au == 0.0 and ad == 0.0) else (100.0 if ad == 0.0 else 100.0 - 100.0 / (1.0 + au / ad))
    for i in range(15, n):
        au = (au * 13.0 + up[i]) / 14.0
        ad = (ad * 13.0 + dn[i]) / 14.0
        if au == 0.0 and ad == 0.0:
            rsi[i] = 50.0
        elif ad == 0.0:
            rsi[i] = 100.0
        else:
            rsi[i] = 100.0 - 100.0 / (1.0 + au / ad)

    prev_c = np.roll(c, 1)
    prev_c[0] = c[0]
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev_c), np.abs(l - prev_c)))
    a = float(np.mean(tr[1:15]))
    atr[14] = a
    for i in range(15, n):
        a = (a * 13.0 + tr[i]) / 14.0
        atr[i] = a
    return rsi, atr


def _safe_open(o: np.ndarray, c: np.ndarray, idx: int) -> float:
    if idx < len(o) and o[idx] > 0:
        return float(o[idx])
    return float(c[max(0, idx - 1)])


def _is_point_frozen(c: np.ndarray, h: np.ndarray, l: np.ndarray, atr: np.ndarray, i: int) -> bool:
    """Exact same 14-bar floor-freeze / vanished-ATR definition as `indicators.py` (M01/M13)."""
    start = max(0, i - 13)
    tail_range = float(np.max(h[start : i + 1] - l[start : i + 1]))
    tail_span = float(np.max(c[start : i + 1]) - np.min(c[start : i + 1]))
    a_val = float(atr[i]) if not np.isnan(atr[i]) else 0.0
    return (tail_range < 1e-6 and tail_span < 1e-6) or (c[i] > 0 and a_val < 1e-5 * c[i])


def run_regime_backtest(
    regime: MarketRegime,
    corpus: dict[str, list[OHLCVBar]],
    universe_label: str,
    target_ticker: str | None = None,
    target_upside_pct: float = 0.07,
    stop_drawdown_pct: float = -0.05,
    min_warmup_bars: int = DEFAULT_MIN_WARMUP_BARS,
    *,
    extreme_ret6_min_pct: float | None = None,
    extreme_rsi_min: float | None = None,
) -> RegimeBacktestResult:
    """Empirically test forward returns, opening-aware first-touch ordering, true drawdown, & exit styles across DSE history.

    Guarantees:
    - 100% prefix-equivalent to live `classify_regime` (calendar-365d `prior_52w_high` ending at `i-1` + identical freeze check).
    - Enforces `min_warmup_bars` (default 250, matching Myopia Gate #1) before admitting events.
    - Enforces liquidation-aware cooldown (`next_eligible_idx = max(i + 21, max_exit_idx + 1)` — zero day-21 overlap).
    - Evaluates opening price FIRST in 10d first-touch ordering before checking intraday high/low (M04).
    - Reports BOTH 20d MAE (low vs entry) AND True 20d MaxDD (running peak-to-trough close drawdown).
    - Uses uniform stop-first conservative intrabar tie-breaking, gap-aware fills, and `0.25%` one-way exit cost.
    """
    rows: list[dict[str, float]] = []
    own_episodes: list[dict[str, float | str]] = []
    corpus_dates: list[str] = []
    usable_tickers = 0

    for sym, bars in sorted(corpus.items()):
        if len(bars) < max(70, min_warmup_bars + 22):
            continue
        usable_tickers += 1
        corpus_dates.append(bars[-1].date)

        c = np.array([b.close for b in bars], dtype=float)
        h = np.array([b.high for b in bars], dtype=float)
        l = np.array([b.low for b in bars], dtype=float)
        o = np.array([b.open for b in bars], dtype=float)
        v = np.array([b.volume for b in bars], dtype=float)
        dates = [b.date for b in bars]
        date_ords = np.array([date.fromisoformat(d[:10]).toordinal() for d in dates], dtype=int)

        rsi, atr = _fast_rsi_atr(c, h, l)
        s_c = pd.Series(c)
        sma20 = s_c.rolling(20).mean().to_numpy()
        sma50 = s_c.rolling(50).mean().to_numpy()
        sma200 = s_c.rolling(200).mean().to_numpy()
        ret6 = np.full(len(c), np.nan)
        ret6[6:] = (c[6:] / np.where(c[:-6] > 0, c[:-6], np.nan) - 1.0) * 100.0

        next_eligible_idx = max(55, min_warmup_bars)
        w52_left = 0
        for i in range(max(55, min_warmup_bars), len(c) - 21):
            if i < next_eligible_idx:
                continue
            hi10 = float(np.max(h[i - 9 : i + 1]))
            lo10 = float(np.min(l[i - 9 : i + 1]))
            if lo10 <= 0 or (hi10 - lo10) / lo10 < 0.008 or v[i] <= 0:
                continue
            if np.isnan(rsi[i]) or np.isnan(sma20[i]) or sma20[i] <= 0:
                continue

            # Exact calendar-365d prior_52w_high ending at `i - 1` (matches `structure.py`'s `_date_52w_slice(df, n-2)`!)
            cutoff_ord = date_ords[i - 1] - 365
            while w52_left < i - 1 and date_ords[w52_left] < cutoff_ord:
                w52_left += 1
            prior_52w = float(np.max(h[w52_left:i]))
            ext20_pct = (c[i] / sma20[i] - 1.0) * 100.0
            frozen = _is_point_frozen(c, h, l, atr, i)
            pt_regime = classify_regime_point(
                close=float(c[i]),
                rsi=float(rsi[i]),
                ret6_pct=None if np.isnan(ret6[i]) else float(ret6[i]),
                ext20_pct=float(ext20_pct),
                sma20=float(sma20[i]),
                sma50=None if np.isnan(sma50[i]) else float(sma50[i]),
                sma200=None if np.isnan(sma200[i]) else float(sma200[i]),
                prior_52w_high=prior_52w,
                floor_frozen=frozen,
            )
            if pt_regime != regime:
                continue
            if extreme_ret6_min_pct is not None and (np.isnan(ret6[i]) or float(ret6[i]) < extreme_ret6_min_pct):
                continue
            if extreme_rsi_min is not None and float(rsi[i]) < extreme_rsi_min:
                continue

            p0 = float(c[i])
            atr0 = float(atr[i]) if (not np.isnan(atr[i]) and atr[i] > 0) else p0 * 0.04
            p_act = _safe_open(o, c, i + 1)

            r5 = float(c[i + 5]) / p0 - 1.0
            r10 = float(c[i + 10]) / p0 - 1.0
            r20 = float(c[i + 20]) / p0 - 1.0
            mfe10 = float(np.max(h[i + 1 : i + 11])) / p0 - 1.0
            mae10 = float(np.min(l[i + 1 : i + 11])) / p0 - 1.0
            mae20 = float(np.min(l[i + 1 : i + 21])) / p0 - 1.0

            window_c = c[i : i + 21]
            running_peak = np.maximum.accumulate(window_c)
            true_max_dd20 = float(np.min(window_c / running_peak - 1.0))

            # Opening-price-aware 10d first-touch ordering with floating-point tolerance (M04 / M4-16)
            eps = 1e-9
            t1_px = p0 * (1.0 + target_upside_pct)
            stp_px = p0 * (1.0 + stop_drawdown_pct)
            outcome = "neither"
            for k in range(i + 1, i + 11):
                ok = _safe_open(o, c, k)
                if ok <= stp_px + eps:
                    outcome = "stop_first"
                    break
                if ok >= t1_px - eps:
                    outcome = "target_first"
                    break
                hit_s = l[k] <= stp_px + eps
                hit_t = h[k] >= t1_px - eps
                if hit_s and hit_t:
                    outcome = "both_same_bar"
                    break
                if hit_s:
                    outcome = "stop_first"
                    break
                if hit_t:
                    outcome = "target_first"
                    break

            max_exit_idx = i + 20
            # Strategy 1: 100% Exit Next Open (0.25% one-way exit cost)
            s_exit100 = (p_act / p0 - 1.0) - EXIT_ONE_WAY_COST
            # Strategy 2: 100% Hold 20d
            s_hold20 = r20 - EXIT_ONE_WAY_COST

            # Strategy 3: 50% Exit Next Open + Tight 0.75x ATR Intraday Stop (opening-aware, stop-first on intrabar)
            peak_c = max(p0, p_act)
            rem_tight = float(c[i + 20])
            tight_target_px = p0 * 1.15
            for k in range(i + 1, i + 21):
                ok = _safe_open(o, c, k)
                stop_px = peak_c - 0.75 * atr0
                if ok <= stop_px + eps:
                    rem_tight = ok
                    break
                if ok >= tight_target_px - eps:
                    rem_tight = ok
                    break
                if l[k] <= stop_px + eps:
                    rem_tight = stop_px
                    break
                if h[k] >= tight_target_px - eps:
                    rem_tight = tight_target_px
                    break
                peak_c = max(peak_c, float(c[k]))
            s_tight = 0.5 * (p_act / p0 - 1.0) + 0.5 * (rem_tight / p0 - 1.0) - EXIT_ONE_WAY_COST

            # Strategy 4: 50% Exit Next Open + 25% Scale at Target + 1.5x ATR Closing Trail (opening-aware, stop-first on intrabar)
            peak_c2 = max(p0, p_act)
            q1_sold = False
            q1_px = 0.0
            q2_px = float(c[i + 20])
            scale_px = p0 * (1.0 + max(0.06, target_upside_pct))
            for k in range(i + 1, i + 21):
                ok = _safe_open(o, c, k)
                hard_stop = peak_c2 - 2.2 * atr0
                close_stop = peak_c2 - 1.5 * atr0
                if ok <= hard_stop + eps:
                    if not q1_sold:
                        q1_px = ok
                        q1_sold = True
                    q2_px = ok
                    break
                # Recognize opening-print scale-out fill BEFORE intrabar low check (M4-16!)
                if not q1_sold and ok >= scale_px - eps:
                    q1_sold = True
                    q1_px = ok
                if l[k] <= hard_stop + eps:
                    if not q1_sold:
                        q1_px = hard_stop
                        q1_sold = True
                    q2_px = hard_stop
                    break
                if not q1_sold and h[k] >= scale_px - eps:
                    q1_sold = True
                    q1_px = scale_px
                if c[k] <= close_stop + eps:
                    ex_idx = k + 1 if (k + 1 < len(c)) else k
                    max_exit_idx = max(max_exit_idx, ex_idx)
                    ex_px = _safe_open(o, c, k + 1) if (k + 1 < len(c)) else float(c[k])
                    if not q1_sold:
                        q1_px = ex_px
                        q1_sold = True
                    q2_px = ex_px
                    break
                peak_c2 = max(peak_c2, float(c[k]))
            if not q1_sold:
                q1_px = float(c[i + 20])
            s_struct = (
                0.5 * (p_act / p0 - 1.0)
                + 0.25 * (q1_px / p0 - 1.0)
                + 0.25 * (q2_px / p0 - 1.0)
                - EXIT_ONE_WAY_COST
            )

            # Enforce strict non-overlap past the actual final liquidation bar (including day-21 fills — M03)
            next_eligible_idx = max(i + HORIZON_COOLDOWN_BARS, max_exit_idx + 1)

            rows.append(
                {
                    "r5": r5 * 100.0,
                    "r10": r10 * 100.0,
                    "r20": r20 * 100.0,
                    "mfe10": mfe10 * 100.0,
                    "mae10": mae10 * 100.0,
                    "mae20": mae20 * 100.0,
                    "true_dd20": true_max_dd20 * 100.0,
                    "hit_t1": 1.0 if mfe10 >= target_upside_pct - eps else 0.0,
                    "hit_stop": 1.0 if mae10 <= stop_drawdown_pct + eps else 0.0,
                    "t_first": 1.0 if outcome == "target_first" else 0.0,
                    "s_first": 1.0 if outcome == "stop_first" else 0.0,
                    "both_same": 1.0 if outcome == "both_same_bar" else 0.0,
                    "neither": 1.0 if outcome == "neither" else 0.0,
                    "s_exit100": s_exit100 * 100.0,
                    "s_hold20": s_hold20 * 100.0,
                    "s_tight": s_tight * 100.0,
                    "s_struct": s_struct * 100.0,
                }
            )
            if target_ticker and sym == target_ticker:
                own_episodes.append(
                    {
                        "date": dates[i],
                        "close": round(float(p0), 2),
                        "rsi": round(float(rsi[i]), 1),
                        "fwd_10d_pct": round(r10 * 100.0, 1),
                        "fwd_20d_pct": round(r20 * 100.0, 1),
                        "mfe_10d_pct": round(mfe10 * 100.0, 1),
                        "mae_10d_pct": round(mae10 * 100.0, 1),
                    }
                )

    n = len(rows)
    diagnostics: list[Diagnostic] = []
    low_sample = n < LOW_SAMPLE_THRESHOLD
    if low_sample:
        diagnostics.append(
            Diagnostic(
                code="BACKTEST_LOW_SAMPLE_SIZE",
                severity=DiagnosticSeverity.WARNING,
                message=(
                    f"{universe_label} ({regime.value}) yielded only N={n} events (< {LOW_SAMPLE_THRESHOLD}). "
                    "Treat statistics as directional context, not high-confidence statistical proof."
                ),
            )
        )

    # Disclose conservative common freshness (median/min constituent end date) rather than misleading max date (M08)
    if corpus_dates:
        s_dates = sorted(corpus_dates)
        corpus_as_of = s_dates[len(s_dates) // 2]
    else:
        corpus_as_of = None

    if n == 0:
        return RegimeBacktestResult(
            regime=regime,
            universe_label=universe_label,
            sample_size=0,
            low_sample_warning=True,
            target_upside_pct=round(target_upside_pct * 100.0, 1),
            stop_drawdown_pct=round(stop_drawdown_pct * 100.0, 1),
            fwd_5d_median_pct=None,
            fwd_10d_median_pct=None,
            fwd_20d_median_pct=None,
            mfe_10d_median_pct=None,
            mae_10d_median_pct=None,
            mae_20d_median_pct=None,
            prob_hit_target1_10d_pct=None,
            prob_breach_stop_10d_pct=None,
            strategies=(),
            true_max_dd_20d_median_pct=None,
            prob_target_before_stop_10d_pct=None,
            prob_stop_before_target_10d_pct=None,
            prob_both_same_bar_10d_pct=None,
            prob_neither_10d_pct=None,
            ticker_own_episodes=tuple(own_episodes),
            ticker_own_total_episodes=len(own_episodes),
            corpus_as_of=corpus_as_of,
            corpus_tickers=usable_tickers,
            diagnostics=tuple(diagnostics),
        )

    df = pd.DataFrame(rows)
    strategies = []
    for col, label in [
        ("s_exit100", "100% Exit Next Open"),
        ("s_hold20", "100% Hold 20d"),
        ("s_tight", "50% Exit + Tight 0.75x ATR Stop"),
        ("s_struct", "50% Exit + 25% Scale + 1.5x ATR Close Trail"),
    ]:
        s = df[col]
        strategies.append(
            BacktestStrategyStat(
                name=label,
                mean_pct=round(float(s.mean()), 2),
                median_pct=round(float(s.median()), 2),
                p25_pct=round(float(s.quantile(0.25)), 2),
                p75_pct=round(float(s.quantile(0.75)), 2),
            )
        )

    return RegimeBacktestResult(
        regime=regime,
        universe_label=universe_label,
        sample_size=n,
        low_sample_warning=low_sample,
        target_upside_pct=round(target_upside_pct * 100.0, 1),
        stop_drawdown_pct=round(stop_drawdown_pct * 100.0, 1),
        fwd_5d_median_pct=round(float(df["r5"].median()), 2),
        fwd_10d_median_pct=round(float(df["r10"].median()), 2),
        fwd_20d_median_pct=round(float(df["r20"].median()), 2),
        mfe_10d_median_pct=round(float(df["mfe10"].median()), 2),
        mae_10d_median_pct=round(float(df["mae10"].median()), 2),
        mae_20d_median_pct=round(float(df["mae20"].median()), 2),
        prob_hit_target1_10d_pct=round(float(df["hit_t1"].mean()) * 100.0, 1),
        prob_breach_stop_10d_pct=round(float(df["hit_stop"].mean()) * 100.0, 1),
        strategies=tuple(strategies),
        true_max_dd_20d_median_pct=round(float(df["true_dd20"].median()), 2),
        prob_target_before_stop_10d_pct=round(float(df["t_first"].mean()) * 100.0, 1),
        prob_stop_before_target_10d_pct=round(float(df["s_first"].mean()) * 100.0, 1),
        prob_both_same_bar_10d_pct=round(float(df["both_same"].mean()) * 100.0, 1),
        prob_neither_10d_pct=round(float(df["neither"].mean()) * 100.0, 1),
        ticker_own_episodes=tuple(own_episodes),
        ticker_own_total_episodes=len(own_episodes),
        corpus_as_of=corpus_as_of,
        corpus_tickers=usable_tickers,
        diagnostics=tuple(diagnostics),
    )
