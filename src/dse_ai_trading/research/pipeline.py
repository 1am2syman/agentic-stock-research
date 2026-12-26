"""Create one immutable research run from a matching set of raw inputs."""

from __future__ import annotations

import csv
import json
import math
import shutil
from collections import defaultdict
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from ..adapters.ecosoft_local import load_history_corpus, load_peer_metadata_map
from ..contracts import SnapshotQuote, SourceInfo, VerdictCode
from ..core.backtest import LOW_SAMPLE_THRESHOLD
from ..core.chart_patterns import Bar, analyze_window
from ..adapters.lankabd import lankabd_urls
from ..renderers.dossier import render_institutional_dossier
from .figures import figures
from ..orchestrator import analyze_ticker
from ..storage.memory import BST, MemoryStore, normalize_ticker
from ..renderers.investor import render_investor, SLEEVE_LABELS
from . import backtests, dividends, events, fundamentals, screens
from .audit import assess, dated_filing, number, revaluation_pct
from .inputs import read_object, snapshot_date
from .portfolio import allocate, risk
from .rotation import rotation
from .statistics import evidence
from .solvency import build_solvency

SLEEVES = ("dividend", "growth", "buy_zone", "breakout", "post_div", "multibagger", "sector_rotation")


def copy_inputs(source: Path, work: Path) -> None:
    data = work / "data"
    data.mkdir()
    for name in (
        "snapshot_full.json",
        "ecosoft_stocks.json",
        "tv_balance_sheet.csv",
        "ecosoft_agm.json",
        "ecosoft_news.json",
        "index.json",
    ):
        if name in ("ecosoft_agm.json", "ecosoft_news.json", "index.json") and not (source / name).exists():
            continue
        shutil.copyfile(source / name, data / name)
    for name, extension in [("history", "csv"), ("ecosoft_company", "json"), ("ecosoft_marks", "json")]:
        dest = data / name
        dest.mkdir()
        for path in sorted((source / name).glob("*." + extension)):
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"Expected regular input file {path.name}")
            normalize_ticker(path.stem)
            shutil.copyfile(path, dest / path.name)
        if not any(dest.iterdir()):
            raise ValueError(f"Missing {name} inputs")


def read_quotes(data: Path) -> tuple[dict[str, SnapshotQuote], datetime]:
    snap = read_object(data / "snapshot_full.json")
    at = datetime.fromisoformat(snap["as_of"])
    at = at.astimezone(BST) if at.tzinfo else at.replace(tzinfo=BST)
    quotes = {}
    for row in snap["stocks"]:
        symbol = normalize_ticker(row["ticker"])
        price = number(row.get("close"))
        if price is None or price <= 0:
            continue
        quotes[symbol] = SnapshotQuote(
            symbol,
            row.get("description") or symbol,
            price,
            number(row.get("open")) or price,
            number(row.get("high")) or price,
            number(row.get("low")) or price,
            number(row.get("change")) or 0,
            number(row.get("volume")) or 0,
            industry=row.get("industry"),
            sector=row.get("sector"),
            avg_volume_10d=number(row.get("average_volume_10d_calc")),
            eps_ttm=number(row.get("earnings_per_share_basic_ttm")),
            pb_ratio=number(row.get("price_book_ratio")),
            pe_ttm=number(row.get("price_earnings_ttm")),
            dividend_yield_pct=number(row.get("dividends_yield_current")),
        )
    return quotes, at


def ranked(reports: Path) -> dict[str, dict[str, float]]:
    scores = defaultdict(dict)
    for i, sleeve in enumerate(SLEEVES, 1):
        (path,) = reports.glob(f"sleeve{i}_*.csv")
        with path.open() as stream:
            for row in csv.DictReader(stream):
                scores[row["ticker"]][sleeve] = round(number(row[f"score_s{i}"]) or 0, 2)
    return dict(scores)


def summary(reports: Path) -> dict[str, str]:
    raw = read_object(reports / "backtest_summary.json")
    stats = {}
    for label, key in zip(
        SLEEVES[:4], ("bt1_dividend_yield", "bt2_quality_trend", "bt3_range_trading", "bt4_breakout")
    ):
        row = raw[key]["full_sample"]
        if "periods" in row:
            text = f"{row['periods']} periods, cumulative return {row['cum_port_ret_pct']}%, DSEX {row['cum_dsex_ret_pct']}%"
            n = row["periods"]
        else:
            text = f"{row['trades']} trades, mean net return {row['avg_net_ret_pct']}%"
            n = row["trades"]
        stats[SLEEVE_LABELS[label]] = text + (" (small sample)" if n < LOW_SAMPLE_THRESHOLD else "")
    event = read_object(reports / "backtest_refined.json")["bt5b_post_div"]
    stats[SLEEVE_LABELS["post_div"]] = f"{event['n_events']} qualifying cash dividend events"
    stats[SLEEVE_LABELS["multibagger"]] = (
        f"{raw['bt6_multibagger_anatomy']['total_2x_stocks']} historical doublers, descriptive sample only"
    )
    stats["Method"] = (
        "Historical simulation with 0.50% round-trip costs. Some filing dates are estimated. Current-universe selection may bias results."
    )
    return stats


