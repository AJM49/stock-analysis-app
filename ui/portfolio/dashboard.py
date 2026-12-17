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

from ui.portfolio.export import render_portfolio_export
from ui.portfolio.formatting import format_portfolio_dataframe, make_arrow_safe
from ui.portfolio.panels import render_deployment_checklist_panel, render_empty_state_guidance, render_portfolio_help_text, render_portfolio_user_guide_panel, render_production_status_banner, render_project_metadata_panel
from ui.portfolio.risk import render_portfolio_concentration_score, render_portfolio_risk_alert_banner, render_portfolio_risk_flags, render_portfolio_risk_recommendations, render_portfolio_risk_score, render_sector_concentration_warning
from ui.portfolio.scenarios import render_portfolio_what_if_scenario

def render_portfolio_dashboard(portfolio_df):
    """Render the full portfolio analytics dashboard."""
    st.subheader("Portfolio Analytics")
    render_production_status_banner()

    with st.expander("Deployment Checklist", expanded=False):
        render_deployment_checklist_panel()

    with st.expander("Portfolio User Guide", expanded=False):
        render_portfolio_user_guide_panel()

    with st.expander("Project Metadata", expanded=False):
        render_project_metadata_panel()

    if portfolio_df is None or portfolio_df.empty:
        render_empty_state_guidance(
            title="No portfolio positions available yet.",
            message=(
                "The portfolio dashboard will activate after at least one "
                "position is added from the sidebar."
            ),
            next_steps=[
                "Use the Portfolio section in the sidebar.",
                "Add a ticker, share count, and buy price.",
                "Refresh saved prices after adding positions.",
                "Return here to view value, gain/loss, risk, and scenarios.",
            ],
        )
        return

    if missing_portfolio_prices(portfolio_df).any():
        render_missing_price_warning(portfolio_df)
        col1, col2, col3 = st.columns(3)
        col1.metric("Total Current Value (incomplete)", "N/A")
        col2.metric("Total Cost Basis", f"${portfolio_df['Cost Basis'].sum():,.2f}")
        col3.metric("Total Gain/Loss (incomplete)", "N/A")
        st.caption("Risk and allocation need prices for all positions.")
        render_portfolio_table(portfolio_df)
        return

    if portfolio_df.get("Price Status", pd.Series(dtype=str)).eq("Historical close").any():
        st.warning("Portfolio values include historical closes. See price dates in the portfolio table.")

    total_cost_basis = float(portfolio_df["Cost Basis"].sum())
    total_current_value = float(portfolio_df["Current Value"].sum())
    total_gain_loss = float(portfolio_df["Gain/Loss"].sum())

    if total_cost_basis > 0:
        total_gain_loss_pct = (total_gain_loss / total_cost_basis) * 100
    else:
        total_gain_loss_pct = 0.0

    summary_col1, summary_col2, summary_col3 = st.columns(3)

    summary_col1.metric(
        "Total Current Value",
        f"${total_current_value:,.2f}",
    )

    summary_col2.metric(
        "Total Cost Basis",
        f"${total_cost_basis:,.2f}",
    )

    summary_col3.metric(
        "Total Gain/Loss",
        f"${total_gain_loss:,.2f}",
        f"{total_gain_loss_pct:.2f}%",
    )

    render_portfolio_risk_alert_banner(portfolio_df)
    render_portfolio_executive_summary(portfolio_df)

    with st.expander("Portfolio What-If Scenario Planner", expanded=False):
        render_portfolio_what_if_scenario(portfolio_df)

    st.divider()

    with st.expander("Portfolio Overview", expanded=True):
        render_portfolio_help_text("Portfolio Overview")
        render_best_worst_performer_summary(portfolio_df)
        render_unrealized_gain_loss_summary(portfolio_df)

    with st.expander("Risk Intelligence", expanded=True):
        render_portfolio_help_text("Risk Intelligence")
        render_portfolio_risk_score(portfolio_df)
        render_portfolio_risk_recommendations(portfolio_df)
        render_portfolio_concentration_score(portfolio_df)
        render_sector_concentration_warning(portfolio_df)
        render_missing_price_warning(portfolio_df)
        render_portfolio_risk_flags(portfolio_df)

    with st.expander("Allocation and Exposure", expanded=True):
        render_portfolio_help_text("Allocation and Exposure")
        render_portfolio_allocation_chart(portfolio_df)
        render_position_weight_summary(portfolio_df)
        render_sector_exposure_summary(portfolio_df)

    with st.expander("Portfolio Export", expanded=False):
        render_portfolio_help_text("Portfolio Export")
        render_portfolio_export(portfolio_df)

    with st.expander("Portfolio Table", expanded=False):
        render_portfolio_help_text("Portfolio Table")
        render_portfolio_table(portfolio_df)


