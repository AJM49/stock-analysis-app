"""Research journal UI for the Backtesting page.

All DB access goes through services.research_journal, which never
raises; failures surface as info messages here.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from services.research_journal import (
    delete_entry,
    extract_journal_metrics,
    list_entries,
    redact_entries,
    save_entry,
)

_COMPARE_ROWS = (
    ("Total return %", "total_return_pct"),
    ("Excess vs buy & hold %", "strategy_excess_return_pct"),
    ("Excess vs SPY %", "strategy_excess_vs_index_pct"),
    ("SPY return %", "index_benchmark_total_return_pct"),
    ("Max drawdown %", "max_drawdown_pct"),
    ("Sharpe", "sharpe_ratio"),
    ("Win rate %", "win_rate_pct"),
    ("Trades", "number_of_trades"),
    ("Ending value $", "ending_value"),
    ("Costs paid $", "total_costs_paid"),
)


def _fmt(value, digits=2):
    if value is None:
        return "—"
    try:
        return f"{float(value):,.{digits}f}"
    except (TypeError, ValueError):
        return str(value)


def render_save_to_journal(
    *,
    ticker: str,
    period: str,
    params: dict,
    result: dict,
    data_source: str | None,
    data_as_of,
    read_only: bool = False,
    actor: str = "owner",
) -> None:
    st.subheader("Save to research journal")
    if read_only:
        st.info(
            "Demo mode is read-only: saving to the research journal "
            "is owner-only. Your results above are yours to explore."
        )
        return
    note = st.text_input(
        "Note (what were you testing? what did you learn?)",
        key="journal_note_input",
        placeholder="e.g. Costs at 50bps killed the edge vs SPY",
    )
    if st.button("Save this run", key="journal_save_button"):
        entry_id = save_entry(
            ticker=ticker,
            period=period,
            strategy_name=str(result.get("strategy_name", "Strategy")),
            params=params,
            metrics=extract_journal_metrics(result),
            note=note,
            data_source=data_source,
            data_as_of=data_as_of,
            actor=actor,
        )
        if entry_id is None:
            st.info(
                "Journal unavailable right now (database unreachable). "
                "Your backtest results above are unaffected."
            )
        else:
            st.success(f"Saved to research journal (entry #{entry_id}).")


def _entry_label(entry: dict) -> str:
    created = entry.get("created_at")
    stamp = created.strftime("%Y-%m-%d %H:%M") if created else "?"
    params = entry.get("params", {})
    windows = ""
    if "short_window" in params and "long_window" in params:
        windows = f" {params['short_window']}/{params['long_window']}"
    return f"#{entry['id']} · {stamp} · {entry['ticker']} {entry['period']}{windows}"


def render_journal(
    read_only: bool = False,
    redact_notes: bool = False,
    actor: str = "owner",
) -> None:
    st.subheader("Research journal")
    entries = list_entries(limit=50)
    if redact_notes:
        entries = redact_entries(entries)
        st.caption(
            "Demo view: saved runs are visible, owner notes are hidden."
        )
    if not entries:
        st.info(
            "No saved runs yet (or the journal database is unreachable). "
            "Run a backtest and save it to start your track record."
        )
        return

    rows = []
    for entry in entries:
        params, metrics = entry["params"], entry["metrics"]
        rows.append(
            {
                "ID": entry["id"],
                "Saved (UTC)": entry["created_at"],
                "Ticker": entry["ticker"],
                "Period": entry["period"],
                "Windows": (
                    f"{params.get('short_window', '—')}/"
                    f"{params.get('long_window', '—')}"
                ),
                "Return %": metrics.get("total_return_pct"),
                "Excess vs SPY %": metrics.get(
                    "strategy_excess_vs_index_pct"
                ),
                "Drawdown %": metrics.get("max_drawdown_pct"),
                "Note": entry["note"],
            }
        )
    st.dataframe(
        pd.DataFrame(rows), use_container_width=True, hide_index=True
    )

    labels = {_entry_label(e): e for e in entries}
    selected = st.multiselect(
        "Compare up to 4 entries",
        options=list(labels),
        max_selections=4,
        key="journal_compare_select",
    )
    if selected:
        compare = {"Metric": [label for label, _ in _COMPARE_ROWS]}
        for label in selected:
            entry = labels[label]
            compare[label] = [
                _fmt(entry["metrics"].get(key)) for _, key in _COMPARE_ROWS
            ]
        st.dataframe(
            pd.DataFrame(compare), use_container_width=True, hide_index=True
        )

    if read_only:
        return
    delete_label = st.selectbox(
        "Delete an entry",
        options=["—"] + list(labels),
        key="journal_delete_select",
    )
    if delete_label != "—" and st.button(
        "Delete selected entry", key="journal_delete_button"
    ):
        if delete_entry(labels[delete_label]["id"], actor=actor):
            st.success("Entry deleted.")
            st.rerun()
        else:
            st.info("Delete failed (database unreachable). Entry kept.")
