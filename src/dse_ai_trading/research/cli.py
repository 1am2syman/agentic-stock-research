"""Commands shared by the two installed DSE skills."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from ..cli import _default_memory_root
from ..storage.memory import MemoryStore, normalize_ticker
from .inputs import read_object, snapshot_date
from .monitor import outcomes, watch
from .portfolio import actual_weights, risk


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="dse-research", description="DSE discovery, research and read-only monitoring"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="Replay a raw snapshot into a new directory")
    run.add_argument(
        "--data", type=Path, required=True, help="Directory with snapshot_full.json and raw feeds"
    )
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--as-of", help="Require this Dhaka snapshot date (YYYY-MM-DD)")
    run.add_argument(
        "--tbill-pct", required=True, type=float, help="One-year Treasury bill yield at snapshot date"
    )
    run.add_argument("--filings", type=Path, help="Optional private memory root for dated filing checks only")
    render = sub.add_parser("render", help="Regenerate HTML and Markdown for a run")
    portfolio = sub.add_parser("portfolio", help="Read-only risk using local position weights")
    alerts = sub.add_parser("watch", help="One fresh read-only alert per symbol on stdout")
    alerts.add_argument("tickers", nargs="*")
    alerts.add_argument("--workdir", type=Path, help="Include the model portfolio from a run")
    alerts.add_argument("--source", choices=("auto", "ost", "tradingview"), default="auto")
    review = sub.add_parser("outcomes", help="Observe saved calls against subsequent cached daily bars")
    review.add_argument("ticker")
    review.add_argument("--limit", type=int, default=100)
    for cmd in (alerts, portfolio, review):
        cmd.add_argument("--memory-dir", type=Path, default=_default_memory_root())
    for cmd in (render, portfolio):
        cmd.add_argument("--workdir", type=Path, required=True)
    edge = sub.add_parser("edge", help="Walk-forward technical discovery or frozen paper replay")
    edge.add_argument("--history", type=Path, required=True, help="Daily CSV directory including DSEX.csv")
    edge.add_argument("--sectors", type=Path, required=True, help="JSON mapping from ticker to sector")
    edge.add_argument("--output", type=Path, required=True, help="New private run directory")
    edge.add_argument("--as-of", required=True, help="Last completed DSEX session (YYYY-MM-DD)")
    edge.add_argument("--verify-history", type=Path, help="Independent daily CSV directory")
    edge.add_argument("--paper", type=Path, help="Prior frozen lock.json, no reselection")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "edge":
            from .edge.engine import run

            print(run(args.history, args.sectors, args.output, args.as_of, args.verify_history, args.paper))
            return 0
        if args.cmd == "run":
            from .pipeline import run as replay

            if args.filings and not (args.filings / "tickers").is_dir():
                raise ValueError("Filing memory needs a tickers directory")
            result = replay(args.data, args.output, args.tbill_pct, args.as_of, args.filings)
            print(result / "web/index.html")
            return 0
        if args.cmd == "render":
            from ..renderers.investor import render_investor

            print(render_investor(args.workdir).html_path)
            return 0
        store = MemoryStore(args.memory_dir)
        if args.cmd == "watch":
            symbols = args.tickers
            if args.workdir:
                model = read_object(args.workdir / "reports/research.json")["portfolio"]
                symbols.extend(item["ticker"] for item in model)
            if not symbols:
                raise ValueError("No tickers to watch")
            print("\n\n".join(watch(symbols, store, args.source)))
        elif args.cmd == "portfolio":
            day = snapshot_date(args.workdir)
            with (args.workdir / "data/master_fundamentals.csv").open() as stream:
                sectors = {r["ticker"]: r["sector"] for r in csv.DictReader(stream)}
            metrics = risk(args.workdir, day, actual_weights(store), sectors)
            print(json.dumps(dict(market_as_of=day.date().isoformat(), **metrics), indent=2, allow_nan=False))
        else:
            print(
                json.dumps(
                    outcomes(store, normalize_ticker(args.ticker), args.limit), indent=2, allow_nan=False
                )
            )
    except (ValueError, RuntimeError, KeyError, OSError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
