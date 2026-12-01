from dataclasses import replace

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

from core.seismic import analyse
from ui.state import learn_steps, results

st.title("🌍 3D frame, earthquake & wind (IS 1893-1:2016, IS 875-3:2015)")
b = st.session_state.building

with st.form("eq"):
    c1, c2, c3, c4, c5 = st.columns(5)
    zone = c1.selectbox("Seismic zone", ["II", "III", "IV", "V"], index=["II", "III", "IV", "V"].index(b.seismic_zone))
    soil = c2.selectbox("Soil type", ["I (rock/hard)", "II (medium)", "III (soft)"],
                        index=["I", "II", "III"].index(b.seismic_soil.split(" ")[0]))
    imp = c3.selectbox("Importance factor I", [1.0, 1.2], index=0 if b.importance == 1.0 else 1,
                       help="IS 1893 Table 8: 1.2 for residential buildings with more than 200 occupants")
    ft = c4.selectbox("Frame type", ["Auto", "OMRF", "SMRF"], index=["Auto", "OMRF", "SMRF"].index(b.frame_type),
                      help="Auto: OMRF (R = 3) in zone II, SMRF (R = 5, IS 13920 detailing) in zones III–V")
    per = c5.selectbox("Period formula", ["With masonry infill", "Bare frame"],
                       index=0 if b.period_formula.startswith("With") else 1)
    d1, d2, d3 = st.columns(3)
    bases = ["Frame + earthquake", "Gravity only (continuous beams)"]
    basis = d1.selectbox("Design basis for all members", bases, index=0 if b.design_basis.startswith("Frame") else 1,
                         help="Frame + earthquake: beams, columns and footings designed for all IS 1893 combinations "
                              "from the 3D frame. Gravity only: the simple v0.1 method (teaching / quick check).")
    dd = ["Auto", "Always", "Never"]
    duct = d2.selectbox("IS 13920 ductile detailing", dd, index=dd.index(b.ductile_detailing),
                        help="Auto: zones III–V (mandatory there); recommended in zone II too")
    binc = d3.number_input("Increase of SBC under earthquake (%)", 0.0, 50.0, float(b.bearing_increase), 5.0,
                           help="IS 1893 (Part 1):2016 Cl. 6.3.5.2 / Table 1 — depends on soil and foundation type")
    st.markdown("**Wind (IS 875 Part 3:2015)**")
    w1, w2, w3, w4, w5 = st.columns(5)
    won = w1.toggle("Include wind load cases", b.wind_on)
    vb = w2.number_input("Basic wind speed Vb (m/s)", 33.0, 55.0, float(b.wind_speed), 1.0,
                         help="Annex A / Fig. 1: Nagpur 44, Mumbai 44, Pune 39, Delhi 47, Kolkata 50, Chennai 50")
    tcs = {1: "1 – open sea coast / flat, no obstruction", 2: "2 – open terrain, scattered obstructions",
           3: "3 – suburbs, towns, many houses", 4: "4 – city centre, tall buildings"}
    tc = w3.selectbox("Terrain category", [1, 2, 3, 4], index=int(b.terrain_cat) - 1, format_func=tcs.get)
    k3_ = w4.number_input("Topography k3", 1.0, 1.36, float(b.wind_k3), 0.01, help="1.0 on flat land; hill/ridge sites up to 1.36 (Annex C)")
    k4_ = w5.selectbox("Cyclonic k4", [1.0, 1.15, 1.3], index=[1.0, 1.15, 1.3].index(b.wind_k4),
                       help="1.0 except within 60 km of the east coast / Gujarat coast (6.3.4)")
    if ft == "OMRF" and zone != "II":
        st.warning("IS 1893 Table 9 Note 1: OMRF is not allowed in zones III–V — SMRF (R = 5) will be used.")
    if st.form_submit_button("✅ Apply and analyse", type="primary", width="stretch"):
        st.session_state.building = replace(b, seismic_zone=zone, seismic_soil=soil, importance=imp, frame_type=ft,
                                            period_formula=per, design_basis=basis, ductile_detailing=duct,
                                            bearing_increase=binc, wind_on=won, wind_speed=vb, terrain_cat=tc,
                                            wind_k3=k3_, wind_k4=k4_)
        st.rerun()
