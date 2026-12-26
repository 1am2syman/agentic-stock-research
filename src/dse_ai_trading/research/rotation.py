"""Exploratory sector catch-up screen using completed Thursday-ending DSE weeks."""

from collections import defaultdict
from datetime import date, timedelta
from statistics import median
from pathlib import Path

import pandas as pd

from ..contracts import OHLCVBar
from ..core.peers import classify_sub_sector


def weekly(bars: list[OHLCVBar], cutoff: date) -> list[list[OHLCVBar]]:
    groups = defaultdict(list)
    for bar in bars:
        day = date.fromisoformat(bar.date)
        end = day + timedelta(days=(3 - day.weekday()) % 7)
        if end <= cutoff:
            groups[end].append(bar)
    return [groups[key] for key in sorted(groups)]


def rotation(workdir: Path, day: date, corpus, quotes, meta, quant) -> None:
    groups = defaultdict(list)
    for ticker, bars in corpus.items():
        if ticker not in quotes or ticker not in quant or len(bars) < 250:
            continue
        sector = classify_sub_sector(quotes[ticker], meta.get(ticker, {}).get("segment"))
        weeks = weekly(bars, day)
        if len(weeks) < 27:
            continue
        close = weeks[-1][-1].close
        gain = 100 * (close / weeks[-5][-1].close - 1)
        groups[sector].append((ticker, weeks, close, gain))
    rows = []
    for sector, group in groups.items():
        if len(group) < 5:
            continue
        peer = median(item[3] for item in group)
        if peer <= 0:
            continue
        for ticker, weeks, close, gain in group:
            if gain >= peer or close <= weeks[-2][-1].close or quant[ticker]["tcr20"] < 0.2:
                continue
            past = weeks[-27:-1]
            highs = [max(b.high for b in week) for week in past]
            zones = [
                p for p in highs if p > close and sum(abs(other / p - 1) <= 0.02 for other in highs) >= 2
            ]
            if not zones:
                continue
            supply = min(zones) * 0.98
            support = min(b.low for week in weeks[-4:] for b in week)
            if supply - close <= close - support or support <= 0 or close <= support:
                continue
            rows.append(
                dict(
                    ticker=ticker,
                    sub_sector=sector,
                    gain_pct=gain,
                    peer_pct=peer,
                    supply=supply,
                    support=support,
                    score_s7=min(100, 5 * (peer - gain)),
                )
            )
    output = pd.DataFrame(
        rows, columns=["ticker", "sub_sector", "gain_pct", "peer_pct", "supply", "support", "score_s7"]
    )
    output.sort_values("score_s7", ascending=False).to_csv(
        workdir / "reports/sleeve7_rotation.csv", index=False
    )
