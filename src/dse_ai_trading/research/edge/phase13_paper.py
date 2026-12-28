"""Paired X2 paper experiment. Decisions use sealed closes and recorded depth only."""

import hashlib
import json
import sys
from math import floor
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from ..inputs import read_object
from .engine import fingerprint, load, seal
from .forward import read_chain, record
from .phase3 import inputs, model_id, native, panel
from .phase6_features import RISK, describe, forecast
from .phase7 import budget, correlation_filter
from .phase8 import RULES, indicators
from .phase10_prepare import restore
from .phase12 import Protection, prior_bar
from .phase13_depth import price_for

FIRST = "2026-12-28"


def version(root):
    h = hashlib.sha256((root / "phase13/protocol.txt").read_bytes())
    for module in (
        "phase13_paper",
        "phase13_depth",
        "phase6_features",
        "phase7",
        "phase8",
        "phase12",
        "phase10_prepare",
        "phase10_execution",
        "phase5_run",
        "forward",
    ):
        h.update(Path(__file__).with_name(module + ".py").read_bytes())
    h.update(model_id().encode())
    h.update((root / "phase10/verified/risk_inputs.csv").read_bytes())
    for f in sorted((root / "phase10/special").glob("*.csv")):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def initial(arm):
    return {
        "arm": arm,
        "cash": 1e6,
        "nav": 1e6,
        "peak": 1e6,
        "pending": {},
        "lots": {},
        "bid": None,
        "closed": 0,
        "missed": 0,
        "deferred": 0,
    }


def ranked(root, bars, index, sectors, day):
    f = panel(bars, index, sectors)
    cur = f[f.date.eq(pd.Timestamp(day)) & f.eligible & f.cr & f.value.ge(7e6)][
        ["ticker", "close", "atr", "support", "value"]
    ].reset_index(drop=True)
    if cur.empty:
        return []
    cur["signal"] = day
    feat = describe(bars, index, sectors, cur)
    history = pd.read_csv(root / "phase10/verified/risk_inputs.csv")
    train = history[
        (history.maturity < day[:4]) & ~history.missing_low.eq(True)
    ].dropna(subset=RISK)
    if feat[RISK].isna().any().any() or len(train) < 60:
        raise ValueError("Incomplete risk inputs")
    _, risk = forecast(train, feat, 5)
    cur["probability"] = risk
    cur["rank"] = (
        feat.obv_balance.rank(pct=True) + (-cur.probability).rank(pct=True)
    ) / 2
    return cur.sort_values(
        ["rank", "value", "ticker"], ascending=[False, False, True]
    ).to_dict("records")


def trade_price(quote, day, bar, qty, buying):
    op, lo, hi, _, volume = bar
    if not (op > 0 and hi > lo and 0 < qty <= 0.05 * volume):
        return None
    pair = price_for(quote, day, "buy" if buying else "sell", qty)
    if not pair or abs(quote["open"] - op) > 0.01:
        return None
    price, spread = pair
    return (max(price, op * 1.001) if buying else min(price, op * 0.999)), spread


def step(state, i, day, market, levels, features, allowed, rows, quotes):
    state["cash"] += state["pending"].pop(str(i), 0.0)
    lots = state["lots"]
    bid = state["bid"]
    state["bid"] = None
    events = []
    if bid:
        k = bid["ticker"]
        q = quotes.get(k)
        bar = prior_bar(market.prices[k], i)
        ask = (
            min((a["price"] for a in q["asks"]), default=0.0)
            if q and q.get("asks")
            else 0.0
        )
        qty = (
            floor(bid["budget"] / (max(ask, bar[0] * 1.001) * 1.004)) if ask > 0 else 0
        )
        pair = trade_price(q, day, bar, qty, True)
        if (
            pair
            and abs(pair[0] / bid["close"] - 1) <= 0.03000001
            and abs(bar[0] / bid["close"] - 1) <= 0.03000001
        ):
            price, spread = pair
            qty = min(qty, floor(bid["budget"] / (price * 1.004)))
            if qty > 0:
                paid = qty * price * 1.004
                state["cash"] -= paid
                lots[k] = {
                    "ticker": k,
                    "price": price,
                    "qty": qty,
                    "paid": paid,
                    "entry": day,
                    "at": i,
                    "mature_at": i + 2,
                    "mark": price,
                    "peak": price,
                    "order": "",
                    "extended": False,
                    "atr": bid["atr"],
                    "support": bid["support"],
                    "weak": 0,
                    "volume": 0.0,
                    "pv": 0.0,
                }
                events.append(
                    {
                        "action": "buy",
                        "ticker": k,
                        "qty": qty,
                        "price": price,
                        "spread": spread,
                        "paid": paid,
                    }
                )
        if k not in lots:
            state["missed"] += 1
            events.append(
                {
                    "action": "skip",
                    "ticker": k,
                    "reason": "missing quote"
                    if not q
                    else "depth, price or liquidity gate",
                }
            )
    arm = state["arm"]
    rule = Protection("floor", arm, 1.2) if arm else Protection("off", 0, 0)
    for k, t in list(lots.items()):
        bars = market.prices[k]
        if t["order"] and i >= t["mature_at"]:
            pair = trade_price(quotes.get(k), day, prior_bar(bars, i), t["qty"], False)
            if pair:
                price, spread = pair
                net = price * t["qty"] * 0.996
                due = str(i + 2)
                state["pending"][due] = state["pending"].get(due, 0.0) + net
                events.append(
                    {
                        "action": "sell",
                        "ticker": k,
                        "price": price,
                        "qty": t["qty"],
                        "spread": spread,
                        "credit": net,
                        "pnl": net - t["paid"],
                        "reason": t["order"],
                    }
                )
                state["closed"] += 1
                del lots[k]
                continue
            state["deferred"] += 1
            events.append(
                {
                    "action": "defer",
                    "ticker": k,
                    "reason": "missing or insufficient eligible bid",
                }
            )
        rule.apply(t, "X2", i, bars, levels, features[k])
    state["nav"] = (
        state["cash"]
        + sum(state["pending"].values())
        + sum(t["mark"] * t["qty"] * 0.996 for t in lots.values())
    )
    state["peak"] = max(state["peak"], state["nav"])
    if state["cash"] < -0.00001 or len(lots) > 5:
        raise ValueError("Paper ledger mismatch")
    if len(lots) < 5 and state["cash"] > 0:
        for row in rows:
            k = row["ticker"]
            if k not in lots and all(allowed(i, k, j) for j in lots):
                state["bid"] = {
                    **row,
                    "budget": budget(RULES[2], state, SimpleNamespace(**row)),
                }
                break
    state["events"] = events
    return state