res_now = results()
if res_now.get("basis") == "frame":
    fr = res_now["frame"]
    st.success(f"Members are designed from this 3D frame for all IS 1893 combinations "
               f"({fr['frame_type']}, R = {fr['R']:.0f}; IS 13920 detailing {'ON' if fr['ductile'] else 'OFF'}). "
               "The check below re-verifies that design independently.")
else:
    st.info("Design basis is 'Gravity only' — the check below shows how the gravity design performs under earthquake.")


@st.cache_data(show_spinner="Solving the 3D frame…")
def run(bjson):
    from core.model import Building
    bb = Building.from_json(bjson)
    return analyse(bb, results())


s = run(b.to_json())
m = s["model"]

# ---------------- headline ----------------
k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("Seismic weight W", f"{s['Wtot']:.0f} kN")
k2.metric("Base shear VB (X / Y)", f"{s['dir']['X']['VB']:.0f} / {s['dir']['Y']['VB']:.0f} kN",
          f"Ah = {s['dir']['X']['Ah_use']:.3f}", delta_color="off")
k3.metric("Period Ta (X / Y)", f"{s['dir']['X']['T']:.2f} / {s['dir']['Y']['T']:.2f} s")
k4.metric("Worst storey drift", f"{s['worst_drift']*1000:.2f} ‰", "limit 4 ‰", delta_color="off")
k5.metric("Members with DCR > 1", f"{s['n_col_fail']} col · {s['n_beam_fail']} beam")
if s["worst_drift"] > 0.004:
    st.error("Storey drift exceeds 0.004·h — increase column sizes or beam depths.")
if (s["n_col_fail"] or s["n_beam_fail"]) and res_now.get("basis") != "frame":
    st.warning(f"The current members were designed for gravity only. Under the IS 1893 combinations "
               f"{s['n_col_fail']} column segments and {s['n_beam_fail']} beam spans are over-stressed "
               f"({s['n_beam_grav']} beams fail even under gravity in the frame model — exterior-support hogging). "
               "Next delivery: design all members for the frame envelope + IS 13920 detailing.")
elif s["n_col_fail"] or s["n_beam_fail"]:
    st.error(f"{s['n_col_fail']} column segments and {s['n_beam_fail']} beam spans still exceed capacity — they are "
             "marked REVISE on the design pages (section too small). Increase sizes or run the Optimiser.")
else:
    st.success("All current members pass the IS 1893 load combinations.")
if s.get("wind"):
    wx, wy = s["wind"]["X"].sum(), s["wind"]["Y"].sum()
    gov = [d for d, w_ in (("X", wx), ("Y", wy)) if w_ > s["dir"][d]["VB"]]
    st.info(f"Wind base shear (IS 875-3): X {wx:.0f} kN, Y {wy:.0f} kN vs earthquake X {s['dir']['X']['VB']:.0f} / "
            f"Y {s['dir']['Y']['VB']:.0f} kN — "
            + (f"**wind governs along {', '.join(gov)}**." if gov else "earthquake governs in both directions.")
            + " Both are included in the member design combinations (never together).")
learn_steps(s["steps"], "Show the IS 1893 / IS 875 calculation")

# ---------------- storey table and profiles ----------------
st.subheader("Storey forces, drift and irregularity")
rows = []
for r in s["storeys"]:
    rows.append({"Storey": r["storey"], "h (m)": round(r["h"], 2), "W (kN)": round(r["W"], 0),
                 "Qx (kN)": round(r["Qx"], 1), "Vx (kN)": round(r["Vx"], 1),
                 "Drift X (‰)": round(r["ratio_X"] * 1000, 2), "Drift Y (‰)": round(r["ratio_Y"] * 1000, 2),
                 "Δmax/Δave X": round(r["torsion_X"], 2), "Δmax/Δave Y": round(r["torsion_Y"], 2),
                 "Stiffness / storey above (X)": None if r["soft_X"] is None else round(r["soft_X"], 2)})
