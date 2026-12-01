"""ResiBuild — residential building design, estimate and site management (G to G+2).

Run:  streamlit run app.py
"""
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).parent))

from ui.auth import logout_button, require_login  # noqa: E402
from ui.state import export_project, import_project, init_state  # noqa: E402

st.set_page_config(page_title="ResiBuild – Residential Construction", page_icon="🏗️", layout="wide")
user = require_login()
init_state()

pages = {
    "Design": [
        st.Page("views/home.py", title="Project setup", icon="🏠", default=True),
        st.Page("views/plancheck.py", title="Plan check (upload drawing)", icon="🔎"),
        st.Page("views/layout.py", title="Layout options (re-plan)", icon="🧩"),
        st.Page("views/vastu.py", title="Vastu planning", icon="🪔"),
        st.Page("views/loads.py", title="Loads", icon="⚖️"),
        st.Page("views/analysis.py", title="Analysis", icon="📈"),
        st.Page("views/slabs.py", title="Slab design", icon="🟦"),
        st.Page("views/stair.py", title="Staircase design", icon="🪜"),
        st.Page("views/heavyload.py", title="Pool / tank on slab", icon="🏊"),
        st.Page("views/beams.py", title="Beam design", icon="📏"),
        st.Page("views/columns.py", title="Column design", icon="🏛️"),
        st.Page("views/footings.py", title="Footing design", icon="🟫"),
        st.Page("views/detailing.py", title="Detailing & BBS", icon="🧾"),
        st.Page("views/seismic.py", title="Frame & earthquake", icon="🌍"),
        st.Page("views/vibration.py", title="Roadside vibration", icon="🚚"),
    ],
    "Estimate & plan": [
        st.Page("views/estimate.py", title="Quantities & BOQ", icon="💰"),
        st.Page("views/schedule.py", title="Construction schedule", icon="📅"),
        st.Page("views/optimise.py", title="Optimise frame", icon="🧬"),
    ],
    "Site": [
        st.Page("views/existing.py", title="Existing building + new floor", icon="🏚️"),
        st.Page("views/site.py", title="Site management", icon="📝"),
        st.Page("views/billing.py", title="Quotation & invoice", icon="🧾"),
        st.Page("views/report.py", title="Design report", icon="📄"),
        st.Page("views/about.py", title="Method & limits", icon="🎓"),
    ],
}
nav = st.navigation(pages)

with st.sidebar:
    st.markdown("### 🏗️ ResiBuild")
    st.caption(f"👤 {user}")
    logout_button()
    st.caption(st.session_state.building.name)
    st.toggle("🎓 Learn mode (show calculation steps)", key="learn")
    st.divider()
    st.download_button("💾 Save project (.json)", export_project(),
                       file_name=f"{st.session_state.building.name.replace(' ', '_')}.json",
                       mime="application/json", width="stretch")
    up = st.file_uploader("📂 Open project", type="json", label_visibility="collapsed")
    if up is not None and st.session_state.get("_loaded") != up.file_id:
        import_project(up.getvalue().decode("utf-8"))
        st.session_state["_loaded"] = up.file_id
        st.rerun()
    st.caption("Gravity design to IS 456 / IS 875. Check by a qualified engineer before construction.")

nav.run()
