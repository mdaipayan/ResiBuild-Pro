import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core.design import _bar_layout
from ui.state import learn_steps, results, status_badge

st.title("🏛️ Column design (IS 456 Cl. 25, 26.5.3, 39 · IS 13920)")
b = st.session_state.building
res = results()
cols = res["columns"]

df = pd.DataFrame([{"Column": c["column"], "Type": c["type"], "Size (mm)": f"{c['size'][0]:.0f} × {c['size'][1]:.0f}",
                    "Pu (kN)": round(c["Pu"], 1),
                    "Mux (kN·m)": round(c["Mux"], 1), "Muy (kN·m)": round(c["Muy"], 1),
                    "Main bars": c["bars"], "Steel %": round(c["p"], 2), "Ties": c["ties"],
                    "Interaction": round(c["util"], 2), "Status": status_badge(c["status"])} for c in cols])
st.dataframe(df, hide_index=True, width="stretch")
if res.get("basis") == "frame":
    seg = [{"Column": c["column"], **{x["storey"]: round(x["DCR"], 2) for x in c.get("segments", [])}}
           for c in res["columns"] if c.get("segments")]
    if seg:
        st.caption("Interaction ratio of the chosen bars in every storey (worst of all IS 1893 combinations):")
        st.dataframe(pd.DataFrame(seg), hide_index=True, width="stretch")

# Group identical designs → column schedule
st.subheader("Column schedule (grouped)")
groups = df.groupby(["Size (mm)", "Main bars", "Ties"])["Column"].apply(lambda s: ", ".join(s)).reset_index()
groups.insert(0, "Mark", [f"C{i+1}" for i in range(len(groups))])
st.dataframe(groups, hide_index=True, width="stretch")
st.download_button("⬇️ Column schedule (CSV)", groups.to_csv(index=False), "column_schedule.csv", "text/csv")

sel = st.selectbox("Column details", [c["column"] for c in cols])
c = next(x for x in cols if x["column"] == sel)
cc1, cc2 = st.columns([1, 2])
with cc1:
    if c["status"] != "REVISE":
        bc, Dc = c["size"]
        pos = _bar_layout(bc, Dc, b.clear_cover_col + 8 + c["phi"] / 2, c["n_bars"])
        fig = go.Figure()
        fig.add_shape(type="rect", x0=-Dc / 2, x1=Dc / 2, y0=-bc / 2, y1=bc / 2, fillcolor="#CFD8DC",
                      line=dict(color="#37474F", width=2))
        t = b.clear_cover_col + c["tie_phi"] / 2
        fig.add_shape(type="rect", x0=-Dc / 2 + t, x1=Dc / 2 - t, y0=-bc / 2 + t, y1=bc / 2 - t,
                      line=dict(color="#2E7D32", width=3))
        # D is along X in plan, so plot bar y-coordinate (along D) on the horizontal axis
        fig.add_trace(go.Scatter(x=pos[:, 1], y=pos[:, 0], mode="markers",
                                 marker=dict(size=c["phi"] * 1.1, color="#C62828", line=dict(color="black", width=1)),
                                 showlegend=False))
        fig.update_layout(title=f"{sel}: {c['bars']} + {c['ties']}", height=330, plot_bgcolor="white",
                          xaxis=dict(scaleanchor="y", title="D (mm, along X)"), yaxis=dict(title="b (mm)"),
                          margin=dict(l=10, r=10, t=50, b=10))
        st.plotly_chart(fig, width="stretch")
with cc2:
    st.metric("Biaxial interaction value", f"{c['util']:.2f}", help="Must be ≤ 1.0 (IS 456 Cl. 39.6)")
    learn_steps(c["steps"])
if res.get("basis") == "frame":
    st.info("Designed from the 3D frame: every storey and all IS 1893 combinations are checked; one bar group runs the "
            "full height. Ties show the confined end-zone spacing (length lo) and the middle spacing when IS 13920 applies.")
else:
    st.info("Gravity-only design basis: ground-storey load, one design for the full height. "
            "Switch to 'Frame + earthquake' on the Frame & earthquake page.")
