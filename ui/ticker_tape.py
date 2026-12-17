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
"""
from __future__ import annotations

from math import isfinite
from typing import Any, Callable

import streamlit as st

from core.market_clock import market_state
from ui.live_quotes import fetch_quotes, quotes_allowed

DEFAULT_SYMBOLS = ("SPCX", "AMZN", "AAPL", "ANT")
MAX_SYMBOLS = 20
TAPE_COLUMNS = 5

STATE_LABELS = {
    "open": "market open · updates every 10s · may be delayed",
    "pre": "pre-market · updates every 10s · may be delayed",
    "after": "after hours · updates every 10s · may be delayed",
    "closed": "market closed · last close",
}


def select_symbols(watchlist: Any = None) -> list[str]:
    """Defaults first (always present), then watchlist, deduped, capped."""
    symbols: list[str] = []
    for raw in list(DEFAULT_SYMBOLS) + list(watchlist or []):
        symbol = str(raw or "").strip().upper()
        if symbol and symbol not in symbols:
            symbols.append(symbol)
        if len(symbols) >= MAX_SYMBOLS:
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


def build_tape_data(
    symbols: list[str],
    *,
    state: str | None = None,
    mode: str | None = None,
    fetcher: Callable[[list[str]], dict[str, Any]] | None = None,
    last_close_reader: Callable[[list[str]], dict[str, tuple]] | None = None,
) -> tuple[list[dict[str, str]], str]:
    """(cells, caption). Closed market: zero provider calls.

    Open/pre/after: one batched fetch_quotes call (TTL cache inside
    quote_service); symbols without a quote fall back to last close.
    """
    state = state or market_state()
    caption = f"Ticker tape · {STATE_LABELS.get(state, state)}"
    reader = last_close_reader or _default_last_closes

    if state == "closed":
        closes = reader(symbols)
        return [
            format_cell(s, *closes.get(s, (None, None))) for s in symbols
        ], caption

    quotes = fetch_quotes(symbols, mode=mode, fetcher=fetcher)
    missing = [s for s in symbols if quotes.get(s) is None]
    closes = reader(missing) if missing else {}
    cells = []
    for symbol in symbols:
        quote = quotes.get(symbol)
        if quote is not None:
            cells.append(format_cell(
                symbol, getattr(quote, "price", None),
                getattr(quote, "change_pct", None),
            ))
        else:
            cells.append(format_cell(symbol, *closes.get(symbol, (None, None))))
    return cells, caption


def _watchlist_symbols() -> list[str]:
    try:
        from database import get_watchlist

        return [str(item.ticker) for item in get_watchlist() or []]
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
    _tape_fragment(tuple(select_symbols(_watchlist_symbols())))
    return True
