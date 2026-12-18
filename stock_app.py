import streamlit as st
from controllers.stock_controller import (
    load_stock_dashboard_data,
    refresh_company_fundamentals,
    refresh_daily_prices,
)
from core.price_freshness import latest_dated_close
from services.sec_cash_flow_service import load_aapl_cash_flow
from valuation.sec_cash_flow import AAPL_TICKER
from valuation.sec_eps import load_aapl_eps
from valuation.sec_nvda import NVDA_CASH_FLOW, NVDA_DILUTED_EPS, NVDA_TICKER
from services.fundamentals_status import profile_status, read_refresh_outcome, save_refresh_outcome
from core.provider_errors import is_provider_quota_error
from core.user_messages import get_user_safe_app_error
from core.user_messages import get_user_safe_market_data_error
from core.app_logging import log_error

from config import APP_CAPTION
from config import APP_LAYOUT
from config import APP_PAGE_TITLE
from config import APP_TITLE
from config import DEFAULT_COMPARISON_TICKER
from config import DEFAULT_PERIOD
from config import DEFAULT_PRIMARY_TICKER
from config import PERIOD_OPTIONS
from database import get_database_status
from database import init_database, utc_now
from indicators import add_technical_indicators
from market_data import calculate_price_change
from market_data import load_stock_data
from market_data import validate_ticker
from ui_components import render_company_profile
from ui.valuation_views import (
    render_cached_valuation_research,
    render_valuation_unavailable,
)
from ui_components import render_comparison_chart
from ui_components import render_stock_export
from ui_components import render_stock_header
from ui_components import render_technical_indicators
from ui_components import render_watchlist_sidebar
from ui_components import render_developer_status_panel
from ui_components import render_app_diagnostics_page
from ui_components import render_market_cache_panel
from ui_components import render_release_notes_panel
from ui_components import render_price_chart
from ui_components import render_risk_dashboard
from app_metadata import BUILD_LABEL
from ui.portfolio_workspace import render_portfolio_workspace
from ui.ticker_tape import render_ticker_tape
from ui.glossary_panel import render_glossary_workspace
from ui.research_panel import render_research_panel
from ui.macro_panel import render_macro_strip
from ui.owner_access import (
    can_trigger_provider_refresh,
    is_owner,
    render_owner_access,
    require_owner,
)

st.set_page_config(
    page_title=APP_PAGE_TITLE,
    layout=APP_LAYOUT
)

init_database()

st.title(APP_TITLE)
st.caption(APP_CAPTION)

owner_access = is_owner()
render_owner_access()
if owner_access:
    st.sidebar.info("Database: " + get_database_status())
workspace = st.sidebar.radio(
    "Workspace", ["Research", "Portfolio", "Learn", "Diagnostics"], key="workspace"
)
st.sidebar.caption(BUILD_LABEL)
render_release_notes_panel()

if workspace == "Portfolio":
    require_owner()
    render_portfolio_workspace()
    st.stop()

if workspace == "Learn":
    # Education only: no provider calls, no owner data — demo-safe.
    render_glossary_workspace()
    st.stop()

if workspace == "Diagnostics":
    require_owner()
    render_developer_status_panel(cache_only_mode=True)
    render_market_cache_panel()
    render_app_diagnostics_page(cache_only_mode=True)
    st.stop()

render_ticker_tape()
render_macro_strip()

st.sidebar.header("Dashboard Controls")

ticker = st.sidebar.text_input(
    "Primary Stock Ticker",
    value=DEFAULT_PRIMARY_TICKER,
    key="primary_ticker_input"
).upper().strip()

comparison_ticker = st.sidebar.text_input(
    "Comparison Stock Ticker",
    value=DEFAULT_COMPARISON_TICKER,
    key="comparison_ticker_input"
).upper().strip()

period_index = PERIOD_OPTIONS.index(DEFAULT_PERIOD)

period = st.sidebar.selectbox(
    "Select Time Period",
    options=PERIOD_OPTIONS,
    index=period_index,
    key="period_selector"
)

show_company_overview = st.sidebar.checkbox(
    "Show Company Overview",
    value=True,
    key="show_company_overview"
)

show_recent_data = st.sidebar.checkbox(
    "Show Recent Data Table",
    value=True,
    key="show_recent_data"
)

primary_is_valid, primary_result = validate_ticker(ticker)

if not primary_is_valid:
    st.error(primary_result)
    st.stop()

ticker = primary_result

if owner_access:
    render_watchlist_sidebar(ticker)


st.divider()

