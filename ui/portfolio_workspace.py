"""Load portfolio sections only after the user selects the portfolio workspace."""
import streamlit as st

from controllers.portfolio_controller import build_portfolio_dashboard_data
from database import get_portfolio_positions, get_portfolio_snapshots
from portfolio import missing_portfolio_prices
from ui.portfolio_price_panel import render_portfolio_price_panel
from ui.portfolio_views import (
    render_latest_snapshot_status_panel,
    render_portfolio_dashboard,
    render_portfolio_gain_loss_history_chart,
    render_portfolio_performance_summary_cards,
    render_portfolio_report_summary,
    render_portfolio_risk_score_history_chart,
    render_portfolio_snapshot_export,
    render_portfolio_snapshot_history,
    render_portfolio_value_history_chart,
)
from ui.sidebar import (
    render_portfolio_sidebar,
    render_portfolio_snapshot_cleanup_control,
    render_save_portfolio_snapshot_control,
)


def render_portfolio_workspace() -> None:
    section = st.sidebar.radio("Portfolio section", ["Overview", "History", "Reports"], key="portfolio_section")
    render_portfolio_sidebar()
    portfolio_positions = get_portfolio_positions()
    portfolio_df = build_portfolio_dashboard_data(portfolio_positions)


    if section == "Overview":
        render_portfolio_price_panel(portfolio_df)
        render_portfolio_dashboard(portfolio_df)
        return

    if section == "History":
        render_save_portfolio_snapshot_control(portfolio_df)
        if st.sidebar.checkbox("Manage saved snapshots", key="manage_saved_snapshots"):
            render_portfolio_snapshot_cleanup_control()

    snapshot_limit_label = st.sidebar.selectbox(
        "Portfolio history records",
        options=[
            "25 snapshots",
            "50 snapshots",
            "100 snapshots",
            "250 snapshots",
            "All snapshots",
        ],
        index=2,
        key="portfolio_snapshot_limit_select",
    )

    snapshot_limit_map = {
        "25 snapshots": 25,
        "50 snapshots": 50,
        "100 snapshots": 100,
        "250 snapshots": 250,
        "All snapshots": 10000,
    }

    portfolio_snapshots = get_portfolio_snapshots(
        limit=snapshot_limit_map[snapshot_limit_label]
    )

    snapshot_risk_level_filter = st.sidebar.selectbox(
        "Portfolio snapshot risk level",
        options=[
            "All Risk Levels",
            "Low Risk",
            "Moderate Risk",
            "Elevated Risk",
            "High Risk",
            "No Data",
        ],
        index=0,
        key="portfolio_snapshot_risk_level_filter",
    )

    snapshot_risk_notes_search = st.sidebar.text_input(
        "Portfolio snapshot risk notes search",
        value="",
        key="portfolio_snapshot_risk_notes_search",
    )

    if snapshot_risk_level_filter != "All Risk Levels":
        portfolio_snapshots = [
            snapshot
            for snapshot in portfolio_snapshots
            if (getattr(snapshot, "risk_level", None) or "No Data")
            == snapshot_risk_level_filter
        ]

    if snapshot_risk_notes_search.strip():
        search_term = snapshot_risk_notes_search.strip().lower()

        portfolio_snapshots = [
            snapshot
            for snapshot in portfolio_snapshots
            if search_term
            in (
                str(getattr(snapshot, "risk_notes", "") or "")
                + " "
                + str(getattr(snapshot, "risk_level", "") or "")
                + " "
                + str(getattr(snapshot, "snapshot_date", "") or "")
            ).lower()
        ]

    snapshot_count = len(portfolio_snapshots) if portfolio_snapshots else 0

    if section == "Reports":
        st.header("Portfolio Report Center")
        st.caption("TXT for written updates; CSV for spreadsheets.")
        render_portfolio_report_summary(portfolio_df, portfolio_snapshots)
        return

    if not missing_portfolio_prices(portfolio_df).any():
        render_latest_snapshot_status_panel(portfolio_df, portfolio_snapshots)

    st.header("Portfolio Performance History")
    st.caption(
        f"Showing {snapshot_count} saved portfolio snapshot(s). "
        f"Risk level filter: {snapshot_risk_level_filter}. "
        f"Risk notes search: {snapshot_risk_notes_search or 'None'}."
    )

    if snapshot_count == 0 and (
        snapshot_risk_level_filter != "All Risk Levels"
        or snapshot_risk_notes_search.strip()
    ):
        st.warning(
            "No portfolio snapshots match the current risk filters. "
            "Try searching for VTV, ETF, concentration, missing, price, "
            "Moderate Risk, or clear the filters."
        )

    render_portfolio_performance_summary_cards(portfolio_snapshots)
    render_portfolio_value_history_chart(portfolio_snapshots)
    render_portfolio_gain_loss_history_chart(portfolio_snapshots)
    render_portfolio_risk_score_history_chart(portfolio_snapshots)
    render_portfolio_snapshot_export(portfolio_snapshots)
    render_portfolio_snapshot_history(portfolio_snapshots)
