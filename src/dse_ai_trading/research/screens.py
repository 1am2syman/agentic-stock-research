"""
Master 6-Sleeve Quantitative Screener & Per-Stock Empirical Validator for Dhaka Stock Exchange (DSE)
Outputs ranked candidates for further verification.
"""

import os
import numpy as np
import pandas as pd
from .inputs import load_daily
from ..core.costs import ROUND_TRIP
from ..core.indicators import market_features
from ..core.backtest import LOW_SAMPLE_THRESHOLD
from pathlib import Path


def run(workdir: Path, as_of: pd.Timestamp) -> None:
    DATA_DIR = os.path.join(workdir, "data")
    OUT_DIR = os.path.join(workdir, "reports")
    os.makedirs(OUT_DIR, exist_ok=True)

    AS_OF = as_of
    RT_COST = ROUND_TRIP

    mdf = pd.read_csv(os.path.join(DATA_DIR, "master_fundamentals.csv"))
    edf = pd.read_csv(os.path.join(DATA_DIR, "dividend_events.csv"))

    def load_ohlcv(sym):
        return load_daily(workdir, sym, as_of)

    dsex = load_ohlcv("DSEX")
    if dsex is None or len(dsex) < 252:
        raise ValueError("Screening requires at least 252 DSEX observations")
    dsex_ret_1m = (dsex["close"].iloc[-1] / dsex["close"].iloc[-22] - 1) * 100
    dsex_ret_3m = (dsex["close"].iloc[-1] / dsex["close"].iloc[-64] - 1) * 100
    dsex_ret_6m = (dsex["close"].iloc[-1] / dsex["close"].iloc[-127] - 1) * 100
    dsex_ret_1y = (dsex["close"].iloc[-1] / dsex["close"].iloc[-252] - 1) * 100
    dsex_sma20 = dsex["close"].rolling(20).mean().iloc[-1]
    dsex_sma50 = dsex["close"].rolling(50).mean().iloc[-1]
    dsex_sma200 = dsex["close"].rolling(200).mean().iloc[-1]
    print(
        f"DSEX Regime ({dsex.index[-1].date()}): Close={dsex['close'].iloc[-1]:.2f} | SMA20={dsex_sma20:.1f} | SMA50={dsex_sma50:.1f} | SMA200={dsex_sma200:.1f} | 1M={dsex_ret_1m:+.2f}% | 3M={dsex_ret_3m:+.2f}% | 6M={dsex_ret_6m:+.2f}% | 1Y={dsex_ret_1y:+.2f}%"
    )

    def hurst_vr(prices):
        ts = np.asarray(prices, dtype=float)
        ts = ts[np.isfinite(ts) & (ts > 0)]
        if len(ts) < 60:
            return np.nan
        lp = np.log(ts)
        lags = [2, 4, 8, 12, 16, 24]
        pts = []
        for lag in lags:
            sd = np.std(lp[lag:] - lp[:-lag])
            if sd > 0:
                pts.append((lag, sd))
        if len(pts) < 4:
            return np.nan
        slope, _ = np.polyfit(np.log([p[0] for p in pts]), np.log([p[1] for p in pts]), 1)
        return float(slope)

    def per_stock_range_bt(df):
        """Test stock-specific mean-reversion range trading on post-floor history (last ~450 bars)."""
        sub = df.loc[df.index >= "2024-02-01"].copy()
        if len(sub) < 160:
            return 0, np.nan, np.nan, np.nan
        c, h, l, o = (
            sub["close"].to_numpy(dtype=float),
            sub["high"].to_numpy(dtype=float),
            sub["low"].to_numpy(dtype=float),
            sub["open"].to_numpy(dtype=float),
        )
        rsi = sub["rsi14"].to_numpy(dtype=float)
        trades = []
        in_p = False
        ep = stp = tgt = 0.0
        ei = 0
        for i in range(60, len(sub) - 1):
            if not in_p:
                hi60, lo60 = np.max(h[i - 60 : i]), np.min(l[i - 60 : i])
                rng = (hi60 - lo60) / lo60 * 100 if lo60 > 0 else 0
                pos = (c[i] - lo60) / (hi60 - lo60) * 100 if hi60 > lo60 else 50
                if 10 <= rng <= 38 and pos <= 22 and not np.isnan(rsi[i]) and rsi[i] <= 42 and c[i] >= o[i]:
                    if not np.isfinite(o[i + 1]) or o[i + 1] <= 0:
                        continue
                    ep = o[i + 1]
                    stp = lo60 * 0.94
                    tgt = lo60 + 0.78 * (hi60 - lo60)
                    ei = i + 1
                    in_p = True
            else:
                if l[i] <= stp:
                    trades.append((min(stp, o[i]) / ep - 1 - RT_COST) * 100)
                    in_p = False
                elif h[i] >= tgt:
                    trades.append((tgt / ep - 1 - RT_COST) * 100)
                    in_p = False
                elif i - ei >= 28:
                    trades.append((c[i] / ep - 1 - RT_COST) * 100)
                    in_p = False
        if len(trades) < 3:
            return len(trades), np.nan, np.nan, np.nan
        s = pd.Series(trades)
        w = s[s > 0]
        ls = s[s <= 0]
        pf = (w.sum() / abs(ls.sum())) if len(ls) > 0 and abs(ls.sum()) > 0 else 5.0
        return len(trades), round((s > 0).mean() * 100, 1), round(s.mean(), 2), round(min(float(pf), 9.99), 2)

    # Enrich every stock with rich technical + statistical + breakout + range + post-div metrics
    tech_rows = []
    hist_cache = {}
    for _, row in mdf.iterrows():
        sym = row["ticker"]
        df = load_ohlcv(sym)
        if df is None or len(df) < 80:
            continue
        c, h, l, v = df["close"], df["high"], df["low"], df["volume"].fillna(0)
        df = market_features(df)
        df["tcr"] = (c * v) / 1e7
        # OBV
        obv = (np.sign(c.diff().fillna(0)) * v).cumsum()
        df["obv"] = obv
        hist_cache[sym] = df

        last_c = c.iloc[-1]
        tcr20 = df["tcr"].tail(20).mean()
        r1m = (last_c / c.iloc[-22] - 1) * 100 if len(df) >= 22 else np.nan
        r3m = (last_c / c.iloc[-64] - 1) * 100 if len(df) >= 64 else np.nan
        r6m = (last_c / c.iloc[-127] - 1) * 100 if len(df) >= 127 else np.nan
        r1y = (last_c / c.iloc[-252] - 1) * 100 if len(df) >= 252 else np.nan
        rs3m = r3m - dsex_ret_3m if pd.notna(r3m) else np.nan
        rs6m = r6m - dsex_ret_6m if pd.notna(r6m) else np.nan

        # Trend metrics
        sma20 = df["sma20"].iloc[-1]
        sma50 = df["sma50"].iloc[-1]
        sma200 = df["sma200"].iloc[-1]
        atr14 = df["atr14"].iloc[-1]
        atr_pct = atr14 / last_c * 100 if last_c > 0 else np.nan
        adx14 = df["adx14"].iloc[-1]
        rsi14 = df["rsi14"].iloc[-1]
        # 60d log-price linear slope & R2
        y60 = np.log(c.tail(60).to_numpy(dtype=float))
        x60 = np.arange(len(y60))
        slope60, inter60 = np.polyfit(x60, y60, 1)
        y_hat = slope60 * x60 + inter60
        ss_res = np.sum((y60 - y_hat) ** 2)
        ss_tot = np.sum((y60 - np.mean(y60)) ** 2)
        r2_60 = 1 - ss_res / ss_tot if ss_tot > 0 else 0
        ann_slope60 = slope60 * 252 * 100

        # Range metrics (90-day & 120-day channel)
        w_rng = df.tail(90)
        hi90, lo90 = w_rng["high"].max(), w_rng["low"].min()
        rng90_pct = (hi90 - lo90) / lo90 * 100 if lo90 > 0 else np.nan
        pos90_pct = (last_c - lo90) / (hi90 - lo90) * 100 if hi90 > lo90 else np.nan
        # Count distinct support touches (within 3.5% of lo90) and resistance touches (within 3.5% of hi90) separated by >= 5 bars
        sup_touches = 0
        last_st = -10
        res_touches = 0
        last_rt = -10
        for k_i in range(len(w_rng)):
            if w_rng["low"].iloc[k_i] <= lo90 * 1.035 and k_i - last_st >= 6:
                sup_touches += 1
                last_st = k_i
            if w_rng["high"].iloc[k_i] >= hi90 * 0.965 and k_i - last_rt >= 6:
                res_touches += 1
                last_rt = k_i
        h_exp = hurst_vr(c.tail(150).to_numpy(dtype=float))
        rng_n, rng_win, rng_avg, rng_pf = per_stock_range_bt(df)

        # Breakout from Accumulation Base metrics:
        # Check if stock broke out in the LAST 1..7 trading days from a prior 45..100 bar tight base!
        bo_detected = False
        bo_days_ago = np.nan
        bo_base_hi = np.nan
        bo_base_lo = np.nan
        bo_base_rng_pct = np.nan
        bo_rel_vol_max = np.nan
        bo_ext_pct = np.nan
        bo_obv_rising = False
        bo_vcp_ratio = np.nan
        if len(df) >= 120:
            for d_ago in range(0, 8):
                idx_b = len(df) - 1 - d_ago
                base_slice = df.iloc[idx_b - 55 : idx_b]
                b_hi = base_slice["high"].max()
                b_lo = base_slice["low"].min()
                b_rng = (b_hi - b_lo) / b_lo * 100 if b_lo > 0 else 999
                # Volatility contraction: last 15d range inside base vs full 55d base range
                b_last15_rng = (
                    (base_slice["high"].tail(15).max() - base_slice["low"].tail(15).min()) / b_lo * 100
                    if b_lo > 0
                    else 999
                )
                vcp_rat = b_last15_rng / b_rng if b_rng > 0 else 1.0
                rv_win = df["rel_vol"].iloc[idx_b : min(idx_b + 2, len(df))].max()
                # Confirmed breakout: broke above b_hi on volume >= 1.5x AND STILL holding above b_hi * 0.99 today!
                if (
                    5.0 <= b_rng <= 26.0
                    and df["close"].iloc[idx_b] > b_hi * 1.005
                    and rv_win >= 1.5
                    and last_c >= b_hi * 0.99
                    and last_c <= b_hi * 1.15
                ):
                    bo_detected = True
                    bo_days_ago = d_ago
                    bo_base_hi = b_hi
                    bo_base_lo = b_lo
                    bo_base_rng_pct = b_rng
                    bo_rel_vol_max = df["rel_vol"].iloc[max(idx_b - 1, 0) : len(df)].max()
                    bo_ext_pct = (last_c / b_hi - 1) * 100
                    bo_vcp_ratio = vcp_rat
                    # OBV accumulation during base
                    bo_obv_rising = bool(df["obv"].iloc[idx_b] > df["obv"].iloc[idx_b - 40])
                    break

        # Multi-year drawdown from 3y/5y high (for turnaround/multi-bagger positioning)
        hi_3y = h.tail(min(750, len(df))).max()
        lo_3y = l.tail(min(750, len(df))).min()
        dd_from_3y_hi = (last_c / hi_3y - 1) * 100 if hi_3y > 0 else np.nan
        pos_3y = (last_c - lo_3y) / (hi_3y - lo_3y) * 100 if hi_3y > lo_3y else np.nan

        # Stock-specific historical Post-Dividend Swing rebound (T+5 -> T+30 across 2022-2025 record dates)
        sym_evs = edf[
            (edf["ticker"] == sym)
            & (edf["cash_bdt"] > 0)
            & (edf["record_date"] >= "2022-01-01")
            & (edf["record_date"] <= as_of.strftime("%Y-%m-%d"))
        ]
        pd_hist_rets = []
        for _, ev in sym_evs.iterrows():
            rdt = pd.Timestamp(ev["record_date"])
            post = df.loc[df.index > rdt]
            if len(post) >= 30:
                r_5_30 = (post["close"].iloc[29] / post["close"].iloc[4] - 1 - RT_COST) * 100
                pd_hist_rets.append(r_5_30)
        pd_hist_n = len(pd_hist_rets)
        pd_hist_avg = round(float(np.mean(pd_hist_rets)), 2) if pd_hist_n else np.nan
        pd_hist_win = round(float(np.mean([x > 0 for x in pd_hist_rets]) * 100), 1) if pd_hist_n else np.nan

        # Live Ex-Dividend Status (for Record Dates in Oct 25 - Dec 15, 2026!)
        live_ev = edf[
            (edf["ticker"] == sym)
            & (edf["record_date"] >= (as_of - pd.Timedelta(days=28)).strftime("%Y-%m-%d"))
            & (edf["record_date"] <= (as_of + pd.Timedelta(days=28)).strftime("%Y-%m-%d"))
            & (edf["cash_bdt"] > 0)
        ].sort_values("record_date", ascending=False)
        live_rec_date = None
        live_cash_pct = np.nan
        live_bonus_pct = np.nan
        live_cash_bdt = np.nan
        live_t_sessions_post = np.nan
        live_p_cum = np.nan
        live_p_parity = np.nan
        live_vs_parity_pct = np.nan
        if len(live_ev) > 0:
            ev0 = live_ev.iloc[0]
            live_rec_date = ev0["record_date"]
            live_cash_pct = ev0["cash_pct"]
            live_bonus_pct = ev0["bonus_pct"]
            live_cash_bdt = ev0["cash_bdt"]
            rdt = pd.Timestamp(live_rec_date)
            if rdt < AS_OF:
                pre = df.loc[df.index < rdt]
                post = df.loc[df.index > rdt]
                if len(pre) > 0 and len(post) > 0:
                    live_t_sessions_post = len(post)
                    live_p_cum = pre["close"].iloc[-1]
                    live_p_parity = live_p_cum - live_cash_bdt
                    if live_p_parity > 0 and live_bonus_pct == 0:
                        live_vs_parity_pct = (last_c / live_p_parity - 1) * 100
            else:
                live_t_sessions_post = -(rdt - AS_OF).days  # negative = upcoming calendar days

        tech_rows.append(
            {
                "ticker": sym,
                "tcr20": tcr20,
                "r1m": r1m,
                "r3m": r3m,
                "r6m": r6m,
                "r1y": r1y,
                "rs3m": rs3m,
                "rs6m": rs6m,
                "sma20_c": sma20,
                "sma50_c": sma50,
                "sma200_c": sma200,
                "atr14": atr14,
                "atr_pct": atr_pct,
                "adx14_c": adx14,
                "rsi14_c": rsi14,
                "ann_slope60": ann_slope60,
                "r2_60": r2_60,
                "hi90": hi90,
                "lo90": lo90,
                "rng90_pct": rng90_pct,
                "pos90_pct": pos90_pct,
                "sup_touches": sup_touches,
                "res_touches": res_touches,
                "hurst": h_exp,
                "rng_bt_n": rng_n,
                "rng_bt_win": rng_win,
                "rng_bt_avg": rng_avg,
                "rng_bt_pf": rng_pf,
                "bo_detected": bo_detected,
                "bo_days_ago": bo_days_ago,
                "bo_base_hi": bo_base_hi,
                "bo_base_lo": bo_base_lo,
                "bo_base_rng_pct": bo_base_rng_pct,
                "bo_rel_vol_max": bo_rel_vol_max,
                "bo_ext_pct": bo_ext_pct,
                "bo_vcp_ratio": bo_vcp_ratio,
                "bo_obv_rising": bo_obv_rising,
                "dd_from_3y_hi": dd_from_3y_hi,
                "pos_3y": pos_3y,
                "pd_hist_n": pd_hist_n,
                "pd_hist_avg": pd_hist_avg,
                "pd_hist_win": pd_hist_win,
                "live_rec_date": live_rec_date,
                "live_cash_pct": live_cash_pct,
                "live_bonus_pct": live_bonus_pct,
                "live_cash_bdt": live_cash_bdt,
                "live_t_sessions_post": live_t_sessions_post,
                "live_p_cum": live_p_cum,
                "live_p_parity": live_p_parity,
                "live_vs_parity_pct": live_vs_parity_pct,
            }
        )

    tdf = pd.DataFrame(tech_rows)
    full = mdf.merge(tdf, on="ticker", how="inner")
    full.to_csv(os.path.join(DATA_DIR, "master_quant_table.csv"), index=False)

    # Exclude Mutual Funds & ultra-illiquid (< 0.20 Cr 20d avg turnover) for core screening
    liq = full[(full["sector"] != "Mutual Funds") & (full["tcr20"] >= 0.20)].copy()
    print(
        f"\nMaster Quant Table: {len(full)} stocks | Investable Liquid Non-MF (>=0.20 Cr/day): {len(liq)} stocks"
    )

    def norm01(s, lo, hi, clip=True):
        x = (s - lo) / (hi - lo)
        return x.clip(0, 1) if clip else x

    # ==============================================================================
    # SLEEVE 1: DIVIDEND YIELD POTENTIAL (Forecast Yield + Coverage + Consistency + Price Position)
    # ==============================================================================
    s1 = liq[
        (liq["category"] == "A")
        & (liq["ann_eps"].fillna(0) > 0)
        & (liq["div_years_paid_5y"] >= 3)
        & (liq["forecast_div_yield_pct"] >= 5.0)
    ].copy()
    s1["payout_cov"] = s1["ann_eps"] / s1["forecast_cash_bdt"].replace(0, np.nan)
    s1 = s1[s1["payout_cov"] >= 0.90]
    s1["score_s1"] = (
        35 * norm01(s1["forecast_div_yield_pct"], 5.0, 13.0)
        + 20 * norm01(s1["payout_cov"], 0.9, 2.5)
        + 15 * norm01(s1["div_years_paid_5y"], 3, 5)
        + 15
        * norm01(100 - s1["pos_52w_pct"].fillna(50), 10, 90)  # better price position (cheaper in 52w band)
        + 10 * norm01(s1["roe"].fillna(0), 8, 30)
        + 5 * norm01(s1["eps_yoy_pct"].fillna(0), -10, 35)
    )
    s1 = s1.sort_values("score_s1", ascending=False)
    s1.to_csv(os.path.join(OUT_DIR, "sleeve1_dividend_yield.csv"), index=False)
    print("\n=== SLEEVE 1: TOP 15 DIVIDEND YIELD POTENTIAL ===")
    print(
        s1[
            [
                "ticker",
                "sector",
                "ltp",
                "pe_forward",
                "roe",
                "last_cash_div_pct",
                "trailing_cash_yield_pct",
                "forecast_div_yield_pct",
                "payout_cov",
                "pos_52w_pct",
                "latest_record_date",
                "score_s1",
            ]
        ]
        .head(15)
        .to_string(index=False)
    )

    # ==============================================================================
    # SLEEVE 2: CAPITAL GAIN OPPORTUNITY (Fundamental Strength + Performance Trend)
    # ==============================================================================
    s2 = liq[
        (liq["category"] == "A")
        & (liq["ann_eps"].fillna(0) > 0)
        & (liq["pe_forward"].fillna(99) <= 22)
        & (liq["roe"].fillna(0) >= 10)
    ].copy()
    s2["trend_align"] = (
        (s2["ltp"] > s2["sma50_c"]).astype(int)
        + (s2["sma50_c"] > s2["sma200_c"]).astype(int)
        + (s2["ltp"] > s2["sma20_c"]).astype(int)
    ) / 3.0
    s2["eps_growth_blend"] = s2[["eps_yoy_pct", "latest_cum_eps_yoy", "eps_cagr_3y"]].mean(axis=1)
    s2["score_s2"] = (
        22 * norm01(s2["eps_growth_blend"].fillna(0), 0, 50)
        + 16 * norm01(s2["roe"].fillna(0), 10, 35)
        + 14 * norm01(20 - s2["pe_forward"].fillna(20), 0, 16)
        + 18 * s2["trend_align"]
        + 12 * norm01(s2["rs3m"].fillna(0), -5, 30)
        + 8 * norm01(s2["r2_60"].fillna(0) * np.sign(s2["ann_slope60"].fillna(0)), 0, 0.85)
        + 10 * norm01(s2["smart_delta_12m"].fillna(0), -2, 6)
    )
    s2 = s2[s2["trend_align"] >= 0.66].sort_values("score_s2", ascending=False)
    s2.to_csv(os.path.join(OUT_DIR, "sleeve2_capital_gain.csv"), index=False)
    print("\n=== SLEEVE 2: TOP 15 CAPITAL GAIN (FUNDAMENTAL + TREND) ===")
    print(
        s2[
            [
                "ticker",
                "sector",
                "ltp",
                "pe_forward",
                "pb",
                "roe",
                "eps_yoy_pct",
                "latest_cum_eps_yoy",
                "r3m",
                "rs3m",
                "smart_delta_12m",
                "tcr20",
                "score_s2",
            ]
        ]
        .head(15)
        .to_string(index=False)
    )

    # ==============================================================================
    # SLEEVE 3: RANGE TRADING OPPORTUNITY (Statistically Validated Channels + Per-Stock PF >= 1.3)
    # ==============================================================================
    s3 = liq[
        (liq["category"].isin(["A", "B"]))
        & (liq["hurst"].fillna(1.0) <= 0.48)
        & (liq["adx14_c"].fillna(99) <= 26.0)
        & (liq["rng90_pct"].between(10.0, 42.0))
        & (liq["sup_touches"] >= 2)
        & (liq["res_touches"] >= 2)
        & (liq["rng_bt_n"] >= 3)
        & (liq["rng_bt_pf"].fillna(0) >= 1.30)
    ].copy()
    # Favor stocks near bottom half of channel (actionable buy zone) OR clean high-PF range-bound channels with fundamental floor
    s3["score_s3"] = (
        25 * norm01(0.50 - s3["hurst"], 0.02, 0.25)
        + 25 * norm01(s3["rng_bt_pf"].fillna(1), 1.3, 4.5)
        + 15 * norm01(s3["rng_bt_win"].fillna(0), 45, 85)
        + 15 * norm01(s3["sup_touches"] + s3["res_touches"], 4, 10)
        + 10 * norm01(28 - s3["adx14_c"], 2, 18)
        + 10 * norm01(75 - s3["pos90_pct"], 0, 75)  # higher if closer to range support right now
    )
    s3["evidence"] = np.where(s3["rng_bt_n"] < LOW_SAMPLE_THRESHOLD, "EXPLORATORY", "REVIEW")
    s3 = s3.sort_values("score_s3", ascending=False)
    s3.to_csv(os.path.join(OUT_DIR, "sleeve3_range_trading.csv"), index=False)
    print("\n=== SLEEVE 3: TOP 15 RANGE TRADING OPPORTUNITIES (EXPLORATORY, CHECK SAMPLE SIZE) ===")
    print(
        s3[
            [
                "ticker",
                "category",
                "sector",
                "ltp",
                "lo90",
                "hi90",
                "rng90_pct",
                "pos90_pct",
                "hurst",
                "adx14_c",
                "sup_touches",
                "res_touches",
                "rng_bt_n",
                "rng_bt_win",
                "rng_bt_pf",
                "score_s3",
            ]
        ]
        .head(15)
        .to_string(index=False)
    )

    # ==============================================================================
    # SLEEVE 4: CONFIRMED BREAKOUT FROM ACCUMULATION
    # ==============================================================================
    s4 = liq[
        (liq["bo_detected"] == True) & (liq["category"].isin(["A", "B"])) & (liq["tcr20"] >= 0.35)
    ].copy()
    s4["score_s4"] = (
        22 * norm01(s4["bo_rel_vol_max"].fillna(1), 1.5, 5.0)
        + 18 * norm01(26 - s4["bo_base_rng_pct"].fillna(26), 2, 18)
        + 15 * norm01(1.0 - s4["bo_vcp_ratio"].fillna(1), 0.0, 0.65)
        + 12 * s4["bo_obv_rising"].astype(float)
        + 13
        * norm01(
            15 - s4["bo_ext_pct"].fillna(15), 2, 14
        )  # closer to breakout pivot = cleaner R:R (anti-chase!)
        + 10 * (s4["category"] == "A").astype(float)
        + 10 * norm01(s4["smart_delta_6m"].fillna(0), -1, 4)
    )
    s4 = s4.sort_values("score_s4", ascending=False)
    s4.to_csv(os.path.join(OUT_DIR, "sleeve4_breakout_accumulation.csv"), index=False)
    print("\n=== SLEEVE 4: TOP 15 CONFIRMED BREAKOUTS FROM ACCUMULATION ===")
    print(
        s4[
            [
                "ticker",
                "category",
                "sector",
                "ltp",
                "bo_base_lo",
                "bo_base_hi",
                "bo_base_rng_pct",
                "bo_days_ago",
                "bo_ext_pct",
                "bo_rel_vol_max",
                "bo_obv_rising",
                "tcr20",
                "pe_forward",
                "score_s4",
            ]
        ]
        .head(15)
        .to_string(index=False)
    )

    # ==============================================================================
    # SLEEVE 5: POST-DIVIDEND SWING TRADE OPPORTUNITY (CURRENT CALENDAR!)
    # ==============================================================================
    s5 = liq[
        liq["live_rec_date"].notna() & (liq["category"] == "A") & (liq["live_cash_pct"].fillna(0) >= 10.0)
    ].copy()
    s5["live_cash_yld_pct"] = s5["live_cash_bdt"] / s5["ltp"] * 100.0
    s5["stage"] = np.where(
        s5["live_t_sessions_post"] > 0,
        "EX_LIVE (T+" + s5["live_t_sessions_post"].fillna(0).astype(int).astype(str) + ")",
        "UPCOMING (in " + (-s5["live_t_sessions_post"].fillna(0)).astype(int).astype(str) + "d)",
    )
    # Score favors: pure cash (no bonus dilution), yield >= 3.5%, trading AT or BELOW ex-div parity (washout!),
    # ideal T+2..T+8 post-record timing (proven T+5->T+30 PF 3.17 window!), and strong own-stock historical rebound + ROE!
    s5["is_pure_cash"] = (s5["live_bonus_pct"].fillna(0) == 0).astype(float)
    s5["washout_bonus"] = np.where(
        s5["live_vs_parity_pct"].notna(), norm01(-s5["live_vs_parity_pct"], -4, 8), 0.35
    )
    s5["timing_bonus"] = np.where(
        (s5["live_t_sessions_post"] >= 1) & (s5["live_t_sessions_post"] <= 10),
        1.0,
        np.where(s5["live_t_sessions_post"] < 0, 0.7, 0.3),
    )
    s5["score_s5"] = (
        28 * norm01(s5["live_cash_yld_pct"], 2.0, 9.5)
        + 22 * s5["washout_bonus"]
        + 18 * s5["timing_bonus"]
        + 12 * s5["is_pure_cash"]
        + 10 * norm01(s5["pd_hist_avg"].fillna(0), -3, 10)
        + 10 * norm01(s5["roe"].fillna(0), 8, 25)
    )
    s5 = s5.sort_values("score_s5", ascending=False)
    s5.to_csv(os.path.join(OUT_DIR, "sleeve5_post_dividend_swing.csv"), index=False)
    print("\n=== SLEEVE 5: TOP 15 POST-DIVIDEND SWING TRADE OPPORTUNITIES (CURRENT) ===")
    print(
        s5[
            [
                "ticker",
                "sector",
                "ltp",
                "live_rec_date",
                "stage",
                "live_cash_pct",
                "live_bonus_pct",
                "live_cash_yld_pct",
                "live_p_cum",
                "live_p_parity",
                "live_vs_parity_pct",
                "pd_hist_n",
                "pd_hist_avg",
                "pd_hist_win",
                "score_s5",
            ]
        ]
        .head(15)
        .to_string(index=False)
    )

    # ==============================================================================
    # SLEEVE 6: MULTI-BAGGER (2026 BANGLADESH MACRO + EMPIRICAL DSE MULTI-BAGGER DNA)
    # ==============================================================================
    # Macro 2026 Tailwind Weights by DSE Sector:
    #  - Tier-1 Private Banks (Rate-cut treasury windfall + deposit flight to quality): 1.0
    #  - Pharm & Chem (Defensive domestic + API/export + LC ease): 0.95
    #  - Fuel & Power (Distributors/energy cash-cows + FX normalization): 0.85
    #  - Textile / Spinners (RMG export rebound + FX/LC normalization): 0.85
    #  - Engineering / Steel / Infra (Rate cut capex cycle + FX ease): 0.80
    #  - Telecom / IT / Logistics / Food: 0.75
    macro_map = {
        "Bank": 1.00,
        "Pharm & Chem": 0.95,
        "Textile": 0.85,
        "Fuel & Power": 0.85,
        "Engineering": 0.80,
        "Food & Allied": 0.78,
        "IT Sector": 0.78,
        "Telecom": 0.75,
        "Tannery Ind": 0.75,
        "Insurance": 0.72,
        "Cement": 0.70,
        "Serv & Rl Est": 0.70,
        "Travel & Lsr": 0.65,
        "Paper & Print": 0.65,
        "Ceramics": 0.65,
        "Miscellaneous": 0.65,
        "Financial Inst": 0.55,
    }
    s6 = liq[
        (liq["category"] == "A")
        & (liq["ann_eps"].fillna(0) > 0)
        & (liq["pe_forward"].fillna(99) <= 18.0)
        & (liq["pb"].fillna(99) <= 2.5)
        & (liq["roe"].fillna(0) >= 10.0)
    ].copy()
    s6["macro_fit"] = s6["sector"].map(macro_map).fillna(0.60)
    s6["eps_accel"] = s6[["eps_yoy_pct", "latest_cum_eps_yoy", "eps_cagr_3y"]].max(axis=1)
    # Empirical Multi-Bagger DNA:
    # - Deep valuation re-rating headroom (low P/E <= 10 & low P/B <= 1.2)
    # - Real earnings expansion / inflection (EPS growth + high ROE)
    # - Small/mid paid-up cap OR structural institutional/sponsor accumulation
    # - Still early in multi-year cycle (down from 3y high OR early base breakout, not already +300% parabolic)
    s6["score_s6"] = (
        22 * norm01(s6["eps_accel"].fillna(0), 5, 70)
        + 18 * norm01(14 - s6["pe_forward"].fillna(14), 0, 11)
        + 14 * norm01(2.0 - s6["pb"].fillna(2.0), 0, 1.5)
        + 14 * norm01(s6["roe"].fillna(0), 10, 30)
        + 12 * s6["macro_fit"]
        + 10 * norm01(s6["smart_delta_12m"].fillna(0), -1, 6)
        + 10 * norm01(250 - s6["paid_up_cr"].clip(10, 250).fillna(250), 0, 230)
    )
    s6 = s6.sort_values("score_s6", ascending=False)
    s6.to_csv(os.path.join(OUT_DIR, "sleeve6_multibagger.csv"), index=False)
    print("\n=== SLEEVE 6: TOP 15 MULTI-BAGGER CANDIDATES (MACRO + DNA) ===")
    print(
        s6[
            [
                "ticker",
                "sector",
                "ltp",
                "paid_up_cr",
                "mcap_cr",
                "pe_forward",
                "pb",
                "roe",
                "eps_yoy_pct",
                "latest_cum_eps_yoy",
                "smart_delta_12m",
                "dd_from_3y_hi",
                "macro_fit",
                "score_s6",
            ]
        ]
        .head(15)
        .to_string(index=False)
    )
