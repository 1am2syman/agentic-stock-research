"""Render the paired quality study with same-provider intraday observations."""

import argparse
import json
from pathlib import Path

import pandas as pd

from ..inputs import read_object
from .phase3 import model_id, seal, timing


def render(out, minutes):
    plan = read_object(out / "plan.json")
    if plan["checksum"] != seal(plan) or plan["model"] != model_id():
        raise ValueError("Check model and plan before rendering")
    content = {}
    for name, suffix in [("primary", "ost"), ("second", "tv")]:
        root = out / name
        files = sorted(minutes.glob(f"*-{suffix}.csv"))
        bars = pd.concat([pd.read_csv(path) for path in files], ignore_index=True)
        execution = timing(root, bars)
        execution.to_csv(root / "timing.csv", index=False)
        summary = pd.read_csv(root / "comparison.csv").merge(
            execution, how="left", on="arm"
        )
        curve = pd.read_csv(root / "equity.csv")
        points = curve.pivot(index="date", columns="arm", values="equity")
        content[name] = (
            '{"stats":'
            + summary.to_json(orient="records")
            + ',"curve":'
            + json.dumps(points.round(0).to_dict(orient="list"), allow_nan=False)
            + "}"
        )
    raw = "{" + ",".join(json.dumps(k) + ":" + v for k, v in content.items()) + "}"
    page = HTML.replace("@@data", raw.replace("<", r"\u003c")).replace(
        "@@day", plan["cutoff"]
    )
    (out / "index.html").write_text(page, encoding="utf-8")


