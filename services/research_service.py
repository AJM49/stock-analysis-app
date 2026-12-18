"""Per-ticker research data (Phase 3 Sprint 2): news, earnings, filings.

Provider policy, same spirit as the quote plane:
- Finnhub (news / earnings calendar / analyst trend) is owner-only at
  the UI layer; this service just fetches and caches. TTLs are long
  (news 1h, earnings/analyst/filings 6h) so a research page view costs
  at most a few calls per ticker per day, and negative results are
  cached too so a missing endpoint never burns quota on every rerun.
- News is headlines + source + date + link ONLY. Article bodies are
  never fetched or stored.
- SEC filings come from the EDGAR submissions API for tickers whose
  CIK this app already knows (AAPL/NVDA pilots); other tickers get an
  EDGAR browse/search link instead of a guessed CIK. Links only.
- Fundamentals are read from the existing Alpha Vantage overview
  cache; this module never triggers a fundamentals refresh.
- Everything never raises: failures return None / [] and the UI shows
  an honest empty state.
"""
from __future__ import annotations

import os
import threading
import time as time_module
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import quote_plus

import requests

from core.app_logging import log_warning
from core.market_clock import et_today
from core.ticker import clean_ticker_symbol, is_valid_ticker_format
from services.quote_service import get_finnhub_key

FINNHUB_NEWS_URL = "https://finnhub.io/api/v1/company-news"
FINNHUB_EARNINGS_URL = "https://finnhub.io/api/v1/calendar/earnings"
FINNHUB_RECOMMENDATION_URL = "https://finnhub.io/api/v1/stock/recommendation"
EDGAR_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"

HTTP_TIMEOUT_SECONDS = 8
NEWS_TTL_SECONDS = 3600          # 1h
EARNINGS_TTL_SECONDS = 6 * 3600
ANALYST_TTL_SECONDS = 6 * 3600
FILINGS_TTL_SECONDS = 6 * 3600
NEWS_WINDOW_DAYS = 14
EARNINGS_WINDOW_DAYS = 180
MAX_NEWS_ITEMS = 8
MAX_FILINGS = 6
# Shared with the quote plane's spirit: stay well under Finnhub's
# 60/min free tier even if several tickers are researched in a row.
MAX_PROVIDER_CALLS_PER_MINUTE = 50

# CIKs this app already verifies elsewhere (valuation pilots). Do not
# guess CIKs for other tickers — a wrong CIK shows another company's
# filings, which is worse than a search link.
KNOWN_CIKS = {"AAPL": 320193, "NVDA": 1045810}
FILING_FORMS = ("10-K", "10-Q", "8-K", "10-K/A", "10-Q/A", "8-K/A")


@dataclass(frozen=True)
class NewsItem:
    headline: str
    source: str
    published_at: datetime | None  # UTC
    url: str


@dataclass(frozen=True)
class EarningsInfo:
    date: date
    hour: str | None               # "bmo" | "amc" | "dmh" | None
    eps_estimate: float | None
    eps_actual: float | None
    revenue_estimate: float | None


@dataclass(frozen=True)
class AnalystTrend:
    period: str                    # e.g. "2026-12-01"
    strong_buy: int
    buy: int
    hold: int
    sell: int
    strong_sell: int

    @property
    def total(self) -> int:
        return (self.strong_buy + self.buy + self.hold
                + self.sell + self.strong_sell)


@dataclass(frozen=True)
class Filing:
    form: str
    filed_date: date | None
    accession: str
    url: str
    description: str = ""


# -- pure parsers (fixture-tested, no network) -------------------------

def _opt_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number


def _opt_int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def parse_company_news(payload: Any, limit: int = MAX_NEWS_ITEMS) -> list[NewsItem]:
    """Finnhub company-news payload -> headline items, newest first."""
    if not isinstance(payload, list):
        return []
    items: list[NewsItem] = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        headline = str(row.get("headline") or "").strip()
        url = str(row.get("url") or "").strip()
        if not headline or not url.startswith(("http://", "https://")):
            continue
        published = None
        stamp = row.get("datetime")
        if stamp:
            try:
                published = datetime.fromtimestamp(
                    float(stamp), tz=timezone.utc)
            except (TypeError, ValueError, OverflowError, OSError):
                published = None
        items.append(NewsItem(
            headline=headline,
            source=str(row.get("source") or "Finnhub").strip() or "Finnhub",
            published_at=published,
            url=url,
        ))
    items.sort(
        key=lambda item: item.published_at or datetime.min.replace(
            tzinfo=timezone.utc),
        reverse=True,
    )
    return items[:max(0, limit)]


