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

def render_risk_dashboard(portfolio_df, largest_position=None):
    st.subheader("Portfolio Risk Dashboard")

    if portfolio_df is None or portfolio_df.empty:
        st.info("Add portfolio positions to view risk analytics.")
        return

    required_columns = [
        "Ticker",
        "Current Value",
        "Allocation %",
        "Volatility %",
    ]

    for column in required_columns:
        if column not in portfolio_df.columns:
            portfolio_df[column] = 0

    total_value = portfolio_df["Current Value"].sum()

    if total_value > 0:
        portfolio_df["Allocation %"] = (
            portfolio_df["Current Value"] / total_value
        ) * 100
    else:
        portfolio_df["Allocation %"] = 0

    max_allocation = portfolio_df["Allocation %"].max()
    average_volatility = portfolio_df["Volatility %"].mean()

    if largest_position is None:
        largest_position = portfolio_df.sort_values(
            by="Allocation %",
            ascending=False
        ).iloc[0]

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Largest Allocation",
        f"{max_allocation:.2f}%"
    )

    col2.metric(
        "Average Volatility",
        f"{average_volatility:.2f}%"
    )

    col3.metric(
        "Risk Level",
        "High" if max_allocation > 50 else "Moderate"
    )

    if max_allocation > 50:
        st.warning(
            "Portfolio concentration risk is high. "
            "One position is more than 50% of portfolio value."
        )
    else:
        st.success("Portfolio concentration risk is within a moderate range.")


def render_stop_loss_calculator(portfolio_df):
    st.subheader("Stop-Loss and Target Calculator")

    calculator_col1, calculator_col2, calculator_col3 = st.columns(3)

    calculator_ticker = calculator_col1.selectbox(
        "Select Position",
        options=portfolio_df["Ticker"].tolist(),
        key="risk_calculator_ticker"
    )

    stop_loss_pct = calculator_col2.number_input(
        "Stop-Loss %",
        min_value=1.0,
        max_value=90.0,
        value=10.0,
        step=1.0,
        key="stop_loss_pct_input"
    )

    target_gain_pct = calculator_col3.number_input(
        "Target Gain %",
        min_value=1.0,
        max_value=500.0,
        value=20.0,
        step=1.0,
        key="target_gain_pct_input"
    )

    selected_row = portfolio_df[
        portfolio_df["Ticker"] == calculator_ticker
    ].iloc[0]

    current_price = selected_row["Current Price"]

    stop_price = calculate_stop_loss(current_price, stop_loss_pct)
    target_price = calculate_target_price(current_price, target_gain_pct)

    risk_reward_ratio = calculate_risk_reward(
        current_price,
        stop_price,
        target_price
    )

    calc_col1, calc_col2, calc_col3, calc_col4 = st.columns(4)

    calc_col1.metric("Current Price", f"${current_price:,.2f}")
    calc_col2.metric("Stop-Loss Price", f"${stop_price:,.2f}")
    calc_col3.metric("Target Price", f"${target_price:,.2f}")
    calc_col4.metric("Risk/Reward Ratio", f"{risk_reward_ratio:.2f}")

    if risk_reward_ratio >= 2:
        st.success("Risk/reward profile is favorable.")
    elif risk_reward_ratio >= 1:
        st.info("Risk/reward profile is balanced.")
    else:
        st.warning("Risk/reward profile is weak.")


def render_portfolio_risk_flags(portfolio_df: pd.DataFrame) -> None:
    """Render portfolio-level risk flags."""
    st.subheader("Portfolio Risk Flags")

    if portfolio_df is None or portfolio_df.empty:
        st.info("No portfolio data available for risk flags.")
        return

    sector_df = pd.DataFrame()

    try:
        sector_df = build_sector_exposure_dataframe(portfolio_df)
    except Exception as error:
        st.warning(f"Sector risk check unavailable: {error}")

    try:
        risk_flags = build_portfolio_risk_flags(
            portfolio_df=portfolio_df,
            sector_df=sector_df,
        )
    except Exception as error:
        st.warning(f"Portfolio risk flags unavailable: {error}")
        return

    if not risk_flags:
        st.success("No major portfolio risk flags detected.")
        return

    risk_flags_df = pd.DataFrame(risk_flags)

    st.dataframe(
        make_arrow_safe(risk_flags_df),
        use_container_width=True,
        hide_index=True,
    )


