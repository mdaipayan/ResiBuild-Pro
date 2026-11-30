"""Default engineer name tag used on client sheets, quotations / invoices and design reports.

Change it without editing code: add to .streamlit/secrets.toml (or Community Cloud → Settings → Secrets)

    [engineer]
    name = "Daipayan Mandal"
    qualification = "M.Tech (Structures)"
    designation = "Civil & Structural Engineer"
    address = "Ramtek, Dist. Nagpur, Maharashtra"
    phone = "+91 ..."
    email = "..."
    payment = "UPI: ..."
"""
from __future__ import annotations

DEFAULT = {
    "name": "Daipayan Mandal",
    "qualification": "M.Tech (Structures)",
    "designation": "Civil & Structural Engineer",
    "address": "Ramtek, Dist. Nagpur, Maharashtra",
    "phone": "",
    "email": "",
    "payment": "",
}


def profile() -> dict:
    p = dict(DEFAULT)
    try:
        import streamlit as st
        sec = st.secrets.get("engineer", {})
        p.update({k: str(v) for k, v in dict(sec).items() if str(v).strip()})
    except Exception:
        pass
    return p


def title_line(p: dict | None = None) -> str:
    """'M.Tech (Structures) – Civil & Structural Engineer'"""
    p = p or profile()
    return " – ".join(x for x in (p.get("qualification"), p.get("designation")) if x)


def name_tag(p: dict | None = None) -> str:
    """'Daipayan Mandal, M.Tech (Structures), Civil & Structural Engineer' (for the client sheet)."""
    p = p or profile()
    return ", ".join(x for x in (p.get("name"), p.get("qualification"), p.get("designation")) if x)