df = pd.DataFrame(rows)
st.dataframe(df, hide_index=True, width="stretch")
flags = []
for r in s["storeys"]:
    for d in ("X", "Y"):
        if r[f"torsion_{d}"] > 1.4:
            flags.append(f"❌ Torsional irregularity (Δmax/Δave = {r[f'torsion_{d}']:.2f} > 1.4) in {r['storey']}, {d}: "
                         "the structural configuration must be revised (IS 1893 Table 5(i), Amd 2).")
        elif r[f"torsion_{d}"] > 1.2:
            flags.append(f"Torsional irregularity (Δmax/Δave = {r[f'torsion_{d}']:.2f}, between 1.2 and 1.4) in "
                         f"{r['storey']}, {d}: revise the layout so the torsional mode period is shorter than the "
                         "first two translational periods, then use 3D dynamic analysis (IS 1893 Table 5(i), Amd 2).")
        if r[f"soft_{d}"] is not None and r[f"soft_{d}"] < 1.0:
            flags.append(f"Soft storey ({r['storey']}, {d}): stiffness {r[f'soft_{d}']:.2f} × storey above "
                         "(IS 1893:2016 Table 6, Amd 2 — use dynamic analysis and keep drift ≤ 0.2 % in this and lower storeys)")
for f_ in flags:
    st.warning(f_)
if not flags:
    st.caption("No torsional or soft-storey irregularity found (IS 1893:2016 Tables 5 and 6).")

lv = [r["level"] for r in s["storeys"]]
z = [m.zs[k] for k in range(1, len(m.zs))]
fig = make_subplots(rows=1, cols=2, subplot_titles=("Storey shear (kN)", "Storey drift ratio (‰)"), shared_yaxes=True)
fig.add_trace(go.Bar(y=lv, x=[r["Vx"] for r in s["storeys"]], orientation="h", name="X", marker_color="#1E88E5"), 1, 1)
fig.add_trace(go.Bar(y=lv, x=[r["Vy"] for r in s["storeys"]], orientation="h", name="Y", marker_color="#43A047"), 1, 1)
fig.add_trace(go.Scatter(y=lv, x=[r["ratio_X"] * 1000 for r in s["storeys"]], mode="lines+markers", name="drift X",
                         line=dict(color="#1E88E5", width=3)), 1, 2)
fig.add_trace(go.Scatter(y=lv, x=[r["ratio_Y"] * 1000 for r in s["storeys"]], mode="lines+markers", name="drift Y",
                         line=dict(color="#43A047", width=3)), 1, 2)
fig.add_vline(x=4.0, line=dict(color="#C62828", dash="dash"), annotation_text="limit 4 ‰", row=1, col=2)
fig.update_layout(height=340, barmode="group", margin=dict(l=10, r=10, t=40, b=10), legend=dict(orientation="h", y=-0.2))
st.plotly_chart(fig, width="stretch")

# ---------------- 3D deformed shape ----------------
st.subheader("Deformed shape")
c1, c2 = st.columns([1, 3])
with c1:
    case = st.selectbox("Load case", ["EQX+e", "EQX−e", "EQY+e", "EQY−e", "DL", "LL"])
    u = s["U"][case]
    umax = max(np.abs(u[0::6]).max(), np.abs(u[1::6]).max(), np.abs(u[2::6]).max(), 1e-9)
    scale = st.slider("Scale", 10, 2000, int(min(1000, 0.4 / umax)), 10)
    st.caption(f"Max displacement {umax*1000:.2f} mm")
