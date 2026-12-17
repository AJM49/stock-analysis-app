from __future__ import annotations

import re
from datetime import date, timedelta

from learn.glossary import GLOSSARY, get_term, search_glossary, term_of_the_day
from ui.glossary_panel import learn_link_markdown

REQUIRED_SLUGS = {
    "rsi", "macd", "moving-average", "sharpe-ratio", "sortino-ratio",
    "drawdown", "beta", "alpha", "pe-ratio", "eps", "free-cash-flow",
    "dividend-yield", "market-cap", "volatility", "backtest",
    "walk-forward", "slippage", "position-sizing", "stop-loss",
    "diversification", "correlation", "earnings", "guidance",
    "stock-split", "short-selling", "margin", "options-basics", "etf",
    "index", "sector-rotation", "support-and-resistance", "breakout",
    "momentum", "mean-reversion", "fundamental-vs-technical", "sec-10k",
    "sec-10q", "sec-8k", "insider-trading", "analyst-consensus",
    "price-target", "revenue", "gross-margin", "debt-to-equity", "roe",
    "peg-ratio", "candlestick", "volume", "liquidity", "bid-ask-spread",
    "limit-vs-market-order",
}

BANNED_PHRASES = [
    "guaranteed", "will profit", "should buy", "should sell",
    "can't lose", "risk-free profit",
]

SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
TERMS_URL_RE = re.compile(
    r"^https://www\.investopedia\.com/terms/[a-z]/[a-z0-9-]+\.asp$"
)
SEARCH_URL_RE = re.compile(r"^https://www\.investopedia\.com/search\?q=.+$")


def test_glossary_covers_required_terms() -> None:
    assert len(GLOSSARY) >= 50
    assert REQUIRED_SLUGS.issubset({term.slug for term in GLOSSARY})


def test_slugs_unique_and_well_formed() -> None:
    slugs = [term.slug for term in GLOSSARY]
    assert len(slugs) == len(set(slugs))
    for slug in slugs:
        assert SLUG_RE.match(slug), slug


def test_every_term_has_complete_schema() -> None:
    for term in GLOSSARY:
        assert term.term.strip(), term.slug
        assert term.category.strip(), term.slug
        assert len(term.definition.strip()) > 60, term.slug
        assert len(term.in_this_app.strip()) > 30, term.slug


def test_no_promise_language() -> None:
    for term in GLOSSARY:
        text = f"{term.term} {term.definition} {term.in_this_app}".lower()
        for phrase in BANNED_PHRASES:
            assert phrase not in text, (term.slug, phrase)


def test_investopedia_links_well_formed() -> None:
    for term in GLOSSARY:
        url = term.investopedia_url
        if term.investopedia_path:
            assert TERMS_URL_RE.match(url), (term.slug, url)
            assert term.investopedia_path[1] == "/"
        else:
            assert SEARCH_URL_RE.match(url), (term.slug, url)


def test_uncertain_terms_use_search_not_guessed_slug() -> None:
    for slug in ("drawdown", "walk-forward", "guidance", "sec-10k",
                 "analyst-consensus", "price-target", "sector-rotation"):
        term = get_term(slug)
        assert term is not None
        assert term.investopedia_path is None
        assert "/search?q=" in term.investopedia_url


def test_get_term() -> None:
    assert get_term("rsi").term.startswith("RSI")
    assert get_term("does-not-exist") is None


def test_search_empty_returns_all_in_order() -> None:
    assert search_glossary("") == list(GLOSSARY)
    assert search_glossary("   ") == list(GLOSSARY)


def test_search_matches_term_definition_and_category() -> None:
    assert search_glossary("RSI")[0].slug == "rsi"
    assert "free-cash-flow" in [t.slug for t in search_glossary("cash flow")]
    risk = search_glossary("risk and performance")
    assert risk and all(t.category == "Risk and performance" for t in risk)


def test_search_all_words_must_match() -> None:
    assert search_glossary("rsi nonexistentword") == []
    assert search_glossary("zzzqqq") == []


def test_term_of_the_day_deterministic() -> None:
    day = date(2026, 12, 17)
    assert term_of_the_day(day) is term_of_the_day(day)
    assert term_of_the_day(day) in GLOSSARY
    # Consecutive days advance by one slot (wrapping), never repeat early.
    seen = {term_of_the_day(day + timedelta(days=i)).slug
            for i in range(len(GLOSSARY))}
    assert seen == {term.slug for term in GLOSSARY}


def test_learn_link_markdown() -> None:
    link = learn_link_markdown("sharpe-ratio")
    assert link.startswith("[? Sharpe Ratio](https://www.investopedia.com/")
    assert learn_link_markdown("drawdown", label="? Learn more").startswith(
        "[? Learn more](https://www.investopedia.com/search?q="
    )
    assert learn_link_markdown("does-not-exist") == ""
    assert learn_link_markdown("") == ""
