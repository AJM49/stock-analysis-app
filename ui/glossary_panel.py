"""Glossary UI: searchable Learn workspace + contextual learn links.

Education only, no provider calls, no owner data — safe for demo visitors.
Definitions come from learn/glossary.py (own words); Investopedia is linked
for deeper reading, never scraped.
"""

from __future__ import annotations

import streamlit as st

from learn.glossary import GLOSSARY, get_term, search_glossary, term_of_the_day
from ui.learn_content import DISCLAIMER


def learn_link_markdown(slug: str, label: str | None = None) -> str:
    """Markdown for a contextual '?' learn link, or '' for unknown slugs."""
    term = get_term(slug)
    if term is None:
        return ""
    text = label or f"? {term.term}"
    return f"[{text}]({term.investopedia_url})"


def render_learn_links(slugs: list[str]) -> None:
    """One caption line of contextual learn links beside a metric block."""
    links = [learn_link_markdown(slug) for slug in slugs]
    links = [link for link in links if link]
    if links:
        st.caption("Learn: " + " · ".join(links))


def render_term_of_the_day() -> None:
    term = term_of_the_day()
    st.subheader("Term of the Day")
    st.markdown(f"**{term.term}** · {term.category}")
    st.write(term.definition)
    st.caption(f"In this app: {term.in_this_app}")
    st.markdown(f"[Read more on Investopedia]({term.investopedia_url})")


def render_glossary_workspace() -> None:
    st.subheader("Learn — Investing Glossary")
    st.caption(
        f"{len(GLOSSARY)} core terms in plain English, each with where to "
        "see it in this app and an Investopedia link for depth."
    )
    render_term_of_the_day()
    st.divider()

    query = st.text_input(
        "Search the glossary",
        key="glossary_search",
        placeholder="e.g. drawdown, cash flow, RSI",
    )
    results = search_glossary(query)
    if not results:
        st.info(f"No glossary terms match “{query}”. Try a shorter search.")
    else:
        st.caption(f"{len(results)} term(s)")
        for term in results:
            with st.expander(f"{term.term} · {term.category}"):
                st.write(term.definition)
                st.caption(f"In this app: {term.in_this_app}")
                st.markdown(
                    f"[Read more on Investopedia]({term.investopedia_url})"
                )
    st.divider()
    st.caption(DISCLAIMER)