def render_missing_price_warning(portfolio_df: pd.DataFrame) -> None:
    """Warn when portfolio positions are missing current price data."""
    if portfolio_df is None or portfolio_df.empty:
        return

    if "Price Status" not in portfolio_df.columns:
        return

    missing_price_df = portfolio_df[
        portfolio_df["Price Status"] == "Missing"
    ]

    if missing_price_df.empty:
        return

    missing_tickers = ", ".join(
        missing_price_df["Ticker"].astype(str).tolist()
    )

    st.warning(
        "Missing current price data for: "
        + missing_tickers
        + ". Portfolio values and gains are incomplete until those prices are available."
    )


def render_unrealized_gain_loss_summary(portfolio_df: pd.DataFrame) -> None:
    """Render unrealized gain/loss portfolio summary."""
    st.subheader("Unrealized Gain/Loss")

    if portfolio_df is None or portfolio_df.empty:
        st.info("No unrealized gain/loss data available yet.")
        return

    required_columns = [
        "Ticker",
        "Cost Basis",
        "Current Value",
        "Gain/Loss",
        "Gain/Loss %",
    ]

    missing_columns = [
        column for column in required_columns
        if column not in portfolio_df.columns
    ]

    if missing_columns:
        st.info(
            "Portfolio gain/loss data is missing required columns: "
            + ", ".join(missing_columns)
        )
        return

    total_cost_basis = float(portfolio_df["Cost Basis"].sum())
    total_current_value = float(portfolio_df["Current Value"].sum())
    total_gain_loss = float(portfolio_df["Gain/Loss"].sum())

    if total_cost_basis > 0:
        portfolio_return_pct = (total_gain_loss / total_cost_basis) * 100
    else:
        portfolio_return_pct = 0.0

    winning_positions = portfolio_df[portfolio_df["Gain/Loss"] > 0]
    losing_positions = portfolio_df[portfolio_df["Gain/Loss"] < 0]

    best_dollar_position = portfolio_df.sort_values(
        by="Gain/Loss",
        ascending=False,
    ).iloc[0]

    worst_dollar_position = portfolio_df.sort_values(
        by="Gain/Loss",
        ascending=True,
    ).iloc[0]

    gain_col1, gain_col2, gain_col3, gain_col4 = st.columns(4)

    gain_col1.metric(
        "Unrealized Gain/Loss",
        f"${total_gain_loss:,.2f}",
        f"{portfolio_return_pct:.2f}%",
    )

    gain_col2.metric(
        "Current Value",
        f"${total_current_value:,.2f}",
    )

    gain_col3.metric(
        "Winning Positions",
        str(len(winning_positions)),
    )

    gain_col4.metric(
        "Losing Positions",
        str(len(losing_positions)),
    )

    perf_col1, perf_col2 = st.columns(2)

    best_gain_loss = float(best_dollar_position["Gain/Loss"])
    worst_gain_loss = float(worst_dollar_position["Gain/Loss"])

    perf_col1.metric(
        "Best Dollar Performer",
        str(best_dollar_position["Ticker"]),
        f"${best_gain_loss:,.2f}",
    )

    perf_col2.metric(
        "Worst Dollar Performer",
        str(worst_dollar_position["Ticker"]),
        f"${worst_gain_loss:,.2f}",
    )

    performance_df = portfolio_df[
        [
            "Ticker",
            "Cost Basis",
            "Current Value",
            "Gain/Loss",
            "Gain/Loss %",
        ]
    ].copy()

    performance_df = performance_df.sort_values(
        by="Gain/Loss",
        ascending=False,
    )

    formatted_df = performance_df.copy()

    formatted_df["Cost Basis"] = formatted_df["Cost Basis"].map(
        lambda value: f"${value:,.2f}"
    )
    formatted_df["Current Value"] = formatted_df["Current Value"].map(
        lambda value: f"${value:,.2f}"
    )
    formatted_df["Gain/Loss"] = formatted_df["Gain/Loss"].map(
        lambda value: f"${value:,.2f}"
    )
    formatted_df["Gain/Loss %"] = formatted_df["Gain/Loss %"].map(
        lambda value: f"{value:.2f}%"
    )

    st.dataframe(formatted_df, use_container_width=True)


