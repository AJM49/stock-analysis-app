"""Audit log: who did what to shared app state.

Never raises: record_audit returns False, list_audit returns [] on
failure, so auditing can never block the operation it describes.
Session factory injectable; default lazily imports the app DB.
"""

from __future__ import annotations

import json
from typing import Callable

ACTORS = ("owner", "demo", "system")


def _default_session_factory():
    from db.queries import get_database_session

    return get_database_session()


def _ensure_table(session) -> None:
    from db.models import AuditLogEntry

    AuditLogEntry.__table__.create(bind=session.get_bind(), checkfirst=True)


def record_audit(
    action: str,
    actor: str = "owner",
    details: dict | None = None,
    *,
    session_factory: Callable | None = None,
) -> bool:
    """Append one audit row; True on success, False on any failure."""
    factory = session_factory or _default_session_factory
    session = None
    try:
        from db.models import AuditLogEntry

        session = factory()
        _ensure_table(session)
        session.add(
            AuditLogEntry(
                actor=actor if actor in ACTORS else "system",
                action=str(action),
                details_json=json.dumps(details or {}, default=str),
            )
        )
        session.commit()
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


def list_audit(
    limit: int = 20,
    *,
    session_factory: Callable | None = None,
) -> list[dict]:
    """Newest-first audit entries; [] on failure."""
    factory = session_factory or _default_session_factory
    session = None
    try:
        from db.models import AuditLogEntry

        session = factory()
        _ensure_table(session)
        rows = (
            session.query(AuditLogEntry)
            .order_by(AuditLogEntry.created_at.desc(), AuditLogEntry.id.desc())
            .limit(max(1, int(limit)))
            .all()
        )
        entries = []
        for row in rows:
            try:
                details = json.loads(row.details_json or "{}")
                if not isinstance(details, dict):
                    details = {}
            except (TypeError, ValueError):
                details = {}
            entries.append(
                {
                    "id": row.id,
                    "created_at": row.created_at,
                    "actor": row.actor,
                    "action": row.action,
                    "details": details,
                }
            )
        return entries
    except Exception:
        return []
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:
                pass
