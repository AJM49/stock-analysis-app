"""Reviewed NVDA snapshots. No SEC or market-data requests at app runtime."""
from datetime import date

from valuation.sec_cash_flow import CashFlowSnapshot
from valuation.sec_eps import FiledDilutedEPS

NVDA_TICKER = "NVDA"
NVDA_CIK = 1045810
ANNUAL = "0001045810-26-000021"
INTERIM = "0001045810-26-000101"

# Exact USD amounts from the 10-K and comparable columns of the 10-Q.
# Annual + current nine months - prior nine months, not overlapping YTD sums.
NVDA_CASH_FLOW = CashFlowSnapshot(
    "2026-10-25",
    102_718_000_000 + 122_675_000_000 - 66_530_000_000,
    6_042_000_000 + 8_856_000_000 - 4_758_000_000,
    24_000_000_000,
    "2026-12-07", "2026-12-09", (ANNUAL, INTERIM),
    ticker=NVDA_TICKER,
    capital_spending_label="property, equipment and intangible assets",
)

# Bridge reported, rounded GAAP EPS; different weighted share counts mean this
# is an EPS estimate, not a separately reported trailing EPS figure.
NVDA_DILUTED_EPS = FiledDilutedEPS(
    date(2025, 10, 27), date(2026, 10, 25), date(2026, 12, 9),
    INTERIM, (490 + 755 - 314) / 100, ticker=NVDA_TICKER,
    annual_accession=ANNUAL,
)
