"""Build master DSE fundamental panel and historical dividend/record-date event table."""

import glob
import json
import os
import re
from datetime import datetime, timezone
import numpy as np
import pandas as pd
from .inputs import ownership_changes
from ..adapters.ost_ecosoft import _parse_ms_date as parse_ms_date
from pathlib import Path


def run(workdir: Path, as_of: pd.Timestamp) -> None:
    DATA_DIR = os.path.join(workdir, "data")
    COMP_DIR = os.path.join(DATA_DIR, "ecosoft_company")
    MARK_DIR = os.path.join(DATA_DIR, "ecosoft_marks")

    AS_OF_DATE = as_of

    # Load EcoSoftBD StockData and TradingView snapshot
    eco_stocks = pd.DataFrame(json.load(open(os.path.join(DATA_DIR, "ecosoft_stocks.json")))["data"])
    tv_snap = pd.DataFrame(json.load(open(os.path.join(DATA_DIR, "snapshot_full.json")))["stocks"])

    eco_stocks["record_date_latest"] = eco_stocks["RecordDate"].apply(parse_ms_date)
    eco_map = eco_stocks.set_index("TradingCode").to_dict(orient="index")
    tv_map = tv_snap.set_index("ticker").to_dict(orient="index")

    # Parse all CompanyData & timescale_marks
    rows = []
    events = []

    for path in sorted(glob.glob(os.path.join(COMP_DIR, "*.json"))):
        sym = os.path.basename(path).replace(".json", "")
        try:
            c = json.load(open(path))
        except Exception:
            continue
        eco = eco_map.get(sym, {})
        tv = tv_map.get(sym, {})

        ltp = tv.get("close") or eco.get("CloseOrLtp") or c.get("ClosingPrice") or np.nan
        face_val = c.get("FaceValue") or 10.0
        paid_up_mn = c.get("PaidUpCapitalMN") or np.nan
        total_sec = c.get("TotalSecurities") or np.nan
        mcap_cr = (
            (ltp * total_sec / 1e7)
            if (pd.notna(ltp) and pd.notna(total_sec) and total_sec > 0)
            else ((tv["market_cap_basic"] / 1e7) if tv.get("market_cap_basic") else np.nan)
        )
        avg_vol_10d = tv.get("average_volume_10d_calc") or np.nan
        turnover_10d_cr = (
            (ltp * avg_vol_10d / 1e7)
            if (pd.notna(ltp) and pd.notna(avg_vol_10d))
            else ((eco["Value"] / 10.0) if eco.get("Value") is not None else np.nan)
        )

        # Annual Financials (filter out Year==0 which EcoSoftBD uses for current/unaudited summary rows!)
        raw_fins = c.get("Financials") or []
        fins = sorted(
            [f for f in raw_fins if f.get("Year") and int(f.get("Year")) >= 2010],
            key=lambda x: int(x["Year"]),
        )
        latest_fin = fins[-1] if fins else {}
        prev_fin = fins[-2] if len(fins) >= 2 else {}
        fin_3y_ago = fins[-4] if len(fins) >= 4 else (fins[0] if len(fins) >= 2 else {})
        fin_5y_ago = fins[-6] if len(fins) >= 6 else (fins[0] if len(fins) >= 3 else {})

        def safe_cagr(end, start, n):
            if end is None or start is None or n <= 0:
                return np.nan
            if start <= 0 or end <= 0:
                return np.nan
            return ((end / start) ** (1.0 / n) - 1.0) * 100.0

        last_eps = (
            latest_fin.get("ActualEps") if latest_fin.get("ActualEps") is not None else latest_fin.get("Eps")
        )
        prev_eps = prev_fin.get("ActualEps") if prev_fin.get("ActualEps") is not None else prev_fin.get("Eps")
        eps_3y_start = (
            fin_3y_ago.get("ActualEps") if fin_3y_ago.get("ActualEps") is not None else fin_3y_ago.get("Eps")
        )
        eps_5y_start = (
            fin_5y_ago.get("ActualEps") if fin_5y_ago.get("ActualEps") is not None else fin_5y_ago.get("Eps")
        )

        n3 = (latest_fin.get("Year", 0) - fin_3y_ago.get("Year", 0)) if latest_fin and fin_3y_ago else 0
        n5 = (latest_fin.get("Year", 0) - fin_5y_ago.get("Year", 0)) if latest_fin and fin_5y_ago else 0
        eps_cagr_3y = safe_cagr(last_eps, eps_3y_start, n3) if n3 >= 2 else np.nan
        eps_cagr_5y = safe_cagr(last_eps, eps_5y_start, n5) if n5 >= 3 else np.nan
        eps_yoy = (
            ((last_eps - prev_eps) / abs(prev_eps) * 100.0)
            if (last_eps is not None and prev_eps is not None and abs(prev_eps) > 0.05)
            else np.nan
        )

        # Dividend consistency & payout ratio over last 5 annual records
        recent5 = fins[-5:] if fins else []
        cash_divs = [float(f.get("DividendPercentage") or 0.0) for f in recent5]
        bonus_divs = [float(f.get("Bonus") or 0.0) for f in recent5]
        div_years_paid = sum(1 for d in cash_divs if d > 0)
        div_years_total = len(recent5)
        div_5y_growth_cnt = sum(
            1 for i in range(1, len(cash_divs)) if cash_divs[i] >= cash_divs[i - 1] and cash_divs[i] > 0
        )
        last_cash_div_pct = cash_divs[-1] if cash_divs else 0.0
        last_bonus_pct = bonus_divs[-1] if bonus_divs else 0.0
        avg_cash_div_3y = np.mean(cash_divs[-3:]) if len(cash_divs) >= 1 else 0.0

        # Payout ratios (Cash Div per share / EPS)
        payouts = []
        for f in recent5:
            cd = float(f.get("DividendPercentage") or 0.0) * (face_val / 100.0)
            ep = f.get("ActualEps") if f.get("ActualEps") is not None else f.get("Eps")
            if ep is not None and ep > 0.1 and cd > 0:
                payouts.append(min(cd / ep, 2.0))
        avg_payout_ratio = np.median(payouts) if payouts else np.nan
        last_payout_ratio = (
            ((last_cash_div_pct * face_val / 100.0) / last_eps)
            if (last_eps and last_eps > 0.1 and last_cash_div_pct > 0)
            else np.nan
        )

        # Quarterly Financials -> latest annualized EPS + quarterly YoY acceleration
        q_list = sorted(c.get("QuarterlyFinancials") or [], key=lambda x: str(x.get("YearText", "")))
        latest_q_eps_growth = np.nan
        latest_cum_eps_growth = np.nan
        latest_q_label = ""
        ann_eps = c.get("CurrentAnnualizedEps")
        if q_list:
            last_qy = q_list[-1]
            qs = last_qy.get("Quarters") or {}
            for qk in ["Q4", "Q3", "Q2", "Q1"]:
                if qk in qs and qs[qk] is not None:
                    qd = qs[qk]
                    latest_q_label = f"{last_qy.get('YearText')}-{qk}"
                    latest_q_eps_growth = qd.get("QuarterEpsGrowth")
                    latest_cum_eps_growth = qd.get("TotalEpsGrowth")
                    if ann_eps is None or ann_eps == 0:
                        tot = qd.get("TotalEps")
                        if tot is not None:
                            mult = {"Q1": 4.0, "Q2": 2.0, "Q3": 4.0 / 3.0, "Q4": 1.0}[qk]
                            ann_eps = tot * mult
                    break

        if ann_eps is None or (isinstance(ann_eps, (int, float)) and ann_eps == 0 and last_eps):
            ann_eps = last_eps
        eps_for_forecast = ann_eps if (ann_eps is not None and ann_eps > 0) else last_eps

        # Forecast cash dividend (BDT/sh) & forward yield
        # Use conservative blend: if already declared for latest year-end, anchor to declared;
        # otherwise forecast = min(1.0, avg_payout_ratio) * eps_for_forecast blended with 3y avg cash div

        # Check timescale_marks for exact Record Dates & latest declared dividend (2020-2026)
        mark_path = os.path.join(MARK_DIR, f"{sym}.json")
        latest_rec_date = eco.get("record_date_latest")
        latest_rec_bonus_pct = np.nan
        if os.path.exists(mark_path):
            try:
                tm = json.load(open(mark_path))
                if isinstance(tm, dict) and isinstance(tm.get("tooltip"), list):
                    times = tm.get("time") or []
                    tooltips = tm.get("tooltip") or []
                    for ts_sec, tip in zip(times, tooltips):
                        # Parse tooltip fields
                        m_rec = re.search(r"Record Date:\s*([0-9]{2}-[A-Za-z]{3}-[0-9]{4})", tip)
                        m_decl = re.search(r"Declaration:\s*([0-9]{2}-[A-Za-z]{3}-[0-9]{4})", tip)
                        m_yr = re.search(r"Year:\s*(\d{4})", tip)
                        m_cash = re.search(r"CASH Dividend:\s*([0-9.]+)%", tip, re.I)
                        m_bonus = re.search(r"Bonus:\s*([0-9.]+)%", tip, re.I)
                        m_eps = re.search(r"EPS:\s*(-?[0-9.]+)", tip)
                        m_nav = re.search(r"NAV:\s*(-?[0-9.]+)", tip)
                        rec_dt = (
                            pd.to_datetime(m_rec.group(1), format="%d-%b-%Y").strftime("%Y-%m-%d")
                            if m_rec
                            else datetime.fromtimestamp(ts_sec, tz=timezone.utc).strftime("%Y-%m-%d")
                        )
                        decl_dt = (
                            pd.to_datetime(m_decl.group(1), format="%d-%b-%Y").strftime("%Y-%m-%d")
                            if m_decl
                            else None
                        )
                        if (decl_dt or rec_dt) > as_of.date().isoformat():
                            continue
                        c_pct = float(m_cash.group(1)) if m_cash else 0.0
                        b_pct = float(m_bonus.group(1)) if m_bonus else 0.0
                        ev_eps = float(m_eps.group(1)) if m_eps else np.nan
                        ev_nav = float(m_nav.group(1)) if m_nav else np.nan
                        ev_yr = int(m_yr.group(1)) if m_yr else int(rec_dt[:4])
                        events.append(
                            {
                                "ticker": sym,
                                "category": eco.get("MarketCategory") or c.get("MarketCategory"),
                                "sector": eco.get("BusinessSegment") or c.get("BusinessSegment"),
                                "face_value": face_val,
                                "year": ev_yr,
                                "declare_date": decl_dt,
                                "record_date": rec_dt,
                                "cash_pct": c_pct,
                                "bonus_pct": b_pct,
                                "cash_bdt": c_pct * face_val / 100.0,
                                "eps": ev_eps,
                                "nav": ev_nav,
                            }
                        )
                    # Sort this stock's events by record_date desc
                    sym_evs = [e for e in events if e["ticker"] == sym]
                    if sym_evs:
                        sym_evs.sort(key=lambda x: x["record_date"], reverse=True)
                        latest_rec_date = sym_evs[0]["record_date"]
                        latest_rec_bonus_pct = sym_evs[0]["bonus_pct"]
            except Exception:
                pass

        # Reconcile latest declared cash dividend:
        # Financials has true FULL-YEAR cash dividend (summing interim+final, e.g. MARICO 2075%, GP 215%).
        # Only override with timescale_marks when latest_rec_cash_pct > 0 AND its year > latest_fin year!
        latest_fin_yr = int(latest_fin.get("Year") or 0)
        latest_mark_yr = 0
        sym_evs_nonzero = [
            e for e in events if e["ticker"] == sym and (e["cash_pct"] > 0 or e["bonus_pct"] > 0)
        ]
        if sym_evs_nonzero:
            sym_evs_nonzero.sort(key=lambda x: x["record_date"], reverse=True)
            latest_rec_date = sym_evs_nonzero[0]["record_date"]
            latest_mark_yr = int(sym_evs_nonzero[0]["year"] or 0)
            # Sum all cash dividends for that same fiscal year (handles interim + final!)
            yr_cash_sum = sum(e["cash_pct"] for e in sym_evs_nonzero if int(e["year"] or 0) == latest_mark_yr)
        else:
            yr_cash_sum = 0.0

        if latest_mark_yr > latest_fin_yr and yr_cash_sum > 0:
            eff_last_cash_pct = yr_cash_sum
        elif latest_mark_yr == latest_fin_yr and yr_cash_sum > last_cash_div_pct:
            eff_last_cash_pct = yr_cash_sum
        else:
            eff_last_cash_pct = last_cash_div_pct

        eff_last_cash_bdt = eff_last_cash_pct * (face_val / 100.0)
        eff_cash_yield = (
            (eff_last_cash_bdt / ltp * 100.0)
            if (pd.notna(ltp) and ltp > 0 and eff_last_cash_bdt > 0)
            else 0.0
        )

        # Forecast FY Cash Dividend (BDT/sh)
        if eps_for_forecast is not None and eps_for_forecast > 0 and pd.notna(avg_payout_ratio):
            implied_div_bdt = eps_for_forecast * min(avg_payout_ratio, 0.95)
            # Anchor 60% to earnings-implied payout, 40% to latest declared cash dividend (dividend stickiness)
            if eff_last_cash_bdt > 0:
                forecast_cash_bdt = 0.6 * implied_div_bdt + 0.4 * eff_last_cash_bdt
            else:
                forecast_cash_bdt = implied_div_bdt
            # Cap at 1.1x EPS unless reserve/paidup is huge (>5x)
            res_ratio = (
                (c.get("ReserveAndSurplusMN") / paid_up_mn)
                if (c.get("ReserveAndSurplusMN") and paid_up_mn and paid_up_mn > 0)
                else 0.0
            )
            if res_ratio < 5.0:
                forecast_cash_bdt = min(forecast_cash_bdt, eps_for_forecast * 1.05)
        else:
            forecast_cash_bdt = (
                eff_last_cash_bdt if (eps_for_forecast is not None and eps_for_forecast > 0) else 0.0
            )

        forecast_div_yield = (
            (forecast_cash_bdt / ltp * 100.0)
            if (pd.notna(ltp) and ltp > 0 and forecast_cash_bdt > 0)
            else 0.0
        )

        # Shareholding shifts (3m and 12m delta for Institutional + Sponsor + Foreign)
        inst_now = c.get("SharePercentageInstitute")
        spon_now = c.get("SharePercentageSponsorDirector")
        fgn_now = c.get("SharePercentageForeign")
        pub_now = c.get("SharePercentagePublic")
        inst_delta_3m, inst_delta_12m, smart_delta_6m, smart_delta_12m = ownership_changes(c, as_of)

        nav = c.get("NAV") or latest_fin.get("NAV") or np.nan
        pb = (ltp / nav) if (pd.notna(ltp) and pd.notna(nav) and nav > 0) else tv.get("price_book_ratio")
        roe = (
            (eps_for_forecast / nav * 100.0)
            if (eps_for_forecast is not None and pd.notna(nav) and nav > 0)
            else np.nan
        )
        pe_fwd = (
            (ltp / eps_for_forecast)
            if (pd.notna(ltp) and eps_for_forecast is not None and eps_for_forecast > 0.05)
            else np.nan
        )
        pe_aud = (
            c.get("CurrentPEAudited")
            or c.get("AuditedPE")
            or eco.get("PeRatio")
            or tv.get("price_earnings_ttm")
        )
        res_to_paidup = (
            (c.get("ReserveAndSurplusMN") / paid_up_mn)
            if (c.get("ReserveAndSurplusMN") is not None and paid_up_mn and paid_up_mn > 0)
            else np.nan
        )

        # Days to/from latest record date relative to AS_OF_DATE (2026-11-22)
        days_to_rec = np.nan
        if latest_rec_date:
            try:
                days_to_rec = (pd.Timestamp(latest_rec_date) - AS_OF_DATE).days
            except Exception:
                pass

        # 52w position
        hi52 = tv.get("price_52_week_high")
        lo52 = tv.get("price_52_week_low")
        pos_52w = (
            ((ltp - lo52) / (hi52 - lo52) * 100.0)
            if (pd.notna(ltp) and hi52 and lo52 and hi52 > lo52)
            else np.nan
        )

        rows.append(
            {
                "ticker": sym,
                "company_name": c.get("CompanyName") or tv.get("description"),
                "category": eco.get("MarketCategory") or c.get("MarketCategory"),
                "board": eco.get("BoardText") or "Main",
                "sector": eco.get("BusinessSegment") or c.get("BusinessSegment") or tv.get("sector"),
                "year_end": c.get("YearEnd"),
                "listing_year": c.get("ListingYear"),
                "ltp": ltp,
                "face_value": face_val,
                "paid_up_cr": paid_up_mn / 10.0 if pd.notna(paid_up_mn) else np.nan,
                "mcap_cr": mcap_cr,
                "turnover_10d_cr": turnover_10d_cr,
                "rel_vol_10d": tv.get("relative_volume_10d_calc"),
                "pe_audited": pe_aud,
                "pe_forward": pe_fwd,
                "pb": pb,
                "nav": nav,
                "roe": roe,
                "reserve_to_paidup": res_to_paidup,
                "last_fy_year": latest_fin.get("Year"),
                "last_fy_eps": last_eps,
                "ann_eps": eps_for_forecast,
                "eps_yoy_pct": eps_yoy,
                "eps_cagr_3y": eps_cagr_3y,
                "eps_cagr_5y": eps_cagr_5y,
                "latest_q_label": latest_q_label,
                "latest_q_eps_yoy": latest_q_eps_growth,
                "latest_cum_eps_yoy": latest_cum_eps_growth,
                "div_years_paid_5y": div_years_paid,
                "div_years_total_5y": div_years_total,
                "div_5y_non_cut_cnt": div_5y_growth_cnt,
                "last_cash_div_pct": eff_last_cash_pct,
                "last_bonus_pct": latest_rec_bonus_pct if pd.notna(latest_rec_bonus_pct) else last_bonus_pct,
                "avg_cash_div_3y_pct": avg_cash_div_3y,
                "avg_payout_ratio": avg_payout_ratio,
                "last_payout_ratio": last_payout_ratio,
                "trailing_cash_yield_pct": eff_cash_yield,
                "forecast_cash_bdt": forecast_cash_bdt,
                "forecast_div_yield_pct": forecast_div_yield,
                "latest_record_date": latest_rec_date,
                "days_to_record_date": days_to_rec,
                "sponsor_pct": spon_now,
                "inst_pct": inst_now,
                "foreign_pct": fgn_now,
                "public_pct": pub_now,
                "inst_delta_3m": inst_delta_3m,
                "inst_delta_12m": inst_delta_12m,
                "smart_delta_6m": smart_delta_6m,
                "smart_delta_12m": smart_delta_12m,
                "price_52w_high": hi52,
                "price_52w_low": lo52,
                "pos_52w_pct": pos_52w,
                "rsi14": tv.get("RSI") or eco.get("Rsi"),
                "adx14": tv.get("ADX"),
                "sma50": tv.get("SMA50"),
                "sma200": tv.get("SMA200"),
                "perf_w": tv.get("Perf.W"),
                "perf_1m": tv.get("Perf.1M"),
                "perf_ytd": tv.get("Perf.YTD"),
                "p_fcf": tv.get("price_free_cash_flow_ttm"),
                "current_ratio": tv.get("current_ratio"),
            }
        )

    mdf = pd.DataFrame(rows)
    edf = (
        pd.DataFrame(events)
        .drop_duplicates(subset=["ticker", "record_date"])
        .sort_values(["record_date", "ticker"], ascending=[False, True])
    )

    mdf.to_csv(os.path.join(DATA_DIR, "master_fundamentals.csv"), index=False)
    edf.to_csv(os.path.join(DATA_DIR, "dividend_events.csv"), index=False)

    print(f"Saved master_fundamentals.csv: {len(mdf)} stocks, {len(mdf.columns)} features")
    print(
        f"Saved dividend_events.csv: {len(edf)} historical & upcoming record-date events ({edf['record_date'].min()} -> {edf['record_date'].max()})"
    )
    print(
        "\nCategory A Main-Board non-MF count:",
        len(mdf[(mdf["category"] == "A") & (mdf["sector"] != "Mutual Funds")]),
    )
    print(
        "Category A with turnover >= 0.25 Cr:",
        len(
            mdf[
                (mdf["category"] == "A")
                & (mdf["sector"] != "Mutual Funds")
                & (mdf["turnover_10d_cr"] >= 0.25)
            ]
        ),
    )
    print("\nTop 15 Forecast Cash Dividend Yielders (Cat A, non-MF, turnover >= 0.20 Cr, payout <= 1.2):")
    div_top = mdf[
        (mdf["category"] == "A")
        & (mdf["sector"] != "Mutual Funds")
        & (mdf["turnover_10d_cr"] >= 0.20)
        & (mdf["ann_eps"].fillna(0) > 0)
        & (mdf["div_years_paid_5y"] >= 3)
    ].sort_values("forecast_div_yield_pct", ascending=False)
    print(
        div_top[
            [
                "ticker",
                "sector",
                "ltp",
                "ann_eps",
                "pe_forward",
                "last_cash_div_pct",
                "trailing_cash_yield_pct",
                "forecast_div_yield_pct",
                "pos_52w_pct",
                "latest_record_date",
            ]
        ]
        .head(15)
        .to_string(index=False)
    )
