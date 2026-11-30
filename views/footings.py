import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from ui.state import add_property_lines, learn_steps, results, status_badge

st.title("🟫 Foundation design — isolated, combined & strap footings")
b = st.session_state.building
res = results()
fts = res["footings"]

TYPE_COLOR = {"Isolated": "#BCAAA4", "Combined": "#FFCC80", "Strap": "#90CAF9", "Dummy": "#A5D6A7"}


def tcolor(t):
    return next((v for k, v in TYPE_COLOR.items() if t.startswith(k)), "#E0E0E0")


n_types = pd.Series([f["type"].split(" (")[0].split(" —")[0] for f in fts]).value_counts()
cols_m = st.columns(len(n_types) + 1)
for k, (t, n) in enumerate(n_types.items()):
    cols_m[k].metric(f"{t} footings", n)
cols_m[-1].metric("Boundaries", ", ".join(s for s, on in [("Left", b.boundary_left), ("Right", b.boundary_right),
                                                           ("Bottom", b.boundary_bottom), ("Top", b.boundary_top)] if on)
                  or "None")
if not any([b.boundary_left, b.boundary_right, b.boundary_bottom, b.boundary_top]):
    st.info("No plot boundary is set, so boundary columns get normal isolated footings. "
            "Set boundaries on **Project setup → Plot boundaries** to get eccentric (strap) or combined footings.")
for n in res["foundation_notes"]:
    st.warning(n)

# ---------- foundation plan ----------
fig = go.Figure()
for f in fts:
    if not f["polygon"]:
        continue
    xs = [p[0] for p in f["polygon"]] + [f["polygon"][0][0]]
    ys = [p[1] for p in f["polygon"]] + [f["polygon"][0][1]]
    fig.add_trace(go.Scatter(x=xs, y=ys, fill="toself", fillcolor=tcolor(f["type"]), mode="lines",
                             line=dict(color="#5D4037", width=2), name=f["type"].split(" (")[0].split(" —")[0],
                             legendgroup=f["type"].split(" ")[0], hovertext=f"{f['id']}: {f['size']}",
                             hoverinfo="text", opacity=0.85))
    cx = sum(p[0] for p in f["polygon"]) / len(f["polygon"])
    cy = sum(p[1] for p in f["polygon"]) / len(f["polygon"])
    fig.add_annotation(x=cx, y=cy, text=f"<b>{f['id']}</b>", showarrow=False, font=dict(size=10), yshift=-14)
    for s_ in f.get("straps") or []:
        fig.add_trace(go.Scatter(x=[s_["from"][0], s_["to"][0]], y=[s_["from"][1], s_["to"][1]], mode="lines",
                                 line=dict(color="#1565C0", width=max(s_["b"] / 30, 6)), name="Strap beam",
                                 legendgroup="strap", hovertext=f"Strap {s_['b']:.0f}×{s_['D']} {s_['bars']}",
                                 hoverinfo="text", opacity=0.8))
    t = f.get("transfer")
    if t:
        fig.add_trace(go.Scatter(x=[t["from"][0], t["to"][0]], y=[t["from"][1], t["to"][1]], mode="lines",
                                 line=dict(color="#2E7D32", width=max(t["b"] / 30, 6)), name="Transfer beam (plinth)",
                                 legendgroup="transfer", hovertext=f"Transfer beam {t['b']:.0f}×{t['D']} top {t['top']}",
                                 hoverinfo="text", opacity=0.75))
        fig.add_trace(go.Scatter(x=[t["dummy"][0]], y=[t["dummy"][1]], mode="markers", name="Dummy column",
                                 marker=dict(symbol="square-open", size=16, color="#1B5E20", line=dict(width=3)),
                                 hovertext=f"Dummy column, a = {t['a']:.2f} m", hoverinfo="text"))
for c in res["col_loads"]:
    cbm, cDm = b.col_size(c["type"])
    fig.add_shape(type="rect", x0=c["x"] - cDm / 2000, x1=c["x"] + cDm / 2000,
                  y0=c["y"] - cbm / 2000, y1=c["y"] + cbm / 2000, fillcolor="#C62828", line=dict(width=0))
add_property_lines(fig, b)
# remove duplicate legend entries
seen = set()
for tr in fig.data:
    if tr.name in seen:
        tr.showlegend = False
    seen.add(tr.name)
fig.update_layout(title="Foundation plan", height=560, plot_bgcolor="white",
                  xaxis=dict(scaleanchor="y", title="X (m)"), yaxis=dict(title="Y (m)"),
                  margin=dict(l=20, r=20, t=50, b=20), legend=dict(orientation="h", y=-0.12))
st.plotly_chart(fig, width="stretch")

# ---------- schedule ----------
st.subheader("Foundation schedule")
df = pd.DataFrame([{"Mark": f["id"], "Type": f["type"], "Columns": ", ".join(f["columns"]), "Size": f["size"],
                    "Steel": f["bars"], "qu (kN/m²)": round(f["qu"], 1), "Status": status_badge(f["status"])}
                   for f in fts])
