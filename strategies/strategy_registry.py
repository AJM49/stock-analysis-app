from __future__ import annotations

from typing import Any

from strategies.base_strategy import BaseStrategy
from strategies.buy_and_hold import BuyAndHoldStrategy
from strategies.momentum import MomentumStrategy
from strategies.moving_average import MovingAverageCrossoverStrategy
from strategies.rsi import RSIStrategy

# Registry entries carry a parameter schema so the UI can build its
# controls from data instead of hard-coding widgets per strategy.
# Param schema: {name, label, min, max, default, step}
STRATEGY_REGISTRY: dict[str, dict[str, Any]] = {
    "ma_crossover": {
        "label": "Moving Average Crossover",
        "class": MovingAverageCrossoverStrategy,
        "params": [
            {"name": "short_window", "label": "Short Moving Average Window",
             "min": 2, "max": 100, "default": 20, "step": 1},
            {"name": "long_window", "label": "Long Moving Average Window",
             "min": 5, "max": 300, "default": 50, "step": 1},
        ],
    },
    "rsi": {
        "label": "RSI Mean Reversion",
        "class": RSIStrategy,
        "params": [
            {"name": "period", "label": "RSI Period",
             "min": 2, "max": 50, "default": 14, "step": 1},
            {"name": "oversold", "label": "Oversold Level (buy cross up)",
             "min": 5, "max": 45, "default": 30, "step": 1},
            {"name": "overbought", "label": "Overbought Level (sell cross down)",
             "min": 55, "max": 95, "default": 70, "step": 1},
        ],
    },
    "momentum": {
        "label": "Momentum (Trailing Return)",
        "class": MomentumStrategy,
        "params": [
            {"name": "lookback", "label": "Lookback (bars)",
             "min": 10, "max": 504, "default": 126, "step": 1},
        ],
    },
    "buy_and_hold": {
        "label": "Buy and Hold",
        "class": BuyAndHoldStrategy,
        "params": [],
    },
}


def get_available_strategies() -> dict[str, type[BaseStrategy]]:
    """Return available strategy classes keyed by display label.

    Kept for backward compatibility (comparison module/tests).
    """
    return {entry["label"]: entry["class"] for entry in STRATEGY_REGISTRY.values()}


def build_strategy(strategy_name: str, **kwargs) -> BaseStrategy:
    """Build by registry id OR display label (backward compatible)."""
    if strategy_name in STRATEGY_REGISTRY:
        return STRATEGY_REGISTRY[strategy_name]["class"](**kwargs)
    strategies = get_available_strategies()
    if strategy_name not in strategies:
        available = ", ".join(STRATEGY_REGISTRY.keys())
        raise ValueError(
            f"Unknown strategy: {strategy_name}. Available strategies: {available}"
        )
    return strategies[strategy_name](**kwargs)


def build_strategy_from_params(
    strategy_id: str, params: dict[str, Any] | None = None
) -> BaseStrategy:
    """Build from registry id + param dict, filling schema defaults."""
    if strategy_id not in STRATEGY_REGISTRY:
        raise ValueError(f"Unknown strategy id: {strategy_id}")
    entry = STRATEGY_REGISTRY[strategy_id]
    merged = {p["name"]: p["default"] for p in entry["params"]}
    if params:
        unknown = set(params) - set(merged)
        if unknown:
            raise ValueError(
                f"Unknown params for {strategy_id}: {sorted(unknown)}"
            )
        merged.update(params)
    return entry["class"](**merged)
