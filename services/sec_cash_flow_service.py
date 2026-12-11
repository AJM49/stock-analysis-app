"""Load/save the SEC cash-flow research snapshot without using market-data quota."""
from dataclasses import replace
from datetime import date
import json

import requests
import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from database import (
    read_sec_cash_flow_snapshot, save_sec_cash_flow_snapshot, seed_sec_cash_flow_snapshot,
)
from valuation.sec_cash_flow import (
    AAPL_TICKER, AAPL_URL, AAPL_VERIFIED_10K, CashFlowSnapshot, select_aapl_cash_flow,
)

SEC_HEADERS = {
    "User-Agent": "StockAnalysisApp AJM49@users.noreply.github.com",
    "Accept": "application/json",
}


@st.cache_data(ttl=3600, show_spinner=False)
def _request_aapl_company_facts() -> tuple[dict | None, str | None]:
    try:
        response = requests.get(AAPL_URL, headers=SEC_HEADERS, timeout=(5, 12))
        response.raise_for_status()
        data = response.json()
        if isinstance(data, dict):
            return data, None
        return None, "SEC EDGAR returned an unexpected format."
    except requests.HTTPError as error:
        status = error.response.status_code if error.response is not None else None
        return None, f"SEC EDGAR refresh unavailable (HTTP {status})." if status else "SEC EDGAR returned an HTTP error."
    except requests.Timeout:
        return None, "SEC EDGAR refresh timed out."
    except (requests.RequestException, ValueError):
        return None, "SEC EDGAR did not respond with usable data."


def refresh_aapl_cash_flow(price_date: date) -> tuple[CashFlowSnapshot | None, str]:
    payload, error = _request_aapl_company_facts()
    if payload is None:
        return None, error or "SEC EDGAR did not respond with usable data."
    snapshot = select_aapl_cash_flow(payload, price_date)
    if snapshot is None:
        return None, "The SEC feed did not contain a complete, date-matched cash-flow record."
    try:
        save_sec_cash_flow_snapshot(AAPL_TICKER, json.dumps(snapshot.as_dict()))
    except SQLAlchemyError:
        return snapshot, "SEC data loaded, but the app could not save it to the cache."
    return replace(snapshot, from_cache=True), "SEC cash-flow snapshot saved."


def load_aapl_cash_flow(price_date: date) -> CashFlowSnapshot | None:
    snapshots = [AAPL_VERIFIED_10K]
    try:
        data = read_sec_cash_flow_snapshot(AAPL_TICKER)
        if not data and AAPL_VERIFIED_10K.usable_on(price_date):
            seed_sec_cash_flow_snapshot(AAPL_TICKER, json.dumps(AAPL_VERIFIED_10K.as_dict()))
            data = read_sec_cash_flow_snapshot(AAPL_TICKER)
        if data:
            record = json.loads(data)
            record["accessions"] = tuple(record["accessions"])
            snapshot = CashFlowSnapshot(**record)
            if snapshot.usable_on(price_date):
                snapshots.append(replace(snapshot, from_cache=True))
    except (SQLAlchemyError, KeyError, ValueError, TypeError):
        pass
    eligible = [snapshot for snapshot in snapshots if snapshot.usable_on(price_date)]
    return max(eligible, key=lambda s: (s.period_end, s.filed, s.from_cache), default=None)
