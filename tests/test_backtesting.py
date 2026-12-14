from __future__ import annotations

import pandas as pd

from backtesting.engine import BacktestEngine
from strategies.moving_average import MovingAverageCrossoverStrategy


def build_sample_price_data() -> pd.DataFrame:
    """Create simple standardized test price data."""
    return pd.DataFrame(
        {
            "Date": pd.date_range("2026-01-01", periods=80, freq="D"),
            "Open": [100 + i for i in range(80)],
            "High": [101 + i for i in range(80)],
            "Low": [99 + i for i in range(80)],
            "Close": [100 + i for i in range(80)],
            "Volume": [1_000_000 for _ in range(80)],
        }
    )


def test_backtest_engine_returns_expected_keys() -> None:
    price_data = build_sample_price_data()
    strategy = MovingAverageCrossoverStrategy(short_window=5, long_window=20)
    engine = BacktestEngine(
        strategy=strategy,
        ticker="AAPL",
        starting_cash=10_000,
    )

    result = engine.run(price_data)

    expected_keys = {
        "ticker",
        "strategy_name",
        "starting_cash",
        "ending_value",
        "total_return_pct",
        "max_drawdown_pct",
        "number_of_trades",
        "completed_trades",
        "win_rate_pct",
        "average_gain",
        "average_loss",
        "best_trade",
        "worst_trade",
        "exposure_pct",
        "benchmark_name",
        "benchmark_ending_value",
        "benchmark_total_return_pct",
        "benchmark_max_drawdown_pct",
        "strategy_excess_return_pct",
        "annualized_return_pct",
        "annualized_volatility_pct",
        "sharpe_ratio",
        "sortino_ratio",
        "risk_max_drawdown_pct",
        "drawdown_duration",
        "value_at_risk_95_pct",
        "conditional_value_at_risk_95_pct",
        "calmar_ratio",
        "benchmark_equity_curve",
        "equity_curve",
        "trades",
        "completed_trade_details",
        "signals",
    }

    assert expected_keys.issubset(result.keys())
    assert result["ticker"] == "AAPL"
    assert result["starting_cash"] == 10_000
    assert not result["equity_curve"].empty
    assert not result["benchmark_equity_curve"].empty
    assert not result["signals"].empty
    assert result["benchmark_name"] == "Buy and Hold"
    assert isinstance(result["annualized_return_pct"], float)
    assert isinstance(result["annualized_volatility_pct"], float)
    assert isinstance(result["sharpe_ratio"], float)
    assert isinstance(result["sortino_ratio"], float)
    assert isinstance(result["risk_max_drawdown_pct"], float)
    assert isinstance(result["drawdown_duration"], int)
    assert isinstance(result["value_at_risk_95_pct"], float)
    assert isinstance(result["conditional_value_at_risk_95_pct"], float)
    assert isinstance(result["calmar_ratio"], float)


def test_backtest_engine_rejects_empty_data() -> None:
    strategy = MovingAverageCrossoverStrategy(short_window=5, long_window=20)
    engine = BacktestEngine(strategy=strategy, ticker="AAPL")

    empty_data = pd.DataFrame(
        columns=["Date", "Open", "High", "Low", "Close", "Volume"]
    )

    try:
        engine.run(empty_data)
    except ValueError as error:
        assert "price_data cannot be empty" in str(error)
    else:
        raise AssertionError("Expected ValueError for empty price data")


def build_crossover_price_data() -> pd.DataFrame:
    """Flat prices, then a rise that triggers one crossover BUY signal.

    With short_window=2/long_window=5 the raw BUY signal fires on
    2026-01-11 (Close 110); next-bar execution must trade on
    2026-01-12 (Close 120), never on the signal bar itself.
    """
    closes = [100.0] * 10 + [110.0, 120.0, 130.0, 140.0, 150.0]
    return pd.DataFrame(
        {
            "Date": pd.date_range("2026-01-01", periods=len(closes), freq="D"),
            "Open": closes,
            "High": closes,
            "Low": closes,
            "Close": closes,
            "Volume": [1_000_000 for _ in closes],
        }
    )


def test_signals_execute_on_next_bar_no_lookahead() -> None:
    price_data = build_crossover_price_data()
    strategy = MovingAverageCrossoverStrategy(short_window=2, long_window=5)

    raw_signals = strategy.generate_signals(price_data)
    signal_dates = raw_signals.loc[raw_signals["signal"] == 1, "Date"]
    assert len(signal_dates) == 1
    signal_date = signal_dates.iloc[0]

    engine = BacktestEngine(strategy=strategy, ticker="TEST")
    result = engine.run(price_data)

    buys = result["trades"][result["trades"]["action"] == "BUY"]
    assert len(buys) == 1
    # No trade on the signal date; execution is the following bar.
    assert buys["date"].iloc[0] != signal_date
    assert buys["date"].iloc[0] == signal_date + pd.Timedelta(days=1)
    assert buys["price"].iloc[0] == 120.0


