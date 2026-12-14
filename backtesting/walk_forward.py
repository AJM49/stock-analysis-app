from __future__ import annotations

from typing import Any, Callable

import pandas as pd

from backtesting.engine import BacktestEngine
from strategies.base_strategy import BaseStrategy

"""Walk-forward (train/test split) evaluation.

Why warmup matters: indicators at the start of the test segment need
bars from BEFORE the split. Naively slicing price_data at the split
and running the strategy on the test slice alone cold-starts every
moving average / RSI / momentum window, biasing early test signals
(they'd differ from what a live trader, who saw the prior bars,
would have done). So: generate signals ONCE on the full series,
shift to executed (next-bar) signals on the full series, then slice
prices+signals for train and test and hand each slice to the engine
via signals_override. A raw signal on the last train bar therefore
executes on the first test bar, exactly as it would live.

Note on honesty: parameters are NOT fitted on train here — the same
user-chosen params run on both segments. This split answers "did it
work in the later period too?", the first anti-overfitting check,
not a full optimization walk-forward.
"""


def run_walk_forward(
    price_data: pd.DataFrame,
    strategy_factory: Callable[[], BaseStrategy],
    ticker: str,
    split_pct: float = 0.7,
    benchmark_price_data: pd.DataFrame | None = None,
    **engine_kwargs: Any,
) -> dict[str, Any]:
    if not 0.3 <= split_pct <= 0.9:
        raise ValueError("split_pct must be between 0.3 and 0.9")
    if len(price_data) < 20:
        raise ValueError("price_data too short for a walk-forward split")

    data = price_data.reset_index(drop=True)
    split_idx = int(len(data) * split_pct)
    split_idx = min(max(split_idx, 10), len(data) - 10)

    strategy = strategy_factory()
    raw = strategy.generate_signals(data)
    executed = raw.copy()
    executed["signal"] = executed["signal"].shift(1).fillna(0).astype(int)

    def _run(slice_data: pd.DataFrame, slice_signals: pd.DataFrame) -> dict:
        engine = BacktestEngine(
            strategy=strategy_factory(),
            ticker=ticker,
            benchmark_price_data=benchmark_price_data,
            signals_override=slice_signals.reset_index(drop=True),
            **engine_kwargs,
        )
        return engine.run(slice_data.reset_index(drop=True))

    train = _run(data.iloc[:split_idx], executed.iloc[:split_idx])
    test = _run(data.iloc[split_idx:], executed.iloc[split_idx:])

    def _delta(key: str) -> float | None:
        a, b = train.get(key), test.get(key)
        if a is None or b is None:
            return None
        return float(b) - float(a)

    return {
        "train": train,
        "test": test,
        "split_date": data["Date"].iloc[split_idx],
        "train_rows": split_idx,
        "test_rows": len(data) - split_idx,
        "split_pct": split_pct,
        "degradation": {
            "return_delta_pct": _delta("total_return_pct"),
            "excess_vs_buy_hold_delta_pct": _delta("strategy_excess_return_pct"),
            "excess_vs_spy_delta_pct": _delta("strategy_excess_vs_index_pct"),
            "sharpe_delta": _delta("sharpe_ratio"),
            "max_drawdown_delta_pct": _delta("max_drawdown_pct"),
        },
    }
