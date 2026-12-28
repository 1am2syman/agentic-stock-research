"""Private standalone close report with charts and conditional entry plans."""

import os
from html import escape


def chart(series):
    values = [v for v in series if v is not None]
    lo, hi = min(values), max(values)
    points = []
    start = True
    for i, value in enumerate(series):
        if value is None:
            start = True
            continue
        y = 43 - 40 * (value - lo) / (hi - lo or 1)
        points.append(f"{'M' if start else 'L'}{i * 3},{y:.1f}")
        start = False
    return (
        '<svg width="180" height="48" role="img" aria-label="60 session closes">'
        f'<title>Low {lo:g} · High {hi:g}</title><path d="{" ".join(points)}" '
        'fill="none" stroke="#087361" stroke-width="2"/></svg>'
    )


def render(report, path):
    blocks = [
        f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>DSE close</title>
<style>body{{margin:4vw auto;max-width:970px;padding:1em;color:#123334;background:#f7f6ef;font:16px/1.6 system-ui;font-variant-numeric:tabular-nums}}h1{{font:44px Georgia}}details{{border-top:1px solid #abbcb4;padding:1em 0}}summary{{cursor:pointer;color:#07594f;font-weight:bold}}article{{background:white;padding:1em;margin:.6em 0;overflow:auto}}svg{{float:right;margin:0 1em}}small{{color:#475e59}}</style>
<small>DHAKA STOCK EXCHANGE　 /　 {report["through"]} CLOSE</small><h1>Technical watchlist</h1>
<b>{report["regime"].title()}</b> · DSEX 20 sessions {report["index20_pct"]}% · Positive {report["positive_pct"]}% of {report["valid"]} valid stocks out of {report["universe"]}
<p>{report["assumption"]} Ranked by median turnover. Each illustration uses ৳{report["capital"]:,.0f} independently. Charts show 60 closing prices.</p>"""
    ]
    for style, picks in report["watches"].items():
        blocks.append(
            f"<details open><summary>{escape(style.title())} · {len(picks)}</summary>"
        )
        for row in picks:
            plan = row["plan"]
            levels = " · ".join(
                f"{k.title()} {plan[k]}"
                for k in ("trigger", "stop", "target", "shares")
                if k in plan
            )
            blocks.append(f"""<article>{chart(row["history"])}<b>{escape(row["ticker"])}　৳{row["close"]}</b> · {escape(row["sector"])}<br>
<small>20 sessions {row["return20_pct"]}% · Relative volume {row["rv"]}× · Support {row["support"]} · Resistance {row["resistance"]}</small>
<br>{plan["condition"]} · {levels}</article>""")
        blocks.append("</details>")
    with os.fdopen(
        os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf8"
    ) as stream:
        stream.write("".join(blocks) + "</html>")
