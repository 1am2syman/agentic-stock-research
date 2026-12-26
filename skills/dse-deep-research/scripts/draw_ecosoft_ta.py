#!/usr/bin/env python3
"""
Live Interactive EcoSoftBD Technical Analysis Markup Script.
Uses EcoSoftBD's TradingView Charting Library (`tvWidget.activeChart()`) in the headed X11 browser
to switch timeframes (Daily/Weekly), toggle Adjusted/Unadjusted verification, draw real TA shapes,
and save screenshots into <workdir>/charts/ (and optionally copy to <workdir>/web/assets/ and --art-dir).
"""
import argparse
import json
import os
import shutil
import subprocess
import time

D = 86400


def ab_eval(session: str, js: str) -> str:
    r = subprocess.run(["agent-browser", "--session", session, "eval", js], capture_output=True, text=True)
    if r.returncode != 0:
        print("EVAL ERR:", r.stderr[:240], flush=True)
    return r.stdout.strip()


def ab_shot(session: str, chart_dir: str, asset_dir: str, art_dir: str, name: str):
    p = os.path.join(chart_dir, name)
    subprocess.run(["agent-browser", "--session", session, "screenshot", p], check=True)
    if asset_dir:
        os.makedirs(asset_dir, exist_ok=True)
        shutil.copy2(p, os.path.join(asset_dir, name))
    if art_dir:
        os.makedirs(art_dir, exist_ok=True)
        shutil.copy2(p, os.path.join(art_dir, name))
    print(f"Saved EcoSoftBD drawn TA chart: {p}", flush=True)


def run_markups(workdir: str, session: str, tab_id: str, specs: list, unadjusted_sym: str, art_dir: str):
    chart_dir = os.path.join(workdir, "charts")
    asset_dir = os.path.join(workdir, "web", "assets")
    os.makedirs(chart_dir, exist_ok=True)

    # Always lock onto the EcoSoftBD tab (t1 by default)
    subprocess.run(["agent-browser", "--session", session, "tab", tab_id], check=True)
    ab_eval(session, '(() => { const t = Array.from(document.querySelectorAll("a")).find(a => a.textContent.includes("Technical Chart")); if (t) t.click(); window.scrollTo(0,0); return "ok"; })()')
    time.sleep(1.5)

    now = int(time.time())
    for sp in specs:
        sym = sp["sym"]
        res = sp.get("res", "D")
        lb = sp.get("lookback_d", 300 if res == "D" else 1100)
        print(f"Drawing TA on EcoSoftBD for {sym} ({res})...", flush=True)
        ab_eval(session, f'(() => {{ select2SelectValue("#TradingCode", "{sym}"); $("#TradingCode").trigger("change"); return "{sym}"; }})()')
        time.sleep(2.5)

        shape_cmds = []
        for sh in sp.get("shapes", []):
            kind = sh["kind"]
            if kind == "hline":
                t_off = sh.get("days_ago", 180)
                shape_cmds.append(
                    f'ch.createShape({{time:{now - t_off*D}, price:{sh["price"]}}}, '
                    f'{{shape:"horizontal_line", text:{json.dumps(sh.get("text", ""))}, '
                    f'overrides:{{linecolor:"{sh.get("color", "#22c55e")}", linewidth:2, linestyle:{sh.get("linestyle", 0)}, showLabel:true, textcolor:"{sh.get("color", "#22c55e")}", fontsize:12}}}});'
                )
            elif kind == "rect":
                t1 = now - sh.get("start_days_ago", 120) * D
                t2 = now + sh.get("end_days_ahead", 15) * D
                shape_cmds.append(
                    f'ch.createMultipointShape([{{time:{t1}, price:{sh["hi"]}}}, {{time:{t2}, price:{sh["lo"]}}}], '
                    f'{{shape:"rectangle", overrides:{{color:"{sh.get("color", "#22c55e")}", backgroundColor:"{sh.get("bg", "rgba(34,197,94,0.16)")}", linewidth:2}}}});'
                )
            elif kind == "trend":
                t1 = now - sh["d1_ago"] * D
                t2 = now - sh["d2_ago"] * D
                shape_cmds.append(
                    f'ch.createMultipointShape([{{time:{t1}, price:{sh["p1"]}}}, {{time:{t2}, price:{sh["p2"]}}}], '
                    f'{{shape:"trend_line", overrides:{{linecolor:"{sh.get("color", "#f59e0b")}", linewidth:2, extendRight:true}}}});'
                )

        draw_js = f"""(() => {{
          const ch = tvWidget.activeChart();
          if (ch.resolution() !== "{res}") {{ ch.setResolution("{res}", () => {{}}); }}
          ch.removeAllShapes();
          try {{ ch.setVisibleRange({{from: {now - lb*D}, to: {now + 20*D}}}); }} catch(e) {{}}
          {chr(10).join(shape_cmds)}
          return "drawn:" + ch.getAllShapes().length;
        }})()"""
        out = ab_eval(session, draw_js)
        time.sleep(1.8 if res == "D" else 2.8)
        if res == "W":
            out = ab_eval(session, draw_js)
            time.sleep(1.5)
        print(f"  {sym} -> {out}", flush=True)
        ab_shot(session, chart_dir, asset_dir, art_dir, f"ecosoft_TA_DRAWN_{sym}.png")

    if unadjusted_sym:
        ab_eval(session, f'(() => {{ const ch = tvWidget.activeChart(); if (ch.resolution() !== "D") ch.setResolution("D", ()=>{{}}); select2SelectValue("#TradingCode", "{unadjusted_sym}"); $("#TradingCode").trigger("change"); return "reset D"; }})()')
        time.sleep(2.5)
        ab_eval(session, '(() => { if (typeof toggleAdjustedData === "function") toggleAdjustedData(); return "toggled Unadjusted"; })()')
        time.sleep(2.0)
        ab_shot(session, chart_dir, asset_dir, art_dir, f"ecosoft_TA_UNADJUSTED_{unadjusted_sym}.png")
        ab_eval(session, '(() => { if (typeof toggleAdjustedData === "function") toggleAdjustedData(); return "restored Adjusted"; })()')


def main():
    ap = argparse.ArgumentParser(description="Draw live TA markups on EcoSoftBD via tvWidget.activeChart().")
    ap.add_argument("--workdir", default=os.environ.get("WORKDIR", os.getcwd()), help="Research working directory")
    ap.add_argument("--session", default="dse", help="agent-browser session name (default: dse)")
    ap.add_argument("--tab", default="t1", help="EcoSoftBD tab ID (default: t1)")
    ap.add_argument("--specs", required=True, help="Path to JSON file containing list of TA markup specs")
    ap.add_argument("--unadjusted-sym", default="", help="Optional ticker to capture Unadjusted ex-div verification")
    ap.add_argument("--art-dir", default="", help="Optional artifact directory to copy PNGs into")
    args = ap.parse_args()

    try:
        with open(args.specs) as stream:
            specs = json.load(stream)
    except (OSError, ValueError) as exc:
        ap.error(str(exc))
    run_markups(args.workdir, args.session, args.tab, specs, args.unadjusted_sym, args.art_dir)


if __name__ == "__main__":
    main()
