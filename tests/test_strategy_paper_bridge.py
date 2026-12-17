"""Strategy-to-paper bridge: signal -> plan -> pending -> next-Open fill."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from db.models import Base, PaperOrder
from services.strategy_paper_bridge import (
    SignalState,
    build_equity_comparison,
    create_pending_bridge_order,
    effective_fill_price,
    fill_quantity,
    latest_signal_state,
    plan_bridge_order,
    process_pending_bridge_orders,
)


def _frame(closes, start="2026-01-01"):
    dates = pd.date_range(start, periods=len(closes), freq="B")
    return pd.DataFrame({
        "Date": dates,
        "Open": closes, "High": closes, "Low": closes,
        "Close": closes, "Volume": [1000] * len(closes),
    })


def _state(target_long, reference=100.0):
    return SignalState(
        latest_signal=0, target_long=target_long,
        last_event_signal=1 if target_long else -1,
        last_event_date=None, as_of_date=None,
        reference_close=reference, bars=10,
    )


def test_latest_signal_state_buy_and_hold_targets_long():
    state = latest_signal_state(_frame([100.0] * 30), "buy_and_hold")
    assert state.target_long is True
    assert state.last_event_signal == 1
    assert state.latest_signal == 0  # event was on bar 1, latest is hold


def test_latest_signal_state_empty_raises():
    with pytest.raises(ValueError):
        latest_signal_state(_frame([]), "buy_and_hold")


def test_buy_sizing_uses_allocation_of_cash():
    plan = plan_bridge_order(_state(True), cash_balance=10_000,
                             allocation_pct=0.25, position_quantity=0)
    assert plan.action == "BUY"
    assert plan.budget == 2_500.0
    assert plan.quantity == 25.0  # at $100 reference


def test_hold_when_target_matches_position():
    invested = plan_bridge_order(_state(True), cash_balance=10_000,
                                 allocation_pct=0.25, position_quantity=5)
    flat = plan_bridge_order(_state(False), cash_balance=10_000,
                             allocation_pct=0.25, position_quantity=0)
    assert invested.action == "HOLD"
    assert flat.action == "HOLD"  # sell signal, no position -> no order


def test_sell_only_when_position_open_sells_whole_position():
    plan = plan_bridge_order(_state(False), cash_balance=10_000,
                             allocation_pct=0.25, position_quantity=7.5)
    assert plan.action == "SELL"
    assert plan.quantity == 7.5


def test_slippage_and_costs_applied_against_trader():
    # 5 + 5 bps = 0.10% friction, same model as the backtester.
    assert effective_fill_price("BUY", 100.0, 5, 5) == 100.10
    assert effective_fill_price("SELL", 100.0, 5, 5) == 99.90
    # Same budget buys fewer shares at the effective price.
    assert fill_quantity("BUY", 2_500.0, 100.10) < 25.0
    assert fill_quantity("SELL", 7.5, 99.90) == 7.5


@pytest.fixture()
def session_factory():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine, tables=[PaperOrder.__table__])
    return sessionmaker(bind=engine)


def test_hold_creates_no_order(session_factory):
    plan = plan_bridge_order(_state(True), cash_balance=10_000,
                             allocation_pct=0.25, position_quantity=5)
    result = create_pending_bridge_order(
        1, "SPY", plan, strategy_id="buy_and_hold",
        session_factory=session_factory,
    )
    assert result["success"] is False
    assert result["order_id"] is None


def test_pending_buy_fills_at_next_bar_open_not_before(session_factory):
    plan = plan_bridge_order(_state(True), cash_balance=10_000,
                             allocation_pct=0.25, position_quantity=0)
    created = create_pending_bridge_order(
        1, "SPY", plan, strategy_id="buy_and_hold",
        session_factory=session_factory,
    )
    assert created["success"] is True
    # Duplicate pending is refused.
    dupe = create_pending_bridge_order(
        1, "SPY", plan, strategy_id="buy_and_hold",
        session_factory=session_factory,
    )
    assert dupe["success"] is False

    calls = []

    def fake_executor(**kwargs):
        calls.append(kwargs)
        return {"success": True, "message": "filled"}

    today = datetime.now(timezone.utc).date()
    # Only bars up to today: no fill (never backdated).
    same_day = _frame([100.0], start=str(today))
    assert process_pending_bridge_orders(
        1, {"SPY": same_day}, executor=fake_executor,
        session_factory=session_factory,
    ) == []
    assert calls == []

    # Next bar exists: fill at its Open + 10bps, quantity from budget.
    tomorrow = today + timedelta(days=1)
    future = _frame([200.0], start=str(tomorrow))
    fills = process_pending_bridge_orders(
        1, {"SPY": future}, executor=fake_executor,
        session_factory=session_factory,
    )
    assert len(fills) == 1
    assert fills[0]["fill_price"] == 200.20
    assert calls[0]["quantity"] == round(2_500.0 / 200.20, 6)
    session = session_factory()
    order = session.query(PaperOrder).one()
    assert order.status == "FILLED"
    assert order.executed_price == 200.20
    session.close()


def test_equity_comparison_normalizes_and_diverges():
    curve = pd.DataFrame({
        "Date": pd.date_range("2026-01-01", periods=2, freq="B"),
        "total_value": [10_000.0, 11_000.0],
    })
    snapshots = [
        SimpleNamespace(snapshot_time=datetime(2026, 1, 1), account_equity=100_000.0),
        SimpleNamespace(snapshot_time=datetime(2026, 1, 2), account_equity=105_000.0),
    ]
    merged, summary = build_equity_comparison(curve, snapshots)
    assert summary["backtest_final"] == 110.0
    assert summary["paper_final"] == 105.0
    assert summary["divergence_points"] == -5.0
    assert list(merged.columns) == ["Date", "backtest_equity", "paper_equity"]


def test_metadata_round_trip_new_column(session_factory):
    import json as _json

    from services.strategy_paper_bridge import (
        display_rejection_reason,
        parse_strategy_metadata,
    )

    plan = plan_bridge_order(_state(True), cash_balance=10_000,
                             allocation_pct=0.25, position_quantity=0)
    created = create_pending_bridge_order(
        1, "SPY", plan, strategy_id="ma_crossover",
        params={"short_window": 20, "long_window": 50},
        cost_bps=5, slippage_bps=5, session_factory=session_factory,
    )
    assert created["success"] is True
    session = session_factory()
    order = session.query(PaperOrder).one()
    assert order.rejection_reason is None
    meta = parse_strategy_metadata(order)
    assert meta["strategy_id"] == "ma_crossover"
    assert meta["params"] == {"short_window": 20, "long_window": 50}
    assert _json.loads(order.strategy_metadata)["cost_bps"] == 5.0
    assert display_rejection_reason(order) is None
    session.close()


def test_legacy_rejection_reason_metadata_still_fills(session_factory):
    """Order #106 shape: metadata JSON in rejection_reason, column NULL."""
    import json as _json

    from services.strategy_paper_bridge import display_rejection_reason

    session = session_factory()
    legacy = PaperOrder(
        account_id=1, ticker="ANT", side="SELL",
        order_type="STRATEGY_NEXT_OPEN", quantity=1.0,
        requested_price=129.22, status="PENDING",
        rejection_reason=_json.dumps({
            "strategy_id": "ma_crossover",
            "params": {"short_window": 20, "long_window": 50},
            "cost_bps": 5, "slippage_bps": 5,
            "reason": "Strategy target is flat and a paper position is open.",
        }),
        strategy_metadata=None,
        submitted_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    session.add(legacy)
    session.commit()
    # History display is clean even before the fill.
    assert display_rejection_reason(legacy) is None
    session.close()

    calls = []

    def fake_executor(**kwargs):
        calls.append(kwargs)
        return {"success": True, "message": "filled"}

    tomorrow = datetime.now(timezone.utc).date() + timedelta(days=1)
    fills = process_pending_bridge_orders(
        1, {"ANT": _frame([100.0], start=str(tomorrow))},
        executor=fake_executor, session_factory=session_factory,
    )
    assert len(fills) == 1
    # SELL fills at next Open minus 10bps friction from legacy metadata.
    assert fills[0]["fill_price"] == 99.90
    session = session_factory()
    order = session.query(PaperOrder).one()
    assert order.status == "FILLED"
    assert order.rejection_reason is None
    assert _json.loads(order.strategy_metadata)["strategy_id"] == "ma_crossover"
    session.close()


def test_display_rejection_reason_keeps_real_rejections():
    from services.strategy_paper_bridge import display_rejection_reason

    rejected = SimpleNamespace(
        rejection_reason="Order value exceeds buying power",
        strategy_metadata=None,
    )
    assert display_rejection_reason(rejected) == (
        "Order value exceeds buying power"
    )
    clean = SimpleNamespace(rejection_reason=None, strategy_metadata="{}")
    assert display_rejection_reason(clean) is None


def test_process_all_pending_fills_once_idempotent(session_factory):
    from services.strategy_paper_bridge import process_all_pending_bridge_orders
    plan = plan_bridge_order(_state(True), cash_balance=10_000,
                             allocation_pct=0.25, position_quantity=0)
    assert create_pending_bridge_order(
        1, "SPY", plan, strategy_id="buy_and_hold",
        session_factory=session_factory)["success"]
    calls = []
    def fake_executor(**kwargs):
        calls.append(kwargs)
        return {"success": True, "message": "filled"}
    tomorrow = datetime.now(timezone.utc).date() + timedelta(days=1)
    loader = lambda t: _frame([200.0], start=str(tomorrow))
    first = process_all_pending_bridge_orders(
        executor=fake_executor, session_factory=session_factory,
        history_loader=loader)
    assert first["filled"] == 1 and first["still_pending"] == 0
    second = process_all_pending_bridge_orders(
        executor=fake_executor, session_factory=session_factory,
        history_loader=loader)
    assert second["filled"] == 0 and second["still_pending"] == 0
    assert len(calls) == 1  # never double-fills
