from __future__ import annotations
from core.app_logging import log_app_error
from database import save_portfolio_scenario, get_portfolio_scenarios, delete_portfolio_scenario, ensure_portfolio_scenario_table, get_portfolio_scenario_database_health, delete_duplicate_portfolio_scenarios, get_app_database_health

import pandas as pd
import streamlit as st

REPORT_SPRINT_VERSION = "Sprint 64"
REPORT_FEATURE_LABEL = "Portfolio Reporting and Decision Support"
import plotly.express as px
from services.portfolio_analytics_service import build_portfolio_risk_flags, build_sector_exposure_dataframe, build_position_weight_dataframe, calculate_portfolio_risk_score
from portfolio import calculate_target_price, missing_portfolio_prices
from portfolio import calculate_stop_loss
from portfolio import calculate_risk_reward

from ui.portfolio.panels import render_empty_state_guidance, render_safe_error

def render_portfolio_what_if_scenario(portfolio_df: pd.DataFrame) -> None:
    """Render portfolio what-if scenario planner without changing saved data."""
    st.subheader("Portfolio What-If Scenario Planner")

    if portfolio_df is None or portfolio_df.empty:
        st.info(
            "No portfolio positions available. Add positions before running "
            "what-if scenarios."
        )
        return

    required_columns = [
        "Ticker",
        "Shares",
        "Buy Price",
        "Current Price",
        "Cost Basis",
        "Current Value",
        "Gain/Loss",
        "Allocation %",
    ]

    missing_columns = [
        column for column in required_columns
        if column not in portfolio_df.columns
    ]

    if missing_columns:
        st.warning(
            "What-if scenario planner unavailable. Missing columns: "
            + ", ".join(missing_columns)
        )
        return

    if st.button(
        "Reset Scenario Inputs",
        key="reset_portfolio_scenario_inputs_button",
    ):
        reset_portfolio_scenario_inputs()

    if "pending_scenario_action" in st.session_state:
        st.session_state["scenario_action_select"] = st.session_state.pop(
            "pending_scenario_action"
        )

    if "pending_scenario_price" in st.session_state:
        st.session_state["scenario_price_input"] = st.session_state.pop(
            "pending_scenario_price"
        )

    scenario_ticker = st.selectbox(
        "Scenario ticker",
        options=portfolio_df["Ticker"].astype(str).tolist(),
        key="scenario_ticker_select",
    )

    scenario_action = st.selectbox(
        "Scenario action",
        options=[
            "Add shares",
            "Reduce shares",
            "Change price",
        ],
        key="scenario_action_select",
    )

    selected_position = portfolio_df[
        portfolio_df["Ticker"].astype(str) == scenario_ticker
    ].iloc[0]

    current_shares = float(selected_position["Shares"])
    current_price = float(selected_position["Current Price"])
    buy_price = float(selected_position["Buy Price"])

    st.caption("Scenario Price Presets")

    preset_col1, preset_col2, preset_col3, preset_col4 = st.columns(4)

    if preset_col1.button("Price -10%", key="scenario_price_minus_10"):
        apply_scenario_price_preset(current_price, -0.10)

    if preset_col2.button("Price +10%", key="scenario_price_plus_10"):
        apply_scenario_price_preset(current_price, 0.10)

    if preset_col3.button("Price -25%", key="scenario_price_minus_25"):
        apply_scenario_price_preset(current_price, -0.25)

    if preset_col4.button("Price +25%", key="scenario_price_plus_25"):
        apply_scenario_price_preset(current_price, 0.25)

    scenario_shares_delta = 0.0
    scenario_price = current_price

    if scenario_action == "Add shares":
        scenario_shares_delta = st.number_input(
            "Shares to add",
            min_value=0.0,
            value=1.0,
            step=1.0,
            key="scenario_add_shares_input",
        )
    elif scenario_action == "Reduce shares":
        scenario_shares_delta = -st.number_input(
            "Shares to reduce",
            min_value=0.0,
            max_value=current_shares,
            value=min(1.0, current_shares),
            step=1.0,
            key="scenario_reduce_shares_input",
        )
    else:
        scenario_price = st.number_input(
            "Scenario current price",
            min_value=0.0,
            value=current_price,
            step=1.0,
            key="scenario_price_input",
        )

    scenario_df = portfolio_df.copy()

    ticker_mask = scenario_df["Ticker"].astype(str) == scenario_ticker

    scenario_df.loc[ticker_mask, "Shares"] = (
        scenario_df.loc[ticker_mask, "Shares"].astype(float)
        + scenario_shares_delta
    )

    scenario_df.loc[ticker_mask, "Shares"] = scenario_df.loc[
        ticker_mask,
        "Shares",
    ].clip(lower=0)

    scenario_df.loc[ticker_mask, "Current Price"] = scenario_price

    scenario_df.loc[ticker_mask, "Cost Basis"] = (
        scenario_df.loc[ticker_mask, "Shares"].astype(float) * buy_price
    )

    scenario_df.loc[ticker_mask, "Current Value"] = (
        scenario_df.loc[ticker_mask, "Shares"].astype(float) * scenario_price
    )

    scenario_df.loc[ticker_mask, "Gain/Loss"] = (
        scenario_df.loc[ticker_mask, "Current Value"].astype(float)
        - scenario_df.loc[ticker_mask, "Cost Basis"].astype(float)
    )

    total_scenario_value = float(scenario_df["Current Value"].sum())

    if total_scenario_value > 0:
        scenario_df["Allocation %"] = (
            scenario_df["Current Value"].astype(float) / total_scenario_value
        ) * 100
    else:
        scenario_df["Allocation %"] = 0.0

    current_total_value = float(portfolio_df["Current Value"].sum())
    current_total_gain_loss = float(portfolio_df["Gain/Loss"].sum())

    scenario_total_value = float(scenario_df["Current Value"].sum())
    scenario_total_gain_loss = float(scenario_df["Gain/Loss"].sum())

    current_risk_score, current_risk_level, _ = calculate_portfolio_risk_score(
        portfolio_df
    )

    scenario_risk_score, scenario_risk_level, scenario_risk_notes = (
        calculate_portfolio_risk_score(scenario_df)
    )

    value_delta = scenario_total_value - current_total_value
    gain_loss_delta = scenario_total_gain_loss - current_total_gain_loss
    risk_delta = scenario_risk_score - current_risk_score

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Scenario Portfolio Value",
        f"${scenario_total_value:,.2f}",
        f"{value_delta:+,.2f}",
    )

    col2.metric(
        "Scenario Gain/Loss",
        f"${scenario_total_gain_loss:,.2f}",
        f"{gain_loss_delta:+,.2f}",
    )

    col3.metric(
        "Scenario Risk Level",
        scenario_risk_level,
        f"{risk_delta:+.0f} points",
    )

    scenario_comparison_summary, scenario_decision = (
        build_scenario_comparison_summary(
            value_delta=value_delta,
            gain_loss_delta=gain_loss_delta,
            risk_delta=risk_delta,
        )
    )

    st.subheader("Scenario Comparison Summary")
    st.info(scenario_comparison_summary)
    st.caption(f"Scenario decision label: {scenario_decision}")

    current_selected_position = portfolio_df[
        portfolio_df["Ticker"].astype(str) == scenario_ticker
    ].iloc[0]

    scenario_selected_position = scenario_df[
        scenario_df["Ticker"].astype(str) == scenario_ticker
    ].iloc[0]

    comparison_rows = [
        {
            "Metric": "Portfolio Value",
            "Current": current_total_value,
            "Scenario": scenario_total_value,
            "Change": value_delta,
        },
        {
            "Metric": "Total Gain/Loss",
            "Current": current_total_gain_loss,
            "Scenario": scenario_total_gain_loss,
            "Change": gain_loss_delta,
        },
        {
            "Metric": "Risk Score",
            "Current": current_risk_score,
            "Scenario": scenario_risk_score,
            "Change": risk_delta,
        },
        {
            "Metric": "Risk Level",
            "Current": current_risk_level,
            "Scenario": scenario_risk_level,
            "Change": scenario_decision,
        },
        {
            "Metric": f"{scenario_ticker} Shares",
            "Current": float(current_selected_position["Shares"]),
            "Scenario": float(scenario_selected_position["Shares"]),
            "Change": (
                float(scenario_selected_position["Shares"])
                - float(current_selected_position["Shares"])
            ),
        },
        {
            "Metric": f"{scenario_ticker} Current Price",
            "Current": float(current_selected_position["Current Price"]),
            "Scenario": float(scenario_selected_position["Current Price"]),
            "Change": (
                float(scenario_selected_position["Current Price"])
                - float(current_selected_position["Current Price"])
            ),
        },
        {
            "Metric": f"{scenario_ticker} Current Value",
            "Current": float(current_selected_position["Current Value"]),
            "Scenario": float(scenario_selected_position["Current Value"]),
            "Change": (
                float(scenario_selected_position["Current Value"])
                - float(current_selected_position["Current Value"])
            ),
        },
        {
            "Metric": f"{scenario_ticker} Allocation %",
            "Current": float(current_selected_position["Allocation %"]),
            "Scenario": float(scenario_selected_position["Allocation %"]),
            "Change": (
                float(scenario_selected_position["Allocation %"])
                - float(current_selected_position["Allocation %"])
            ),
        },
    ]

    scenario_comparison_df = pd.DataFrame(comparison_rows)

    st.subheader("Scenario Baseline Comparison")
    st.dataframe(
        scenario_comparison_df,
        use_container_width=True,
        hide_index=True,
    )

    scenario_threshold_warnings = build_scenario_risk_threshold_warnings(
        scenario_df=scenario_df,
        current_risk_score=current_risk_score,
        scenario_risk_score=scenario_risk_score,
        scenario_risk_level=scenario_risk_level,
    )

    st.subheader("Scenario Risk Threshold Warning")

    if scenario_threshold_warnings:
        for warning in scenario_threshold_warnings:
            st.error(warning)
    else:
        st.success("No major scenario risk thresholds were triggered.")

    scenario_user_notes = st.session_state.get(
        "scenario_user_notes_text_area",
        "",
    )

    scenario_generated_at = pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")
    scenario_filename_timestamp = pd.Timestamp.now().strftime("%Y-%m-%d_%H%M")

    save_col1, save_col2 = st.columns(2)

    if save_col1.button(
        "Save Scenario to Session History",
        key="save_scenario_to_history_button",
    ):
        save_scenario_to_session_history(
            scenario_generated_at=scenario_generated_at,
            scenario_ticker=scenario_ticker,
            scenario_action=scenario_action,
            scenario_total_value=scenario_total_value,
            value_delta=value_delta,
            scenario_total_gain_loss=scenario_total_gain_loss,
            gain_loss_delta=gain_loss_delta,
            scenario_risk_score=scenario_risk_score,
            scenario_risk_level=scenario_risk_level,
            scenario_decision=scenario_decision,
            scenario_user_notes=scenario_user_notes,
        )
        st.success("Scenario saved to this session's history.")

    if save_col2.button(
        "Save Scenario to Database",
        key="save_scenario_to_database_button",
    ):
        saved_to_database = save_portfolio_scenario(
            ticker=scenario_ticker,
            action=scenario_action,
            scenario_portfolio_value=scenario_total_value,
            value_delta=value_delta,
            scenario_gain_loss=scenario_total_gain_loss,
            gain_loss_delta=gain_loss_delta,
            scenario_risk_score=scenario_risk_score,
            scenario_risk_level=scenario_risk_level,
            scenario_decision=scenario_decision,
            scenario_notes=(
                scenario_user_notes.strip()
                if scenario_user_notes.strip()
                else "No user notes entered."
            ),
        )

        if saved_to_database:
            st.success("Scenario saved to database.")
        else:
            st.error("Scenario could not be saved to database.")

    render_scenario_session_history()

    with st.expander("Database Scenario History", expanded=False):
        render_database_scenario_history()

    with st.expander("Scenario risk drivers", expanded=False):
        for note in scenario_risk_notes:
            st.info(note)

    with st.expander("Scenario position table", expanded=False):
        st.dataframe(
            scenario_df,
            use_container_width=True,
            hide_index=True,
        )

    scenario_generated_at = pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")
    scenario_filename_timestamp = pd.Timestamp.now().strftime("%Y-%m-%d_%H%M")

    scenario_summary = f"""Portfolio What-If Scenario Summary

Scenario generated at: {scenario_generated_at}
Scenario ticker: {scenario_ticker}
Scenario action: {scenario_action}

Current portfolio value: ${current_total_value:,.2f}
Scenario portfolio value: ${scenario_total_value:,.2f}
Value change: ${value_delta:,.2f}

Current gain/loss: ${current_total_gain_loss:,.2f}
Scenario gain/loss: ${scenario_total_gain_loss:,.2f}
Gain/loss change: ${gain_loss_delta:,.2f}

Current risk level: {current_risk_level} ({current_risk_score}/100)
Scenario risk level: {scenario_risk_level} ({scenario_risk_score}/100)
Risk score change: {risk_delta:+.0f} point(s)
Scenario decision: {scenario_decision}
Scenario comparison summary: {scenario_comparison_summary}

Scenario threshold warnings:
{chr(10).join(f"- {warning}" for warning in scenario_threshold_warnings) if scenario_threshold_warnings else "- No major scenario risk thresholds were triggered."}

Scenario risk drivers:
{chr(10).join(f"- {note}" for note in scenario_risk_notes)}
"""

    scenario_export_df = scenario_df.copy()
    scenario_export_df.insert(0, "Scenario Generated At", scenario_generated_at)
    scenario_export_df.insert(1, "Scenario Ticker", scenario_ticker)
    scenario_export_df.insert(2, "Scenario Action", scenario_action)
    scenario_export_df.insert(3, "Scenario Risk Score", scenario_risk_score)
    scenario_export_df.insert(4, "Scenario Risk Level", scenario_risk_level)
    scenario_export_df.insert(5, "Scenario Decision", scenario_decision)
    scenario_export_df.insert(6, "Scenario Comparison Summary", scenario_comparison_summary)
    scenario_export_df.insert(
        7,
        "Scenario Threshold Warnings",
        "; ".join(scenario_threshold_warnings)
        if scenario_threshold_warnings
        else "No major scenario risk thresholds were triggered.",
    )

    scenario_csv_data = scenario_export_df.to_csv(index=False).encode("utf-8-sig")

    st.download_button(
        label="Download Scenario Summary TXT",
        data=scenario_summary.encode("utf-8"),
        file_name=f"portfolio_scenario_summary_{scenario_filename_timestamp}.txt",
        mime="text/plain",
        key="download_scenario_summary_txt",
    )

    st.download_button(
        label="Download Scenario Data CSV",
        data=scenario_csv_data,
        file_name=f"portfolio_scenario_data_{scenario_filename_timestamp}.csv",
        mime="text/csv",
        key="download_scenario_data_csv",
    )

    scenario_comparison_csv = scenario_comparison_df.to_csv(
        index=False
    ).encode("utf-8-sig")

    st.download_button(
        label="Download Scenario Comparison CSV",
        data=scenario_comparison_csv,
        file_name=f"portfolio_scenario_comparison_{scenario_filename_timestamp}.csv",
        mime="text/csv",
        key="download_scenario_comparison_csv",
    )

    st.caption(
        "This scenario is temporary and does not change saved portfolio "
        "positions or snapshots. TXT is best for notes. CSV is best for "
        "Excel, Google Sheets, and scenario comparison."
    )


