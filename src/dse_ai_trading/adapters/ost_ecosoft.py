"""Strictly read-only EcoSoftBD OST (ost.ecosoftbd.com) DSE Workstation (`DWS`) adapter.

Security & read-only invariants:
- Credentials are read ONLY from environment variables (`OST_ECOSOFT_USER`, `OST_ECOSOFT_PASS`)
  or an out-of-repo local env file (`OST_ECOSOFT_ENV_FILE` or `~/.config/dse-ai-trading/.env`).
- Every HTTP request is validated against an explicit read-only endpoint allowlist; order placement,
  order modification/cancellation, and portfolio sell/mutation endpoints raise `PermissionError`.
- Credentials, cookies, and session tokens are never printed, logged, or persisted to disk.
"""

from __future__ import annotations

import http.cookiejar
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..contracts import Diagnostic, DiagnosticSeverity, OHLCVBar, SnapshotQuote, SourceInfo
from ..storage.memory import VALID_TICKER_RE, normalize_ticker

BST = timezone(timedelta(hours=6))
OST_BASE_URL = "https://ost.ecosoftbd.com"
# Special Saturday sessions present in the OST DSEX history and corroborated
# by holiday trading announcements. Keep rejecting other off-calendar dates.
DSE_SPECIAL_SESSIONS = frozenset({
    "2016-07-16", "2016-09-24", "2025-05-17", "2025-05-24", "2026-05-23", "2026-10-17",
})
DEFAULT_ENV_FILE = Path.home() / ".config/dse-ai-trading/.env"

# Explicit read-only allowlist (path portion without query string).
# Note: `/core/api/v1/Order/MarketDepth` is a read-only L2 quote endpoint; ALL other `/Order/*` routes are forbidden.
_EXACT_ALLOWED_PATHS = frozenset(
    {
        "/Login",
        "/core/api/v1/Auth/Login",
        "/core/api/v1/Analysis/MarketStatus",
        "/core/api/v1/Analysis/IndexData",
        "/core/api/v1/Analysis/StockData",
        "/core/api/v1/Analysis/NewsData",
        "/core/api/v1/Order/MarketDepth",
        "/core/api/v1/Ta/history",
        "/core/api/v1/Portfolio/AjaxBoAccounts",
        "/core/api/v1/Portfolio/AjaxSelect",
    }
)
# Single encoded ticker segment only: no path traversal (`..`), no encoded slashes/dots (`%2F`, `%2e`), no newline.
_COMPANY_DATA_PATH_RE = re.compile(
    r"/core/api/v1/Analysis/CompanyData/[A-Za-z0-9](?:[A-Za-z0-9_-]|%26|%28|%29|\.(?!\.))*"
)
# A real DSE market has ~380 symbols; fewer rows means an empty/truncated/paged reply, not a snapshot.
MIN_SNAPSHOT_QUOTES = 100
_MS_DATE_RE = re.compile(r"/Date\((-?\d+)\)/")


_POST_ALLOWED_PATHS = frozenset(
    {
        "/Login",
        "/core/api/v1/Analysis/StockData",
        "/core/api/v1/Analysis/NewsData",
        "/core/api/v1/Portfolio/AjaxSelect",
    }
)
_REDIRECT_ALLOWED_PAGES = frozenset({"/", "/Login", "/Analysis"})


