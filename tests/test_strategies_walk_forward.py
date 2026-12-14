from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from backtesting.engine import BacktestEngine
from backtesting.walk_forward import run_walk_forward
from strategies.momentum import MomentumStrategy
from strategies.moving_average import MovingAverageCrossoverStrategy
from strategies.rsi import RSIStrategy
from strategies.strategy_registry import (
    STRATEGY_REGISTRY,
    build_strategy,
    build_strategy_from_params,
)


def frame(closes):
    closes = list(closes)
    return pd.DataFrame({
        "Date": pd.date_range("2026-01-01", periods=len(closes), freq="D"),
        "Open": closes, "High": closes, "Low": closes,
        "Close": closes, "Volume": [1_000_000] * len(closes),
    })


def test_rsi_buy_on_cross_up_through_oversold():
    # Steep decline (RSI -> ~0) then sharp recovery crosses up through 30.
    closes = [100 - i * 2 for i in range(25)] + [52 + i * 3 for i in range(15)]
    out = RSIStrategy(period=14).generate_signals(frame(closes))
    assert out["rsi"].min() < 30
    buys = out[out["signal"] == 1]
    assert len(buys) >= 1
    assert buys.iloc[0]["rsi"] > 30
    # No signals during warmup
    assert (out.iloc[:14]["signal"] == 0).all()


def test_rsi_validation():
    with pytest.raises(ValueError):
        RSIStrategy(period=1)
    with pytest.raises(ValueError):
        RSIStrategy(oversold=70, overbought=30)


def test_momentum_cross_logic():
    closes = [100 - i for i in range(30)] + [71 + i * 2 for i in range(30)]
    out = MomentumStrategy(lookback=10).generate_signals(frame(closes))
    assert (out["signal"] == 1).any()
    first_buy = out[out["signal"] == 1].iloc[0]
    assert first_buy["trailing_return"] > 0
    with pytest.raises(ValueError):
        MomentumStrategy(lookback=1)


def test_registry_schema_and_build():
    assert set(STRATEGY_REGISTRY) == {
        "ma_crossover", "rsi", "momentum", "buy_and_hold"}
    for entry in STRATEGY_REGISTRY.values():
        for p in entry["params"]:
            assert p["min"] <= p["default"] <= p["max"]
        strat = build_strategy_from_params(
            [k for k, v in STRATEGY_REGISTRY.items() if v is entry][0])
        assert strat is not None
    assert isinstance(build_strategy("rsi", period=7), RSIStrategy)
    assert isinstance(build_strategy("Buy and Hold"), object)
    with pytest.raises(ValueError):
        build_strategy_from_params("rsi", {"bogus": 1})
    with pytest.raises(ValueError):
        build_strategy("nope")


def test_engine_signals_override_respected_no_double_shift():
    data = frame([100 + i for i in range(30)])
    override = data.copy()
    override["signal"] = 0
    override.loc[5, "signal"] = 1  # executed signal: buy bar 5 itself
    engine = BacktestEngine(
        strategy=MovingAverageCrossoverStrategy(5, 20), ticker="TEST",
        signals_override=override)
    result = engine.run(data)
    assert len(result["trades"]) == 1
    assert result["trades"].iloc[0]["date"] == data["Date"].iloc[5]
    with pytest.raises(ValueError):
        BacktestEngine(
            strategy=MovingAverageCrossoverStrategy(5, 20), ticker="T",
            signals_override=override.iloc[:10]).run(data)


def test_walk_forward_split_and_degradation():
    rng = np.random.default_rng(7)
    closes = 100 * np.cumprod(1 + rng.normal(0.001, 0.01, 200))
    wf = run_walk_forward(
        frame(closes),
        strategy_factory=lambda: MovingAverageCrossoverStrategy(10, 30),
        ticker="TEST", split_pct=0.7)
    assert wf["train_rows"] == 140 and wf["test_rows"] == 60
    assert wf["split_date"] == frame(closes)["Date"].iloc[140]
    expected = wf["test"]["total_return_pct"] - wf["train"]["total_return_pct"]
    assert wf["degradation"]["return_delta_pct"] == pytest.approx(expected)
    with pytest.raises(ValueError):
        run_walk_forward(frame(closes),
                         lambda: MovingAverageCrossoverStrategy(10, 30),
                         "T", split_pct=0.95)


def test_walk_forward_warmup_uses_presplit_bars():
    # Long decline then rise starting BEFORE split: MA crossover raw
    # signal fires near boundary; test segment must inherit warmup so
    # its first executed signals match full-series computation, unlike
    # a cold-started slice.
    closes = [200 - i for i in range(100)] + [101 + (i * 2) for i in range(100)]
    data = frame(closes)
    strat = MovingAverageCrossoverStrategy(10, 30)
    full = strat.generate_signals(data)
    executed_full = full["signal"].shift(1).fillna(0).astype(int)

    wf = run_walk_forward(
        data, strategy_factory=lambda: MovingAverageCrossoverStrategy(10, 30),
        ticker="TEST", split_pct=0.5)
    test_signals = wf["test"]["signals"]["signal"].reset_index(drop=True)
    expected = executed_full.iloc[100:].reset_index(drop=True)
    pd.testing.assert_series_equal(
        test_signals, expected, check_names=False)
