"""Date-matched, filed full-year diluted EPS for the AAPL pilot."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
import json
from math import isfinite
from pathlib import Path

from valuation.sec_cash_flow import AAPL_CIK, AAPL_TICKER, AAPL_URL, filing_url

# A full-year record must not masquerade as an updated rolling measure.
MAX_ANNUAL_PERIOD_AGE_DAYS = 120
EPS_UNIT = "USD/shares"
EPS_TAG = "EarningsPerShareDiluted"
ARTIFACT_PATH = Path(__file__).resolve().parents[1] / "data/sec/aapl_diluted_eps.json"


@dataclass(frozen=True)
class FiledDilutedEPS:
    period_start: date
    period_end: date
    filed: date
    accession: str
    diluted_eps: float
    ticker: str = AAPL_TICKER
    annual_accession: str | None = None

    def usable_on(self, price_date: date) -> bool:
        return (
            350 <= (self.period_end - self.period_start).days <= 378
            and self.period_end <= self.filed < price_date
            and (price_date - self.period_end).days <= MAX_ANNUAL_PERIOD_AGE_DAYS
            and type(self.diluted_eps) in (float, int)
            and isfinite(self.diluted_eps)
        )


@dataclass(frozen=True)
class EPSImport:
    price_date: date
    fetched_at: datetime
    snapshot: FiledDilutedEPS

    def export(self) -> dict:
        s = self.snapshot
        return {
            "schema_version": 1,
            "ticker": AAPL_TICKER,
            "source": AAPL_URL,
            "unit": EPS_UNIT,
            "tag": EPS_TAG,
            "as_of_price_date": self.price_date.isoformat(),
            "fetched_at": self.fetched_at.isoformat(),
            "snapshot": {
                "period_start": s.period_start.isoformat(),
                "period_end": s.period_end.isoformat(),
                "filed": s.filed.isoformat(),
                "accession": s.accession,
                "diluted_eps": s.diluted_eps,
            },
        }


def select_aapl_eps(payload: dict, price_date: date) -> FiledDilutedEPS | None:
    """Use the latest full year only when a newer quarter is not in the facts."""
    if not isinstance(payload, dict) or payload.get("cik") != AAPL_CIK:
        return None
    try:
        facts = payload["facts"]["us-gaap"][EPS_TAG]["units"][EPS_UNIT]
    except (KeyError, TypeError):
        return None
    if not isinstance(facts, list):
        return None

    annual = set()
    latest_quarter_end = None
    for row in facts:
        try:
            start, end, filed = (date.fromisoformat(row[key]) for key in ("start", "end", "filed"))
            accession, form = row["accn"], row["form"]
            filing_url(accession)
            value = row["val"]
            if not start <= end <= filed < price_date:
                continue
            if form in {"10-Q", "10-Q/A"} and 70 <= (end - start).days <= 295:
                latest_quarter_end = max(end, latest_quarter_end or end)
            if form in {"10-K", "10-K/A"} and 350 <= (end - start).days <= 378:
                if type(value) in (int, float) and isfinite(value):
                    annual.add(FiledDilutedEPS(start, end, filed, accession, value))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    if not annual:
        return None
    latest = max((s.period_end, s.filed) for s in annual)
    records = [s for s in annual if (s.period_end, s.filed) == latest]
    if len(records) != 1 or (latest_quarter_end is not None and latest_quarter_end > latest[0]):
        return None
    record = records[0]
    return record if record.usable_on(price_date) else None


def read_aapl_eps_import(path: Path, *, now: datetime) -> EPSImport:
    data = json.loads(path.read_text(encoding="utf-8"))
    if (
        type(data["schema_version"]) is not int or data["schema_version"] != 1
        or data["ticker"] != AAPL_TICKER or data["source"] != AAPL_URL
        or data["unit"] != EPS_UNIT or data["tag"] != EPS_TAG
    ):
        raise ValueError("Unexpected SEC diluted EPS artifact metadata.")
    price_date = date.fromisoformat(data["as_of_price_date"])
    fetched_at = datetime.fromisoformat(data["fetched_at"])
    if fetched_at.tzinfo is None or not price_date <= fetched_at.astimezone(UTC).date() or fetched_at > now:
        raise ValueError("Invalid SEC diluted EPS import timestamp.")
    raw = data["snapshot"]
    record = FiledDilutedEPS(
        date.fromisoformat(raw["period_start"]), date.fromisoformat(raw["period_end"]),
        date.fromisoformat(raw["filed"]), raw["accession"], raw["diluted_eps"],
    )
    filing_url(record.accession)
    if not record.usable_on(price_date):
        raise ValueError("Invalid SEC diluted EPS record for the artifact price date.")
    return EPSImport(price_date, fetched_at, record)


def load_aapl_eps(price_date: date) -> FiledDilutedEPS | None:
    """Read only the reviewed artifact. Never call SEC from Streamlit."""
    try:
        artifact = read_aapl_eps_import(ARTIFACT_PATH, now=datetime.now(UTC))
    except (OSError, TypeError, KeyError, ValueError, OverflowError):
        return None
    if price_date >= artifact.price_date and artifact.snapshot.usable_on(price_date):
        return artifact.snapshot
    return None