def build_scenario_comparison_summary(
    value_delta: float,
    gain_loss_delta: float,
    risk_delta: int | float,
) -> tuple[str, str]:
    """Build plain-English scenario comparison summary and decision label."""
    if value_delta > 0:
        value_message = f"This scenario increases portfolio value by ${value_delta:,.2f}."
    elif value_delta < 0:
        value_message = f"This scenario decreases portfolio value by ${abs(value_delta):,.2f}."
    else:
        value_message = "This scenario leaves portfolio value unchanged."

    if gain_loss_delta > 0:
        gain_loss_message = (
            f"This scenario improves unrealized gain/loss by ${gain_loss_delta:,.2f}."
        )
    elif gain_loss_delta < 0:
        gain_loss_message = (
            f"This scenario weakens unrealized gain/loss by ${abs(gain_loss_delta):,.2f}."
        )
    else:
        gain_loss_message = "This scenario leaves unrealized gain/loss unchanged."

    if risk_delta > 0:
        risk_message = f"This scenario raises risk score by {risk_delta:.0f} point(s)."
    elif risk_delta < 0:
        risk_message = f"This scenario reduces risk score by {abs(risk_delta):.0f} point(s)."
    else:
        risk_message = "This scenario leaves risk score unchanged."

    if risk_delta >= 15:
        decision = "Risky scenario"
        decision_message = (
            "Decision: risky scenario. Review concentration, sector exposure, "
            "or missing price data before acting."
        )
    elif value_delta > 0 and gain_loss_delta >= 0 and risk_delta <= 0:
        decision = "Favorable scenario"
        decision_message = (
            "Decision: favorable scenario. Value improves without increasing "
            "the risk score."
        )
    elif value_delta < 0 and gain_loss_delta < 0:
        decision = "Unfavorable scenario"
        decision_message = (
            "Decision: unfavorable scenario. Value and gain/loss both decline."
        )
    else:
        decision = "Neutral scenario"
        decision_message = (
            "Decision: neutral scenario. Review the trade-off between value, "
            "gain/loss, and risk before acting."
        )

    summary = (
        f"{value_message} {gain_loss_message} {risk_message} "
        f"{decision_message}"
    )

    return summary, decision


