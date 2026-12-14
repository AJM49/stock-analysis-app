from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.audit_log import list_audit, record_audit
from services.research_journal import (
    delete_entry,
    list_entries,
    redact_entries,
    save_entry,
)


@pytest.fixture
def factory(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'audit.db'}",
        connect_args={"check_same_thread": False},
    )
    yield sessionmaker(bind=engine, autoflush=False, autocommit=False)
    engine.dispose()


def _save(factory, **overrides):
    kwargs = dict(
        ticker="AAPL",
        period="1y",
        strategy_name="MA Crossover",
        params={"short_window": 20, "long_window": 60},
        metrics={"total_return_pct": 12.5},
        note="owner secret note",
        session_factory=factory,
    )
    kwargs.update(overrides)
    return save_entry(**kwargs)


def test_audit_record_list_round_trip(factory):
    assert record_audit(
        "journal.save", actor="owner",
        details={"entry_id": 1}, session_factory=factory,
    )
    assert record_audit(
        "journal.delete", actor="demo",
        details={"entry_id": 2}, session_factory=factory,
    )
    rows = list_audit(session_factory=factory)
    assert [r["action"] for r in rows] == ["journal.delete", "journal.save"]
    assert rows[1]["actor"] == "owner"
    assert rows[1]["details"] == {"entry_id": 1}


def test_audit_unknown_actor_coerced_and_failure_safe(factory):
    assert record_audit("x", actor="hacker", session_factory=factory)
    assert list_audit(session_factory=factory)[0]["actor"] == "system"

    def broken():
        raise RuntimeError("db down")

    assert record_audit("x", session_factory=broken) is False
    assert list_audit(session_factory=broken) == []


def test_journal_save_and_delete_write_audit(factory):
    entry_id = _save(factory)
    assert entry_id is not None
    assert delete_entry(entry_id, session_factory=factory) is True

    rows = list_audit(session_factory=factory)
    assert [r["action"] for r in rows] == ["journal.delete", "journal.save"]
    assert rows[1]["details"]["entry_id"] == entry_id
    assert rows[1]["details"]["ticker"] == "AAPL"


def test_audit_failure_never_blocks_journal(factory):
    def broken_recorder(action, actor, details):
        raise RuntimeError("audit down")

    entry_id = _save(factory, audit_recorder=broken_recorder)
    assert entry_id is not None
    assert len(list_entries(session_factory=factory)) == 1
    assert delete_entry(
        entry_id, session_factory=factory,
        audit_recorder=broken_recorder,
    ) is True


def test_redact_entries_hides_notes_only():
    entries = [
        {"id": 1, "ticker": "AAPL", "note": "secret",
         "metrics": {"total_return_pct": 1.0}},
        {"id": 2, "ticker": "SPY", "note": "", "metrics": {}},
    ]
    redacted = redact_entries(entries)
    assert [e["note"] for e in redacted] == ["", ""]
    assert redacted[0]["metrics"] == {"total_return_pct": 1.0}
    assert entries[0]["note"] == "secret"  # original untouched
