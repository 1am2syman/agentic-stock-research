"""Read-only DSE technical reports from the latest sealed close."""

import argparse
import hashlib
import json
import math
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from ..inputs import read_object
from .engine import fingerprint, load
from .forward import read_chain
from .phase3 import inputs
from .phase10_prepare import restore
from .phase11 import STYLES, features
from .phase13_depth import targets
from .phase13_paper import FIRST, version
from .reproduce import reproduce, verify
from .watch_report import render


def engine_path(selected):
    if selected:
        return Path(selected).expanduser().resolve(strict=True)
    base = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share")
    roots = [
        p.parent.parent
        for p in (base / "agentic-stock-research/runs").glob(
            "*/engine/phase13/protocol.txt"
        )
    ]
    if len(roots) != 1:
        raise ValueError(
            "Select a private engine directory with --engine or DSE_ENGINE"
        )
    return roots[0]


def execution_stats(events):
    sales = [e["pnl"] for e in events if e["action"] == "sell"]
    gross = sum(value for value in sales if value > 0)
    loss = -sum(value for value in sales if value < 0)
    result = {
        "realized_pnl": sum(sales),
        "profit_factor": gross / loss if loss else None,
        "largest_win_share_pct": 100 * max(sales) / gross if gross else None,
    }
    for side in ("buy", "sell"):
        costs = [e["adverse_bps"] for e in events if e["action"] == side]
        result[side] = {
            "fills": len(costs),
            "mean_adverse_bps": sum(costs) / len(costs) if costs else None,
        }
    return result


def paper(root):
    closes = read_chain(root / "phase3/paper")
    chain = read_chain(root / "phase13/paper")
    if not chain or chain[0]["date"] != FIRST or len(chain) > len(closes):
        raise ValueError("Missing or unexpected paper history")
    protocol = version(root)
    missing, errors = [], []
    events = {0: [], 3: [], 5: []}
    for i, snap in enumerate(chain):
        day = snap["date"]
        positions = snap["positions"]
        if (
            day != closes[i]["date"]
            or snap["protocol"] != protocol
            or [s["arm"] for s in positions] != [0, 3, 5]
        ):
            raise ValueError(f"Account or protocol mismatch on {day}")
        q = root / "phase13/quotes" / f"{day}.json"
        digest = hashlib.sha256(q.read_bytes()).hexdigest() if q.exists() else None
        quotes = {}
        if i and digest:
            book = read_object(q)
            if (
                book["source"] != chain[i - 1]["checksum"]
                or book["day"] != day
                or sorted(r["ticker"] for r in book["quotes"]) != targets(chain[i - 1])
            ):
                raise ValueError(f"Incorrect depth provenance on {day}")
            quotes = {r["ticker"]: r for r in book["quotes"]}
            errors.extend([day, r["ticker"]] for r in book["quotes"] if "error" in r)
        elif i and targets(chain[i - 1]):
            missing.append(day)
        for s in positions:
            if s["source"] != closes[i]["checksum"] or s["quote_digest"] != digest:
                raise ValueError(f"Source revision on {day}")
            nav = (
                s["cash"]
                + sum(s["pending"].values())
                + sum(t["qty"] * t["mark"] * 0.996 for t in s["lots"].values())
            )
            if not math.isclose(s["nav"], nav, abs_tol=0.01) or s["cash"] < 0:
                raise ValueError(f"Balance mismatch on {day}")
            for event in s["events"]:
                detail = dict(event, day=day)
                if event["action"] in ("buy", "sell"):
                    quote = quotes.get(event["ticker"])
                    if not quote or quote.get("open", 0) <= 0:
                        raise ValueError(f"Unverifiable paper fill on {day}")
                    sign = 1 if event["action"] == "buy" else -1
                    detail["adverse_bps"] = (
                        sign * 10000 * (event["price"] / quote["open"] - 1)
                    )
                events[s["arm"]].append(detail)
    accounts = {}
    for j, s in enumerate(chain[-1]["positions"]):
        fills = events[s["arm"]]
        spreads = [e["spread"] for e in fills if "spread" in e]
        accounts[["X2", "P3", "P5"][j]] = {
            **s,
            "return_pct": 100 * (s["nav"] / 1e6 - 1),
            "max_drawdown_pct": max(
                100 * (1 - v["nav"] / v["peak"])
                for v in (r["positions"][j] for r in chain)
            ),
            "mean_fill_spread_bps": sum(spreads) / len(spreads) if spreads else None,
            "execution": execution_stats(fills),
            "recent_events": fills[-10:],
        }
    return {
        "through": chain[-1]["date"],
        "latest_close": closes[-1]["date"],
        "sessions": len(chain) - 1,
        "unprocessed": len(closes) - len(chain),
        "outcome_review_due": (
            chain[-1]["date"] >= "2027-12-28"
            and all(s["closed"] >= 100 for s in chain[-1]["positions"])
            and len(chain) == len(closes)
        ),
        "missing_target_days": missing,
        "quote_errors": errors,
        "accounts": accounts,
        "head": chain[-1]["checksum"],
    }


