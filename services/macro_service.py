"""Macro backdrop (Phase 3 Sprint 3): FRED series, cached 12h.

Series: FEDFUNDS (effective fed funds rate), CPIAUCSL (CPI index,
shown as year-over-year % computed here), UNRATE (unemployment rate),
DGS10 (10-year Treasury yield).

Policy, same spirit as the quote/research planes:
- Key ``FRED_API_KEY`` from st.secrets, then env (same pattern as
  FINNHUB_API_KEY). No key -> ``configured=False`` snapshot and zero
  network calls, so the app works before the owner adds the key.
- Owner-only at the UI layer (auto-fire on page load spends the
  owner's key quota, even though macro data itself is public).
- Whole-snapshot TTL cache (12h) in-process; negative results (all
  fetches failed) are cached for the same TTL so a FRED outage does
  not re-spend calls on every Streamlit rerun. Demo visitors may be
  shown the already-cached snapshot (public data, zero new calls).
- Never raises: failures degrade to missing metrics / empty snapshot.
"""
from __future__ import annotations

import os
import threading
import time as time_module
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable

import requests

from core.app_logging import log_warning

FRED_OBSERVATIONS_URL = "https://api.stlouisfed.org/fred/series/observations"
HTTP_TIMEOUT_SECONDS = 8
MACRO_TTL_SECONDS = 12 * 3600
# CPI needs 13 monthly points for YoY (+1 for prior YoY); daily DGS10
# just needs the latest few. One generous limit keeps it simple.
OBSERVATION_LIMIT = 16


@dataclass(frozen=True)
class SeriesSpec:
    key: str
    series_id: str
    label: str
    unit: str                 # display suffix, e.g. "%"
    one_liner: str            # plain-English meaning
    glossary_slug: str        # learn/glossary.py slug
    yoy: bool = False         # compute year-over-year % (CPI)


SERIES: tuple[SeriesSpec, ...] = (
    SeriesSpec(
        key="fed_funds", series_id="FEDFUNDS", label="Fed funds rate",
        unit="%",
        one_liner="The Fed's policy rate — higher means pricier borrowing "
                  "and tighter money.",
        glossary_slug="federal-funds-rate",
    ),
    SeriesSpec(
        key="cpi_yoy", series_id="CPIAUCSL", label="Inflation (CPI YoY)",
        unit="%",
        one_liner="How much consumer prices rose vs a year ago — the "
                  "inflation gauge the Fed watches.",
        glossary_slug="inflation",
        yoy=True,
    ),
    SeriesSpec(
        key="unemployment", series_id="UNRATE", label="Unemployment",
        unit="%",
        one_liner="Share of the labor force jobless and looking — a "
                  "late-cycle health check.",
        glossary_slug="unemployment-rate",
    ),
    SeriesSpec(
        key="treasury_10y", series_id="DGS10", label="10Y Treasury yield",
        unit="%",
        one_liner="The market's long-term interest rate — it prices "
                  "mortgages and stock valuations alike.",
        glossary_slug="treasury-yield",
    ),
)


@dataclass(frozen=True)
class MacroMetric:
    key: str
    series_id: str
    label: str
    value: float              # CPI: YoY %; others: series value
    unit: str
    as_of: date               # observation date of the latest point
    one_liner: str
    glossary_slug: str
    previous_value: float | None = None  # prior obs (CPI: prior YoY)


@dataclass(frozen=True)
class MacroSnapshot:
    configured: bool          # FRED_API_KEY present
    metrics: tuple[MacroMetric, ...] = ()

    def by_key(self, key: str) -> MacroMetric | None:
        for metric in self.metrics:
            if metric.key == key:
                return metric
        return None


def get_fred_key() -> str | None:
    """Same pattern as the Finnhub key: st.secrets, then env."""
    api_key = None
    try:
        import streamlit as st

        api_key = st.secrets.get("FRED_API_KEY")
    except Exception:
        api_key = None
    if not api_key:
        api_key = os.getenv("FRED_API_KEY")
    if not api_key:
        return None
    return str(api_key).strip() or None


def fred_configured() -> bool:
    return get_fred_key() is not None


# -- pure parsers (fixture-tested, no network) --------------------------

