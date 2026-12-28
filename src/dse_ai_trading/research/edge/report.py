"""Standalone technical dossier, including offline chart and screen data."""

import json
from html import escape

import pandas as pd


def render(study, bars, output):
    files = sorted(p.name for p in output.iterdir() if p.suffix in {".csv", ".json"})
    links = "".join(f'<a download href="{escape(f)}">{escape(f)}</a>' for f in files)
    charts = {
        name: group.tail(90)[
            ["date", "open", "high", "low", "close", "volume"]
        ].to_json(orient="values", date_format="iso", double_precision=4)
        for name, group in bars.groupby("ticker")
    }
    payload = {
        "study": json.dumps(study),
        "charts": "{"
        + ",".join(json.dumps(k) + ":" + v for k, v in charts.items())
        + "}",
    }
    for name in ("screen", "equity", "events", "ranking", "trades"):
        path = output / f"{name}.csv"
        rows = (
            pd.read_csv(path, keep_default_na=False)
            if path.exists()
            else pd.DataFrame()
        )
        payload[name] = rows.to_json(orient="records", double_precision=5)
    data = "{" + ",".join(json.dumps(k) + ":" + v for k, v in payload.items()) + "}"
    page = HTML.replace("@@links@@", links).replace(
        "@@data@@", data.replace("<", r"\u003c")
    )
    path = output / "index.html"
    path.write_text(page, encoding="utf-8")
    return path


