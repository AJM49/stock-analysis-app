"""Phase 3 Sprint 2 research service + panel gating. No live network."""
from datetime import date
from types import SimpleNamespace

from services.research_service import (
    ResearchService,
    exposure_summary,
    fundamentals_snapshot,
    journal_entries_for_ticker,
    parse_company_news,
    parse_earnings,
    parse_recommendation,
    parse_sec_submissions,
    sec_browse_url,
)
from ui.research_panel import build_research_data

NEWS_PAYLOAD = [
    {"headline": "Older story", "source": "Reuters", "datetime": 1700000000,
     "url": "https://example.com/old", "summary": "body must be dropped"},
    {"headline": "Newer story", "source": "Bloomberg",
     "datetime": 1700100000, "url": "https://example.com/new"},
    {"headline": "", "source": "X", "datetime": 1700200000,
     "url": "https://example.com/blank"},
    {"headline": "Bad link", "source": "X", "datetime": 1700200000,
     "url": "javascript:alert(1)"},
    "not-a-dict",
]


def test_parse_news_headlines_only_newest_first():
    items = parse_company_news(NEWS_PAYLOAD)
    assert [i.headline for i in items] == ["Newer story", "Older story"]
    assert items[0].source == "Bloomberg"
    assert items[0].published_at is not None
    assert not hasattr(items[0], "summary")


def test_parse_news_garbage_payloads():
    assert parse_company_news(None) == []
    assert parse_company_news({"error": "nope"}) == []
    assert parse_company_news([]) == []


def test_parse_earnings_picks_next_upcoming():
    payload = {"earningsCalendar": [
        {"date": "2026-12-01", "hour": "amc", "epsEstimate": 1.0},
        {"date": "2027-02-04", "hour": "amc", "epsEstimate": 2.5,
         "revenueEstimate": 1000},
        {"date": "2027-01-15", "hour": "bmo", "epsEstimate": 2.0},
        {"date": "garbage"},
    ]}
    info = parse_earnings(payload, today=date(2026, 12, 17))
    assert info.date == date(2027, 1, 15)
    assert info.hour == "bmo"
    assert info.eps_estimate == 2.0


def test_parse_earnings_none_paths():
    assert parse_earnings(None) is None
    assert parse_earnings({"earningsCalendar": []}) is None
    past = {"earningsCalendar": [{"date": "2020-01-01"}]}
    assert parse_earnings(past, today=date(2026, 12, 17)) is None


def test_parse_recommendation_latest_period():
    payload = [
        {"period": "2026-11-01", "strongBuy": 1, "buy": 2, "hold": 3,
         "sell": 0, "strongSell": 0},
        {"period": "2026-12-01", "strongBuy": 5, "buy": 10, "hold": 4,
         "sell": 1, "strongSell": 0},
    ]
    trend = parse_recommendation(payload)
    assert trend.period == "2026-12-01"
    assert trend.total == 20
    assert parse_recommendation([]) is None
    assert parse_recommendation(None) is None
    assert parse_recommendation([{"period": "2026-12-01"}]) is None


def test_parse_sec_submissions_links_and_form_filter():
    payload = {"filings": {"recent": {
        "form": ["8-K", "4", "10-Q", "10-K"],
        "filingDate": ["2026-12-10", "2026-12-09", "2026-11-01",
                       "2026-08-01"],
        "accessionNumber": ["0000320193-26-000001", "x",
                            "0000320193-26-000002",
                            "0000320193-26-000003"],
        "primaryDocument": ["a8k.htm", "f4.htm", "q.htm", "k.htm"],
        "primaryDocDescription": ["8-K", "", "10-Q", "10-K"],
    }}}
    filings = parse_sec_submissions(payload, cik=320193)
    assert [f.form for f in filings] == ["8-K", "10-Q", "10-K"]
    assert filings[0].url == (
        "https://www.sec.gov/Archives/edgar/data/320193/"
        "000032019326000001/a8k.htm")
    assert filings[0].filed_date == date(2026, 12, 10)
    assert parse_sec_submissions(None, cik=320193) == []
    assert parse_sec_submissions({}, cik=320193) == []


def test_sec_browse_url_no_guessed_cik():
    url = sec_browse_url("nvda")
    assert "CIK=NVDA" in url and url.startswith("https://www.sec.gov/")


def test_service_ttl_and_negative_caching():
    calls = {"news": 0, "earnings": 0}
    now = [1000.0]

    def news(ticker):
        calls["news"] += 1
        return parse_company_news(NEWS_PAYLOAD)

    def earnings(ticker):
        calls["earnings"] += 1
        return None  # negative result must cache too

    service = ResearchService(
        news_fetcher=news, earnings_fetcher=earnings,
        clock=lambda: now[0])
    assert len(service.get_news("AAPL")) == 2
    assert len(service.get_news("aapl")) == 2
    assert calls["news"] == 1
    assert service.get_earnings("AAPL") is None
    assert service.get_earnings("AAPL") is None
    assert calls["earnings"] == 1
    now[0] += 3601  # past news TTL, inside earnings TTL
    service.get_news("AAPL")
    service.get_earnings("AAPL")
    assert calls == {"news": 2, "earnings": 1}


