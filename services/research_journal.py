"""Research journal: save/compare backtest runs.

Never raises for data/DB problems: save_entry returns None, list_entries
returns [], delete_entry returns False on failure, so the page degrades
to an info message instead of crashing.

Session factory is injectable; the default lazily imports the app DB so
importing this module (and tests with an injected SQLite factory) does
not touch the live database.
"""

from __future__ import annotations

import json
import math
from datetime import date, datetime
from typing import Any, Callable

# Scalar result keys worth journaling. DataFrames/curves are excluded.
JOURNAL_METRIC_KEYS = (
    "starting_cash",
    "ending_value",
    "total_return_pct",
    "benchmark_total_return_pct",
    "strategy_excess_return_pct",
    "index_benchmark_total_return_pct",
    "strategy_excess_vs_index_pct",
    "max_drawdown_pct",
    "sharpe_ratio",
    "sortino_ratio",
    "annualized_volatility_pct",
    "win_rate_pct",
    "number_of_trades",
    "completed_trades",
    "exposure_pct",
    "total_costs_paid",
    "transaction_cost_bps",
    "slippage_bps",
)


def extract_journal_metrics(result: dict) -> dict:
    """Pick JSON-safe scalar metrics from a backtest result dict."""
    metrics: dict[str, Any] = {}
    for key in JOURNAL_METRIC_KEYS:
        value = result.get(key)
        if value is None or isinstance(value, bool):
            if value is not None:
                metrics[key] = value
            continue
        if isinstance(value, (int, float)):
            number = float(value)
            metrics[key] = number if math.isfinite(number) else None
        # Anything else (DataFrame, list, ...) is not journaled.
    return metrics


def _default_session_factory():
    from db.queries import get_database_session

    return get_database_session()


def _ensure_table(session) -> None:
    from db.models import ResearchJournalEntry

    ResearchJournalEntry.__table__.create(
        bind=session.get_bind(), checkfirst=True
    )


def _coerce_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def redact_entries(entries: list[dict]) -> list[dict]:
    """Copy entries with notes removed (demo-mode privacy).

    Metrics/params stay visible so demo users can learn from saved
    runs; the owner's free-text notes do not.
    """
    redacted = []
    for entry in entries:
        copy = dict(entry)
        copy["note"] = ""
        redacted.append(copy)
    return redacted


def _audit(action, actor, details, session_factory, audit_recorder):
    """Best-effort audit; failure never blocks the journal operation."""
    try:
        if audit_recorder is not None:
            audit_recorder(action, actor, details)
        else:
            from services.audit_log import record_audit

            record_audit(
                action, actor=actor, details=details,
                session_factory=session_factory,
            )
    except Exception:
        pass


def save_entry(
    ticker: str,
    period: str,
    strategy_name: str,
    params: dict,
    metrics: dict,
    note: str = "",
    data_source: str | None = None,
    data_as_of=None,
    *,
    actor: str = "owner",
    session_factory: Callable | None = None,
    audit_recorder: Callable | None = None,
) -> int | None:
    """Save one journal entry; return its id, or None on failure."""
    factory = session_factory or _default_session_factory
    session = None
    try:
        from db.models import ResearchJournalEntry

        session = factory()
        _ensure_table(session)
        entry = ResearchJournalEntry(
            ticker=str(ticker).upper().strip(),
            period=str(period),
            strategy_name=str(strategy_name),
            params_json=json.dumps(params or {}, default=str),
            metrics_json=json.dumps(metrics or {}, default=str),
            note=(note or "").strip() or None,
            data_source=data_source,
            data_as_of=_coerce_date(data_as_of),
        )
        session.add(entry)
        session.commit()
        entry_id = int(entry.id)
        _audit(
            "journal.save", actor,
            {"entry_id": entry_id, "ticker": entry.ticker,
             "period": entry.period},
            session_factory, audit_recorder,
        )
        return entry_id
    except Exception:
        if session is not None:
            try:
                session.rollback()
            except Exception:
                pass
        return None
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:
                pass


def _entry_to_dict(entry) -> dict:
    def _parse(raw):
        try:
            parsed = json.loads(raw or "{}")
            return parsed if isinstance(parsed, dict) else {}
        except (TypeError, ValueError):
            return {}

    return {
        "id": entry.id,
        "created_at": entry.created_at,
        "ticker": entry.ticker,
        "period": entry.period,
        "strategy_name": entry.strategy_name,
        "params": _parse(entry.params_json),
        "metrics": _parse(entry.metrics_json),
        "note": entry.note or "",
        "data_source": entry.data_source,
        "data_as_of": entry.data_as_of,
    }


def list_entries(
    limit: int = 50,
    *,
    session_factory: Callable | None = None,
) -> list[dict]:
    """Newest-first journal entries; [] on failure."""
    factory = session_factory or _default_session_factory
    session = None
    try:
        from db.models import ResearchJournalEntry

        session = factory()
        _ensure_table(session)
        rows = (
            session.query(ResearchJournalEntry)
            .order_by(
                ResearchJournalEntry.created_at.desc(),
                ResearchJournalEntry.id.desc(),
            )
            .limit(max(1, int(limit)))
            .all()
        )
        return [_entry_to_dict(row) for row in rows]
    except Exception:
        return []
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:
                pass


def delete_entry(
    entry_id: int,
    *,
    actor: str = "owner",
    session_factory: Callable | None = None,
    audit_recorder: Callable | None = None,
) -> bool:
    factory = session_factory or _default_session_factory
    session = None
    try:
        from db.models import ResearchJournalEntry

        session = factory()
        _ensure_table(session)
        entry = (
            session.query(ResearchJournalEntry)
            .filter(ResearchJournalEntry.id == int(entry_id))
            .first()
        )
        if entry is None:
            return False
        ticker = entry.ticker
        session.delete(entry)
        session.commit()
        _audit(
            "journal.delete", actor,
            {"entry_id": int(entry_id), "ticker": ticker},
            session_factory, audit_recorder,
        )
        return True
    except Exception:
        if session is not None:
            try:
                session.rollback()
            except Exception:
                pass
        return False
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:
                pass