def test_transaction_costs_and_slippage_reduce_ending_value() -> None:
    price_data = build_crossover_price_data()
    strategy = MovingAverageCrossoverStrategy(short_window=2, long_window=5)

    free = BacktestEngine(strategy=strategy, ticker="TEST").run(price_data)
    costly = BacktestEngine(
        strategy=strategy,
        ticker="TEST",
        transaction_cost_bps=50,
        slippage_bps=50,
    ).run(price_data)

    assert free["total_costs_paid"] == 0.0
    assert costly["total_costs_paid"] > 0
    assert costly["ending_value"] < free["ending_value"]
    assert costly["transaction_cost_bps"] == 50
    assert costly["slippage_bps"] == 50


def test_short_history_produces_warning() -> None:
    price_data = build_crossover_price_data()  # 15 bars
    strategy = MovingAverageCrossoverStrategy(short_window=5, long_window=60)
    engine = BacktestEngine(strategy=strategy, ticker="ANT")

    result = engine.run(price_data)

    assert any("long moving-average window" in w for w in result["warnings"])


def test_invalid_cost_bps_rejected() -> None:
    strategy = MovingAverageCrossoverStrategy(short_window=2, long_window=5)

    for kwargs in (
        {"transaction_cost_bps": -1},
        {"slippage_bps": 10_000},
        {"transaction_cost_bps": 6_000, "slippage_bps": 6_000},
    ):
        try:
            BacktestEngine(strategy=strategy, ticker="TEST", **kwargs)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Expected ValueError for {kwargs}")


def build_benchmark_price_data(dates, closes) -> pd.DataFrame:
    """Standardized benchmark data with known closes for exact math."""
    return pd.DataFrame(
        {
            "Date": pd.to_datetime(dates),
            "Open": closes,
            "High": closes,
            "Low": closes,
            "Close": closes,
            "Volume": [1_000_000 for _ in closes],
        }
    )


def test_index_benchmark_math_and_excess() -> None:
    # Price window 2026-01-01..2026-03-21 (80 bars). SPY 400 -> 440 = +10%.
    price_data = build_sample_price_data()
    benchmark_data = build_benchmark_price_data(
        ["2026-01-01", "2026-02-01", "2026-03-21"],
        [400.0, 420.0, 440.0],
    )
    strategy = MovingAverageCrossoverStrategy(short_window=5, long_window=20)
    engine = BacktestEngine(
        strategy=strategy,
        ticker="AAPL",
        starting_cash=10_000,
        benchmark_price_data=benchmark_data,
    )

    result = engine.run(price_data)

    assert result["index_benchmark_ticker"] == "SPY"
    assert result["index_benchmark_ending_value"] == 11_000.0
    assert result["index_benchmark_total_return_pct"] == 10.0
    assert result["index_benchmark_max_drawdown_pct"] == 0.0
    assert result["strategy_excess_vs_index_pct"] == (
        result["total_return_pct"] - 10.0
    )
    assert len(result["index_equity_curve"]) == 3


def test_index_benchmark_absent_returns_none_keys() -> None:
    price_data = build_sample_price_data()
    strategy = MovingAverageCrossoverStrategy(short_window=5, long_window=20)
    engine = BacktestEngine(strategy=strategy, ticker="AAPL")

    result = engine.run(price_data)

    assert result["index_benchmark_ticker"] is None
    assert result["index_benchmark_ending_value"] is None
    assert result["index_benchmark_total_return_pct"] is None
    assert result["index_benchmark_max_drawdown_pct"] is None
    assert result["strategy_excess_vs_index_pct"] is None
    assert result["index_equity_curve"].empty
    assert not any("Index benchmark" in w for w in result["warnings"])


def test_index_benchmark_clipped_to_price_window() -> None:
    # Benchmark extends beyond both ends; only in-window bars count,
    # so the return is 400 -> 440 (+10%), not 100 -> 1000.
    price_data = build_sample_price_data()
    benchmark_data = build_benchmark_price_data(
        ["2025-12-01", "2026-01-01", "2026-03-21", "2026-06-01"],
        [100.0, 400.0, 440.0, 1000.0],
    )
    strategy = MovingAverageCrossoverStrategy(short_window=5, long_window=20)
    engine = BacktestEngine(
        strategy=strategy,
        ticker="AAPL",
        starting_cash=10_000,
        benchmark_price_data=benchmark_data,
    )

    result = engine.run(price_data)

    assert result["index_benchmark_total_return_pct"] == 10.0
    assert len(result["index_equity_curve"]) == 2


def test_index_benchmark_outside_window_unavailable_with_warning() -> None:
    price_data = build_sample_price_data()  # Jan-Mar 2026
    benchmark_data = build_benchmark_price_data(
        ["2025-01-01", "2025-02-01"],
        [400.0, 440.0],
    )
    strategy = MovingAverageCrossoverStrategy(short_window=5, long_window=20)
    engine = BacktestEngine(
        strategy=strategy,
        ticker="AAPL",
        benchmark_price_data=benchmark_data,
    )

    result = engine.run(price_data)

    assert result["index_benchmark_ticker"] == "SPY"
    assert result["index_benchmark_total_return_pct"] is None
    assert result["strategy_excess_vs_index_pct"] is None
    assert result["index_equity_curve"].empty
    assert any(
        "Index benchmark (SPY) unavailable" in w for w in result["warnings"]
    )
