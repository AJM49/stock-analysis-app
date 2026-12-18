"""Phase 3 Sprint 3 macro service + panel gating. No live network."""
from datetime import date

from learn.glossary import get_term
from services.macro_service import (
    SERIES,
    MacroService,
    MacroSnapshot,
    metric_from_points,
    parse_observations,
    yoy_percent,
)
from ui.macro_panel import build_macro_data, format_metric_delta


def _payload(points):
    return {"observations": [
        {"date": d, "value": str(v)} for d, v in points]}


# Monthly CPI index: Dec 2025 = 300, Dec 2026 = 309 -> +3.0% YoY.
CPI_POINTS = [(f"2025-{m:02d}-01", 290.0 + m) for m in range(1, 13)]
CPI_POINTS += [(f"2026-{m:02d}-01", 300.0 + m * 0.75) for m in range(1, 13)]
# Fix Dec values exactly: 2025-12 = 300, 2026-12 = 309.
CPI_POINTS[11] = ("2025-12-01", 300.0)
CPI_POINTS[23] = ("2026-12-01", 309.0)
CPI_POINTS[22] = ("2026-11-01", 308.0)
CPI_POINTS[10] = ("2025-11-01", 299.0)

FIXTURES = {
    "FEDFUNDS": _payload([("2026-11-01", 4.33), ("2026-12-01", 4.08)]),
    "CPIAUCSL": _payload(CPI_POINTS),
    "UNRATE": _payload([("2026-11-01", 4.2), ("2026-12-01", 4.2)]),
    "DGS10": _payload([("2026-12-16", 4.15), ("2026-12-17", 4.20)]),
}


def _service(calls, clock=None, key="test-key"):
    def fetcher(series_id):
        calls.append(series_id)
        return FIXTURES.get(series_id)
    return MacroService(
        fetcher=fetcher, key_provider=lambda: key,
        clock=clock or (lambda: 1000.0))


def test_parse_observations_sorts_and_drops_missing():
    payload = {"observations": [
        {"date": "2026-12-01", "value": "4.08"},
        {"date": "2026-11-01", "value": "4.33"},
        {"date": "2026-10-01", "value": "."},      # FRED missing marker
        {"date": "garbage", "value": "1.0"},
        {"date": "2026-09-01", "value": "n/a"},
        "not-a-dict",
    ]}
    assert parse_observations(payload) == [
        (date(2026, 11, 1), 4.33), (date(2026, 12, 1), 4.08)]


def test_parse_observations_garbage_payloads():
    assert parse_observations(None) == []
    assert parse_observations({}) == []
    assert parse_observations({"observations": "nope"}) == []
    assert parse_observations({"error_code": 400}) == []


def test_cpi_yoy_math():
    points = parse_observations(FIXTURES["CPIAUCSL"])
    assert abs(yoy_percent(points) - 3.0) < 1e-9
    # Prior month YoY: 308 vs 299.
    assert abs(yoy_percent(points, -2) - (308 / 299 - 1) * 100) < 1e-9


def test_yoy_missing_prior_month_is_none_not_wrong():
    points = [(date(2026, 12, 1), 309.0), (date(2026, 11, 1), 308.0)]
    assert yoy_percent(points) is None
    assert yoy_percent([]) is None


def test_metric_from_points_cpi_and_plain():
    specs = {spec.key: spec for spec in SERIES}
    cpi = metric_from_points(
        specs["cpi_yoy"], parse_observations(FIXTURES["CPIAUCSL"]))
    assert abs(cpi.value - 3.0) < 1e-9
    assert cpi.as_of == date(2026, 12, 1)
    assert cpi.previous_value is not None
    fed = metric_from_points(
        specs["fed_funds"], parse_observations(FIXTURES["FEDFUNDS"]))
    assert fed.value == 4.08 and fed.previous_value == 4.33
    assert metric_from_points(specs["fed_funds"], []) is None


def test_snapshot_all_four_series():
    calls = []
    snapshot = _service(calls).get_snapshot()
    assert snapshot.configured
    assert [m.key for m in snapshot.metrics] == [
        "fed_funds", "cpi_yoy", "unemployment", "treasury_10y"]
    assert calls == ["FEDFUNDS", "CPIAUCSL", "UNRATE", "DGS10"]
    assert snapshot.by_key("treasury_10y").value == 4.20


def test_ttl_cache_and_expiry():
    calls = []
    now = [1000.0]
    service = _service(calls, clock=lambda: now[0])
    service.get_snapshot()
    service.get_snapshot()
    assert len(calls) == 4  # second call served from cache
    now[0] += 12 * 3600 + 1
    service.get_snapshot()
    assert len(calls) == 8  # TTL expired -> refetch


def test_negative_caching_on_total_failure():
    calls = []

    def fetcher(series_id):
        calls.append(series_id)
        raise RuntimeError("FRED down")

    service = MacroService(fetcher=fetcher, key_provider=lambda: "k",
                           clock=lambda: 1000.0)
    snapshot = service.get_snapshot()
    assert snapshot.configured and snapshot.metrics == ()
    service.get_snapshot()
    assert len(calls) == 4  # failure cached, no rerun quota burn


def test_no_key_state_zero_calls_not_cached():
    calls = []
    service = _service(calls, key=None)
    snapshot = service.get_snapshot()
    assert snapshot == MacroSnapshot(configured=False)
    assert calls == []
    # Key appears later (owner adds secret): next call fetches.
    service._key_provider = lambda: "now-set"
    assert service.get_snapshot().configured
    assert len(calls) == 4


def test_partial_failure_keeps_other_metrics():
    def fetcher(series_id):
        if series_id == "DGS10":
            return None
        return FIXTURES[series_id]

    service = MacroService(fetcher=fetcher, key_provider=lambda: "k",
                           clock=lambda: 1000.0)
    snapshot = service.get_snapshot()
    assert [m.key for m in snapshot.metrics] == [
        "fed_funds", "cpi_yoy", "unemployment"]


def test_demo_and_unconfigured_zero_provider_calls():
    calls = []
    service = _service(calls)
    for mode in ("demo", "unconfigured"):
        data = build_macro_data(mode=mode, service=service)
        assert data["snapshot"] is None  # nothing cached yet
    assert calls == []


def test_demo_sees_owner_cached_snapshot_without_calls():
    calls = []
    service = _service(calls)
    owner = build_macro_data(mode="owner", service=service)
    assert len(owner["snapshot"].metrics) == 4
    assert len(calls) == 4
    demo = build_macro_data(mode="demo", service=service)
    assert len(demo["snapshot"].metrics) == 4  # cached public data
    assert len(calls) == 4  # demo spent zero calls


def test_glossary_links_exist_for_every_series():
    for spec in SERIES:
        assert get_term(spec.glossary_slug) is not None, spec.key


def test_delta_formatting():
    snapshot = _service([]).get_snapshot()
    assert format_metric_delta(snapshot.by_key("fed_funds")) == \
        "-0.25 pts vs prior"
    assert format_metric_delta(snapshot.by_key("unemployment")) == \
        "unchanged vs prior"
