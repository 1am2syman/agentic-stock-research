"""
Deep Hypothesis Refinement & Factor Discovery for DSE Sleeves 3, 4, 5 (and 1, 2, 6 validation):
  - BT-3b: Regime-filtered & trend-guarded Range Trading (avoiding bear-market falling knives)
  - BT-4b: DSE Breakout Filtering (avoiding +9% circuit-spike traps, testing 2-day confirmation, DSEX regime, fundamentals)
  - BT-5b: Full Event-Time Curve (T-15 to T+60) around DSE Record Dates -> pinpointing exact Post-Dividend Swing Entry Window!
"""

import glob, json, os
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
    RT_COST = ROUND_TRIP
    POST_FLOOR_START = pd.Timestamp("2024-02-01")

    mdf = pd.read_csv(os.path.join(DATA_DIR, "master_fundamentals.csv"))
    edf = pd.read_csv(os.path.join(DATA_DIR, "dividend_events.csv"))
    mdf_map = mdf.set_index("ticker").to_dict(orient="index")

    def load_ohlcv(sym):
        return load_daily(workdir, sym, as_of)

    dsex = load_ohlcv("DSEX")
    if dsex is None or dsex.empty:
        raise ValueError("Missing DSEX history")
    dsex["sma20"] = dsex["close"].rolling(20).mean()
    dsex["sma50"] = dsex["close"].rolling(50).mean()
    dsex["bull_regime"] = dsex["close"] > dsex["sma20"]

    panel = {}
    for p in sorted(glob.glob(os.path.join(HIST_DIR, "*.csv"))):
        sym = os.path.basename(p).replace(".csv", "")
        if sym in ("DSEX", "DSES"):
            continue
        df = load_ohlcv(sym)
        if df is None or len(df) < 150:
            continue
        c, h, l, v = df["close"], df["high"], df["low"], df["volume"].fillna(0)
        df["turnover_cr"] = (c * v) / 1e7
        df["tcr10"] = df["turnover_cr"].rolling(10).mean()
        df["range10"] = np.subtract(h.rolling(10).max(), l.rolling(10).min()) / c.replace(0, np.nan)
        df["active"] = (df["range10"] > 0.008) & (df["tcr10"] >= 0.10)
        df = market_features(df)
        df["day_ret"] = c.pct_change() * 100.0
        panel[sym] = df

    def summarize(arr):
        s = pd.Series(arr).dropna()
        if len(s) == 0:
            return {"n": 0}
        w = s[s > 0]
        l = s[s <= 0]
        pf = (w.sum() / abs(l.sum())) if len(l) > 0 and abs(l.sum()) > 0 else np.inf
        return {
            "n": int(len(s)),
            "win%": round((s > 0).mean() * 100, 1),
            "avg%": round(s.mean(), 2),
            "med%": round(s.median(), 2),
            "pf": round(float(pf), 2),
        }

    # ==============================================================================
    # BT-3b: REGIME-GUARDED & REVERSAL-CONFIRMED RANGE TRADING
    # ==============================================================================
    print("=== [BT-3b] Range Trading Variants (Post-Floor from February 2024) ===", flush=True)
    bt3b_variants = {
        "V1_uptrend_pullback_catA_dsexBull": [],
        "V2_horizontal_channel_greenRev_catA": [],
        "V3_horizontal_channel_greenRev_dsexBull_catA": [],
    }
    for sym, df in panel.items():
        meta = mdf_map.get(sym, {})
        if meta.get("sector") == "Mutual Funds" or meta.get("category") != "A":
            continue
        if len(df) < 250:
            continue
        c, h, l, o = (
            df["close"].to_numpy(dtype=float),
            df["high"].to_numpy(dtype=float),
            df["low"].to_numpy(dtype=float),
            df["open"].to_numpy(dtype=float),
        )
        sma50, sma200 = df["sma50"].to_numpy(dtype=float), df["sma200"].to_numpy(dtype=float)
        adx, rsi, active, tcr = (
            df["adx14"].to_numpy(dtype=float),
            df["rsi14"].to_numpy(dtype=float),
            df["active"].to_numpy(dtype=bool),
            df["tcr10"].to_numpy(dtype=float),
        )
        dates = df.index
        dsex_bull = dsex["bull_regime"].reindex(dates, method="ffill").fillna(False).to_numpy(dtype=bool)

        for vname in bt3b_variants:
            last_exit = -1
            for i in range(200, len(df) - 25):
                if i <= last_exit or dates[i] < POST_FLOOR_START:
                    continue
                if not active[i] or np.isnan(tcr[i]) or tcr[i] < 0.25:
                    continue
                if np.isnan(sma200[i]) or np.isnan(adx[i]) or np.isnan(rsi[i]):
                    continue
                hi60, lo60 = np.max(h[i - 60 : i]), np.min(l[i - 60 : i])
                rng = (hi60 - lo60) / lo60 * 100.0 if lo60 > 0 else 0
                pos60 = (c[i] - lo60) / (hi60 - lo60) * 100.0 if hi60 > lo60 else 50
                # Reversal bar: green close (c[i] > c[i-1] and c[i] > o[i]) after being near support
                green_rev = (c[i] > c[i - 1]) and (c[i] >= o[i]) and (np.min(l[i - 3 : i + 1]) <= lo60 * 1.04)
                # Non-declining macro structure: price >= SMA200 * 0.96 and SMA50 >= SMA200 * 0.96
                not_downtrend = (c[i] >= sma200[i] * 0.96) and (sma50[i] >= sma200[i] * 0.96)

                cond = False
                if vname == "V1_uptrend_pullback_catA_dsexBull":
                    cond = (
                        dsex_bull[i]
                        and (c[i] > sma200[i])
                        and (10 <= rng <= 38)
                        and (pos60 <= 30)
                        and (rsi[i] <= 42)
                        and green_rev
                    )
                elif vname == "V2_horizontal_channel_greenRev_catA":
                    cond = (
                        not_downtrend and (adx[i] < 24) and (10 <= rng <= 35) and (pos60 <= 25) and green_rev
                    )
                elif vname == "V3_horizontal_channel_greenRev_dsexBull_catA":
                    cond = (
                        dsex_bull[i]
                        and not_downtrend
                        and (adx[i] < 24)
                        and (10 <= rng <= 35)
                        and (pos60 <= 25)
                        and green_rev
                    )

                if cond:
                    if not np.isfinite(o[i + 1]) or o[i + 1] <= 0:
                        continue
                    ep = o[i + 1]
                    stop = lo60 * 0.95
                    tgt = lo60 + 0.72 * (hi60 - lo60)
                    ex_p = c[min(i + 22, len(df) - 1)]
                    ex_j = min(i + 22, len(df) - 1)
                    for j in range(i + 1, min(i + 23, len(df))):
                        if l[j] <= stop:
                            ex_p = min(stop, o[j])
                            ex_j = j
                            break
                        if h[j] >= tgt:
                            ex_p = tgt
                            ex_j = j
                            break
                    bt3b_variants[vname].append((ex_p / ep - 1.0 - RT_COST) * 100.0)
                    last_exit = ex_j

    for k, v in bt3b_variants.items():
        print(f"  {k:48s}: {summarize(v)}")

    # ==============================================================================
    # BT-4b: DSE BREAKOUT FILTERING (ANTI-CIRCUIT-TRAP + 2-DAY CONFIRM + DSEX REGIME)
    # ==============================================================================
    print("\n=== [BT-4b] Confirmed Breakout Variants (Post-Floor from February 2024) ===", flush=True)
    bt4b = {
        "B1_base_catA_dsexBull_noChase(<=6.5%)": [],
        "B2_2dayHoldAboveBase_catA_dsexBull": [],
        "B3_2dayHold_aboveSMA200_catA_dsexBull": [],
        "B4_pullbackRetest_catA_dsexBull": [],
    }
    for sym, df in panel.items():
        meta = mdf_map.get(sym, {})
        if meta.get("sector") == "Mutual Funds" or meta.get("category") != "A":
            continue
        if len(df) < 250:
            continue
        c, h, l, o = (
            df["close"].to_numpy(dtype=float),
            df["high"].to_numpy(dtype=float),
            df["low"].to_numpy(dtype=float),
            df["open"].to_numpy(dtype=float),
        )
        sma50, sma200, atr = (
            df["sma50"].to_numpy(dtype=float),
            df["sma200"].to_numpy(dtype=float),
            df["atr14"].to_numpy(dtype=float),
        )
        rvol, dret = df["rel_vol"].to_numpy(dtype=float), df["day_ret"].to_numpy(dtype=float)
        active, tcr = df["active"].to_numpy(dtype=bool), df["tcr10"].to_numpy(dtype=float)
        dates = df.index
        dsex_bull = dsex["bull_regime"].reindex(dates, method="ffill").fillna(False).to_numpy(dtype=bool)

        for bname in bt4b:
            last_exit = -1
            for i in range(200, len(df) - 35):
                if i <= last_exit or dates[i] < POST_FLOOR_START:
                    continue
                if not active[i] or np.isnan(tcr[i]) or tcr[i] < 0.25 or not dsex_bull[i]:
                    continue
                base_hi = np.max(h[i - 45 : i])
                base_lo = np.min(l[i - 45 : i])
                base_rng = (base_hi - base_lo) / base_lo * 100.0 if base_lo > 0 else 999
                if not (4.0 <= base_rng <= 24.0):
                    continue
                if np.isnan(sma50[i]) or c[i] <= sma50[i]:
                    continue

                entry_j = None
                if bname == "B1_base_catA_dsexBull_noChase(<=6.5%)":
                    if c[i] > base_hi * 1.008 and 1.0 <= dret[i] <= 6.5 and rvol[i] >= 1.6:
                        entry_j = i + 1
                elif bname == "B2_2dayHoldAboveBase_catA_dsexBull":
                    # Day i breaks out on volume; Day i+1 HOLDS close > base_hi -> enter Day i+2 open
                    if (
                        c[i] > base_hi * 1.005
                        and rvol[i] >= 1.6
                        and c[i + 1] > base_hi
                        and c[i + 1] >= c[i] * 0.97
                    ):
                        entry_j = i + 2
                elif bname == "B3_2dayHold_aboveSMA200_catA_dsexBull":
                    if (
                        not np.isnan(sma200[i])
                        and c[i] > sma200[i]
                        and c[i] > base_hi * 1.005
                        and rvol[i] >= 1.6
                        and c[i + 1] > base_hi
                        and c[i + 1] >= c[i] * 0.97
                    ):
                        entry_j = i + 2
                elif bname == "B4_pullbackRetest_catA_dsexBull":
                    # Breakout at i, pulls back within 2% of base_hi on days i+2..i+6 and closes green above base_hi
                    if c[i] > base_hi * 1.01 and rvol[i] >= 1.6:
                        for k in range(i + 2, min(i + 7, len(df) - 30)):
                            if l[k] <= base_hi * 1.02 and c[k] > base_hi and c[k] > o[k]:
                                entry_j = k + 1
                                break

                if entry_j is not None and entry_j < len(df) - 25:
                    if not np.isfinite(o[entry_j]) or o[entry_j] <= 0:
                        continue
                    ep = o[entry_j]
                    stop = max(ep - 2.0 * atr[entry_j - 1], base_hi * 0.94)
                    peak = ep
                    ex_p = c[min(entry_j + 30, len(df) - 1)]
                    ex_k = min(entry_j + 30, len(df) - 1)
                    for k in range(entry_j, min(entry_j + 31, len(df))):
                        if h[k] > peak:
                            peak = h[k]
                            stop = max(stop, peak - 2.5 * atr[k])
                        if c[k] < stop:
                            ex_p = c[k]
                            ex_k = k
                            break
                    bt4b[bname].append((ex_p / ep - 1.0 - RT_COST) * 100.0)
                    last_exit = ex_k

    for k, v in bt4b.items():
        print(f"  {k:48s}: {summarize(v)}")

    # ==============================================================================
    # BT-5b: FULL EVENT-TIME CURVE AROUND DSE RECORD DATES (T-15 -> T+60)
    # ==============================================================================
    print(
        "\n=== [BT-5b] Post-Dividend Event-Time Curve (Pure Cash >= 4% Yield, Cat A, Post-Floor) ===",
        flush=True,
    )
    # Test EVERY entry offset (T-15 pre-record, T+1 ex-day close, T+3, T+5, T+7, T+10 post-washout!)
    # and exit horizons (+10d, +20d, +30d, +45d)
    curve_rows = []
    for ev in edf.to_dict(orient="records"):
        sym = ev["ticker"]
        if sym not in panel or ev["sector"] == "Mutual Funds" or ev["category"] != "A":
            continue
        cash_bdt = float(ev["cash_bdt"] or 0.0)
        bonus_pct = float(ev["bonus_pct"] or 0.0)
        if cash_bdt <= 0 or bonus_pct > 0:
            continue
        rec_dt = pd.Timestamp(str(ev["record_date"]))
        if not isinstance(rec_dt, pd.Timestamp):
            continue
        if rec_dt < POST_FLOOR_START or rec_dt > as_of:
            continue
        df = panel[sym]
        pre = df.loc[df.index < rec_dt]
        post = df.loc[df.index > rec_dt]
        if len(pre) < 20 or len(post) < 46:
            continue
        if not pre["active"].iloc[-1]:
            continue
        p_cum = pre["close"].iloc[-1]
        yld = cash_bdt / p_cum * 100.0
        if yld < 4.0 or yld > 25.0:
            continue

        # Theoretical ex-dividend parity price = p_cum - cash_bdt
        p_parity = p_cum - cash_bdt
        # Record price relative to parity at T+0 (ex-day=post[0]), T+2, T+4, T+6, T+9, T+14, T+19, T+29, T+44
        row = {
            "ticker": sym,
            "record_date": ev["record_date"],
            "yld": yld,
            "p_cum": p_cum,
            "p_parity": p_parity,
        }
        # Pre-record drift (T-15 -> T_cum)
        row["pre_15d_ret"] = (p_cum / pre["close"].iloc[-16] - 1.0 - RT_COST) * 100.0
        for off in [0, 2, 4, 6, 9, 14, 19, 29, 44]:
            row[f"rel_parity_t{off}"] = (post["close"].iloc[off] / p_parity - 1.0) * 100.0
            row[f"p_t{off}"] = post["close"].iloc[off]
            row[f"dsex_t{off}"] = dsex["close"].asof(post.index[off])
        # Also check: did price drop below parity by >= 3% during T+0..T+9 (washout)?
        min_wash = post["close"].iloc[:10].min()
        row["washout_below_parity_pct"] = (min_wash / p_parity - 1.0) * 100.0
        # Entry on FIRST green close after dropping >= 3% below parity during T+1..T+12
        wash_entry_ret20 = np.nan
        wash_entry_ret30 = np.nan
        wash_alpha30 = np.nan
        for k in range(1, 13):
            if (
                post["close"].iloc[k] <= p_parity * 0.97
                and post["close"].iloc[k] > post["open"].iloc[k]
                and post["close"].iloc[k] > post["close"].iloc[k - 1]
            ):
                ep = post["close"].iloc[k]
                if k + 20 < len(post):
                    wash_entry_ret20 = (post["close"].iloc[k + 20] / ep - 1.0 - RT_COST) * 100.0
                if k + 30 < len(post):
                    wash_entry_ret30 = (post["close"].iloc[k + 30] / ep - 1.0 - RT_COST) * 100.0
                    ds0 = dsex["close"].asof(post.index[k])
                    ds1 = dsex["close"].asof(post.index[k + 30])
                    wash_alpha30 = wash_entry_ret30 - ((float(str(ds1)) / float(str(ds0)) - 1.0) * 100.0)
                break
        row["wash_bounce_20d"] = wash_entry_ret20
        row["wash_bounce_30d"] = wash_entry_ret30
        row["wash_alpha_30d"] = wash_alpha30
        # Also test DSEX-bull conditioned entry at T+5 -> T+30 (strictly point-in-time at post.index[4], zero lookahead)
        row["dsex_bull_t5"] = bool(dsex["bull_regime"].asof(post.index[4]))
        curve_rows.append(row)

    cdf = pd.DataFrame(curve_rows)
    print(f"Total clean Post-Floor Cat-A Pure-Cash (>=4% yield) events: {len(cdf)}")
    print("  Pre-Record Run-up (T-15 -> T_cum, net of 0.5% cost):", summarize(cdf["pre_15d_ret"]))
    print("  Mean % vs Ex-Div Parity (P_cum - CashDiv) by trading day post-record:")
    for off in [0, 2, 4, 6, 9, 14, 19, 29, 44]:
        print(
            f"    T+{off + 1:2d}: mean={cdf[f'rel_parity_t{off}'].mean():+6.2f}%, median={cdf[f'rel_parity_t{off}'].median():+6.2f}%"
        )

    # Entry/exit matrix
    for e_off, x_off, label in [
        (0, 19, "Buy T+1 -> Sell T+20 (All)"),
        (4, 29, "Buy T+5 -> Sell T+30 (All)"),
        (6, 29, "Buy T+7 -> Sell T+30 (All)"),
        (9, 44, "Buy T+10 -> Sell T+45 (All)"),
    ]:
        r = (cdf[f"p_t{x_off}"] / cdf[f"p_t{e_off}"] - 1.0 - RT_COST) * 100.0
        a = r - (cdf[f"dsex_t{x_off}"] / cdf[f"dsex_t{e_off}"] - 1.0) * 100.0
        print(f"  {label:32s}: {summarize(r)} | alpha_avg={a.mean():+.2f}%")

    sub_bull = cdf[cdf["dsex_bull_t5"]]
    for e_off, x_off, label in [
        (4, 29, "Buy T+5 -> Sell T+30 (DSEX>SMA20)"),
        (6, 29, "Buy T+7 -> Sell T+30 (DSEX>SMA20)"),
        (9, 44, "Buy T+10 -> Sell T+45 (DSEX>SMA20)"),
    ]:
        r = (sub_bull[f"p_t{x_off}"] / sub_bull[f"p_t{e_off}"] - 1.0 - RT_COST) * 100.0
        a = r - (sub_bull[f"dsex_t{x_off}"] / sub_bull[f"dsex_t{e_off}"] - 1.0) * 100.0
        print(f"  {label:36s}: {summarize(r)} | alpha_avg={a.mean():+.2f}%")

    print("  Post-Washout Green Reversal (>=3% below parity) -> +20d:", summarize(cdf["wash_bounce_20d"]))
    print(
        "  Post-Washout Green Reversal (>=3% below parity) -> +30d:",
        summarize(cdf["wash_bounce_30d"]),
        f"| alpha_avg={cdf['wash_alpha_30d'].dropna().mean():+.2f}%",
    )

    # Save refined backtest summary
    refined = {
        "bt3b_range": {k: summarize(v) for k, v in bt3b_variants.items()},
        "bt4b_breakout": {k: summarize(v) for k, v in bt4b.items()},
        "bt5b_post_div": {
            "n_events": int(len(cdf)),
            "pre_15d_runup": summarize(cdf["pre_15d_ret"]),
            "parity_curve": {
                f"T+{off + 1}": round(float(cdf[f"rel_parity_t{off}"].mean()), 2)
                for off in [0, 2, 4, 6, 9, 14, 19, 29, 44]
            },
            "washout_green_rev_20d": summarize(cdf["wash_bounce_20d"]),
            "washout_green_rev_30d": summarize(cdf["wash_bounce_30d"]),
            "dsex_bull_t5_to_t30": summarize((sub_bull["p_t29"] / sub_bull["p_t4"] - 1.0 - RT_COST) * 100.0),
            "dsex_bull_t10_to_t45": summarize((sub_bull["p_t44"] / sub_bull["p_t9"] - 1.0 - RT_COST) * 100.0),
        },
    }
    json.dump(refined, open(os.path.join(OUT_DIR, "backtest_refined.json"), "w"), indent=2)
    cdf.to_csv(os.path.join(OUT_DIR, "bt5b_event_curve.csv"), index=False)