def render_position_weight_summary(portfolio_df: pd.DataFrame) -> None:
    """Render portfolio position weight by ticker."""
    st.subheader("Position Weight by Ticker")

    try:
        weight_df = build_position_weight_dataframe(portfolio_df)
    except ValueError as error:
        st.info(str(error))
        return

    if weight_df.empty:
        st.info("No position weight data available yet.")
        return

    display_df = weight_df.copy()

    display_df["Current Value"] = display_df["Current Value"].map(
        lambda value: f"${value:,.2f}"
    )

    display_df["Allocation %"] = display_df["Allocation %"].map(
        lambda value: f"{value:.2f}%"
    )

    st.dataframe(display_df, use_container_width=True)

    largest_position = weight_df.iloc[0]
    largest_allocation = float(largest_position["Allocation %"])
    largest_ticker = str(largest_position["Ticker"])

    if largest_allocation >= 50:
        st.warning(
            "Concentration risk detected: "
            + largest_ticker
            + " is more than 50% of the portfolio."
        )
    elif largest_allocation >= 25:
        st.info(
            "Largest position watch: "
            + largest_ticker
            + " is above 25% of the portfolio."
        )
    else:
        st.success("No major single-position concentration risk detected.")


def render_sector_exposure_summary(portfolio_df: pd.DataFrame) -> None:
    """Render portfolio sector exposure summary."""
    st.subheader("Sector Exposure")

    try:
        sector_df = build_sector_exposure_dataframe(portfolio_df)
    except ValueError as error:
        st.info(str(error))
        return

    if sector_df.empty:
        st.info("No sector exposure data available yet.")
        return

    fig = px.pie(
        sector_df,
        names="Sector",
        values="Current Value",
        title="Exposure by Sector",
        hole=0.35,
    )

    st.plotly_chart(fig, use_container_width=True)

    display_df = sector_df.copy()

    display_df["Current Value"] = display_df["Current Value"].map(
        lambda value: f"${value:,.2f}"
    )

    display_df["Exposure %"] = display_df["Exposure %"].map(
        lambda value: f"{value:.2f}%"
    )

    st.dataframe(display_df, use_container_width=True)

    largest_sector = sector_df.iloc[0]
    largest_sector_name = str(largest_sector["Sector"])
    largest_exposure = float(largest_sector["Exposure %"])

    if largest_exposure >= 50:
        st.warning(
            "Sector concentration risk detected: "
            + largest_sector_name
            + " is more than 50% of the portfolio."
        )
    elif largest_exposure >= 35:
        st.info(
            "Sector exposure watch: "
            + largest_sector_name
            + " is above 35% of the portfolio."
        )
    else:
        st.success("No major sector concentration risk detected.")


def render_portfolio_allocation_chart(portfolio_df: pd.DataFrame) -> None:
    """Render portfolio allocation chart by ticker."""
    st.subheader("Portfolio Allocation")

    if portfolio_df is None or portfolio_df.empty:
        st.info("No portfolio allocation data available yet.")
        return

    required_columns = ["Ticker", "Current Value", "Allocation %"]

    for column in required_columns:
        if column not in portfolio_df.columns:
            st.info("Portfolio allocation data is missing required columns.")
            return

    allocation_df = portfolio_df[
        [
            "Ticker",
            "Current Value",
            "Allocation %",
        ]
    ].copy()

    allocation_df = allocation_df[allocation_df["Current Value"] > 0]

    if allocation_df.empty:
        st.info("No positive portfolio value available for allocation chart.")
        return

    fig = px.pie(
        allocation_df,
        names="Ticker",
        values="Current Value",
        title="Allocation by Current Value",
        hole=0.35,
    )

    st.plotly_chart(fig, use_container_width=True)

    display_df = allocation_df.copy()

    display_df["Current Value"] = display_df["Current Value"].map(
        lambda value: f"${value:,.2f}"
    )

    display_df["Allocation %"] = display_df["Allocation %"].map(
        lambda value: f"{value:.2f}%"
    )

    st.dataframe(display_df, use_container_width=True)


