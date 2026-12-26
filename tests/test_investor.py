"""Tests for the dynamic offline DSE investor dashboard and synced Markdown renderer."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest

from dse_ai_trading.renderers.investor import InvestorRenderResult, render_investor

REPO_ROOT = Path(__file__).resolve().parents[1]
WRAPPER_SCRIPT = REPO_ROOT / "skills" / "dse-deep-research" / "scripts" / "build_investor_html.py"
RENDERER_SOURCE = REPO_ROOT / "src" / "dse_ai_trading" / "renderers" / "investor.py"


def _write_research(workdir: Path, payload: dict[str, Any]) -> Path:
    reports = workdir / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    path = reports / "research.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def _sample_payload() -> dict[str, Any]:
    return {
        "as_of": "2026-11-22",
        "tbill_pct": 8.5,
        "candidates": [
            {
                "ticker": "ALPHA",
                "sector": "Pharmaceuticals",
                "price": 210.0,
                "sleeves": ["dividend", "multibagger"],
                "quality": "VERIFIED",
                "reasons": ["Net cash balance sheet", "Consistent cash payout history"],
                "timing": "Buy Zone (Day 5)",
                "stop": 199.5,
                "targets": [228.0, 420.0],
                "base_yield_pct": 6.5,
                "debt_to_equity": 0.02,
                "range_n": 24,
                "score": 91.5,
                "notes": ["Strong cash conversion", "Monitor quarterly working capital"],
            },
            {
                "ticker": "BETA",
                "sector": "Bank",
                "price": 25.0,
                "sleeves": ["dividend", "buy_zone"],
                "quality": "CAUTION",
                "reasons": ["High yield above T-bill", "Moderate liquidity"],
                "timing": "Accumulate Near Floor",
                "stop": 22.5,
                "targets": [29.0, 32.0],
                "base_yield_pct": 9.8,
                "debt_to_equity": None,
                "range_n": 4,
                "score": 78.2,
                "notes": ["Only 4 range samples — use as valuation floor only"],
            },
            {
                "ticker": "GAMMA",
                "sector": "Engineering",
                "price": 80.0,
                "sleeves": ["breakout"],
                "quality": "REJECTED",
                "reasons": ["High leverage above threshold", "Negative free cash flow"],
                "timing": "Avoid",
                "stop": None,
                "targets": [],
                "base_yield_pct": None,
                "debt_to_equity": 2.45,
                "range_n": None,
                "score": 32.0,
                "notes": ["Disqualified in solvency audit"],
            },
            {
                "ticker": "DELTA",
                "sector": "Telecom",
                "price": 30.0,
                "sleeves": ["growth"],
                "quality": "UNVERIFIED",
                "reasons": ["Pending latest filing check"],
                "timing": "Watchlist",
                "stop": 27.0,
                "targets": [35.0],
                "base_yield_pct": 7.1,
                "debt_to_equity": 0.45,
                "range_n": 18,
                "score": 68.0,
                "notes": [],
            },
        ],
        "portfolio": [
            {"ticker": "ALPHA", "weight_pct": 60.0, "price": 210.0},
            {"ticker": "BETA", "weight_pct": 40.0, "price": 25.0},
        ],
        "backtests": {
            "Dividend Income": "+59.9% over 5Y vs benchmark -16.3% after 0.50% round-trip cost.",
            "Growth & Trend": "+36.3% post-floor vs benchmark -18.1%.",
        },
    }


class _TagInventoryParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.scripts: list[dict[str, str | None]] = []
        self.external_urls: list[str] = []
        self.imgs: list[dict[str, str | None]] = []
        self.roles: list[str] = []
        self.ids: set[str] = set()
        self.aria_refs: list[tuple[str, str]] = []
        self.label_fors: list[str] = []
        self.memo_targets: list[str] = []
        self.expand_tbodies: list[str] = []
        self._in_data_script = False
        self.data_script_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if attr_map.get("id"):
            self.ids.add(attr_map["id"] or "")
        for ref_attr in ("aria-controls", "aria-labelledby"):
            if attr_map.get(ref_attr):
                self.aria_refs.append((ref_attr, attr_map[ref_attr] or ""))
        if tag == "label" and attr_map.get("for"):
            self.label_fors.append(attr_map["for"] or "")
        if attr_map.get("data-memo-target"):
            self.memo_targets.append(attr_map["data-memo-target"] or "")
        if attr_map.get("data-expand-tbody"):
            self.expand_tbodies.append(attr_map["data-expand-tbody"] or "")
        if tag == "script":
            self.scripts.append(attr_map)
            if attr_map.get("id") == "research-data":
                self._in_data_script = True
        if tag == "img":
            self.imgs.append(attr_map)
        if "role" in attr_map and attr_map["role"]:
            self.roles.append(attr_map["role"])
        for k in ("href", "src"):
            val = attr_map.get(k) or ""
            if val.startswith(("http://", "https://", "//")):
                self.external_urls.append(f"{tag}[{k}]={val}")

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._in_data_script:
            self._in_data_script = False

    def handle_data(self, data: str) -> None:
        if self._in_data_script:
            self.data_script_text.append(data)


def _extract_inline_js(html_text: str) -> str:
    matches = re.findall(r"<script(?![^>]*type=['\"]application/json['\"])[^>]*>(.*?)</script>", html_text, flags=re.S)
    return "\n;\n".join(matches)


def test_each_strategy_sorts_its_own_scores(tmp_path: Path) -> None:
    report = _sample_payload()
    report['candidates'] = [dict(ticker=ticker, sleeves=['growth', 'breakout'], score=95,
                                  scores={'growth':growth, 'breakout':breakout})
                            for ticker,growth,breakout in [('FIRST',95,40),('SECOND',65,90)]]
    report['portfolio'] = []
    _write_research(tmp_path, report)
    markdown = render_investor(tmp_path).markdown_path.read_text()
    growth = markdown.split('### Growth & Trend')[1].split('###')[0]
    breakout = markdown.split('### Base Breakouts')[1].split('###')[0]
    assert growth.index('FIRST') < growth.index('SECOND') and '65.00' in growth
    assert breakout.index('SECOND') < breakout.index('FIRST') and '40.00' in breakout


def test_render_investor_full_contract_and_sync(tmp_path: Path) -> None:
    _write_research(tmp_path, _sample_payload())
    res = render_investor(tmp_path)

    assert isinstance(res, InvestorRenderResult)
    assert res.html_path == tmp_path / "web" / "index.html"
    assert res.markdown_path == tmp_path / "reports" / "investor.md"
    assert res.html_path.is_file()
    assert res.markdown_path.is_file()

    html_text = res.html_path.read_text(encoding="utf-8")
    md_text = res.markdown_path.read_text(encoding="utf-8")

    parser = _TagInventoryParser()
    parser.feed(html_text)

    # Zero external dependencies or CDN URLs
    assert parser.external_urls == []
    assert "fonts.googleapis.com" not in html_text
    assert "http://" not in html_text
    assert "https://" not in html_text

    # Keyboard accessibility semantics & referential integrity
    assert 'class="skip-link"' in html_text
    assert "tablist" in parser.roles
    assert "tab" in parser.roles
    assert "tabpanel" in parser.roles
    assert "dialog" in parser.roles
    assert 'aria-modal="true"' in html_text
    assert 'aria-expanded="false"' in html_text
    assert "ArrowRight" in html_text and "ArrowLeft" in html_text
    for ref_attr, ref_id in parser.aria_refs:
        assert ref_id in parser.ids, f"Broken {ref_attr}={ref_id!r}"
    for target_id in parser.label_fors:
        assert target_id in parser.ids, f"Broken label for={target_id!r}"
    for target_id in parser.memo_targets:
        assert target_id in parser.ids, f"Broken data-memo-target={target_id!r}"
    for target_id in parser.expand_tbodies:
        assert target_id in parser.ids, f"Broken data-expand-tbody={target_id!r}"

    # No stray Python f-string doubled braces leaked into rendered CSS or JS
    assert "{{" not in html_text
    assert "}}" not in html_text

    # Embedded JSON parses cleanly and preserves data
    embedded = json.loads("".join(parser.data_script_text))
    assert embedded["as_of"] == "2026-11-22"
    assert embedded["tbill_pct"] == 8.5
    assert [c["ticker"] for c in embedded["candidates"]] == ["ALPHA", "BETA", "GAMMA", "DELTA"]
    assert [p["ticker"] for p in embedded["portfolio"]] == ["ALPHA", "BETA"]

    # Dynamic sleeve tabs and content present in HTML & synced Markdown
    for label in ("Dividend Income", "Growth &amp; Trend", "Buy Zones", "Base Breakouts", "Multi-Baggers"):
        assert label in html_text
    for sym in ("ALPHA", "BETA", "GAMMA", "DELTA"):
        assert sym in html_text
        assert sym in md_text

    # Model order sizing math at default 1,000,000 BDT:
    # ALPHA: 60% = 600,000 / 210 = 2,857 shares -> cost 599,970
    # BETA:  40% = 400,000 / 25  = 16,000 shares -> cost 400,000
    assert "2,857 shares" in html_text
    assert "16,000 shares" in html_text
    assert "2,857" in md_text
    assert "16,000" in md_text

    # Low-sample range_n warning shown for BETA (range_n=4 < 15), not for ALPHA (range_n=24)
    assert "N=4 (low sample)" in html_text
    assert "N=4 (low sample)" in md_text
    assert "N=24 (low sample)" not in html_text

    # Backtest summaries synced in both outputs
    assert "+59.9% over 5Y vs benchmark -16.3%" in html_text
    assert "+59.9% over 5Y vs benchmark -16.3%" in md_text
    assert "+36.3% post-floor vs benchmark -18.1%" in html_text
    assert "+36.3% post-floor vs benchmark -18.1%" in md_text

    # Rejected candidate callout present
    assert "High leverage above threshold" in html_text
    assert "High leverage above threshold" in md_text

    # Optional sanity check on JS syntax if node is installed locally
    node_bin = shutil.which("node")
    if node_bin:
        js_code = _extract_inline_js(html_text)
        proc = subprocess.run([node_bin, "--check"], input=js_code, text=True, capture_output=True)
        assert proc.returncode == 0, f"Inline JS syntax error:\n{proc.stderr}"


def test_changing_data_replaces_all_previous_and_no_hardcoded_picks(tmp_path: Path) -> None:
    first_payload = _sample_payload()
    _write_research(tmp_path, first_payload)
    render_investor(tmp_path)

    second_payload = {
        "as_of": "2027-04-15",
        "tbill_pct": 7.25,
        "candidates": [
            {
                "ticker": "OMEGA",
                "sector": "Cement",
                "price": 120.0,
                "sleeves": ["Custom Deep Value"],
                "quality": "VERIFIED",
                "reasons": ["Clean audit"],
                "timing": "Accumulate",
                "stop": 108.0,
                "targets": [150.0],
                "base_yield_pct": 5.5,
                "debt_to_equity": 0.15,
                "range_n": 20,
                "score": 88.0,
                "notes": ["Fresh dataset note"],
            }
        ],
        "portfolio": [{"ticker": "OMEGA", "weight_pct": 100.0, "price": 120.0}],
        "backtests": {"Custom Deep Value": "+22.4% annualized over 3Y."},
    }
    _write_research(tmp_path, second_payload)
    res = render_investor(tmp_path)

    html_text = res.html_path.read_text(encoding="utf-8")
    md_text = res.markdown_path.read_text(encoding="utf-8")

    # New data present
    for expected in ("2027-04-15", "7.25%", "OMEGA", "Cement", "Custom Deep Value", "+22.4% annualized"):
        assert expected in html_text
        assert expected in md_text

    # Zero stale data from first run and zero legacy hardcoded recommendations
    for forbidden in (
        "2026-11-22",
        "ALPHA",
        "BETA",
        "GAMMA",
        "DELTA",
        "SQURPHARMA",
        "JAMUNABANK",
        "BSRMSTEEL",
        "MPETROLEUM",
        "BRACBANK",
        "PUBALIBANK",
        "22 Nov 2026",
    ):
        assert forbidden not in html_text
        assert forbidden not in md_text

    # Source files themselves must not contain legacy hardcoded tickers or external CDNs
    renderer_code = RENDERER_SOURCE.read_text(encoding="utf-8")
    wrapper_code = WRAPPER_SCRIPT.read_text(encoding="utf-8")
    for code in (renderer_code, wrapper_code):
        for legacy in ("SQURPHARMA", "JAMUNABANK", "BSRMSTEEL", "MPETROLEUM", "fonts.googleapis.com", "MODEL_ALLOC"):
            assert legacy not in code


def test_hostile_text_safe_escaping_html_and_markdown(tmp_path: Path) -> None:
    xss_script = '</script><script>alert("xss")</script>'
    xss_img = '<img src=x onerror=alert(1)>'
    xss_attr = '" onclick="alert(2)" data-x="'
    xss_svg = "<svg onload=alert(3)>"
    pipe_break = "Row A | Col B\nNext Line | <script>bad()</script>"
    uni_seps = "Line\u2028Sep\u2029End"
    tpl_lit = "${alert(4)} `backtick` <!-- comment -->"

    hostile_payload = {
        "as_of": f"2026-12-01 {xss_script}",
        "tbill_pct": 8.0,
        "candidates": [
            {
                "ticker": f"EVIL{xss_script}",
                "sector": f"Tech {xss_img}",
                "price": 100.0,
                "sleeves": [f"Sleeve {xss_attr}", f"Pipe {pipe_break}"],
                "quality": "CAUTION",
                "reasons": [xss_svg, pipe_break, uni_seps],
                "timing": f"Now {tpl_lit}",
                "stop": 90.0,
                "targets": [125.0],
                "base_yield_pct": 6.0,
                "debt_to_equity": 0.5,
                "range_n": 10,
                "score": 55.5,
                "notes": [xss_script, xss_img, xss_attr, tpl_lit],
            }
        ],
        "portfolio": [{"ticker": f"EVIL{xss_script}", "weight_pct": 100.0, "price": 100.0}],
        "backtests": {f"Strat {xss_img} | Key": f"Summary {xss_script}\n{pipe_break}"},
    }

    _write_research(tmp_path, hostile_payload)
    res = render_investor(tmp_path)
    html_text = res.html_path.read_text(encoding="utf-8")
    md_text = res.markdown_path.read_text(encoding="utf-8")

    # 1. No raw executable HTML payloads in rendered HTML
    assert '<script>alert("xss")</script>' not in html_text
    assert "<script>bad()</script>" not in html_text
    assert "<img src=x onerror=alert(1)>" not in html_text
    assert "<svg onload=alert(3)>" not in html_text
    assert '" onclick="alert(2)"' not in html_text

    # 2. Only our 3 legitimate <script> tags exist (trailing-slash head, JSON data, app script)
    parser = _TagInventoryParser()
    parser.feed(html_text)
    assert len(parser.scripts) == 3

    # 3. Embedded JSON block contains no raw angle brackets or JS line separators and round-trips losslessly
    raw_json_blob = "".join(parser.data_script_text)
    assert "<" not in raw_json_blob
    assert ">" not in raw_json_blob
    assert "\u2028" not in raw_json_blob
    assert "\u2029" not in raw_json_blob

    parsed_back = json.loads(raw_json_blob)
    assert parsed_back["candidates"][0]["ticker"] == f"EVIL{xss_script}"
    assert parsed_back["candidates"][0]["reasons"][2] == uni_seps
    assert parsed_back["backtests"][0]["name"] == f"Strat {xss_img} | Key"

    # 4. Synced Markdown has no raw HTML tags and preserves valid Markdown table structure
    assert "<script>" not in md_text
    assert "<img " not in md_text
    assert "<svg " not in md_text

    # Check every Markdown table has consistent column counts across header, separator, and data rows
    table_blocks: list[list[str]] = []
    cur: list[str] = []
    for line in md_text.splitlines():
        if line.startswith("|") and line.endswith("|"):
            cur.append(line)
        else:
            if cur:
                table_blocks.append(cur)
                cur = []
    if cur:
        table_blocks.append(cur)

    assert len(table_blocks) >= 3
    for block in table_blocks:
        col_counts = [len(re.split(r"(?<!\\)\|", row.strip("|"))) for row in block]
        assert len(set(col_counts)) == 1, f"Broken Markdown table column counts {col_counts} in:\n{block}"


def test_empty_portfolio_empty_data_and_null_edge_cases(tmp_path: Path) -> None:
    # Case A: Candidates exist, portfolio is empty
    payload_empty_port = {
        "as_of": "2026-12-05",
        "tbill_pct": None,
        "candidates": [
            {
                "ticker": "SOLO",
                "sector": "IT",
                "price": None,
                "sleeves": [],
                "quality": "UNVERIFIED",
                "reasons": [],
                "timing": "",
                "stop": None,
                "targets": [],
                "base_yield_pct": None,
                "debt_to_equity": None,
                "range_n": None,
                "score": 0.0,
                "notes": [],
            }
        ],
        "portfolio": [],
        "backtests": {},
    }
    _write_research(tmp_path, payload_empty_port)
    res = render_investor(tmp_path)
    html_text = res.html_path.read_text(encoding="utf-8")
    md_text = res.markdown_path.read_text(encoding="utf-8")

    assert "No model portfolio allocations were generated" in html_text
    assert "No model portfolio allocations were generated" in md_text
    assert "No backtest summaries were included" in html_text
    assert "No backtest summaries were included" in md_text
    assert "NaN" not in html_text
    assert "Infinity" not in md_text

    # Case B: Completely empty research payload + weird portfolio edge cases (price=0, unknown ticker, stop > price)
    payload_weird = {
        "as_of": "2026-12-06",
        "tbill_pct": float("nan"),  # simulated non-finite if written manually via python? Wait: write valid JSON nulls + bools
        "candidates": [],
        "portfolio": [
            {"ticker": "ORPHAN_ZERO", "weight_pct": 25.0, "price": 0},
            {"ticker": "ORPHAN_NULL", "weight_pct": 15.0, "price": None},
        ],
        "backtests": {},
    }
    payload_weird["tbill_pct"] = None
    _write_research(tmp_path, payload_weird)
    res2 = render_investor(tmp_path)
    html_text2 = res2.html_path.read_text(encoding="utf-8")
    md_text2 = res2.markdown_path.read_text(encoding="utf-8")

    assert "ORPHAN_ZERO" in html_text2
    assert "ORPHAN_NULL" in html_text2
    assert "40.0%" in html_text2  # sum of weights 25 + 15
    assert "60.0% unallocated cash" in html_text2
    assert "ORPHAN_ZERO" in md_text2
    assert "ORPHAN_NULL" in md_text2


def test_optional_local_chart_assets_discovery_and_no_broken_imgs(tmp_path: Path) -> None:
    payload = {
        "as_of": "2026-12-10",
        "tbill_pct": 8.2,
        "candidates": [
            {
                "ticker": "GP",
                "sector": "Telecom",
                "price": 230.0,
                "sleeves": ["dividend"],
                "quality": "VERIFIED",
                "reasons": ["Strong FCF"],
                "timing": "Accumulate",
                "stop": 210.0,
                "targets": [265.0],
                "base_yield_pct": 7.5,
                "debt_to_equity": 0.4,
                "range_n": 20,
                "score": 82.0,
                "notes": ["Watch regulatory news"],
            },
            {
                "ticker": "UPGDCL",
                "sector": "Power",
                "price": 112.0,
                "sleeves": ["dividend"],
                "quality": "CAUTION",
                "reasons": ["Thin liquidity"],
                "timing": "Wait",
                "stop": 104.0,
                "targets": [126.0],
                "base_yield_pct": 5.4,
                "debt_to_equity": 0.1,
                "range_n": 12,
                "score": 65.0,
                "notes": [],
            },
        ],
        "portfolio": [{"ticker": "GP", "weight_pct": 100.0, "price": 230.0}],
        "backtests": {"Dividend": "Solid 5Y record."},
    }
    _write_research(tmp_path, payload)

    # First run with NO web/assets directory: zero asset <img> tags
    res_no_assets = render_investor(tmp_path)
    p1 = _TagInventoryParser()
    p1.feed(res_no_assets.html_path.read_text(encoding="utf-8"))
    asset_imgs_before = [img for img in p1.imgs if img.get("src")]
    assert asset_imgs_before == []

    # Now add local assets: one for UPGDCL (must NOT match GP!), one for GP, one general chart, one non-image
    assets_dir = tmp_path / "web" / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    png_stub = b"\x89PNG\r\n\x1a\n"
    (assets_dir / "ecosoft_TA_DRAWN_UPGDCL.png").write_bytes(png_stub)
    (assets_dir / "GP_daily chart.png").write_bytes(png_stub)
    (assets_dir / "chart1_backtest_tearsheet.png").write_bytes(png_stub)
    (assets_dir / "secret.txt").write_text("not an image", encoding="utf-8")

    res_with_assets = render_investor(tmp_path)
    html_text = res_with_assets.html_path.read_text(encoding="utf-8")
    md_text = res_with_assets.markdown_path.read_text(encoding="utf-8")

    p2 = _TagInventoryParser()
    p2.feed(html_text)
    embedded = json.loads("".join(p2.data_script_text))
    by_ticker = {c["ticker"]: c for c in embedded["candidates"]}

    # Token boundary matching: GP only gets GP's chart, NOT UPGDCL's chart
    assert [c["name"] for c in by_ticker["GP"]["charts"]] == ["GP_daily chart.png"]
    assert [c["url"] for c in by_ticker["GP"]["charts"]] == ["assets/GP_daily%20chart.png"]
    assert [c["name"] for c in by_ticker["UPGDCL"]["charts"]] == ["ecosoft_TA_DRAWN_UPGDCL.png"]

    # General overview chart rendered in Backtests & Markdown; non-image ignored
    assert "assets/chart1_backtest_tearsheet.png" in html_text
    assert "chart1_backtest_tearsheet.png" in md_text
    assert "secret.txt" not in html_text
    assert "secret.txt" not in md_text


def test_build_investor_html_cli_wrapper(tmp_path: Path) -> None:
    _write_research(tmp_path, _sample_payload())
    proc = subprocess.run(
        [sys.executable, str(WRAPPER_SCRIPT), "--workdir", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Wrapper failed: {proc.stderr}"
    assert (tmp_path / "web" / "index.html").is_file()
    assert (tmp_path / "reports" / "investor.md").is_file()
    assert "ALPHA" in (tmp_path / "web" / "index.html").read_text(encoding="utf-8")
    assert "ALPHA" in (tmp_path / "reports" / "investor.md").read_text(encoding="utf-8")


def test_invalid_inputs_and_non_finite_sanitization(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        render_investor(tmp_path)

    reports = tmp_path / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "research.json").write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    with pytest.raises(ValueError, match="JSON object"):
        render_investor(tmp_path)

    # Non-standard NaN / Infinity / bool values are coerced safely to null without breaking JSON
    raw_weird = """{
      "as_of": "2026-12-20",
      "tbill_pct": NaN,
      "candidates": [{
        "ticker": "SAFE_NUM",
        "sector": "Bank",
        "price": Infinity,
        "sleeves": ["dividend", "Dividend Income"],
        "quality": "VERIFIED",
        "reasons": [],
        "timing": "Watch",
        "stop": false,
        "targets": [100, NaN, true, 120.5],
        "base_yield_pct": true,
        "debt_to_equity": -Infinity,
        "range_n": true,
        "score": NaN,
        "notes": []
      }],
      "portfolio": [{"ticker": "SAFE_NUM", "weight_pct": true, "price": NaN}],
      "backtests": {}
    }"""
    (reports / "research.json").write_text(raw_weird, encoding="utf-8")
    res = render_investor(tmp_path)
    html_text = res.html_path.read_text(encoding="utf-8")

    parser = _TagInventoryParser()
    parser.feed(html_text)
    embedded = json.loads("".join(parser.data_script_text))
    assert embedded["tbill_pct"] is None
    cand = embedded["candidates"][0]
    assert cand["price"] is None
    assert cand["stop"] is None
    assert cand["targets"] == [100.0, 120.5]
    assert cand["base_yield_pct"] is None
    assert cand["debt_to_equity"] is None
    assert cand["range_n"] is None
    assert cand["score"] is None
    # Deduplicated canonical sleeve ("dividend" and "Dividend Income" -> single tab)
    assert len(embedded["sleeves"]) == 1
    assert embedded["sleeves"][0]["label"] == "Dividend Income"
    assert embedded["portfolio"][0]["weight_pct"] == 0.0
