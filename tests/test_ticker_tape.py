"""Phase 2A ticker tape: selection, closed-market pause, formatting, gating."""
from types import SimpleNamespace

from ui.ticker_tape import (
    CANDIDATE_MAX,
    DEFAULT_SYMBOLS,
    MAX_SYMBOLS,
    build_tape_data,
    format_cell,
    last_close_from_rows,
    render_ticker_tape,
    select_symbols,
)


def _quote(price, pct):
    return SimpleNamespace(price=price, change_pct=pct)


def test_defaults_always_present_and_deduped():
    symbols = select_symbols(["aapl", "NVDA", " nvda ", "", None, "SPCX"])
    assert symbols[:4] == list(DEFAULT_SYMBOLS)
    assert symbols[4:] == ["NVDA"]
    assert len(symbols) == len(set(symbols))


def test_candidate_pool_cap_and_display_cap():
    symbols = select_symbols([f"T{i}" for i in range(50)])
    assert len(symbols) == CANDIDATE_MAX == 30
    assert MAX_SYMBOLS == 10
    assert symbols[:4] == list(DEFAULT_SYMBOLS)


def test_priority_defaults_then_portfolio_then_watchlist():
    symbols = select_symbols(
        watchlist=["W1", "NVDA", "W2"],
        portfolio=["nvda", "MSFT", "AAPL"],
    )
    assert symbols == ["SPCX", "AMZN", "AAPL", "ANT",
                       "NVDA", "MSFT", "W1", "W2"]


def test_display_caps_at_10():
    candidates = [f"T{i}" for i in range(30)]
    cells, _ = build_tape_data(
        candidates, state="open", mode="owner",
        fetcher=lambda t: {x: _quote(10.0, 1.0) for x in t},
        last_close_reader=lambda s: {},
    )
    assert [c["symbol"] for c in cells] == candidates[:10]


def test_dead_symbols_hidden_and_backfilled():
    # APPL/AWL/AXB/BOSH-style dead names: no quote, no cached close.
    candidates = (["SPCX", "APPL", "AMZN", "AWL", "AAPL", "AXB",
                   "ANT", "BOSH"] + [f"W{i}" for i in range(10)])
    live = {"SPCX", "AMZN", "AAPL", "ANT"} | {f"W{i}" for i in range(10)}
    cells, _ = build_tape_data(
        candidates, state="after", mode="owner",
        fetcher=lambda t: {x: _quote(10.0, 1.0) for x in t if x in live},
        last_close_reader=lambda s: {x: (None, None) for x in s},
    )
    shown = [c["symbol"] for c in cells]
    assert len(cells) == 10
    assert not ({"APPL", "AWL", "AXB", "BOSH"} & set(shown))
    assert all(c["price"] != "—" for c in cells)
    assert shown[:4] == ["SPCX", "AMZN", "AAPL", "ANT"]


def test_unusable_quote_price_falls_back_to_last_close():
    cells, _ = build_tape_data(
        ["SPCX", "DEAD"], state="open", mode="owner",
        fetcher=lambda t: {"SPCX": _quote(0, 0.0), "DEAD": _quote(None, None)},
        last_close_reader=lambda s: {"SPCX": (152.0, 3.0),
                                     "DEAD": (None, None)},
    )
    assert [c["symbol"] for c in cells] == ["SPCX"]
    assert cells[0]["price"] == "$152.00"


def test_tranche_fetching_limits_provider_calls():
    calls = []

    def fetcher(tickers):
        calls.append(list(tickers))
        return {t: _quote(10.0, 1.0) for t in tickers}

    candidates = [f"T{i}" for i in range(30)]
    cells, _ = build_tape_data(
        candidates, state="open", mode="owner", fetcher=fetcher,
        last_close_reader=lambda s: {},
    )
    assert len(cells) == 10
    # First tranche only (12) — pool tail never fetched.
    assert calls == [candidates[:12]]


def test_closed_dead_hidden_zero_calls_backfill():
    calls = []

    def fetcher(tickers):
        calls.append(tickers)
        return {}

    candidates = ["APPL"] + [f"T{i}" for i in range(15)]
    cells, caption = build_tape_data(
        candidates, state="closed", mode="owner", fetcher=fetcher,
        last_close_reader=lambda s: {
            x: ((10.0, 1.0) if x != "APPL" else (None, None)) for x in s},
    )
    assert calls == []
    assert "market closed" in caption
    assert [c["symbol"] for c in cells] == [f"T{i}" for i in range(10)]


def test_closed_market_zero_provider_calls_last_close():
    calls = []

    def fetcher(tickers):
        calls.append(tickers)
        return {t: _quote(1.0, 1.0) for t in tickers}

    cells, caption = build_tape_data(
        ["SPCX", "ANT"], state="closed", mode="owner", fetcher=fetcher,
        last_close_reader=lambda s: {"SPCX": (152.23, 3.41), "ANT": (139.21, 5.95)},
    )
    assert calls == []
    assert "market closed" in caption and "last close" in caption
    assert cells[0] == {"symbol": "SPCX", "price": "$152.23",
                        "change_pct": "+3.41%", "color": "green"}


def test_open_one_batched_call_and_fallback_to_last_close():
    calls = []

    def fetcher(tickers):
        calls.append(list(tickers))
        return {"SPCX": _quote(150.0, -1.5)}  # ANT missing -> fallback

    cells, caption = build_tape_data(
        ["SPCX", "ANT"], state="open", mode="owner", fetcher=fetcher,
        last_close_reader=lambda s: {"ANT": (139.21, 5.95)},
    )
    assert calls == [["SPCX", "ANT"]]
    assert "market open" in caption
    assert cells[0]["color"] == "red" and cells[0]["change_pct"] == "-1.50%"
    assert cells[1]["price"] == "$139.21" and cells[1]["color"] == "green"


def test_pre_and_after_labeled():
    for state, label in (("pre", "pre-market"), ("after", "after hours")):
        _, caption = build_tape_data(
            ["SPCX"], state=state, mode="owner",
            fetcher=lambda t: {"SPCX": _quote(1.0, 0.0)},
            last_close_reader=lambda s: {},
        )
        assert label in caption


def test_demo_and_unconfigured_render_no_tape():
    assert render_ticker_tape(mode="demo") is False
    assert render_ticker_tape(mode="unconfigured") is False


def test_format_cell_colors_and_missing():
    assert format_cell("X", 10, 0)["color"] == "gray"
    assert format_cell("X", None, None) == {
        "symbol": "X", "price": "—", "change_pct": "—", "color": "gray"}
    assert format_cell("X", 1234.5, 2)["price"] == "$1,234.50"


def test_last_close_from_rows_day_pct():
    rows = [SimpleNamespace(close_price=100.0),
            SimpleNamespace(close_price=None),
            SimpleNamespace(close_price=110.0)]
    last, pct = last_close_from_rows(rows)
    assert last == 110.0 and abs(pct - 10.0) < 1e-9
    assert last_close_from_rows([]) == (None, None)
    assert last_close_from_rows([SimpleNamespace(close_price=5.0)]) == (5.0, None)
