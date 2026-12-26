"""Isolated EcoSoft Analysis chart. Only chart assets and read endpoints may load."""

from __future__ import annotations

import calendar
import shutil
from contextlib import contextmanager
from datetime import UTC, datetime
from itertools import pairwise
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from ..core.chart_patterns import Bar
from .ost_ecosoft import OST_BASE_URL, OSTClient

if TYPE_CHECKING:
    from collections.abc import Iterator

    from playwright.sync_api import Page


def allowed(url: str, method: str) -> bool:
    parsed = urlsplit(url)
    if method != "GET" or f"{parsed.scheme}://{parsed.netloc}" != OST_BASE_URL:
        return False
    path = parsed.path.lower()
    if "%" in path or ".." in path or "\\" in path:
        return False
    return (
        path in {"/analysis", "/core/api/v1/analysis/marketstatus"}
        or path
        in {
            f"/core/api/v1/ta/{name}"
            for name in ("config", "time", "symbols", "search", "history", "marks", "timescale_marks", "quotes")
        }
        or path.startswith(("/scripts/", "/content/", "/bundles/", "/fonts/"))
    )


class ChartError(RuntimeError):
    """Browser failure with no session details in the persisted message."""


@contextmanager
def browser_errors() -> Iterator[None]:
    from playwright.sync_api import Error

    try:
        yield
    except Error as exc:
        raise ChartError(type(exc).__name__) from exc


@contextmanager
def chart_page(client: OSTClient) -> Iterator[Page]:
    from playwright.sync_api import sync_playwright

    with browser_errors(), sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        try:
            ctx = browser.new_context(viewport={"width": 1800, "height": 1180}, service_workers="block")
            ctx.route(
                "**/*",
                lambda route: (
                    route.continue_() if allowed(route.request.url, route.request.method) else route.abort()
                ),
            )
            ctx.route_web_socket("**/*", lambda ws: ws.close())
            ctx.add_cookies(
                [
                    {
                        "name": c["name"],
                        "value": c["value"],
                        "url": OST_BASE_URL + "/",
                        "secure": True,
                        "httpOnly": True,
                    }
                    for c in client.chart_cookies()
                ]
            )
            page = ctx.new_page()
            page.set_default_timeout(15000)
            page.goto(OST_BASE_URL + "/Analysis", wait_until="domcontentloaded")
            yield page
        finally:
            browser.close()


WINDOWS = {
    "1m": ("1", ["1d", "5d"]),
    "5m": ("5", ["5d", "1mo"]),
    "15m": ("15", ["1mo", "3mo"]),
    "1h": ("60", ["3mo", "6mo"]),
    "1D": ("D", ["1mo", "6mo", "1y", "2y", "5y"]),
    "1W": ("W", ["2y", "5y", "10y"]),
    "1M": ("M", ["5y", "10y"]),
}
VIEWS = {f"{iv}-{span}": (res, span) for iv, (res, spans) in WINDOWS.items() for span in spans}
DAY = 86400


