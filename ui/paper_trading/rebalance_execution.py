"""Streamlit paper-trading dashboard."""

import pandas as pd
import streamlit as st

from ui.owner_access import render_owner_access, require_owner

from database import get_active_paper_account
from database import get_or_create_paper_account
from database import get_paper_orders
from database import get_paper_positions
from database import get_paper_trades
from database import init_database
from database import get_database_session
from market_data import get_current_price
from services.paper_trading_service import execute_market_order
from services.paper_trading_analytics import calculate_paper_trading_analytics
from services.paper_portfolio_exposure import calculate_portfolio_exposure
from services.paper_portfolio_rebalance import calculate_rebalance_plan
from services.paper_rebalance_execution import execute_rebalance_batch
from services.paper_rebalance_execution import validate_rebalance_batch
from services.paper_rebalance_audit import get_rebalance_batch
from services.paper_rebalance_audit import get_rebalance_batches
from services.paper_rebalance_audit import get_rebalance_batch_items
from services.paper_rebalance_audit import json_loads
from services.paper_trading_risk import DEFAULT_RISK_SETTINGS
from services.paper_trading_risk import evaluate_pre_trade_risk
from services.paper_trading_performance import get_paper_equity_snapshots
from services.paper_trading_performance import reset_paper_account
from services.paper_trading_performance import save_equity_snapshot


PAGE_TITLE = "Paper Trading"
DEFAULT_STARTING_CASH = 100000.0

from ui.paper_trading.account import format_currency
from ui.paper_trading.rebalance_helpers import build_portfolio_comparison, build_rebalance_batch_dataframe, build_rebalance_item_dataframe, render_json_settings_table

def render_rebalance_execution_result(account_id):
    """Render the most recent rebalance execution result."""

    state_key = (
        f"last_rebalance_execution_{int(account_id)}"
    )

    result = st.session_state.get(state_key)

    if not result:
        return

    st.markdown("#### Last Rebalance Execution")

    if result.get("success"):
        st.success(result.get("message"))
    else:
        st.warning(result.get("message"))

    summary1, summary2, summary3 = st.columns(3)

    summary1.metric(
        "Filled",
        int(result.get("filled_count", 0)),
    )

    summary2.metric(
        "Failed",
        int(result.get("failed_count", 0)),
    )

    summary3.metric(
        "Not Executed",
        int(result.get("unexecuted_count", 0)),
    )

    audit_uid = result.get("audit_batch_uid")
    audit_status = result.get(
        "audit_status",
        "NOT_CREATED",
    )

    if audit_uid:
        st.caption(
            f"Audit batch: {audit_uid} | "
            f"Audit status: {audit_status}"
        )
    else:
        st.caption(
            f"Audit status: {audit_status}"
        )

    for audit_error in result.get(
        "audit_errors",
        [],
    ):
        st.error(
            "Audit trail warning: "
            + str(audit_error)
        )

    result_rows = []

    for row in result.get("results", []):
        result_rows.append(
            {
                "Ticker": row.get("ticker"),
                "Action": row.get("action"),
                "Quantity": row.get("quantity"),
                "Execution Price": row.get(
                    "execution_price"
                ),
                "Estimated Value": row.get(
                    "estimated_value"
                ),
                "Status": (
                    "FILLED"
                    if row.get("success")
                    else "FAILED"
                ),
                "Order ID": row.get("order_id"),
                "Trade ID": row.get("trade_id"),
                "Realized P/L": row.get(
                    "realized_profit_loss",
                    0.0,
                ),
                "Message": row.get("message"),
            }
        )

    if result_rows:
        result_dataframe = pd.DataFrame(result_rows)

        st.dataframe(
            result_dataframe,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Quantity": (
                    st.column_config.NumberColumn(
                        format="%.6f"
                    )
                ),
                "Execution Price": (
                    st.column_config.NumberColumn(
                        format="$%.2f"
                    )
                ),
                "Estimated Value": (
                    st.column_config.NumberColumn(
                        format="$%.2f"
                    )
                ),
                "Realized P/L": (
                    st.column_config.NumberColumn(
                        format="$%.2f"
                    )
                ),
            },
        )

    if st.button(
        "Clear Execution Result",
        key=f"clear_rebalance_result_{account_id}",
    ):
        st.session_state.pop(state_key, None)
        st.rerun()