def parse_earnings(payload: Any, today: date | None = None) -> EarningsInfo | None:
    """Finnhub earnings-calendar payload -> next earnings on/after today."""
    today = today or et_today()
    rows = payload.get("earningsCalendar") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return None
    upcoming: list[EarningsInfo] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            when = date.fromisoformat(str(row.get("date") or "")[:10])
        except ValueError:
            continue
        if when < today:
            continue
        hour = str(row.get("hour") or "").strip().lower() or None
        upcoming.append(EarningsInfo(
            date=when,
            hour=hour if hour in ("bmo", "amc", "dmh") else None,
            eps_estimate=_opt_float(row.get("epsEstimate")),
            eps_actual=_opt_float(row.get("epsActual")),
            revenue_estimate=_opt_float(row.get("revenueEstimate")),
        ))
    if not upcoming:
        return None
    return min(upcoming, key=lambda info: info.date)


def parse_recommendation(payload: Any) -> AnalystTrend | None:
    """Finnhub recommendation-trend payload -> most recent period."""
    if not isinstance(payload, list) or not payload:
        return None
    rows = [row for row in payload if isinstance(row, dict)]
    if not rows:
        return None
    latest = max(rows, key=lambda row: str(row.get("period") or ""))
    trend = AnalystTrend(
        period=str(latest.get("period") or ""),
        strong_buy=_opt_int(latest.get("strongBuy")),
        buy=_opt_int(latest.get("buy")),
        hold=_opt_int(latest.get("hold")),
        sell=_opt_int(latest.get("sell")),
        strong_sell=_opt_int(latest.get("strongSell")),
    )
    return trend if trend.total > 0 else None


def parse_sec_submissions(
    payload: Any, cik: int, limit: int = MAX_FILINGS,
) -> list[Filing]:
    """EDGAR submissions payload -> recent 10-K/10-Q/8-K filing links."""
    recent = None
    if isinstance(payload, dict):
        filings = payload.get("filings")
        if isinstance(filings, dict):
            recent = filings.get("recent")
    if not isinstance(recent, dict):
        return []
    forms = recent.get("form") or []
    dates = recent.get("filingDate") or []
    accessions = recent.get("accessionNumber") or []
    documents = recent.get("primaryDocument") or []
    descriptions = recent.get("primaryDocDescription") or []

    def _at(values, index):
        return values[index] if index < len(values) else None

    out: list[Filing] = []
    for index, form in enumerate(forms):
        if str(form).strip().upper() not in FILING_FORMS:
            continue
        accession = str(_at(accessions, index) or "").strip()
        document = str(_at(documents, index) or "").strip()
        if not accession or not document:
            continue
        try:
            filed = date.fromisoformat(str(_at(dates, index) or "")[:10])
        except ValueError:
            filed = None
        url = (
            f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
            f"{accession.replace('-', '')}/{document}"
        )
        out.append(Filing(
            form=str(form).strip().upper(),
            filed_date=filed,
            accession=accession,
            url=url,
            description=str(_at(descriptions, index) or "").strip(),
        ))
        if len(out) >= max(0, limit):
            break
    return out


def sec_browse_url(ticker: str) -> str:
    """EDGAR lookup link for tickers without a known CIK (no guessing)."""
    clean = clean_ticker_symbol(ticker)
    return (
        "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany"
        f"&CIK={quote_plus(clean)}&type=&dateb=&owner=include&count=10"
    )


# -- default fetchers ----------------------------------------------------

def _finnhub_get(url: str, params: dict) -> Any:
    api_key = get_finnhub_key()
    if not api_key:
        return None
    try:
        response = requests.get(
            url, params={**params, "token": api_key},
            timeout=HTTP_TIMEOUT_SECONDS,
        )
        if response.status_code != 200:
            log_warning(f"Finnhub research HTTP {response.status_code} {url}")
            return None
        return response.json()
    except Exception:
        log_warning(f"Finnhub research request failed {url}")
        return None