def update(root):
    src = root / "phase3"
    dest = root / "phase13"
    journal = dest / "paper"
    chain = read_chain(src / "paper")
    past = read_chain(journal) if journal.exists() else []
    plan = read_object(src / "results/plan.json")
    protocol = version(root)
    if (
        not chain
        or chain[0]["date"] != FIRST
        or len(past) > len(chain)
        or seal(plan) != plan["checksum"]
        or model_id() != plan["model"]
    ):
        raise ValueError("Invalid close journal")
    for s, prev in zip(chain[: len(past)], past, strict=True):
        previous_file = dest / "quotes" / (prev["date"] + ".json")
        digest = (
            hashlib.sha256(previous_file.read_bytes()).hexdigest()
            if previous_file.exists()
            else None
        )
        if (
            prev["positions"][0]["quote_digest"] != digest
            or prev["protocol"] != protocol
            or s["checksum"] != prev["positions"][0]["source"]
        ):
            raise ValueError("Paper inputs changed")
    mapping, _, _ = inputs(root)
    for n in range(len(past), len(chain)):
        source = chain[n]
        day = source["date"]
        bars, index = load(src / ("bars-" + day), mapping, day)
        if (
            source["protocol"] != plan["checksum"]
            or fingerprint(bars, index, mapping, day) != source["positions"][0]["data"]
        ):
            raise ValueError("Source mismatch")
        bars, index = restore(bars, index, dest / "../phase10/special", mapping, day)
        days = pd.DatetimeIndex(index.index)
        i = len(days) - 1
        if days[days >= pd.Timestamp(FIRST)].strftime("%Y-%m-%d").tolist() != [
            r["date"] for r in chain[: n + 1]
        ]:
            raise ValueError("Session gap")
        rows = ranked(root, bars, index, mapping, day)
        states = past[-1]["positions"] if past else [initial(a) for a in (0, 3, 5)]
        qfile = dest / "quotes" / (day + ".json")
        quotes = {}
        if n and qfile.exists():
            saved = read_object(qfile)
            if saved["day"] != day or saved["source"] != past[-1]["checksum"]:
                raise ValueError("Wrong quote source")
            quotes = {q["ticker"]: q for q in saved["quotes"]}
        prices = {
            k: g.set_index("date")
            .reindex(days)[["open", "low", "high", "close", "volume"]]
            .to_numpy()
            for k, g in bars.groupby("ticker")
        }
        m = SimpleNamespace(prices=prices)
        levels = index.close.reset_index(drop=True)
        ind = indicators(m, levels)
        allowed = correlation_filter(m)
        for state in states:
            step(state, i, day, m, levels.to_numpy(), ind, allowed, rows, quotes)
            state.update(
                source=source["checksum"],
                observed=sorted(quotes),
                quote_digest=hashlib.sha256(qfile.read_bytes()).hexdigest()
                if qfile.exists()
                else None,
            )
        record(
            journal,
            day,
            protocol,
            rows,
            native(json.dumps(states, allow_nan=False, default=lambda x: x.item())),
        )
        past = read_chain(journal)
    return past[-1]["date"]


if __name__ == "__main__":
    print(update(Path(sys.argv[1])))