def build_scenario_risk_threshold_warnings(
    scenario_df: pd.DataFrame,
    current_risk_score: int | float,
    scenario_risk_score: int | float,
    scenario_risk_level: str,
) -> list[str]:
    """Build threshold warnings for risky what-if scenarios."""
    warnings = []

    risk_delta = float(scenario_risk_score) - float(current_risk_score)

    if risk_delta >= 15:
        warnings.append(
            f"Risk score increases by {risk_delta:.0f} point(s), which is a major risk jump."
        )

    if scenario_risk_level == "High Risk":
        warnings.append(
            "Scenario risk level becomes High Risk."
        )

    if "Allocation %" in scenario_df.columns and "Ticker" in scenario_df.columns:
        largest_position = scenario_df.sort_values(
            by="Allocation %",
            ascending=False,
        ).iloc[0]

        ticker = str(largest_position["Ticker"])
        allocation_pct = float(largest_position["Allocation %"])

        if allocation_pct >= 50:
            warnings.append(
                f"Largest position warning: {ticker} becomes {allocation_pct:.2f}% of the portfolio."
            )

    try:
        sector_df = build_sector_exposure_dataframe(scenario_df)
    except Exception:
        sector_df = pd.DataFrame()

    if sector_df is not None and not sector_df.empty:
        if "Sector" in sector_df.columns and "Exposure %" in sector_df.columns:
            largest_sector = sector_df.sort_values(
                by="Exposure %",
                ascending=False,
            ).iloc[0]

            sector = str(largest_sector["Sector"])
            exposure_pct = float(largest_sector["Exposure %"])

            if exposure_pct >= 50:
                warnings.append(
                    f"Sector exposure warning: {sector} becomes {exposure_pct:.2f}% of the portfolio."
                )

    if "Price Status" in scenario_df.columns:
        missing_price_count = int(
            (scenario_df["Price Status"] == "Missing").sum()
        )

        if missing_price_count > 0:
            warnings.append(
                f"{missing_price_count} scenario position(s) have missing price data."
            )

    return warnings