try:
    provider_refresh_allowed = can_trigger_provider_refresh()
    cache_only_mode = st.checkbox(
        "Use cached data only",
        value=True,
        disabled=not provider_refresh_allowed,
        help="Uncheck to enable a one-request refresh for the selected ticker.",
    )
    if not provider_refresh_allowed:
        # Demo visitors read the shared cache; they must not spend the
        # owner's provider quota or write to the shared Neon cache.
        cache_only_mode = True
        st.caption(
            "Demo mode: cached data only. Provider refresh is owner-only "
            "so visitors cannot spend the shared data quota."
        )

    refresh_requested = st.button(
        f"Refresh {ticker} daily prices",
        help="Requests daily prices for this ticker only. Does not refresh fundamentals.",
        disabled=cache_only_mode or not provider_refresh_allowed,
    )

    fresh_history, refresh_error = (None, None)
    if refresh_requested and provider_refresh_allowed:
        fresh_history, refresh_error = refresh_daily_prices(ticker, period)
        if refresh_error:
            reason = get_user_safe_market_data_error(
                refresh_error, is_provider_quota_error(refresh_error)
            )
            st.warning(f"{ticker} refresh failed: {reason}")

    refresh_outcome = None
    fundamentals_refresh_requested = st.button(
        f"Refresh {ticker} company fundamentals",
        help="Requests the company overview separately from the daily price.",
        disabled=cache_only_mode or not provider_refresh_allowed,
    )
    if fundamentals_refresh_requested and provider_refresh_allowed:
        attempt_time = utc_now()
        fundamentals_error = refresh_company_fundamentals(ticker)
        refresh_outcome = (
            "rate-limited" if is_provider_quota_error(fundamentals_error)
            else "failed" if fundamentals_error
            else "saved"
        )
        if not save_refresh_outcome(ticker, refresh_outcome, attempt_time):
            st.caption("The fundamentals refresh status could not be saved.")
        if fundamentals_error:
            st.warning(f"{ticker} fundamentals refresh failed: {fundamentals_error}")
        else:
            st.success(f"{ticker} company fundamentals refreshed.")

    stock_result = load_stock_dashboard_data(ticker, period, cache_only=True)
    info = stock_result.info
    history = stock_result.history
    source = "Neon cache"
    if refresh_requested and provider_refresh_allowed and not refresh_error:
        fresh_price, fresh_date, _ = latest_dated_close(fresh_history)
        _, cached_date, _ = latest_dated_close(history)
        if fresh_price is not None and (cached_date is None or fresh_date >= cached_date):
            history, source = fresh_history, "Alpha Vantage"
        else:
            st.warning(f"{ticker} refresh did not return a usable newer close. Showing cache if available.")

    current_price, close_date, price_status = latest_dated_close(history)
    st.subheader("Data Confidence")
    if refresh_outcome is None:
        refresh_outcome = read_refresh_outcome(ticker)
    close_state = (
        "Price unavailable" if current_price is None
        else "Price historical" if price_status == "Historical close"
        else "Price current"
    )
    st.caption(
        f"{close_state} · {profile_status(info.get('profileFetchedAt'), refresh_outcome)}"
    )
    if current_price is None:
        st.metric(f"{ticker} daily close", "N/A")
        st.warning(f"No current price available for {ticker}.")
        if stock_result.error_message and not refresh_error:
            st.caption(get_user_safe_market_data_error(stock_result.error_message, stock_result.is_quota_error))
        render_valuation_unavailable()
        st.stop()

    st.caption(f"{ticker} | Source: {source} | Trading date: {close_date} | {price_status}")
    if price_status == "Historical close":
        st.warning(f"No current price available for {ticker}. The close below is historical.")

    history, volatility = add_technical_indicators(history)
    _, price_change_pct = calculate_price_change(history)

    from ui.live_quotes import fetch_quotes, quotes_allowed

    quote = fetch_quotes([ticker]).get(ticker)
    if quotes_allowed() and st.button(
        "Refresh live quote",
        help="Re-checks the intraday quote (30s cache). Display only; "
             "daily bars and backtests are untouched.",
        key="refresh_live_quote",
    ):
        from services.quote_service import clear_quote_cache

        clear_quote_cache()
        st.rerun()

    render_stock_header(
        info,
        ticker,
        current_price,
        price_change_pct,
        history,
        quote=quote,
        close_date=close_date,
    )

    if price_status == "Historical close":
        render_valuation_unavailable(reason="The latest close is historical.")
    else:
        sec_cash_flow, sec_eps = None, None
        if ticker == AAPL_TICKER:
            sec_cash_flow, sec_eps = load_aapl_cash_flow(close_date), load_aapl_eps(close_date)
        elif ticker == NVDA_TICKER:
            sec_cash_flow, sec_eps = NVDA_CASH_FLOW, NVDA_DILUTED_EPS
        render_cached_valuation_research(ticker, current_price, price_date=close_date,
                                         sec_cash_flow=sec_cash_flow, sec_eps=sec_eps)

    render_company_profile(
        info,
        show_company_overview
    )

    render_technical_indicators(
        history,
        volatility
    )

    if comparison_ticker:
        comparison_is_valid, comparison_result = validate_ticker(
            comparison_ticker
        )

        if not comparison_is_valid:
            st.warning(comparison_result)
        else:
            comparison_ticker = comparison_result

            comparison_info, comparison_history, comparison_error = (
                load_stock_data(comparison_ticker, period, cache_only=True)
            )

            if comparison_error:
                st.warning(comparison_error)
            elif comparison_history is None or comparison_history.empty:
                st.warning(
                    "No comparison data is available for "
                    + comparison_ticker
                    + "."
                )
            else:
                render_comparison_chart(
                    history,
                    comparison_history,
                    ticker,
                    comparison_ticker
                )

    render_price_chart(history, ticker, quote=quote)

    render_risk_dashboard(history, ticker)

    render_research_panel(ticker)

except Exception as error:
    st.error("Unexpected app error: " + str(error))

    with open("app.log", "a", encoding="utf-8") as log_file:
        log_file.write("Unexpected app error: " + str(error) + "\n")
