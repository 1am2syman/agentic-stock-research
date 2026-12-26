"""
Senior Quant Backtesting Suite for Dhaka Stock Exchange (DSE)
Backtests all 6 investment/trading theories across 2021-11 to 2026-11 (5y daily OHLCV + 2,680 dividend events):
  1. Dividend Yield & Payout Coverage Factor
  2. Fundamental Quality + Trend Momentum (GARP + Trend)
  3. Statistical Range / Mean-Reversion Trading (Hurst + ADX + BB/RSI)
  4. Confirmed Breakout from Tight Accumulation Base (VCP / Darvas + RelVol)
  5. Post-Dividend Swing Trade Event Study (Record Date T+1 -> T+5/10/15/20/30/45)
  6. Multi-Bagger Historical Anatomy Study (>= +100% 12-24m DSE winners)

Includes DSE market-microstructure hygiene:
  - Explicit round-trip transaction cost deduction (0.50% = brokerage + LAGA + slippage)
  - Floor-price stagnation filter (excludes dead/pinned periods where 10d range < 0.5% or zero volume)
  - Reports BOTH Full-Sample (2022-2026) and Post-Floor Clean Regime (Feb 2024 - Nov 2026)
"""

import glob
import json
import os

import numpy as np
import pandas as pd
from .inputs import load_daily
from ..core.costs import ROUND_TRIP
from ..core.indicators import market_features
from pathlib import Path


