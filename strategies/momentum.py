from __future__ import annotations

import pandas as pd

from strategies.base_strategy import BaseStrategy


class MomentumStrategy(BaseStrategy):
    """Time-series momentum (long-only, event signals).

    BUY when the trailing ``lookback``-bar return crosses above zero
    (trend turned positive), SELL when it crosses below zero.
    Default lookback 126 bars ≈ 6 trading months, the classic
    academic momentum horizon. No skip month — kept simple and
    documented; the engine's next-bar execution already prevents
    trading on the signal bar's close.
    """

    name = "Momentum (Trailing Return)"

    def __init__(self, lookback: int = 126):
        if lookback < 2:
            raise ValueError("lookback must be at least 2")
        self.lookback = int(lookback)
        self.long_window = self.lookback
        self.min_history = self.lookback

    def generate_signals(self, price_data: pd.DataFrame) -> pd.DataFrame:
        required = {"Date", "Open", "High", "Low", "Close", "Volume"}
        missing = required - set(price_data.columns)
        if missing:
            raise ValueError(f"Missing required columns: {sorted(missing)}")

        signals = price_data.copy()
        trailing = signals["Close"] / signals["Close"].shift(self.lookback) - 1
        signals["trailing_return"] = trailing
        signals["signal"] = 0

        previous = trailing.shift(1)
        buy = (previous <= 0) & (trailing > 0)
        sell = (previous >= 0) & (trailing < 0)
        signals.loc[buy.fillna(False), "signal"] = 1
        signals.loc[sell.fillna(False), "signal"] = -1
        return signals