def render_rebalance_execution_controls(
    account,
    actionable_rows,
    risk_settings,
    target_allocations,
    rebalance_settings,
):
    """Render guarded selection and execution controls."""

    confirmation_key = (
        f"rebalance_confirmation_{account.id}"
    )
    selection_version_key = (
        f"rebalance_selection_version_{account.id}"
    )
    reset_key = (
        f"reset_rebalance_widgets_{account.id}"
    )

    if selection_version_key not in st.session_state:
        st.session_state[selection_version_key] = 0

    # Widget-bound state must be reset before the widgets
    # are instantiated during this script run.
    if st.session_state.pop(reset_key, False):
        st.session_state[confirmation_key] = ""
        st.session_state[selection_version_key] += 1

    selection_key = (
        f"rebalance_execution_selection_{account.id}_"
        f"{st.session_state[selection_version_key]}"
    )

    st.markdown("#### Rebalance Execution")

    st.warning(
        "Executing selected rows creates real paper orders "
        "and changes paper-account cash and positions."
    )

    render_rebalance_execution_result(account.id)

    if actionable_rows.empty:
        st.info(
            "No actionable BUY or SELL recommendations "
            "are available."
        )
        return

    execution_dataframe = actionable_rows[
        [
            "Ticker",
            "Suggested Action",
            "Suggested Shares",
            "Current Price",
            "Suggested Value",
            "Alert Level",
        ]
    ].copy()

    execution_dataframe.insert(
        0,
        "Execute",
        False,
    )

    edited_execution = st.data_editor(
        execution_dataframe,
        use_container_width=True,
        hide_index=True,
        disabled=[
            "Ticker",
            "Suggested Action",
            "Suggested Shares",
            "Current Price",
            "Suggested Value",
            "Alert Level",
        ],
        column_config={
            "Execute": st.column_config.CheckboxColumn(
                "Execute",
                help=(
                    "Select this recommendation for the "
                    "execution batch."
                ),
                default=False,
            ),
            "Suggested Shares": (
                st.column_config.NumberColumn(
                    format="%.6f"
                )
            ),
            "Current Price": (
                st.column_config.NumberColumn(
                    format="$%.2f"
                )
            ),
            "Suggested Value": (
                st.column_config.NumberColumn(
                    format="$%.2f"
                )
            ),
        },
        key=selection_key,
    )

    selected_dataframe = edited_execution[
        edited_execution["Execute"] == True
    ].copy()

    selected_candidates = selected_dataframe[
        [
            "Ticker",
            "Suggested Action",
            "Suggested Shares",
            "Current Price",
        ]
    ].to_dict(orient="records")

    preview = validate_rebalance_batch(
        account_id=account.id,
        selected_candidates=selected_candidates,
    )

    estimated_net_cash_change = (
        float(preview["estimated_sell_value"])
        - float(preview["estimated_buy_value"])
    )

    preview1, preview2, preview3, preview4 = (
        st.columns(4)
    )

    preview1.metric(
        "Selected Orders",
        len(selected_candidates),
    )

    preview2.metric(
        "Estimated Buys",
        format_currency(
            preview["estimated_buy_value"]
        ),
    )

    preview3.metric(
        "Estimated Sells",
        format_currency(
            preview["estimated_sell_value"]
        ),
    )

    preview4.metric(
        "Estimated Cash Change",
        format_currency(
            estimated_net_cash_change
        ),
        delta=(
            "Cash increase"
            if estimated_net_cash_change > 0
            else (
                "Cash decrease"
                if estimated_net_cash_change < 0
                else "Cash neutral"
            )
        ),
    )

    if selected_candidates:
        if preview["rejected"]:
            st.error(
                "The selected batch contains rejected rows "
                "and cannot be executed."
            )

            for row in preview["rejected"]:
                st.error(
                    f'{row.get("ticker") or "Unknown"}: '
                    f'{row.get("error")}'
                )
        else:
            st.success(
                f'{preview["approved_count"]} selected '
                "recommendation(s) passed preview validation."
            )
    else:
        st.info(
            "Select at least one recommendation to prepare "
            "an execution batch."
        )

    confirmation_phrase = "EXECUTE REBALANCE"

    confirmation = st.text_input(
        f'Type "{confirmation_phrase}" to confirm',
        value="",
        key=confirmation_key,
        disabled=not selected_candidates,
    )

    stop_on_failure = st.toggle(
        "Stop batch after first failed order",
        value=True,
        key=f"rebalance_stop_on_failure_{account.id}",
        help=(
            "Recommended. Previously filled orders are not "
            "automatically reversed if a later order fails."
        ),
    )

    execute_disabled = (
        not selected_candidates
        or bool(preview["rejected"])
        or confirmation.strip().upper()
        != confirmation_phrase
    )

    execute_clicked = st.button(
        "Execute Selected Rebalance Orders",
        type="primary",
        use_container_width=True,
        disabled=execute_disabled,
        key=f"execute_rebalance_batch_{account.id}",
    )

    if not execute_clicked:
        return

    # Validate again immediately before placing orders.
    final_preview = validate_rebalance_batch(
        account_id=account.id,
        selected_candidates=selected_candidates,
    )

    if not final_preview["valid"]:
        st.error(
            "Execution blocked because the selected batch "
            "failed final validation."
        )

        for row in final_preview["rejected"]:
            st.error(
                f'{row.get("ticker") or "Unknown"}: '
                f'{row.get("error")}'
            )

        return

    with st.spinner(
        "Executing selected paper rebalance orders..."
    ):
        execution_result = execute_rebalance_batch(
            account_id=account.id,
            selected_candidates=selected_candidates,
            risk_settings=risk_settings,
            stop_on_failure=stop_on_failure,
            target_allocations=target_allocations,
            rebalance_settings=rebalance_settings,
            cash_balance=float(account.cash_balance),
        )

    state_key = (
        f"last_rebalance_execution_{int(account.id)}"
    )

    st.session_state[state_key] = execution_result

    # Defer widget-bound state resets until the next
    # script run, before the widgets are instantiated.
    st.session_state[reset_key] = True

    st.rerun()


