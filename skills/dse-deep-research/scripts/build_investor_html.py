#!/usr/bin/env python3
"""CLI wrapper to build the dynamic offline DSE investor HTML dashboard and synced Markdown report.

Delegates completely to ``dse_ai_trading.renderers.investor.render_investor(workdir)``
which reads ``<workdir>/reports/research.json`` and writes ``<workdir>/web/index.html``
and ``<workdir>/reports/investor.md``.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


def _import_render_investor():
    try:
        from dse_ai_trading.renderers.investor import render_investor

        return render_investor
    except ImportError:
        repo_src = Path(__file__).resolve().parents[3] / "src"
        if repo_src.is_dir() and str(repo_src) not in sys.path:
            sys.path.insert(0, str(repo_src))
        from dse_ai_trading.renderers.investor import render_investor

        return render_investor


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render web/index.html and reports/investor.md from reports/research.json."
    )
    parser.add_argument(
        "--workdir",
        default=os.environ.get("WORKDIR", os.getcwd()),
        help="Research working directory containing reports/research.json (default: $WORKDIR or cwd).",
    )
    args = parser.parse_args(argv)
    workdir = Path(args.workdir).resolve()

    render_investor = _import_render_investor()
    result = render_investor(workdir)
    print(f"Rendered investor dashboard: {result.html_path}")
    print(f"Rendered synced markdown:   {result.markdown_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
