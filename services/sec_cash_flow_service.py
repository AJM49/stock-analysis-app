"""Load/save the SEC cash-flow research snapshot without using market-data quota."""
from datetime import date
import json

import requests
import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from database import read_sec_cash_flow_snapshot, save_sec_cash_flow_snapshot
from valuation.sec_cash_flow import (
    AAPL_TICKER, AAPL_URL, AAPL_VERIFIED_10K, CashFlowSnapshot, select_aapl_cash_flow,
)

SEC_HEADERS = {"User-Agent": "StockAnalysisApp AJM49@users.noreply.github.com"}


@st.cache_data(ttl=3600, show_spinner=False)
def _request_aapl_company_facts() -> dict | None:
    try:
        response = requests.get(AAPL_URL, headers=SEC_HEADERS, timeout=(5, 12))
        response.raise_for_status()
        data = response.json()
        return data if isinstance(data, dict) else None
    except (requests.RequestException, ValueError):
        return None


def refresh_aapl_cash_flow(price_date: date) -> tuple[CashFlowSnapshot | None, str]:
    payload = _request_aapl_company_facts()
    if payload is None:
        return None, "SEC EDGAR did not respond with usable data."
    snapshot = select_aapl_cash_flow(payload, price_date)
    if snapshot is None:
        return None, "The SEC feed did not contain a complete, date-matched cash-flow record."
    try:
        save_sec_cash_flow_snapshot(AAPL_TICKER, json.dumps(snapshot.as_dict()))
    except SQLAlchemyError:
        return snapshot, "SEC data loaded, but the app could not save it to the cache."
    return snapshot, "SEC cash-flow snapshot saved."


def load_aapl_cash_flow(price_date: date) -> CashFlowSnapshot | None:
    snapshots = [AAPL_VERIFIED_10K]
    try:
        data = read_sec_cash_flow_snapshot(AAPL_TICKER)
        if data:
            snapshot = CashFlowSnapshot(**json.loads(data))
            if snapshot.usable_on(price_date):
                snapshots.append(snapshot)
    except (SQLAlchemyError, ValueError, TypeError):
        pass
    eligible = [snapshot for snapshot in snapshots if snapshot.usable_on(price_date)]
    return max(eligible, key=lambda s: (s.period_end, s.filed), default=None)