def reset_portfolio_scenario_inputs() -> None:
    """Reset what-if scenario planner widget state."""
    scenario_keys = [
        "scenario_ticker_select",
        "scenario_action_select",
        "scenario_add_shares_input",
        "scenario_reduce_shares_input",
        "scenario_price_input",
        "pending_scenario_action",
        "pending_scenario_price",
    ]

    for key in scenario_keys:
        if key in st.session_state:
            del st.session_state[key]

    st.rerun()


def apply_scenario_price_preset(current_price: float, percent_change: float) -> None:
    """Store a pending scenario price preset and rerun safely."""
    scenario_price = current_price * (1 + percent_change)

    if scenario_price < 0:
        scenario_price = 0.0

    st.session_state["pending_scenario_action"] = "Change price"
    st.session_state["pending_scenario_price"] = float(scenario_price)

    st.rerun()


def save_scenario_to_session_history(
    scenario_generated_at: str,
    scenario_ticker: str,
    scenario_action: str,
    scenario_total_value: float,
    value_delta: float,
    scenario_total_gain_loss: float,
    gain_loss_delta: float,
    scenario_risk_score: int | float,
    scenario_risk_level: str,
    scenario_decision: str,
    scenario_user_notes: str,
) -> None:
    """Save a what-if scenario record to session-state history."""
    if "portfolio_scenario_history" not in st.session_state:
        st.session_state["portfolio_scenario_history"] = []

    st.session_state["portfolio_scenario_history"].append(
        {
            "Scenario Generated At": scenario_generated_at,
            "Ticker": scenario_ticker,
            "Action": scenario_action,
            "Scenario Portfolio Value": float(scenario_total_value),
            "Value Delta": float(value_delta),
            "Scenario Gain/Loss": float(scenario_total_gain_loss),
            "Gain/Loss Delta": float(gain_loss_delta),
            "Scenario Risk Score": float(scenario_risk_score),
            "Scenario Risk Level": scenario_risk_level,
            "Scenario Decision": scenario_decision,
            "Scenario Notes": (
                scenario_user_notes.strip()
                if scenario_user_notes.strip()
                else "No user notes entered."
            ),
        }
    )


