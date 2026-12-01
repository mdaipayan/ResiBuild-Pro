from dataclasses import replace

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

# ---------------- balconies / chajjas → torsion on edge beams ----------------
nx_, ny_ = len(b.x_spans), len(b.y_spans)
EDGES = {"bottom": f"Grid A (bottom, X-dir)", "top": f"Grid {chr(65 + ny_)} (top, X-dir)",
         "left": "Grid 1 (left, Y-dir)", "right": f"Grid {nx_ + 1} (right, Y-dir)"}
LEVELS = {k: (f"Floor {k}" if k < b.n_storeys else "Roof") for k in range(1, b.n_storeys + 1)}
n_cant = len(b.cantilevers or [])
with st.expander(f"🏗️ Balconies & chajjas (cantilever slabs) — torsion on edge beams ({n_cant})",
                 expanded=bool(n_cant)):
    st.caption("A slab that projects out from an edge beam twists that beam (equilibrium torsion). "
               "The app adds the slab load to the beam, designs the beam for torsion (IS 456 Cl. 41) and "
               "designs the cantilever slab itself (SP 34 Fig. 9.7). Edge load = railing or parapet at the tip.")
    rows_c = [{"Name": c.get("name", ""), "Level": LEVELS.get(int(c.get("level", 1)), "Floor 1"),
               "Edge": EDGES[c.get("edge", "bottom")], "From span": int(c.get("from", 1)),
               "To span": int(c.get("to", 1)), "Projection a (m)": float(c.get("a", 1.0)),
               "Root thickness (mm)": float(c.get("t", 125)), "Live load (kN/m²)": float(c.get("ll", 3.0)),
               "Edge load (kN/m)": float(c.get("edge_load", 0.0))} for c in (b.cantilevers or [])]
    cols_cfg = {
        "Level": st.column_config.SelectboxColumn(options=list(LEVELS.values()), required=True),
        "Edge": st.column_config.SelectboxColumn(options=list(EDGES.values()), required=True),
        "From span": st.column_config.NumberColumn(min_value=1, max_value=max(nx_, ny_), step=1),
        "To span": st.column_config.NumberColumn(min_value=1, max_value=max(nx_, ny_), step=1),
        "Projection a (m)": st.column_config.NumberColumn(min_value=0.3, max_value=2.5, step=0.05),
        "Root thickness (mm)": st.column_config.NumberColumn(min_value=100, max_value=250, step=5),
        "Live load (kN/m²)": st.column_config.NumberColumn(min_value=0.75, max_value=5.0, step=0.25,
                                                           help="IS 875-2: balconies 3.0; chajja (no access) 0.75"),
        "Edge load (kN/m)": st.column_config.NumberColumn(min_value=0.0, max_value=10.0, step=0.25,
                                                          help="MS railing ≈ 0.5; 1 m brick parapet 115 mm ≈ 2.7"),
    }
    blank = pd.DataFrame(rows_c, columns=["Name", "Level", "Edge", "From span", "To span", "Projection a (m)",
                                          "Root thickness (mm)", "Live load (kN/m²)", "Edge load (kN/m)"])
    ed = st.data_editor(blank, num_rows="dynamic", hide_index=True, width="stretch", column_config=cols_cfg,
                        key="cant_editor")
    eb = b.beam_groups.get("edge") or (b.beam_b, b.beam_D)
    g1, g2, g3 = st.columns([1, 1, 2])
    ebw = g1.number_input("Edge beam width (mm)", 200, 500, int(eb[0]), 5)
    ebd = g2.number_input("Edge beam depth (mm)", 300, 900, int(eb[1]), 25)
    if g3.button("✅ Apply balconies and edge beam size", type="primary"):
        inv_e = {v: k for k, v in EDGES.items()}
        inv_l = {v: k for k, v in LEVELS.items()}
        recs = []
        for _, r_ in ed.dropna(subset=["Edge", "Projection a (m)"]).iterrows():
            f_, t_ = int(r_["From span"] or 1), int(r_["To span"] or r_["From span"] or 1)
            recs.append({"name": str(r_["Name"] or f"Balcony {len(recs) + 1}"), "level": inv_l.get(r_["Level"], 1),
                         "edge": inv_e[r_["Edge"]], "from": min(f_, t_), "to": max(f_, t_),
                         "a": float(r_["Projection a (m)"]), "t": float(r_["Root thickness (mm)"] or 125),
                         "ll": float(r_["Live load (kN/m²)"] or 3.0), "edge_load": float(r_["Edge load (kN/m)"] or 0)})
        groups = dict(b.beam_groups)
        if (ebw, ebd) != (b.beam_b, b.beam_D) or "edge" in groups:
            groups["edge"] = (float(ebw), float(ebd))
        st.session_state.building = replace(b, cantilevers=recs, beam_groups=groups)
        st.rerun()
    for cd in res.get("cantilevers", []):
        st.markdown(f"**{cd['name']}** — top {cd['phi']}φ @ {cd['spacing']} c/c, distribution 8φ @ "
                    f"{cd['dist_spacing']} c/c · {status_badge(cd['status'])}")
        learn_steps(cd["steps"], f"Cantilever slab {cd['name']} — calculation")
    for cn in res.get("corners", []):
        st.info(f"Corner balcony found at **{cn['corner']}** ({LEVELS.get(cn['level'], '')}): corner square "
                f"{cn['a'][0]:.2f} × {cn['a'][1]:.2f} m is shared by the two edge beams; corner bars and 3 diagonal "
                "top bars are added to the bar bending schedule (SP 34 Cl. 9.5.3).")