def _fetch_news(ticker: str) -> list[NewsItem]:
    today = et_today()
    payload = _finnhub_get(FINNHUB_NEWS_URL, {
        "symbol": ticker,
        "from": (today - timedelta(days=NEWS_WINDOW_DAYS)).isoformat(),
        "to": today.isoformat(),
    })
    return parse_company_news(payload)


def _fetch_earnings(ticker: str) -> EarningsInfo | None:
    today = et_today()
    payload = _finnhub_get(FINNHUB_EARNINGS_URL, {
        "symbol": ticker,
        "from": today.isoformat(),
        "to": (today + timedelta(days=EARNINGS_WINDOW_DAYS)).isoformat(),
    })
    return parse_earnings(payload, today=today)


def _fetch_analyst(ticker: str) -> AnalystTrend | None:
    payload = _finnhub_get(
        FINNHUB_RECOMMENDATION_URL, {"symbol": ticker})
    return parse_recommendation(payload)


def _sec_user_agent() -> str:
    # SEC fair-access policy wants an identifying UA with contact info.
    # Owner can set SEC_USER_AGENT (secret/env) to their own contact.
    configured = None
    try:
        import streamlit as st

        configured = st.secrets.get("SEC_USER_AGENT")
    except Exception:
        configured = None
    if not configured:
        configured = os.getenv("SEC_USER_AGENT")
    return str(configured).strip() if configured else (
        "StockAnalysisApp research panel (personal use)"
    )


def _fetch_filings(ticker: str) -> list[Filing]:
    cik = KNOWN_CIKS.get(ticker)
    if cik is None:
        return []
    try:
        response = requests.get(
            EDGAR_SUBMISSIONS_URL.format(cik=cik),
            headers={"User-Agent": _sec_user_agent(),
                     "Accept-Encoding": "gzip, deflate",
                     "Host": "data.sec.gov"},
            timeout=HTTP_TIMEOUT_SECONDS,
        )
        if response.status_code != 200:
            log_warning(f"EDGAR submissions HTTP {response.status_code} {ticker}")
            return []
        return parse_sec_submissions(response.json(), cik)
    except Exception:
        log_warning(f"EDGAR submissions request failed {ticker}")
        return []


# -- cached service --------------------------------------------------------

class ResearchService:
    """TTL-cached research fetcher. Never raises.

    Negative results (None / []) are cached for the same TTL: a
    missing endpoint or unknown ticker must not re-spend quota on
    every Streamlit rerun.
    """

    def __init__(
        self,
        *,
        news_fetcher: Callable[[str], list[NewsItem]] | None = None,
        earnings_fetcher: Callable[[str], EarningsInfo | None] | None = None,
        analyst_fetcher: Callable[[str], AnalystTrend | None] | None = None,
        filings_fetcher: Callable[[str], list[Filing]] | None = None,
        clock: Callable[[], float] | None = None,
        max_calls_per_minute: int = MAX_PROVIDER_CALLS_PER_MINUTE,
    ):
        self._fetchers = {
            "news": (news_fetcher or _fetch_news, NEWS_TTL_SECONDS),
            "earnings": (earnings_fetcher or _fetch_earnings,
                         EARNINGS_TTL_SECONDS),
            "analyst": (analyst_fetcher or _fetch_analyst,
                        ANALYST_TTL_SECONDS),
            "filings": (filings_fetcher or _fetch_filings,
                        FILINGS_TTL_SECONDS),
        }
        self._clock = clock or time_module.monotonic
        self._max_calls = max_calls_per_minute
        self._cache: dict[tuple[str, str], tuple[float, Any]] = {}
        self._call_times: list[float] = []
        self._lock = threading.Lock()

    def _get(self, kind: str, ticker: str, empty: Any) -> Any:
        clean = clean_ticker_symbol(ticker)
        valid, _ = is_valid_ticker_format(clean)
        if not clean or not valid:
            return empty
        fetcher, ttl = self._fetchers[kind]
        now = self._clock()
        with self._lock:
            hit = self._cache.get((kind, clean))
            if hit and now - hit[0] < ttl:
                return hit[1]
        if not self._rate_cap_allows():
            log_warning(f"Research rate cap reached; skipping {kind} {clean}")
            return hit[1] if hit else empty
        try:
            value = fetcher(clean)
        except Exception:
            value = empty
        if value is None:
            value = empty
        with self._lock:
            self._cache[(kind, clean)] = (self._clock(), value)
        return value

    def _rate_cap_allows(self) -> bool:
        now = self._clock()
        with self._lock:
            self._call_times = [t for t in self._call_times if now - t < 60]
            if len(self._call_times) >= self._max_calls:
                return False
            self._call_times.append(now)
            return True

    def get_news(self, ticker: str) -> list[NewsItem]:
        return self._get("news", ticker, [])

    def get_earnings(self, ticker: str) -> EarningsInfo | None:
        return self._get("earnings", ticker, None)

    def get_analyst_trend(self, ticker: str) -> AnalystTrend | None:
        return self._get("analyst", ticker, None)

    def get_filings(self, ticker: str) -> list[Filing]:
        return self._get("filings", ticker, [])

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()
            self._call_times.clear()