def run(workdir: Path, as_of: pd.Timestamp) -> None:
    DATA_DIR = os.path.join(workdir, "data")
    HIST_DIR = os.path.join(DATA_DIR, "history")
    OUT_DIR = os.path.join(workdir, "reports")
    os.makedirs(OUT_DIR, exist_ok=True)

    RT_COST = ROUND_TRIP  # 0.50% round-trip transaction cost (DSE brokerage + LAGA + slippage)
    POST_FLOOR_START = pd.Timestamp("2024-02-01")

    print("Loading DSE master fundamentals, dividend events, and 5-year daily OHLCV...", flush=True)
    mdf = pd.read_csv(os.path.join(DATA_DIR, "master_fundamentals.csv"))
    edf = pd.read_csv(os.path.join(DATA_DIR, "dividend_events.csv"))
    mdf_map = mdf.set_index("ticker").to_dict(orient="index")

    # Load DSEX benchmark
    def load_ohlcv(sym):
        return load_daily(workdir, sym, as_of)

    dsex = load_ohlcv("DSEX")
    assert dsex is not None, "DSEX history missing!"
    dsex["ret"] = dsex["close"].pct_change()

    # Load all available stock histories
    price_panel = {}
    for p in sorted(glob.glob(os.path.join(HIST_DIR, "*.csv"))):
        sym = os.path.basename(p).replace(".csv", "")
        if sym in ("DSEX", "DSES"):
            continue
        df = load_ohlcv(sym)
        if df is not None and len(df) >= 120:
            # Compute turnover in Cr and floor-pinned indicator
            df["turnover_cr"] = (df["close"] * df["volume"].fillna(0)) / 1e7
            df["range10_pct"] = (df["high"].rolling(10).max() - df["low"].rolling(10).min()) / df[
                "close"
            ].replace(0, np.nan)
            df["active"] = (df["range10_pct"] > 0.008) & (df["turnover_cr"].rolling(10).mean() >= 0.05)
            price_panel[sym] = df

    print(
        f"Loaded DSEX ({len(dsex)} bars: {dsex.index.min().date()} -> {dsex.index.max().date()}) and {len(price_panel)} stocks.",
        flush=True,
    )

    # Helper: compute common technical indicators
    add_indicators = market_features

    def hurst_rs(series):
        """Fast Variance-Ratio / R/S Hurst exponent estimator on log-prices."""
        ts = np.asarray(series, dtype=float)
        ts = ts[np.isfinite(ts) & (ts > 0)]
        if len(ts) < 60:
            return np.nan
        log_p = np.log(ts)
        lags = [2, 4, 8, 12, 16, 24]
        tau = []
        for lag in lags:
            diff = log_p[lag:] - log_p[:-lag]
            std = np.std(diff)
            if std > 0:
                tau.append((lag, std))
        if len(tau) < 4:
            return np.nan
        x = np.log([t[0] for t in tau])
        y = np.log([t[1] for t in tau])
        slope, _ = np.polyfit(x, y, 1)
        return float(slope)

    ind_panel = {sym: add_indicators(df) for sym, df in price_panel.items()}

    # Build annual historical fundamentals panel from EcoSoftBD JSON files (point-in-time proxy by fiscal year)
    COMP_DIR = os.path.join(DATA_DIR, "ecosoft_company")
    ann_fin_records = []
    for p in glob.glob(os.path.join(COMP_DIR, "*.json")):
        sym = os.path.basename(p).replace(".json", "")
        try:
            c = json.load(open(p))
        except Exception:
            continue
        cat = c.get("MarketCategory") or mdf_map.get(sym, {}).get("category")
        sec = c.get("BusinessSegment") or mdf_map.get(sym, {}).get("sector")
        fv = c.get("FaceValue") or 10.0
        yr_end = str(c.get("YearEnd") or "")
        fins = sorted([f for f in (c.get("Financials") or []) if f.get("Year")], key=lambda x: x["Year"])
        for idx_f, f in enumerate(fins):
            yr = int(f["Year"])
            eps = f.get("ActualEps") if f.get("ActualEps") is not None else f.get("Eps")
            prev_eps = (
                (
                    fins[idx_f - 1].get("ActualEps")
                    if fins[idx_f - 1].get("ActualEps") is not None
                    else fins[idx_f - 1].get("Eps")
                )
                if idx_f > 0
                else None
            )
            nav = f.get("NAV") or f.get("NetAssetPerShare")
            div_pct = float(f.get("DividendPercentage") or 0.0)
            bonus_pct = float(f.get("Bonus") or 0.0)
            # Approximate availability date: June year-end -> Nov 1 of same year; Dec year-end -> May 1 of yr+1
            if "Dec" in yr_end or sec in ("Bank", "Insurance", "Financial Inst"):
                avail_dt = pd.Timestamp(f"{yr + 1}-05-15")
            else:
                avail_dt = pd.Timestamp(f"{yr}-11-15")
            if f.get("PublishedDate"):
                avail_dt = pd.Timestamp(str(f["PublishedDate"])[:10])
            eps_yoy = (
                ((eps - prev_eps) / abs(prev_eps) * 100.0)
                if (eps is not None and prev_eps is not None and abs(prev_eps) > 0.05)
                else np.nan
            )
            roe = (eps / nav * 100.0) if (eps is not None and nav is not None and nav > 0) else np.nan
            ann_fin_records.append(
                {
                    "ticker": sym,
                    "category": cat,
                    "sector": sec,
                    "face_value": fv,
                    "year": yr,
                    "avail_date": avail_dt,
                    "eps": eps,
                    "nav": nav,
                    "eps_yoy": eps_yoy,
                    "roe": roe,
                    "cash_div_pct": div_pct,
                    "cash_div_bdt": div_pct * fv / 100.0,
                    "bonus_pct": bonus_pct,
                }
            )
    afdf = pd.DataFrame(ann_fin_records)

    results = {}

    # ==============================================================================
    # BACKTEST 1: DIVIDEND YIELD & PAYOUT COVERAGE STRATEGY (Semi-Annual Rebalance)
    # ==============================================================================
    print("\n[BT-1] Running Dividend Yield & Payout Coverage Backtest...", flush=True)
    rebal_dates = pd.date_range("2022-05-20", as_of, freq="6MS")
    bt1_periods = []
    for i in range(len(rebal_dates) - 1):
        dt0 = rebal_dates[i]
        dt1 = rebal_dates[i + 1]
        # Find nearest trading day in DSEX
        dsex_sub = dsex.loc[dt0:dt1]
        if len(dsex_sub) < 40:
            continue
        t0, t1 = dsex_sub.index[0], dsex_sub.index[-1]
        dsex_ret = (dsex.loc[t1, "close"] / dsex.loc[t0, "close"] - 1.0) * 100.0

        # Point-in-time available annual fundamentals as of t0
        pit = afdf[afdf["avail_date"] <= t0].sort_values("avail_date").groupby("ticker").last().reset_index()
        picks = []
        for _, row in pit.iterrows():
            sym = row["ticker"]
            if sym not in ind_panel or row["sector"] == "Mutual Funds":
                continue
            if row["category"] != "A":
                continue
            df = ind_panel[sym]
            sub_pre = df.loc[:t0]
            sub_hold = df.loc[t0:t1]
            if len(sub_pre) < 60 or len(sub_hold) < 40:
                continue
            if not sub_pre["active"].iloc[-1]:
                continue
            p0 = sub_pre["close"].iloc[-1]
            p1 = sub_hold["close"].iloc[-1]
            if p0 <= 0 or pd.isna(row["eps"]) or row["eps"] <= 0:
                continue
            cash_bdt = row["cash_div_bdt"]
            yld = cash_bdt / p0 * 100.0
            payout = cash_bdt / row["eps"]
            pe = p0 / row["eps"]
            # 52w position at t0
            hi252 = sub_pre["high"].tail(252).max()
            lo252 = sub_pre["low"].tail(252).min()
            pos52 = (p0 - lo252) / (hi252 - lo252) * 100.0 if hi252 > lo252 else 50.0
            # Filter: High yield >= 5.5%, covered payout (<= 1.15x), ROE >= 10%, PE <= 15, not overextended (pos52 <= 75%)
            if (
                yld >= 5.5
                and payout <= 1.15
                and (pd.notna(row["roe"]) and row["roe"] >= 10.0)
                and pe <= 15.0
                and pos52 <= 75.0
            ):
                # Add any cash dividends whose record date falls in (t0, t1]
                divs_in_hold = edf[
                    (edf["ticker"] == sym)
                    & (edf["record_date"] > t0.strftime("%Y-%m-%d"))
                    & (edf["record_date"] <= t1.strftime("%Y-%m-%d"))
                ]["cash_bdt"].sum()
                tot_ret = ((p1 + divs_in_hold) / p0 - 1.0 - RT_COST) * 100.0
                price_ret = (p1 / p0 - 1.0 - RT_COST) * 100.0
                picks.append(
                    {
                        "ticker": sym,
                        "yld": yld,
                        "tot_ret": tot_ret,
                        "price_ret": price_ret,
                        "div_ret": divs_in_hold / p0 * 100.0,
                    }
                )
        if picks:
            pdf = pd.DataFrame(picks).sort_values("yld", ascending=False).head(15)
            bt1_periods.append(
                {
                    "start": t0.strftime("%Y-%m-%d"),
                    "end": t1.strftime("%Y-%m-%d"),
                    "regime": "Post-Floor" if t0 >= POST_FLOOR_START else "Floor-Era",
                    "n_stocks": len(pdf),
                    "port_total_ret_pct": pdf["tot_ret"].mean(),
                    "port_price_ret_pct": pdf["price_ret"].mean(),
                    "port_div_ret_pct": pdf["div_ret"].mean(),
                    "dsex_ret_pct": dsex_ret,
                    "alpha_pct": pdf["tot_ret"].mean() - dsex_ret,
                    "stock_win_rate_pct": (pdf["tot_ret"] > 0).mean() * 100.0,
                }
            )

    bt1_df = pd.DataFrame(bt1_periods)
    bt1_df.to_csv(os.path.join(OUT_DIR, "bt1_dividend_yield.csv"), index=False)

    def summarize_periods(df, col="port_total_ret_pct"):
        if len(df) == 0:
            return {}
        cum_p = (np.prod(1 + df[col] / 100.0) - 1) * 100.0
        cum_b = (np.prod(1 + df["dsex_ret_pct"] / 100.0) - 1) * 100.0
        return {
            "periods": int(len(df)),
            "cum_port_ret_pct": round(cum_p, 2),
            "cum_dsex_ret_pct": round(cum_b, 2),
            "cum_alpha_pct": round(cum_p - cum_b, 2),
            "avg_period_ret_pct": round(df[col].mean(), 2),
            "avg_period_alpha_pct": round(df["alpha_pct"].mean(), 2),
            "beat_dsex_rate_pct": round((df["alpha_pct"] > 0).mean() * 100.0, 1),
            "avg_stock_win_rate_pct": round(df["stock_win_rate_pct"].mean(), 1),
        }

    results["bt1_dividend_yield"] = {
        "full_sample": summarize_periods(bt1_df),
        "post_floor": summarize_periods(bt1_df[bt1_df["regime"] == "Post-Floor"]),
    }
    print("  BT-1 Summary:", results["bt1_dividend_yield"], flush=True)

    # ==============================================================================
    # BACKTEST 2: FUNDAMENTAL QUALITY + TREND MOMENTUM (Quarterly Rebalance)
    # ==============================================================================
    print("\n[BT-2] Running Fundamental Quality + Trend Momentum Backtest...", flush=True)
    q_dates = pd.date_range("2022-06-01", as_of, freq="3MS")
    bt2_periods = []
    for i in range(len(q_dates) - 1):
        dt0, dt1 = q_dates[i], q_dates[i + 1]
        dsex_sub = dsex.loc[dt0:dt1]
        if len(dsex_sub) < 30:
            continue
        t0, t1 = dsex_sub.index[0], dsex_sub.index[-1]
        dsex_ret = (dsex.loc[t1, "close"] / dsex.loc[t0, "close"] - 1.0) * 100.0
        dsex_pre = dsex.loc[:t0]
        dsex_3m = (
            (dsex_pre["close"].iloc[-1] / dsex_pre["close"].iloc[-63] - 1.0) * 100.0
            if len(dsex_pre) >= 63
            else 0.0
        )

        pit = afdf[afdf["avail_date"] <= t0].sort_values("avail_date").groupby("ticker").last().reset_index()
        picks = []
        for _, row in pit.iterrows():
            sym = row["ticker"]
            if sym not in ind_panel or row["sector"] == "Mutual Funds" or row["category"] != "A":
                continue
            df = ind_panel[sym]
            sub_pre = df.loc[:t0]
            sub_hold = df.loc[t0:t1]
            if len(sub_pre) < 200 or len(sub_hold) < 25:
                continue
            if not sub_pre["active"].iloc[-1]:
                continue
            p0 = sub_pre["close"].iloc[-1]
            p1 = sub_hold["close"].iloc[-1]
            sma50 = sub_pre["sma50"].iloc[-1]
            sma200 = sub_pre["sma200"].iloc[-1]
            if pd.isna(sma50) or pd.isna(sma200) or pd.isna(row["eps"]) or row["eps"] <= 0:
                continue
            pe = p0 / row["eps"]
            ret3m = (p0 / sub_pre["close"].iloc[-63] - 1.0) * 100.0
            rs3m = ret3m - dsex_3m
            # GARP + Trend criteria: EPS YoY > +5%, ROE >= 12%, PE <= 18, Price > SMA50 > SMA200, RS3m > 0
            if (
                pd.notna(row["eps_yoy"])
                and row["eps_yoy"] >= 5.0
                and pd.notna(row["roe"])
                and row["roe"] >= 12.0
                and pe <= 18.0
                and p0 > sma50
                and sma50 > sma200
                and rs3m > 0
            ):
                divs = edf[
                    (edf["ticker"] == sym)
                    & (edf["record_date"] > t0.strftime("%Y-%m-%d"))
                    & (edf["record_date"] <= t1.strftime("%Y-%m-%d"))
                ]["cash_bdt"].sum()
                tot_ret = ((p1 + divs) / p0 - 1.0 - RT_COST) * 100.0
                score = (
                    min(row["eps_yoy"], 80) / 80.0
                    + min(row["roe"], 35) / 35.0
                    + (18.0 - pe) / 18.0
                    + min(rs3m, 40) / 40.0
                )
                picks.append({"ticker": sym, "score": score, "tot_ret": tot_ret})
        if picks:
            pdf = pd.DataFrame(picks).sort_values("score", ascending=False).head(12)
            bt2_periods.append(
                {
                    "start": t0.strftime("%Y-%m-%d"),
                    "end": t1.strftime("%Y-%m-%d"),
                    "regime": "Post-Floor" if t0 >= POST_FLOOR_START else "Floor-Era",
                    "n_stocks": len(pdf),
                    "port_total_ret_pct": pdf["tot_ret"].mean(),
                    "dsex_ret_pct": dsex_ret,
                    "alpha_pct": pdf["tot_ret"].mean() - dsex_ret,
                    "stock_win_rate_pct": (pdf["tot_ret"] > 0).mean() * 100.0,
                }
            )

    bt2_df = pd.DataFrame(bt2_periods)
    bt2_df.to_csv(os.path.join(OUT_DIR, "bt2_quality_trend.csv"), index=False)
    results["bt2_quality_trend"] = {
        "full_sample": summarize_periods(bt2_df),
        "post_floor": summarize_periods(bt2_df[bt2_df["regime"] == "Post-Floor"]),
    }
    print("  BT-2 Summary:", results["bt2_quality_trend"], flush=True)

    # ==============================================================================
    # BACKTEST 3: STATISTICAL RANGE TRADING / MEAN-REVERSION (Post-Floor & Full)
    # ==============================================================================
    print("\n[BT-3] Running Statistical Range / Mean-Reversion Backtest...", flush=True)
    bt3_trades = []
    for sym, df in ind_panel.items():
        meta = mdf_map.get(sym, {})
        if meta.get("sector") == "Mutual Funds" or meta.get("category") not in ("A", "B"):
            continue
        if len(df) < 250:
            continue
        # Precompute rolling 60d range & 120d Hurst every 10 bars
        closes = df["close"].to_numpy(dtype=float)
        highs = df["high"].to_numpy(dtype=float)
        lows = df["low"].to_numpy(dtype=float)
        adx = df["adx14"].to_numpy(dtype=float)
        rsi = df["rsi14"].to_numpy(dtype=float)
        bblo = df["bb_lo"].to_numpy(dtype=float)
        active = df["active"].to_numpy(dtype=bool)
        dates = df.index
        tcr = df["turnover_cr"].rolling(10).mean().to_numpy(dtype=float)

        in_pos = False
        entry_idx = 0
        entry_p = 0.0
        stop_p = 0.0
        target_p = 0.0
        hurst_cache = np.nan

        for idx in range(120, len(df) - 1):
            if idx % 10 == 0:
                hurst_cache = hurst_rs(closes[idx - 120 : idx])
            if not in_pos:
                if not active[idx] or np.isnan(tcr[idx]) or tcr[idx] < 0.25:
                    continue
                if np.isnan(adx[idx]) or np.isnan(rsi[idx]) or np.isnan(hurst_cache):
                    continue
                hi60 = np.max(highs[idx - 60 : idx])
                lo60 = np.min(lows[idx - 60 : idx])
                rng_pct = (hi60 - lo60) / lo60 * 100.0 if lo60 > 0 else 0
                pos60 = (closes[idx] - lo60) / (hi60 - lo60) * 100.0 if hi60 > lo60 else 50
                # Mean-reverting regime: Hurst < 0.45, ADX < 23, healthy tradable channel (12%..42%), price near bottom (<= 20%) & oversold (RSI < 36 or Close <= BB_lo)
                if (
                    hurst_cache < 0.45
                    and adx[idx] < 23.0
                    and 12.0 <= rng_pct <= 42.0
                    and pos60 <= 20.0
                    and (rsi[idx] < 36.0 or closes[idx] <= bblo[idx])
                ):
                    # Require an observed next-session open.
                    ep = df["open"].iloc[idx + 1]
                    if pd.isna(ep) or ep <= 0:
                        continue
                    in_pos = True
                    entry_idx = idx + 1
                    entry_p = ep
                    stop_p = lo60 * 0.94  # 6% below range support
                    target_p = lo60 + 0.78 * (hi60 - lo60)  # upper range band
            else:
                hold = idx - entry_idx
                exit_reason = None
                exit_p = closes[idx]
                if lows[idx] <= stop_p:
                    exit_reason = "stop"
                    exit_p = min(stop_p, df["open"].iloc[idx])
                elif highs[idx] >= target_p or (not np.isnan(rsi[idx]) and rsi[idx] >= 66.0):
                    exit_reason = "target"
                    exit_p = target_p if highs[idx] >= target_p else closes[idx]
                elif hold >= 30:
                    exit_reason = "time"
                    exit_p = closes[idx]
                if exit_reason:
                    net_ret = (exit_p / entry_p - 1.0 - RT_COST) * 100.0
                    bt3_trades.append(
                        {
                            "ticker": sym,
                            "entry_date": dates[entry_idx].strftime("%Y-%m-%d"),
                            "exit_date": dates[idx].strftime("%Y-%m-%d"),
                            "regime": "Post-Floor" if dates[entry_idx] >= POST_FLOOR_START else "Floor-Era",
                            "hold_days": hold,
                            "reason": exit_reason,
                            "net_ret_pct": net_ret,
                        }
                    )
                    in_pos = False

    bt3_df = pd.DataFrame(bt3_trades)
    bt3_df.to_csv(os.path.join(OUT_DIR, "bt3_range_trading.csv"), index=False)

    def summarize_trades(tdf):
        if len(tdf) == 0:
            return {}
        wins = tdf[tdf["net_ret_pct"] > 0]["net_ret_pct"]
        losses = tdf[tdf["net_ret_pct"] <= 0]["net_ret_pct"]
        pf = (wins.sum() / abs(losses.sum())) if len(losses) > 0 and abs(losses.sum()) > 0 else np.inf
        return {
            "trades": int(len(tdf)),
            "win_rate_pct": round((tdf["net_ret_pct"] > 0).mean() * 100.0, 1),
            "avg_net_ret_pct": round(tdf["net_ret_pct"].mean(), 2),
            "median_net_ret_pct": round(tdf["net_ret_pct"].median(), 2),
            "avg_win_pct": round(wins.mean(), 2) if len(wins) else 0.0,
            "avg_loss_pct": round(losses.mean(), 2) if len(losses) else 0.0,
            "profit_factor": round(float(pf), 2),
            "avg_hold_days": round(tdf["hold_days"].mean(), 1),
        }

    results["bt3_range_trading"] = {
        "full_sample": summarize_trades(bt3_df),
        "post_floor": summarize_trades(bt3_df[bt3_df["regime"] == "Post-Floor"]),
    }
    print("  BT-3 Summary:", results["bt3_range_trading"], flush=True)

    # ==============================================================================
    # BACKTEST 4: CONFIRMED BREAKOUT FROM TIGHT ACCUMULATION BASE
    # ==============================================================================
    print("\n[BT-4] Running Confirmed Accumulation Breakout Backtest...", flush=True)
    bt4_trades = []
    for sym, df in ind_panel.items():
        meta = mdf_map.get(sym, {})
        if meta.get("sector") == "Mutual Funds" or meta.get("category") not in ("A", "B"):
            continue
        if len(df) < 250:
            continue
        closes = df["close"].to_numpy(dtype=float)
        highs = df["high"].to_numpy(dtype=float)
        lows = df["low"].to_numpy(dtype=float)
        sma50 = df["sma50"].to_numpy(dtype=float)
        atr = df["atr14"].to_numpy(dtype=float)
        rvol = df["rel_vol"].to_numpy(dtype=float)
        bbw = df["bb_width"].to_numpy(dtype=float)
        active = df["active"].to_numpy(dtype=bool)
        dates = df.index
        tcr = df["turnover_cr"].rolling(10).mean().to_numpy(dtype=float)

        last_exit = -1
        for idx in range(120, len(df) - 45):
            if idx <= last_exit:
                continue
            if not active[idx] or np.isnan(tcr[idx]) or tcr[idx] < 0.25:
                continue
            # Check prior 45-bar accumulation base (idx-45 .. idx-1)
            base_hi = np.max(highs[idx - 45 : idx])
            base_lo = np.min(lows[idx - 45 : idx])
            base_rng = (base_hi - base_lo) / base_lo * 100.0 if base_lo > 0 else 999
            # Ensure base itself wasn't a dead floor-pinned line (>= 4% real trading fluctuation, <= 22% tight base)
            bbw_pctile = (
                np.nanmean(bbw[idx - 120 : idx] <= bbw[idx - 1]) * 100.0 if not np.isnan(bbw[idx - 1]) else 50
            )
            # Breakout trigger: decisive close > base_hi * 1.01 on RelVol >= 1.8x, above SMA50
            if (
                4.0 <= base_rng <= 22.0
                and bbw_pctile <= 40.0
                and closes[idx] > base_hi * 1.01
                and not np.isnan(rvol[idx])
                and rvol[idx] >= 1.8
                and not np.isnan(sma50[idx])
                and closes[idx] > sma50[idx]
            ):
                # Enter at next day open (realistic execution, no look-ahead)
                ep = df["open"].iloc[idx + 1]
                if pd.isna(ep) or ep <= 0:
                    continue
                # Fixed horizon + trailing stop exit (2x ATR trailing or close < base_hi * 0.96, max 40 bars)
                stop = max(ep - 2.0 * atr[idx], base_hi * 0.95)
                peak = ep
                exit_p = closes[min(idx + 40, len(df) - 1)]
                exit_i = min(idx + 40, len(df) - 1)
                reason = "time40"
                for j in range(idx + 1, min(idx + 41, len(df))):
                    if highs[j] > peak:
                        peak = highs[j]
                        stop = max(stop, peak - 2.2 * atr[j])
                    if closes[j] < stop:
                        exit_p = closes[j]
                        exit_i = j
                        reason = "trail_stop"
                        break
                net_ret = (exit_p / ep - 1.0 - RT_COST) * 100.0
                ret10 = (closes[idx + 10] / ep - 1.0 - RT_COST) * 100.0 if idx + 10 < len(df) else np.nan
                ret20 = (closes[idx + 20] / ep - 1.0 - RT_COST) * 100.0 if idx + 20 < len(df) else np.nan
                ret40 = (closes[idx + 40] / ep - 1.0 - RT_COST) * 100.0 if idx + 40 < len(df) else np.nan
                bt4_trades.append(
                    {
                        "ticker": sym,
                        "entry_date": dates[idx + 1].strftime("%Y-%m-%d"),
                        "exit_date": dates[exit_i].strftime("%Y-%m-%d"),
                        "regime": "Post-Floor" if dates[idx + 1] >= POST_FLOOR_START else "Floor-Era",
                        "base_rng_pct": round(base_rng, 2),
                        "rel_vol": round(rvol[idx], 2),
                        "hold_days": exit_i - (idx + 1),
                        "reason": reason,
                        "net_ret_pct": net_ret,
                        "ret10_pct": ret10,
                        "ret20_pct": ret20,
                        "ret40_pct": ret40,
                    }
                )
                last_exit = exit_i

    bt4_df = pd.DataFrame(bt4_trades)
    bt4_df.to_csv(os.path.join(OUT_DIR, "bt4_breakout.csv"), index=False)
    results["bt4_breakout"] = {
        "full_sample": summarize_trades(bt4_df),
        "post_floor": summarize_trades(bt4_df[bt4_df["regime"] == "Post-Floor"]),
        "post_floor_high_vol_2_5x": summarize_trades(
            bt4_df[(bt4_df["regime"] == "Post-Floor") & (bt4_df["rel_vol"] >= 2.5)]
        ),
    }
    print("  BT-4 Summary:", results["bt4_breakout"], flush=True)

    # ==============================================================================
    # BACKTEST 5: POST-DIVIDEND SWING TRADE EVENT STUDY (Record Date T+1 -> T+5/10/15/20/30)
    # ==============================================================================
    print("\n[BT-5] Running Post-Dividend Swing Trade Event Study...", flush=True)
    ev_rows = []
    for _, ev in edf.iterrows():
        sym = ev["ticker"]
        if sym not in ind_panel or ev["sector"] == "Mutual Funds":
            continue
        cash_bdt = float(ev["cash_bdt"] or 0.0)
        bonus_pct = float(ev["bonus_pct"] or 0.0)
        if cash_bdt <= 0:
            continue
        rec_dt = pd.Timestamp(ev["record_date"])
        if rec_dt < pd.Timestamp("2022-01-01") or rec_dt > as_of:
            continue
        df = ind_panel[sym]
        # On DSE, trading is suspended on Record Date itself; last cum-dividend day is last bar < rec_dt,
        # and ex-dividend resumption day (T+1) is first bar > rec_dt!
        pre = df.loc[df.index < rec_dt]
        post = df.loc[df.index > rec_dt]
        if len(pre) < 20 or len(post) < 25:
            continue
        if not pre["active"].iloc[-1]:
            continue
        t_ex = post.index[0]
        p_cum = pre["close"].iloc[-1]
        p_ex_close = post["close"].iloc[0]
        if p_cum <= 0 or p_ex_close <= 0:
            continue
        yld_at_cum = cash_bdt / p_cum * 100.0
        if yld_at_cum < 1.5 or yld_at_cum > 30.0:
            continue
        # Pre-record 15d run-up
        p_pre15 = pre["close"].iloc[-16] if len(pre) >= 16 else pre["close"].iloc[0]
        pre_runup = (p_cum / p_pre15 - 1.0) * 100.0
        # Ex-date drop ratio vs theoretical cash dividend drop (only clean when bonus == 0)
        ex_drop_bdt = p_cum - p_ex_close
        overdrop_ratio = (ex_drop_bdt / cash_bdt) if bonus_pct == 0 else np.nan
        ex_day_ret = (p_ex_close / p_cum - 1.0) * 100.0

        # Forward returns if bought at Ex-Date Close (realistic, zero gap risk) vs DSEX over same window
        dsex_ex = float(str(dsex["close"].asof(t_ex)))
        rec = {
            "ticker": sym,
            "category": ev["category"],
            "sector": ev["sector"],
            "record_date": ev["record_date"],
            "t_ex": t_ex.strftime("%Y-%m-%d"),
            "regime": "Post-Floor" if rec_dt >= POST_FLOOR_START else "Floor-Era",
            "cash_pct": ev["cash_pct"],
            "bonus_pct": bonus_pct,
            "cash_bdt": cash_bdt,
            "yld_pct": round(yld_at_cum, 2),
            "pre15_runup_pct": round(pre_runup, 2),
            "ex_day_ret_pct": round(ex_day_ret, 2),
            "overdrop_ratio": round(overdrop_ratio, 2) if pd.notna(overdrop_ratio) else np.nan,
            "above_sma50_pre": bool(p_cum > pre["sma50"].iloc[-1])
            if pd.notna(pre["sma50"].iloc[-1])
            else False,
        }
        for h in [5, 10, 15, 20, 30]:
            if len(post) > h:
                p_h = post["close"].iloc[h]
                t_h = post.index[h]
                dsex_h = float(str(dsex["close"].asof(t_h)))
                stock_r = (p_h / p_ex_close - 1.0 - RT_COST) * 100.0
                dsex_r = (
                    (dsex_h / dsex_ex - 1.0) * 100.0
                    if (pd.notna(dsex_h) and pd.notna(dsex_ex) and dsex_ex > 0)
                    else np.nan
                )
                rec[f"ret_{h}d"] = round(stock_r, 2)
                rec[f"alpha_{h}d"] = round(stock_r - dsex_r, 2)
            else:
                rec[f"ret_{h}d"] = np.nan
                rec[f"alpha_{h}d"] = np.nan
        ev_rows.append(rec)

    bt5_df = pd.DataFrame(ev_rows)
    bt5_df.to_csv(os.path.join(OUT_DIR, "bt5_post_dividend_events.csv"), index=False)

    def summarize_events(sub):
        if len(sub) == 0:
            return {}
        out = {
            "events": int(len(sub)),
            "avg_yld_pct": round(sub["yld_pct"].mean(), 2),
            "median_overdrop_ratio": round(sub["overdrop_ratio"].median(), 2),
        }
        for h in [5, 10, 15, 20, 30]:
            s = sub[f"ret_{h}d"].dropna()
            a = sub[f"alpha_{h}d"].dropna()
            if len(s):
                out[f"t+{h}d"] = {
                    "avg_net_ret": round(s.mean(), 2),
                    "med_net_ret": round(s.median(), 2),
                    "win_rate": round((s > 0).mean() * 100.0, 1),
                    "avg_alpha": round(a.mean(), 2),
                }
        return out

    pf5 = bt5_df[bt5_df["regime"] == "Post-Floor"]
    results["bt5_post_dividend"] = {
        "all_post_floor_pure_cash": summarize_events(pf5[pf5["bonus_pct"] == 0]),
        "high_yield_ge5pct_catA": summarize_events(
            pf5[(pf5["bonus_pct"] == 0) & (pf5["yld_pct"] >= 5.0) & (pf5["category"] == "A")]
        ),
        "overdrop_gt_1_2x_div_catA": summarize_events(
            pf5[
                (pf5["bonus_pct"] == 0)
                & (pf5["overdrop_ratio"] >= 1.2)
                & (pf5["yld_pct"] >= 4.0)
                & (pf5["category"] == "A")
            ]
        ),
        "overdrop_and_uptrend_catA": summarize_events(
            pf5[
                (pf5["bonus_pct"] == 0)
                & (pf5["overdrop_ratio"] >= 1.1)
                & (pf5["yld_pct"] >= 4.0)
                & (pf5["above_sma50_pre"])
                & (pf5["category"] == "A")
            ]
        ),
        "with_bonus_dilution": summarize_events(pf5[pf5["bonus_pct"] > 0]),
        "full_sample_pure_cash_ge5pct": summarize_events(
            bt5_df[(bt5_df["bonus_pct"] == 0) & (bt5_df["yld_pct"] >= 5.0) & (bt5_df["category"] == "A")]
        ),
    }
    print(
        "  BT-5 Summary (Post-Floor Pure Cash Overdrop >= 1.2x):",
        results["bt5_post_dividend"]["overdrop_gt_1_2x_div_catA"],
        flush=True,
    )
    print(
        "  BT-5 Summary (Post-Floor High Yield >= 5% Cat A):",
        results["bt5_post_dividend"]["high_yield_ge5pct_catA"],
        flush=True,
    )

    # ==============================================================================
    # BACKTEST 6: HISTORICAL MULTI-BAGGER ANATOMY STUDY (>= +100% in 252-504 trading days)
    # ==============================================================================
    print("\n[BT-6] Running DSE Historical Multi-Bagger Anatomy Study...", flush=True)
    mb_cases = []
    for sym, df in ind_panel.items():
        meta = mdf_map.get(sym, {})
        if meta.get("sector") == "Mutual Funds":
            continue
        if len(df) < 260:
            continue
        # Find max forward 360-bar gain (approx 18 months) from any active day
        c = df["close"].to_numpy(dtype=float)
        dates = df.index
        best_gain = -999
        best_pair = None
        for i in range(60, len(df) - 120, 5):
            if not df["active"].iloc[i] or c[i] <= 0:
                continue
            win_end = min(i + 360, len(df))
            peak_j = i + int(np.argmax(c[i + 20 : win_end])) + 20
            gain = (c[peak_j] / c[i] - 1.0) * 100.0
            if gain > best_gain:
                best_gain = gain
                best_pair = (i, peak_j)
        if best_gain >= 100.0 and best_pair:
            i, j = best_pair
            t_start, t_peak = dates[i], dates[j]
            # Starting fundamentals
            pit_s = afdf[(afdf["ticker"] == sym) & (afdf["avail_date"] <= t_start)].sort_values("avail_date")
            f0 = pit_s.iloc[-1].to_dict() if len(pit_s) else {}
            pe0 = (c[i] / f0["eps"]) if (f0.get("eps") and f0["eps"] > 0.05) else np.nan
            pb0 = (c[i] / f0["nav"]) if (f0.get("nav") and f0["nav"] > 0.5) else np.nan
            mb_cases.append(
                {
                    "ticker": sym,
                    "category": meta.get("category"),
                    "sector": meta.get("sector"),
                    "start_date": t_start.strftime("%Y-%m-%d"),
                    "peak_date": t_peak.strftime("%Y-%m-%d"),
                    "days_to_peak": int(j - i),
                    "start_price": round(c[i], 2),
                    "peak_price": round(c[j], 2),
                    "gain_pct": round(best_gain, 1),
                    "paid_up_cr": round(meta.get("paid_up_cr") or np.nan, 1),
                    "start_pe": round(pe0, 1) if pd.notna(pe0) else np.nan,
                    "start_pb": round(pb0, 2) if pd.notna(pb0) else np.nan,
                    "start_roe": round(f0["roe"], 1) if pd.notna(f0.get("roe")) else np.nan,
                    "start_eps_yoy": round(f0["eps_yoy"], 1) if pd.notna(f0.get("eps_yoy")) else np.nan,
                }
            )

    bt6_df = pd.DataFrame(mb_cases).sort_values("gain_pct", ascending=False)
    bt6_df.to_csv(os.path.join(OUT_DIR, "bt6_multibagger_anatomy.csv"), index=False)
    cat_a_mb = bt6_df[bt6_df["category"] == "A"]
    results["bt6_multibagger_anatomy"] = {
        "total_2x_stocks": int(len(bt6_df)),
        "cat_A_2x_stocks": int(len(cat_a_mb)),
        "cat_A_median_paid_up_cr": round(float(cat_a_mb["paid_up_cr"].median()), 1)
        if len(cat_a_mb)
        else None,
        "cat_A_median_start_pe": round(float(cat_a_mb["start_pe"].dropna().median()), 1)
        if len(cat_a_mb["start_pe"].dropna())
        else None,
        "cat_A_median_start_pb": round(float(cat_a_mb["start_pb"].dropna().median()), 2)
        if len(cat_a_mb["start_pb"].dropna())
        else None,
        "cat_A_median_days_to_peak": int(cat_a_mb["days_to_peak"].median()) if len(cat_a_mb) else None,
        "top_sectors_cat_A": cat_a_mb["sector"].value_counts().head(6).to_dict(),
        "top_10_cat_A_examples": cat_a_mb.head(10)[
            ["ticker", "sector", "start_date", "peak_date", "gain_pct", "paid_up_cr", "start_pe", "start_pb"]
        ].to_dict(orient="records"),
    }
    print(
        "  BT-6 Summary:",
        {k: v for k, v in results["bt6_multibagger_anatomy"].items() if k != "top_10_cat_A_examples"},
        flush=True,
    )

    with open(os.path.join(OUT_DIR, "backtest_summary.json"), "w") as f:
        json.dump(results, f, indent=2)
    print("\nALL 6 BACKTESTS COMPLETE -> saved to reports/backtest_summary.json", flush=True)
