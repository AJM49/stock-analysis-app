"""Ticker tape (Phase 2A polling).

Ambient live prices at the top of the dashboard: a static grid that
updates in place every 10s via st.fragment — no marquee animation
(reduced-motion friendly), no full-page rerun.

Access policy: owner-only, same as the rest of the quote plane.
Demo/unconfigured runs render NO tape at all (cleanest: nothing to
label, zero provider calls, no quota spent on visitors).

Market closed: tape pauses on last closes from the bars cache with a
"market closed" label and makes zero provider calls. Pre/after
sessions fetch quotes and are labeled as such. Quote failures degrade
per-symbol to last close; the tape never breaks the page.

Trim (owner photo Dec 17: 20-cell board, dead names showing dashes):
display caps at MAX_SYMBOLS=10. Priority is defaults
(SPCX/AMZN/AAPL/ANT), then portfolio holdings, then watchlist.
Candidates are fetched in tranches from a wider pool; symbols with
neither a usable quote nor a cached last close are hidden (no dash
cells) and later candidates backfill the grid. Tranche fetching keeps
provider calls near the display count instead of the pool size.
"""
from __future__ import annotations

from math import isfinite
from typing import Any, Callable

import streamlit as st

from core.market_clock import market_state
from ui.live_quotes import fetch_quotes, quotes_allowed

DEFAULT_SYMBOLS = ("SPCX", "AMZN", "AAPL", "ANT")
MAX_SYMBOLS = 10          # display cap: cells actually rendered
CANDIDATE_MAX = 30        # wider priority pool dead names backfill from
FIRST_TRANCHE = 12        # display cap + slack for a couple of dead names
NEXT_TRANCHE = 6
TAPE_COLUMNS = 5

STATE_LABELS = {
    "open": "market open · updates every 10s · may be delayed",
    "pre": "pre-market · updates every 10s · may be delayed",
    "after": "after hours · updates every 10s · may be delayed",
    "closed": "market closed · last close",
}


def select_symbols(watchlist: Any = None,
                   portfolio: Any = None) -> list[str]:
    """Candidate pool in priority order, deduped, capped at CANDIDATE_MAX.

    Defaults first, then portfolio holdings, then watchlist. This is
    the pool build_tape_data trims to MAX_SYMBOLS displayable cells.
    """
    symbols: list[str] = []
    ordered = (list(DEFAULT_SYMBOLS) + list(portfolio or [])
               + list(watchlist or []))
    for raw in ordered:
        symbol = str(raw or "").strip().upper()
        if symbol and symbol not in symbols:
            symbols.append(symbol)
        if len(symbols) >= CANDIDATE_MAX:
            break
    return symbols


def _pct_color(change_pct: float | None) -> str:
    if change_pct is None or not isfinite(change_pct) or change_pct == 0:
        return "gray"
    return "green" if change_pct > 0 else "red"


def format_cell(symbol: str, price: float | None,
                change_pct: float | None) -> dict[str, str]:
    """One tape cell: symbol, price text, signed pct text, color name."""
    price_text = (
        f"${float(price):,.2f}"
        if price is not None and isfinite(float(price)) and float(price) > 0
        else "—"
    )
    pct_text = (
        f"{float(change_pct):+.2f}%"
        if change_pct is not None and isfinite(float(change_pct))
        else "—"
    )
    return {
        "symbol": symbol,
        "price": price_text,
        "change_pct": pct_text,
        "color": _pct_color(change_pct),
    }


def last_close_from_rows(rows: Any) -> tuple[float | None, float | None]:
    """(last close, day % vs prior close) from cached bar rows."""
    closes = []
    for row in rows or []:
        value = getattr(row, "close_price", None)
        try:
            value = float(value)
        except (TypeError, ValueError):
            continue
        if isfinite(value) and value > 0:
            closes.append(value)
    if not closes:
        return None, None
    last = closes[-1]
    pct = (last / closes[-2] - 1) * 100 if len(closes) >= 2 else None
    return last, pct


