"""Fail-closed access to this app's single owner's saved data."""
from collections.abc import Mapping
from time import time

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

GOOGLE_METADATA = "https://accounts.google.com/.well-known/openid-configuration"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
EMAIL_MISMATCH = "Signed-in email does not match OWNER_EMAIL"


def configured_owner_email() -> str:
    """Return the allowlisted account only when Google sign-in is configured."""
    try:
        owner = st.secrets.get("OWNER_EMAIL", "")
        auth = st.secrets.get("auth", {})
    except StreamlitSecretNotFoundError:
        return ""
    if not isinstance(auth, Mapping) or not isinstance(owner, str):
        return ""
    required = ("client_id", "client_secret", "redirect_uri", "cookie_secret")
    if auth.get("server_metadata_url") != GOOGLE_METADATA or any(
        not isinstance(auth.get(key), str) or not auth[key].strip() for key in required
    ):
        return ""
    return owner.strip().casefold()


def owner_denial_reason(claims: Mapping, owner_email: str, now: float) -> str | None:
    """Return only a fixed, non-sensitive reason for a denied owner check."""
    if not owner_email:
        return "Owner sign-in is not configured"
    if claims.get("is_logged_in") is not True:
        return "No active Google sign-in"
    issuer = claims.get("iss")
    if not issuer:
        return "Google issuer is missing"
    if issuer not in GOOGLE_ISSUERS:
        return "Google issuer did not match"
    if claims.get("email_verified") is not True:
        return "Google email verification is missing or invalid"
    expires = claims.get("exp")
    if type(expires) not in (int, float) or not -float("inf") < expires < float("inf"):
        return "Google session expiry is missing or invalid"
    if expires <= now:
        return "Google session has expired"
    email = claims.get("email")
    if not isinstance(email, str) or email.casefold() != owner_email:
        return EMAIL_MISMATCH
    return None


def matches_owner(claims: Mapping, owner_email: str, now: float) -> bool:
    """Only trust a current verified Google identity supplied by Streamlit."""
    return owner_denial_reason(claims, owner_email, now) is None


def is_owner() -> bool:
    owner = configured_owner_email()
    return bool(owner) and matches_owner(st.user.to_dict(), owner, time())


def access_mode() -> str:
    """Return "owner", "demo", or "unconfigured".

    Demo restrictions apply only when owner sign-in is configured and the
    visitor is not the owner. An unconfigured local/dev run keeps full
    access so the owner is never locked out of their own machine.
    """
    if not configured_owner_email():
        return "unconfigured"
    return "owner" if is_owner() else "demo"


def can_trigger_provider_refresh() -> bool:
    """Demo visitors must not spend provider quota or write shared cache."""
    return access_mode() != "demo"


def render_owner_access() -> None:
    """Offer sign-in or sign-out without revealing the allowlisted account."""
    if not configured_owner_email():
        st.sidebar.caption("Private workspaces are locked until owner sign-in is configured.")
    elif st.user.get("is_logged_in"):
        st.sidebar.button("Sign out", on_click=st.logout)
    else:
        st.sidebar.button("Owner sign-in", on_click=st.login)


def require_owner() -> None:
    """Stop on the server before any private workspace data is loaded."""
    owner = configured_owner_email()
    claims = st.user.to_dict() if owner else {}
    reason = owner_denial_reason(claims, owner, time())
    if reason is not None:
        st.info("This workspace is private. Only the app owner has access.")
        if claims.get("is_logged_in") is True:
            st.caption(f"Owner check: {reason}.")
        if reason == EMAIL_MISMATCH:
            signed_in_email = claims.get("email")
            if isinstance(signed_in_email, str) and signed_in_email:
                st.caption("Google email for this session (match this in OWNER_EMAIL if this is your owner account):")
                st.code(signed_in_email, language=None)
        st.stop()