def render_portfolio_concentration_score(portfolio_df: pd.DataFrame) -> None:
    """Render portfolio concentration score based on largest allocation."""
    st.subheader("Portfolio Concentration Score")

    if portfolio_df is None or portfolio_df.empty:
        st.info("No portfolio data available for concentration score.")
        return

    required_columns = [
        "Ticker",
        "Allocation %",
    ]

    missing_columns = [
        column for column in required_columns
        if column not in portfolio_df.columns
    ]

    if missing_columns:
        st.warning(
            "Concentration score unavailable. Missing columns: "
            + ", ".join(missing_columns)
        )
        return

    largest_position = portfolio_df.sort_values(
        by="Allocation %",
        ascending=False,
    ).iloc[0]

    ticker = str(largest_position["Ticker"])
    allocation_pct = float(largest_position["Allocation %"])

    if allocation_pct >= 50:
        concentration_level = "High"
        concentration_note = (
            "The portfolio is highly concentrated in one position."
        )
    elif allocation_pct >= 25:
        concentration_level = "Medium"
        concentration_note = (
            "The portfolio has meaningful single-position concentration."
        )
    else:
        concentration_level = "Low"
        concentration_note = (
            "The portfolio is reasonably diversified by position weight."
        )

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Concentration Level",
        concentration_level,
    )

    col2.metric(
        "Largest Position",
        ticker,
    )

    col3.metric(
        "Largest Allocation",
        f"{allocation_pct:.2f}%",
    )

    st.caption(concentration_note)


def render_sector_concentration_warning(portfolio_df: pd.DataFrame) -> None:
    """Render warning when portfolio sector exposure is concentrated."""
    st.subheader("Sector Concentration Warning")

    if portfolio_df is None or portfolio_df.empty:
        st.info("No portfolio data available for sector concentration check.")
        return

    try:
        sector_df = build_sector_exposure_dataframe(portfolio_df)
    except Exception as error:
        st.warning(f"Sector concentration check unavailable: {error}")
        return

    if sector_df is None or sector_df.empty:
        st.info("No sector exposure data available.")
        return

    required_columns = [
        "Sector",
        "Exposure %",
    ]

    missing_columns = [
        column for column in required_columns
        if column not in sector_df.columns
    ]

    if missing_columns:
        st.warning(
            "Sector concentration warning unavailable. Missing columns: "
            + ", ".join(missing_columns)
        )
        return

    largest_sector = sector_df.sort_values(
        by="Exposure %",
        ascending=False,
    ).iloc[0]

    sector = str(largest_sector["Sector"])
    exposure_pct = float(largest_sector["Exposure %"])

    if exposure_pct >= 50:
        st.error(
            f"High sector concentration: {sector} is {exposure_pct:.2f}% "
            "of the portfolio."
        )
    elif exposure_pct >= 35:
        st.warning(
            f"Medium sector concentration: {sector} is {exposure_pct:.2f}% "
            "of the portfolio."
        )
    else:
        st.success(
            f"No major sector concentration detected. Largest sector: "
            f"{sector} at {exposure_pct:.2f}%."
        )


