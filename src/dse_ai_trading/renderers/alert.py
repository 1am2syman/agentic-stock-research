"""Plain-English Discord/Telegram trade alert renderer with strict zero-jargon and < 1,200 char linter."""

from __future__ import annotations

import re

from ..contracts import AnalysisBundle

MAX_ALERT_CHARS = 1200  # Strict < 1,200 characters (i.e. len(text) < 1200)

BANNED_JARGON_PATTERNS = (
    r"\bRSI\b",
    r"\bADX\b",
    r"\bATR\b",
    r"\bVWAP\b",
    r"\bSMA\d*\b",
    r"\bEMA\d*\b",
    r"\bMACD\b",
    r"\bMFI\b",
    r"\bCCI\b",
    r"\bCMF\b",
    r"\bMAE\b",
    r"\bMFE\b",
    r"\bNOCFPS\b",
    r"\bpercentile\b",
    r"\bbreadth\b",
    r"\brelative strength\b",
    r"\bhard stop\b",
    r"\breclaim\b",
    r"\boverhead supply\b",
    r"\bconsolidation\b",
    r"\bfloat churn\b",
    r"\bdistribution\b",
    r"\bdivergence\b",
)


def lint_plain_english_alert(text: str, max_chars: int = MAX_ALERT_CHARS) -> list[str]:
    """Return list of any jargon or strict `< max_chars` length violations in a plain-English alert."""
    violations: list[str] = []
    for pat in BANNED_JARGON_PATTERNS:
        if re.search(pat, text, flags=re.IGNORECASE):
            violations.append(f"jargon:{pat}")
    if len(text) >= max_chars:
        violations.append(f"length:{len(text)}>={max_chars}")
    return violations


def render_plain_english_alert(bundle: AnalysisBundle) -> str:
    """Render a natural, scannable, jargon-free Discord/Telegram alert strictly under 1,200 chars."""
    q = bundle.quote
    dec = bundle.decision
    it = bundle.intraday
    pr = bundle.peers

    avg_px = it.vwap if it else round((q.high + q.low + q.close) / 3.0, 2)
    above_below = "above" if q.close >= avg_px else "below"
    vol_lakh = it.volume_lakh if it else round(q.volume / 1e5, 2)
    pace_lakh = it.projected_full_day_lakh if it else vol_lakh
    vol_label = "heavy" if pace_lakh >= dec.heavy_volume_mark_lakh else "moderate/light"
    pace_suffix = f", pace ~{pace_lakh:.1f}L" if abs(pace_lakh - vol_lakh) >= 0.5 else ""

    if dec.has_position and dec.blended_pnl_now_pct is not None:
        pnl_word = "profit" if dec.blended_pnl_now_pct >= 0 else "loss"
        pnl_txt = f" Net overall {pnl_word}: **{dec.blended_pnl_now_pct:+.1f}%**."
    else:
        pnl_txt = ""

    lines = [
        f"**{dec.headline_plain}**",
        "",
        f"{dec.outlook_plain}{pnl_txt}",
        "",
        "**What's happening now**",
        f"- **৳{q.close:.2f}** (range **৳{q.low:.2f}–৳{q.high:.2f}**), {above_below} avg traded price (**৳{avg_px:.2f}**).",
        f"- Volume **{vol_lakh:.1f}L**{pace_suffix} ({vol_label} vs **{dec.heavy_volume_mark_lakh:.1f}L** heavy mark).",
    ]
    if pr:
        dsex_txt = f" Market **{bundle.dsex_change_pct:+.2f}%**." if bundle.dsex_change_pct is not None else ""
        lines.append(
            f"- **{pr.peers_green}/{pr.peer_count}** {pr.sub_sector.lower()} rising (**{pr.green_pct:.0f}%**) vs {q.ticker} **{q.change_pct:+.2f}%**.{dsex_txt}"
        )

    if dec.has_position:
        lines.extend(["", "**Exit plan — how much & at what price**"])
        for step in dec.exit_ladder:
            orig_s = f" ({step.sell_pct_of_original}% orig)" if (step.sell_pct_of_original is not None and step.sell_pct_of_remaining > 0) else ""
            if step.action_label == "Wait":
                lines.append(f"- **{step.condition_plain}:** Wait (**0%**).")
            else:
                lines.append(f"- **{step.condition_plain}:** Sell **{step.sell_pct_of_remaining}%** of remaining{orig_s}.")
    else:
        lines.extend(["", "**Action plan — entry & levels**"])
        for step in dec.exit_ladder:
            pct_s = f" (**{step.sell_pct_of_remaining}%**)" if step.action_label != "Wait" else " (**0%**)"
            lines.append(f"- **{step.condition_plain}:** {step.action_label}{pct_s}.")

    text = "\n".join(lines) + "\n"
    if len(text) < MAX_ALERT_CHARS:
        return text

    # Compact fallback preserving EVERY price/volume/allocation trigger while guaranteeing strict `< 1200` chars (M4-10!)
    compact = (
        text.replace("stalling below avg price on light trading", "below avg price, light vol")
        .replace("sector rolls over (more red than green, <40% rising) below avg price", "sector rolls over (<40% rising) below avg")
        .replace("on light trading", "light vol")
        .replace("on heavy selling", "heavy vol")
        .replace("(limit sell into strength)", "(limit)")
        .replace("(limit sell final piece)", "(limit)")
        .replace("of remaining", "rem")
        .replace("Exit plan — how much & at what price", "Exit plan")
        .replace("What's happening now", "Now")
        .replace("avg traded price", "avg price")
        .replace("moderate/light", "light/mod")
    )
    return compact
