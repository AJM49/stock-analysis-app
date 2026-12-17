"""Strategy-to-paper bridge UI section.

Rendered only inside the owner-gated Paper Trading page
(pages/5_Paper_Trading.py calls require_owner first), so demo
visitors never reach order creation. Price data is cache-only:
zero provider quota.
"""

from __future__ import annotations

import streamlit as st

from database import get_paper_positions
from services.paper_trading_performance import get_paper_equity_snapshots
from services.strategy_paper_bridge import (
    build_equity_comparison,
    create_pending_bridge_order,
    latest_signal_state,
    load_cached_price_history,
    plan_bridge_order,
    process_pending_bridge_orders,
    run_bridge_backtest,
)
from strategies.strategy_registry import STRATEGY_REGISTRY


def render_strategy_bridge(account, risk_settings=None) -> None:
    st.subheader("Strategy → Paper Bridge")
    st.caption(
        "Pick a strategy; the latest signal comes from cached prices only "
        "(no provider quota). Orders queue as pending and fill at the next "
        "cached bar's Open plus costs/slippage — never backdated."
    )

    col_a, col_b, col_c = st.columns(3)
    with col_a:
        ticker = st.text_input("Ticker", value="SPY", key="bridge_ticker").strip().upper()
    with col_b:
        strategy_id = st.selectbox(
            "Strategy",
            options=list(STRATEGY_REGISTRY.keys()),
            format_func=lambda key: STRATEGY_REGISTRY[key]["label"],
            key="bridge_strategy",
        )
    with col_c:
        period = st.selectbox("Cached history", ["6mo", "1y", "2y", "5y"],
                              index=2, key="bridge_period")

    params: dict = {}
    param_specs = STRATEGY_REGISTRY[strategy_id]["params"]
    if param_specs:
        param_cols = st.columns(len(param_specs))
        for col, spec in zip(param_cols, param_specs):
            with col:
                params[spec["name"]] = st.number_input(
                    spec["label"], min_value=spec["min"], max_value=spec["max"],
                    value=spec["default"], step=spec["step"],
                    key=f"bridge_param_{strategy_id}_{spec['name']}",
                )

    col_d, col_e, col_f = st.columns(3)
    with col_d:
        allocation_pct = st.slider("Allocation of cash", 0.05, 1.0, 0.25, 0.05,
                                   key="bridge_allocation")
    with col_e:
        cost_bps = st.number_input("Transaction cost (bps)", 0.0, 500.0, 5.0, 1.0,
                                   key="bridge_cost_bps")
    with col_f:
        slippage_bps = st.number_input("Slippage (bps)", 0.0, 500.0, 5.0, 1.0,
                                       key="bridge_slippage_bps")

    if not ticker:
        st.info("Enter a ticker to read its latest cached signal.")
        return

    history = load_cached_price_history(ticker, period)
    if history.data.empty:
        st.warning(
            f"No cached price data for {ticker}. Run a backtest or the "
            "nightly refresh first — the bridge never spends provider quota."
        )
        return
    st.caption(
        f"Source: {history.source} · {history.rows} bars · as of {history.as_of}"
        + (" · STALE" if history.stale else "")
    )

    try:
        state = latest_signal_state(history.data, strategy_id, params)
    except ValueError as error:
        st.warning(str(error))
        return

    position_qty = next(
        (float(p.quantity) for p in get_paper_positions(account.id)
         if p.ticker == ticker),
        0.0,
    )
    plan = plan_bridge_order(
        state,
        cash_balance=float(account.cash_balance),
        allocation_pct=float(allocation_pct),
        position_quantity=position_qty,
    )

    metric_cols = st.columns(4)
    metric_cols[0].metric("Latest bar signal", {1: "BUY", 0: "HOLD", -1: "SELL"}[state.latest_signal])
    metric_cols[1].metric("Strategy target", "LONG" if state.target_long else "FLAT")
    metric_cols[2].metric("Paper position", f"{position_qty:g} sh")
    metric_cols[3].metric("Planned action", plan.action)
    st.caption(
        f"Last event: {state.last_event_signal:+d} on "
        f"{state.last_event_date.date() if state.last_event_date is not None else '—'} · "
        f"reference close ${state.reference_close:,.2f} · {plan.reason}"
        + (f" Budget ${plan.budget:,.2f} (~{plan.quantity:g} sh at reference)."
           if plan.action == "BUY" else "")
    )

    button_cols = st.columns(2)
    with button_cols[0]:
        if st.button("Queue bridge order (next Open)", disabled=plan.action == "HOLD",
                     key="bridge_queue"):
            result = create_pending_bridge_order(
                account.id, ticker, plan, strategy_id=strategy_id, params=params,
                cost_bps=float(cost_bps), slippage_bps=float(slippage_bps),
            )
            (st.success if result["success"] else st.info)(result["message"])
    with button_cols[1]:
        if st.button("Check pending fills", key="bridge_fills"):
            fills = process_pending_bridge_orders(
                account.id, {ticker: history.data}, risk_settings=risk_settings,
            )
            if not fills:
                st.info("No pending bridge order has a next bar in cache yet.")
            for fill in fills:
                (st.success if fill.get("success") else st.warning)(
                    f"{fill['side']} {fill['quantity']:g} {fill['ticker']} "
                    f"@ ${fill['fill_price']:,.2f} — {fill.get('message', '')}"
                )

    # Backtest vs paper equity (paper = whole account, labeled as such).
    try:
        backtest = run_bridge_backtest(
            history.data, strategy_id=strategy_id, params=params, ticker=ticker,
            starting_cash=float(account.starting_cash),
            allocation_pct=float(allocation_pct),
            cost_bps=float(cost_bps), slippage_bps=float(slippage_bps),
        )
    except ValueError as error:
        st.caption(f"Comparison unavailable: {error}")
        return
    snapshots = get_paper_equity_snapshots(account.id)
    comparison, summary = build_equity_comparison(backtest["equity_curve"], snapshots)
    st.markdown("**Backtest equity vs paper-account equity** (both normalized to 100; "
                "paper is the whole account, not strategy-isolated)")
    if comparison.empty:
        st.caption("No equity history yet.")
        return
    st.line_chart(comparison.set_index("Date"))
    st.caption(
        f"Backtest final: {summary['backtest_final']} · "
        f"Paper final: {summary['paper_final']} · "
        f"Divergence: {summary['divergence_points']} pts"
    )
