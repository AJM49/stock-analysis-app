import json
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import MagicMock

import database
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services import sec_cash_flow_service as service
from ui import valuation_views as views
from valuation.integration import CachedValuationResult
from valuation.sec_cash_flow import AAPL_VERIFIED_10K, select_aapl_cash_flow
from valuation.sec_import import SecImport
from scripts import import_sec_cash_flow as cli

import pytest
import requests


def _company_facts():
    return json.loads((Path(__file__).parent / "fixtures/aapl_sec_cash_flow_2026.json").read_text())


def test_annual_matches_apples_filed_10k():
    snap = select_aapl_cash_flow(_company_facts(), date(2026, 12, 10))
    assert snap == AAPL_VERIFIED_10K
    assert snap.free_cash_flow == 136_056_000_000


def test_ytd_bridge_no_addition_of_cumulative_quarters_or_future_filing():
    snap = select_aapl_cash_flow(_company_facts(), date(2026, 11, 3))
    assert snap.period_end == "2026-06-27"
    assert snap.operating_cash_flow == 146_724_000_000
    assert snap.capital_spending == 10_041_000_000
    assert snap.shares == 14_594_180_000
    assert "0000320193-26-000026" not in snap.accessions


def test_missing_comparable_or_wrong_cik_has_no_yield():
    data = _company_facts()
    rows = data["facts"]["us-gaap"]["PaymentsToAcquirePropertyPlantAndEquipment"]["units"]["USD"]
    rows[:] = [row for row in rows if not (
        row["accn"] == "0000320193-26-000020" and row["end"] == "2025-06-28"
    )]
    assert select_aapl_cash_flow(data, date(2026, 8, 4)) is None
    data["cik"] = 0
    assert select_aapl_cash_flow(data, date(2026, 12, 10)) is None


def test_stale_snapshot_does_not_calculate():
    assert not AAPL_VERIFIED_10K.usable_on(date(2027, 5, 1))
    assert not AAPL_VERIFIED_10K.usable_on(date(2026, 10, 28))


def test_reviewed_file_round_trip_older_and_failed_import_keep_neon_unchanged(monkeypatch, tmp_path):
    engine = create_engine("sqlite://")
    database.Base.metadata.create_all(engine)
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=engine))
    path = tmp_path / "aapl_cash_flow.json"
    before = SecImport(date(2026, 12, 10), datetime(2026, 12, 11, tzinfo=UTC), AAPL_VERIFIED_10K)
    path.write_text(json.dumps(before.export()))
    monkeypatch.setattr(service, "ARTIFACT_PATH", path)
    assert service.load_aapl_cash_flow(before.price_date) == AAPL_VERIFIED_10K
    saved = database.read_sec_cash_flow_snapshot("AAPL")
    assert json.loads(saved)["snapshot"]["shares"] == 14_532_182_000
    assert service.load_aapl_cash_flow(before.price_date).imported_at is not None
    assert service.import_reviewed_snapshot(before) == "unchanged"
    older = replace(before, snapshot=replace(before.snapshot, period_end="2026-08-01"))
    assert service.import_reviewed_snapshot(older) == "older_or_conflicting"
    path.write_text("not valid JSON")
    assert service.load_aapl_cash_flow(before.price_date).from_cache
    assert database.read_sec_cash_flow_snapshot("AAPL") == saved
    engine.dispose()


def test_cli_failure_and_duplicates_do_not_change_an_existing_artifact(monkeypatch, tmp_path):
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return _company_facts()

    monkeypatch.setattr(cli.requests, "get", lambda *_, **__: Response())
    output = tmp_path / "aapl.json"
    args = date(2026, 12, 10), "StockAnalysisApp contact@example.com", output
    assert "Prepared" in cli.run_import(*args)
    verified = output.read_bytes()
    assert "Unchanged" in cli.run_import(*args)
    assert output.read_bytes() == verified

    def fail(*_, **__):
        raise requests.HTTPError("Forbidden")

    monkeypatch.setattr(cli.requests, "get", fail)
    with pytest.raises(requests.HTTPError):
        cli.run_import(*args)
    assert output.read_bytes() == verified


def test_sec_yield_stays_available_when_pe_fundamentals_are_stale(monkeypatch):
    st = MagicMock()
    left, right = MagicMock(), MagicMock()
    st.columns.return_value = (left, right)
    monkeypatch.setattr(views, "st", st)
    result = CachedValuationResult("AAPL", None, None, None, ("Company profile is stale.",))
    views.render_valuation_result(
        result, price=250.00, price_date=date(2026, 12, 10), sec_cash_flow=AAPL_VERIFIED_10K
    )
    left.metric.assert_called_once_with("Calculated trailing P/E", "N/A")
    right.metric.assert_called_once_with("Free cash flow yield", "3.74%")
    assert "2026-09-26" in " ".join(call.args[0] for call in st.caption.call_args_list)
    assert "/000032019326000026/" in st.markdown.call_args.args[0]