def render_rebalance_history(account_id):
    """Render persistent rebalance batch history and drill-down."""

    st.subheader("Rebalance Audit History")

    all_batches = get_rebalance_batches(
        account_id=account_id,
        limit=500,
    )

    if not all_batches:
        st.info(
            "No persisted rebalance audit batches "
            "are available."
        )
        return

    filter1, filter2, filter3 = st.columns(3)

    available_statuses = sorted(
        {
            str(batch.status)
            for batch in all_batches
            if batch.status
        }
    )

    selected_statuses = filter1.multiselect(
        "Batch Status",
        options=available_statuses,
        default=available_statuses,
        key=f"rebalance_history_status_{account_id}",
    )

    minimum_filled = filter2.number_input(
        "Minimum Filled Orders",
        min_value=0,
        max_value=100000,
        value=0,
        step=1,
        key=f"rebalance_history_min_filled_{account_id}",
    )

    history_limit = filter3.selectbox(
        "Recent Batch Limit",
        options=[10, 25, 50, 100, 250, 500],
        index=2,
        key=f"rebalance_history_limit_{account_id}",
    )

    filtered_batches = [
        batch
        for batch in all_batches
        if (
            (
                not selected_statuses
                or batch.status in selected_statuses
            )
            and int(batch.filled_count or 0)
            >= int(minimum_filled)
        )
    ][:int(history_limit)]

    if not filtered_batches:
        st.warning(
            "No rebalance batches match the "
            "selected filters."
        )
        return

    batch_dataframe = (
        build_rebalance_batch_dataframe(
            filtered_batches
        )
    )

    summary1, summary2, summary3, summary4 = (
        st.columns(4)
    )

    summary1.metric(
        "Visible Batches",
        len(filtered_batches),
    )

    summary2.metric(
        "Filled Orders",
        int(
            batch_dataframe["Filled"]
            .fillna(0)
            .sum()
        ),
    )

    summary3.metric(
        "Failed Orders",
        int(
            batch_dataframe["Failed"]
            .fillna(0)
            .sum()
        ),
    )

    summary4.metric(
        "Estimated Turnover",
        format_currency(
            batch_dataframe[
                "Estimated Buys"
            ].fillna(0).sum()
            + batch_dataframe[
                "Estimated Sells"
            ].fillna(0).sum()
        ),
    )

    st.dataframe(
        batch_dataframe,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Estimated Buys": (
                st.column_config.NumberColumn(
                    format="$%.2f"
                )
            ),
            "Estimated Sells": (
                st.column_config.NumberColumn(
                    format="$%.2f"
                )
            ),
        },
    )

    batch_csv = batch_dataframe.to_csv(
        index=False
    ).encode("utf-8")

    st.download_button(
        "Download Batch History CSV",
        data=batch_csv,
        file_name=(
            f"rebalance_batch_history_"
            f"account_{account_id}.csv"
        ),
        mime="text/csv",
        key=f"download_rebalance_batches_{account_id}",
    )

    batch_options = {
        (
            f"{batch.batch_uid} | "
            f"{batch.status} | "
            f"{batch.created_at}"
        ): batch.id
        for batch in filtered_batches
    }

    selected_label = st.selectbox(
        "Select Batch for Drill-Down",
        options=list(batch_options.keys()),
        key=f"rebalance_history_batch_{account_id}",
    )

    selected_batch_id = batch_options[
        selected_label
    ]

    batch = get_rebalance_batch(
        batch_id=selected_batch_id,
        account_id=account_id,
    )

    if batch is None:
        st.error(
            "The selected rebalance batch "
            "could not be loaded."
        )
        return

    st.markdown("#### Batch Detail")

    detail1, detail2, detail3, detail4 = (
        st.columns(4)
    )

    detail1.metric(
        "Status",
        batch.status,
    )

    detail2.metric(
        "Filled",
        int(batch.filled_count or 0),
    )

    detail3.metric(
        "Failed",
        int(batch.failed_count or 0),
    )

    detail4.metric(
        "Not Executed",
        int(batch.unexecuted_count or 0),
    )

    st.caption(
        f"Batch UID: {batch.batch_uid} | "
        f"Created: {batch.created_at} | "
        f"Completed: {batch.completed_at or 'Not completed'}"
    )

    if batch.result_message:
        st.info(batch.result_message)

    target_allocations = json_loads(
        batch.target_allocations_json,
        default={},
    )

    risk_settings = json_loads(
        batch.risk_settings_json,
        default={},
    )

    rebalance_settings = json_loads(
        batch.rebalance_settings_json,
        default={},
    )

    settings_tab1, settings_tab2, settings_tab3 = (
        st.tabs(
            [
                "Target Allocations",
                "Risk Settings",
                "Rebalance Settings",
            ]
        )
    )

    with settings_tab1:
        if target_allocations:
            allocation_rows = [
                {
                    "Ticker": ticker,
                    "Target Weight %": value,
                }
                for ticker, value in sorted(
                    target_allocations.items()
                )
            ]

            st.dataframe(
                pd.DataFrame(allocation_rows),
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Target Weight %": (
                        st.column_config.NumberColumn(
                            format="%.2f%%"
                        )
                    )
                },
            )
        else:
            st.info(
                "No target allocations were stored."
            )

    with settings_tab2:
        render_json_settings_table(
            "Risk Settings",
            risk_settings,
        )

    with settings_tab3:
        render_json_settings_table(
            "Rebalance Settings",
            rebalance_settings,
        )

    items = get_rebalance_batch_items(
        batch_id=batch.id
    )

    st.markdown("#### Batch Orders and Trades")

    item_dataframe = (
        build_rebalance_item_dataframe(items)
    )

    if item_dataframe.empty:
        st.info(
            "No item records were stored for this batch."
        )
    else:
        st.dataframe(
            item_dataframe,
            use_container_width=True,
            hide_index=True,
            column_config={
                "Requested Quantity": (
                    st.column_config.NumberColumn(
                        format="%.6f"
                    )
                ),
                "Requested Price": (
                    st.column_config.NumberColumn(
                        format="$%.2f"
                    )
                ),
                "Estimated Value": (
                    st.column_config.NumberColumn(
                        format="$%.2f"
                    )
                ),
                "Owned Before": (
                    st.column_config.NumberColumn(
                        format="%.6f"
                    )
                ),
                "Quantity After": (
                    st.column_config.NumberColumn(
                        format="%.6f"
                    )
                ),
                "Cash After": (
                    st.column_config.NumberColumn(
                        format="$%.2f"
                    )
                ),
                "Realized P/L": (
                    st.column_config.NumberColumn(
                        format="$%.2f"
                    )
                ),
            },
        )

        item_csv = item_dataframe.to_csv(
            index=False
        ).encode("utf-8")

        st.download_button(
            "Download Selected Batch Items CSV",
            data=item_csv,
            file_name=(
                f"{batch.batch_uid}_items.csv"
            ),
            mime="text/csv",
            key=(
                f"download_rebalance_items_"
                f"{batch.id}"
            ),
        )

    pre_portfolio = json_loads(
        batch.pre_portfolio_json,
        default={},
    )

    post_portfolio = json_loads(
        batch.post_portfolio_json,
        default={},
    )

    st.markdown("#### Pre/Post Portfolio Comparison")

    cash_before = pre_portfolio.get(
        "cash_balance"
    )
    cash_after = post_portfolio.get(
        "cash_balance"
    )

    cash1, cash2, cash3 = st.columns(3)

    cash1.metric(
        "Cash Before",
        (
            format_currency(cash_before)
            if cash_before is not None
            else "Not stored"
        ),
    )

    cash2.metric(
        "Cash After",
        (
            format_currency(cash_after)
            if cash_after is not None
            else "Not stored"
        ),
    )

    if (
        cash_before is not None
        and cash_after is not None
    ):
        cash_change = (
            float(cash_after)
            - float(cash_before)
        )

        cash3.metric(
            "Cash Change",
            format_currency(cash_change),
        )
    else:
        cash3.metric(
            "Cash Change",
            "Unavailable",
        )

    comparison_dataframe = (
        build_portfolio_comparison(
            pre_portfolio=pre_portfolio,
            post_portfolio=post_portfolio,
        )
    )

    if comparison_dataframe.empty:
        st.info(
            "No pre/post position comparison "
            "is available."
        )
    else:
        changed_only = st.toggle(
            "Show Changed Positions Only",
            value=True,
            key=(
                f"rebalance_changed_only_"
                f"{batch.id}"
            ),
        )

        display_comparison = (
            comparison_dataframe.copy()
        )

        if changed_only:
            display_comparison = (
                display_comparison[
                    display_comparison[
                        "Quantity Change"
                    ].abs() > 1e-9
                ]
            )

        if display_comparison.empty:
            st.info(
                "No position quantities changed "
                "in this batch."
            )
        else:
            st.dataframe(
                display_comparison,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Quantity Before": (
                        st.column_config.NumberColumn(
                            format="%.6f"
                        )
                    ),
                    "Quantity After": (
                        st.column_config.NumberColumn(
                            format="%.6f"
                        )
                    ),
                    "Quantity Change": (
                        st.column_config.NumberColumn(
                            format="%+.6f"
                        )
                    ),
                    "Average Cost Before": (
                        st.column_config.NumberColumn(
                            format="$%.2f"
                        )
                    ),
                    "Average Cost After": (
                        st.column_config.NumberColumn(
                            format="$%.2f"
                        )
                    ),
                    "Realized P/L Before": (
                        st.column_config.NumberColumn(
                            format="$%.2f"
                        )
                    ),
                    "Realized P/L After": (
                        st.column_config.NumberColumn(
                            format="$%.2f"
                        )
                    ),
                    "Realized P/L Change": (
                        st.column_config.NumberColumn(
                            format="$%.2f"
                        )
                    ),
                },
            )
