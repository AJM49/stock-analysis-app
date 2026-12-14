from __future__ import annotations

from datetime import date

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.research_journal import (
    delete_entry,
    extract_journal_metrics,
    list_entries,
    save_entry,
)


@pytest.fixture
def journal_factory(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'journal.db'}",
        connect_args={"check_same_thread": False},
    )
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    yield factory
    engine.dispose()


def _save(factory, ticker="AAPL", note="first", **overrides):
    kwargs = dict(
        ticker=ticker,
        period="1y",
        strategy_name="MA Crossover",
        params={"short_window": 20, "long_window": 60},
        metrics={"total_return_pct": 12.5},
        note=note,
        data_source="cache",
        data_as_of=date(2026, 12, 11),
        session_factory=factory,
    )
    kwargs.update(overrides)
    return save_entry(**kwargs)


def test_save_list_round_trip(journal_factory):
    entry_id = _save(journal_factory)
    assert entry_id is not None

    entries = list_entries(session_factory=journal_factory)
    assert len(entries) == 1
    entry = entries[0]
    assert entry["id"] == entry_id
    assert entry["ticker"] == "AAPL"
    assert entry["params"] == {"short_window": 20, "long_window": 60}
    assert entry["metrics"]["total_return_pct"] == 12.5
    assert entry["note"] == "first"
    assert entry["data_source"] == "cache"
    assert entry["data_as_of"] == date(2026, 12, 11)
    assert entry["created_at"] is not None


def test_newest_first_and_limit(journal_factory):
    _save(journal_factory, ticker="AAPL", note="older")
    _save(journal_factory, ticker="MSFT", note="newer")

    entries = list_entries(session_factory=journal_factory)
    assert [e["ticker"] for e in entries] == ["MSFT", "AAPL"]
    assert len(list_entries(limit=1, session_factory=journal_factory)) == 1


def test_delete_entry(journal_factory):
    entry_id = _save(journal_factory)
    assert delete_entry(entry_id, session_factory=journal_factory) is True
    assert list_entries(session_factory=journal_factory) == []
    assert delete_entry(entry_id, session_factory=journal_factory) is False


def test_extract_metrics_filters_dataframes():
    result = {
        "total_return_pct": 10.0,
        "strategy_excess_vs_index_pct": -2.5,
        "number_of_trades": 7,
        "equity_curve": pd.DataFrame({"x": [1]}),
        "warnings": ["hi"],
        "sharpe_ratio": float("inf"),
        "win_rate_pct": None,
    }
    metrics = extract_journal_metrics(result)
    assert metrics["total_return_pct"] == 10.0
    assert metrics["strategy_excess_vs_index_pct"] == -2.5
    assert metrics["number_of_trades"] == 7.0
    assert metrics["sharpe_ratio"] is None
    assert "equity_curve" not in metrics
    assert "warnings" not in metrics
    assert "win_rate_pct" not in metrics


def test_save_failure_returns_none():
    def broken_factory():
        raise RuntimeError("db down")

    assert _save(broken_factory) is None
    assert list_entries(session_factory=broken_factory) == []
    assert delete_entry(1, session_factory=broken_factory) is False