def render_scenario_session_history() -> None:
    """Render saved what-if scenarios from session-state history."""
    scenario_history = st.session_state.get("portfolio_scenario_history", [])

    st.subheader("Scenario History")

    if not scenario_history:
        render_empty_state_guidance(
            title="No scenarios saved in this session yet.",
            message=(
                "Session scenario history is temporary. It is useful for "
                "quick comparisons before saving stronger scenarios to the database."
            ),
            next_steps=[
                "Run a what-if scenario.",
                "Add notes if needed.",
                "Click Save Scenario to Session History.",
                "Use Save Scenario to Database for persistent storage.",
            ],
        )
        return

    scenario_history_df = pd.DataFrame(scenario_history)

    risk_options = ["All Risk Levels"] + sorted(
        scenario_history_df["Scenario Risk Level"].dropna().astype(str).unique().tolist()
    )

    decision_options = ["All Decisions"] + sorted(
        scenario_history_df["Scenario Decision"].dropna().astype(str).unique().tolist()
    )

    filter_col1, filter_col2 = st.columns(2)

    selected_risk_filter = filter_col1.selectbox(
        "Scenario history risk filter",
        options=risk_options,
        index=0,
        key="scenario_history_risk_filter",
    )

    selected_decision_filter = filter_col2.selectbox(
        "Scenario history decision filter",
        options=decision_options,
        index=0,
        key="scenario_history_decision_filter",
    )

    filtered_history_df = scenario_history_df.copy()

    if selected_risk_filter != "All Risk Levels":
        filtered_history_df = filtered_history_df[
            filtered_history_df["Scenario Risk Level"].astype(str) == selected_risk_filter
        ]

    if selected_decision_filter != "All Decisions":
        filtered_history_df = filtered_history_df[
            filtered_history_df["Scenario Decision"].astype(str) == selected_decision_filter
        ]

    st.caption(
        f"Showing {len(filtered_history_df)} of {len(scenario_history_df)} saved scenario(s)."
    )

    if filtered_history_df.empty:
        st.warning("No saved scenarios match the selected filters.")
    else:
        summary_col1, summary_col2, summary_col3 = st.columns(3)

        scenario_count = len(filtered_history_df)
        average_risk_score = filtered_history_df["Scenario Risk Score"].mean()
        total_value_delta = filtered_history_df["Value Delta"].sum()

        summary_col1.metric("Saved Scenarios", scenario_count)
        summary_col2.metric("Average Risk Score", f"{average_risk_score:.0f}/100")
        summary_col3.metric("Total Value Delta", f"${total_value_delta:,.2f}")

        best_scenario = filtered_history_df.sort_values(
            by="Value Delta",
            ascending=False,
        ).iloc[0]

        worst_scenario = filtered_history_df.sort_values(
            by="Value Delta",
            ascending=True,
        ).iloc[0]

        st.markdown("**Best saved scenario by value delta:**")
        st.info(
            f"{best_scenario['Ticker']} | {best_scenario['Action']} | "
            f"Value Delta: ${float(best_scenario['Value Delta']):,.2f} | "
            f"Risk: {best_scenario['Scenario Risk Level']} "
            f"({float(best_scenario['Scenario Risk Score']):.0f}/100)"
        )

        st.markdown("**Worst saved scenario by value delta:**")
        st.warning(
            f"{worst_scenario['Ticker']} | {worst_scenario['Action']} | "
            f"Value Delta: ${float(worst_scenario['Value Delta']):,.2f} | "
            f"Risk: {worst_scenario['Scenario Risk Level']} "
            f"({float(worst_scenario['Scenario Risk Score']):.0f}/100)"
        )

        st.dataframe(
            filtered_history_df,
            use_container_width=True,
            hide_index=True,
        )

        scenario_history_timestamp = pd.Timestamp.now().strftime("%Y-%m-%d_%H%M")

        st.download_button(
            label="Download Filtered Scenario History CSV",
            data=filtered_history_df.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"portfolio_filtered_scenario_history_{scenario_history_timestamp}.csv",
            mime="text/csv",
            key="download_filtered_scenario_history_csv",
        )

    if st.button(
        "Clear Scenario History",
        key="clear_portfolio_scenario_history_button",
    ):
        st.session_state["portfolio_scenario_history"] = []
        st.rerun()


