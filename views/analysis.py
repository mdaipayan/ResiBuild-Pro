import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from ui.state import plan_figure, results

st.title("📈 Analysis — continuous beams (Direct Stiffness Method)")
b = st.session_state.building
res = results()
lines = [bm["line"] for bm in res["beams"]]

c1, c2 = st.columns([1, 3])
with c1:
    level = st.selectbox("Level", list(dict.fromkeys(l.level for l in lines)))
    names = [l.name for l in lines if l.level == level]
    name = st.selectbox("Beam line", names)
    show_pat = st.checkbox("Show every load pattern", value=False)
bl = next(l for l in lines if l.name == name)

fig = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.07,
                    subplot_titles=("Factored loads (kN/m)", "Bending moment envelope (kN·m, sagging +)",
                                    "Shear force envelope (kN)"))
x0 = 0
for k, (L, d, l) in enumerate(zip(bl.spans, bl.wd, bl.wl)):
    fig.add_trace(go.Bar(x=[x0 + L / 2], y=[1.5 * d], width=[L * 0.98], name="1.5 DL", marker_color="#90A4AE",
                         showlegend=k == 0), 1, 1)
    fig.add_trace(go.Bar(x=[x0 + L / 2], y=[1.5 * l], width=[L * 0.98], name="1.5 LL", marker_color="#FFB74D",
                         showlegend=k == 0), 1, 1)
    x0 += L
fig.update_layout(barmode="stack")
if show_pat:
    for pname, pr in bl.pattern_results.items():
        fig.add_trace(go.Scatter(x=bl.x, y=pr["M"], mode="lines", line=dict(width=1, dash="dot"),
                                 name=pname, opacity=0.6), 2, 1)
fig.add_trace(go.Scatter(x=bl.x, y=bl.M_pos, fill="tozeroy", name="Max sagging", line=dict(color="#1E88E5")), 2, 1)
fig.add_trace(go.Scatter(x=bl.x, y=bl.M_neg, fill="tozeroy", name="Max hogging", line=dict(color="#E53935")), 2, 1)
pr_all = bl.pattern_results["All spans"]
fig.add_trace(go.Scatter(x=bl.x, y=bl.V_env, name="|V| max", line=dict(color="#6A1B9A")), 3, 1)
fig.add_trace(go.Scatter(x=bl.x, y=pr_all["V"], name="V (all spans loaded)", line=dict(color="#43A047", dash="dash")), 3, 1)
supports = np.concatenate([[0], np.cumsum(bl.spans)])
for r in (2, 3):
    fig.add_trace(go.Scatter(x=supports, y=np.zeros_like(supports), mode="markers",
                             marker=dict(symbol="triangle-up", size=14, color="black"), showlegend=False), r, 1)
fig.update_yaxes(autorange="reversed", row=2, col=1)   # moments drawn on tension side
fig.update_xaxes(title_text="Distance along beam (m)", row=3, col=1)
fig.update_layout(height=760, margin=dict(t=40, l=20, r=20, b=20), legend=dict(orientation="h", y=-0.08))
with c2:
    st.plotly_chart(fig, width="stretch")
st.caption("Moment diagram is drawn on the tension side (sagging below the axis), as is usual in Indian practice.")

with st.expander("Load patterns used (IS 456 Cl. 22.4.1)"):
    st.dataframe(pd.DataFrame({k: ["LL" if p else "–" for p in v["pattern"]] for k, v in bl.pattern_results.items()},
                              index=[f"Span {i+1}" for i in range(len(bl.spans))]).T, width="stretch")
    st.markdown("Dead load is on all spans in every pattern. The envelope is the worst value at each point.")

st.subheader("Support reactions (service, all spans loaded)")
st.dataframe(pd.DataFrame({"R service (kN)": bl.reactions_service.round(1),
                           "R factored (kN)": bl.reactions_factored.round(1)},
                          index=[f"Support {i+1}" for i in range(len(bl.reactions_service))]).T, width="stretch")

st.header("Column axial loads (ground storey)")
cols = res["col_loads"]
fig2 = plan_figure(b, color_cols=[c["Pu"] for c in cols],
                   col_text=[f"{c['column']}: {c['Pu']:.0f}" for c in cols], title="Factored axial load Pu (kN)")
# plan_figure orders columns by x then y, same as column_loads
st.plotly_chart(fig2, width="stretch")
st.dataframe(pd.DataFrame(cols)[["column", "type", "P_beams", "P_self", "P_service", "Pu"]].round(1)
             .rename(columns={"column": "Column", "type": "Type", "P_beams": "From beams (kN)",
                              "P_self": "Self weight (kN)", "P_service": "P service (kN)", "Pu": "Pu (kN)"}),
             hide_index=True, width="stretch")
st.info("Model note: column stiffness is ignored in the beam analysis (beams on knife-edge supports). "
        "Column end moments are estimated separately with the substitute-frame method on the Column page.")
