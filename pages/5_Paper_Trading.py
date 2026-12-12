"""Streamlit paper-trading dashboard."""

import streamlit as st

from ui.owner_access import render_owner_access, require_owner
from ui.paper_trading.page import PAGE_TITLE, render_paper_trading_page

from database import init_database


st.set_page_config(
    page_title=PAGE_TITLE,
    layout="wide",
)

render_owner_access()
require_owner()
init_database()

render_paper_trading_page()
