"""Local-only demo or an invite list checked after Streamlit's OIDC login."""

import os
import time
from collections.abc import Mapping

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError


def reviewer_alias(claims: Mapping, pilot: Mapping, now: float) -> str | None:
    """Pair an OIDC subject with its issuer. Never trust a display name as identity."""
    sub = claims.get("sub")
    expires = claims.get("exp")
    issuer = claims.get("iss")
    if (
        not sub
        or not isinstance(sub, str)
        or not issuer
        or issuer != pilot.get("issuer")
        or not isinstance(expires, (int, float))
        or not expires > now
    ):
        return None
    reviewers = pilot.get("reviewers", {})
    alias = reviewers.get(sub)
    if not isinstance(alias, str) or not alias.strip() or len(alias) > 60:
        return None
    return alias.strip()


def require_access() -> str | None:
    mode = os.getenv("WORKBENCH_ACCESS") or "local"
    if mode == "local" and st.get_option("server.address") in {"127.0.0.1", "::1", "localhost"}:
        return None
    if mode != "oidc":
        st.error("Use localhost for local mode. Set up OpenID Connect before sharing the app.")
        st.stop()
    try:
        auth = st.secrets.get("auth", {})
        pilot = st.secrets.get("pilot", {})
    except StreamlitSecretNotFoundError:
        auth = pilot = {}
    required = ("redirect_uri", "cookie_secret", "client_id", "client_secret", "server_metadata_url")
    if (
        not all(auth.get(k) for k in required)
        or not pilot.get("issuer")
        or not pilot.get("reviewers")
    ):
        st.error("Private pilot setup is incomplete. Check the server sign-in settings.")
        st.stop()
    if not st.user.get("is_logged_in"):
        st.title("Invoice workbench")
        st.caption("Private pilot · Sample invoices only")
        if st.button("Sign in", type="primary"):
            st.login()
        st.stop()
    alias = reviewer_alias(st.user, pilot, time.time())
    if not alias:
        st.warning("Your session has expired or this account isn’t on the reviewer list.")
        st.button("Sign out", on_click=st.logout)
        st.stop()
    return alias