with c2:
    f3 = go.Figure()
    for e in m.elems:
        p1, p2 = m.nodes[e.n1], m.nodes[e.n2]
        f3.add_trace(go.Scatter3d(x=[p1[0], p2[0]], y=[p1[1], p2[1]], z=[p1[2], p2[2]], mode="lines",
                                  line=dict(color="#B0BEC5", width=2), showlegend=False, hoverinfo="skip"))
        d1 = p1 + scale * u[6 * e.n1:6 * e.n1 + 3]
        d2 = p2 + scale * u[6 * e.n2:6 * e.n2 + 3]
        f3.add_trace(go.Scatter3d(x=[d1[0], d2[0]], y=[d1[1], d2[1]], z=[d1[2], d2[2]], mode="lines",
                                  line=dict(color="#E53935" if e.kind == "C" else "#1565C0", width=5),
                                  showlegend=False, hoverinfo="skip"))
    f3.update_layout(height=520, margin=dict(l=0, r=0, t=10, b=0),
                     scene=dict(aspectmode="data", xaxis_title="X", yaxis_title="Y", zaxis_title="Z"))
    st.plotly_chart(f3, width="stretch")

# ---------------- frame elevation BMD ----------------
st.subheader("Bending moments on a frame line")
c1, c2, c3 = st.columns(3)
frame_dir = c1.radio("Frame along", ["X (lettered line)", "Y (numbered line)"], horizontal=True)
if frame_dir.startswith("X"):
    grid = c2.selectbox("Grid line", [chr(65 + j) for j in range(len(b.y_spans) + 1)])
else:
    grid = c2.selectbox("Grid line", [str(i + 1) for i in range(len(b.x_spans) + 1)])
combo_names = [c[0] for c in s["combos"]]
combo = c3.selectbox("Combination", combo_names, index=next((k for k, c in enumerate(combo_names)
                                                             if c.startswith("1.5(DL+EQ" + frame_dir[0])), 0))
fac = dict(s["combos"])[combo]
F = {c: s["forces"][c] for c in fac}
f4 = go.Figure()
maxM = 1e-9
sel = []
for ei, e in enumerate(m.elems):
    p1, p2 = m.nodes[e.n1], m.nodes[e.n2]
    if frame_dir.startswith("X"):
        on = abs(p1[1] - b.y_grid[ord(grid) - 65]) < 1e-6 and abs(p2[1] - p1[1]) < 1e-6
        h1, h2 = p1[0], p2[0]
    else:
        on = abs(p1[0] - b.x_grid[int(grid) - 1]) < 1e-6 and abs(p2[0] - p1[0]) < 1e-6
        h1, h2 = p1[1], p2[1]
    if not on:
        continue
    f = sum(v * F[c][ei] for c, v in fac.items())
    if e.kind == "C":
        # in-plane bending of the column: about global Y for an X-frame (local z), about global X for a Y-frame (local y)
        Mi, Mj = (f[5], -f[11]) if frame_dir.startswith("X") else (-f[4], f[10])
    else:
        Mi, Mj = f[4], -f[10]
    w = sum(v * e.udl.get(c, 0.0) for c, v in fac.items()) if e.kind != "C" else 0.0
    sel.append((e, h1, h2, p1[2], p2[2], Mi, Mj, f[2], w))
    maxM = max(maxM, abs(Mi), abs(Mj))
sc = 0.8 / maxM
for e, h1, h2, z1, z2, Mi, Mj, V, w in sel:
    f4.add_trace(go.Scatter(x=[h1, h2], y=[z1, z2], mode="lines", line=dict(color="#455A64", width=4),
                            showlegend=False, hoverinfo="skip"))
    if e.kind == "C":
        xs = [h1, h1 + Mi * sc, h1 + Mj * sc, h1]
        ys = [z1, z1, z2, z2]
        color = "rgba(229,57,53,0.35)"
        f4.add_annotation(x=h1 + Mi * sc, y=z1 + 0.15, text=f"{Mi:.0f}", showarrow=False, font=dict(size=9, color="#B71C1C"))
    else:
        xx = np.linspace(0, e.L, 21)
        Mx = Mi + V * xx - w * xx ** 2 / 2
        xs = list(h1 + xx) + [h2, h1]
        ys = list(z1 - Mx * sc) + [z2, z1]          # sagging drawn below (tension side)
        color = "rgba(30,136,229,0.35)"
        for xv, mv in ((h1, Mi), (h2, Mj)):
            f4.add_annotation(x=xv, y=z1 - mv * sc, text=f"{mv:.0f}", showarrow=False, font=dict(size=9, color="#0D47A1"))
    f4.add_trace(go.Scatter(x=xs, y=ys, fill="toself", fillcolor=color, mode="lines",
                            line=dict(width=1, color=color), showlegend=False, hoverinfo="skip"))