class _ReadOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow only same-origin redirects that never land on an order/mutation route (e.g. post-login `/`)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        old = urllib.parse.urlsplit(req.full_url)
        new = urllib.parse.urlsplit(urllib.parse.urljoin(req.full_url, newurl))
        if (new.scheme, new.netloc) != (old.scheme, old.netloc):
            raise PermissionError(f"Blocked cross-origin OST redirect to {new.scheme}://{new.netloc}")
        if new.path not in _REDIRECT_ALLOWED_PAGES:
            try:
                _assert_read_only_endpoint(new.path + (f"?{new.query}" if new.query else ""), "GET")
            except PermissionError as exc:
                raise PermissionError(f"Blocked OST redirect to non-allowlisted route {new.path!r}") from exc
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _assert_read_only_endpoint(path: str, method: str | None = None) -> None:
    """Fail fast if any caller tries to access a non-allowlisted or mutating OST endpoint (and, if given, wrong HTTP method)."""
    if method is not None:
        m = method.upper()
        if m not in ("GET", "POST"):
            raise PermissionError(f"Blocked HTTP method {method!r} for OST adapter (GET/POST only).")
        if m == "POST" and urllib.parse.urlsplit(path).path not in _POST_ALLOWED_PATHS:
            raise PermissionError(f"Blocked POST to {path!r}: not in the read-only POST allowlist.")
    if any(ord(ch) < 0x21 or ord(ch) == 0x7F for ch in path) or "\\" in path:
        raise PermissionError(f"OST adapter path contains control/whitespace/backslash characters: {path!r}")
    parsed = urllib.parse.urlsplit(path)
    if parsed.scheme or parsed.netloc:
        raise PermissionError(f"OST adapter accepts relative paths only; got {path!r}")
    clean_path = parsed.path
    if clean_path in _EXACT_ALLOWED_PATHS:
        return
    if len(clean_path) <= 80 and _COMPANY_DATA_PATH_RE.fullmatch(clean_path):
        return
    raise PermissionError(
        f"Blocked non-allowlisted OST endpoint {clean_path!r}. "
        "This adapter is strictly read-only and forbids order/trade/mutation endpoints."
    )


def mask_bo_id(bo_id: str) -> str:
    """Mask a BO account ID for logs/journals (account identifiers are not credentials, but needn't be stored in full)."""
    s = str(bo_id).strip()
    return f"****{s[-4:]}" if len(s) > 4 else "****"


def _parse_market_status(raw: Any) -> bool | None:
    """Strictly parse a MarketStatus reply; anything not an explicit boolean is `None` (unknown), never `False`."""
    if isinstance(raw, dict):
        if raw.get("Success") is False:
            return None
        raw = raw.get("Data") if "Data" in raw else raw.get("IsOpen")
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        txt = raw.strip().lower()
        if txt == "true":
            return True
        if txt == "false":
            return False
    return None


def _f(v: Any) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        val = float(v)
        return val if math.isfinite(val) else None
    except Exception:
        return None


def _parse_ms_date(raw: Any) -> str | None:
    """Parse EcoSoft ASP.NET `/Date(1797465600000)/` or ISO timestamps into `YYYY-MM-DD`."""
    if not raw:
        return None
    s = str(raw).strip()
    m = _MS_DATE_RE.search(s)
    if m:
        try:
            sec = int(m.group(1)) / 1000.0
            # EcoSoft encodes DSE trading dates as UTC midnight of the Dhaka trading date.
            return datetime.fromtimestamp(sec, tz=timezone.utc).strftime("%Y-%m-%d")
        except Exception:
            return None
    if len(s) >= 10 and re.match(r"^\d{4}-\d{2}-\d{2}", s):
        return s[:10]
    return None


@dataclass(frozen=True)
class OSTCredentials:
    username: str
    password: str

    def __repr__(self) -> str:
        return f"OSTCredentials(username={self.username!r}, password='***')"


@dataclass(frozen=True)
class OSTSnapshot:
    quotes: list[SnapshotQuote]
    indices: dict[str, dict[str, Any]]
    ticker_meta: dict[str, dict[str, Any]]
    market_open: bool | None
    source: SourceInfo


@dataclass(frozen=True)
class OSTDepth:
    ticker: str
    as_of: str
    source_feed: str
    is_block: bool
    open: float
    high: float
    low: float
    ltp: float
    close: float
    ycp: float
    change: float
    change_pct: float
    volume: float
    trade_count: int
    value_mn: float
    turnover_bdt: float
    vwap: float | None
    avg_trade_value_bdt: float | None
    buy_levels: tuple[dict[str, float], ...]
    sell_levels: tuple[dict[str, float], ...]


@dataclass(frozen=True)
class OSTNewsItem:
    id: int | None
    symbol: str
    post_date: str | None
    text: str
    closing_price: float | None = None
    change_pct: float | None = None


@dataclass(frozen=True)
class OSTHolding:
    bo_account_id: str
    ticker: str
    market_category: str | None
    business_segment: str | None
    quantity: int
    matured_shares: int
    saleable_shares: int
    avg_buy_rate: float
    ltp: float
    total_cost: float | None
    portion_pct: float | None
    profit_bdt: float | None
    profit_pct: float | None


def _parse_env_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k:
                out[k] = v
    except OSError:
        return {}
    return out


_WARNED_LOOSE_ENV_FILES: set[str] = set()