def render_portfolio_table(portfolio_df):
    if portfolio_df.empty:
        st.info("No portfolio positions saved yet.")
        return

    sort_options = [
        name for name in ("Ticker", "Current Value", "Gain/Loss", "Gain/Loss %",
                          "Allocation %", "Volatility %")
        if name in portfolio_df.columns
    ]
    sorted_portfolio_df = portfolio_df
    if sort_options:
        sort_option = st.selectbox(
            "Sort Portfolio By", options=sort_options,
            index=sort_options.index("Current Value") if "Current Value" in sort_options else 0,
            key="portfolio_sort_option",
        )
        sort_direction = st.radio(
            "Sort Direction", options=["Descending", "Ascending"],
            horizontal=True, key="portfolio_sort_direction",
        )
        sorted_portfolio_df = portfolio_df.sort_values(
            by=sort_option, ascending=sort_direction == "Ascending"
        )
    from ui.live_quotes import add_live_quote_columns, quotes_allowed

    enriched_df = add_live_quote_columns(sorted_portfolio_df)
    if quotes_allowed():
        st.caption(
            "Live Price / Day Change % are intraday quotes (display only, "
            "may be delayed); values and gain/loss still use the dated close."
        )
    display_df = format_portfolio_dataframe(enriched_df).fillna("N/A")
    st.dataframe(make_arrow_safe(display_df), use_container_width=True)

    portfolio_csv = portfolio_df.to_csv(index=False).encode("utf-8")

    st.download_button(
        label="Download Portfolio CSV",
        data=portfolio_csv,
        file_name="portfolio_risk_dashboard.csv",
        mime="text/csv",
        key="download_portfolio_csv"
    )


def render_best_worst_performer_summary(portfolio_df: pd.DataFrame) -> None:
    """Render best and worst portfolio performer summary cards."""
    st.subheader("Best/Worst Performer Summary")

    if portfolio_df is None or portfolio_df.empty:
        st.info("No portfolio data available for performer summary.")
        return

    required_columns = [
        "Ticker",
        "Gain/Loss",
        "Gain/Loss %",
        "Current Value",
    ]

    missing_columns = [
        column for column in required_columns
        if column not in portfolio_df.columns
    ]

    if missing_columns:
        st.warning(
            "Performer summary unavailable. Missing columns: "
            + ", ".join(missing_columns)
        )
        return

    best_pct = portfolio_df.sort_values(
        by="Gain/Loss %",
        ascending=False,
    ).iloc[0]

    worst_pct = portfolio_df.sort_values(
        by="Gain/Loss %",
        ascending=True,
    ).iloc[0]

    largest_gain = portfolio_df.sort_values(
        by="Gain/Loss",
        ascending=False,
    ).iloc[0]

    largest_loss = portfolio_df.sort_values(
        by="Gain/Loss",
        ascending=True,
    ).iloc[0]

    col1, col2, col3, col4 = st.columns(4)

    col1.metric(
        "Best Performer",
        str(best_pct["Ticker"]),
        f"{float(best_pct['Gain/Loss %']):.2f}%",
    )

    col2.metric(
        "Worst Performer",
        str(worst_pct["Ticker"]),
        f"{float(worst_pct['Gain/Loss %']):.2f}%",
    )

    col3.metric(
        "Largest Gain",
        str(largest_gain["Ticker"]),
        f"${float(largest_gain['Gain/Loss']):,.2f}",
    )

    col4.metric(
        "Largest Loss",
        str(largest_loss["Ticker"]),
        f"${float(largest_loss['Gain/Loss']):,.2f}",
    )


