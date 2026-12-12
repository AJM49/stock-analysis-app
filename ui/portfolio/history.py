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

from ui.portfolio.formatting import make_arrow_safe

def render_portfolio_snapshot_history(snapshots) -> None:
    """Render saved portfolio snapshot history."""
    st.subheader("Portfolio Snapshot History")

    if not snapshots:
        st.info("No portfolio snapshots saved yet.")
        return

    snapshot_rows = []

    for snapshot in snapshots:
        snapshot_rows.append(
            {
                "Snapshot Date": snapshot.snapshot_date,
                "Total Cost Basis": snapshot.total_cost_basis,
                "Total Current Value": snapshot.total_current_value,
                "Total Gain/Loss": snapshot.total_gain_loss,
                "Total Gain/Loss %": snapshot.total_gain_loss_pct,
                "Position Count": snapshot.position_count,
                "Risk Score": getattr(snapshot, "risk_score", None),
                "Risk Level": getattr(snapshot, "risk_level", None),
                "Risk Notes": getattr(snapshot, "risk_notes", None),
            }
        )

    snapshot_df = pd.DataFrame(snapshot_rows)

    if not snapshot_df.empty:
        snapshot_df["Snapshot Date"] = pd.to_datetime(
            snapshot_df["Snapshot Date"]
        ).dt.strftime("%Y-%m-%d %H:%M")

        currency_columns = [
            "Total Cost Basis",
            "Total Current Value",
            "Total Gain/Loss",
        ]

        for column in currency_columns:
            snapshot_df[column] = snapshot_df[column].map(
                lambda value: f"${float(value):,.2f}"
            )

        snapshot_df["Total Gain/Loss %"] = snapshot_df[
            "Total Gain/Loss %"
        ].map(
            lambda value: f"{float(value):.2f}%"
        )

    st.dataframe(
        make_arrow_safe(snapshot_df),
        use_container_width=True,
        hide_index=True,
    )


def render_portfolio_value_history_chart(snapshots) -> None:
    """Render portfolio value history chart from saved snapshots."""
    st.subheader("Portfolio Value History")

    if not snapshots:
        st.info("No portfolio snapshots available for charting.")
        return

    snapshot_rows = []

    for snapshot in snapshots:
        snapshot_rows.append(
            {
                "Snapshot Date": snapshot.snapshot_date,
                "Total Current Value": snapshot.total_current_value,
            }
        )

    snapshot_df = pd.DataFrame(snapshot_rows)

    if snapshot_df.empty:
        st.info("No portfolio snapshot values available for charting.")
        return

    snapshot_df["Snapshot Date"] = pd.to_datetime(
        snapshot_df["Snapshot Date"]
    )

    snapshot_df = snapshot_df.sort_values(
        by="Snapshot Date",
        ascending=True,
    )

    st.line_chart(
        data=snapshot_df,
        x="Snapshot Date",
        y="Total Current Value",
        use_container_width=True,
    )


def render_portfolio_gain_loss_history_chart(snapshots) -> None:
    """Render portfolio gain/loss history chart from saved snapshots."""
    st.subheader("Portfolio Gain/Loss History")

    if not snapshots:
        st.info("No portfolio snapshots available for gain/loss charting.")
        return

    snapshot_rows = []

    for snapshot in snapshots:
        snapshot_rows.append(
            {
                "Snapshot Date": snapshot.snapshot_date,
                "Total Gain/Loss": snapshot.total_gain_loss,
            }
        )

    snapshot_df = pd.DataFrame(snapshot_rows)

    if snapshot_df.empty:
        st.info("No portfolio gain/loss values available for charting.")
        return

    snapshot_df["Snapshot Date"] = pd.to_datetime(
        snapshot_df["Snapshot Date"]
    )

    snapshot_df = snapshot_df.sort_values(
        by="Snapshot Date",
        ascending=True,
    )

    st.line_chart(
        data=snapshot_df,
        x="Snapshot Date",
        y="Total Gain/Loss",
        use_container_width=True,
    )


def render_portfolio_snapshot_export(snapshots) -> None:
    """Render CSV export for saved portfolio snapshot history."""
    st.subheader("Export Portfolio Snapshot History")

    if not snapshots:
        st.info(
        "No portfolio snapshot history is available to export yet."
    )
        return

    snapshot_rows = []

    for snapshot in snapshots:
        snapshot_rows.append(
            {
                "Snapshot Date": snapshot.snapshot_date,
                "Total Cost Basis": snapshot.total_cost_basis,
                "Total Current Value": snapshot.total_current_value,
                "Total Gain/Loss": snapshot.total_gain_loss,
                "Total Gain/Loss %": snapshot.total_gain_loss_pct,
                "Position Count": snapshot.position_count,
            }
        )

    snapshot_df = pd.DataFrame(snapshot_rows)

    if snapshot_df.empty:
        st.info("No portfolio snapshot rows available to export.")
        return

    snapshot_df["Snapshot Date"] = pd.to_datetime(
        snapshot_df["Snapshot Date"]
    ).dt.strftime("%Y-%m-%d %H:%M:%S")

    csv_data = snapshot_df.to_csv(index=False).encode("utf-8")

    st.download_button(
        label="Download Portfolio Snapshot History CSV",
        data=csv_data,
        file_name="portfolio_snapshot_history.csv",
        mime="text/csv",
        use_container_width=True,
    )


def render_portfolio_performance_summary_cards(snapshots) -> None:
    """Render summary cards for portfolio snapshot history."""
    st.subheader("Portfolio Performance Summary")

    if not snapshots:
        st.info(
        "No portfolio snapshots saved yet. Add positions, then use "
        "'Save Portfolio Snapshot' in the sidebar to start tracking history."
    )
        return

    snapshot_rows = []

    for snapshot in snapshots:
        snapshot_rows.append(
            {
                "Snapshot Date": snapshot.snapshot_date,
                "Total Current Value": snapshot.total_current_value,
                "Total Gain/Loss": snapshot.total_gain_loss,
                "Total Gain/Loss %": snapshot.total_gain_loss_pct,
                "Position Count": snapshot.position_count,
            }
        )

    snapshot_df = pd.DataFrame(snapshot_rows)

    if snapshot_df.empty:
        st.info("No portfolio snapshot rows available.")
        return

    snapshot_df["Snapshot Date"] = pd.to_datetime(
        snapshot_df["Snapshot Date"]
    )

    snapshot_df = snapshot_df.sort_values(
        by="Snapshot Date",
        ascending=True,
    )

    latest_snapshot = snapshot_df.iloc[-1]
    best_value_snapshot = snapshot_df.sort_values(
        by="Total Current Value",
        ascending=False,
    ).iloc[0]

    col1, col2, col3, col4 = st.columns(4)

    col1.metric(
        "Latest Snapshot Value",
        f"${float(latest_snapshot['Total Current Value']):,.2f}",
    )

    col2.metric(
        "Latest Gain/Loss",
        f"${float(latest_snapshot['Total Gain/Loss']):,.2f}",
        f"{float(latest_snapshot['Total Gain/Loss %']):.2f}%",
    )

    col3.metric(
        "Snapshot Count",
        f"{len(snapshot_df)}",
    )

    col4.metric(
        "Best Saved Value",
        f"${float(best_value_snapshot['Total Current Value']):,.2f}",
    )
