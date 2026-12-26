"""Generate investor figures and an optional EcoSoft drawing plan from one run."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import pandas as pd
from matplotlib.figure import Figure

from .inputs import load_daily, read_object, snapshot_date


def figures(work: Path, report: dict) -> None:
    day = snapshot_date(work, report["as_of"])
    assets = work / "web/assets"
    assets.mkdir(parents=True, exist_ok=True)
    reports = work / "reports"
    candidates = report["candidates"]
    leaders = {}
    for c in candidates:
        for sleeve, score in c["scores"].items():
            if sleeve not in leaders or score > leaders[sleeve]["scores"][sleeve]:
                leaders[sleeve] = c
    shortlist = list({c["ticker"]: c for c in leaders.values()}.values())
    specs = []
    for c in shortlist:
        levels = [
            ("Support", c.get("support")),
            ("Resistance", c.get("resistance")),
            ("Stop", c.get("stop")),
            *[("Target", t) for t in c["targets"]],
        ]
        specs.append(
            dict(
                sym=c["ticker"], res="D", shapes=[dict(kind="hline", price=p, text=k) for k, p in levels if p]
            )
        )
    (reports / "markups.json").write_text(json.dumps(specs, indent=2, allow_nan=False))

    def save(fig: Figure, name: str, title: str) -> None:
        fig.suptitle(f"{title}   /   {report['as_of']}", fontsize=15, fontweight="bold", color="#132c44")
        for ax in fig.axes:
            ax.spines[["top", "right"]].set_visible(False)
            ax.grid(axis="y", alpha=0.16)
        fig.savefig(assets / (name + ".png"), dpi=125, facecolor="white", bbox_inches="tight")

    fig = Figure(figsize=(11, 4), layout="constrained")
    ax, bx = fig.subplots(1, 2)
    for file, label in [("bt1_dividend_yield", "Income"), ("bt2_quality_trend", "Growth")]:
        frame = pd.read_csv(reports / (file + ".csv"))
        ax.plot(range(1, len(frame) + 1), frame["alpha_pct"], "o-", label=label)
    ax.axhline(0, color="gray", lw=0.8)
    ax.set(title="Excess return over DSEX (%)", xlabel="Period in each simulation")
    ax.legend()
    curve = read_object(reports / "backtest_refined.json")["bt5b_post_div"]["parity_curve"]
    bx.plot(list(curve), list(curve.values()), "o-", color="#00786e")
    bx.set(title="Mean gap to ex-dividend parity (%)", xlabel="Trading day after record date")
    save(fig, "01-strategies", "Historical simulations")

    fig = Figure(figsize=(11, 4), layout="constrained")
    ax, bx = fig.subplots(1, 2)
    frame = pd.read_csv(reports / "master_solvency_table.csv")
    ax.scatter(frame["pe_seasonal"], frame["roe_seasonal"], alpha=0.6, color="#225588", s=13)
    ax.set(xlabel="Seasonal P/E", ylabel="Seasonal ROE (%)")
    counts = pd.Series([s for c in candidates for s in c["sleeves"]], dtype=str).value_counts()
    bx.barh(counts.index.tolist(), counts.tolist(), color="#00786e")
    bx.set(xlabel="Screen matches including overlaps")
    save(fig, "02-market", "Valuation and discovery")

    fig = Figure(figsize=(11, 3 * max(1, (len(shortlist) + 1) // 2)), layout="constrained")
    axes = fig.subplots(max(1, (len(shortlist) + 1) // 2), 2, squeeze=False).flatten()
    for ax in axes:
        ax.set_visible(False)
    for ax, c in zip(axes, shortlist):
        bars = load_daily(work, c["ticker"], day)
        if bars is None:
            continue
        ax.set_visible(True)
        ax.plot(bars.index[-125:], bars["close"].tail(125), color="#225588", lw=1.5)
        for level in c["targets"]:
            ax.axhline(level, color="#00786e", ls="--")
        if c["stop"]:
            ax.axhline(c["stop"], color="#ba3829", ls="--")
        ax.set_title(f"{c['ticker']}   /   {c['quality']}", loc="left", fontsize=11)
        ax.tick_params(axis="x", labelsize=8)
    save(fig, "03-history", "Highest screen scores by strategy, price in Tk")

    fig = Figure(figsize=(11, 4), layout="constrained")
    ax, bx = fig.subplots(1, 2)
    wf = pd.read_csv(reports / "dividend_model_walkforward.csv")
    ax.scatter(wf["model_base_bdt"], wf["actual_cash_bdt"], s=12, alpha=0.4, color="#225588")
    ax.axline((0, 0), slope=1, ls="--", color="gray")
    ax.set(xlabel="Model cash given realized EPS (Tk)", ylabel="Actual cash (Tk)")
    income = sorted(
        [c for c in candidates if "dividend" in c["sleeves"] and c["base_yield_pct"] is not None],
        key=lambda c: c["base_yield_pct"],
    )[-10:]
    bx.barh([c["ticker"] for c in income], [c["base_yield_pct"] for c in income], color="#00786e")
    bx.axvline(report["tbill_pct"], color="#ba3829", ls="--", label="Treasury hurdle")
    bx.legend()
    bx.set(xlabel="Scenario cash yield (%) before filing review")
    save(fig, "04-dividends", "Dividend model and scenarios")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workdir", type=Path, default=os.environ.get("WORKDIR", "."))
    args = parser.parse_args()
    figures(args.workdir, read_object(args.workdir / "reports/research.json"))