def render_portfolio_executive_summary(portfolio_df: pd.DataFrame) -> None:
    """Render a plain-English executive summary for the portfolio."""
    st.subheader("Portfolio Executive Summary")

    if portfolio_df is None or portfolio_df.empty:
        st.info(
            "No portfolio positions found. Add positions from the sidebar to "
            "generate an executive summary."
        )
        return

    total_cost_basis = float(portfolio_df["Cost Basis"].sum())
    total_current_value = float(portfolio_df["Current Value"].sum())
    total_gain_loss = float(portfolio_df["Gain/Loss"].sum())

    if total_cost_basis > 0:
        total_gain_loss_pct = (total_gain_loss / total_cost_basis) * 100
    else:
        total_gain_loss_pct = 0.0

    risk_score, risk_level, risk_notes = calculate_portfolio_risk_score(
        portfolio_df
    )

    main_risk_driver = risk_notes[0] if risk_notes else "No major risk triggers detected."

    if risk_score >= 75:
        recommended_action = (
            "Review concentration and risk exposure before adding more capital."
        )
    elif risk_score >= 50:
        recommended_action = (
            "Monitor high-impact positions and consider gradual diversification."
        )
    elif risk_score >= 25:
        recommended_action = (
            "Continue monitoring risk drivers and save snapshots regularly."
        )
    else:
        recommended_action = (
            "Portfolio risk appears low. Continue tracking performance over time."
        )

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Portfolio Value",
        f"${total_current_value:,.2f}",
    )

    col2.metric(
        "Total Gain/Loss",
        f"${total_gain_loss:,.2f}",
        f"{total_gain_loss_pct:.2f}%",
    )

    col3.metric(
        "Current Risk Level",
        risk_level,
        f"{risk_score}/100",
    )

    st.markdown(
        f"""
        **Summary:** Portfolio current value is **\\${total_current_value:,.2f}** with
        total unrealized gain/loss of **\\${total_gain_loss:,.2f}**
        (**{total_gain_loss_pct:.2f}%**).

        **Main risk driver:** {main_risk_driver}

        **Recommended next action:** {recommended_action}
        """
    )


def render_latest_snapshot_status_panel(
    portfolio_df: pd.DataFrame,
    snapshots,
) -> None:
    """Render status comparing current portfolio state to latest snapshot."""
    st.subheader("Latest Snapshot Status")

    if portfolio_df is None or portfolio_df.empty:
        st.info("No portfolio positions available for snapshot status.")
        return

    if not snapshots:
        st.info(
            "No portfolio snapshots saved yet. Use Save Portfolio Snapshot "
            "in the sidebar to record the current portfolio state."
        )
        return

    current_cost_basis = float(portfolio_df["Cost Basis"].sum())
    current_value = float(portfolio_df["Current Value"].sum())
    current_gain_loss = float(portfolio_df["Gain/Loss"].sum())

    if current_cost_basis > 0:
        current_gain_loss_pct = (current_gain_loss / current_cost_basis) * 100
    else:
        current_gain_loss_pct = 0.0

    current_risk_score, current_risk_level, _ = calculate_portfolio_risk_score(
        portfolio_df
    )

    latest_snapshot = sorted(
        snapshots,
        key=lambda snapshot: snapshot.snapshot_date,
        reverse=True,
    )[0]

    latest_value = float(latest_snapshot.total_current_value)
    latest_gain_loss = float(latest_snapshot.total_gain_loss)
    latest_risk_score = getattr(latest_snapshot, "risk_score", None)
    latest_risk_level = getattr(latest_snapshot, "risk_level", None) or "No Data"

    value_delta = current_value - latest_value
    gain_loss_delta = current_gain_loss - latest_gain_loss

    if latest_risk_score is None:
        risk_delta_text = "No saved risk score"
    else:
        risk_delta = current_risk_score - float(latest_risk_score)
        risk_delta_text = f"{risk_delta:+.0f} points"

    value_is_close = abs(value_delta) < 0.01
    gain_loss_is_close = abs(gain_loss_delta) < 0.01

    if latest_risk_score is None:
        risk_is_close = False
    else:
        risk_is_close = abs(current_risk_score - float(latest_risk_score)) < 0.01

    if value_is_close and gain_loss_is_close and risk_is_close:
        status_message = "Current portfolio appears to match the latest saved snapshot."
        status_type = "success"
    else:
        status_message = (
            "Current portfolio may differ from the latest saved snapshot. "
            "Save a new snapshot if you want to record the current state."
        )
        status_type = "warning"

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Latest Snapshot Value",
        f"${latest_value:,.2f}",
        f"{value_delta:+,.2f} current delta",
    )

    col2.metric(
        "Latest Snapshot Gain/Loss",
        f"${latest_gain_loss:,.2f}",
        f"{gain_loss_delta:+,.2f} current delta",
    )

    col3.metric(
        "Latest Snapshot Risk",
        latest_risk_level,
        risk_delta_text,
    )

    st.caption(
        f"Latest snapshot date: {latest_snapshot.snapshot_date.strftime('%Y-%m-%d %H:%M:%S')}"
    )

    st.caption(
        f"Current value: ${current_value:,.2f} | "
        f"Current gain/loss: ${current_gain_loss:,.2f} "
        f"({current_gain_loss_pct:.2f}%) | "
        f"Current risk: {current_risk_level} ({current_risk_score}/100)"
    )

    if status_type == "success":
        st.success(status_message)
    else:
        st.warning(status_message)

    decision_summary = build_snapshot_decision_summary(
        value_delta=value_delta,
        gain_loss_delta=gain_loss_delta,
        current_risk_score=current_risk_score,
        latest_risk_score=latest_risk_score,
    )

    st.subheader("Snapshot Decision Summary")
    st.info(decision_summary)


