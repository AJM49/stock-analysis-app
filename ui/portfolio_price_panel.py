"""Owner workspace controls for incomplete Portfolio prices."""
from time import time

import pandas as pd
import streamlit as st

from services.portfolio_price_refresh import MAX_REFRESH_TICKERS, pending_portfolio_tickers, refresh_portfolio_prices
from ui.owner_access import is_owner

RESULT_KEY = "portfolio_price_refresh_results"
LIMIT_AT_KEY = "portfolio_price_refresh_limit_at"


def render_portfolio_price_panel(portfolio_df) -> None:
    if portfolio_df is None or portfolio_df.empty or not is_owner():
        return

    results = st.session_state.get(RESULT_KEY, {})
    pending = pending_portfolio_tickers(portfolio_df, results)
    if not pending and not results:
        return

    st.subheader("Portfolio price coverage")
    st.caption(f"{len(portfolio_df) - len(pending)} of {len(portfolio_df)} positions have a usable dated close."
               if portfolio_df["Ticker"].is_unique else
               f"{len(pending)} unique tickers still need current prices.")
    if pending:
        gaps = portfolio_df[portfolio_df["Ticker"].isin(pending)]
        if "Price Issue" in gaps and gaps["Price Issue"].eq("Price cache unavailable").any():
            st.warning("The price cache could not be read. Retry the page before spending provider quota.")
        else:
            st.table(gaps[["Ticker", "Price Issue", "Price Date"]].rename(
                columns={"Price Date": "Last cached close date"}))
            cooldown = time() - st.session_state.get(LIMIT_AT_KEY, 0.0) < 60
            if cooldown:
                st.caption("The provider limit stopped the last refresh. Retry after quota is available.")
            requested = st.button(
                "Refresh missing prices", disabled=cooldown,
                help=f"Requests daily prices only, up to {MAX_REFRESH_TICKERS} tickers per click.",
            )
            if requested:
                with st.spinner("Refreshing missing Portfolio closes…"):
                    results = refresh_portfolio_prices(portfolio_df, earlier=results)
                st.session_state[RESULT_KEY] = results
                if any(results[ticker].status == "Provider limit" for ticker in pending if ticker in results):
                    st.session_state[LIMIT_AT_KEY] = time()
                st.rerun()
    shown = [
        {"Ticker": ticker, "Last refresh": result.status, "Details": result.detail}
        for ticker, result in results.items() if ticker in set(portfolio_df["Ticker"])
    ]
    if shown:
        st.caption("Last refresh results in this session")
        st.table(pd.DataFrame(shown))
    return
