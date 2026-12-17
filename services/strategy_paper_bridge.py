"""Strategy-to-paper bridge.

Pick a strategy + params + ticker + allocation; read the latest signal
state from CACHED price data only (zero provider quota); queue a paper
order that fills at the NEXT bar's Open plus costs/slippage — the same
friction model the backtester applies (backtesting/engine.py applies
(transaction_cost_bps + slippage_bps) against the trader on both sides;
the engine executes on the next bar, this bridge fills at that next
bar's Open once it exists in cache, never backdated).

Signals in this app are events (1 buy cross, -1 sell cross, 0 hold).
The bridge derives the strategy's current target state from the most
recent event: long after a buy event, flat after a sell event. An
order is planned only when the paper position disagrees with the
target: buy the allocation when target-long and flat, sell the whole
position when target-flat and invested, otherwise hold (no order).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Callable

import pandas as pd

from backtesting.engine import BacktestEngine
from services.market_data_gateway import MarketDataGateway, PriceHistory
from strategies.strategy_registry import build_strategy_from_params

BRIDGE_ORDER_TYPE = "STRATEGY_NEXT_OPEN"
PENDING_STATUS = "PENDING"
DEFAULT_COST_BPS = 5.0
DEFAULT_SLIPPAGE_BPS = 5.0



def parse_strategy_metadata(order: Any) -> dict[str, Any]:
    """Strategy metadata for a bridge order, new column first.

    Legacy pending orders (queued before the strategy_metadata column
    existed, e.g. order #106) carry the JSON in rejection_reason;
    fall back to that so they still fill with their original
    cost/slippage settings.
    """
    for raw in (getattr(order, "strategy_metadata", None),
                getattr(order, "rejection_reason", None)):
        if not raw:
            continue
        try:
            meta = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if isinstance(meta, dict) and "strategy_id" in meta:
            return meta
    return {}


def display_rejection_reason(order: Any) -> str | None:
    """Rejection reason safe to show in order history (never raw JSON)."""
    reason = getattr(order, "rejection_reason", None)
    if not reason:
        return None
    try:
        parsed = json.loads(reason)
    except (TypeError, ValueError):
        return reason
    if isinstance(parsed, dict) and "strategy_id" in parsed:
        # Legacy bridge metadata, not a rejection.
        return None
    return reason


@dataclass
class SignalState:
    latest_signal: int          # signal on the most recent bar
    target_long: bool           # state implied by most recent event
    last_event_signal: int      # 1, -1, or 0 if no event yet
    last_event_date: Any        # Timestamp or None
    as_of_date: Any             # most recent bar date
    reference_close: float      # most recent close (sizing reference)
    bars: int


@dataclass
class BridgePlan:
    action: str                 # "BUY" | "SELL" | "HOLD"
    reason: str
    budget: float = 0.0         # dollars to spend (BUY)
    quantity: float = 0.0       # shares (SELL = whole position;
                                # BUY = estimate at reference close)
    reference_price: float = 0.0


def _validate_bps(cost_bps: float, slippage_bps: float) -> float:
    for name, value in (("cost_bps", cost_bps), ("slippage_bps", slippage_bps)):
        if not 0 <= float(value) < 10_000:
            raise ValueError(f"{name} must be >= 0 and < 10000")
    if float(cost_bps) + float(slippage_bps) >= 10_000:
        raise ValueError("cost_bps + slippage_bps must be < 10000")
    return (float(cost_bps) + float(slippage_bps)) / 10_000.0


def latest_signal_state(
    price_data: pd.DataFrame, strategy_id: str, params: dict | None = None
) -> SignalState:
    """Latest bar signal + target state from cached price data."""
    if price_data is None or price_data.empty:
        raise ValueError("No cached price data for this ticker yet.")
    strategy = build_strategy_from_params(strategy_id, params)
    signals = strategy.generate_signals(price_data)
    signals = signals.sort_values("Date").reset_index(drop=True)
    last = signals.iloc[-1]
    events = signals[signals["signal"].fillna(0).astype(int) != 0]
    if events.empty:
        last_event, last_event_date, target_long = 0, None, False
    else:
        event = events.iloc[-1]
        last_event = int(event["signal"])
        last_event_date = event["Date"]
        target_long = last_event == 1
    return SignalState(
        latest_signal=int(last["signal"]) if pd.notna(last["signal"]) else 0,
        target_long=target_long,
        last_event_signal=last_event,
        last_event_date=last_event_date,
        as_of_date=last["Date"],
        reference_close=float(last["Close"]),
        bars=len(signals),
    )


def plan_bridge_order(
    state: SignalState,
    *,
    cash_balance: float,
    allocation_pct: float,
    position_quantity: float,
) -> BridgePlan:
    """Size the order that moves the paper position to target state."""
    if not 0 < float(allocation_pct) <= 1:
        raise ValueError("allocation_pct must be > 0 and <= 1")
    if state.reference_close <= 0:
        raise ValueError("reference_close must be positive")
    invested = float(position_quantity) > 0
    if state.target_long and not invested:
        budget = round(float(cash_balance) * float(allocation_pct), 2)
        if budget <= 0:
            return BridgePlan("HOLD", "Target is long but no cash available.")
        return BridgePlan(
            action="BUY",
            reason="Strategy target is long and paper position is flat.",
            budget=budget,
            quantity=round(budget / state.reference_close, 6),
            reference_price=state.reference_close,
        )
    if not state.target_long and invested:
        return BridgePlan(
            action="SELL",
            reason="Strategy target is flat and a paper position is open.",
            quantity=round(float(position_quantity), 6),
            reference_price=state.reference_close,
        )
    if state.target_long:
        return BridgePlan("HOLD", "Target is long and already invested.")
    return BridgePlan("HOLD", "Target is flat and no position is open.")


def effective_fill_price(
    side: str, next_open: float, cost_bps: float, slippage_bps: float
) -> float:
    """Next-bar Open adjusted against the trader, backtester-style."""
    rate = _validate_bps(cost_bps, slippage_bps)
    if float(next_open) <= 0:
        raise ValueError("next_open must be positive")
    side = str(side).upper()
    if side == "BUY":
        return round(float(next_open) * (1 + rate), 2)
    if side == "SELL":
        return round(float(next_open) * (1 - rate), 2)
    raise ValueError("side must be BUY or SELL")


def fill_quantity(side: str, budget_or_quantity: float, fill_price: float) -> float:
    """BUY: dollars/effective price (fewer shares, like the engine).
    SELL: the planned share quantity, unchanged."""
    if float(fill_price) <= 0:
        raise ValueError("fill_price must be positive")
    if str(side).upper() == "BUY":
        return round(float(budget_or_quantity) / float(fill_price), 6)
    return round(float(budget_or_quantity), 6)


def load_cached_price_history(ticker: str, period: str = "2y") -> PriceHistory:
    """Cache-only history: live fetcher disabled, zero provider quota."""
    gateway = MarketDataGateway(
        live_fetcher=lambda _t, _p: pd.DataFrame(
            columns=["Date", "Open", "High", "Low", "Close", "Volume"]
        )
    )
    return gateway.get_price_history(ticker, period)


def run_bridge_backtest(
    price_data: pd.DataFrame,
    *,
    strategy_id: str,
    params: dict | None,
    ticker: str,
    starting_cash: float,
    allocation_pct: float,
    cost_bps: float = DEFAULT_COST_BPS,
    slippage_bps: float = DEFAULT_SLIPPAGE_BPS,
) -> dict[str, Any]:
    """Backtest the exact bridge configuration for comparison."""
    _validate_bps(cost_bps, slippage_bps)
    engine = BacktestEngine(
        strategy=build_strategy_from_params(strategy_id, params),
        ticker=ticker,
        starting_cash=float(starting_cash),
        trade_size_pct=float(allocation_pct),
        transaction_cost_bps=float(cost_bps),
        slippage_bps=float(slippage_bps),
    )
    return engine.run(price_data)


def build_equity_comparison(
    backtest_curve: pd.DataFrame, paper_snapshots: list[Any]
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Normalize backtest vs paper-account equity to 100 and compare.

    Paper snapshots are account-level (all activity), not strategy-
    isolated — callers must label them that way. Divergence is final
    normalized paper minus final normalized backtest, in points.
    """
    frames = []
    summary: dict[str, Any] = {
        "backtest_final": None, "paper_final": None, "divergence_points": None,
    }
    if backtest_curve is not None and not backtest_curve.empty:
        bt = backtest_curve[["Date", "total_value"]].copy()
        bt["Date"] = pd.to_datetime(bt["Date"])
        base = float(bt["total_value"].iloc[0])
        if base > 0:
            bt["backtest_equity"] = bt["total_value"] / base * 100
            summary["backtest_final"] = round(float(bt["backtest_equity"].iloc[-1]), 2)
            frames.append(bt[["Date", "backtest_equity"]])
    rows = [
        {"Date": pd.to_datetime(s.snapshot_time),
         "paper_equity_raw": float(s.account_equity)}
        for s in paper_snapshots or []
        if float(getattr(s, "account_equity", 0) or 0) > 0
    ]
    if rows:
        paper = pd.DataFrame(rows).sort_values("Date")
        paper["paper_equity"] = (
            paper["paper_equity_raw"] / float(paper["paper_equity_raw"].iloc[0]) * 100
        )
        summary["paper_final"] = round(float(paper["paper_equity"].iloc[-1]), 2)
        frames.append(paper[["Date", "paper_equity"]])
    if not frames:
        return pd.DataFrame(columns=["Date", "backtest_equity", "paper_equity"]), summary
    merged = frames[0]
    for frame in frames[1:]:
        merged = merged.merge(frame, on="Date", how="outer")
    merged = merged.sort_values("Date").reset_index(drop=True)
    if summary["backtest_final"] is not None and summary["paper_final"] is not None:
        summary["divergence_points"] = round(
            summary["paper_final"] - summary["backtest_final"], 2
        )
    return merged, summary


# -- pending orders (DB; lazy imports keep pure functions light) ------

def create_pending_bridge_order(
    account_id: int,
    ticker: str,
    plan: BridgePlan,
    *,
    strategy_id: str,
    params: dict | None = None,
    cost_bps: float = DEFAULT_COST_BPS,
    slippage_bps: float = DEFAULT_SLIPPAGE_BPS,
    session_factory: Callable | None = None,
) -> dict[str, Any]:
    """Queue a BUY/SELL to fill at the next cached bar's Open.

    HOLD plans create nothing. A duplicate pending bridge order for
    the same account+ticker returns the existing one instead.
    Strategy metadata is stored as JSON in the strategy_metadata
    column; rejection_reason stays clean (None while PENDING).
    """
    _validate_bps(cost_bps, slippage_bps)
    if plan.action == "HOLD":
        return {"success": False, "message": f"Hold — no order created. {plan.reason}",
                "order_id": None}
    from database import PaperOrder, get_database_session

    session = (session_factory or get_database_session)()
    try:
        existing = (
            session.query(PaperOrder)
            .filter(
                PaperOrder.account_id == int(account_id),
                PaperOrder.ticker == ticker.upper(),
                PaperOrder.order_type == BRIDGE_ORDER_TYPE,
                PaperOrder.status == PENDING_STATUS,
            )
            .first()
        )
        if existing is not None:
            return {"success": False,
                    "message": f"A pending bridge order already exists (#{existing.id}).",
                    "order_id": existing.id}
        order = PaperOrder(
            account_id=int(account_id),
            ticker=ticker.upper(),
            side=plan.action,
            order_type=BRIDGE_ORDER_TYPE,
            quantity=plan.quantity,
            requested_price=plan.reference_price,
            executed_price=None,
            order_value=plan.budget if plan.action == "BUY" else None,
            status=PENDING_STATUS,
            rejection_reason=None,
            strategy_metadata=json.dumps({
                "strategy_id": strategy_id, "params": params or {},
                "cost_bps": float(cost_bps), "slippage_bps": float(slippage_bps),
                "reason": plan.reason,
            }),
            submitted_at=datetime.now(timezone.utc).replace(tzinfo=None),
            executed_at=None,
        )
        session.add(order)
        session.commit()
        session.refresh(order)
        return {"success": True,
                "message": (f"Pending {plan.action} queued for {ticker.upper()} — "
                            "fills at the next cached bar's Open plus costs/slippage."),
                "order_id": order.id}
    finally:
        session.close()


def process_pending_bridge_orders(
    account_id: int,
    price_data_by_ticker: dict[str, pd.DataFrame],
    *,
    executor: Callable | None = None,
    session_factory: Callable | None = None,
    risk_settings: Any = None,
) -> list[dict[str, Any]]:
    """Fill pending bridge orders whose next bar now exists in cache.

    A bar qualifies only if its Date is after the order's submission
    date — fills are never backdated to a bar known at queue time.
    Execution goes through paper_trading_service.execute_market_order
    so risk checks, cash/position updates, and trade history apply.
    """
    from database import PaperOrder, get_database_session

    if executor is None:
        from services.paper_trading_service import execute_market_order
        executor = execute_market_order
    session = (session_factory or get_database_session)()
    results: list[dict[str, Any]] = []
    try:
        pending = (
            session.query(PaperOrder)
            .filter(
                PaperOrder.account_id == int(account_id),
                PaperOrder.order_type == BRIDGE_ORDER_TYPE,
                PaperOrder.status == PENDING_STATUS,
            )
            .all()
        )
        for order in pending:
            frame = price_data_by_ticker.get(order.ticker)
            if frame is None or frame.empty:
                continue
            bars = frame.copy()
            bars["Date"] = pd.to_datetime(bars["Date"])
            submitted = order.submitted_at.date() if order.submitted_at else date.min
            future = bars[bars["Date"].dt.date > submitted].sort_values("Date")
            if future.empty:
                continue
            next_bar = future.iloc[0]
            meta = parse_strategy_metadata(order)
            if meta and not getattr(order, "strategy_metadata", None):
                # Legacy order: migrate metadata to its proper column
                # and clear the JSON out of rejection_reason.
                order.strategy_metadata = json.dumps(meta)
                order.rejection_reason = None
            price = effective_fill_price(
                order.side, float(next_bar["Open"]),
                float(meta.get("cost_bps", DEFAULT_COST_BPS)),
                float(meta.get("slippage_bps", DEFAULT_SLIPPAGE_BPS)),
            )
            quantity = fill_quantity(
                order.side,
                float(order.order_value) if order.side == "BUY" else float(order.quantity),
                price,
            )
            result = executor(
                account_id=int(account_id), ticker=order.ticker,
                side=order.side, quantity=quantity, execution_price=price,
                risk_settings=risk_settings,
            )
            order.status = "FILLED" if result.get("success") else "REJECTED"
            order.executed_price = price if result.get("success") else None
            order.executed_at = datetime.now(timezone.utc).replace(tzinfo=None) if result.get("success") else None
            if not result.get("success"):
                order.rejection_reason = str(result.get("message", "Fill rejected."))
            session.commit()
            results.append({"order_id": order.id, "ticker": order.ticker,
                            "side": order.side, "fill_price": price,
                            "quantity": quantity, **result})
        return results
    finally:
        session.close()


def process_all_pending_bridge_orders(
    *,
    executor: Callable | None = None,
    session_factory: Callable | None = None,
    history_loader: Callable | None = None,
) -> dict[str, Any]:
    """Fill every pending bridge order whose next bar is now cached.

    Headless entry point for the nightly refresh: scans all accounts,
    loads each pending ticker's cache-only history once, and delegates
    to process_pending_bridge_orders per account. Idempotent — filled
    orders leave PENDING status, so re-running never double-fills.
    Returns {filled, rejected, still_pending, results}.
    """
    from database import PaperOrder, get_database_session

    loader = history_loader or (lambda t: load_cached_price_history(t).data)
    session = (session_factory or get_database_session)()
    try:
        pending = (
            session.query(PaperOrder.account_id, PaperOrder.ticker)
            .filter(
                PaperOrder.order_type == BRIDGE_ORDER_TYPE,
                PaperOrder.status == PENDING_STATUS,
            )
            .all()
        )
    finally:
        session.close()

    tickers = sorted({str(t).upper() for _, t in pending})
    frames = {ticker: loader(ticker) for ticker in tickers}
    results: list[dict[str, Any]] = []
    for account_id in sorted({int(a) for a, _ in pending}):
        results.extend(process_pending_bridge_orders(
            account_id, frames, executor=executor,
            session_factory=session_factory,
        ))

    session = (session_factory or get_database_session)()
    try:
        still_pending = (
            session.query(PaperOrder)
            .filter(
                PaperOrder.order_type == BRIDGE_ORDER_TYPE,
                PaperOrder.status == PENDING_STATUS,
            )
            .count()
        )
    finally:
        session.close()
    return {
        "filled": sum(1 for r in results if r.get("success")),
        "rejected": sum(1 for r in results if not r.get("success")),
        "still_pending": still_pending,
        "results": results,
    }