def render_portfolio_risk_alert_banner(portfolio_df: pd.DataFrame) -> None:
    """Render a top-level portfolio risk alert banner."""
    if portfolio_df is None or portfolio_df.empty:
        return

    alerts = []

    if "Allocation %" in portfolio_df.columns and "Ticker" in portfolio_df.columns:
        largest_position = portfolio_df.sort_values(
            by="Allocation %",
            ascending=False,
        ).iloc[0]

        largest_ticker = str(largest_position["Ticker"])
        largest_allocation = float(largest_position["Allocation %"])

        if largest_allocation >= 50:
            alerts.append(
                {
                    "level": "high",
                    "message": (
                        f"High position concentration: {largest_ticker} is "
                        f"{largest_allocation:.2f}% of the portfolio."
                    ),
                }
            )
        elif largest_allocation >= 25:
            alerts.append(
                {
                    "level": "medium",
                    "message": (
                        f"Medium position concentration: {largest_ticker} is "
                        f"{largest_allocation:.2f}% of the portfolio."
                    ),
                }
            )

    try:
        sector_df = build_sector_exposure_dataframe(portfolio_df)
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
                alerts.append(
                    {
                        "level": "high",
                        "message": (
                            f"High sector concentration: {sector} is "
                            f"{exposure_pct:.2f}% of the portfolio."
                        ),
                    }
                )
            elif exposure_pct >= 35:
                alerts.append(
                    {
                        "level": "medium",
                        "message": (
                            f"Medium sector concentration: {sector} is "
                            f"{exposure_pct:.2f}% of the portfolio."
                        ),
                    }
                )

    if "Price Status" in portfolio_df.columns:
        missing_price_count = int(
            (portfolio_df["Price Status"] == "Missing").sum()
        )

        if missing_price_count > 0:
            alerts.append(
                {
                    "level": "medium",
                    "message": (
                        f"{missing_price_count} portfolio position(s) have "
                        "missing price data."
                    ),
                }
            )

    if "Gain/Loss" in portfolio_df.columns:
        total_gain_loss = float(portfolio_df["Gain/Loss"].sum())

        if total_gain_loss < 0:
            alerts.append(
                {
                    "level": "medium",
                    "message": (
                        f"Portfolio is currently negative by "
                        f"${total_gain_loss:,.2f}."
                    ),
                }
            )

    if not alerts:
        st.success("Portfolio risk alert: no major risk triggers detected.")
        return

    high_alerts = [
        alert["message"]
        for alert in alerts
        if alert["level"] == "high"
    ]

    medium_alerts = [
        alert["message"]
        for alert in alerts
        if alert["level"] == "medium"
    ]

    if high_alerts:
        st.error("Portfolio risk alert: " + high_alerts[0])
    elif medium_alerts:
        st.warning("Portfolio risk alert: " + medium_alerts[0])

    with st.expander("View all portfolio risk alerts", expanded=False):
        for alert in alerts:
            if alert["level"] == "high":
                st.error(alert["message"])
            else:
                st.warning(alert["message"])


def render_portfolio_risk_score(portfolio_df: pd.DataFrame) -> None:
    """Render a portfolio risk severity score."""
    if portfolio_df is None or portfolio_df.empty:
        return

    score = 0
    reasons = []

    if "Allocation %" in portfolio_df.columns and "Ticker" in portfolio_df.columns:
        largest_position = portfolio_df.sort_values(
            by="Allocation %",
            ascending=False,
        ).iloc[0]

        largest_ticker = str(largest_position["Ticker"])
        largest_allocation = float(largest_position["Allocation %"])

        if largest_allocation >= 50:
            score += 35
            reasons.append(
                f"{largest_ticker} is highly concentrated at {largest_allocation:.2f}%."
            )
        elif largest_allocation >= 25:
            score += 20
            reasons.append(
                f"{largest_ticker} is moderately concentrated at {largest_allocation:.2f}%."
            )

    try:
        sector_df = build_sector_exposure_dataframe(portfolio_df)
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
                score += 30
                reasons.append(
                    f"{sector} sector exposure is high at {exposure_pct:.2f}%."
                )
            elif exposure_pct >= 35:
                score += 15
                reasons.append(
                    f"{sector} sector exposure is elevated at {exposure_pct:.2f}%."
                )

    if "Price Status" in portfolio_df.columns:
        missing_price_count = int(
            (portfolio_df["Price Status"] == "Missing").sum()
        )

        if missing_price_count > 0:
            score += min(20, missing_price_count * 5)
            reasons.append(
                f"{missing_price_count} position(s) have missing price data."
            )

    if "Gain/Loss" in portfolio_df.columns:
        total_gain_loss = float(portfolio_df["Gain/Loss"].sum())

        if total_gain_loss < 0:
            score += 15
            reasons.append(
                f"Portfolio unrealized gain/loss is negative by ${total_gain_loss:,.2f}."
            )

    score = min(score, 100)

    if score >= 75:
        risk_level = "High Risk"
    elif score >= 50:
        risk_level = "Elevated Risk"
    elif score >= 25:
        risk_level = "Moderate Risk"
    else:
        risk_level = "Low Risk"

    st.subheader("Portfolio Risk Score")

    col1, col2 = st.columns(2)

    col1.metric("Risk Score", f"{score}/100")
    col2.metric("Risk Level", risk_level)

    if reasons:
        with st.expander("Risk score drivers", expanded=False):
            for reason in reasons:
                st.warning(reason)
    else:
        st.success("No major risk score drivers detected.")