def build_snapshot_decision_summary(
    value_delta: float,
    gain_loss_delta: float,
    current_risk_score: int,
    latest_risk_score,
) -> str:
    """Build plain-English decision summary for latest snapshot comparison."""
    value_changed = abs(value_delta) >= 0.01
    gain_loss_changed = abs(gain_loss_delta) >= 0.01

    if latest_risk_score is None:
        risk_changed = True
        risk_message = (
            "The latest snapshot does not have a saved risk score, so the "
            "current risk score should be saved for better tracking."
        )
    else:
        risk_delta = current_risk_score - float(latest_risk_score)

        if risk_delta > 0:
            risk_changed = True
            risk_message = (
                f"Risk score increased by {risk_delta:.0f} point(s) since "
                "the latest snapshot."
            )
        elif risk_delta < 0:
            risk_changed = True
            risk_message = (
                f"Risk score decreased by {abs(risk_delta):.0f} point(s) since "
                "the latest snapshot."
            )
        else:
            risk_changed = False
            risk_message = "Risk score is unchanged since the latest snapshot."

    if value_delta > 0:
        value_message = f"Portfolio value increased by ${value_delta:,.2f}."
    elif value_delta < 0:
        value_message = f"Portfolio value decreased by ${abs(value_delta):,.2f}."
    else:
        value_message = "Portfolio value is unchanged."

    if gain_loss_delta > 0:
        gain_loss_message = (
            f"Unrealized gain/loss improved by ${gain_loss_delta:,.2f}."
        )
    elif gain_loss_delta < 0:
        gain_loss_message = (
            f"Unrealized gain/loss declined by ${abs(gain_loss_delta):,.2f}."
        )
    else:
        gain_loss_message = "Unrealized gain/loss is unchanged."

    if value_changed or gain_loss_changed or risk_changed:
        action_message = (
            "Recommended action: save a new snapshot to record the current "
            "portfolio state."
        )
    else:
        action_message = (
            "Recommended action: no new snapshot is needed unless you want "
            "another timestamped record."
        )

    return (
        f"{value_message} {gain_loss_message} {risk_message} "
        f"{action_message}"
    )