HTML = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Phase 3 · DSE accumulation</title>
<style>*{box-sizing:border-box}body{max-width:1140px;margin:auto;background:#f6f5ef;color:#133536;font:16px/1.55 system-ui;padding:3vw}header,nav,.row{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px}nav{justify-content:start}header,section{border-bottom:1px solid #97aaa6;padding-bottom:16px}h1,h2,h3{font:normal 34px/1.1 Georgia;margin:26px 0 12px}h1{font-size:clamp(40px,6vw,70px);letter-spacing:-.04em}h3{font-size:26px}a{color:#00665d}select{font:inherit;background:white;color:inherit;padding:9px;border:1px solid #678683;max-width:100%}b,th,small{font:600 13px/1.5 monospace}article{background:white;border:1px solid #ccd6ce;padding:20px;margin:18px 0}p{color:#455f5c;max-width:88ch}.scroll{overflow:auto}table{border-collapse:collapse;width:100%;font-size:14px;white-space:nowrap}th,td{padding:10px;text-align:right;border-bottom:1px solid #d8dfdb}th{background:#e2eae4}th:first-child,td:first-child{text-align:left;position:sticky;left:0;background:#e8efe9}tr.active td{background:#c7ebe1}.bad{color:#a23d23}svg{width:100%;display:block}.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:2px;margin-top:20px}.stats div{background:#103e3d;color:white;padding:15px}.stats strong{display:block;font:29px Georgia}.stats small{color:#ade1d4}td{font-variant-numeric:tabular-nums}@media(max-width:720px){body{padding:14px}article{padding:10px}.stats{grid-template-columns:1fr 1fr}.stats div{padding:10px}h2{font-size:27px}}</style>
<header><b>DHAKA / TECHNICAL RESEARCH · 03</b><b class="bad">PAPER ONLY</b><nav><a href="#tests">Results</a><a href="#delay">Intraday</a><a href="#files">Data</a></nav></header>
<main><h1>Ranking versus stricter entries</h1><p>2017 to @@day · Each portfolio starts with ৳10 lakh. Switch between daily feeds and compare any rule with the original accumulation setup. These dates have been explored before.</p>
<nav><select aria-label="Feed" id="feed"><option value="primary">EcoSoftBD</option><option value="second">TradingView</option></select><select id="rule" aria-label="Trading rule"></select></nav><div id="metrics" class="stats"></div><article><div class="row"><b id="series"></b><small>Grey / baseline</small></div><div id="chart"></div><p id="interpret"></p></article>
<section id="tests"><h2>Does the improvement survive costs?</h2><div id="returns" class="scroll"></div><p>Net uses 0.25% fees on each side. The stress test doubles those fees on the same fills. The interval measures the change in average net trade return versus baseline in percentage points, using 10,000 paired calendar-month bootstrap samples and a six-comparison Bonferroni adjustment. A range that includes zero leaves the direction uncertain.</p></section>
<section><h2>Which winners survived?</h2><div id="retention" class="scroll"></div><p>Matching uses ticker and original signal date. The new portfolio can also take replacement trades. Giveback counts trades that reached a closing gain of at least 5% and then lost at least five percentage points from peak close to exit open. Counts include trading gaps.</p></section>
<section id="delay"><h2>What if entry waited until 10:30?</h2><div id="timing" class="scroll"></div><p>Completed trades entered since 1 September 2026. Each comparison requires all seven five-minute bars from 10:00 through 10:30 Dhaka time, positive volume and an opening discrepancy of at most 2%. Returns use the 10:30 open scaled to the daily price basis and the same eventual sale. The matched subset can be biased. No exit or position size is recomputed. Missing bars stay in the download.</p></section>
<section><h2>How to read the rules</h2><p>Absorption requires the high within 1% of resistance and a close in the upper third. Contraction requires five-bar volume below 80% of the prior fifteen-bar mean. Strength means outperforming DSEX over twenty sessions. Ranking gives equal weight to candle location near resistance, contraction and excess return, breaking ties by turnover then ticker.</p><p>All portfolios attempt one next-open entry a day with up to five positions. The baseline exits after a close below the volume-weighted mean of daily closes since entry, a 5% stop or a ten-session time limit. The trailing variant replaces the weighted exit with a stop 5% below the highest close since entry, initially 5% below the fill. The same settlement, gap and volume rules apply.</p><p>Historical listings, static sectors, sparse intraday coverage and daily liquidity proxies limit inference. The two feeds describe the same market. The paper plan starts flat after the cutoff. This report contains no prospective returns.</p></section>
<section id="files"><h2>Inspect the evidence</h2><nav><a href="plan.json">Paper plan</a><a href="protocol.txt">Experiment protocol</a></nav><nav id="links"></nav></section></main>
<script>
const data=@@data,$=k=>document.getElementById(k),labels={base:'Baseline',ac:'Absorption + contraction',ar:'Absorption + strength',cr:'Contraction + strength',acr:'All three',rank:'Quality ranking',trail:'Trailing stop'},fmt=n=>n==null?'—':Number(n).toFixed(2),pct=n=>n==null?'—':fmt(n)+'%';
for(let [id,name] of Object.entries(labels))$('rule').add(new Option(name,id));$('rule').value='rank';
function table(id,heads,values){let t=document.createElement('table');$(id).replaceChildren(t);let h=t.createTHead().insertRow();for(let label of heads){let cell=document.createElement('th');cell.textContent=label;h.append(cell)}let body=t.createTBody();for(let [arm,...v] of values){let row=body.insertRow();if(arm===$('rule').value)row.className='active';for(let x of [labels[arm],...v])row.insertCell().textContent=x??'—'}}
function draw(){let source=$('feed').value,arm=$('rule').value,{stats:s,curve:c}=data[source],r=s.find(x=>x.arm===arm),base=s[0];$('metrics').innerHTML=[['CLOSED',r.trades],['NET / TRADE',pct(r.mean)],['TOTAL RETURN',pct(r.return_pct)],['MAX DRAWDOWN',pct(r.drawdown)]].map(([a,b])=>`<div><small>${a}</small><strong>${b}</strong></div>`).join('');$('series').textContent=labels[arm]+' · cumulative return';let paths=[c.base,c[arm]].map(line=>line.map(x=>x/10000-100)),lo=Math.floor(Math.min(...paths.flat())/10)*10,hi=Math.ceil(Math.max(...paths.flat())/10)*10,y=v=>18+200*(hi-v)/(hi-lo||1);$('chart').innerHTML=`<svg viewBox="0 0 800 254">${[hi,0,lo].map(v=>`<text x="0" y="${y(v)+5}">${v}%</text><path stroke="#dbe4df" d="M54 ${y(v)}H795"/>`).join('')}${paths.map((line,j)=>`<polyline stroke="${j?'#00746a':'#9ca8a5'}" stroke-width="2" fill="none" points="${line.map((v,i)=>`${54+i*740/(line.length-1)},${y(v)}`).join(' ')}"/>`).join('')}<text x="54" y="248">2017</text><text x="697" y="248">@@day</text></svg>`;
$('interpret').textContent=`${r.verified} of ${r.trades} completed trades passed the cross-feed price-scale check. Net at 1% costs was ${pct(r.stress)}. The historical rule passed ${r.passed} of ${r.criteria} performance checks.`;
table('returns',['Entry or exit','Trades','Net','1% costs','Total','Drawdown','Profit factor','Adjusted Δ interval'],s.map(t=>[t.arm,t.trades,pct(t.mean),pct(t.stress),pct(t.return_pct),pct(t.drawdown),fmt(t.pf),t.arm==='base'?'—':fmt(t.delta_low)+' to '+fmt(t.delta_high)]));
table('retention',['Rule','Losses','Original ≥10% wins kept','Best five kept','Peaked ≥5%','Gave back ≥5 pp'],s.map(t=>[t.arm,t.losses,t.big_retained+' / '+base.big_retained,t.best5_retained,t.peaked_5,t.gave_back_5]));
table('timing',['Rule','Matched','Entries','Average Δ (pp)','Median Δ (pp)'],s.map(t=>[t.arm,t.matched,t.attempts,fmt(t.mean_delta),fmt(t.median_delta)]));$('links').replaceChildren();for(let f of ['comparison','signals','trades','equity','timing','fills']){let a=document.createElement('a');a.href=source+'/'+f+'.csv';a.textContent=$('feed').selectedOptions[0].text+' / '+f;$('links').append(a)}}$('rule').onchange=$('feed').onchange=draw;draw();
</script></html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("minutes", type=Path)
    args = parser.parse_args()
    render(args.output, args.minutes)