def market(root):
    snapshot = read_chain(root / "phase3/paper")[-1]
    day = snapshot["date"]
    sectors, _, _ = inputs(root)
    bars, idx = load(root / "phase3" / f"bars-{day}", sectors, day)
    if fingerprint(bars, idx, sectors, day) != snapshot["positions"][0]["data"]:
        raise ValueError("Daily history differs from sealed close")
    bars, idx = restore(bars, idx, root / "phase10/special", sectors, day)
    dates = idx.index[-121:]
    prices = {
        k: g.set_index("date")
        .reindex(dates)[["open", "low", "high", "close", "volume"]]
        .to_numpy()
        for k, g in bars[bars.date.isin(dates)].groupby("ticker")
    }
    return screen(prices, sectors, idx.close.loc[dates].reset_index(drop=True), day)


def regime(now, previous, market_return):
    if not math.isfinite(now) or not math.isfinite(market_return):
        return "unknown"
    if now < 0.25:
        return "thin"
    if market_return < -0.03 and now < 0.45:
        return "bear"
    if market_return > 0.03 and now >= 0.6:
        return "bull"
    if market_return < 0 and now > previous + 0.1:
        return "rebound"
    if market_return > 0 and now < 0.45:
        return "weakening"
    return "sideways" if abs(market_return) <= 0.02 else "selective"


def number(value):
    return round(float(value), 5) if math.isfinite(value) else None


def screen(prices, sectors, index, day):
    if len(index) < 60:
        raise ValueError("Need at least 60 index sessions")
    change = index.iloc[-1] / index.iloc[-21] - 1
    closes = pd.DataFrame({k: b[:, 3] for k, b in prices.items()})
    ret = closes.pct_change(20, fill_method=None)
    positive = ret.gt(0).where(ret.notna()).astype(float)
    breadth = positive.mean(axis=1)
    rows = {}
    for name, b in prices.items():
        f = features(b).iloc[-1].to_dict()
        peers = [k for k in prices if k != name and sectors[k] == sectors[name]]
        group = ret[peers].iloc[-1]
        share = positive[peers].mean(axis=1)
        f["rotation"] = (
            group.count() >= 3
            and group.mean() < change
            and share.iloc[-1] > share.iloc[-6]
            and f["ret"] > group.mean()
            and f["flow"] > 0
        )
        f["momentum"] = f["momentum"] and f["ret"] > change
        eligible = bool(
            f["ok"] and f["atr"] > 0 and b[-1, 4] > 0 and b[-1, 2] > b[-1, 1]
        )
        styles = [style for style in STYLES if eligible and f[style]]
        rows[name] = {
            "sector": sectors[name],
            "eligible": eligible,
            "styles": styles,
            "close": number(b[-1, 3]),
            "return20_pct": number(f["ret"] * 100),
            "excess_pp": number(100 * (f["ret"] - change)),
            **{
                field: number(f[field])
                for field in ("support", "resistance", "atr", "rv", "value", "ma", "q")
            },
            "low": number(b[-1, 1]),
            "high": number(b[-1, 2]),
            "history": [number(c) for c in b[-60:, 3]],
        }
    return {
        "through": day,
        "regime": regime(breadth.iloc[-1], breadth.iloc[-6], change),
        "positive_pct": number(100 * breadth.iloc[-1]),
        "valid": int(ret.iloc[-1].count()),
        "universe": len(sectors),
        "index20_pct": number(100 * change),
        "rows": rows,
        "missing": sorted(set(sectors) - set(rows)),
    }, closes


def plan(row, style, capital):
    floor, top, atr = row["support"], row["resistance"], row["atr"]
    if None in (floor, top, atr):
        return {"condition": "Incomplete lookback", "shares": 0}
    if style == "range":
        action, entry, stop, target = "Hold and reclaim", floor, floor - atr / 2, top
    elif style == "recovery":
        action, entry, stop, target = "Retest and reclaim", floor, row["low"] - 0.1, top
    elif style == "breakout":
        action, entry, stop, target = (
            "Retest and reclaim",
            top,
            top - atr / 2,
            top + 2 * atr,
        )
    elif style == "pullback":
        action, entry, stop, target = (
            "Retest and hold",
            row["ma"],
            min(row["ma"], row["low"]) - atr / 2,
            top,
        )
    elif style == "rotation":
        action, entry, stop, target = (
            "Close above",
            row["high"],
            row["low"] - 0.1,
            row["high"] + 2.5 * atr,
        )
    else:
        action, entry, stop, target = "Close above", top, top - atr, top + 2.5 * atr
    entry, stop, target = [round(v, 1) for v in (entry, stop, target)]
    risk = entry * 1.005004 - stop * 0.995004
    reward = target * 0.995004 - entry * 1.005004
    valid = 0 < stop < entry < target and reward > 0
    return {
        "condition": action,
        "trigger": entry,
        "stop": stop,
        "target": target,
        "reward_risk": number(reward / risk) if valid else None,
        "shares": int(
            min(
                capital * 0.10 / (entry * 1.005004),
                capital * 0.005 / risk,
                row["q"] * 0.05,
            )
        )
        if valid
        else 0,
    }


