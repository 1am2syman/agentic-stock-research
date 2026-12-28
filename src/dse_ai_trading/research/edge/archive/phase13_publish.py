import shutil
import sys
import zipfile
from pathlib import Path

import pandas as pd

from dse_ai_trading.research.edge.forward import read_chain

p = Path(sys.argv[1]).resolve()
out = p.parents[1] / "web/edge/phase13"
out.mkdir(parents=True, exist_ok=True, mode=0o700)
chain = read_chain(p / "paper")
last = chain[-1]
x = pd.read_csv(p / "results.csv")
y = pd.read_csv(p / "paired.csv")
stops = pd.read_csv(p / "stops.csv")
names = {0: "X2", 3: "P3", 5: "P5"}
labels = [
    "Unchanged",
    "Prior support",
    "2 ATR stop",
    "Retry on recovery",
    "0.5% risk budget",
    "ATR sizing",
    "Portfolio volatility",
    "Signal quality",
    "One per sector",
    "Half in weak breadth",
    "Add after +5%",
]


def table(frame):
    return (
        '<div class="scroll">'
        + frame.to_html(index=False, border=0, float_format=lambda n: f"{n:,.2f}")
        + "</div>"
    )


html = """<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width, initial-scale=1"><title>DSE · Phase 13</title><style>body{max-width:980px;margin:4vw auto;padding:0 5%;background:#f7f5ed;color:#142c31;font:17px/1.55 system-ui}h1{font:clamp(38px,5vw,64px)/1.1 Georgia;margin:.45em 0}h2{font:32px Georgia;margin:1.4em 0 .45em}header{border-top:6px solid #0e6764;padding:20px 0}small,a{color:#126360}table{width:100%;border-collapse:collapse;font:15px/1.5 system-ui;font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}td,th{padding:9px;border-bottom:1px solid #cad1c7}td:first-child,th:first-child{text-align:left}th{background:#153e44;color:white}tr:hover{background:#ebe8dc}.scroll{overflow:auto}summary{cursor:pointer;padding:13px 0;font-weight:bold}details{border-top:1px solid #abbcb4}.chart{display:grid;grid-template-columns:100px 1fr 75px;gap:8px;align-items:center;font-variant-numeric:tabular-nums}.bar{height:20px;background:#09716e}article{background:#e3eee6;padding:1em}footer{margin:32px 0}a{font-weight:600}</style><header><small>DHAKA STOCK EXCHANGE　 /　 TECHNICAL STUDY 13　 /　 ECOSOFTBD</small><h1>Freeze the rules.<br>Measure the fills.</h1>None of the 99 historical simulations reached 15% annualized growth. We will track three unchanged rules using new observations. Paper only.</header><article><b>P3 annualized growth under execution stress</b><p class=chart>"""
for case, title in [
    ("base", "Base"),
    ("severe", "Cost + T+3"),
    ("delay", "Exit delay"),
]:
    v = x[(x.arm == 3) & (x.variant == "control") & (x.case == case)].annual.iloc[0]
    html += f'{title}<span class=bar style="width:{v / 15 * 100}%"></span>{v:.2f}%'
