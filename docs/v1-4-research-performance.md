# V1.4 research dashboard benchmark

Research is the default workspace. Portfolio Overview, History, and Reports are selected independently; cache tools are in Diagnostics. Research does not load portfolio positions, portfolio snapshots, or the cache summary. The market-cache summary uses SQL aggregation. The portfolio loads valid dated closes with a single filtered query and retains historical/missing labels.

## Measured locally

Seeded SQLite with 16 tickers, 260 daily rows per ticker, and 30 portfolio snapshots. Compared the previous release (`ca7456a`) and V1.4 using the same Python and Streamlit toolchain, with one warm-up and seven warm AAPL reruns per version. Each run used cached data. These are local timings, not production latency measurements.

| Metric | Before | V1.4 |
| --- | ---: | ---: |
| Median warm rerun | 902.6 ms | 378.3 ms |
| SQL SELECT statements per rerun | 22 | 8 |
| Market-provider calls per rerun | 0 | 0 |

Run from the repository root with development dependencies:

```sh
python -m scripts.benchmark_research_workspace --runs 7
```

To compare a second checkout, run the same script from that checkout, or set `PYTHONPATH` to that checkout when invoking it. Each benchmark uses a temporary SQLite database. The workspace split does not change hosting permissions or add per-account portfolio isolation. Valuation remains an AAPL-only SEC pilot.
