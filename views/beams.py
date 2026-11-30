import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ui.state import learn_steps, results, status_badge

st.title("📏 Beam design (IS 456 Cl. 26, 38, 40 · IS 13920)")
b = st.session_state.building
res = results()
if res.get("basis") == "frame":
    st.caption("Design forces: envelope of all IS 1893 combinations from the 3D frame (Frame & earthquake page).")
else:
    st.caption("Design forces: continuous beams on knife-edge supports, gravity only.")

rows = []
for bm in res["beams"]:
    for sp in bm["spans"]:
        rows.append({"Beam": bm["line"].name, "Size (mm)": f"{bm['line'].bw:.0f}×{bm['line'].D:.0f}",
                     "Span": sp["span"], "L (m)": sp["L"],
                     "Mu+ (kN·m)": round(sp["bottom"]["Mu"], 1),
                     "Mu− L / R (kN·m)": f"{sp['top_left']['Mu']:.1f} / {sp['top_right']['Mu']:.1f}",
                     "Bottom": sp["bottom"]["bars"], "Top left": sp["top_left"]["bars"],
                     "Top right": sp["top_right"]["bars"], "Stirrups": sp["shear"]["stirrups"],
                     "Status": status_badge(sp["status"])})
df = pd.DataFrame(rows)
level = st.radio("Level", df["Beam"].str.split("– ").str[1].unique(), horizontal=True)
st.dataframe(df[df["Beam"].str.endswith(level)], hide_index=True, width="stretch")
st.download_button("⬇️ Beam schedule (CSV)", df.to_csv(index=False), "beam_schedule.csv", "text/csv")

st.subheader("Reinforcement sketch")
names = [bm["line"].name for bm in res["beams"] if bm["line"].level == level]
name = st.selectbox("Beam line", names)
bm = next(x for x in res["beams"] if x["line"].name == name)
bl = bm["line"]

fig = go.Figure()
D = bl.D / 1000
x0 = 0
cw = b.col_D / 1000 if bl.direction == "X" else b.col_b / 1000
for L, sp in zip(bl.spans, bm["spans"]):
    fig.add_shape(type="rect", x0=x0, x1=x0 + L, y0=0, y1=D, line=dict(color="#607D8B"), fillcolor="#ECEFF1")
    # bottom bars
    fig.add_trace(go.Scatter(x=[x0 + 0.05, x0 + L - 0.05], y=[0.05, 0.05], mode="lines",
                             line=dict(color="#1E88E5", width=4), showlegend=False))
    fig.add_annotation(x=x0 + L / 2, y=-0.08, text=f"Bottom {sp['bottom']['bars']}", showarrow=False,
                       font=dict(color="#1E88E5"))
    # top bars at supports, L/3 each side
    for side, key, xs in (("L", "top_left", (x0, x0 + L / 3)), ("R", "top_right", (x0 + 2 * L / 3, x0 + L))):
        fig.add_trace(go.Scatter(x=list(xs), y=[D - 0.05, D - 0.05], mode="lines",
                                 line=dict(color="#E53935", width=4), showlegend=False))
        fig.add_annotation(x=sum(xs) / 2, y=D + 0.08, text=f"Top {sp[key]['bars']}", showarrow=False,
                           font=dict(color="#E53935"))
    fig.add_annotation(x=x0 + L / 2, y=D / 2, text=f"{sp['shear']['stirrups']}<br>{status_badge(sp['status'])}",
                       showarrow=False, font=dict(size=11, color="#455A64"))
    x0 += L
x = 0
for L in [0] + bl.spans:
    x += L
    fig.add_shape(type="rect", x0=x - cw / 2, x1=x + cw / 2, y0=-0.4, y1=D + 0.3, fillcolor="#EF9A9A",
                  line=dict(color="#C62828"))
fig.update_layout(height=320, plot_bgcolor="white", margin=dict(l=10, r=10, t=30, b=10),
                  xaxis=dict(title="m", showgrid=False), yaxis=dict(visible=False, range=[-0.5, D + 0.4]))
st.plotly_chart(fig, width="stretch")
st.caption("Top bars shown over L/3 from each support face; extend as per IS 456 Cl. 26.2.3 "
           "(curtailment) and keep 2 hanger bars through the span.")

for sp in bm["spans"]:
    learn_steps(sp["steps"], f"Span {sp['span']} — step-by-step calculation")