def review(holdings, rows, closes):
    cash = holdings["cash"]
    if type(cash) not in (int, float) or not math.isfinite(cash) or cash < 0:
        raise ValueError("Invalid available cash")
    lots = {}
    for item in holdings["positions"]:
        k = item["ticker"]
        qty = item["shares"]
        free = item["available"]
        cost = item["cost"]
        if k in lots or k not in rows or rows[k]["close"] is None:
            raise ValueError(f"Duplicate or missing quote for {k}")
        if (
            type(qty) is not int
            or type(free) is not int
            or not 0 <= free <= qty
            or qty < 1
            or type(cost) not in (int, float)
            or not math.isfinite(cost)
            or cost <= 0
        ):
            raise ValueError(f"Invalid position for {k}")
        row = rows[k]
        close = row["close"]
        broken = row["support"] is not None and close < row["support"]
        lots[k] = {
            **item,
            "value": qty * close,
            "locked": qty - free,
            "gain_pct": number(100 * (close / cost - 1)),
            "review": "check exit liquidity" if broken else "monitor support",
            "technical": row,
        }
    nav = cash + sum(t["value"] for t in lots.values())
    sectors = {}
    corr = closes[list(lots)].pct_change(fill_method=None).tail(60).corr(min_periods=40)
    for k, t in lots.items():
        t["weight_pct"] = 100 * t["value"] / nav
        sector = rows[k]["sector"]
        sectors[sector] = sectors.get(sector, 0) + t["weight_pct"]
        t["correlation"] = {j: number(corr.at[k, j]) for j in lots if j != k}
    return {
        "available_cash": cash,
        "marked_value": nav,
        "sector_pct": sectors,
        "holdings": lots,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", default=os.getenv("DSE_ENGINE"))
    sub = parser.add_subparsers(dest="action", required=True)
    daily = sub.add_parser("screen")
    daily.add_argument("--top", type=int, default=5)
    daily.add_argument("--html", type=Path)
    stock = sub.add_parser("stock")
    stock.add_argument("ticker", type=str.upper)
    for cmd in (daily, stock):
        cmd.add_argument("--capital", type=float, default=1e6)
    sub.add_parser("portfolio").add_argument("holdings", type=Path)
    sub.add_parser("paper")
    for action in ("replay", "verify"):
        replay = sub.add_parser(action)
        replay.add_argument("output", type=Path)
        replay.add_argument("--last-only", action="store_true")
    args = parser.parse_args()
    try:
        root = engine_path(args.engine)
        if args.action == "replay":
            reproduce(root, args.output, args.last_only)
            return
        if args.action == "verify":
            result = verify(root, args.output, args.last_only)
        elif args.action == "paper":
            result = paper(root)
        else:
            result, closes = market(root)
            rows = result.pop("rows")
            if args.action == "portfolio":
                result.update(review(read_object(args.holdings), rows, closes))
            else:
                if (
                    not math.isfinite(args.capital)
                    or args.capital <= 0
                    or getattr(args, "top", 1) < 1
                ):
                    raise ValueError("Capital and top must be positive")
                result["capital"] = args.capital
                result["assumption"] = (
                    "Conditional watches only. Confirm maturity, gap, depth and available cash before use."
                )
                if args.action == "stock":
                    row = rows[args.ticker]
                    result.update(
                        ticker=args.ticker,
                        technical=row,
                        plans={s: plan(row, s, args.capital) for s in row["styles"]},
                    )
                else:
                    groups = {}
                    for style in STYLES:
                        picks: list[dict] = [
                            dict(row, ticker=k, plan=plan(row, style, args.capital))
                            for k, row in rows.items()
                            if style in row["styles"]
                        ]
                        groups[style] = sorted(
                            picks, key=lambda x: (-float(x["value"]), x["ticker"])
                        )[: args.top]
                    result["watches"] = groups
                    if args.html:
                        render(result, args.html)
        result["checked_dhaka"] = datetime.now(ZoneInfo("Asia/Dhaka")).isoformat()
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, KeyError, ValueError, IndexError, TypeError) as exc:
        parser.error(f"Cannot complete {args.action} with selected inputs ({exc})")


if __name__ == "__main__":
    main()