_default_service = ResearchService()


def get_company_news(ticker: str) -> list[NewsItem]:
    return _default_service.get_news(ticker)


def get_next_earnings(ticker: str) -> EarningsInfo | None:
    return _default_service.get_earnings(ticker)


def get_analyst_trend(ticker: str) -> AnalystTrend | None:
    return _default_service.get_analyst_trend(ticker)


def get_recent_filings(ticker: str) -> list[Filing]:
    return _default_service.get_filings(ticker)


def clear_research_cache() -> None:
    _default_service.clear_cache()


# -- cached/local data (no provider quota) --------------------------------

def fundamentals_snapshot(
    ticker: str,
    *,
    profile_loader: Callable[[str], dict] | None = None,
) -> dict[str, Any]:
    """Alpha Vantage overview from cache only; {} when not loaded.

    Never triggers a refresh — the explicit fundamentals button in
    the sidebar owns quota spend.
    """
    clean = clean_ticker_symbol(ticker)
    if profile_loader is None:
        from services.market_data_service import load_cached_company_profile

        profile_loader = load_cached_company_profile
    try:
        profile = profile_loader(clean) or {}
    except Exception:
        return {}
    if not profile:
        return {}
    keys = ("longName", "sector", "industry", "marketCap", "trailingPE",
            "eps", "beta", "dividendYield", "fiftyTwoWeekHigh",
            "fiftyTwoWeekLow", "sharesOutstanding", "source",
            "profileFetchedAt")
    return {key: profile.get(key) for key in keys}


def journal_entries_for_ticker(
    ticker: str,
    *,
    entries: list[dict] | None = None,
    redact: bool = False,
    limit: int = 5,
) -> list[dict]:
    """Owner's saved journal runs for one ticker, newest first."""
    clean = clean_ticker_symbol(ticker)
    if entries is None:
        from services.research_journal import list_entries

        entries = list_entries(limit=200)
    matched = [
        entry for entry in entries or []
        if clean_ticker_symbol(entry.get("ticker", "")) == clean
    ]
    if redact:
        from services.research_journal import redact_entries

        matched = redact_entries(matched)
    return matched[:max(0, limit)]


def _position_row(position: Any, quantity_attr: str, cost_attr: str) -> dict:
    return {
        "ticker": clean_ticker_symbol(getattr(position, "ticker", "")),
        "quantity": _opt_float(getattr(position, quantity_attr, None)),
        "average_cost": _opt_float(getattr(position, cost_attr, None)),
    }


def exposure_summary(
    ticker: str,
    *,
    portfolio_positions: list | None = None,
    paper_positions: list | None = None,
) -> dict[str, dict | None]:
    """Portfolio + paper exposure for one ticker; None when not held."""
    clean = clean_ticker_symbol(ticker)
    if portfolio_positions is None:
        try:
            from database import get_portfolio_positions

            portfolio_positions = get_portfolio_positions() or []
        except Exception:
            portfolio_positions = []
    if paper_positions is None:
        paper_positions = []
        try:
            from database import get_active_paper_account, get_paper_positions

            account = get_active_paper_account()
            if account is not None:
                paper_positions = get_paper_positions(account.id) or []
        except Exception:
            paper_positions = []

    def _find(positions, quantity_attr, cost_attr):
        for position in positions or []:
            row = _position_row(position, quantity_attr, cost_attr)
            if row["ticker"] == clean and (row["quantity"] or 0) > 0:
                return row
        return None

    return {
        "portfolio": _find(portfolio_positions, "shares", "buy_price"),
        "paper": _find(paper_positions, "quantity", "average_cost"),
    }