def render_database_scenario_history(limit: int = 100) -> None:
    """Render saved what-if scenarios from the database."""
    st.subheader("Saved Scenario Database History")

    with st.expander("Scenario Database Health and Cleanup", expanded=False):
        render_database_scenario_cleanup_panel()

    try:
        scenarios = get_portfolio_scenarios(limit=limit)
    except Exception as error:
        render_safe_error(
            message="Database scenario history could not be loaded.",
            error=error,
            context="render_database_scenario_history",
        )
        return

    if not scenarios:
        render_empty_state_guidance(
            title="No database-saved scenarios yet.",
            message=(
                "Persistent scenario history will appear here after you save "
                "what-if scenarios to the database."
            ),
            next_steps=[
                "Open the Portfolio What-If Scenario Planner.",
                "Run a price, add-shares, or reduce-shares scenario.",
                "Add scenario notes if needed.",
                "Click Save Scenario to Database.",
            ],
        )
        return

    scenario_rows = []

    for scenario in scenarios:
        scenario_rows.append(
            {
                "ID": scenario.id,
                "Scenario Date": scenario.scenario_date,
                "Ticker": scenario.ticker,
                "Action": scenario.action,
                "Scenario Portfolio Value": scenario.scenario_portfolio_value,
                "Value Delta": scenario.value_delta,
                "Scenario Gain/Loss": scenario.scenario_gain_loss,
                "Gain/Loss Delta": scenario.gain_loss_delta,
                "Scenario Risk Score": scenario.scenario_risk_score,
                "Scenario Risk Level": scenario.scenario_risk_level,
                "Scenario Decision": scenario.scenario_decision,
                "Scenario Notes": scenario.scenario_notes,
            }
        )

    scenario_db_df = pd.DataFrame(scenario_rows)

    ticker_options = ["All Tickers"] + sorted(
        scenario_db_df["Ticker"].dropna().astype(str).unique().tolist()
    )

    risk_options = ["All Risk Levels"] + sorted(
        scenario_db_df["Scenario Risk Level"].dropna().astype(str).unique().tolist()
    )

    decision_options = ["All Decisions"] + sorted(
        scenario_db_df["Scenario Decision"].dropna().astype(str).unique().tolist()
    )

    database_scenario_notes_search = st.text_input(
        "Database scenario search",
        value="",
        placeholder="Search ticker, action, risk level, decision, notes, or date",
        key="database_scenario_notes_search",
    )

    filter_col1, filter_col2, filter_col3 = st.columns(3)

    selected_ticker_filter = filter_col1.selectbox(
        "Database scenario ticker filter",
        options=ticker_options,
        index=0,
        key="database_scenario_ticker_filter",
    )

    selected_risk_filter = filter_col2.selectbox(
        "Database scenario risk filter",
        options=risk_options,
        index=0,
        key="database_scenario_risk_filter",
    )

    selected_decision_filter = filter_col3.selectbox(
        "Database scenario decision filter",
        options=decision_options,
        index=0,
        key="database_scenario_decision_filter",
    )

    filtered_db_df = scenario_db_df.copy()

    if selected_ticker_filter != "All Tickers":
        filtered_db_df = filtered_db_df[
            filtered_db_df["Ticker"].astype(str) == selected_ticker_filter
        ]

    if selected_risk_filter != "All Risk Levels":
        filtered_db_df = filtered_db_df[
            filtered_db_df["Scenario Risk Level"].astype(str) == selected_risk_filter
        ]

    if selected_decision_filter != "All Decisions":
        filtered_db_df = filtered_db_df[
            filtered_db_df["Scenario Decision"].astype(str) == selected_decision_filter
        ]

    if database_scenario_notes_search.strip():
        search_term = database_scenario_notes_search.strip().lower()

        searchable_columns = [
            "Ticker",
            "Action",
            "Scenario Risk Level",
            "Scenario Decision",
            "Scenario Notes",
            "Scenario Date",
        ]

        available_search_columns = [
            column
            for column in searchable_columns
            if column in filtered_db_df.columns
        ]

        search_text = filtered_db_df[available_search_columns].apply(
            lambda row: " ".join(row.astype(str).tolist()),
            axis=1,
        )

        filtered_db_df = filtered_db_df[
            search_text.str.lower().str.contains(
                search_term,
                na=False,
                regex=False,
            )
        ]

    st.caption(
        f"Showing {len(filtered_db_df)} of {len(scenario_db_df)} database-saved scenario(s). "
        f"Search: {database_scenario_notes_search or 'None'}."
    )

    if filtered_db_df.empty:
        st.warning("No database-saved scenarios match the selected filters.")
    else:
        summary_col1, summary_col2, summary_col3 = st.columns(3)

        database_scenario_count = len(filtered_db_df)
        database_average_risk_score = filtered_db_df["Scenario Risk Score"].mean()
        database_total_value_delta = filtered_db_df["Value Delta"].sum()

        summary_col1.metric("Database Scenarios", database_scenario_count)
        summary_col2.metric(
            "Average DB Risk Score",
            f"{database_average_risk_score:.0f}/100",
        )
        summary_col3.metric(
            "Total DB Value Delta",
            f"${database_total_value_delta:,.2f}",
        )

        best_database_scenario = filtered_db_df.sort_values(
            by="Value Delta",
            ascending=False,
        ).iloc[0]

        worst_database_scenario = filtered_db_df.sort_values(
            by="Value Delta",
            ascending=True,
        ).iloc[0]

        st.markdown("**Best database scenario by value delta:**")
        st.info(
            f"{best_database_scenario['Ticker']} | "
            f"{best_database_scenario['Action']} | "
            f"Value Delta: ${float(best_database_scenario['Value Delta']):,.2f} | "
            f"Risk: {best_database_scenario['Scenario Risk Level']} "
            f"({float(best_database_scenario['Scenario Risk Score']):.0f}/100)"
        )

        st.markdown("**Worst database scenario by value delta:**")
        st.warning(
            f"{worst_database_scenario['Ticker']} | "
            f"{worst_database_scenario['Action']} | "
            f"Value Delta: ${float(worst_database_scenario['Value Delta']):,.2f} | "
            f"Risk: {worst_database_scenario['Scenario Risk Level']} "
            f"({float(worst_database_scenario['Scenario Risk Score']):.0f}/100)"
        )

        st.dataframe(
            filtered_db_df,
            use_container_width=True,
            hide_index=True,
        )

        st.subheader("Database Scenario Decision Dashboard")

        decision_summary_df = (
            filtered_db_df.groupby("Scenario Decision", dropna=False)
            .agg(
                Scenario_Count=("ID", "count"),
                Average_Risk_Score=("Scenario Risk Score", "mean"),
                Total_Value_Delta=("Value Delta", "sum"),
                Average_Value_Delta=("Value Delta", "mean"),
            )
            .reset_index()
        )

        risk_summary_df = (
            filtered_db_df.groupby("Scenario Risk Level", dropna=False)
            .agg(
                Scenario_Count=("ID", "count"),
                Average_Risk_Score=("Scenario Risk Score", "mean"),
                Total_Value_Delta=("Value Delta", "sum"),
                Average_Value_Delta=("Value Delta", "mean"),
            )
            .reset_index()
        )

        ticker_summary_df = (
            filtered_db_df.groupby("Ticker", dropna=False)
            .agg(
                Scenario_Count=("ID", "count"),
                Average_Risk_Score=("Scenario Risk Score", "mean"),
                Total_Value_Delta=("Value Delta", "sum"),
                Average_Value_Delta=("Value Delta", "mean"),
            )
            .reset_index()
            .sort_values(by="Total_Value_Delta", ascending=False)
        )

        positive_scenario_count = int((filtered_db_df["Value Delta"] > 0).sum())
        negative_scenario_count = int((filtered_db_df["Value Delta"] < 0).sum())
        neutral_scenario_count = int((filtered_db_df["Value Delta"] == 0).sum())

        polarity_col1, polarity_col2, polarity_col3 = st.columns(3)
        polarity_col1.metric("Positive Value Scenarios", positive_scenario_count)
        polarity_col2.metric("Negative Value Scenarios", negative_scenario_count)
        polarity_col3.metric("Neutral Value Scenarios", neutral_scenario_count)

        with st.expander("Scenario Decision Summary", expanded=False):
            st.dataframe(
                decision_summary_df,
                use_container_width=True,
                hide_index=True,
            )

        with st.expander("Scenario Risk Level Summary", expanded=False):
            st.dataframe(
                risk_summary_df,
                use_container_width=True,
                hide_index=True,
            )

        with st.expander("Scenario Ticker Summary", expanded=False):
            st.dataframe(
                ticker_summary_df,
                use_container_width=True,
                hide_index=True,
            )

        st.subheader("Database Scenario Trend Charts")

        trend_df = filtered_db_df.copy()
        trend_df["Scenario Date"] = pd.to_datetime(
            trend_df["Scenario Date"],
            errors="coerce",
        )
        trend_df = trend_df.dropna(subset=["Scenario Date"])
        trend_df = trend_df.sort_values(by="Scenario Date")

        if trend_df.empty:
            st.info("No valid scenario dates available for trend charts.")
        else:
            chart_df = trend_df.set_index("Scenario Date")

            with st.expander("Scenario Value Delta Over Time", expanded=False):
                st.line_chart(chart_df["Value Delta"])

            with st.expander("Scenario Risk Score Over Time", expanded=False):
                st.line_chart(chart_df["Scenario Risk Score"])

            with st.expander("Scenario Gain/Loss Delta Over Time", expanded=False):
                st.line_chart(chart_df["Gain/Loss Delta"])

        scenario_db_timestamp = pd.Timestamp.now().strftime("%Y-%m-%d_%H%M")

        database_report_summary = f"""Database Scenario Report Summary

Report generated at: {pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")}

Filters:
Ticker filter: {selected_ticker_filter}
Risk filter: {selected_risk_filter}
Decision filter: {selected_decision_filter}
Search term: {database_scenario_notes_search or "None"}

Scenario summary:
Total matching scenarios: {len(filtered_db_df)}
Average risk score: {database_average_risk_score:.0f}/100
Total value delta: ${database_total_value_delta:,.2f}
Positive value scenarios: {positive_scenario_count}
Negative value scenarios: {negative_scenario_count}
Neutral value scenarios: {neutral_scenario_count}
Trend chart records: {len(trend_df) if "trend_df" in locals() else 0}

Best database scenario:
Ticker: {best_database_scenario['Ticker']}
Action: {best_database_scenario['Action']}
Value delta: ${float(best_database_scenario['Value Delta']):,.2f}
Risk level: {best_database_scenario['Scenario Risk Level']}
Risk score: {float(best_database_scenario['Scenario Risk Score']):.0f}/100
Decision: {best_database_scenario['Scenario Decision']}

Worst database scenario:
Ticker: {worst_database_scenario['Ticker']}
Action: {worst_database_scenario['Action']}
Value delta: ${float(worst_database_scenario['Value Delta']):,.2f}
Risk level: {worst_database_scenario['Scenario Risk Level']}
Risk score: {float(worst_database_scenario['Scenario Risk Score']):.0f}/100
Decision: {worst_database_scenario['Scenario Decision']}
"""

        st.subheader("Database Scenario Reporting Pack")

        st.download_button(
            label="Download Database Scenario Report TXT",
            data=database_report_summary.encode("utf-8"),
            file_name=f"portfolio_database_scenario_report_{scenario_db_timestamp}.txt",
            mime="text/plain",
            key="download_database_scenario_report_txt",
        )

        st.download_button(
            label="Download Decision Summary CSV",
            data=decision_summary_df.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"portfolio_database_scenario_decision_summary_{scenario_db_timestamp}.csv",
            mime="text/csv",
            key="download_database_scenario_decision_summary_csv",
        )

        st.download_button(
            label="Download Risk Summary CSV",
            data=risk_summary_df.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"portfolio_database_scenario_risk_summary_{scenario_db_timestamp}.csv",
            mime="text/csv",
            key="download_database_scenario_risk_summary_csv",
        )

        st.download_button(
            label="Download Ticker Summary CSV",
            data=ticker_summary_df.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"portfolio_database_scenario_ticker_summary_{scenario_db_timestamp}.csv",
            mime="text/csv",
            key="download_database_scenario_ticker_summary_csv",
        )

        st.download_button(
            label="Download Filtered Database Scenario History CSV",
            data=filtered_db_df.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"portfolio_filtered_database_scenario_history_{scenario_db_timestamp}.csv",
            mime="text/csv",
            key="download_filtered_database_scenario_history_csv",
        )

    scenario_ids = scenario_db_df["ID"].tolist()

    st.divider()
    st.subheader("Delete Database Scenario")

    selected_scenario_id = st.selectbox(
        "Select database scenario ID to delete",
        options=scenario_ids,
        key="delete_database_scenario_selectbox",
    )

    selected_delete_row = scenario_db_df[
        scenario_db_df["ID"] == selected_scenario_id
    ]

    if not selected_delete_row.empty:
        selected_delete_record = selected_delete_row.iloc[0]

        st.warning(
            "You are preparing to delete this saved database scenario. "
            "This action removes the record from persistent storage."
        )

        st.dataframe(
            selected_delete_row,
            use_container_width=True,
            hide_index=True,
        )

        confirm_database_delete = st.checkbox(
            "Confirm database scenario deletion",
            value=False,
            key="confirm_database_scenario_deletion_checkbox",
        )

        if st.button(
            "Delete Selected Database Scenario",
            key="delete_database_scenario_button",
            disabled=not confirm_database_delete,
        ):
            deleted = delete_portfolio_scenario(int(selected_scenario_id))

            if deleted:
                st.success(
                    f"Deleted database scenario ID {int(selected_scenario_id)}."
                )
                st.rerun()
            else:
                st.error("Selected database scenario could not be deleted.")