def window_start(last: int, span: str) -> int:
    if span.endswith("d"):
        return (last // DAY - int(span[:-1]) + 1) * DAY
    end = datetime.fromtimestamp(last, UTC)
    months = int(span[:-1]) * 12 if span.endswith("y") else int(span[:-2])
    year, index = divmod(end.year * 12 + end.month - 1 - months, 12)
    day = min(end.day, calendar.monthrange(year, index + 1)[1])
    return int(datetime(year, index + 1, day, tzinfo=UTC).timestamp())


def select_chart(page: Page, ticker: str) -> None:
    page.wait_for_function("()=>{try{return tvWidget.activeChart().dataReady()}catch{return false}}")
    page.locator("a").filter(has_text="Technical Chart").first.click()
    page.evaluate(
        """sym=>{
        select2SelectValue('#TradingCode',sym); $('#TradingCode').trigger('change');
    }""",
        ticker,
    )
    page.wait_for_function(
        """sym=>{const c=tvWidget.activeChart();
        return c.symbol()==='DSE:'+sym && c.dataReady() && c._chartWidget.model().mainSeries().bars().size()>0
    }""",
        arg=ticker,
    )
    page.locator("#tv_chart_container iframe").wait_for(state="visible")


@browser_errors()
def set_interval(page: Page, res: str) -> None:
    page.evaluate(
        """r=>{
        const c=tvWidget.activeChart(); c.removeAllShapes(); c.setChartType(1);
        window.intervalReady=c.resolution()===r && c.dataReady();
        if(!intervalReady) c.setResolution(r,()=>window.intervalReady=true);
    }""",
        res,
    )
    page.wait_for_function(
        """r=>{const c=tvWidget.activeChart();
        return window.intervalReady && c.resolution()===r && c.dataReady() && c.chartType()===1
    }""",
        arg=res,
    )


# EcoSoft's embedded TradingView version exposes OHLCV on its main series.
# Read the actual timestamps instead of trusting a resolution label during a reload.
_SNAPSHOT = """()=>{
    const c=tvWidget.activeChart(), b=c._chartWidget.model().mainSeries().bars();
    const rows=[];
    for(let i=b.firstIndex();i<=b.lastIndex() && b.size();i++){
        const v=b.valueAt(i); if(v) rows.push(v.slice(0,6));
    }
    return {symbol:c.symbol(),resolution:c.resolution(),range:c.getVisibleRange(),
            ready:c.dataReady(),shapes:c.getAllShapes().length,rows};
}"""


def visible_bars(snapshot: dict, ticker: str, res: str, start: int) -> list[Bar]:
    if snapshot["symbol"] != "DSE:" + ticker or snapshot["resolution"] != res or not snapshot["ready"]:
        raise ValueError("Chart identity or readiness mismatch")
    left, right = snapshot["range"]["from"], snapshot["range"]["to"]

    # D/W/M candles open at 04:00 UTC but the widget uses midnight on its time axis.
    def axis(t: int) -> int:
        return t if res.isdigit() else t // DAY * DAY

    rows = [Bar(*row) for row in snapshot["rows"] if max(start, left) <= axis(row[0]) <= right]
    if len(rows) < 4 or rows[-1].time != snapshot["rows"][-1][0]:
        raise ValueError("Latest candle missing or too few visible candles")
    seconds = int(res) * 60 if res.isdigit() else {"D": DAY, "W": 7 * DAY, "M": 28 * DAY}[res]
    gaps = [b.time - a.time for a, b in pairwise(rows)]
    if min(gaps) < seconds or min(gaps) > seconds * 1.2:
        raise ValueError("Candle spacing does not match interval")
    return rows


@browser_errors()
def capture_raw(page: Page, ticker: str, view: str) -> tuple[bytes, list[Bar], dict]:
    res, span = VIEWS[view]
    # The widget caps pixels per bar. A full-width canvas forces extra weeks into a one-month view.
    width = 1050 if view == "1D-1mo" else 1800
    if page.viewport_size and page.viewport_size["width"] != width:
        page.set_viewport_size({"width": width, "height": 1180})
        page.wait_for_timeout(400)
    page.evaluate("()=>{tvWidget.activeChart().removeAllShapes()}")
    last = page.evaluate("()=>tvWidget.activeChart()._chartWidget.model().mainSeries().bars().last().value[0]")
    start = window_start(last, span)
    end = last + (60 * int(res) if res.isdigit() else DAY)
    page.evaluate(
        """async range=>{
        const c=tvWidget.activeChart();
        await Promise.race([c.setVisibleRange(range),new Promise(resolve=>setTimeout(resolve,8000))]);
    }""",
        {"from": start, "to": end},
    )
    page.wait_for_timeout(450)
    snap = page.evaluate(_SNAPSHOT)
    rows = visible_bars(snap, ticker, res, start)
    if snap["shapes"]:
        raise ValueError("Old chart markings still visible")
    raw = page.locator("#tv_chart_container iframe").screenshot()
    tolerance = {"M": 32, "W": 8, "D": 4}.get(res, 1 if span == "1d" else 3) * DAY
    partial = rows[0].time - start > tolerance or snap["range"]["from"] < start - tolerance
    if span == "1d" and snap["range"]["from"] // DAY < start // DAY:
        partial = True
    return raw, rows, {"requested_from": start, "visible_range": snap["range"], "partial": partial}


@browser_errors()
def annotate(page: Page, ticker: str, view: str, rows: list[Bar], analysis: dict) -> bytes:
    levels = [("Support", analysis["support"], "#008763"), ("Resistance", analysis["resistance"], "#c03543")]
    if analysis["fibonacci"]:
        levels.append(("Fib 61.8%", analysis["fibonacci"]["retracement"]["0.618"], "#6355c2"))
    pivot = analysis["breakout"].get("pivot")
    if pivot and pivot != analysis["resistance"]:
        levels.append(("Breakout pivot", pivot, "#be7211"))
    page.evaluate(
        """async ([time,levels])=>{
        const c=tvWidget.activeChart(), pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
        // After a visible-range change createShape can throw on 'full_name' while the library
        // still adds the shape, and the call then returns no id. Ignore that throw, locate the
        // new shape by diffing ids and style it via setProperties; the caller verifies the count.
        for(const [label,price,color] of levels){
            const known=new Set(c.getAllShapes().map(shape=>shape.id));
            try{
                c.createShape({time,price},
                    {shape:'horizontal_line',text:label+' '+Number(price.toFixed(3))});
            }catch(error){
                if(!/full_name/.test(String(error&&error.message))) throw error;
            }
            let fresh=[];
            for(let attempt=0;attempt<20&&fresh.length!==1;attempt++){
                await pause(100);
                fresh=c.getAllShapes().filter(shape=>!known.has(shape.id));
            }
            if(fresh.length!==1) throw new Error('shape not created: '+label);
            c.getShapeById(fresh[0].id).setProperties(
                {linecolor:color,textcolor:color,linewidth:2,showLabel:true});
        }
    }""",
        [rows[len(rows) // 2].time, levels],
    )
    page.wait_for_timeout(300)
    snap = page.evaluate(_SNAPSHOT)
    res, span = VIEWS[view]
    latest = visible_bars(snap, ticker, res, window_start(rows[-1].time, span))
    if snap["shapes"] != len(levels) or latest[:-1] != rows[:-1] or latest[-1].time != rows[-1].time:
        raise ValueError("Chart changed during annotation or missing markings")
    return page.locator("#tv_chart_container iframe").screenshot()