def _warn_if_env_file_loose(path: Path) -> None:
    """Warn once per process (stderr, never the secret) when the credentials file is group/world accessible."""
    try:
        mode = path.stat().st_mode & 0o777
    except OSError:
        return
    key = str(path)
    if mode & 0o077 and key not in _WARNED_LOOSE_ENV_FILES:
        _WARNED_LOOSE_ENV_FILES.add(key)
        sys.stderr.write(f"WARNING: OST credentials file {path} has mode {mode:03o}; run `chmod 600 {path}`.\n")


def load_ost_credentials(env_file: Path | None = None) -> OSTCredentials | None:
    """Resolve OST credentials from process env first, then local out-of-repo `.env` file."""
    user = (os.environ.get("OST_ECOSOFT_USER") or "").strip()
    pwd = (os.environ.get("OST_ECOSOFT_PASS") or "").strip()
    if user and pwd:
        return OSTCredentials(username=user, password=pwd)

    if not user and not pwd and env_file is None:
        email = os.environ.get("ECOSOFT_EMAIL", "").strip()
        password = os.environ.get("ECOSOFT_PASSWORD", "").strip()
        if email and password:
            return OSTCredentials(username=email, password=password)

    env_path = env_file
    if env_path is None:
        env_override = (os.environ.get("OST_ECOSOFT_ENV_FILE") or "").strip()
        env_path = Path(env_override).expanduser() if env_override else DEFAULT_ENV_FILE
    file_vals = _parse_env_file(env_path)
    if file_vals:
        _warn_if_env_file_loose(env_path)
    user = user or file_vals.get("OST_ECOSOFT_USER", "").strip()
    pwd = pwd or file_vals.get("OST_ECOSOFT_PASS", "").strip()
    if user and pwd:
        return OSTCredentials(username=user, password=pwd)
    return None


def ost_credentials_available(env_file: Path | None = None) -> bool:
    return load_ost_credentials(env_file=env_file) is not None