st.dataframe(df, hide_index=True, width="stretch")
straps = [dict(s_, footing=f["id"]) for f in fts for s_ in (f.get("straps") or [])]
if straps:
    st.subheader("Strap beams")
    st.dataframe(pd.DataFrame([{"Footing": s_["footing"], "From → to": f"{s_['footing'][3:]} → {s_['to_col']}",
                                "Size (mm)": f"{s_['b']:.0f} × {s_['D']}", "Main bars": s_["bars"],
                                "Stirrups": s_["stirrups"], "Mu (kN·m)": round(s_["Mu"], 1),
                                "Vu (kN)": round(s_["Vu"], 1), "Lift on interior column (kN)": round(s_["S"], 1)}
                               for s_ in straps]), hide_index=True, width="stretch")
tbs = [dict(f["transfer"], footing=f["id"]) for f in fts if f.get("transfer")]
if tbs:
    st.subheader("Dummy columns and transfer beams")
    st.dataframe(pd.DataFrame([{"Mark": t["footing"], "Boundary column → back column": f"{t['footing'][3:]} → {t['to_col']}",
                                "Offset a (m)": t["a"], "Dummy column load Rd (kN)": round(t["Rd"], 1),
                                "Beam (mm)": f"{t['b']:.0f} × {t['D']}", "Top bars": t["top"], "Bottom bars": t["bottom"],
                                "Stirrups": t["stirrups"], "Mu (kN·m)": round(t["Mu"], 1),
                                "Relief on back column (kN)": round(t["R2u"], 1),
                                "Dummy column": f"{t['dummy_bars']}, {t['dummy_ties']}"} for t in tbs]),
                 hide_index=True, width="stretch")
    if b.seismic_zone != "II":
        st.error(f"Seismic zone {b.seismic_zone}: boundary columns on transfer beams are a vertical irregularity "
                 "(IS 1893 Part 1). Prefer strap or combined footings, or verify with a seismic analysis.")
st.download_button("⬇️ Foundation schedule (CSV)", df.to_csv(index=False), "foundation_schedule.csv", "text/csv")

# ---------- details ----------
st.subheader("Details")
sel = st.selectbox("Footing", [f["id"] for f in fts],
                   index=next((k for k, f in enumerate(fts) if f["type"] != "Isolated"), 0))
f = next(x for x in fts if x["id"] == sel)
c1, c2 = st.columns([3, 2])
with c1:
    d = f.get("diagram")
    if d is not None:
        g = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.1,
                          subplot_titles=("Shear force (kN)", "Bending moment (kN·m, sagging +)"))
        g.add_trace(go.Scatter(x=d["s"], y=d["V"], fill="tozeroy", line=dict(color="#6A1B9A"), name="V"), 1, 1)
        g.add_trace(go.Scatter(x=d["s"], y=d["M"], fill="tozeroy", line=dict(color="#E53935"), name="M"), 2, 1)
        for sc in d["cols"]:
            for r in (1, 2):
                g.add_vline(x=sc, line=dict(color="#C62828", dash="dot"), row=r, col=1)
        g.update_yaxes(autorange="reversed", row=2, col=1)
        g.update_xaxes(title_text="Distance along footing / strap (m)", row=2, col=1)
        g.update_layout(title=d["title"], height=480, showlegend=False, margin=dict(l=10, r=10, t=60, b=10))
        st.plotly_chart(g, width="stretch")
        st.caption("Red dotted lines = column centres (for a transfer beam: boundary column, dummy column, back column). Moment drawn on the tension side: "
                   "hogging (top steel) above the axis.")
    else:
        st.info("Isolated footing — uniform pressure, cantilever bending at the column face. See the steps.")
with c2:
    st.metric("Type", f["type"])
    st.metric("Size", f["size"])
    st.metric("Net factored pressure qu", f"{f['qu']:.1f} kN/m²")
    st.metric("Status", status_badge(f["status"]))
learn_steps(f["steps"])

with st.expander("When is each footing type used?"):
    st.markdown("""
- **Isolated (concentric)** — normal case: footing centred under the column, uniform soil pressure.
- **Eccentric footing** — a column on the property line cannot have its footing centred. A plain eccentric pad
  gives very high pressure on one edge and uplift on the other (the app shows this check), so it is **balanced**:
  - **Strap footing** — a stiff strap beam joins the eccentric footing to the next interior column and acts as a
    lever; the soil pressure becomes uniform again. R1 = P1·l / (l − e). Used when the next column is ≥ 3 m away.
  - **Combined footing** — one footing for the boundary column and the next column, shaped so that its centroid
    falls on the resultant of the two loads. **Rectangular** if it can be; **trapezoidal** (wider at the heavier
    column) when the property line stops the footing from extending far enough.
- **Combined (interior)** — two isolated footings that would overlap or nearly touch are merged.
- **Dummy column** — the boundary column stops at plinth on the tip of a deep transfer beam. A dummy column set back
  by *a* carries the load to a normal concentric footing; the beam continues to the next column, which holds it down.
  R_d = (P1·l + w·l²/2)/(l − a); hogging Mu ≈ Pu1·a at the dummy column (top steel). Good where you cannot dig near
  the neighbour's wall; avoid in seismic zones III–V (column does not reach its own foundation).
- **Raft** — suggested when footings cover more than half the plinth area.
""")