def render_portfolio_report_summary(
    portfolio_df: pd.DataFrame,
    snapshots,
) -> None:
    """Render a copy-ready plain-English portfolio report summary."""
    st.subheader("Portfolio Report Summary")

    if portfolio_df is None or portfolio_df.empty:
        st.info(
            "No portfolio positions available. Add positions from the sidebar "
            "to generate a report summary."
        )
        return

    if missing_portfolio_prices(portfolio_df).any():
        st.warning("Portfolio report unavailable: some positions are missing prices.")
        return

    total_cost_basis = float(portfolio_df["Cost Basis"].sum())
    total_current_value = float(portfolio_df["Current Value"].sum())
    total_gain_loss = float(portfolio_df["Gain/Loss"].sum())

    if total_cost_basis > 0:
        total_gain_loss_pct = (total_gain_loss / total_cost_basis) * 100
    else:
        total_gain_loss_pct = 0.0

    risk_score, risk_level, risk_notes = calculate_portfolio_risk_score(
        portfolio_df
    )

    main_risk_driver = (
        risk_notes[0]
        if risk_notes
        else "No major risk triggers detected."
    )

    if risk_score >= 75:
        recommended_action = (
            "Review concentration and risk exposure before adding more capital."
        )
    elif risk_score >= 50:
        recommended_action = (
            "Monitor high-impact positions and consider gradual diversification."
        )
    elif risk_score >= 25:
        recommended_action = (
            "Continue monitoring risk drivers and save snapshots regularly."
        )
    else:
        recommended_action = (
            "Portfolio risk appears low. Continue tracking performance over time."
        )

    if snapshots:
        latest_snapshot = sorted(
            snapshots,
            key=lambda snapshot: snapshot.snapshot_date,
            reverse=True,
        )[0]

        latest_snapshot_text = (
            f"Latest saved snapshot was recorded on "
            f"{latest_snapshot.snapshot_date.strftime('%Y-%m-%d %H:%M:%S')}."
        )
    else:
        latest_snapshot_text = (
            "No saved portfolio snapshot exists yet."
        )

    report_generated_at = pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")
    report_filename_timestamp = pd.Timestamp.now().strftime("%Y-%m-%d_%H%M")

    report_summary = f"""Portfolio Report Summary

Report generated at: {report_generated_at}
Sprint version: {REPORT_SPRINT_VERSION}
Report type: TXT portfolio report summary

Portfolio value: ${total_current_value:,.2f}
Total unrealized gain/loss: ${total_gain_loss:,.2f} ({total_gain_loss_pct:.2f}%)
Current risk level: {risk_level} ({risk_score}/100)
Main risk driver: {main_risk_driver}
Recommended next action: {recommended_action}
Latest snapshot status: {latest_snapshot_text}
"""

    st.text_area(
        "Copy-ready portfolio report",
        value=report_summary,
        height=220,
        key="copy_ready_portfolio_report_summary",
    )

    st.download_button(
        label="Download Portfolio Report Summary TXT",
        data=report_summary.encode("utf-8"),
        file_name=f"portfolio_report_summary_{report_filename_timestamp}.txt",
        mime="text/plain",
        key="download_portfolio_report_summary_txt",
    )

    latest_snapshot_date = ""
    latest_snapshot_value = ""
    latest_snapshot_risk_score = ""
    latest_snapshot_risk_level = ""

    if snapshots:
        latest_snapshot_date = latest_snapshot.snapshot_date.strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        latest_snapshot_value = float(latest_snapshot.total_current_value)
        latest_snapshot_risk_score = getattr(latest_snapshot, "risk_score", "")
        latest_snapshot_risk_level = getattr(latest_snapshot, "risk_level", "")

    report_export_df = pd.DataFrame(
        [
            {
                "Report Generated At": report_generated_at,
                "Sprint Version": REPORT_SPRINT_VERSION,
                "Report Feature": REPORT_FEATURE_LABEL,
                "Report Type": "CSV portfolio report summary",
                "Portfolio Value": total_current_value,
                "Total Cost Basis": total_cost_basis,
                "Total Gain/Loss": total_gain_loss,
                "Total Gain/Loss %": total_gain_loss_pct,
                "Risk Score": risk_score,
                "Risk Level": risk_level,
                "Main Risk Driver": main_risk_driver,
                "Recommended Action": recommended_action,
                "Latest Snapshot Date": latest_snapshot_date,
                "Latest Snapshot Value": latest_snapshot_value,
                "Latest Snapshot Risk Score": latest_snapshot_risk_score,
                "Latest Snapshot Risk Level": latest_snapshot_risk_level,
            }
        ]
    )

    report_csv_data = report_export_df.to_csv(index=False).encode("utf-8-sig")

    st.download_button(
        label="Download Portfolio Report Summary CSV",
        data=report_csv_data,
        file_name=f"portfolio_report_summary_{report_filename_timestamp}.csv",
        mime="text/csv",
        key="download_portfolio_report_summary_csv",
    )

    st.caption(
        "The TXT file is best for notes or written updates. The CSV file is "
        "best for Excel, Google Sheets, dashboards, and structured reporting."
    )