def parse_observations(payload: Any) -> list[tuple[date, float]]:
    """FRED observations payload -> [(date, value)] ascending.

    FRED marks missing values as "."; those rows are dropped, as are
    unparseable dates/values and non-dict rows.
    """
    rows = payload.get("observations") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    points: list[tuple[date, float]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            when = date.fromisoformat(str(row.get("date") or ""))
            value = float(row.get("value"))
        except (TypeError, ValueError):
            continue
        points.append((when, value))
    points.sort(key=lambda point: point[0])
    return points


def yoy_percent(points: list[tuple[date, float]],
                index: int = -1) -> float | None:
    """YoY % for the point at ``index`` vs the same month a year prior.

    Monthly series: match on (year-1, month), not position, so a
    missing month yields None instead of a silently wrong comparison.
    """
    if not points:
        return None
    try:
        when, value = points[index]
    except IndexError:
        return None
    prior = {(d.year, d.month): v for d, v in points}.get(
        (when.year - 1, when.month))
    if prior is None or prior == 0:
        return None
    return (value / prior - 1.0) * 100.0


def metric_from_points(spec: SeriesSpec,
                       points: list[tuple[date, float]]) -> MacroMetric | None:
    if not points:
        return None
    as_of = points[-1][0]
    if spec.yoy:
        value = yoy_percent(points, -1)
        if value is None:
            return None
        previous = yoy_percent(points, -2) if len(points) >= 2 else None
    else:
        value = points[-1][1]
        previous = points[-2][1] if len(points) >= 2 else None
    return MacroMetric(
        key=spec.key, series_id=spec.series_id, label=spec.label,
        value=value, unit=spec.unit, as_of=as_of,
        one_liner=spec.one_liner, glossary_slug=spec.glossary_slug,
        previous_value=previous,
    )


# -- fetching -------------------------------------------------------------

def _fetch_series_payload(series_id: str) -> Any:
    api_key = get_fred_key()
    if not api_key:
        return None
    try:
        response = requests.get(
            FRED_OBSERVATIONS_URL,
            params={
                "series_id": series_id,
                "api_key": api_key,
                "file_type": "json",
                "sort_order": "desc",
                "limit": OBSERVATION_LIMIT,
            },
            timeout=HTTP_TIMEOUT_SECONDS,
        )
        if response.status_code != 200:
            log_warning(f"FRED {series_id} HTTP {response.status_code}")
            return None
        return response.json()
    except Exception:
        log_warning(f"FRED {series_id} request failed")
        return None


class MacroService:
    """12h TTL-cached macro snapshot. Never raises.

    Negative results are cached for the same TTL. The no-key state is
    NOT cached (checked fresh each call, zero network), so adding the
    secret + rebooting lights the panel up immediately.
    """

    def __init__(
        self,
        *,
        fetcher: Callable[[str], Any] | None = None,
        key_provider: Callable[[], str | None] | None = None,
        ttl_seconds: float = MACRO_TTL_SECONDS,
        clock: Callable[[], float] | None = None,
    ):
        self._fetcher = fetcher or _fetch_series_payload
        self._key_provider = key_provider or get_fred_key
        self._ttl = ttl_seconds
        self._clock = clock or time_module.monotonic
        self._cache: tuple[float, MacroSnapshot] | None = None
        self._lock = threading.Lock()

    def peek_cached(self) -> MacroSnapshot | None:
        """Already-cached snapshot within TTL, else None. No fetching.

        Lets demo visitors see public macro data an owner session
        already paid for, with zero provider calls of their own.
        """
        with self._lock:
            if self._cache and self._clock() - self._cache[0] < self._ttl:
                return self._cache[1]
        return None

    def get_snapshot(self) -> MacroSnapshot:
        try:
            configured = bool(self._key_provider())
        except Exception:
            configured = False
        if not configured:
            return MacroSnapshot(configured=False)
        cached = self.peek_cached()
        if cached is not None:
            return cached
        metrics: list[MacroMetric] = []
        for spec in SERIES:
            try:
                payload = self._fetcher(spec.series_id)
            except Exception:
                payload = None
            metric = metric_from_points(spec, parse_observations(payload))
            if metric is not None:
                metrics.append(metric)
        snapshot = MacroSnapshot(configured=True, metrics=tuple(metrics))
        with self._lock:
            self._cache = (self._clock(), snapshot)
        return snapshot

    def clear_cache(self) -> None:
        with self._lock:
            self._cache = None


_default_service = MacroService()


def get_macro_snapshot() -> MacroSnapshot:
    return _default_service.get_snapshot()


def peek_macro_snapshot() -> MacroSnapshot | None:
    return _default_service.peek_cached()


def clear_macro_cache() -> None:
    _default_service.clear_cache()
