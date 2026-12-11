"""Fail-closed access to this app's single owner's saved data."""
from collections.abc import Mapping
from time import time

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

GOOGLE_METADATA = "https://accounts.google.com/.well-known/openid-configuration"
GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")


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


def matches_owner(claims: Mapping, owner_email: str, now: float) -> bool:
    """Only trust a current verified Google identity supplied by Streamlit."""
    email = claims.get("email")
    expires = claims.get("exp")
    return (
        bool(owner_email)
        and claims.get("is_logged_in") is True
        and claims.get("iss") in GOOGLE_ISSUERS
        and claims.get("email_verified") is True
        and isinstance(email, str)
        and email.casefold() == owner_email
        and type(expires) in (int, float)
        and now < expires < float("inf")
    )


def is_owner() -> bool:
    owner = configured_owner_email()
    return bool(owner) and matches_owner(st.user.to_dict(), owner, time())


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
    if not is_owner():
        st.info("This workspace is private. Only the app owner has access.")
        st.stop()
