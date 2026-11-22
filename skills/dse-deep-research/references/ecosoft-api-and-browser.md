# EcoSoftBD API, Headed X11 Browser & `tvWidget` Technical Drawing Reference

Exact literal commands, REST endpoints, JSON quirks, and TradingView Charting Library calls verified on `https://ost.ecosoftbd.com/Analysis`.

## 1. Headed Browser Observability on Hyprland / Wayland (Literal Commands)

Chromium launched with `--ozone-platform=wayland` withholds CDP screencast frames on Hyprland, leaving the observability dashboard stuck on `"Waiting for frames..."`. Always launch with **X11/XWayland**:

```bash
export TS_HOST="$(tailscale status --json | python3 -c 'import sys,json; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
agent-browser dashboard start --port 4848 --allowed-origins "https://${TS_HOST}:4848"
tailscale serve --bg --https=4848 http://127.0.0.1:4848

agent-browser --session dse --headed \
  --args "--ozone-platform=x11,--window-size=1440,900" \
  open https://ost.ecosoftbd.com/Analysis
```

### Tab-ID Discipline (Critical Gotcha)
`agent-browser --session dse tab <id>` requires **stable tab IDs (`t1`, `t2`)**, NOT integers (`0`, `1`). Always inspect tabs with `agent-browser --session dse tab list` and explicitly run `agent-browser --session dse tab t1` before taking EcoSoftBD screenshots or calling `tvWidget`, and `tab t2` before inspecting the published HTML dossier.

---

## 2. EcoSoftBD Authenticated REST Endpoints (Run via `agent-browser --session dse eval`)

Once authenticated on tab `t1`, fetch JSON directly from the same-origin session cookies (zero extra auth plumbing):

| Dataset | Exact Endpoint | Notes / Gotchas |
| :--- | :--- | :--- |
| Full stock list (~385 tickers) | `GET /core/api/v1/Analysis/GetStockList` | Filter `BoardText === "Main"` for Main-Board equities (~369 companies). |
| Company 8Y financials, 4Y quarterly EPS, 3Y monthly shareholding | `GET /core/api/v1/Analysis/CompanyData/{TICKER}` | **Path parameter**, NOT `?symbol=`. `Financials` includes `Year == 0` summary rows — always filter `Year >= 2010`. |
| Historical Record Dates & Dividend Marks | `GET /core/api/v1/Ta/timescale_marks?symbol={TICKER}&from=1546300800&to=1830297600&resolution=D` | Includes `0%` EGM marks — filter nonzero dividend declarations and sum same-year interim + final cash payouts. |
| Upcoming & Recent AGM / Dividend Declarations | `GET /core/api/v1/Analysis/GetAgmList` *(or EcoSoftBD AGM tab endpoint)* | Parse `NOCFPS of Tk. X` and auditor remarks with regex. |
| Latest 250 DSE Price-Sensitive Disclosures | `GET /core/api/v1/News/GetLatestNews?take=250` *(or `/core/api/v1/Analysis/GetNews`)* | Keys: `['Id','Symbol','PostDate','Text','ClosingPrice','ChangePercentage','HighlightDate']`. |

### Literal One-Shot Pull for Stock List, AGM & News
```bash
agent-browser --session dse tab t1
agent-browser --session dse eval '(async () => {
  const r = await fetch("/core/api/v1/Analysis/GetStockList").then(x => x.json());
  return JSON.stringify(r);
})()' > "$WORKDIR/data/ecosoft_stocks.json"
```
*(Note: `agent-browser eval` wraps returned strings as a JSON string; unwrap once with `json.loads()` if `isinstance(parsed, str)`.)*

### Key Fields Inside `CompanyData/{TICKER}`
- Top-level: `TradingCode`, `PaidUpCapitalMN`, `TotalSecurities`, `ReserveAndSurplusMN`, `MarketCategory`, `RightIssue`, `BonusInfo`, `Remark` (check `Remark` for **Revaluation Reserve / Revaluation Surplus** added to Reserve & Surplus!), `YearEnd`, `NAV`, `PE`, `EpsQ1..Q3`.
- `Financials[]`: `Year`, `Eps`, `RestatedEps`, `NetAssetPerShare`, `NetProfitAfterTaxMN`, `YearEndPE`, `DividendPercentage`, `DividendYield`, `Bonus`.
- `ShareHoldings[]`: monthly snapshots with `Date`, `SharePercentageSponsorDirector`, `SharePercentageGovt`, `SharePercentageInstitute`, `SharePercentageForeign`, `SharePercentagePublic`.

---

## 3. EcoSoftBD Live `tvWidget.activeChart()` Technical Drawing API

### Switch Symbol & Tab
```javascript
// Switch to Technical Chart tab
(() => {
  const t = Array.from(document.querySelectorAll("a")).find(a => a.textContent.includes("Technical Chart"));
  if (t) t.click();
  window.scrollTo(0, 0);
  return "ok";
})()

// Switch to Fundamental Tab (for screenshot audit)
(() => {
  const t = Array.from(document.querySelectorAll("a")).find(a => a.textContent.includes("Fundamental"));
  if (t) t.click();
  window.scrollTo(0, 0);
  return "ok";
})()

// Change active ticker cleanly via EcoSoftBD's Select2 helper
(() => {
  select2SelectValue("#TradingCode", "SQURPHARMA");
  $("#TradingCode").trigger("change");
  return "SQURPHARMA";
})()
```

### Draw Real Shapes, Switch Timeframes (`"D"` / `"W"`) & Verify Unadjusted Ex-Div Gaps
```javascript
(() => {
  const ch = tvWidget.activeChart();
  if (ch.resolution() !== "W") { ch.setResolution("W", () => {}); } // "D" for Daily, "W" for Weekly
  ch.removeAllShapes();
  try { ch.setVisibleRange({ from: NOW - 1100*86400, to: NOW + 25*86400 }); } catch (e) {}

  // Accumulation / Entry Zone Rectangle
  ch.createMultipointShape(
    [{ time: NOW - 420*86400, price: 152.00 }, { time: NOW + 20*86400, price: 118.00 }],
    { shape: "rectangle", overrides: { color: "#22c55e", backgroundColor: "rgba(34,197,94,0.14)", linewidth: 2 } }
  );

  // Horizontal Support / Resistance / Target / Stop Line with Label
  ch.createShape(
    { time: NOW - 380*86400, price: 152.00 },
    { shape: "horizontal_line", text: "Weekly Breakout Trigger: 152.00",
      overrides: { linecolor: "#22c55e", linewidth: 2, linestyle: 0, showLabel: true, textcolor: "#22c55e", fontsize: 12 } }
  );

  // Trendline (linestyle: 0=solid, 2=dashed)
  ch.createMultipointShape(
    [{ time: NOW - 900*86400, price: 210.00 }, { time: NOW - 60*86400, price: 152.00 }],
    { shape: "trend_line", overrides: { linecolor: "#a855f7", linewidth: 2, extendRight: true } }
  );

  return "drawn:" + ch.getAllShapes().length;
})()
```

- **Weekly (`"W"`) Gotcha:** When switching from Daily to Weekly, wait `~2.8s` for weekly bars to load and re-apply `draw_js` once so shape coordinates snap to weekly bars cleanly.
- **Unadjusted Ex-Dividend Gap Verification:** Toggle `if (typeof toggleAdjustedData === "function") toggleAdjustedData();`, wait `2.0s`, capture screenshot proving the raw exchange ex-dividend drop, then call `toggleAdjustedData()` again to restore Adjusted mode.
