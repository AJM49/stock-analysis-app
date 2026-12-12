# SEC cash-flow import: AAPL pilot

Streamlit reads Neon and does not send SEC requests. The standalone importer fetches from SEC EDGAR, validates the facts, and prepares a small JSON file for review. It needs no API key or Neon credential. The deployed app imports the reviewed file into the existing AAPL cash-flow cache using its existing database connection.

From the repository root, on a machine where EDGAR access is permitted:

1. Set `SEC_USER_AGENT` to your project name and a monitored contact email, per the [SEC access guidelines](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data). Do not commit the contact configuration or database secrets.
2. Preview the output: `python -m scripts.import_sec_cash_flow --price-date YYYY-MM-DD`. Use the trading date the dashboard displays next to AAPL, not the current calendar date if markets have not closed.
3. Compare operating cash flow, PP&E spending, reported shares, accession IDs, and periods with the linked SEC filings. For interim filings the validator uses prior full year plus current year-to-date minus comparable prior year-to-date.
4. To prepare the reviewed file, add `--output data/sec/aapl_cash_flow.json` and review its Git diff before publishing. A duplicate does not change the file, an older or conflicting filing is refused, and a failed fetch never overwrites it. Run once per new filing, not on a tight schedule.
5. After deployment, open AAPL and look under Valuation Research for the filing period, price date, and **Last successful SEC import**. That timestamp means Neon accepted the verified data. A duplicate does not advance it. If the inputs age out, yield is unavailable rather than presenting an old estimate as current.

If a request returns 403, stop and check the official endpoint, contact header and SEC access rules. If a properly identified request keeps failing, record the UTC time and HTTP status for SEC support. Do not cycle hosts or retry in a loop. If the app does not show a new import timestamp after a reviewed release, check the Streamlit server logs for a date mismatch or database error; no connection strings, credentials or raw response bodies are needed.

The job is manual and AAPL-only. Portfolio data, price refresh, and the separate P/E calculation are unchanged.

### AAPL diluted EPS and trailing P/E

Use the same importer, with a separate reviewed artifact:

```sh
python -m scripts.import_sec_cash_flow --eps --price-date YYYY-MM-DD --output data/sec/aapl_diluted_eps.json
```

This uses AAPL's SEC Company Facts US GAAP diluted EPS in USD per share. Review the generated value against the filing's consolidated statements before committing the JSON. AAPL FY2026, ended September 26, reports diluted EPS of $8.98. The December 10 close of $341.43 implies 38.02x. Streamlit reads the reviewed file directly, with no SEC call, no new database credentials, and no Alpha Vantage profile requirement for the SEC calculation.

This pilot uses the filed full year as its trailing period, not a sum of overlapping quarterly and year-to-date EPS. The importer declines an annual-only export when a newer quarterly period was already filed by the valuation date. The app rejects filings dated on or after the close and limits the annual period to 120 days after fiscal year end. It also continues to enforce the app's recent-close rule. An interim-period calculation after the pilot expires requires new logic. Other tickers keep the existing cached company profile behavior.