f4.update_layout(height=520, plot_bgcolor="white", margin=dict(l=10, r=10, t=30, b=10),
                 title=f"Frame {grid} — {combo} (kN·m; beam moments on the tension side)",
                 xaxis=dict(title="m", scaleanchor="y"), yaxis=dict(title="Height (m)"))
st.plotly_chart(f4, width="stretch")

# ---------------- member checks ----------------
st.subheader("Check of the current members (demand / capacity)")
t1, t2 = st.tabs(["Columns", "Beams"])
with t1:
    cdf = pd.DataFrame(s["col_checks"])
    if len(cdf):
        storey = st.selectbox("Storey", list(dict.fromkeys(cdf["Storey"])))
        sub = cdf[cdf["Storey"] == storey]
        f5 = go.Figure()
        for r in sub.itertuples():
            i, j = int(r.Column[1:]) - 1, ord(r.Column[0]) - 65
            x, y = b.x_grid[i], b.y_grid[j]
            f5.add_trace(go.Scatter(x=[x], y=[y], mode="markers+text", text=[f"{r.Column}<br>{r.DCR:.2f}"],
                                    textposition="top center", showlegend=False,
                                    marker=dict(size=26, symbol="square", color=[r.DCR], cmin=0, cmax=1.5,
                                                colorscale=[[0, "#43A047"], [0.6, "#FDD835"], [0.67, "#FB8C00"], [1, "#C62828"]],
                                                line=dict(color="black", width=1))))
        f5.update_layout(height=380, title=f"Column DCR — {storey} (≤ 1.0 OK)", plot_bgcolor="white",
                         xaxis=dict(scaleanchor="y", title="X (m)"), yaxis=dict(title="Y (m)"),
                         margin=dict(l=10, r=10, t=40, b=10))
        st.plotly_chart(f5, width="stretch")
        show = cdf.drop(columns=["storey_index"]).round(2)
        st.dataframe(show.sort_values("DCR", ascending=False), hide_index=True, width="stretch")
with t2:
    bdf = pd.DataFrame(s["beam_checks"])
    if len(bdf):
        lvl = st.radio("Level", list(dict.fromkeys(bdf["level"])), horizontal=True)
        st.dataframe(bdf[bdf["level"] == lvl].drop(columns=["level"]).round(2).sort_values("DCR", ascending=False),
                     hide_index=True, width="stretch")
st.caption("Capacities use the bars from the gravity design (Beam / Column pages). Columns: biaxial interaction "
           "with strain-compatibility capacities at each combination's axial load; minimum eccentricity included.")

with st.expander("Model and assumptions"):
    st.markdown(f"""
- 3D frame: {len(m.nodes)} nodes, {len(m.elems)} elements; base fixed at top of footing (assumed {0.4:.1f} m below founding level).
- Cracked stiffness (IS 1893 Cl. 6.4.3.1): 0.70 Ig columns, 0.35 Ig beams; E = 5000√fck (IS 456).
- Rigid diaphragm at every slab level, master node at the centre of mass; plinth level without diaphragm.
- Gravity loads = the beam-line loads (slab share, walls, self weight) + column self weight.
- Seismic weight: DL + 25% IL (50% if IL > 3 kN/m²); no IL on roof.
- Accidental eccentricity ±5% of plan dimension; earthquake in X and Y one at a time (orthogonal system).
- Masonry infill is not modelled as struts (only in the period formula) — an open ground storey with infilled floors
  above can still be a soft storey in reality.
- Not yet: member design for these combinations, IS 13920 ductile detailing, footing check under earthquake (next delivery).
""")