def render_database_scenario_cleanup_panel() -> None:
    """Render scenario database health and cleanup controls."""
    st.subheader("Scenario Database Health and Cleanup")

    try:
        health = get_portfolio_scenario_database_health()
    except Exception as error:
        render_safe_error(
            message="Scenario database health check could not be loaded.",
            error=error,
            context="render_database_scenario_cleanup_panel",
        )
        return

    health_col1, health_col2 = st.columns(2)

    health_col1.metric(
        "Scenario Table Status",
        "Ready" if health.get("table_ready") else "Needs Repair",
    )

    health_col2.metric(
        "Saved Scenario Records",
        int(health.get("scenario_count", 0)),
    )

    if not health.get("table_ready"):
        st.error(
            "The portfolio_scenarios table is not ready. "
            "Use the repair button below before saving more scenarios."
        )
    else:
        st.success("Scenario database table is ready.")

    if st.button(
        "Repair Scenario Database Table",
        key="repair_scenario_database_table_button",
    ):
        repaired = ensure_portfolio_scenario_table()

        if repaired:
            st.success("Scenario database table verified or repaired.")
            st.rerun()
        else:
            st.error("Scenario database table repair failed.")

    st.divider()

    st.warning(
        "Duplicate cleanup keeps the oldest matching scenario and removes later duplicate records. "
        "Use this only after reviewing your saved scenario history."
    )

    confirm_duplicate_cleanup = st.checkbox(
        "Confirm duplicate scenario cleanup",
        value=False,
        key="confirm_duplicate_scenario_cleanup_checkbox",
    )

    if st.button(
        "Delete Duplicate Scenario Records",
        key="delete_duplicate_scenario_records_button",
        disabled=not confirm_duplicate_cleanup,
    ):
        deleted_count, cleanup_message = delete_duplicate_portfolio_scenarios()

        if deleted_count > 0:
            st.success(cleanup_message)
            st.rerun()
        else:
            st.info(cleanup_message)