def test_service_never_raises_and_invalid_ticker():
    def boom(ticker):
        raise RuntimeError("provider down")

    service = ResearchService(
        news_fetcher=boom, earnings_fetcher=boom,
        analyst_fetcher=boom, filings_fetcher=boom)
    assert service.get_news("AAPL") == []
    assert service.get_earnings("AAPL") is None
    assert service.get_analyst_trend("AAPL") is None
    assert service.get_filings("AAPL") == []
    assert service.get_news("!!bad!!") == []


def test_service_rate_cap_serves_empty_not_burn():
    calls = []
    service = ResearchService(
        news_fetcher=lambda t: calls.append(t) or [],
        max_calls_per_minute=1, clock=lambda: 500.0)
    service.get_news("AAPL")
    service.get_news("NVDA")  # cap hit: no second provider call
    assert calls == ["AAPL"]


def test_fundamentals_snapshot_cache_only_subset():
    profile = {"longName": "Apple", "marketCap": 3e12, "trailingPE": 30,
               "profileFetchedAt": "2026-12-01", "secretExtra": "x"}
    snap = fundamentals_snapshot("AAPL", profile_loader=lambda t: profile)
    assert snap["marketCap"] == 3e12
    assert "secretExtra" not in snap
    assert fundamentals_snapshot("ZZZZ", profile_loader=lambda t: {}) == {}


def test_journal_filter_and_redact():
    entries = [
        {"id": 2, "ticker": "NVDA", "note": "mine"},
        {"id": 1, "ticker": "AAPL", "note": "other"},
    ]
    mine = journal_entries_for_ticker("nvda", entries=entries)
    assert [e["id"] for e in mine] == [2]
    redacted = journal_entries_for_ticker(
        "NVDA", entries=entries, redact=True)
    assert redacted[0]["note"] == ""
    assert entries[0]["note"] == "mine"  # original untouched


def test_exposure_summary_filters_ticker():
    portfolio = [SimpleNamespace(ticker="NVDA", shares=10, buy_price=100),
                 SimpleNamespace(ticker="AAPL", shares=5, buy_price=200)]
    paper = [SimpleNamespace(ticker="NVDA", quantity=3, average_cost=110)]
    summary = exposure_summary(
        "NVDA", portfolio_positions=portfolio, paper_positions=paper)
    assert summary["portfolio"]["quantity"] == 10
    assert summary["paper"]["average_cost"] == 110
    empty = exposure_summary(
        "MSFT", portfolio_positions=portfolio, paper_positions=paper)
    assert empty == {"portfolio": None, "paper": None}


class _CountingService:
    def __init__(self):
        self.calls = []

    def get_news(self, ticker):
        self.calls.append("news")
        return parse_company_news(NEWS_PAYLOAD)

    def get_earnings(self, ticker):
        self.calls.append("earnings")
        return None

    def get_analyst_trend(self, ticker):
        self.calls.append("analyst")
        return None

    def get_filings(self, ticker):
        self.calls.append("filings")
        return []


def test_panel_demo_zero_provider_calls():
    service = _CountingService()
    data = build_research_data(
        "NVDA", mode="demo", service=service,
        fundamentals_loader=lambda t: {"marketCap": 1},
        journal_loader=lambda t, redact=False: [{"id": 1, "note": ""}],
        exposure_loader=lambda t: {"portfolio": {"quantity": 1},
                                   "paper": None},
    )
    assert service.calls == []
    assert data["news"] == [] and data["earnings"] is None
    assert data["exposure"] == {"portfolio": None, "paper": None}
    assert data["fundamentals"] == {"marketCap": 1}
    assert data["journal"] and data["sec_browse_url"]


def test_panel_unconfigured_zero_provider_calls():
    service = _CountingService()
    data = build_research_data(
        "NVDA", mode="unconfigured", service=service,
        fundamentals_loader=lambda t: {},
        journal_loader=lambda t, redact=False: [],
        exposure_loader=lambda t: {"portfolio": None, "paper": None},
    )
    assert service.calls == []
    assert data["owner"] is False


def test_panel_owner_fetches_all_sections():
    service = _CountingService()
    data = build_research_data(
        "NVDA", mode="owner", service=service,
        fundamentals_loader=lambda t: {},
        journal_loader=lambda t, redact=False: [],
        exposure_loader=lambda t: {"portfolio": {"quantity": 2},
                                   "paper": None},
    )
    assert service.calls == ["news", "earnings", "analyst", "filings"]
    assert len(data["news"]) == 2
    assert data["exposure"]["portfolio"]["quantity"] == 2
