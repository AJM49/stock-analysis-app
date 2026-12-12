"""As-of SEC Company Facts adapter for the AAPL, USD single-class pilot."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from math import isfinite
import re

AAPL_TICKER = "AAPL"
AAPL_CIK = 320193
AAPL_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"
MAX_PERIOD_AGE = 155
FORMS = {"10-K", "10-Q", "10-K/A", "10-Q/A"}


@dataclass(frozen=True)
class CashFlowSnapshot:
    period_end: str
    operating_cash_flow: int
    capital_spending: int
    shares: int
    shares_date: str
    filed: str
    accessions: tuple[str, ...]
    from_cache: bool = field(default=False, compare=False)
    imported_at: datetime | None = field(default=None, compare=False)

    ticker: str = field(default=AAPL_TICKER, compare=False)
    capital_spending_label: str = field(default="PP&E", compare=False)

    @property
    def free_cash_flow(self) -> int:
        return self.operating_cash_flow - self.capital_spending

    def as_dict(self) -> dict:
        result = asdict(self)
        del result["from_cache"]
        del result["imported_at"]
        del result["ticker"]
        del result["capital_spending_label"]
        return result

    def usable_on(self, price_date: date) -> bool:
        return (
            date.fromisoformat(self.filed) < price_date
            and 0 <= (price_date - date.fromisoformat(self.period_end)).days <= MAX_PERIOD_AGE
            and 0 <= (price_date - date.fromisoformat(self.shares_date)).days <= MAX_PERIOD_AGE
            and self.shares > 0
            and self.capital_spending >= 0
        )


# Audited against the consolidated cash-flow statement and cover page.
AAPL_VERIFIED_10K = CashFlowSnapshot(
    "2026-09-26", 145_097_000_000, 9_041_000_000, 14_532_182_000,
    "2026-10-23", "2026-11-03", ("0000320193-26-000026",),
)


def filing_url(accession: str, cik: int = AAPL_CIK) -> str:
    if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession):
        raise ValueError("Invalid SEC accession")
    return (
        f"https://www.sec.gov/Archives/edgar/data/{cik}/"
        f"{accession.replace('-', '')}/{accession}-index.htm"
    )


def _facts(payload: dict, taxonomy: str, tag: str, unit: str, price_date: date):
    rows = payload.get("facts", {}).get(taxonomy, {}).get(tag, {}).get("units", {}).get(unit, [])
    for row in rows:
        try:
            value = row["val"]
            filed = date.fromisoformat(row["filed"])
            end = date.fromisoformat(row["end"])
            start = date.fromisoformat(row["start"]) if "start" in row else None
            accession = row["accn"]
            form = row["form"]
            filing_url(accession)
            if (
                form not in FORMS or not end <= filed < price_date
                or (start is not None and start > end)
                or type(value) is not int or not isfinite(value)
            ):
                continue
            yield (start, end, filed, accession, form.split("/")[0]), value
        except (KeyError, TypeError, ValueError, OverflowError):
            continue


def _unambiguous(rows):
    result, conflicts = {}, set()
    for key, value in rows:
        if key in result and result[key] != value:
            conflicts.add(key)
        result[key] = value
    return {key: value for key, value in result.items() if key not in conflicts}


def select_aapl_cash_flow(payload: dict, price_date: date) -> CashFlowSnapshot | None:
    """Use full FY or full prior FY + current YTD − comparable prior YTD.

    Require matching periods and accessions for operating cash flow and capex.
    Filings made on the close date are excluded because the API has no filing time.
    """
    if payload.get("cik") != AAPL_CIK:
        return None
    operating = _unambiguous(_facts(
        payload, "us-gaap", "NetCashProvidedByUsedInOperatingActivities", "USD", price_date
    ))
    capex = _unambiguous(_facts(
        payload, "us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment", "USD", price_date
    ))
    periods = {key: (value, capex[key]) for key, value in operating.items()
               if key in capex and capex[key] >= 0 and key[0] is not None}
    annual = [key for key in periods if key[4] == "10-K" and 350 <= (key[1] - key[0]).days <= 378]
    if not annual:
        return None
    year = max(annual, key=lambda key: (key[1], key[2]))
    annual_start, annual_end, _, _, _ = year
    shares = _unambiguous(_facts(
        payload, "dei", "EntityCommonStockSharesOutstanding", "shares", price_date
    ))
    candidates = [key for key, value in shares.items() if key[0] is None and value > 0]
    if not candidates:
        return None
    share_key = max(candidates, key=lambda key: (key[1], key[2]))
    operating_value, capex_value = periods[year]
    included = [year]
    end = annual_end

    later_quarters = [
        key for key in periods
        if key[4] == "10-Q" and 1 <= (key[0] - annual_end).days <= 8
        and 70 <= (key[1] - key[0]).days <= 295
    ]
    if later_quarters:
        current = max(later_quarters, key=lambda key: (key[1], key[2]))
        comparables = [
            key for key in periods
            if key[3] == current[3] and key[0] == annual_start
            and 350 <= (current[1] - key[1]).days <= 378
            and abs((current[1] - current[0]).days - (key[1] - key[0]).days) <= 8
        ]
        if len(comparables) != 1:
            return None
        prior = comparables[0]
        operating_value += periods[current][0] - periods[prior][0]
        capex_value += periods[current][1] - periods[prior][1]
        end = current[1]
        included += [current, prior]

    included.append(share_key)
    snapshot = CashFlowSnapshot(
        end.isoformat(), operating_value, capex_value, shares[share_key],
        share_key[1].isoformat(), max(key[2] for key in included).isoformat(),
        tuple(dict.fromkeys(key[3] for key in included)),
    )
    return snapshot if snapshot.usable_on(price_date) else None