def review(work: Path, hurdle: float, filings: Path | None) -> list[dict]:
    data, reports = work / "data", work / "reports"
    quotes, at = read_quotes(data)
    vintage_known = "fetched_at" in pd.read_csv(data / "tv_balance_sheet.csv", nrows=0)
    day = at.date()
    hist = {
        sym: [b for b in bars if b.date <= day.isoformat()] for sym, bars in load_history_corpus(data).items()
    }
    meta = load_peer_metadata_map(data)
    quant = pd.read_csv(data / "master_quant_table.csv").set_index("ticker").to_dict("index")
    solvency = pd.read_csv(reports / "master_solvency_table.csv").set_index("ticker").to_dict("index")
    rotation(work, day, hist, quotes, meta, quant)
    scores = ranked(reports)
    indices = {}
    if (data / "index.json").exists():
        index = read_object(data / "index.json")
        stamp = datetime.fromisoformat(index["as_of"])
        if (stamp.astimezone(BST) if stamp.tzinfo else stamp).date() != day:
            raise ValueError("Index and market dates differ")
        indices = {r["index"]: r for r in index["indices"]}
    market = list(quotes.values())
    dossiers = reports / "dossiers"
    dossiers.mkdir(exist_ok=True)
    source = SourceInfo("Archived DSE market snapshot", at.isoformat(), "research", delayed_minutes=10)
    result = []
    # Isolate holdings even on machines where the personal memory has a position for this ticker.
    with TemporaryDirectory() as temp:
        store = MemoryStore(Path(temp))
        for sym, ranks in sorted(scores.items()):
            row = {**quant[sym], **solvency.get(sym, {})}
            bars = hist.get(sym, [])
            range_n = int(row["rng_bt_n"]) if "buy_zone" in ranks else None
            notes = []
            if range_n is not None and range_n < LOW_SAMPLE_THRESHOLD:
                notes.append(f"Exploratory range only, {range_n} historical trades")
            if "sector_rotation" in ranks:
                notes.append(
                    "Weekly catch-up candidate. Review the prior rally, supply and partial week before entry."
                )
            if "multibagger" in ranks:
                notes.append(
                    "Growth screen only. A twofold valuation thesis needs separate earnings and valuation evidence."
                )
            item: dict = dict(
                ticker=sym,
                sector=str(row["sector"]),
                price=number(row["ltp"]),
                sleeves=list(ranks),
                quality="UNVERIFIED",
                reasons=[],
                timing="Insufficient evidence",
                stop=None,
                targets=[],
                base_yield_pct=None,
                debt_to_equity=number(row.get("debt_to_equity")),
                range_n=range_n,
                score=max(ranks.values()),
                scores=ranks,
                notes=notes,
                eligible=False,
            )
            result.append(item)
            if sym not in quotes or len(bars) < 20 or sym not in solvency:
                item["reasons"] = ["Missing snapshot, history or solvency record"]
                continue
            if filings:
                ledger = dated_filing(filings, sym, day, hurdle)
                if ledger:
                    store.save_forensic(ledger)
            bundle = analyze_ticker(
                sym,
                store,
                read_only=True,
                now_bst=at,
                include_intraday=False,
                include_backtest=False,
                quant_data_dir=data,
                peer_metadata=meta,
                snapshot_fetcher=lambda: (market, indices, source),
                history_fetcher=lambda ticker, interval, count: (hist[ticker][-count:], source, None),
            )
            row["revaluation_pct"] = revaluation_pct(read_object(data / "ecosoft_company" / f"{sym}.json"))
            quality = assess(row, bundle, hurdle)
            evidence = analyze_window(
                [
                    Bar(
                        int(datetime.fromisoformat(b.date).replace(tzinfo=BST).timestamp()),
                        b.open,
                        b.high,
                        b.low,
                        b.close,
                        b.volume,
                    )
                    for b in bars[-150:]
                ]
            )
            item.update(
                support=evidence["support"],
                resistance=evidence["resistance"],
                technical=evidence,
                filing_portal=lankabd_urls(sym)["company_search"],
            )
            patterns = ", ".join(evidence["candles"]) or "no candle signal"
            notes.append(
                f"Through {bars[-2].date}, {evidence['trend']} trend, {patterns}, {evidence['flow']}."
            )
            (dossiers / f"{sym}.md").write_text(render_institutional_dossier(bundle))
            decision = bundle.decision
            if row["sector"] != "Bank" or bundle.regulatory.bank_dividend_eligible is True:
                item["base_yield_pct"] = number(row.get("base_yld_pct"))
            if not vintage_known:
                notes.append("Balance sheet date unknown. Recollect before allocating.")
            valid = set(ranks) - {"sector_rotation", "multibagger"}
            if range_n is not None and range_n < LOW_SAMPLE_THRESHOLD:
                valid.discard("buy_zone")
            item["allocation_score"] = max((ranks[s] for s in valid), default=None)
            eligible = bool(
                vintage_known
                and valid
                and quality.quality == "VERIFIED"
                and decision.verdict == VerdictCode.NO_POSITION_BUY_ZONE
            )
            if not eligible and decision.verdict == VerdictCode.NO_POSITION_BUY_ZONE:
                notes.append("Technical setup only. Evidence checks block allocation.")
            else:
                notes.append(decision.outlook_plain)
            notes.append(f"Prior rally resistance Tk {bundle.structure.pre_impulse_52w_high:.2f}.")
            if bundle.peers:
                notes.append(f"Peer group: {bundle.peers.sub_sector}")
            item.update(
                quality=quality.quality,
                reasons=quality.reasons,
                eligible=eligible,
                timing=decision.headline_plain
                if eligible or decision.verdict != VerdictCode.NO_POSITION_BUY_ZONE
                else "Wait for review",
                stop=decision.hard_stop_price if eligible else None,
                targets=[decision.target1_zone[0], decision.target2_zone[0]] if eligible else [],
                diagnostics=sorted({d.code for d in bundle.diagnostics}),
                regime=decision.regime.value,
            )
    return sorted(result, key=lambda c: (-c["score"], c["ticker"]))


