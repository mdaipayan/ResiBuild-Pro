"""Simple login gate for a public Streamlit deployment.

Users and passwords are read from Streamlit secrets (never from the code):

    # .streamlit/secrets.toml  (local)  or  App settings → Secrets  (Community Cloud)
    [passwords]
    daipayan = "a-long-password"
    yogesh   = "another-password"

Each person gets an own login, so one person can be removed without changing the others.
If no [passwords] section exists, the app stays locked (fails closed) and says how to set one.
"""
from __future__ import annotations

import hmac

import streamlit as st


def _users() -> dict:
    try:
        return {str(k): str(v) for k, v in st.secrets["passwords"].items()}
    except (KeyError, FileNotFoundError, AttributeError):
        return {}
    except Exception:          # malformed secrets file
        return {}


def _check():
    users = _users()
    u = st.session_state.get("_login_user", "").strip()
    p = st.session_state.get("_login_pass", "")
    ok = u in users and hmac.compare_digest(p.encode(), users[u].encode())
    st.session_state["_auth_user"] = u if ok else None
    st.session_state["_auth_failed"] = not ok
    st.session_state.pop("_login_pass", None)       # do not keep the password in memory


def require_login() -> str:
    """Stop the page unless the user is logged in. Returns the user name."""
    user = st.session_state.get("_auth_user")
    if user:
        return user
    users = _users()
    _, mid, _ = st.columns([1, 1.1, 1])
    with mid:
        st.markdown("<div style='height:8vh'></div>", unsafe_allow_html=True)
        st.markdown("## 🏗️ ResiBuild")
        st.caption("Residential RCC building design · estimate · site")
        if not users:
            st.error("No login is set up, so the app is locked.\n\n"
                     "Add a `[passwords]` section to `.streamlit/secrets.toml` (local) or to "
                     "**App settings → Secrets** (Streamlit Community Cloud). See README.md.")
            st.stop()
        with st.form("login"):
            st.text_input("User name", key="_login_user")
            st.text_input("Password", type="password", key="_login_pass")
            st.form_submit_button("Log in", type="primary", on_click=_check, width="stretch")
        if st.session_state.get("_auth_failed"):
            st.error("User name or password is wrong.")
        st.caption("Access is limited to invited users. Ask the developer for a login.")
    st.stop()


def logout_button():
    if st.sidebar.button("🚪 Log out", width="stretch"):
        for k in ("_auth_user", "_auth_failed", "_login_user"):
            st.session_state.pop(k, None)
        st.rerun()
