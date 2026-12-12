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

PROJECT_VERSION_LABEL = "Sprint 67 Production Hardening"
PROJECT_STATUS_LABEL = "Portfolio Ready"
PROJECT_BUILD_TYPE = "Streamlit Portfolio App"
PROJECT_LAST_UPDATED = "2026-07-24"

def render_portfolio_help_text(section_name: str) -> None:
    """Render short help text for portfolio dashboard sections."""
    help_text = {
        "Portfolio Overview": (
            "Shows the strongest and weakest positions plus total unrealized "
            "gain or loss."
        ),
        "Risk Intelligence": (
            "Highlights concentration, missing price data, negative return "
            "risk, and sector exposure risk."
        ),
        "Allocation and Exposure": (
            "Shows how portfolio value is distributed across positions and "
            "sectors."
        ),
        "Portfolio Export": (
            "Download the current portfolio analytics view as a CSV file."
        ),
        "Portfolio Table": (
            "Review the full position-level portfolio data used by the "
            "dashboard."
        ),
    }

    message = help_text.get(section_name)

    if message:
        st.caption(message)


def render_app_health_check_panel() -> None:
    """Render production health checks for the portfolio app."""
    st.subheader("App Health Check")

    try:
        health = get_app_database_health()
    except Exception as error:
        render_safe_error(
            message="App health check could not be loaded.",
            error=error,
            context="render_app_health_check_panel",
        )
        return

    database_ready = bool(health.get("database_ready"))
    scenario_table_ready = bool(health.get("scenario_table_ready"))

    ready_checks = [
        database_ready,
        scenario_table_ready,
    ]

    overall_ready = all(ready_checks)

    status_col1, status_col2, status_col3 = st.columns(3)

    status_col1.metric(
        "Overall App Status",
        "Ready" if overall_ready else "Needs Attention",
    )

    status_col2.metric(
        "Database Status",
        "Ready" if database_ready else "Needs Attention",
    )

    status_col3.metric(
        "Scenario Table",
        "Ready" if scenario_table_ready else "Needs Attention",
    )

    count_col1, count_col2, count_col3, count_col4 = st.columns(4)

    count_col1.metric(
        "Watchlist Records",
        int(health.get("watchlist_count", 0)),
    )

    count_col2.metric(
        "Portfolio Positions",
        int(health.get("portfolio_position_count", 0)),
    )

    count_col3.metric(
        "Portfolio Snapshots",
        int(health.get("portfolio_snapshot_count", 0)),
    )

    count_col4.metric(
        "Saved Scenarios",
        int(health.get("portfolio_scenario_count", 0)),
    )

    if overall_ready:
        st.success(
            "Core app storage is ready. Database, scenario table, and saved records are accessible."
        )
    else:
        st.error(
            "One or more app health checks need attention before final packaging."
        )

    health_rows = [
        {
            "Check": "Database connection",
            "Status": "Ready" if database_ready else "Needs Attention",
        },
        {
            "Check": "Portfolio scenario table",
            "Status": "Ready" if scenario_table_ready else "Needs Attention",
        },
        {
            "Check": "Watchlist records",
            "Status": str(int(health.get("watchlist_count", 0))),
        },
        {
            "Check": "Portfolio positions",
            "Status": str(int(health.get("portfolio_position_count", 0))),
        },
        {
            "Check": "Portfolio snapshots",
            "Status": str(int(health.get("portfolio_snapshot_count", 0))),
        },
        {
            "Check": "Saved scenarios",
            "Status": str(int(health.get("portfolio_scenario_count", 0))),
        },
    ]

    st.dataframe(
        pd.DataFrame(health_rows),
        use_container_width=True,
        hide_index=True,
    )


def render_safe_error(message: str, error: Exception, context: str) -> None:
    """Show user-friendly error and log technical details."""
    log_app_error(error, context)
    st.error(message)
    st.caption(
        "Technical details were logged for debugging. "
        "Check app.log in the project directory."
    )


def render_production_status_banner() -> None:
    """Render compact production readiness status banner."""
    try:
        health = get_app_database_health()
    except Exception as error:
        render_safe_error(
            message="Production status could not be loaded.",
            error=error,
            context="render_production_status_banner",
        )
        return

    database_ready = bool(health.get("database_ready"))
    scenario_table_ready = bool(health.get("scenario_table_ready"))
    overall_ready = database_ready and scenario_table_ready

    checked_at = pd.Timestamp.now().strftime("%Y-%m-%d %H:%M:%S")

    if overall_ready:
        st.success(
            f"Production Status: Ready | Database: Ready | "
            f"Scenario Table: Ready | Last checked: {checked_at}"
        )
    else:
        st.error(
            f"Production Status: Needs Attention | "
            f"Database: {'Ready' if database_ready else 'Needs Attention'} | "
            f"Scenario Table: {'Ready' if scenario_table_ready else 'Needs Attention'} | "
            f"Last checked: {checked_at}"
        )


def render_empty_state_guidance(
    title: str,
    message: str,
    next_steps: list[str],
) -> None:
    """Render consistent empty-state guidance."""
    st.info(title)
    st.caption(message)

    if next_steps:
        st.markdown("**Next steps:**")
        for step in next_steps:
            st.markdown(f"- {step}")


