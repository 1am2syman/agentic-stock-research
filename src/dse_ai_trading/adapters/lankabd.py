"""LankaBangla Financial Portal (lankabd.com) reference URLs and sanctioned browser-extraction guide.

Note on compliance & reliability:
- LankaBD serves real-time DSE price/depth, 6-year financial statements, Block Market tables,
  and direct official Quarterly/Annual Report PDF uploads (`Uploads/Reports/*.pdf`) inside
  its web portal (`https://www.lankabd.com/Company/Search?searchText=<TICKER>`).
- Its internal `/api/` JSON endpoints require an active browser session cookie; never attempt
  to bypass anti-bot controls with forged headers. Use a real browser (`agent-browser`) when
  harvesting quarterly PDFs or real-time depth, and persist parsed facts into `forensic_ledger.json`
  so the same PDF never needs to be downloaded twice in the same quarter.
"""

from __future__ import annotations

from urllib.parse import quote


def lankabd_urls(ticker: str) -> dict[str, str]:
    """Return canonical LankaBD portal URLs for a DSE ticker."""
    sym = ticker.strip().upper()
    q = quote(sym)
    return {
        "company_search": f"https://www.lankabd.com/Company/Search?searchText={q}",
        "market_depth": f"https://www.lankabd.com/Home/MarketDepth?mktDepthSymbol={q}",
        "block_market": "https://www.lankabd.com/Home/BlockMarket",
        "announcements": "https://www.lankabd.com/Home/marketannouncements?catName=Last_7_Days",
    }
