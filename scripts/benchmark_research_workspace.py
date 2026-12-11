"""Measure warm AAPL dashboard reruns on a seeded disposable SQLite database."""
import argparse
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import Mock

from sqlalchemy import event
from streamlit.testing.v1 import AppTest


def benchmark(repo: Path, runs: int) -> dict:
    import database
    import services.market_data_service as market

    provider = Mock(side_effect=AssertionError("provider called in cache-only benchmark"))
    market.fetch_alpha_vantage_daily_data = provider
    market.fetch_alpha_vantage_company_overview = provider
    database.init_database()
    today = datetime.now(UTC).date()
    tickers = ["AAPL", "MSFT"] + [f"AAA{letter}" for letter in "BCDEFGHIJKLMNO"]
    with database.get_database_session() as session:
        session.add_all(database.PortfolioPosition(ticker=t, shares=2, buy_price=100) for t in tickers)
        session.add_all(
            database.MarketDataCache(
                ticker=t, price_date=today-timedelta(days=age),
                open_price=150, high_price=155, low_price=145, close_price=150-age/100, volume=50000,
            )
            for t in tickers for age in range(260)
        )
        session.add_all(
            database.PortfolioSnapshot(
                snapshot_date=datetime.now(UTC).replace(tzinfo=None)-timedelta(days=offset),
                total_cost_basis=3000, total_current_value=4500+offset, total_gain_loss=1500+offset,
                position_count=len(tickers), risk_level="Moderate Risk",
            )
            for offset in range(30)
        )
        session.commit()

    reads = []

    @event.listens_for(database.engine, "before_cursor_execute")
    def before_cursor_execute(_, __, sql, *args):
        if sql.lstrip().upper().startswith("SELECT"):
            reads.append(sql)

    app = AppTest.from_file(repo / "stock_app.py", default_timeout=30)
    samples, query_counts = [], []
    for iteration in range(runs + 1):
        reads.clear()
        start = perf_counter()
        app.run()
        duration = perf_counter() - start
        errors = [item.value for item in app.error if "Unexpected app error:" in item.value]
        if app.exception or errors:
            raise RuntimeError(str([item.value for item in app.exception] + errors))
        if not any("AAPL | Source:" in caption.value for caption in app.caption):
            raise RuntimeError("AAPL did not render")
        if iteration:
            samples.append(round(duration * 1000, 1))
            query_counts.append(len(reads))
    return {
        "warm_runs": runs, "median_ms": round(median(samples), 1),
        "warm_ms": samples, "warm_select_counts": query_counts,
        "provider_calls": provider.call_count, "seeded_tickers": len(tickers),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    with TemporaryDirectory() as path:
        os.environ["DATABASE_URL"] = f"sqlite:///{path}/benchmark.sqlite"
        print(json.dumps(benchmark(args.repo.resolve(), args.runs), indent=2))


if __name__ == "__main__":
    main()
