"""Portable paired accumulation research report."""

from html import escape

import pandas as pd


def render(output, cutoff):
    comparisons = []
    stocks = []
    for name in ("primary", "second"):
        folder = output / name
        comparisons.append(pd.read_csv(folder / "comparison.csv").assign(feed=name))
        stocks.append(
            pd.read_csv(folder / "tickers.csv")
            .set_index("ticker")
            .add_prefix(name + "_")
        )
    paired = stocks[0].join(stocks[1], how="outer")
    paired["both"] = paired.primary_repeated & paired.second_repeated
    paired["checked"] = (
        paired.both
        & (paired.primary_verified == paired.primary_later)
        & (paired.second_verified == paired.second_later)
    )
    paired = paired.sort_values(
        ["checked", "both", "primary_later"], ascending=False
    ).reset_index()
    paired.to_csv(output / "paired.csv", index=False)
    results = pd.concat(comparisons)
    results.to_csv(output / "comparison.csv", index=False)
    page = (
        HTML.replace("@cutoff", escape(cutoff))
        .replace("@data", results.to_json(orient="records"))
        .replace("@stocks", paired.to_json(orient="records"))
    )
    path = output / "index.html"
    path.write_text(page, encoding="utf-8")
    return path


HTML = """<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Accumulation study · DSE</title><style>
*{box-sizing:border-box}body{margin:auto;background:#f7f6ef;color:#153a3b;font:16px/1.55 system-ui;max-width:1170px;padding:3vw}header,nav,.line{display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between}header{border-bottom:2px solid;padding-bottom:12px}h1,h2{font:normal 36px/1.05 Georgia;margin:26px 0 12px}h1{font-size:clamp(40px,6vw,72px);letter-spacing:-.04em}b,th,small{font:600 13px monospace}p{max-width:88ch;color:#496161}nav{justify-content:flex-start}a{color:#086357}article{background:white;border:1px solid #d2dcd5;padding:18px;margin:18px 0}select,input{font:inherit;background:white;color:inherit;padding:8px;border:1px solid #9eafac;max-width:100%}.scroll{overflow:auto;max-height:420px}table{width:100%;border-collapse:collapse;white-space:nowrap;font-variant-numeric:tabular-nums;font-size:14px}td,th{text-align:right;padding:9px;border-bottom:1px solid #dde4dd}th{background:#e6eee7;position:sticky;top:0}td:first-child,th:first-child{text-align:left}tr:hover{background:#eff7ef}.neg{color:#a33b1d}.pos{color:#007262}.row{display:grid;grid-template-columns:120px 1fr 82px;align-items:center;gap:10px;margin:9px 0}.track{background:linear-gradient(to right,#fff 49.8%,#87a09e 50%,#fff 50.2%)}.bar{height:14px;background:#08766a}.row span{text-align:right;font-variant-numeric:tabular-nums}section{margin-top:36px;border-top:1px solid #b3c2ba}strong{color:#ac431f}@media(max-width:600px){body{padding:14px}article{padding:10px}.row{font-size:13px;grid-template-columns:95px 1fr 65px;gap:5px}h2{font-size:28px}}
</style><header><b>DSE / TECHNICAL RESEARCH</b><small>2017 → @cutoff</small><strong>Paper only</strong></header><main>
<h1>Which entries earn their place?</h1><p>Six refinements compete against the same accumulation entry and volume-weighted exit. Each portfolio starts with ৳10 lakh. Both providers replay their own calendars. The original paper rule remains frozen.</p>
<article><div class="line"><select id="feed" aria-label="Source"><option value="primary">Primary feed</option><option value="second">Second feed</option></select><select id="measure" aria-label="Performance metric"><option value="mean">Net per trade · 0.5% costs</option><option value="stress">Net per trade · 1% costs</option><option value="return_pct">Portfolio return</option><option value="drawdown">Drawdown magnitude</option></select></div><div id="bars"></div><small>Percent · zero at centre · scale follows selection</small></article>
<div id="outcomes" class="scroll"></div><p>Δ is the difference from the baseline in percentage points. Intervals resample the same calendar months for both arms 10,000 times with a Bonferroni adjustment for six comparisons. A range spanning zero leaves the direction uncertain.</p>
<section><h2>What did each filter give up?</h2><div id="keep" class="scroll"></div><p>Each opportunity is identified by ticker and original accumulation date. A breakout has a one-session delay. Kept refers to the original signal, even if the delayed fill produced a different return. Added trades can replace excluded trades. A large win means at least 10% net.</p></section>
<section><h2>Did individual stocks repeat?</h2><p id="summary"></p><nav><input id="query" placeholder="Find a ticker" aria-label="Ticker"><select id="show" aria-label="Ticker sample"><option value="all">All stocks</option><option value="both">Repeated on both</option><option value="checked">Repeated and fully checked</option><option value="recent">Eligible next year on both</option></select><output id="count"></output></nav><div class="scroll" id="profile"></div>
<p>A ticker qualifies each January after at least eight isolated closed trades across two or more signal years with positive average returns at 1% costs after dropping its best trade. The table measures later signals in qualifying years. Repeaters pass that same test again. Checked requires all later fills to pass the 2% cross-feed scale check. These are exploratory screens across many tickers, with no claim of individual statistical significance.</p></section>
<section><h2>Rules and evidence</h2><p>Absorption requires a high within 1% of resistance and a close in the top third of the bar. Turnover compares the last three bars with the preceding ten. Contraction requires five-bar mean volume below 80% of the preceding fifteen. Strength compares twenty-session returns with DSEX. Breakout waits one session for a close above the original resistance on at least 1.5× relative volume. History uses the January ticker test.</p>
<p>Historical listings, static sectors, previously explored dates and daily volume proxies limit interpretation. Settlement and opening queues are approximations. The stress test reprices the same fills. No forward performance is included.</p><nav><a href="comparison.csv">All metrics</a><a href="paired.csv">Paired stocks</a></nav><nav id="downloads"></nav></section></main>
<script>
const data=@data,stocks=@stocks,$=id=>document.getElementById(id),fmt=x=>x==null?'—':Number(x).toFixed(2),pct=x=>x==null?'—':fmt(x)+'%';
function grid(id,headers,rows){let t=document.createElement('table');$(id).replaceChildren(t);let h=t.createTHead().insertRow();headers.forEach(x=>{let th=document.createElement('th');th.textContent=x;h.append(th)});let b=t.createTBody();rows.forEach(row=>{let tr=b.insertRow();row.forEach(x=>tr.insertCell().textContent=x??'—')})}
function update(){let feed=$('feed').value,rows=data.filter(x=>x.feed===feed),m=$('measure').value,scale=Math.max(.01,...rows.map(r=>Math.abs(r[m]||0)));$('bars').replaceChildren();for(let r of rows){let val=r[m],w=50*Math.abs(val)/scale,d=document.createElement('div');d.className='row';d.innerHTML=`<div></div><div class="track"><div class="bar" style="margin-left:${val<0?50-w:50}%;width:${w}%;background:${val<0?'#b04b30':'#08766a'}"></div></div><span>${pct(val)}</span>`;d.firstChild.textContent=r.gate;$('bars').append(d)}
grid('outcomes',['Filter','Trades','Net','1% costs','Win rate','Δ','Adjusted interval','Drawdown','Verified'],rows.map(r=>[r.gate,r.trades,pct(r.mean),pct(r.stress),pct(r.win),fmt(r.delta),fmt(r.delta_low)+' to '+fmt(r.delta_high),pct(r.drawdown),r.verified]));
grid('keep',['Filter','Kept','Added','Losses skipped','Total losses','Large wins kept','Top 5 kept','New total large wins'],rows.map(r=>[r.gate,r.retained,r.added,r.losses_avoided,r.losses,r.big_retained,r.best5_retained,r.big_wins]));$('downloads').replaceChildren();for(let name of ['trades','equity','tickers','isolated','close']){let a=document.createElement('a');a.href=feed+'/'+name+'.csv';a.textContent=feed+' / '+name;$('downloads').append(a)}}
$('summary').textContent=`${stocks.filter(r=>r.both).length} of ${stocks.length} stocks repeated on both feeds. ${stocks.filter(r=>r.checked).length} also passed every later price check.`;
function search(){let mode=$('show').value,rows=stocks.filter(r=>r.ticker.includes($('query').value.toUpperCase())&&(mode==='all'||(mode==='recent'?r.primary_next_year&&r.second_next_year:r[mode])));$('count').textContent=rows.length+' stocks';grid('profile',['Ticker','Primary n','Net','Stress ex best','Second n','Net','Stress ex best','Repeated','Checked'],rows.map(r=>[r.ticker,r.primary_later,pct(r.primary_mean),pct(r.primary_stress_ex_best),r.second_later,pct(r.second_mean),pct(r.second_stress_ex_best),r.both?'Yes':'—',r.checked?'Yes':'—']))}
$('query').oninput=$('show').onchange=search;$('feed').onchange=$('measure').onchange=update;update();search();
</script></html>"""