class OSTClient:
    """Session-backed, strictly read-only client for EcoSoftBD OST (`ost.ecosoftbd.com`)."""

    def __init__(
        self,
        credentials: OSTCredentials,
        *,
        base_url: str = OST_BASE_URL,
        timeout: int = 20,
    ) -> None:
        self._creds = credentials
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._cookies = http.cookiejar.CookieJar()
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self._cookies), _ReadOnlyRedirectHandler()
        )
        self._opener.addheaders = [
            ("User-Agent", "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"),
            ("Accept", "application/json, text/plain, */*"),
        ]
        self._authenticated = False
        self.min_snapshot_quotes = MIN_SNAPSHOT_QUOTES

    @classmethod
    def from_env(cls, env_file: Path | None = None, *, timeout: int = 20) -> OSTClient | None:
        creds = load_ost_credentials(env_file=env_file)
        if creds is None:
            return None
        return cls(creds, timeout=timeout)

    def _authenticate(self) -> None:
        """Perform standard OST form login + Core API cookie exchange (`/core/api/v1/Auth/Login`)."""
        self._cookies.clear()
        _assert_read_only_endpoint("/Login")
        _assert_read_only_endpoint("/core/api/v1/Auth/Login")

        login_url = f"{self._base_url}/Login?ReturnUrl=%2f"
        with self._opener.open(login_url, timeout=self._timeout) as resp:
            resp.read()

        form = urllib.parse.urlencode(
            {
                "ReturnUrl": "/",
                "LoginId": self._creds.username,
                "Password": self._creds.password,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            login_url,
            data=form,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Referer": login_url,
            },
            method="POST",
        )
        with self._opener.open(req, timeout=self._timeout) as resp:
            final_url = resp.geturl()
            resp.read()

        cookie_names = {c.name for c in self._cookies}
        if ".ASPXAUTH" not in cookie_names or "/Login" in final_url:
            raise RuntimeError("OST authentication failed: invalid credentials or login rejected.")

        core_req = urllib.request.Request(
            f"{self._base_url}/core/api/v1/Auth/Login",
            headers={"X-Requested-With": "XMLHttpRequest", "Referer": f"{self._base_url}/Analysis"},
            method="GET",
        )
        with self._opener.open(core_req, timeout=self._timeout) as resp:
            resp.read()

        if "CoreAuth" not in {c.name for c in self._cookies}:
            raise RuntimeError("OST Core API auth handshake did not issue CoreAuth cookie.")
        self._authenticated = True

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        form_data: dict[str, Any] | None = None,
    ) -> Any:
        _assert_read_only_endpoint(path, method)
        if not self._authenticated:
            self._authenticate()

        url = f"{self._base_url}{path}"
        headers = {
            "X-Requested-With": "XMLHttpRequest",
            "Referer": f"{self._base_url}/Analysis",
        }
        payload: bytes | None = None
        if method.upper() == "POST":
            payload = urllib.parse.urlencode(form_data or {}).encode("utf-8")
            headers["Content-Type"] = "application/x-www-form-urlencoded"

        for attempt in range(2):
            req = urllib.request.Request(url, data=payload, headers=headers, method=method.upper())
            try:
                with self._opener.open(req, timeout=self._timeout) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                    return json.loads(raw)
            except urllib.error.HTTPError as exc:
                if exc.code == 401 and attempt == 0:
                    self._authenticated = False
                    self._authenticate()
                    continue
                raise

    # --- Public Read-Only Data Methods ---

    def chart_cookies(self) -> list[dict[str, Any]]:
        """Ephemeral login for a restricted chart browser. Never log or save these."""
        if self._base_url != OST_BASE_URL:
            raise ValueError("Charts require the official OST origin")
        if not self._authenticated:
            self._authenticate()
        return [
            {"name": cookie.name, "value": cookie.value, "url": OST_BASE_URL + "/",
             "secure": True, "httpOnly": True}
            for cookie in self._cookies if cookie.name in {".ASPXAUTH", "CoreAuth", "ASP.NET_SessionId"}
        ]

    def fetch_market_status(self) -> bool | None:
        """Return live DSE market open status (`True` = open, `False` = closed/holiday, `None` = unknown/unparseable)."""
        raw = self._request_json("GET", "/core/api/v1/Analysis/MarketStatus")
        return _parse_market_status(raw)

    def fetch_index_data(self) -> dict[str, dict[str, Any]]:
        """Fetch zero-delay DSEX index snapshot."""
        raw = self._request_json("GET", "/core/api/v1/Analysis/IndexData")
        data = raw.get("Data") if isinstance(raw, dict) else None
        if not isinstance(data, dict):
            return {}
        sym = str(data.get("TradingCode") or "DSEX").strip().upper()
        close_v = _f(data.get("CloseOrLtp")) or _f(data.get("Ltp")) or _f(data.get("Close"))
        return {
            sym: {
                "name": sym,
                "close": close_v,
                "open": _f(data.get("Open")),
                "high": _f(data.get("High")),
                "low": _f(data.get("Low")),
                "change": _f(data.get("ChangePercentage")),
                "change_points": _f(data.get("Change")),
                "ycp": _f(data.get("Ycp")),
                "gainer": int(data["Gainer"]) if data.get("Gainer") is not None else None,
                "looser": int(data["Looser"]) if data.get("Looser") is not None else None,
                "unchanged": int(data["Unchanged"]) if data.get("Unchanged") is not None else None,
                "volume": _f(data.get("Volume")),
                "trade": int(data["Trade"]) if data.get("Trade") is not None else None,
                "value_cr": _f(data.get("Value")),
                "date": _parse_ms_date(data.get("Date")),
            }
        }

    def fetch_market_snapshot(self) -> OSTSnapshot:
        """Fetch zero-delay whole-market DSE Workstation (`DWS`) snapshot + DSEX + MarketStatus."""
        as_of = datetime.now(BST).isoformat()
        raw_sd = self._request_json("POST", "/core/api/v1/Analysis/StockData", form_data={})
        rows = raw_sd.get("data", []) if isinstance(raw_sd, dict) else (raw_sd if isinstance(raw_sd, list) else [])

        indices: dict[str, dict[str, Any]] = {}
        try:
            indices = self.fetch_index_data()
        except Exception:
            indices = {}

        market_open: bool | None = None
        try:
            market_open = self.fetch_market_status()
        except Exception:
            market_open = None

        quotes_by_ticker: dict[str, SnapshotQuote] = {}
        ticker_meta: dict[str, dict[str, Any]] = {}

        for row in rows:
            if not isinstance(row, dict):
                continue
            ticker = str(row.get("TradingCode") or "").strip().upper()
            if not ticker or not VALID_TICKER_RE.match(ticker):
                continue
            close = _f(row.get("CloseOrLtp")) or _f(row.get("Ltp")) or _f(row.get("Close")) or _f(row.get("Ycp"))
            if close is None or close <= 0:
                continue

            o_val = _f(row.get("Open")) or close
            h_val = _f(row.get("High")) or close
            l_val = _f(row.get("Low")) or close
            if o_val <= 0:
                o_val = close
            if h_val <= 0:
                h_val = close
            if l_val <= 0:
                l_val = close
            h_clean = max(o_val, h_val, l_val, close)
            l_clean = min(o_val, h_val, l_val, close)

            seg = str(row.get("BusinessSegment") or "").strip() or None
            raw_extra = row.get("ExtraSectors") or []
            if isinstance(raw_extra, str):
                raw_extra = [raw_extra]
            elif not isinstance(raw_extra, (list, tuple)):
                raw_extra = []
            extra_sectors = [str(x).strip() for x in raw_extra if x]
            # Preserve exact General vs Life insurance distinction in `industry` for `classify_sub_sector`
            industry: str | None = None
            if any("insurance (life)" in x.lower() for x in extra_sectors):
                industry = "Life/Health Insurance"
            elif any("insurance (general)" in x.lower() for x in extra_sectors):
                industry = "Property/Casualty Insurance"

            pe_val = _f(row.get("PeRatio"))
            cash_div = _f(row.get("CashDividend"))
            div_yield: float | None = None
            if cash_div is not None and cash_div >= 0 and close > 0 and not any(w in (seg or "").lower() for w in ("bond", "debenture", "sukuk")):
                # Standard DSE equity face value is Tk 10 -> cash_div% = cash_div * 0.10 BDT/share
                div_yield = round((cash_div * 0.10 / close) * 100.0, 2)

            vol = max(0.0, _f(row.get("Volume")) or 0.0)
            chg_pct = _f(row.get("ChangePercentage")) or 0.0
            rsi_val = _f(row.get("Rsi"))

            quotes_by_ticker[ticker] = SnapshotQuote(
                ticker=ticker,
                name=ticker,
                close=close,
                open=o_val,
                high=h_clean,
                low=l_clean,
                change_pct=chg_pct,
                volume=vol,
                industry=industry,
                sector=seg,
                pe_ttm=pe_val if (pe_val is not None and pe_val > 0) else None,
                dividend_yield_pct=div_yield,
                rsi_tv=rsi_val,
            )

            trade_n = row.get("Trade")
            value_mn = _f(row.get("Value"))
            ticker_meta[ticker] = {
                "segment": seg,
                "extra_sectors": extra_sectors,
                "category": str(row.get("MarketCategory") or "").strip().upper() or None,
                "board": str(row.get("BoardText") or "").strip() or None,
                "trade": int(trade_n) if isinstance(trade_n, (int, float)) and not isinstance(trade_n, bool) else None,
                "value_mn": value_mn,
                "turnover_bdt": round(value_mn * 1e6, 2) if (value_mn is not None and value_mn >= 0) else None,
                "volume": vol,
                "in_spot_market": bool(row.get("InSpotMarket")),
                "floor_price": _f(row.get("FloorPrice")),
                "record_date": str(row.get("RecordDateText") or "").strip() or None,
                "dividend_info": str(row.get("DividendInfo") or "").strip() or None,
                "cash_dividend_pct": cash_div,
                "session_date": _parse_ms_date(row.get("Date")),
            }

        quotes = [quotes_by_ticker[k] for k in sorted(quotes_by_ticker)]
        if len(quotes) < self.min_snapshot_quotes:
            raise ValueError(
                f"OST StockData returned only {len(quotes)} usable quotes "
                f"(< {self.min_snapshot_quotes}); treating as empty/truncated reply."
            )
        src = SourceInfo(
            source="EcoSoftBD OST (DWS Zero-Delay)",
            as_of=as_of,
            scope="whole_market_snapshot",
            delayed_minutes=0,
            path_or_url=f"{self._base_url}/core/api/v1/Analysis/StockData",
            cache_hit=False,
        )
        return OSTSnapshot(
            quotes=quotes,
            indices=indices,
            ticker_meta=ticker_meta,
            market_open=market_open,
            source=src,
        )

    def fetch_market_depth(self, ticker: str, *, require_timestamp: bool = False) -> OSTDepth:
        """Fetch live zero-delay L2 market depth & official DWS volume/turnover/trade count."""
        sym = normalize_ticker(ticker)
        q = urllib.parse.urlencode({"tradingCode": sym})
        raw = self._request_json("GET", f"/core/api/v1/Order/MarketDepth?{q}")
        if not isinstance(raw, dict) or not isinstance(raw.get("Depth"), dict):
            raise RuntimeError(f"OST MarketDepth returned unexpected payload for {sym}")
        d = raw["Depth"]
        if require_timestamp and not d.get("DateTime"):
            raise ValueError("Missing OST market-depth timestamp")
        vol = max(0.0, _f(d.get("Volume")) or 0.0)
        val_mn = max(0.0, _f(d.get("Value")) or 0.0)
        turnover_bdt = round(val_mn * 1e6, 2)
        trades = int(d.get("Trade") or 0)
        vwap = round(turnover_bdt / vol, 2) if (vol > 0 and turnover_bdt > 0) else None
        avg_ticket = round(turnover_bdt / trades, 0) if (trades > 0 and turnover_bdt > 0) else None

        buys: list[dict[str, float]] = []
        sells: list[dict[str, float]] = []
        for row in d.get("BuySellDetails") or []:
            if not isinstance(row, dict):
                continue
            bp = _f(row.get("BuyPrice"))
            bv = _f(row.get("BuyVolume"))
            if bp is not None and bp > 0 and bv is not None and bv > 0:
                buys.append({"price": bp, "volume": bv})
            sp = _f(row.get("SellPrice"))
            sv = _f(row.get("SellVolume"))
            if sp is not None and sp > 0 and sv is not None and sv > 0:
                sells.append({"price": sp, "volume": sv})

        ltp = _f(d.get("Ltp")) or _f(d.get("Close")) or 0.0
        close = _f(d.get("Close")) or ltp
        return OSTDepth(
            ticker=sym,
            as_of=str(d.get("DateTime") or datetime.now(BST).isoformat()),
            source_feed=str(d.get("Source") or "DWS"),
            is_block=bool(raw.get("IsBlock")),
            open=_f(d.get("Open")) or ltp,
            high=_f(d.get("High")) or ltp,
            low=_f(d.get("Low")) or ltp,
            ltp=ltp,
            close=close,
            ycp=_f(d.get("Ycp")) or ltp,
            change=_f(d.get("Change")) or 0.0,
            change_pct=_f(d.get("ChangePercentage")) or 0.0,
            volume=vol,
            trade_count=trades,
            value_mn=val_mn,
            turnover_bdt=turnover_bdt,
            vwap=vwap,
            avg_trade_value_bdt=avg_ticket,
            buy_levels=tuple(buys),
            sell_levels=tuple(sells),
        )

    def fetch_company_data(self, ticker: str) -> tuple[dict[str, Any] | None, SourceInfo | None]:
        """Fetch live EcoSoftBD company fundamentals & 36-month shareholding history."""
        sym = normalize_ticker(ticker)
        enc_sym = urllib.parse.quote(sym, safe="")
        raw = self._request_json("GET", f"/core/api/v1/Analysis/CompanyData/{enc_sym}")
        if not isinstance(raw, dict) or not raw.get("TradingCode"):
            return None, None
        src = SourceInfo(
            source="EcoSoftBD OST CompanyData (Live)",
            as_of=str(raw.get("UpdateTime") or datetime.now(BST).isoformat()),
            scope="company_fundamentals_and_36m_shareholding",
            delayed_minutes=0,
            path_or_url=f"{self._base_url}/core/api/v1/Analysis/CompanyData/{enc_sym}",
            cache_hit=False,
        )
        return raw, src

    def fetch_history(
        self,
        ticker: str,
        interval: str = "5m",
        bars: int = 120,
    ) -> tuple[list[OHLCVBar], SourceInfo | None, Diagnostic | None]:
        """Fetch official DSE OHLCV bars via `/core/api/v1/Ta/history`.

        EcoSoftBD encodes Dhaka (`BST`) wall-clock timestamps as UTC epoch seconds
        (e.g. `10:00 BST` is stored as `10:00 UTC`), so we decode in UTC and attach `BST` tzinfo.
        """
        sym = normalize_ticker(ticker)
        iv = interval.strip().upper()
        if iv in ("1D", "D", "DAY"):
            resolution = "D"
            # ~240 DSE trading days/year; request generous calendar span to cover `bars`
            lookback_days = max(60, int(bars * 1.65) + 30)
        elif iv in ("5M", "5"):
            resolution = "5"
            lookback_days = max(7, min(30, int(bars / 35) + 5))
        else:
            return (
                [],
                None,
                Diagnostic(
                    code="OST_UNSUPPORTED_INTERVAL",
                    severity=DiagnosticSeverity.WARNING,
                    message=f"Unsupported OST TA history interval {interval!r}; expected '1D' or '5m'.",
                ),
            )

        now_sec = int(time.time()) + 86400  # +1d buffer so BST-encoded UTC timestamps are never clipped
        from_sec = max(0, now_sec - lookback_days * 86400)
        q = urllib.parse.urlencode(
            {
                "symbol": sym,
                "resolution": resolution,
                "from": from_sec,
                "to": now_sec,
            }
        )
        try:
            raw = self._request_json("GET", f"/core/api/v1/Ta/history?{q}")
        except Exception as exc:
            return (
                [],
                None,
                Diagnostic(
                    code="OST_HISTORY_FAILED",
                    severity=DiagnosticSeverity.WARNING,
                    message=f"OST TA history {sym} ({interval}) failed: {exc}",
                ),
            )

        if not isinstance(raw, dict) or raw.get("s") != "ok":
            return (
                [],
                None,
                Diagnostic(
                    code="OST_HISTORY_EMPTY",
                    severity=DiagnosticSeverity.WARNING,
                    message=f"OST TA history returned status={raw.get('s') if isinstance(raw, dict) else type(raw).__name__} for {sym} ({interval}).",
                ),
            )

        ts_list = raw.get("t") or []
        o_list = raw.get("o") or []
        h_list = raw.get("h") or []
        l_list = raw.get("l") or []
        c_list = raw.get("c") or []
        v_list = raw.get("v") or []
        n = min(len(ts_list), len(o_list), len(h_list), len(l_list), len(c_list), len(v_list))

        out: list[OHLCVBar] = []
        dropped_diag: Diagnostic | None = None
        for i in range(n):
            try:
                dt_bst = datetime.fromtimestamp(float(ts_list[i]), tz=timezone.utc).replace(tzinfo=BST)
                date_key = dt_bst.strftime("%Y-%m-%d") if resolution == "D" else dt_bst.isoformat()
                o_v, h_v, l_v, c_v, vol_v = (
                    _f(o_list[i]),
                    _f(h_list[i]),
                    _f(l_list[i]),
                    _f(c_list[i]),
                    _f(v_list[i]),
                )
                if o_v is None or h_v is None or l_v is None or c_v is None or c_v <= 0:
                    continue
                out.append(
                    OHLCVBar(
                        date=date_key,
                        open=o_v if o_v > 0 else c_v,
                        high=max(o_v if o_v > 0 else c_v, h_v, l_v, c_v),
                        low=min(o_v if o_v > 0 else c_v, h_v, l_v, c_v),
                        close=c_v,
                        volume=max(0.0, vol_v or 0.0),
                    )
                )
            except Exception:
                continue

        if resolution == "D" and out:
            weekend = [
                b for b in out
                if date.fromisoformat(b.date).weekday() in (4, 5) and b.date not in DSE_SPECIAL_SESSIONS
            ]
            # A whole-series 1-day shift lands ~20% of bars on Fri/Sat, so the tolerance must sit well below that.
            if weekend and len(weekend) / len(out) > 0.05:
                return (
                    [],
                    None,
                    Diagnostic(
                        code="OST_HISTORY_DATE_ENCODING_SUSPECT",
                        severity=DiagnosticSeverity.WARNING,
                        message=(
                            f"OST daily history for {sym}: {len(weekend)}/{len(out)} bars dated Fri/Sat "
                            "(DSE closed); rejecting series as mis-dated."
                        ),
                    ),
                )
            out = [b for b in out if b not in weekend]
            if weekend:
                dropped_diag = Diagnostic(
                    code="OST_HISTORY_WEEKEND_BARS_DROPPED",
                    severity=DiagnosticSeverity.INFO,
                    message=f"OST daily history for {sym}: dropped {len(weekend)} Fri/Sat-dated bar(s) ({', '.join(b.date for b in weekend[:3])}).",
                )

        out.sort(key=lambda b: b.date)
        if bars > 0 and len(out) > bars:
            out = out[-bars:]

        src = SourceInfo(
            source="EcoSoftBD OST (DWS Zero-Delay)",
            as_of=datetime.now(BST).isoformat(),
            scope=f"ohlcv_{interval}_{len(out)}bars",
            delayed_minutes=0,
            path_or_url=f"{self._base_url}/core/api/v1/Ta/history",
            cache_hit=False,
        )
        return out, src, dropped_diag

    def fetch_news(self, ticker: str | None = None, *, limit: int = 15) -> list[OSTNewsItem]:
        """Fetch official DSE PSI / exchange announcements, optionally filtered by ticker."""
        sym = normalize_ticker(ticker) if ticker else None
        raw = self._request_json("POST", "/core/api/v1/Analysis/NewsData", form_data={})
        rows = raw.get("data", []) if isinstance(raw, dict) else []
        items: list[OSTNewsItem] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            row_sym = str(row.get("Symbol") or "").strip().upper()
            if sym and row_sym != sym:
                continue
            text = str(row.get("Text") or "").strip()
            if not text:
                continue
            items.append(
                OSTNewsItem(
                    id=int(row["Id"]) if isinstance(row.get("Id"), int) else None,
                    symbol=row_sym,
                    post_date=_parse_ms_date(row.get("PostDate")),
                    text=text,
                    closing_price=_f(row.get("ClosingPrice")),
                    change_pct=_f(row.get("ChangePercentage")),
                )
            )
            if len(items) >= limit:
                break
        return items

    def fetch_bo_accounts(self) -> list[dict[str, str]]:
        """Return configured BO accounts (read-only)."""
        raw = self._request_json("GET", "/core/api/v1/Portfolio/AjaxBoAccounts")
        rows = raw.get("results", []) if isinstance(raw, dict) else []
        accounts: list[dict[str, str]] = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            acc_id = str(r.get("id") or "").strip()
            if not acc_id or acc_id == "-":
                continue
            accounts.append({"id": acc_id, "label": str(r.get("text") or acc_id).strip()})
        return accounts

    def fetch_portfolio_holdings(self, bo_account_id: str | None = None) -> list[OSTHolding]:
        """Fetch live read-only BO portfolio holdings (strictly ignoring summary footer rows)."""
        acc_id = bo_account_id
        if not acc_id:
            accounts = self.fetch_bo_accounts()
            if not accounts:
                return []
            acc_id = accounts[0]["id"]

        raw = self._request_json("POST", "/core/api/v1/Portfolio/AjaxSelect", form_data={"boAccountId": acc_id})
        rows = raw.get("data", []) if isinstance(raw, dict) else []
        holdings: list[OSTHolding] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            code = str(row.get("TradingCode") or "").strip().upper()
            qty = _f(row.get("Quantity"))
            avg_buy = _f(row.get("AverageBuyRate")) or _f(row.get("BuyRate"))
            if not code or not VALID_TICKER_RE.match(code) or qty is None or qty <= 0 or avg_buy is None or avg_buy <= 0:
                continue
            ltp = _f(row.get("CloseOrLtp")) or _f(row.get("Ltp")) or _f(row.get("Close")) or avg_buy
            holdings.append(
                OSTHolding(
                    bo_account_id=str(row.get("BoAccountId") or acc_id),
                    ticker=code,
                    market_category=str(row.get("MarketCategory") or "").strip().upper() or None,
                    business_segment=str(row.get("BusinessSegment") or "").strip() or None,
                    quantity=int(round(qty)),
                    matured_shares=int(round(_f(row.get("MaturedShare")) or 0.0)),
                    saleable_shares=int(round(_f(row.get("Saleable")) or 0.0)),
                    avg_buy_rate=round(avg_buy, 4),
                    ltp=round(ltp, 2),
                    total_cost=(lambda v: v if v is not None and v > 0 else None)(_f(row.get("TotalPurchasePrice"))),
                    portion_pct=_f(row.get("PortionPercentage")),
                    profit_bdt=_f(row.get("Profit")),
                    profit_pct=_f(row.get("ProfitPercentage")),
                )
            )
        holdings.sort(key=lambda h: h.ticker)
        return holdings
