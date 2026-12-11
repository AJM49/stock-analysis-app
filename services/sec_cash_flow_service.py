"""Ingest reviewed, bundled SEC artifacts in Neon; no SEC requests from Streamlit."""
from dataclasses import replace
from datetime import UTC, date, datetime
import json
import logging
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from database import (
    read_sec_cash_flow_snapshot, replace_sec_cash_flow_snapshot_if_unchanged,
    seed_sec_cash_flow_snapshot,
)
from valuation.sec_cash_flow import AAPL_TICKER, AAPL_VERIFIED_10K, CashFlowSnapshot
from valuation.sec_import import SecImport, parse_snapshot, read_sec_import

ARTIFACT_PATH = Path(__file__).resolve().parents[1] / "data/sec/aapl_cash_flow.json"
logger = logging.getLogger(__name__)


def _decode_snapshot(raw: str) -> CashFlowSnapshot:
    data = json.loads(raw)
    if "snapshot" not in data:  # Older releases stored the flat snapshot.
        return replace(parse_snapshot(data), from_cache=True)
    snapshot = parse_snapshot(data["snapshot"])
    imported_at = datetime.fromisoformat(data["imported_at"])
    if imported_at.tzinfo is None or imported_at > datetime.now(UTC):
        raise ValueError("Invalid last import timestamp")
    return replace(snapshot, from_cache=True, imported_at=imported_at)


def import_reviewed_snapshot(artifact: SecImport) -> str:
    """Save a verified newer filing, or add provenance to an identical legacy row."""
    incoming = artifact.snapshot
    data = json.dumps({
        "snapshot": incoming.as_dict(),
        "imported_at": datetime.now(UTC).isoformat(),
        "fetched_at": artifact.fetched_at.isoformat(),
    })
    for _ in range(3):
        existing_json = read_sec_cash_flow_snapshot(AAPL_TICKER)
        if existing_json is None:
            if seed_sec_cash_flow_snapshot(AAPL_TICKER, data):
                return "saved"
            continue
        existing = _decode_snapshot(existing_json)
        if existing == incoming:
            if existing.imported_at is not None:
                return "unchanged"
        elif (incoming.period_end, incoming.filed) <= (existing.period_end, existing.filed):
            return "older_or_conflicting"
        if replace_sec_cash_flow_snapshot_if_unchanged(AAPL_TICKER, existing_json, data):
            return "saved"
    return "concurrent_update"


def load_aapl_cash_flow(price_date: date) -> CashFlowSnapshot | None:
    snapshots = [AAPL_VERIFIED_10K]
    try:
        artifact = read_sec_import(ARTIFACT_PATH)
        if artifact.snapshot.usable_on(price_date):
            import_reviewed_snapshot(artifact)
    except (SQLAlchemyError, OSError, KeyError, ValueError, TypeError) as error:
        logger.warning("Reviewed SEC cash-flow import unavailable: %s", type(error).__name__)

    try:
        raw = read_sec_cash_flow_snapshot(AAPL_TICKER)
        if raw:
            snapshots.append(_decode_snapshot(raw))
    except (SQLAlchemyError, KeyError, ValueError, TypeError) as error:
        logger.warning("Saved SEC cash-flow snapshot unavailable: %s", type(error).__name__)

    usable = [snapshot for snapshot in snapshots if snapshot.usable_on(price_date)]
    return max(usable, key=lambda s: (s.period_end, s.filed, s.from_cache), default=None)