def render_deployment_checklist_panel() -> None:
    """Render final deployment readiness checklist."""
    st.subheader("Deployment Checklist")

    checklist_rows = [
        {
            "Check": "Python compile checks",
            "Status": "Manual verification required",
            "Command or Evidence": "python3 -m py_compile ...",
        },
        {
            "Check": "Deployment verifier",
            "Status": "Manual verification required",
            "Command or Evidence": "python3 scripts/verify_deployment.py",
        },
        {
            "Check": "Streamlit secrets ignored",
            "Status": "Expected",
            "Command or Evidence": ".streamlit/secrets.toml in .gitignore",
        },
        {
            "Check": "Runtime logs ignored",
            "Status": "Expected",
            "Command or Evidence": "app.log and *.log in .gitignore",
        },
        {
            "Check": "Local database ignored",
            "Status": "Expected",
            "Command or Evidence": "stocks.db, *.db, *.sqlite in .gitignore",
        },
        {
            "Check": "Production status banner",
            "Status": "Implemented",
            "Command or Evidence": "Visible near portfolio dashboard top",
        },
        {
            "Check": "App health check",
            "Status": "Implemented",
            "Command or Evidence": "App Health Check expander",
        },
        {
            "Check": "Release notes",
            "Status": "Implemented",
            "Command or Evidence": "Release Notes panel",
        },
        {
            "Check": "README portfolio upgrade",
            "Status": "Implemented",
            "Command or Evidence": "README.md",
        },
    ]

    checklist_df = pd.DataFrame(checklist_rows)

    st.dataframe(
        checklist_df,
        use_container_width=True,
        hide_index=True,
    )

    st.info(
        "Use this checklist before pushing changes or presenting the project. "
        "The manual checks should be confirmed from the terminal before each release."
    )


def render_portfolio_user_guide_panel() -> None:
    """Render in-app user guide for the portfolio project."""
    st.subheader("Portfolio App User Guide")

    st.markdown(
        """
### 1. Stock Search

Use the primary ticker input to search for a stock symbol. The app loads market data, recent price history, current price metrics, and company overview information when available.

### 2. Watchlist

Use the sidebar watchlist controls to save ticker symbols you want to monitor. You can add a primary ticker to the watchlist and remove saved tickers when they are no longer needed.

### 3. Portfolio Positions

Use the portfolio section in the sidebar to add saved positions.

Each position should include:

- Ticker symbol
- Number of shares
- Buy price

After adding positions, refresh saved prices to update current values.

### 4. Portfolio Analytics

The portfolio dashboard shows:

- Current portfolio value
- Total cost basis
- Unrealized gain/loss
- Position allocation
- Sector exposure
- Best and worst performers
- Risk score
- Risk level
- Risk recommendations

### 5. Portfolio Snapshots

Use portfolio snapshots to save point-in-time records of portfolio value, gain/loss, and risk score. Snapshot history helps track how the portfolio changes over time.

### 6. What-If Scenario Planner

Use the scenario planner to test changes without modifying saved portfolio positions.

Available scenario types:

- Add shares
- Reduce shares
- Change price

Preset buttons help test quick price movements:

- Price -10%
- Price +10%
- Price -25%
- Price +25%

### 7. Scenario Decision Tools

Each scenario includes:

- Scenario comparison summary
- Risk threshold warnings
- Baseline comparison table
- Scenario notes
- Generated action checklist
- Scenario export buttons

These tools help decide whether a scenario is favorable, neutral, risky, or unfavorable.

### 8. Scenario History

There are two types of scenario history.

**Session Scenario History**

Temporary history for the current app session. Use this for quick comparisons before saving stronger scenarios.

**Database Scenario History**

Persistent scenario history saved to the database. This survives refreshes and restarts.

Database scenario history supports:

- Search
- Ticker filter
- Risk-level filter
- Decision filter
- Trend charts
- Reporting exports
- Safe delete workflow
- Database cleanup tools

### 9. Reports and Exports

The app supports multiple exports:

- Stock data CSV
- Portfolio CSV
- Portfolio report TXT
- Portfolio report CSV
- Snapshot history CSV
- Scenario summary TXT
- Scenario data CSV
- Scenario comparison CSV
- Database scenario report TXT
- Filtered database scenario CSV
- Decision summary CSV
- Risk summary CSV
- Ticker summary CSV

### 10. App Health and Deployment

Use these sections before presenting or deploying the app:

- Production Status Banner
- App Health Check
- Deployment Checklist
- Scenario Database Health and Cleanup
- Release Notes

The app should show database and scenario table status as Ready before final use.

### 11. Recommended Demo Flow

For a portfolio presentation or interview:

1. Search a familiar ticker.
2. Add it to the watchlist.
3. Add a portfolio position.
4. Refresh saved prices.
5. Review portfolio analytics.
6. Save a portfolio snapshot.
7. Open the what-if scenario planner.
8. Run a price-change scenario.
9. Add scenario notes.
10. Save the scenario to the database.
11. Open Database Scenario History.
12. Show filters, charts, reports, and delete safety.
13. Open App Health Check and Deployment Checklist.

### 12. Disclaimer

This app is for educational and portfolio purposes. It is not financial advice. Market data should be verified before making real investment decisions.
"""
    )


def render_project_metadata_panel() -> None:
    """Render project metadata for portfolio presentation."""
    st.subheader("Project Metadata")

    metadata_rows = [
        {
            "Field": "Version",
            "Value": PROJECT_VERSION_LABEL,
        },
        {
            "Field": "Project Status",
            "Value": PROJECT_STATUS_LABEL,
        },
        {
            "Field": "Build Type",
            "Value": PROJECT_BUILD_TYPE,
        },
        {
            "Field": "Last Updated",
            "Value": PROJECT_LAST_UPDATED,
        },
    ]

    metadata_df = pd.DataFrame(metadata_rows)

    meta_col1, meta_col2, meta_col3 = st.columns(3)

    meta_col1.metric("Version", PROJECT_VERSION_LABEL)
    meta_col2.metric("Status", PROJECT_STATUS_LABEL)
    meta_col3.metric("Build Type", PROJECT_BUILD_TYPE)

    st.dataframe(
        metadata_df,
        use_container_width=True,
        hide_index=True,
    )