def build_scenario_action_plan(
    scenario_decision: str,
    scenario_risk_level: str,
    scenario_threshold_warnings: list[str],
) -> list[str]:
    """Build a simple action checklist for a what-if scenario."""
    action_plan = []

    if scenario_decision == "Favorable scenario":
        action_plan.append("Confirm the scenario aligns with your portfolio goal.")
        action_plan.append("Review whether the position size remains reasonable.")
        action_plan.append("Consider saving a portfolio snapshot before acting.")
    elif scenario_decision == "Risky scenario":
        action_plan.append("Do not act until the risk drivers are reviewed.")
        action_plan.append("Reduce position or sector concentration before proceeding.")
        action_plan.append("Compare a smaller version of this scenario.")
    elif scenario_decision == "Unfavorable scenario":
        action_plan.append("Review why value and gain/loss decline.")
        action_plan.append("Consider rejecting this scenario or testing a smaller change.")
        action_plan.append("Check whether the downside is intentional.")
    else:
        action_plan.append("Review the trade-off between value, gain/loss, and risk.")
        action_plan.append("Compare this scenario against a smaller adjustment.")
        action_plan.append("Use the exported report before making a decision.")

    if scenario_risk_level == "High Risk":
        action_plan.append("High Risk scenario: verify concentration before acting.")

    if scenario_threshold_warnings:
        action_plan.append(
            "Resolve threshold warnings before treating this scenario as actionable."
        )

    return action_plan
