"""Portable, validated AAPL cash-flow artifact for a reviewed data-only import."""
from dataclasses import dataclass
from datetime import UTC, date, datetime
import json
from pathlib import Path

from valuation.sec_cash_flow import AAPL_TICKER, AAPL_URL, CashFlowSnapshot, filing_url


@dataclass(frozen=True)
class SecImport:
    price_date: date
    fetched_at: datetime
    snapshot: CashFlowSnapshot

    def export(self) -> dict:
        return {
            "schema_version": 1,
            "ticker": AAPL_TICKER,
            "source": AAPL_URL,
            "as_of_price_date": self.price_date.isoformat(),
            "fetched_at": self.fetched_at.isoformat(),
            "snapshot": self.snapshot.as_dict(),
        }


def parse_snapshot(value: dict) -> CashFlowSnapshot:
    if not isinstance(value, dict) or not isinstance(value.get("accessions"), (tuple, list)):
        raise ValueError("Invalid cash-flow snapshot")
    for money in ("operating_cash_flow", "capital_spending", "shares"):
        if type(value.get(money)) is not int:
            raise ValueError("SEC values must be whole dollars or shares")
    accessions = tuple(value["accessions"])
    if not accessions:
        raise ValueError("SEC filing provenance is missing")
    for accession in accessions:
        filing_url(accession)
    snapshot = CashFlowSnapshot(**{**value, "accessions": accessions})
    if not (
        date.fromisoformat(snapshot.period_end) <= date.fromisoformat(snapshot.filed)
        and date.fromisoformat(snapshot.shares_date) <= date.fromisoformat(snapshot.filed)
        and snapshot.shares > 0 and snapshot.capital_spending >= 0
    ):
        raise ValueError("Invalid SEC report dates or values")
    return snapshot


def read_sec_import(path: Path, *, now: datetime | None = None) -> SecImport:
    reference = now or datetime.now(UTC)
    if path.stat().st_size > 8192:
        raise ValueError("SEC snapshot artifact is too large")
    record = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(record, dict) or (
        record.get("schema_version") != 1 or record.get("ticker") != AAPL_TICKER
        or record.get("source") != AAPL_URL
    ):
        raise ValueError("Unexpected SEC artifact source or schema")
    price_date = date.fromisoformat(record["as_of_price_date"])
    fetched_at = datetime.fromisoformat(record["fetched_at"])
    snapshot = parse_snapshot(record["snapshot"])
    if (
        fetched_at.tzinfo is None or fetched_at > reference
        or price_date > fetched_at.astimezone(UTC).date()
        or not snapshot.usable_on(price_date)
    ):
        raise ValueError("SEC snapshot dates do not line up with the price date")
    return SecImport(price_date, fetched_at, snapshot)
