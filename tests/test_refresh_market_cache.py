"""Tests for the quota-aware nightly cache refresh script.

Hermetic: queue/prune logic is pure; refresh runs against stubbed
fetch/save; the CLI dry-run runs against a temp SQLite database.
"""
from datetime import date, timedelta

import pandas as pd
import pytest

from scripts.refresh_market_cache import (
    build_refresh_queue,
    main,
    run_refresh,
    select_prune_candidates,
)

TODAY = date(2026, 12, 12)


def _summary(*rows):
    return [
        {"ticker": ticker, "row_count": rows_count, "newest_date": newest}
        for ticker, rows_count, newest in rows
    ]


def test_queue_priority_portfolio_watchlist_then_stalest():
    summary = _summary(
        ("OLD", 100, TODAY - timedelta(days=120)),
        ("MID", 100, TODAY - timedelta(days=30)),
        ("HELD", 100, TODAY - timedelta(days=10)),
        ("WATCHED", 100, TODAY - timedelta(days=60)),
    )
    queue, skipped = build_refresh_queue(
        summary, ["HELD"], ["WATCHED"], today=TODAY
    )
    assert queue == ["HELD", "WATCHED", "OLD", "MID"]
    assert skipped == []


def test_queue_skips_fresh_and_seeds_missing_priority_tickers():
    summary = _summary(
        ("FRESH", 100, TODAY - timedelta(days=1)),
        ("STALE", 100, TODAY - timedelta(days=40)),
    )
    queue, skipped = build_refresh_queue(
        summary, ["FRESH", "NEWCO"], [], today=TODAY
    )
    assert skipped == ["FRESH"]
    assert queue == ["NEWCO", "STALE"]


def test_queue_dedupes_across_priority_tiers():
    summary = _summary(("AAPL", 100, TODAY - timedelta(days=90)))
    queue, _ = build_refresh_queue(summary, ["AAPL"], ["AAPL"], today=TODAY)
    assert queue == ["AAPL"]


def _ok_fetch(calls):
    def fetch(symbol):
        calls.append(symbol)
        return pd.DataFrame({"Date": [TODAY], "Close": [100.0]}), None
    return fetch


def test_budget_enforced():
    calls, saved = [], []
    result = run_refresh(
        ["A", "B", "C", "D"],
        budget=2,
        fetch_fn=_ok_fetch(calls),
        save_fn=lambda s, h: saved.append(s) or (True, "ok"),
    )
    assert calls == ["A", "B"]
    assert result["refreshed"] == ["A", "B"]
    assert result["remaining"] == ["C", "D"]
    assert result["requests_made"] == 2
    assert not result["quota_stopped"]


def test_quota_error_stops_immediately():
    calls = []

    def fetch(symbol):
        calls.append(symbol)
        if symbol == "B":
            return pd.DataFrame(), (
                "Our standard API rate limit is 25 requests per day. "
                "Please subscribe to a premium plan."
            )
        return pd.DataFrame({"Date": [TODAY], "Close": [1.0]}), None

    result = run_refresh(
        ["A", "B", "C"],
        budget=20,
        fetch_fn=fetch,
        save_fn=lambda s, h: (True, "ok"),
    )
    assert calls == ["A", "B"]  # C never attempted
    assert result["quota_stopped"]
    assert result["refreshed"] == ["A"]
    assert result["remaining"] == ["B", "C"]


def test_non_quota_error_recorded_and_continues():
    def fetch(symbol):
        if symbol == "A":
            return pd.DataFrame(), "Market data request timed out for A"
        return pd.DataFrame({"Date": [TODAY], "Close": [1.0]}), None

    result = run_refresh(
        ["A", "B"], budget=20, fetch_fn=fetch,
        save_fn=lambda s, h: (True, "ok"),
    )
    assert result["refreshed"] == ["B"]
    assert result["errors"][0][0] == "A"
    assert not result["quota_stopped"]


def test_prune_protects_portfolio_and_watchlist():
    summary = _summary(
        ("HELD", 100, TODAY - timedelta(days=200)),
        ("WATCHED", 100, TODAY - timedelta(days=200)),
        ("ANCIENT", 100, TODAY - timedelta(days=200)),
        ("RECENT", 100, TODAY - timedelta(days=10)),
    )
    candidates = select_prune_candidates(
        summary, ["HELD"], ["WATCHED"], today=TODAY, prune_stale_days=90
    )
    assert [c["ticker"] for c in candidates] == ["ANCIENT"]


@pytest.fixture()
def temp_db(tmp_path, monkeypatch):
    """Point the database shim at a temp SQLite file with seed rows."""
    import database
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(f"sqlite:///{tmp_path}/test.db")
    database.Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    # db.queries resolves its own names; the shim forwards assignments,
    # but set them explicitly to be safe.
    import db.queries as queries
    monkeypatch.setattr(queries, "engine", engine, raising=False)
    monkeypatch.setattr(queries, "SessionLocal", session_factory, raising=False)

    session = session_factory()
    session.add(database.PortfolioPosition(ticker="HELD", shares=1, buy_price=10.0))
    session.add(database.WatchlistStock(ticker="WATCHED"))
    for ticker, newest in [
        ("HELD", TODAY - timedelta(days=100)),
        ("ANCIENT", TODAY - timedelta(days=200)),
        ("FRESH", TODAY - timedelta(days=1)),
    ]:
        session.add(database.MarketDataCache(
            ticker=ticker, price_date=newest, close_price=10.0,
        ))
    session.commit()
    session.close()
    return database


def test_cli_dry_run_makes_no_writes(temp_db, capsys):
    exit_code = main(["--dry-run", "--prune-stale-days", "90"])
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "DRY RUN" in out
    assert "ANCIENT" in out  # prune candidate reported
    # Nothing deleted, nothing refreshed.
    summary = temp_db.get_market_data_cache_summary()
    assert {row["ticker"] for row in summary} == {"HELD", "ANCIENT", "FRESH"}


def test_cli_prune_deletes_only_unprotected_stale(temp_db, monkeypatch):
    # Stub the provider so the refresh phase makes no network calls.
    import services.market_data_service as service
    monkeypatch.setattr(
        service, "fetch_alpha_vantage_daily_data",
        lambda symbol: (pd.DataFrame(
            {"Date": [TODAY], "Open": [1.0], "High": [1.0], "Low": [1.0],
             "Close": [1.0], "Volume": [10]}), None),
    )
    exit_code = main(["--prune-stale-days", "90", "--budget", "5"])
    assert exit_code == 0
    summary = temp_db.get_market_data_cache_summary()
    tickers = {row["ticker"] for row in summary}
    assert "ANCIENT" not in tickers      # pruned
    assert "HELD" in tickers             # protected + refreshed
    assert "FRESH" in tickers            # untouched


def test_env_fallback_for_api_key(monkeypatch):
    import services.market_data_service as service
    monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", "env-probe-key")
    # No st.secrets in the test runtime, so the env fallback must win.
    assert service.get_alpha_vantage_key() == "env-probe-key"