def render_portfolio_risk_recommendations(portfolio_df: pd.DataFrame) -> None:
    """Render action recommendations based on portfolio risk conditions."""
    if portfolio_df is None or portfolio_df.empty:
        return

    recommendations = []

    if "Allocation %" in portfolio_df.columns and "Ticker" in portfolio_df.columns:
        largest_position = portfolio_df.sort_values(
            by="Allocation %",
            ascending=False,
        ).iloc[0]

        ticker = str(largest_position["Ticker"])
        allocation_pct = float(largest_position["Allocation %"])

        if allocation_pct >= 50:
            recommendations.append(
                f"Review concentration risk in {ticker}. It represents "
                f"{allocation_pct:.2f}% of the portfolio. Consider reducing "
                "position size or adding other holdings."
            )
        elif allocation_pct >= 25:
            recommendations.append(
                f"Monitor {ticker}. It represents {allocation_pct:.2f}% of "
                "the portfolio and may become a concentration risk."
            )

    try:
        sector_df = build_sector_exposure_dataframe(portfolio_df)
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
                recommendations.append(
                    f"Review sector exposure. {sector} represents "
                    f"{exposure_pct:.2f}% of the portfolio. Consider adding "
                    "holdings from other sectors."
                )
            elif exposure_pct >= 35:
                recommendations.append(
                    f"Monitor {sector} exposure. It represents "
                    f"{exposure_pct:.2f}% of the portfolio."
                )

    if "Price Status" in portfolio_df.columns:
        missing_price_count = int(
            (portfolio_df["Price Status"] == "Missing").sum()
        )

        if missing_price_count > 0:
            recommendations.append(
                f"Fix missing price data for {missing_price_count} position(s). "
                "Use the sidebar refresh control or verify ticker symbols."
            )

    if "Gain/Loss" in portfolio_df.columns:
        total_gain_loss = float(portfolio_df["Gain/Loss"].sum())

        if total_gain_loss < 0:
            recommendations.append(
                "Review losing positions. Compare current losses against your "
                "original investment thesis before adding more capital."
            )

    st.subheader("Risk Action Recommendations")

    if not recommendations:
        st.success(
            "No urgent risk actions detected. Continue monitoring the portfolio "
            "and saving snapshots over time."
        )
        return

    for recommendation in recommendations:
        st.info(recommendation)


def render_portfolio_risk_score_history_chart(snapshots) -> None:
    """Render portfolio risk score history chart."""
    st.subheader("Portfolio Risk Score History")

    if not snapshots:
        st.info(
            "No risk score history available yet. Save portfolio snapshots "
            "after risk scoring is enabled."
        )
        return

    snapshot_rows = []

    for snapshot in snapshots:
        risk_score = getattr(snapshot, "risk_score", None)

        if risk_score is None:
            continue

        snapshot_rows.append(
            {
                "Snapshot Date": snapshot.snapshot_date,
                "Risk Score": float(risk_score),
                "Risk Level": getattr(snapshot, "risk_level", None),
            }
        )

    risk_df = pd.DataFrame(snapshot_rows)

    if risk_df.empty:
        st.info(
            "Portfolio Risk Score History is active, but no saved snapshots "
            "currently contain risk scores. Save a new portfolio snapshot to "
            "start risk score history tracking."
        )
        return

    risk_df["Snapshot Date"] = pd.to_datetime(risk_df["Snapshot Date"])

    risk_df = risk_df.sort_values(
        by="Snapshot Date",
        ascending=True,
    )

    st.line_chart(
        risk_df,
        x="Snapshot Date",
        y="Risk Score",
    )

    latest_risk = risk_df.iloc[-1]
    latest_level = latest_risk.get("Risk Level")

    st.caption(
        f"Latest saved risk score: {latest_risk['Risk Score']:.0f}/100"
        + (f" — {latest_level}" if latest_level else "")
    )
