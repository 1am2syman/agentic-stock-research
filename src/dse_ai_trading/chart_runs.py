"""Per-ticker chart evidence, independent visual review and journal links."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from . import pattern_guide
from .adapters import ost_charts as ost
from .adapters.ost_ecosoft import OSTClient
from .core.chart_patterns import Bar, analyze_window
from .storage.memory import BST, MemoryStore, _atomic_write_json, normalize_ticker


def _now() -> str:
    return datetime.now(BST).isoformat()


def _save_png(directory: Path, name: str, image: bytes) -> dict:
    if not image.startswith(b"\x89PNG\r\n\x1a\n") or not image.endswith(b"IEND\xaeB`\x82"):
        raise ValueError("Invalid PNG")
    with (directory / name).open("xb") as f:
        f.write(image)
    return {"file": name, "sha256": hashlib.sha256(image).hexdigest()}


def _capture(page, ticker: str, directory: Path, key: str, entry: dict) -> None:
    raw, rows, meta = ost.capture_raw(page, ticker, key)
    entry.update(
        meta,
        captured_at=_now(),
        raw=_save_png(directory, key + "-raw.png", raw),
        first=rows[0].time,
        last=rows[-1].time,
        bars=len(rows),
    )
    _atomic_write_json(directory / (key + ".json"), rows)
    entry["candles_file"] = key + ".json"
    entry["candles_sha256"] = hashlib.sha256((directory / entry["candles_file"]).read_bytes()).hexdigest()
    entry["analysis"] = analyze_window(rows)
    entry["analysis"]["ta_lib"] = pattern_guide.scan(rows[:-1])
    entry["guide"] = key + "-guide.md"
    guide = pattern_guide.view_guide(key, rows[:-1], entry["analysis"])
    (directory / entry["guide"]).write_text(guide, encoding="utf8")
    marked = ost.annotate(page, ticker, key, rows, entry["analysis"])
    if marked == raw:
        raise ValueError("Missing chart markings")
    entry["annotated"] = _save_png(directory, key + "-annotated.png", marked)
    entry["status"] = "partial" if meta["partial"] else "complete"


def _summary(run: dict) -> dict:
    views = run["views"]
    trends = {k: v["analysis"]["trend"] for k, v in views.items() if v["status"] == "complete"}
    return {
        "run": run["run"],
        "started_at": run["started_at"],
        "manifest": f"charts/{run['run']}/manifest.json",
        "requested": len(views),
        "complete": len(trends),
        "gaps": {
            k: v.get("reason") or ("requested window not fully covered (listing history may be shorter)" if v["status"] == "partial" else "range mismatch")
            for k, v in views.items()
            if k not in trends
        },
        "trends": trends,
        "pattern_scan_gaps": {
            k: v.get("analysis", {}).get("ta_lib", {}).get("status", "unavailable")
            for k, v in views.items()
            if v.get("analysis", {}).get("ta_lib", {}).get("status") != "scanned"
        },
        "conflicting_trends": {"up", "down"}.issubset(trends.values()),
        "visual_review": "pending" if any("raw" in v for v in views.values()) else "unavailable",
    }


def capture(store: MemoryStore, ticker: str, views: list[str] | None = None) -> dict:
    sym = normalize_ticker(ticker)
    if views and set(views).difference(ost.VIEWS):
        raise ValueError("Unknown chart view")
    run_id = datetime.now(BST).strftime("%Y%m%dT%H%M%S%f") + "-" + uuid4().hex[:8]
    folder = store.ticker_dir(sym, create=True) / "charts" / run_id
    folder.mkdir(parents=True, mode=0o700)
    entries: dict[str, dict] = {k: {"status": "unavailable"} for k in ost.VIEWS if not views or k in views}
    run = {
        "ticker": sym,
        "run": run_id,
        "source": "EcoSoftBD OST /Analysis",
        "started_at": _now(),
        "review_schema": 2,
        "row_fields": ["widget_time", "open", "high", "low", "close", "volume"],
        "views": entries,
    }
    manifest = folder / "manifest.json"
    _atomic_write_json(manifest, run)
    client = OSTClient.from_env()
    startup = "OST credentials unavailable"
    if client:
        try:
            with ost.chart_page(client) as page:
                ost.select_chart(page, sym)
                previous = None
                for key, entry in entries.items():
                    res, _ = ost.VIEWS[key]
                    try:
                        if previous != res:
                            ost.set_interval(page, res)
                            previous = res
                        _capture(page, sym, folder, key, entry)
                    except (RuntimeError, ValueError, TypeError, LookupError) as exc:
                        # Browser errors can include session data. Only persist safe diagnostics.
                        stage = (
                            "annotation" if "analysis" in entry else "analysis" if "raw" in entry else "capture"
                        )
                        entry["reason"] = f"{stage} failed ({type(exc).__name__})"
                        previous = None
                    _atomic_write_json(manifest, run)
        except ImportError:
            startup = "Install the charts extra and Chromium"
        except (RuntimeError, OSError, ValueError) as exc:
            startup = f"OST chart session failed ({type(exc).__name__})"
    for entry in entries.values():
        if entry["status"] == "unavailable":
            entry.setdefault("reason", startup)
    summary = _summary(run)
    run.update(finished_at=_now(), summary=summary)
    _atomic_write_json(manifest, run)
    template = {
        "ticker": sym,
        "run": run_id,
        "conclusion": "",
        "conflicts": "",
        "invalidation": "",
        "views": {
            key: {"visual": "", "verification": "", "assessment": "", "findings": []}
            for key, v in entries.items()
            if "raw" in v
        },
    }
    _atomic_write_json(folder / "review-template.json", template)
    store.append_journal(sym, "chart_capture", summary)
    return summary


def _required(data: dict, key: str) -> str:
    if not isinstance(data, dict) or not isinstance(data.get(key), str) or not data[key].strip():
        raise ValueError(f"Missing review field {key}")
    return data[key].strip()


def review(store: MemoryStore, ticker: str, data: dict) -> dict:
    sym = normalize_ticker(ticker)
    run_id = _required(data, "run")
    if not re.fullmatch(r"[0-9]{8}T[0-9]{12}-[a-f0-9]{8}", run_id) or data.get("ticker") != sym:
        raise ValueError("Review ticker or run mismatch")
    folder = store.ticker_dir(sym) / "charts" / run_id
    try:
        run = json.loads((folder / "manifest.json").read_text())
    except (OSError, ValueError) as exc:
        raise ValueError("Chart manifest missing or unreadable") from exc
    if run["ticker"] != sym or run["run"] != run_id or "finished_at" not in run:
        raise ValueError("Mismatched or incomplete chart run")
    expected = {k for k, v in run["views"].items() if "raw" in v}
    if not expected or not isinstance(data.get("views"), dict) or set(data["views"]) != expected:
        raise ValueError("Review must cover every captured raw view")
    notes = {}
    for key in sorted(expected):
        view = run["views"][key]
        if key not in ost.VIEWS:
            raise ValueError("Unrecognized chart view")
        if "candles_file" in view and (
            view["candles_file"] != key + ".json"
            or hashlib.sha256((folder / (key + ".json")).read_bytes()).hexdigest() != view["candles_sha256"]
        ):
            raise ValueError("Chart candle evidence mismatch")
        for kind in ("raw", "annotated"):
            if kind in view:
                name = f"{key}-{kind}.png"
                shot = view[kind]
                if (
                    shot["file"] != name
                    or hashlib.sha256((folder / name).read_bytes()).hexdigest() != shot["sha256"]
                ):
                    raise ValueError("Chart evidence mismatch")
        item = data["views"][key]
        notes[key] = {f: _required(item, f) for f in ("visual", "verification")}
        if run.get("review_schema", 1) >= 2:
            rows = []
            if "candles_file" in view:
                try:
                    rows = [Bar(*row) for row in json.loads((folder / view["candles_file"]).read_text())]
                except (ValueError, TypeError) as exc:
                    raise ValueError("Invalid chart candle evidence") from exc
            notes[key].update(pattern_guide.validate_findings(item, view, rows))
    summary = {
        **run["summary"],
        "visual_review": "reviewed",
        "pattern_findings": {
            k: [f"{f['id']} {f['state']}" for f in n["findings"]] for k, n in notes.items() if n.get("findings")
        },
        "unresolved_views": [k for k, n in notes.items() if n.get("assessment") == "unresolved"],
        "reviewed_at": _now(),
        "review": f"charts/{run_id}/review.json",
        **{f: _required(data, f) for f in ("conclusion", "conflicts", "invalidation")},
    }
    with store._file_lock(folder / ".review.lock"):
        path = folder / "review.json"
        if path.exists():
            raise ValueError("Chart run already reviewed")
        _atomic_write_json(path, {"ticker": sym, "summary": summary, "views": notes})
    store.append_journal(sym, "chart_review", summary)
    return summary


def inventory(store: MemoryStore, ticker: str) -> dict:
    root = store.ticker_dir(ticker) / "charts"
    result: dict[str, dict] = {}
    for path in sorted(root.glob("*/manifest.json"), reverse=True):
        for name, file in [("latest_capture", path), ("latest_review", path.with_name("review.json"))]:
            if name in result or not file.is_file():
                continue
            try:
                record = json.loads(file.read_text())
                if (
                    record["ticker"] == normalize_ticker(ticker)
                    and record["summary"]["run"] == path.parent.name
                ):
                    result[name] = record["summary"]
            except (OSError, ValueError, TypeError, KeyError):
                continue
        if len(result) == 2:
            break
    if result.get("latest_review") and result["latest_review"]["run"] == result.get("latest_capture", {}).get(
        "run"
    ):
        result["latest_capture"]["visual_review"] = "reviewed"
    return result
