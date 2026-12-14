"""Demo visitors must not spend provider quota via dashboard refresh."""

import ui.owner_access as access


def _set_mode(monkeypatch, *, configured, owner):
    monkeypatch.setattr(
        access, "configured_owner_email",
        lambda: "owner@example.com" if configured else "",
    )
    monkeypatch.setattr(access, "is_owner", lambda: owner)


def test_demo_visitor_cannot_trigger_provider_refresh(monkeypatch):
    _set_mode(monkeypatch, configured=True, owner=False)
    assert access.access_mode() == "demo"
    assert access.can_trigger_provider_refresh() is False


def test_owner_can_trigger_provider_refresh(monkeypatch):
    _set_mode(monkeypatch, configured=True, owner=True)
    assert access.access_mode() == "owner"
    assert access.can_trigger_provider_refresh() is True


def test_unconfigured_local_run_keeps_full_access(monkeypatch):
    _set_mode(monkeypatch, configured=False, owner=False)
    assert access.access_mode() == "unconfigured"
    assert access.can_trigger_provider_refresh() is True
