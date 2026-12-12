from pathlib import Path
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

import database
import ui.owner_access as access
import ui.portfolio_workspace as portfolio
import ui_components

ROOT = Path(__file__).resolve().parents[1]
OWNER = "owner@example.com"
CLAIMS = {
    "iss": "https://accounts.google.com",
    "email": OWNER,
    "email_verified": True,
    "is_logged_in": True,
    "exp": 101,
}
AUTH = {
    "client_id": "test-client",
    "client_secret": "test-secret",
    "redirect_uri": "http://localhost:8501/oauth2callback",
    "cookie_secret": "test-cookie",
    "server_metadata_url": access.GOOGLE_METADATA,
}


@pytest.mark.parametrize("invalid_claims", [
    {"is_logged_in": False},
    {"email": "guest@example.com"},
    {"email_verified": False},
    {"email_verified": "true"},
    {"iss": "https://invalid.example"},
    {"exp": None},
    {"exp": 100},
    {"exp": float("inf")},
])
def test_owner_requires_verified_unexpired_allowlisted_account(invalid_claims):
    assert not access.matches_owner(CLAIMS | invalid_claims, OWNER, 100)


def test_owner_claims_match_only_configured_email():
    assert access.matches_owner(CLAIMS, OWNER, 100)
    assert not access.matches_owner(CLAIMS, "", 100)


def set_identity(monkeypatch, app, claims, *, configured=True):
    user = Mock()
    user.to_dict.return_value = claims
    user.get.side_effect = claims.get
    monkeypatch.setattr(access.st, "user", user)
    monkeypatch.setattr(access, "time", lambda: 100)
    if configured:
        app.secrets["OWNER_EMAIL"] = OWNER
        app.secrets["auth"] = AUTH


@pytest.mark.parametrize("configured,claims", [
    (False, CLAIMS),
    (True, {}),
    (True, CLAIMS | {"email": "guest@example.com"}),
])
def test_public_research_never_calls_private_views(monkeypatch, configured, claims):
    scopes = [
        (portfolio, "render_portfolio_workspace"),
        (ui_components, "render_app_diagnostics_page"),
        (ui_components, "render_market_cache_panel"),
        (ui_components, "render_developer_status_panel"),
        (ui_components, "render_watchlist_sidebar"),
    ]
    private = Mock(side_effect=AssertionError("private view called"))
    for module, name in scopes:
        monkeypatch.setattr(module, name, private)
    app = AppTest.from_file(ROOT / "stock_app.py", default_timeout=10)
    set_identity(monkeypatch, app, claims, configured=configured)
    app.run()
    assert not app.exception
    assert any(h.value == "Data Confidence" for h in app.subheader)
    for label in ("Portfolio", "Diagnostics"):
        app.radio(key="workspace").set_value(label).run()
        assert not app.exception
        assert any("Only the app owner" in view.value for view in app.info)
    private.assert_not_called()


def test_owner_enters_portfolio_and_guest_cannot_reenter(monkeypatch):
    private = Mock()
    monkeypatch.setattr(portfolio, "render_portfolio_workspace", private)
    app = AppTest.from_file(ROOT / "stock_app.py", default_timeout=10)
    set_identity(monkeypatch, app, CLAIMS)
    app.run()
    app.radio(key="workspace").set_value("Portfolio").run()
    assert not app.exception
    private.assert_called_once()
    set_identity(monkeypatch, app, {})
    app.run()
    assert not app.exception
    assert any("Only the app owner" in view.value for view in app.info)
    private.assert_called_once()


def test_direct_paper_trading_page_stops_before_database(monkeypatch):
    private = Mock(side_effect=AssertionError("paper DB called for guest"))
    monkeypatch.setattr(database, "init_database", private)
    monkeypatch.setattr(database, "get_or_create_paper_account", private)
    app = AppTest.from_file(ROOT / "pages" / "5_Paper_Trading.py")
    set_identity(monkeypatch, app, {})
    app.run()
    assert not app.exception
    assert any("Only the app owner" in view.value for view in app.info)
    private.assert_not_called()


def test_signed_in_denial_shows_only_the_visitors_own_verified_address(monkeypatch):
    app = AppTest.from_string(
        "from ui.owner_access import require_owner\nrequire_owner()"
    )
    mismatched_email = "different@example.com"
    set_identity(monkeypatch, app, CLAIMS | {"email": mismatched_email})
    app.run()
    assert not app.exception
    assert [c.value for c in app.caption] == [
        "Owner check: Signed-in email does not match OWNER_EMAIL.",
        "Google email for this session (match this in OWNER_EMAIL if this is your owner account):",
    ]
    displayed = " ".join(node.value for node in (*app.info, *app.caption))
    assert mismatched_email not in displayed
    assert OWNER not in displayed
    assert [elem.value for elem in app.code] == [mismatched_email]
    for invalid in ({}, CLAIMS | {"email": mismatched_email, "exp": 99},
                    CLAIMS | {"email": mismatched_email, "email_verified": False}):
        set_identity(monkeypatch, app, invalid)
        app.run()
        assert not app.code
    assert not app.exception


@pytest.mark.parametrize("changes,reason", [
    ({"iss": None}, "Google issuer is missing"),
    ({"email_verified": None}, "Google email verification is missing or invalid"),
    ({"exp": None}, "Google session expiry is missing or invalid"),
    ({"exp": 99}, "Google session has expired"),
])
def test_owner_denial_uses_fixed_reason_codes(changes, reason):
    assert access.owner_denial_reason(CLAIMS | changes, OWNER, 100) == reason
