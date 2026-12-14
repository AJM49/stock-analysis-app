from __future__ import annotations

from dataclasses import asdict
from typing import Any

import pandas as pd

from backtesting.benchmarks import run_buy_and_hold_benchmark
from backtesting.metrics import calculate_max_drawdown, calculate_total_return
from backtesting.trade import Trade
from strategies.base_strategy import BaseStrategy
from risk.risk_metrics import build_risk_metric_summary


class BacktestEngine:
    """Basic long-only backtesting engine.

    Execution model (no lookahead): a signal generated from a bar's Close
    is executed on the NEXT bar at that bar's Close. The strategy only
    knows a crossover happened once the signal bar has closed, so trading
    at that same Close would use information that was not yet available.
    ``result["signals"]`` therefore holds the executed (shifted) signals.
    """

    def __init__(
        self,
        strategy: BaseStrategy,
        ticker: str,
        starting_cash: float = 10_000.0,
        trade_size_pct: float = 1.0,
        transaction_cost_bps: float = 0.0,
        slippage_bps: float = 0.0,
        benchmark_price_data: pd.DataFrame | None = None,
        benchmark_ticker: str = "SPY",
        signals_override: pd.DataFrame | None = None,
    ):
        if starting_cash <= 0:
            raise ValueError("starting_cash must be greater than 0")

        if not 0 < trade_size_pct <= 1:
            raise ValueError("trade_size_pct must be greater than 0 and less than or equal to 1")

        self.strategy = strategy
        self.ticker = ticker.upper()
        self.starting_cash = float(starting_cash)
        self.trade_size_pct = float(trade_size_pct)

        for name, value in (
            ("transaction_cost_bps", transaction_cost_bps),
            ("slippage_bps", slippage_bps),
        ):
            if not 0 <= float(value) < 10_000:
                raise ValueError(f"{name} must be >= 0 and < 10000")

        if float(transaction_cost_bps) + float(slippage_bps) >= 10_000:
            raise ValueError(
                "transaction_cost_bps + slippage_bps must be < 10000"
            )

        self.transaction_cost_bps = float(transaction_cost_bps)
        self.slippage_bps = float(slippage_bps)
        # Optional second benchmark (e.g. SPY): buy-and-hold on an index
        # over the same window, so the strategy must beat the market,
        # not just holding the same ticker.
        self.benchmark_price_data = benchmark_price_data
        self.benchmark_ticker = benchmark_ticker.upper()
        # Precomputed EXECUTED signals (already next-bar shifted),
        # aligned row-for-row with the price_data passed to run().
        # Used by walk-forward so indicator warmup uses pre-split bars
        # and a signal on the last train bar executes on the first
        # test bar. When set, the engine does NOT shift again.
        self.signals_override = signals_override

    def run(self, price_data: pd.DataFrame) -> dict[str, Any]:
        """Run a backtest against standardized historical price data."""
        self._validate_price_data(price_data)

        if self.signals_override is not None:
            if len(self.signals_override) != len(price_data):
                raise ValueError(
                    "signals_override must align row-for-row with price_data"
                )
            if "signal" not in self.signals_override.columns:
                raise ValueError("signals_override must contain a signal column")
            signals = self.signals_override.reset_index(drop=True).copy()
            signals["signal"] = signals["signal"].fillna(0).astype(int)
        else:
            raw_signals = self.strategy.generate_signals(price_data)

            # No lookahead: execute each signal on the next bar (see
            # class docstring). Signals on the final bar never execute.
            signals = raw_signals.copy()
            signals["signal"] = (
                signals["signal"].shift(1).fillna(0).astype(int)
            )

        cash = self.starting_cash
        shares = 0.0
        trades: list[Trade] = []
        completed_trade_rows: list[dict[str, Any]] = []
        equity_rows: list[dict[str, Any]] = []
        open_trade_price: float | None = None
        open_trade_shares: float = 0.0
        total_costs_paid = 0.0
        # Combined friction rate applied against the trader on both sides.
        cost_rate = (self.transaction_cost_bps + self.slippage_bps) / 10_000.0

        for _, row in signals.iterrows():
            date = row["Date"]
            close_price = float(row["Close"])
            signal = int(row["signal"])

            if signal == 1 and cash > 0:
                cash_to_use = cash * self.trade_size_pct
                # Costs/slippage raise the effective buy price, so the
                # same cash buys fewer shares.
                effective_price = close_price * (1 + cost_rate)
                shares_to_buy = cash_to_use / effective_price
                total_costs_paid += cash_to_use - shares_to_buy * close_price

                shares += shares_to_buy
                cash -= cash_to_use

                open_trade_price = effective_price
                open_trade_shares = shares_to_buy

                trades.append(
                    Trade(
                        date=date,
                        ticker=self.ticker,
                        action="BUY",
                        shares=shares_to_buy,
                        price=effective_price,
                        cash_after_trade=cash,
                        position_after_trade=shares,
                    )
                )

            elif signal == -1 and shares > 0:
                # Costs/slippage reduce the effective sell price/proceeds.
                effective_price = close_price * (1 - cost_rate)
                cash_from_sale = shares * effective_price
                shares_sold = shares
                total_costs_paid += shares_sold * close_price * cost_rate

                cash += cash_from_sale
                shares = 0.0

                pnl = 0.0
                pnl_pct = 0.0

                if open_trade_price is not None and open_trade_price > 0:
                    pnl = (effective_price - open_trade_price) * shares_sold
                    pnl_pct = ((effective_price - open_trade_price) / open_trade_price) * 100

                    completed_trade_rows.append(
                        {
                            "entry_price": open_trade_price,
                            "exit_price": effective_price,
                            "shares": shares_sold,
                            "pnl": pnl,
                            "pnl_pct": pnl_pct,
                            "exit_date": date,
                            "ticker": self.ticker,
                        }
                    )

                open_trade_price = None
                open_trade_shares = 0.0

                trades.append(
                    Trade(
                        date=date,
                        ticker=self.ticker,
                        action="SELL",
                        shares=shares_sold,
                        price=effective_price,
                        cash_after_trade=cash,
                        position_after_trade=shares,
                    )
                )

            position_value = shares * close_price
            total_value = cash + position_value

            equity_rows.append(
                {
                    "Date": date,
                    "Close": close_price,
                    "cash": cash,
                    "shares": shares,
                    "position_value": position_value,
                    "total_value": total_value,
                    "signal": signal,
                }
            )

        equity_curve = pd.DataFrame(equity_rows)
        trades_df = pd.DataFrame([asdict(trade) for trade in trades])
        completed_trades_df = pd.DataFrame(completed_trade_rows)

        ending_value = (
            float(equity_curve["total_value"].iloc[-1])
            if not equity_curve.empty
            else self.starting_cash
        )

        total_return = calculate_total_return(
            starting_value=self.starting_cash,
            ending_value=ending_value,
        )

        max_drawdown = calculate_max_drawdown(equity_curve["total_value"])

        benchmark_result = run_buy_and_hold_benchmark(
            price_data=price_data,
            starting_cash=self.starting_cash,
        )

        strategy_excess_return_pct = (
            total_return - benchmark_result["benchmark_total_return_pct"]
        )

        metrics = self._build_trade_metrics(
            trades_df=trades_df,
            completed_trades_df=completed_trades_df,
            equity_curve=equity_curve,
        )

        risk_metrics = build_risk_metric_summary(equity_curve)

        warnings: list[str] = []
        long_window = getattr(self.strategy, "long_window", None)
        if isinstance(long_window, (int, float)) and long_window > 0:
            if len(price_data) <= long_window:
                warnings.append(
                    f"Price history ({len(price_data)} bars) is no longer than "
                    f"the long moving-average window ({int(long_window)} bars); "
                    "the long average never fully forms and signals are "
                    "unreliable."
                )
            elif len(price_data) < long_window * 2:
                warnings.append(
                    f"Price history ({len(price_data)} bars) is short relative "
                    f"to the long moving-average window ({int(long_window)} "
                    "bars); early signals use a partially formed average and "
                    "results should be treated with caution."
                )
        if len(trades_df) == 0:
            warnings.append(
                "The strategy made no trades over this period; ending value "
                "simply reflects uninvested cash."
            )

        index_benchmark = self._run_index_benchmark(
            price_data=price_data,
            total_return_pct=total_return,
            warnings=warnings,
        )

        result = {
            "ticker": self.ticker,
            "strategy_name": self.strategy.name,
            "starting_cash": self.starting_cash,
            "ending_value": ending_value,
            "total_return_pct": total_return,
            "max_drawdown_pct": max_drawdown,
            "number_of_trades": len(trades_df),
            "completed_trades": len(completed_trades_df),
            "win_rate_pct": metrics["win_rate_pct"],
            "average_gain": metrics["average_gain"],
            "average_loss": metrics["average_loss"],
            "best_trade": metrics["best_trade"],
            "worst_trade": metrics["worst_trade"],
            "exposure_pct": metrics["exposure_pct"],
            "benchmark_name": benchmark_result["benchmark_name"],
            "benchmark_ending_value": benchmark_result["benchmark_ending_value"],
            "benchmark_total_return_pct": benchmark_result["benchmark_total_return_pct"],
            "benchmark_max_drawdown_pct": benchmark_result["benchmark_max_drawdown_pct"],
            "strategy_excess_return_pct": strategy_excess_return_pct,
            "index_benchmark_ticker": index_benchmark["index_benchmark_ticker"],
            "index_benchmark_ending_value": index_benchmark[
                "index_benchmark_ending_value"
            ],
            "index_benchmark_total_return_pct": index_benchmark[
                "index_benchmark_total_return_pct"
            ],
            "index_benchmark_max_drawdown_pct": index_benchmark[
                "index_benchmark_max_drawdown_pct"
            ],
            "strategy_excess_vs_index_pct": index_benchmark[
                "strategy_excess_vs_index_pct"
            ],
            "index_equity_curve": index_benchmark["index_equity_curve"],
            "annualized_return_pct": risk_metrics["annualized_return_pct"],
            "annualized_volatility_pct": risk_metrics["annualized_volatility_pct"],
            "sharpe_ratio": risk_metrics["sharpe_ratio"],
            "sortino_ratio": risk_metrics["sortino_ratio"],
            "risk_max_drawdown_pct": risk_metrics["max_drawdown_pct"],
            "drawdown_duration": risk_metrics["drawdown_duration"],
            "value_at_risk_95_pct": risk_metrics["value_at_risk_95_pct"],
            "conditional_value_at_risk_95_pct": risk_metrics[
                "conditional_value_at_risk_95_pct"
            ],
            "calmar_ratio": risk_metrics["calmar_ratio"],
            "benchmark_equity_curve": benchmark_result["benchmark_equity_curve"],
            "equity_curve": equity_curve,
            "trades": trades_df,
            "completed_trade_details": completed_trades_df,
            "signals": signals,
            "transaction_cost_bps": self.transaction_cost_bps,
            "slippage_bps": self.slippage_bps,
            "total_costs_paid": float(total_costs_paid),
            "warnings": warnings,
        }

        return result

    def _run_index_benchmark(
        self,
        price_data: pd.DataFrame,
        total_return_pct: float,
        warnings: list[str],
    ) -> dict[str, Any]:
        """Buy-and-hold on the index benchmark over the same window.

        Returns None metrics (and an empty curve) when no benchmark data
        was supplied, so callers can guard on a single None check.
        Invalid supplied data raises, same as invalid price data; the
        page is responsible for degrading gracefully on fetch failure.
        """
        unavailable: dict[str, Any] = {
            "index_benchmark_ticker": None,
            "index_benchmark_ending_value": None,
            "index_benchmark_total_return_pct": None,
            "index_benchmark_max_drawdown_pct": None,
            "strategy_excess_vs_index_pct": None,
            "index_equity_curve": pd.DataFrame(),
        }

        if self.benchmark_price_data is None:
            return unavailable

        # Data was supplied, so name the benchmark even if it turns out
        # unusable for this window.
        unavailable["index_benchmark_ticker"] = self.benchmark_ticker

        if self.benchmark_price_data.empty:
            warnings.append(
                f"Index benchmark ({self.benchmark_ticker}) unavailable "
                "for this window; no benchmark data was returned."
            )
            return unavailable

        self._validate_price_data(self.benchmark_price_data)

        # Align to the strategy's window: same start/end dates, so the
        # comparison is apples-to-apples.
        benchmark_data = self.benchmark_price_data.copy()
        benchmark_data["Date"] = pd.to_datetime(benchmark_data["Date"])
        price_dates = pd.to_datetime(price_data["Date"])
        window_start, window_end = price_dates.min(), price_dates.max()

        benchmark_data = benchmark_data[
            (benchmark_data["Date"] >= window_start)
            & (benchmark_data["Date"] <= window_end)
        ].sort_values("Date")

        if len(benchmark_data) < 2:
            warnings.append(
                f"Index benchmark ({self.benchmark_ticker}) unavailable "
                "for this window; fewer than two benchmark bars fall "
                "inside the backtest period."
            )
            return unavailable

        if benchmark_data["Date"].iloc[0] > window_start:
            warnings.append(
                f"Index benchmark ({self.benchmark_ticker}) history starts "
                f"{benchmark_data['Date'].iloc[0].date()}, after the "
                f"backtest start ({window_start.date()}); the index "
                "comparison covers a shorter window than the strategy."
            )

        index_result = run_buy_and_hold_benchmark(
            price_data=benchmark_data,
            starting_cash=self.starting_cash,
        )

        return {
            "index_benchmark_ticker": self.benchmark_ticker,
            "index_benchmark_ending_value": index_result[
                "benchmark_ending_value"
            ],
            "index_benchmark_total_return_pct": index_result[
                "benchmark_total_return_pct"
            ],
            "index_benchmark_max_drawdown_pct": index_result[
                "benchmark_max_drawdown_pct"
            ],
            "strategy_excess_vs_index_pct": (
                total_return_pct - index_result["benchmark_total_return_pct"]
            ),
            "index_equity_curve": index_result["benchmark_equity_curve"],
        }

    @staticmethod
    def _build_trade_metrics(
        trades_df: pd.DataFrame,
        completed_trades_df: pd.DataFrame,
        equity_curve: pd.DataFrame,
    ) -> dict[str, float]:
        """Build completed-trade and exposure metrics."""
        if completed_trades_df.empty or "pnl" not in completed_trades_df.columns:
            win_rate_pct = 0.0
            average_gain = 0.0
            average_loss = 0.0
            best_trade = 0.0
            worst_trade = 0.0
        else:
            wins = completed_trades_df[completed_trades_df["pnl"] > 0]
            losses = completed_trades_df[completed_trades_df["pnl"] < 0]

            win_rate_pct = (len(wins) / len(completed_trades_df)) * 100
            average_gain = float(wins["pnl"].mean()) if not wins.empty else 0.0
            average_loss = float(losses["pnl"].mean()) if not losses.empty else 0.0
            best_trade = float(completed_trades_df["pnl"].max())
            worst_trade = float(completed_trades_df["pnl"].min())

        if equity_curve.empty or "position_value" not in equity_curve.columns:
            exposure_pct = 0.0
        else:
            invested_rows = equity_curve[equity_curve["position_value"] > 0]
            exposure_pct = (len(invested_rows) / len(equity_curve)) * 100

        return {
            "win_rate_pct": float(win_rate_pct),
            "average_gain": float(average_gain),
            "average_loss": float(average_loss),
            "best_trade": float(best_trade),
            "worst_trade": float(worst_trade),
            "exposure_pct": float(exposure_pct),
        }

    @staticmethod
    def _validate_price_data(price_data: pd.DataFrame) -> None:
        """Validate standardized price input."""
        required_columns = {"Date", "Open", "High", "Low", "Close", "Volume"}
        missing_columns = required_columns - set(price_data.columns)

        if missing_columns:
            raise ValueError(f"Missing required columns: {sorted(missing_columns)}")

        if price_data.empty:
            raise ValueError("price_data cannot be empty")

        if price_data["Close"].isna().any():
            raise ValueError("price_data Close column cannot contain missing values")

        if (price_data["Close"] <= 0).any():
            raise ValueError("price_data Close column must contain positive prices")
