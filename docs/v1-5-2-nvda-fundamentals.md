# V1.5.2: NVDA fundamentals pilot

Research shows daily-close freshness separately from the company profile. The
latest explicit refresh outcome is cached by ticker, without account IDs, raw
errors or credentials. Failure does not overwrite the cached profile. A previous
quota warning predating this release cannot be recovered; a new attempt records
its outcome. The displayed result describes the last attempt, not the current
quota balance. SQLite and Postgres use the same upsert semantics.

## Reviewed valuation inputs

Sources: [FY 2026 10-K](https://www.sec.gov/Archives/edgar/data/1045810/000104581026000021/nvda-20260125.htm)
and [FY 2027 Q3 10-Q](https://www.sec.gov/Archives/edgar/data/1045810/000104581026000101/nvda-20261025.htm),
cross-checked against SEC Company Facts (CIK 1045810).

| Input | FY 2026 | Current 9 months | Prior 9 months | Trailing estimate |
| --- | ---: | ---: | ---: | ---: |
| Operating cash flow | $102.718B | $122.675B | $66.530B | $158.863B |
| Purchases of property, equipment and intangibles | $6.042B | $8.856B | $4.758B | $10.140B |
| GAAP diluted EPS | $4.90 | $7.55 | $3.14 | $9.31 |

Trailing inputs use FY + current 9 months − prior 9 months for the 12 months
ended October 25, 2026. EPS is an estimate from rounded figures with different
weighted share bases, not a company-reported trailing figure. Free cash flow is
$148.723B. Estimated market cap uses the close and 24.0B shares outstanding at
December 7, 2026. The interim filing was filed on December 9, 2026.

No SEC network request is made at app runtime. Valuation still requires a recent
close after the filing date. The reviewed inputs expire under the existing
period and shares age gates and require manual review after the next filing.
Provider-specific company overview metrics such as beta and dividend yield are
not populated from this snapshot. The AAPL pilot remains unchanged.