with st.expander(f"↪️ Off-centre loads on beams — pool walls, walls set to one side ({len(b.eccentric_loads or [])})",
                 expanded=bool(b.eccentric_loads)):
    st.caption("A wall or pool wall that does not sit on the beam centre line twists the beam: torque = load × offset. "
               "Tick 'Torque only' when the weight is already counted elsewhere (for example a pool on the "
               "'Pool / tank on slab' page) so it is not added twice.")
    LV0 = {0: "Plinth", **LEVELS}
    gx = [chr(65 + j) for j in range(ny_ + 1)]
    gy = [str(i + 1) for i in range(nx_ + 1)]
    beam_opts = [f"Beam {g} (X-dir)" for g in gx] + [f"Beam {g} (Y-dir)" for g in gy]
    rows_e = [{"Name": e.get("name", ""), "Level": LV0.get(int(e.get("level", 1)), "Floor 1"),
               "Beam": f"Beam {e.get('grid')} ({e.get('dir')}-dir)", "From span": int(e.get("from", 1)),
               "To span": int(e.get("to", 1)), "Dead load (kN/m)": float(e.get("wd", 0)),
               "Live load (kN/m)": float(e.get("wl", 0)), "Offset e (m)": float(e.get("e", 0)),
               "Torque only": bool(e.get("torque_only", False))} for e in (b.eccentric_loads or [])]
    ede = st.data_editor(pd.DataFrame(rows_e, columns=["Name", "Level", "Beam", "From span", "To span",
                                                       "Dead load (kN/m)", "Live load (kN/m)", "Offset e (m)",
                                                       "Torque only"]),
                         num_rows="dynamic", hide_index=True, width="stretch", key="ecc_editor", column_config={
                             "Level": st.column_config.SelectboxColumn(options=list(LV0.values()), required=True),
                             "Beam": st.column_config.SelectboxColumn(options=beam_opts, required=True),
                             "From span": st.column_config.NumberColumn(min_value=1, step=1),
                             "To span": st.column_config.NumberColumn(min_value=1, step=1),
                             "Offset e (m)": st.column_config.NumberColumn(
                                 min_value=0.0, max_value=1.0, step=0.025,
                                 help="Distance from the beam centre line to the centre of the wall"),
                             "Torque only": st.column_config.CheckboxColumn()})
    cmp_ = st.toggle("Also design compatibility torsion from the 3D frame", b.design_compat_torsion,
                     help="IS 456 Cl. 41.1 allows ignoring it (the frame uses only 10 % of the twisting stiffness). "
                          "Turn on for a more conservative design.")
    if st.button("✅ Apply off-centre loads", type="primary"):
        inv0 = {v: k for k, v in LV0.items()}
        recs = []
        for _, r_ in ede.dropna(subset=["Beam", "Offset e (m)"]).iterrows():
            g_, d_ = r_["Beam"].replace("Beam ", "").replace("-dir)", "").split(" (")
            f_, t_ = int(r_["From span"] or 1), int(r_["To span"] or r_["From span"] or 1)
            recs.append({"name": str(r_["Name"] or f"Off-centre load {len(recs) + 1}"),
                         "level": inv0.get(r_["Level"], 1), "dir": d_, "grid": g_, "from": min(f_, t_),
                         "to": max(f_, t_), "wd": float(r_["Dead load (kN/m)"] or 0),
                         "wl": float(r_["Live load (kN/m)"] or 0), "e": float(r_["Offset e (m)"] or 0),
                         "torque_only": bool(r_["Torque only"])})
        st.session_state.building = replace(b, eccentric_loads=recs, design_compat_torsion=cmp_)
        st.rerun()

with st.container():
    tors = [(bm["line"].name, sp) for bm in res["beams"] for sp in bm["spans"] if sp["shear"].get("torsion")]
    if tors:
        st.markdown("**Edge beams with torsion**")
        st.dataframe(pd.DataFrame([{
            "Beam": n, "Span": sp["span"], "Tu (kN·m)": round(sp["shear"]["torsion"]["Tu"], 1),
            "Ve (kN)": round(sp["shear"]["torsion"]["Ve"], 1), "τve (N/mm²)": round(sp["shear"]["torsion"]["tau_ve"], 2),
            "Top L / R": f"{sp['top_left']['bars']} / {sp['top_right']['bars']}", "Bottom": sp["bottom"]["bars"],
            "Links": sp["shear"]["stirrups"], "Side bars": sp.get("side_bars", "—"),
            "Status": status_badge(sp["status"])} for n, sp in tors]), hide_index=True, width="stretch")
        bad = [sp["shear"]["torsion"].get("suggest") for _, sp in tors if sp["shear"]["torsion"].get("suggest")]
        if bad:
            sz = max(bad)
            st.error(f"Edge beam too small for the balcony torque — try about **{sz[0]} × {sz[1]} mm** above, or carry "
                     "the balcony on cantilever beams projecting from the columns.")

rows = []
for bm in res["beams"]:
    for sp in bm["spans"]:
        rows.append({"Beam": bm["line"].name, "Size (mm)": f"{bm['line'].bw:.0f}×{bm['line'].D:.0f}",
                     "Span": sp["span"], "L (m)": sp["L"],
                     "Mu+ (kN·m)": round(sp["bottom"]["Mu"], 1),
                     "Mu− L / R (kN·m)": f"{sp['top_left']['Mu']:.1f} / {sp['top_right']['Mu']:.1f}",
                     "Bottom": sp["bottom"]["bars"], "Top left": sp["top_left"]["bars"],
                     "Top right": sp["top_right"]["bars"], "Stirrups": sp["shear"]["stirrups"],
                     "Tu (kN·m)": round(sp["shear"]["torsion"]["Tu"], 1) if sp["shear"].get("torsion") else 0.0,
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