HTML = r"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>DSE · Technical research desk</title><style>
*{box-sizing:border-box}body{margin:auto;max-width:1220px;padding:3vw;background:#f7f6ef;color:#142e31;font:16px/1.55 system-ui}header,.flex,nav{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}header{padding-bottom:12px;border-bottom:2px solid}nav{justify-content:start}a{color:#076859;text-underline-offset:4px}h1,h2,h3{font-family:Georgia,serif;line-height:1.12;font-weight:500;margin:22px 0 12px}h1{font-size:clamp(40px,6vw,76px);letter-spacing:-.04em}h2{font-size:34px}h3{font-size:25px}small,p{color:#506264}p{max-width:86ch}strong,output,b,td{font-variant-numeric:tabular-nums}b,th,small{font:600 12px/1.6 ui-monospace,monospace;letter-spacing:.04em}section{border-top:1px solid #99aba5;margin:34px 0;padding-top:6px}article{padding:20px;background:white;border:1px solid #d2dcd5}article h3{margin-top:0}.grid{display:grid;grid-template-columns:1.45fr 1fr;gap:14px}.grid>*{min-width:0}.numbers{display:grid;grid-template-columns:repeat(4,1fr);margin:24px 0;gap:2px;color:white;background:#f7f6ef}.numbers div{padding:18px;background:#133a3b}.numbers strong{display:block;font:32px Georgia}.numbers b{color:#b3ded4}svg{display:block;width:100%}.scroll{max-height:390px;overflow:auto}table{border-collapse:collapse;width:100%;white-space:nowrap;font-size:14px}td,th{padding:8px 12px;border-bottom:1px solid #dee5df;text-align:right}th{position:sticky;top:0;background:#e5eee8;z-index:1}td:first-child,th:first-child{text-align:left}input,select,button{background:white;font:inherit;color:inherit;border:1px solid #86a09b;padding:8px;max-width:100%}button,tr[data-name]{cursor:pointer}tr[data-name]:hover,.selected{background:#d1eee5}.bad{color:#a43d24}.ok{color:#087362}.flag{background:#ffe3cf;color:#7f301b;padding:6px 10px}#checks div{border-bottom:1px solid #e1e8e5;padding:5px;font-size:14px}.mono{font-family:monospace}#detail{scroll-margin-top:12px}@media(max-width:800px){body{padding:16px}.grid{grid-template-columns:1fr}.numbers{grid-template-columns:1fr 1fr}.numbers div{padding:12px}.numbers strong{font-size:25px}article{padding:12px}h2{font-size:29px}}
</style><header><b>DHAKA / TECHNICAL RESEARCH</b><nav><a href="#desk">Stocks</a><a href="#evidence">Validation</a><a href="#study">Events</a><a href="#files">Data</a></nav></header>
<main><h1>Is there a trading edge?</h1><div class="flex"><strong id="date"></strong><b class="flag">RESEARCH ONLY · 0% LIVE EXPOSURE</b></div><p id="verdict"></p><div class="numbers" id="metrics"></div>
<div class="grid"><article><h3 id="account"></h3><div id="curve"></div><small id="span"></small></article><article><h3>What the test tells us</h3><p id="interval"></p><p id="quality"></p></article></div>
<section id="desk"><h2>Closing screen</h2><p id="rule"></p><div class="flex"><nav><input id="find" type="search" aria-label="Ticker or sector" placeholder="Ticker or sector"><select id="state" aria-label="Setup state"><option value="">All states</option></select></nav><output id="count"></output></div><br><div class="scroll" id="stocks"></div>
<article id="detail"><h3 id="ticker"></h3><small id="caption"></small><div id="chart"></div><strong id="levels"></strong><div id="plan"></div><p id="base"></p></article></section>
<section id="evidence"><h2>Validation record</h2><div class="grid"><article><h3>Selection by year</h3><div id="folds" class="scroll"></div><p id="method"></p></article><article><h3>Approval criteria</h3><div id="checks"></div></article></div><div id="search"><h3>Training results</h3><select aria-label="Training cutoff" id="year"></select><p>Ranked by the adjusted lower bound. Blank scores indicate fewer than 50 trades or 12 active months. The last cutoff selects the paper candidate.</p><div class="scroll" id="rules"></div></div><h3>Completed positions</h3><div class="scroll" id="ledger"></div></section>
<section id="study"><h2>What preceded each outcome?</h2><nav><select id="horizon" aria-label="Event horizon"><option>5</option><option selected>10</option><option>15</option><option>30</option></select>sessions <select id="look" aria-label="Prior sessions"><option>5</option><option>10</option><option selected>20</option><option>60</option><option>120</option></select>prior sessions</nav><p id="definition"></p><div class="scroll" id="cohorts"></div><p>These are overlapping observations. Ordinary days meet the same eligibility criteria with none of the six setups. Complete, moving bars are required throughout the horizon, which can exclude frozen losses. These comparisons describe the sample and never select trades.</p></section>
<section id="files"><h2>Reproduce the study</h2><nav>@@links@@</nav><p id="limits"></p><p>One next-open attempt per day, at most five holdings, 20% per position, capped by median turnover. Orders exceeding 5% of daily volume or on flat bars cannot fill. This daily-bar approximation uses realized liquidity and cannot reconstruct opening queues, individual settlement categories, circuit limits, spreads, entitlements or delistings. Sales wait at least two sessions. Cash settles two sessions later. Unclosed lots remain marked at the last observed close.</p></section></main>
<script>
const {study:s,charts,screen:rows,equity,events,trades,ranking}=@@data@@;
const $=id=>document.getElementById(id), put=(id,str)=>$(id).textContent=str,
fmt=(v,u='')=>v==null||v===''?'—':Number(v).toFixed(2)+u,p=v=>fmt(v,'%'),m=s.stats;
function table(id,heads,values,click){let t=document.createElement('table');$(id).replaceChildren(t);let head=t.createTHead().insertRow();heads.forEach(h=>{let th=document.createElement('th');th.textContent=h;head.append(th)});let body=t.createTBody();values.forEach(row=>{let tr=body.insertRow();row.forEach(x=>tr.insertCell().textContent=x);if(click){tr.dataset.name=row[0];tr.tabIndex=0;tr.onclick=()=>click(row[0],true);tr.onkeydown=e=>{if(e.key==='Enter')tr.click()}}})}
put('date',`${s.cutoff} · DSEX ${s.regime} · ${s.tickers} stocks`);
put('verdict',`${s.paper?'Frozen paper replay':'Historical walk-forward'} · ${Object.values(s.checks).filter(Boolean).length} of ${Object.keys(s.checks).length} criteria passed. ${Object.values(s.checks).every(Boolean)?'Ready for independent review.':'No strategy approved.'} ${s.open_slots} open or pending positions.`);
$('metrics').innerHTML=[['CLOSED TRADES',m.trades],['NET / TRADE',p(m.mean)],['ACCOUNT RETURN',p(m.return_pct)],['MAX DRAWDOWN',p(-m.drawdown)]].map(([k,v])=>`<div><b>${k}</b><strong>${v}</strong></div>`).join('');
put('account','Portfolio · ৳10 lakh start');
if(equity.length){let a=equity.map(x=>x.equity),lo=Math.min(1e6,...a),hi=Math.max(1e6,...a),y=x=>20+175*(hi-x)/(hi-lo||1);$('curve').innerHTML=`<svg viewBox="0 0 670 225"><path stroke="#9caaa2" stroke-dasharray="4 4" d="M0 ${y(1e6)}H670"/><polyline fill="none" stroke="#00756a" stroke-width="2" points="${a.map((x,i)=>`${668*i/Math.max(1,a.length-1)},${y(x)}`).join(' ')}"/></svg>`;put('span',`${equity[0].date} → ${s.cutoff} · End value ৳${Math.round(a.at(-1)).toLocaleString('en-IN')}`)}else put('curve','Awaiting sufficient training history.');
put('interval',m.trades?`Net after 0.50% round-trip fees. The 95% signal-month bootstrap interval is ${p(m.lower)} to ${p(m.upper)}. At 1% fees the same fills average ${p(m.stress)}. Win rate ${p(m.win)}. Profit factor ${fmt(m.pf)}.`:'No completed trades.');
put('quality',s.alternate?`${m.verified||0} of ${m.trades} trades matched independent opens within a 2% relative scale tolerance. Retained mean ${p(m.checked_mean)}. Second-feed mean on those fills ${p(m.alternate_mean)}. The raw ledger keeps discrepancies.`:'No independent comparison available.');
put('rule',`Research candidate · ${s.rule||'none'} · ${s.matched} paper setup(s), ${s.held_matches} already held in the simulation. Select a stock for its last 90 bars. Matches are screened before position and next-open constraints.`);
for(let v of [...new Set(rows.map(r=>r.state))].sort())$('state').add(new Option(v,v));
function detail(name,scroll){let r=rows.find(r=>r.ticker===name),data=charts[name]||[];document.querySelectorAll('[data-name]').forEach(t=>t.classList.toggle('selected',t.dataset.name===name));put('ticker',`${name} · ${r.state}`);put('caption',`${r.sector} / ${r.matches||'No matching pattern'} / ${data[0]?.[0].slice(0,10)||'—'} to ${data.at(-1)?.[0].slice(0,10)||'—'}`);
let lo=Math.min(...data.map(x=>x[3])),hi=Math.max(...data.map(x=>x[2])),vol=Math.max(1,...data.map(x=>x[5])),y=x=>22+202*(hi-x)/(hi-lo||1);
let svg=data.map(([,o,h,l,c,v],i)=>{let x=6+9*i,color=c>=o?'#08776b':'#bf5438';return `<g stroke="${color}" fill="${color}"><path d="M${x} ${y(l)}V${y(h)}"/><rect x="${x-2.5}" y="${y(Math.max(c,o))}" width="5" height="${Math.max(1,Math.abs(y(c)-y(o)))}"/><path stroke-width="5" opacity=".45" d="M${x} 292v-${50*v/vol}"/></g>`}).join('');
for(let [k,v] of [['R',r.resistance],['S',r.support]])if(v)svg+=`<path stroke="#686d67" stroke-dasharray="5 4" d="M0 ${y(v)}H817"/><text x="822" y="${y(v)+5}">${k} ${fmt(v)}</text>`;
$('chart').innerHTML=`<svg viewBox="0 0 930 305">${svg}</svg>`;
put('levels',r.close?`Close ৳${fmt(r.close)} · Support ${fmt(r.support)} · Resistance ${fmt(r.resistance)} · Volume ${fmt(r.rvol,'×')}`:'No current bar');put('plan',r.portfolio==='Held'?'Already held in simulation. No additional purchase.':r.state==='Paper match'?`Illustrative entry ৳${fmt(r.low_entry)}–${fmt(r.high_entry)} · Stop ${fmt(r.stop)} · Target ${fmt(r.target)} · ${s.rule?.split('/')[1]||'fixed'} exit at reference close. Actual levels use the fill.`:'No new entry under the selected rule.');put('base',`${r.profile==='all'?'All eligible days':r.profile||'No'} profile · ${Number(r.n||0)} historical windows. +10% before −5% within ten sessions occurred in ${p(r.hit)}. Mean ten-session close return less 0.5 points was ${p(r.horizon_net)}. Descriptive only.`);if(scroll)$('detail').scrollIntoView()}
function filter(){let list=rows.filter(r=>(!$('state').value||r.state===$('state').value)&&(r.ticker+' '+r.sector).toLowerCase().includes($('find').value.toLowerCase()));put('count',`${list.length} stocks`);table('stocks',['Ticker','State','Portfolio','Close','Support','Resistance','Rel. vol','Setup(s)'],list.map(r=>[r.ticker,r.state,r.portfolio,fmt(r.close),fmt(r.support),fmt(r.resistance),fmt(r.rvol,'×'),r.matches]),detail);$('detail').hidden=!list.length;if(list.length)detail((list.find(r=>r.state==='Paper match')||list[0]).ticker)}$('find').oninput=$('state').onchange=filter;filter();
table('folds',['Year','Entry / exit','Trades','Net mean'],Object.entries(s.schedule).map(([year,rule])=>{let a=trades.filter(t=>t.signal.startsWith(year));return [year,rule||'Cash',a.length,a.length?p(a.reduce((x,t)=>x+t.net,0)/a.length):'—']}));
put('method',s.paper?'Rule frozen before replay. No reselection.':`Each annual choice uses only earlier exits. The current candidate’s month-clustered lower bound after adjustment for 60 comparisons is ${p(s.adjusted_lower)}. It has no independent forward result here.`);
for(let [k,v] of Object.entries(s.checks)){let d=document.createElement('div');d.className=v?'ok':'bad';d.textContent=(v?'✓  ':'×  ')+k;$('checks').append(d)}
if(ranking.length){for(let d of [...new Set(ranking.map(row=>row.trained_through))].sort().reverse())$('year').add(new Option('Through '+d,d));$('year').onchange=()=>table('rules',['Setup / exit','Trades','Active months','Net mean','Adjusted lower'],ranking.filter(r=>r.trained_through===$('year').value).sort((a,b)=>(b.adjusted_lower||-999)-(a.adjusted_lower||-999)).map(r=>[r.rule,r.n,r.months,p(r.mean),p(r.adjusted_lower)]));$('year').onchange()}else $('search').hidden=true;
table('ledger',['Ticker','Signal','Entry','Exit','Rule','Reason','Net','Second feed'],trades.slice().reverse().map(t=>[t.ticker,t.signal,t.entry,t.exit,t.rule,t.order,p(t.net),p(t.alternate_net)]));
function compare(){let n=$('horizon').value,l=$('look').value;put('definition',`From next open, first close up ${n==='30'?25:n}% versus first close down 5%. Flat means neither barrier and a finish within ±0.5%.`);table('cohorts',['Group','Outcome','Windows','Prior return','Volume ratio','Price span','To resistance','Leading peers'],events.filter(e=>e.sessions==n).map(e=>[e.sample,e.outcome,e.n,p(e['return_'+l]),fmt(e['volume_'+l],'×'),p(e['width_'+l]),p(e.to_resistance),p(e.leading_share*100)]))}$('horizon').onchange=$('look').onchange=compare;compare();
put('limits',`${s.first} to ${s.cutoff} · ${s.sessions} index sessions. ${s.excluded_dates} stock bars outside the index calendar excluded. Current listings and static sector assignments create survivorship and classification bias. Historical windows have already been explored.`);
</script></html>"""
