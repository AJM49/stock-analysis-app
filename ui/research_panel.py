"""Per-ticker research panel (Phase 3 Sprint 2), Research workspace.

One screen per selected ticker: news headlines, next earnings,
analyst trend, SEC filings, cached fundamentals, journal entries,
and portfolio/paper exposure.

Access policy (documented choice, same strictness as the quote
plane): provider sections (Finnhub news/earnings/analyst, EDGAR
filings fetch) and exposure are owner-only — they auto-fire on page
load, so auto-spending quota or showing holdings requires a
verified owner session. Demo/unconfigured visitors still get the
cached fundamentals snapshot, journal entries (notes redacted in
demo, per existing journal rules), and an EDGAR browse link, with
zero provider calls.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable

import streamlit as st

from core.market_clock import ET
from services import research_service as rs

HOUR_LABELS = {"bmo": "before market open", "amc": "after market close",
               "dmh": "during market hours"}


def research_allowed(mode: str | None = None) -> bool:
    """Only a verified owner session may spend research quota."""
    if mode is None:
        from ui.owner_access import access_mode

        mode = access_mode()
    return mode == "owner"


def build_research_data(
    ticker: str,
    *,
    mode: str | None = None,
    service: Any = None,
    fundamentals_loader: Callable[[str], dict] | None = None,
    journal_loader: Callable[..., list[dict]] | None = None,
    exposure_loader: Callable[[str], dict] | None = None,
) -> dict[str, Any]:
    """Assemble panel data; provider calls only in owner mode.

    Injectable loaders/service keep gating testable without network
    or a database. Never raises.
    """
    if mode is None:
        from ui.owner_access import access_mode

        mode = access_mode()
    owner = mode == "owner"
    service = service or rs._default_service
    fundamentals_loader = fundamentals_loader or rs.fundamentals_snapshot
    journal_loader = journal_loader or rs.journal_entries_for_ticker
    exposure_loader = exposure_loader or rs.exposure_summary

    def _safe(call, empty):
        try:
            return call()
        except Exception:
            return empty

    data: dict[str, Any] = {
        "ticker": ticker,
        "mode": mode,
        "owner": owner,
        "news": [],
        "earnings": None,
        "analyst": None,
        "filings": [],
        "sec_browse_url": rs.sec_browse_url(ticker),
        "fundamentals": _safe(lambda: fundamentals_loader(ticker), {}),
        "journal": _safe(
            lambda: journal_loader(ticker, redact=(mode == "demo")), []),
        "exposure": {"portfolio": None, "paper": None},
    }
    if owner:
        data["news"] = _safe(lambda: service.get_news(ticker), [])
        data["earnings"] = _safe(lambda: service.get_earnings(ticker), None)
        data["analyst"] = _safe(
            lambda: service.get_analyst_trend(ticker), None)
        data["filings"] = _safe(lambda: service.get_filings(ticker), [])
        data["exposure"] = _safe(
            lambda: exposure_loader(ticker),
            {"portfolio": None, "paper": None})
    return data


def _fmt_money(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if abs(number) >= 1e12:
        return f"${number / 1e12:,.2f}T"
    if abs(number) >= 1e9:
        return f"${number / 1e9:,.2f}B"
    if abs(number) >= 1e6:
        return f"${number / 1e6:,.2f}M"
    return f"${number:,.2f}"


def _fmt_number(value: Any, digits: int = 2) -> str:
    try:
        return f"{float(value):,.{digits}f}"
    except (TypeError, ValueError):
        return "—"


def _fmt_stamp(value: Any) -> str:
    if isinstance(value, datetime):
        stamp = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return stamp.astimezone(ET).strftime("%Y-%m-%d %I:%M %p ET")
    return str(value) if value else "—"


def render_research_panel(ticker: str) -> None:
    """Render the research panel; never breaks the dashboard."""
    try:
        data = build_research_data(ticker)
    except Exception:
        st.caption("Research panel unavailable right now.")
        return

    st.subheader(f"{ticker} research")
    if not data["owner"]:
        st.caption(
            "Demo view: cached fundamentals and saved journal runs only. "
            "News, earnings, analyst trend, filings, and exposure are "
            "owner-only so visitors cannot spend the shared data quota."
        )

    _render_fundamentals(data)
    if data["owner"]:
        _render_news(data)
        _render_earnings_analyst(data)
        _render_filings(data)
        _render_exposure(data)
    else:
        st.markdown(
            f"**SEC filings:** [Browse {ticker} on EDGAR]"
            f"({data['sec_browse_url']})"
        )
    _render_journal(data)


def _render_fundamentals(data: dict) -> None:
    st.markdown("**Fundamentals snapshot** (cached overview, no refresh)")
    profile = data["fundamentals"] or {}
    if not profile:
        st.caption(
            "No cached company overview yet. Use “Refresh company "
            "fundamentals” in the sidebar (owner) to load it."
        )
        return
    cols = st.columns(4)
    cols[0].metric("Market cap", _fmt_money(profile.get("marketCap")))
    cols[1].metric("P/E (trailing)", _fmt_number(profile.get("trailingPE")))
    cols[2].metric("EPS", _fmt_number(profile.get("eps")))
    cols[3].metric("Beta", _fmt_number(profile.get("beta")))
    cols = st.columns(4)
    cols[0].metric("Dividend yield",
                   _fmt_number(profile.get("dividendYield"), 4))
    cols[1].metric("52w high", _fmt_money(profile.get("fiftyTwoWeekHigh")))
    cols[2].metric("52w low", _fmt_money(profile.get("fiftyTwoWeekLow")))
    cols[3].metric("Sector", str(profile.get("sector") or "—"))
    st.caption(
        f"Source: {profile.get('source') or 'Alpha Vantage overview cache'}"
        f" · cached as of {_fmt_stamp(profile.get('profileFetchedAt'))}"
    )


def _render_news(data: dict) -> None:
    st.markdown("**Latest news** (headlines via Finnhub, cached 1h)")
    if not data["news"]:
        st.caption(
            "No headlines returned for the last "
            f"{rs.NEWS_WINDOW_DAYS} days (or Finnhub is unavailable)."
        )
        return
    for item in data["news"]:
        when = _fmt_stamp(item.published_at) if item.published_at else ""
        st.markdown(
            f"- [{item.headline}]({item.url}) — {item.source}"
            + (f" · {when}" if when else "")
        )


def _render_earnings_analyst(data: dict) -> None:
    cols = st.columns(2)
    with cols[0]:
        st.markdown("**Next earnings** (Finnhub calendar, cached 6h)")
        earnings = data["earnings"]
        if earnings is None:
            st.caption("No upcoming earnings date returned.")
        else:
            hour = HOUR_LABELS.get(earnings.hour or "", "")
            st.metric(
                "Earnings date",
                earnings.date.isoformat() + (f" · {hour}" if hour else ""),
            )
            st.caption(
                f"EPS estimate {_fmt_number(earnings.eps_estimate)} · "
                f"revenue estimate {_fmt_money(earnings.revenue_estimate)}"
            )
    with cols[1]:
        st.markdown("**Analyst trend** (Finnhub, cached 6h)")
        trend = data["analyst"]
        if trend is None:
            st.caption("No analyst recommendation trend returned.")
        else:
            st.caption(
                f"{trend.period}: Strong buy {trend.strong_buy} · "
                f"Buy {trend.buy} · Hold {trend.hold} · "
                f"Sell {trend.sell} · Strong sell {trend.strong_sell} "
                f"({trend.total} analysts). Counts only — not advice."
            )


def _render_filings(data: dict) -> None:
    st.markdown("**Recent SEC filings** (EDGAR, cached 6h)")
    if not data["filings"]:
        st.caption(
            "No filing list fetched for this ticker (CIK not in the "
            "app's verified set, or EDGAR unavailable). "
            f"[Browse {data['ticker']} on EDGAR]({data['sec_browse_url']})"
        )
        return
    for filing in data["filings"]:
        filed = filing.filed_date.isoformat() if filing.filed_date else "—"
        label = filing.form + (
            f" — {filing.description}" if filing.description else "")
        st.markdown(f"- [{label}]({filing.url}) · filed {filed}")


def _render_exposure(data: dict) -> None:
    st.markdown("**Your exposure**")
    exposure = data["exposure"] or {}
    lines = []
    for name, key in (("Portfolio", "portfolio"), ("Paper", "paper")):
        row = exposure.get(key)
        if row:
            lines.append(
                f"{name}: {_fmt_number(row.get('quantity'), 4)} shares "
                f"@ avg cost {_fmt_money(row.get('average_cost'))}"
            )
    if lines:
        for line in lines:
            st.markdown(f"- {line}")
    else:
        st.caption("Not held in portfolio or paper account.")


def _render_journal(data: dict) -> None:
    st.markdown("**Research journal** (your saved runs for this ticker)")
    if data["mode"] == "demo":
        st.caption("Demo view: saved runs visible, owner notes hidden.")
    if not data["journal"]:
        st.info(
            "No saved journal runs for this ticker yet. Run a backtest "
            "and save it to start the track record."
        )
        return
    for entry in data["journal"]:
        metrics = entry.get("metrics") or {}
        created = entry.get("created_at")
        stamp = (created.strftime("%Y-%m-%d %H:%M")
                 if isinstance(created, datetime) else "—")
        st.markdown(
            f"- #{entry.get('id')} · {stamp} · "
            f"{entry.get('strategy_name', 'Strategy')} "
            f"({entry.get('period', '')}) · total return "
            f"{_fmt_number(metrics.get('total_return_pct'))}% · "
            f"Sharpe {_fmt_number(metrics.get('sharpe_ratio'))}"
            + (f" — {entry['note']}" if entry.get("note") else "")
        )
