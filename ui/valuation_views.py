"""Research-facing valuation display, separate from scoring logic."""
from __future__ import annotations

from datetime import UTC, date, datetime
from math import isfinite

import streamlit as st

from valuation.engine import ValuationInputs, calculate_valuation
from valuation.integration import CachedValuationResult, calculate_cached_valuation
from valuation.sec_cash_flow import AAPL_TICKER, CashFlowSnapshot, filing_url
from valuation.sec_eps import FiledDilutedEPS


def _format_timestamp(timestamp: datetime | None) -> str:
    if timestamp is None:
        return "Unavailable"
    utc_timestamp = (
        timestamp.replace(tzinfo=UTC)
        if timestamp.tzinfo is None
        else timestamp.astimezone(UTC)
    )
    return utc_timestamp.strftime("%Y-%m-%d %H:%M UTC")


def _format_pe(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.2f}x"


def _format_fcf_yield(value: float | None) -> str:
    return "N/A" if value is None else f"{value * 100:.2f}%"


def render_valuation_result(
    result: CachedValuationResult,
    *,
    price: float | None = None,
    price_date: date | None = None,
    sec_cash_flow: CashFlowSnapshot | None = None,
    sec_eps: FiledDilutedEPS | None = None,
) -> None:
    """Show computed ratios and explicit limitations; never infer missing values."""
    st.subheader("Valuation Research")
    st.caption("Descriptive ratios only. No investment score or recommendation.")

    pe = result.valuation.pe_ratio if result.valuation else None
    fcf_yield = result.valuation.free_cash_flow_yield if result.valuation else None
    has_sec_eps = (
        result.ticker == AAPL_TICKER
        and sec_eps is not None and price is not None and price_date is not None
        and sec_eps.usable_on(price_date)
    )
    if has_sec_eps:
        pe = calculate_valuation(ValuationInputs(
            ticker=result.ticker, price=price, earnings_per_share=sec_eps.diluted_eps,
        )).pe_ratio
        if pe is not None and not isfinite(pe):
            pe = None
    has_sec_yield = (
        result.ticker == AAPL_TICKER
        and sec_cash_flow is not None and price is not None and price_date is not None
        and sec_cash_flow.usable_on(price_date)
    )
    if has_sec_yield:
        fcf_yield = calculate_valuation(ValuationInputs(
            ticker=result.ticker, price=price, free_cash_flow=sec_cash_flow.free_cash_flow,
            shares_outstanding=sec_cash_flow.shares,
        )).free_cash_flow_yield
    left, right = st.columns(2)
    left.metric("Calculated trailing P/E", _format_pe(pe))
    right.metric("Free cash flow yield", _format_fcf_yield(fcf_yield))

    if has_sec_eps:
        st.markdown(
            f"P/E source: [Apple SEC filing]({filing_url(sec_eps.accession)}). "
            f"Reported diluted EPS: ${sec_eps.diluted_eps:,.2f} for the fiscal year ended "
            f"{sec_eps.period_end}. Filed {sec_eps.filed}. Close date: {price_date}."
        )
        st.caption("AAPL pilot: full-year basis only. It does not roll interim EPS forward.")
        if pe is None:
            st.warning("P/E unavailable: the filed diluted earnings do not produce a usable ratio.")
    if has_sec_yield:
        st.caption(
            f"SEC EDGAR cash flow: 12 months ended {sec_cash_flow.period_end} | "
            f"Price date: {price_date} | Shares date: {sec_cash_flow.shares_date}."
        )
        if sec_cash_flow.from_cache:
            st.caption("SEC cash-flow snapshot stored in Neon.")
            if sec_cash_flow.imported_at is not None:
                st.caption(f"Last successful SEC import: {_format_timestamp(sec_cash_flow.imported_at)}.")
        else:
            st.caption("Using the verified SEC filing snapshot bundled with this release.")
        st.caption(
            f"Operating cash flow: ${sec_cash_flow.operating_cash_flow / 1e9:,.3f}B | "
            f"Capital spending (PP&E): ${sec_cash_flow.capital_spending / 1e9:,.3f}B | "
            f"Free cash flow: ${sec_cash_flow.free_cash_flow / 1e9:,.3f}B."
        )
        links = ", ".join(
            f"[{accession}]({filing_url(accession)})" for accession in sec_cash_flow.accessions
        )
        st.markdown(f"SEC filings: {links}. Market cap is estimated from the dated close and reported shares.")
    elif price_date is not None:
        st.caption("SEC cash flow yield is an AAPL pilot. It requires a recent, date-matched filing.")

    if not has_sec_eps:
        st.caption(f"Fundamentals source: {result.profile_source or 'Unavailable'}")
        st.caption(f"Profile cache fetched: {_format_timestamp(result.profile_fetched_at)}")
    st.caption(
        "Price input: latest available daily close from the selected history. "
        "See Data Confidence for the source and trading date. Not a real-time quote."
    )
    if not has_sec_eps:
        st.caption(
            "Profile cache age is checked against a seven-day limit. "
            "This does not establish the reporting period or recency of EPS."
        )
    for warning in result.warnings:
        if has_sec_yield:
            if warning.startswith("FCF yield unavailable:"):
                continue
            if "profile is stale" in warning.lower():
                warning = "P/E unavailable: the company overview cache is stale."
        st.warning(warning)


def render_cached_valuation_research(
    ticker: str,
    price: float,
    *,
    price_date: date | None = None,
    sec_cash_flow: CashFlowSnapshot | None = None,
    sec_eps: FiledDilutedEPS | None = None,
) -> None:
    """Prefer compatible AAPL SEC earnings; otherwise use cached profiles."""
    if ticker == AAPL_TICKER and price_date is not None and sec_eps is not None and sec_eps.usable_on(price_date):
        result = CachedValuationResult(ticker, None, None, None, ())
        render_valuation_result(result, price=price, price_date=price_date,
                                sec_cash_flow=sec_cash_flow, sec_eps=sec_eps)
        return
    try:
        result = calculate_cached_valuation(ticker, price)
    except Exception:
        result = CachedValuationResult(
            ticker, None, None, None, ("Valuation unavailable for P/E: company profile lookup or calculation failed.",)
        )
    render_valuation_result(result, price=price, price_date=price_date, sec_cash_flow=sec_cash_flow)


def render_valuation_unavailable(reason: str | None = None) -> None:
    """Show missing-price state without fetching fundamentals."""
    st.subheader("Valuation Research")
    st.caption("Descriptive ratios only. No investment score or recommendation.")

    left, right = st.columns(2)
    left.metric("Calculated trailing P/E", "N/A")
    right.metric("Free cash flow yield", "N/A")

    st.warning(
        f"Valuation unavailable: {reason or 'a valid market price is required.'} "
        "No valuation calculation or fundamentals lookup was performed."
    )