def _default_last_closes(symbols: list[str]) -> dict[str, tuple]:
    from db.queries import get_cached_market_data

    result = {}
    for symbol in symbols:
        try:
            result[symbol] = last_close_from_rows(get_cached_market_data(symbol))
        except Exception:
            result[symbol] = (None, None)
    return result


def _displayable(price: Any) -> bool:
    try:
        value = float(price)
    except (TypeError, ValueError):
        return False
    return isfinite(value) and value > 0


def _tranches(symbols: list[str]):
    """Yield candidate tranches: FIRST_TRANCHE, then NEXT_TRANCHE each."""
    index = 0
    size = FIRST_TRANCHE
    while index < len(symbols):
        yield symbols[index:index + size]
        index += size
        size = NEXT_TRANCHE


def build_tape_data(
    symbols: list[str],
    *,
    state: str | None = None,
    mode: str | None = None,
    fetcher: Callable[[list[str]], dict[str, Any]] | None = None,
    last_close_reader: Callable[[list[str]], dict[str, tuple]] | None = None,
) -> tuple[list[dict[str, str]], str]:
    """(cells, caption): at most MAX_SYMBOLS displayable cells.

    Symbols are candidates in priority order. A symbol is displayable
    with a usable quote price or a cached last close; dead symbols
    (neither) are hidden and later candidates backfill. Fetching is
    tranched so provider calls stay near the display count. Closed
    market: zero provider calls, last closes only.
    """
    state = state or market_state()
    caption = f"Ticker tape · {STATE_LABELS.get(state, state)}"
    reader = last_close_reader or _default_last_closes
    cells: list[dict[str, str]] = []

    for tranche in _tranches(list(symbols or [])):
        if len(cells) >= MAX_SYMBOLS:
            break
        if state == "closed":
            quotes: dict[str, Any] = {}
        else:
            quotes = fetch_quotes(tranche, mode=mode, fetcher=fetcher)
        need_close = [
            s for s in tranche
            if not _displayable(getattr(quotes.get(s), "price", None))
        ]
        closes = reader(need_close) if need_close else {}
        for symbol in tranche:
            if len(cells) >= MAX_SYMBOLS:
                break
            quote = quotes.get(symbol)
            if quote is not None and _displayable(getattr(quote, "price", None)):
                cells.append(format_cell(
                    symbol, quote.price, getattr(quote, "change_pct", None),
                ))
                continue
            price, pct = closes.get(symbol, (None, None))
            if _displayable(price):
                cells.append(format_cell(symbol, price, pct))
            # else: dead symbol — hidden, no dash cell
    return cells, caption


def _watchlist_symbols() -> list[str]:
    try:
        from database import get_watchlist

        return [str(item.ticker) for item in get_watchlist() or []]
    except Exception:
        return []


def _portfolio_symbols() -> list[str]:
    try:
        from database import get_portfolio_positions

        return [str(item.ticker) for item in get_portfolio_positions() or []]
    except Exception:
        return []


@st.fragment(run_every="10s")
def _tape_fragment(symbols: tuple[str, ...]) -> None:
    try:
        cells, caption = build_tape_data(list(symbols), mode="owner")
    except Exception:
        return  # tape must never break the page
    st.caption(caption)
    for start in range(0, len(cells), TAPE_COLUMNS):
        row = cells[start:start + TAPE_COLUMNS]
        for column, cell in zip(st.columns(TAPE_COLUMNS), row):
            column.markdown(
                f"**{cell['symbol']}** {cell['price']}  \n"
                f":{cell['color']}[{cell['change_pct']}]"
            )


def render_ticker_tape(mode: str | None = None) -> bool:
    """Render the tape for a verified owner; no-op otherwise."""
    if not quotes_allowed(mode):
        return False
    _tape_fragment(tuple(select_symbols(
        _watchlist_symbols(), portfolio=_portfolio_symbols())))
    return True