def build_report(work: Path, hurdle: float, filings: Path | None = None) -> dict:
    day = snapshot_date(work)
    candidates = review(work, hurdle, filings)
    model = allocate(candidates)
    metrics = risk(
        work,
        day,
        {p["ticker"]: p["weight_pct"] for p in model},
        {c["ticker"]: c["sector"] for c in candidates},
    )
    stats = summary(work / "reports")
    stats.update(evidence(work / "reports"))
    stats["Portfolio"] = f"Banking cap {metrics['banking_cap']}. Cash {metrics['unallocated_pct']}%."
    stats["Dividend calibration"] = (
        "Uses realized earnings to evaluate payout estimates. Historical filing dates can be approximate."
    )
    if "fetched_at" not in pd.read_csv(work / "data/tv_balance_sheet.csv", nrows=0):
        stats["Data limitation"] = "Archived balance sheet lacks a collection timestamp."
    payload = dict(
        as_of=day.date().isoformat(),
        tbill_pct=hurdle,
        candidates=candidates,
        portfolio=model,
        portfolio_risk=metrics,
        backtests=stats,
    )
    (work / "reports/research.json").write_text(json.dumps(payload, indent=2, allow_nan=False))
    figures(work, payload)
    render_investor(work)
    return payload


def run(
    source: Path, output: Path, hurdle: float, requested: str | None = None, filings: Path | None = None
) -> Path:
    if not math.isfinite(hurdle) or not 0 < hurdle <= 100:
        raise ValueError("Supply a positive Treasury bill yield in percent")
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Choose a new output directory. Preserving {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        work = Path(temp) / "run"
        work.mkdir(mode=0o700)
        copy_inputs(source, work)
        day = snapshot_date(work, requested)
        balance = pd.read_csv(work / "data/tv_balance_sheet.csv")
        if "fetched_at" in balance and not balance["fetched_at"].str[:10].eq(day.date().isoformat()).all():
            raise ValueError("Balance sheet and snapshot dates differ")
        for path in (work / "data/ecosoft_company").glob("*.json"):
            raw = read_object(path)
            stamp = str(raw.get("UpdateTime") or "")[:10]
            if any(
                str(point.get("Date") or "")[:10] > day.date().isoformat()
                for point in raw.get("ShareHoldings") or []
            ):
                raise ValueError(f"{path.stem} has future ownership evidence")
            if stamp and stamp > day.date().isoformat():
                raise ValueError(f"{path.stem} company data is newer than the snapshot")
        with (work / "run.log").open("w") as log, redirect_stdout(log):
            fundamentals.run(work, day)
            screens.run(work, day)
            dividends.run(work, day)
            build_solvency(work)
            backtests.run(work, day)
            events.run(work, day)
            build_report(work, hurdle, filings)
        if output.exists():
            raise FileExistsError("Output directory created during research run")
        work.rename(output)
    return output
