"""Macro strip panel (Phase 3 Sprint 3), Research workspace.

Fed funds, CPI inflation (YoY), unemployment, and the 10Y Treasury
yield from FRED, above the dashboard so every chart is read against
the economic backdrop.

Access policy (documented choice, same strictness as the quote and
research planes): fetching is owner-only — it auto-fires on page load
and spends the owner's FRED key quota, even though macro data itself
is public. Demo/unconfigured visitors see the already-cached
snapshot if an owner session fetched one within the 12h TTL (public
data, zero provider calls), otherwise an honest owner-only /
not-configured caption. Before the owner adds FRED_API_KEY, the
owner sees the not-configured state and the app works normally.
"""
from __future__ import annotations

from typing import Any

import streamlit as st

from services import macro_service as ms
from ui.glossary_panel import learn_link_markdown


def macro_allowed(mode: str | None = None) -> bool:
    """Only a verified owner session may spend FRED quota."""
    if mode is None:
        from ui.owner_access import access_mode

        mode = access_mode()
    return mode == "owner"


def build_macro_data(
    *,
    mode: str | None = None,
    service: Any = None,
) -> dict[str, Any]:
    """Assemble strip data; provider calls only in owner mode.

    Injectable service keeps gating testable without network.
    Never raises.
    """
    if mode is None:
        from ui.owner_access import access_mode

        mode = access_mode()
    owner = mode == "owner"
    service = service or ms._default_service
    snapshot = None
    try:
        # Owner fetches (TTL-cached in the service); everyone else
        # only peeks at what an owner session already cached.
        snapshot = service.get_snapshot() if owner else service.peek_cached()
    except Exception:
        snapshot = None
    return {"mode": mode, "owner": owner, "snapshot": snapshot}


def format_metric_value(metric: ms.MacroMetric) -> str:
    return f"{metric.value:,.2f}{metric.unit}"


def format_metric_delta(metric: ms.MacroMetric) -> str | None:
    if metric.previous_value is None:
        return None
    delta = metric.value - metric.previous_value
    if abs(delta) < 0.005:
        return "unchanged vs prior"
    return f"{delta:+.2f} pts vs prior"


def render_macro_strip() -> None:
    try:
        data = build_macro_data()
    except Exception:
        return  # Macro backdrop must never break the dashboard.
    snapshot: ms.MacroSnapshot | None = data["snapshot"]

    st.subheader("Macro backdrop")
    if snapshot is None or not snapshot.metrics:
        if data["owner"] and snapshot is not None and not snapshot.configured:
            st.caption(
                "Macro data not configured yet: add a free FRED API key "
                "as FRED_API_KEY in Streamlit secrets to light up fed "
                "funds, inflation, unemployment, and the 10Y yield here."
            )
        elif data["owner"]:
            st.caption(
                "Macro data unavailable right now (FRED fetch failed); "
                "it retries automatically within 12 hours."
            )
        else:
            st.caption(
                "Macro backdrop (fed funds, inflation, unemployment, "
                "10Y yield) is owner-only so visitors cannot spend the "
                "shared data quota."
            )
        return

    columns = st.columns(len(snapshot.metrics))
    for column, metric in zip(columns, snapshot.metrics):
        with column:
            st.metric(
                metric.label,
                format_metric_value(metric),
                delta=format_metric_delta(metric),
                delta_color="off",
            )
            st.caption(f"As of {metric.as_of.isoformat()} · FRED {metric.series_id}")
            st.caption(metric.one_liner)
            link = learn_link_markdown(metric.glossary_slug)
            if link:
                st.caption(f"Learn: {link}")
    st.caption(
        "Source: FRED (Federal Reserve Bank of St. Louis), cached up to "
        "12h. CPI shown as year-over-year % computed from the index."
    )
