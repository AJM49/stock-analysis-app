from datetime import UTC, date, datetime
from unittest.mock import MagicMock

import pytest

from scripts import import_sec_cash_flow as importer
from ui import valuation_views as views
from valuation import sec_eps as sec

PRICE_DATE = date(2026, 12, 10)
ROW = {
    "start": "2025-09-28", "end": "2026-09-26", "filed": "2026-11-03",
    "accn": "0000320193-26-000026", "form": "10-K", "val": 8.98,
}


def facts(*rows, unit="USD/shares"):
    return {"cik": 320193, "facts": {"us-gaap": {
        "EarningsPerShareDiluted": {"units": {unit: list(rows)}}}}}


def test_selects_aapl_annual_diluted_eps_even_with_duplicate_facts():
    record = sec.select_aapl_eps(facts(ROW, ROW), PRICE_DATE)
    assert record.diluted_eps == 8.98
    assert record.period_end == date(2026, 9, 26)
    assert record.accession == ROW["accn"]


@pytest.mark.parametrize("payload,day", [
    (facts(ROW, unit="USD"), PRICE_DATE),
    (facts(ROW, ROW | {"val": 9.25}), PRICE_DATE),
    (facts(ROW | {"val": True}), PRICE_DATE),
    (facts(ROW), date(2026, 11, 3)),
    (facts(ROW), date(2027, 1, 25)),
    (facts(ROW) | {"cik": 1}, PRICE_DATE),
    (facts(ROW, ROW | {
        "start": "2026-09-27", "end": "2026-12-26", "filed": "2027-01-14",
        "form": "10-Q", "accn": "0000320193-27-000007", "val": 2.5,
    }), date(2027, 1, 15)),
])
def test_rejects_conflicts_wrong_units_future_stale_or_superseded_fy(payload, day):
    assert sec.select_aapl_eps(payload, day) is None


def test_importer_atomic_export_then_fail_closed(monkeypatch, tmp_path):
    fetch = MagicMock()
    fetch.return_value.json.return_value = facts(ROW)
    monkeypatch.setattr(importer.requests, "get", fetch)
    out = tmp_path / "eps.json"
    assert "Prepared" in importer.run_import(PRICE_DATE, "Test test@example.com", out, eps=True)
    fetch.assert_called_once()
    record = sec.read_aapl_eps_import(out, now=datetime.now(UTC))
    assert record.snapshot.diluted_eps == 8.98
    assert "Unchanged" in importer.run_import(PRICE_DATE, "Test test@example.com", out, eps=True)
    previous = out.read_bytes()
    fetch.return_value.json.return_value = facts(ROW, ROW | {"val": 1.0})
    with pytest.raises(ValueError, match="No unambiguous"):
        importer.run_import(PRICE_DATE, "Test test@example.com", out, eps=True)
    assert out.read_bytes() == previous


def test_live_artifact_and_runtime_date_guard():
    assert sec.load_aapl_eps(PRICE_DATE).diluted_eps == 8.98
    assert sec.load_aapl_eps(date(2026, 12, 9)) is None
    assert sec.load_aapl_eps(date(2027, 1, 25)) is None


def test_aapl_ui_uses_filed_value_without_alpha_vantage_or_profile_lookup(monkeypatch):
    mock_st = MagicMock()
    mock_st.columns.return_value = (MagicMock(), MagicMock())
    monkeypatch.setattr(views, "st", mock_st)
    cache = MagicMock(side_effect=AssertionError("should not use cached profile"))
    monkeypatch.setattr(views, "calculate_cached_valuation", cache)
    record = sec.select_aapl_eps(facts(ROW), PRICE_DATE)
    views.render_cached_valuation_research("AAPL", 341.43, price_date=PRICE_DATE, sec_eps=record)
    mock_st.columns.return_value[0].metric.assert_called_once_with("Calculated trailing P/E", "38.02x")
    assert "8.98" in mock_st.markdown.call_args.args[0]
    assert "2026-09-26" in mock_st.markdown.call_args.args[0]
    assert "2026-12-10" in mock_st.markdown.call_args.args[0]
    cache.assert_not_called()
    mock_st.warning.assert_not_called()


def test_nonpositive_filed_eps_never_shows_a_ratio(monkeypatch):
    mock_st = MagicMock()
    mock_st.columns.return_value = (MagicMock(), MagicMock())
    monkeypatch.setattr(views, "st", mock_st)
    record = sec.select_aapl_eps(facts(ROW | {"val": -1.0}), PRICE_DATE)
    views.render_cached_valuation_research("AAPL", 100.0, price_date=PRICE_DATE, sec_eps=record)
    mock_st.columns.return_value[0].metric.assert_called_once_with("Calculated trailing P/E", "N/A")
