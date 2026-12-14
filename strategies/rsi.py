from __future__ import annotations

import pandas as pd

from strategies.base_strategy import BaseStrategy


class RSIStrategy(BaseStrategy):
    """RSI mean-reversion strategy (long-only, event signals).

    RSI uses Wilder's smoothing (exponential, alpha=1/period) — the
    classic formulation most charting platforms show, so values match
    what a learner sees elsewhere.

    Signals: BUY when RSI crosses UP through the oversold level
    (selling exhaustion, momentum turning), SELL when RSI crosses DOWN
    through the overbought level. Crossings only — staying oversold
    does not re-fire, and the engine ignores buys while invested /
    sells while flat.
    """

    name = "RSI Mean Reversion"

    def __init__(
        self,
        period: int = 14,
        oversold: float = 30.0,
        overbought: float = 70.0,
    ):
        if period < 2:
            raise ValueError("period must be at least 2")
        if not 0 < oversold < 100:
            raise ValueError("oversold must be between 0 and 100")
        if not 0 < overbought < 100:
            raise ValueError("overbought must be between 0 and 100")
        if oversold >= overbought:
            raise ValueError("oversold must be less than overbought")

        self.period = int(period)
        self.oversold = float(oversold)
        self.overbought = float(overbought)
        # Engine history-warning compatibility: RSI needs ~2x period
        # bars before Wilder smoothing stabilizes.
        self.long_window = self.period * 2
        self.min_history = self.period * 2

    def generate_signals(self, price_data: pd.DataFrame) -> pd.DataFrame:
        required = {"Date", "Open", "High", "Low", "Close", "Volume"}
        missing = required - set(price_data.columns)
        if missing:
            raise ValueError(f"Missing required columns: {sorted(missing)}")

        signals = price_data.copy()
        delta = signals["Close"].diff()
        gain = delta.clip(lower=0)
        loss = -delta.clip(upper=0)

        # Wilder smoothing.
        avg_gain = gain.ewm(alpha=1 / self.period, min_periods=self.period).mean()
        avg_loss = loss.ewm(alpha=1 / self.period, min_periods=self.period).mean()

        rs = avg_gain / avg_loss.replace(0, pd.NA)
        rsi = 100 - (100 / (1 + rs))
        # No losses at all -> RSI 100; no gains -> 0.
        rsi = rsi.where(avg_loss != 0, 100.0)
        rsi = rsi.where(avg_gain != 0, 0.0)
        # Warmup bars (insufficient data) stay NaN: no signals there.
        rsi = rsi.where(avg_gain.notna() & avg_loss.notna())

        signals["rsi"] = rsi.astype(float)
        signals["signal"] = 0

        previous = signals["rsi"].shift(1)
        buy = (previous <= self.oversold) & (signals["rsi"] > self.oversold)
        sell = (previous >= self.overbought) & (signals["rsi"] < self.overbought)
        signals.loc[buy.fillna(False), "signal"] = 1
        signals.loc[sell.fillna(False), "signal"] = -1
        return signals