html += """</p>Each bar uses a 15% scale. A three-session exit delay costs 7.79 percentage points a year in this replay.</article>"""
html += f"<h2>Paper ledger · {last['date']}</h2>Sessions since initialization · {len(chain) - 1}　 /　 Missing depth files · {sum(r['positions'][0]['quote_digest'] is None for r in chain[1:])}"
html += table(
    pd.DataFrame(
        [
            {
                "Rule": names[s["arm"]],
                "NAV ৳": s["nav"],
                "Next watch": (s["bid"] or {}).get("ticker", "—"),
                "Budget ৳": (s["bid"] or {}).get("budget", 0),
                "Held": len(s["lots"]),
                "Closed": s["closed"],
                "Skipped": s["missed"],
                "Deferred": s["deferred"],
            }
            for s in last["positions"]
        ]
    )
)
html += """<p>Each account starts with ৳1m and earns no interest. X2 uses a 5% closing stop and a 30-session horizon, extended to 40 on improving relative strength. P3 and P5 add a +1.2% closing exit threshold after a +3% or +5% close. Gaps can erase that gain.</p><p>At 10:01 Dhaka, the monitor requests displayed bids and asks for pending entries and exits. Missing or unusable depth skips a purchase or delays a sale. A snapshot cannot prove a fill. Check coverage after 20 sessions. Assess outcomes only after 12 months and 100 closed trades per account, whichever comes later.</p><h2>Historical comparisons · 2017–2026</h2><p>All figures use idle cash, 0.4% fees per side and a prior-volume liquidity estimate. Base uses 10 bp impact each way and T+2. Severe uses 50 bp and T+3. Delay shifts exit execution by three sessions under base costs. Returns and peak-to-trough losses are percentages. Large wins count closed trades gaining at least 20% net.</p>"""
for arm in [3, 5, 0]:
    for case in ["base", "severe", "delay"]:
        a = x[(x.arm == arm) & (x.case == case)][
            ["annual", "dd", "pf", "calmar", "positive", "large", "closed"]
        ].copy()
        a.columns = [
            "CAGR %",
            "Drawdown %",
            "PF",
            "Calmar",
            "Up years",
            "Large wins",
            "Closed",
        ]
        a.insert(0, "Rule", labels)
        html += (
            f"<details {'open' if arm == 3 and case == 'base' else ''}><summary>{names[arm]} · {case}</summary>"
            + table(a)
            + "</details>"
        )
html += (
    """<p>Weak breadth halves a new allocation when fewer than half of stocks with valid endpoints gained over 20 sessions, or breadth is unavailable. Retry permits one fresh nomination on recovery within ten sessions of a stop. Portfolio paths differ as cash and slots change.</p><h2>Where protection helped</h2>Extra taka versus X2 on 265 identical entries and sizes, including four marked open. The last two columns omit that entry year from total incremental profit. The five biggest improvements account for 94.2% of P3’s net advantage."""
    + table(
        y.rename(
            columns={
                "entry": "Entry year",
                "omit3": "P3 excluding year",
                "omit5": "P5 excluding year",
            }
        )
    )
)
html += (
    "<h2>What happened after a stop?</h2>"
    + table(
        stops.groupby("pattern")
        .agg(
            Stops=("ticker", "size"),
            Recovered=("recovered", "sum"),
            Median_day10_pct=("day10", "median"),
        )
        .reset_index()
    )
    + """<p>18 of 122 eligible X2 stops recovered the entry price on a close in the ten sessions after sale. We require a 20-session lookback and ten complete follow-up closes. A break below the pre-entry 20-session low takes precedence over a down close with at least 1.5× average volume. Small samples cannot establish a reliable distinction between a pullback and distribution.</p><p>Historical selection, current-universe survivorship, adjusted prices, liquidity and settlement assumptions limit these comparisons. Broker availability remains unverified. All targets still apply, including drawdown ≤15%, profit factor ≥1.5, Calmar ≥1 and at least 70% positive years.</p><footer><a href="phase13.zip">Study files and code</a>　 <a href="results.csv">99 scenarios</a>　 <a href="protocol.txt">Frozen protocol</a>　 <a href="../phase12/">Phase 12</a></footer></html>"""
)


def export(name):
    try:
        shutil.copy(p / name, out)
    except OSError as exc:
        raise RuntimeError(f"Cannot publish {name} to {out}") from exc


for file in ("results.csv", "protocol.txt"):
    export(file)
with zipfile.ZipFile(
    p / "phase13.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=2
) as z:
    for f in [
        *(
            p / f"{key}.csv"
            for key in ("results", "paths", "trades", "paired", "stops")
        ),
        p / "protocol.txt",
        p.parent / "phase12/isolated.csv",
    ]:
        z.write(f, f.name)
    for f in [
        *Path("src/dse_ai_trading/research/edge").rglob("*.py"),
        Path("tests/test_edge_phase13.py"),
    ]:
        z.write(f)
    z.writestr("index.html", html)
with zipfile.ZipFile(p / "phase13.zip") as z:
    assert z.testzip() is None
export("phase13.zip")
(out / "index.tmp").write_text(html)
(out / "index.tmp").replace(out / "index.html")
print(out)
