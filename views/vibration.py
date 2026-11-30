import math
from dataclasses import replace

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core.vibration import (FLOOR_LIMIT, ROAD_PPV_5M, SOIL, VDV_LIMITS, amplification, assess, din_limit,
                            ppv_at, vdv_rating)
from ui.state import learn_steps, results

st.title("🚚 Roadside building — traffic vibration check")
b = st.session_state.building

with st.form("vib"):
    c1, c2, c3 = st.columns(3)
    with c1:
        st.subheader("Road")
        sides = ["None", "Bottom (grid A)", f"Top (grid {chr(65+len(b.y_spans))})", "Left (grid 1)",
                 f"Right (grid {len(b.x_spans)+1})"]
        cur = next((k for k, s_ in enumerate(sides) if s_.split(" ")[0] == b.road_side.split(" ")[0]), 0)
        side = st.selectbox("Road is on side", sides, index=cur)
        dist = st.number_input("Carriageway edge to building line (m)", 0.5, 100.0, float(b.road_distance), 0.5)
        cond = st.selectbox("Road condition", list(ROAD_PPV_5M), index=list(ROAD_PPV_5M).index(b.road_condition))
        nd = st.number_input("Heavy vehicles by day (16 h)", 0, 20000, int(b.heavy_day), 50)
        nn = st.number_input("Heavy vehicles by night (8 h)", 0, 10000, int(b.heavy_night), 10)
    with c2:
        st.subheader("Ground")
        soil = st.selectbox("Soil class (Woods)", list(SOIL), index=list(SOIL).index(b.soil_class))
        spt = st.number_input("SPT N at footing level", 0, 100, int(b.spt_n))
        meas = st.number_input("Measured PPV (mm/s, 0 = not measured)", 0.0, 50.0, float(b.ppv_measured), 0.05,
                               help="Peak particle velocity measured on the ground when heavy vehicles pass.")
        rref = st.number_input("…measured at distance from road (m)", 0.5, 100.0, float(b.ppv_ref_distance), 0.5)
        use_soil_band = st.checkbox("Use the typical traffic band of this soil", value=False)
    with c3:
        st.subheader("Building & model")
        bcls = st.selectbox("Building class (DIN 4150-3)", ["Residential", "Sensitive / old masonry"],
                            index=0 if b.vib_building_class == "Residential" else 1)
        model = st.selectbox("Floor response model", ["Typical (empirical)", "Upper bound (resonance)"],
                             index=0 if b.vib_model.startswith("Typical") else 1)
        fmin, fmax = st.slider("Dominant traffic band (Hz)", 2.0, 50.0, (float(b.vib_fmin), float(b.vib_fmax)), 1.0)
        fdom = st.number_input("Dominant frequency for the damage limit (Hz)", 2.0, 60.0, float(b.vib_fdom), 1.0)
    with st.expander("Advanced"):
        a1, a2, a3, a4, a5 = st.columns(5)
        zeta = a1.number_input("Damping ζ", 0.01, 0.15, float(b.vib_damping), 0.01)
        cyc = a2.number_input("Cycles per vehicle pulse", 1.0, 30.0, float(b.vib_cycles), 1.0)
        coup = a3.number_input("Soil–footing coupling", 0.2, 1.0, float(b.vib_coupling), 0.02)
        famp = a4.number_input("Floor amplification (typical)", 1.0, 5.0, float(b.vib_floor_amp), 0.1)
        evs = a5.number_input("Seconds per vehicle", 0.5, 10.0, float(b.event_s), 0.5)
    ok = st.form_submit_button("✅ Apply and check", type="primary", width="stretch")

if ok:
    if use_soil_band:
        fmin, fmax = SOIL[soil][1]
    st.session_state.building = replace(
        b, road_side=side, road_distance=dist, road_condition=cond, heavy_day=nd, heavy_night=nn, soil_class=soil,
        spt_n=spt, ppv_measured=meas, ppv_ref_distance=rref, vib_building_class=bcls, vib_model=model,
        vib_fmin=fmin, vib_fmax=fmax, vib_fdom=fdom, vib_damping=zeta, vib_cycles=cyc, vib_coupling=coup,
        vib_floor_amp=famp, event_s=evs)
    st.rerun()

res = results()
a = assess(b, res)
g = a["gov"]
if not a["on_road"]:
    st.info("Choose the side where the road is to run the check. Floor natural frequencies are shown below anyway.")

# ---------------- headline ----------------
m1, m2, m3, m4 = st.columns(4)
m1.metric("Lowest floor frequency", f"{min(f['f_sys'] for f in a['floors']):.1f} Hz",
          f"band {b.vib_fmin:.0f}–{b.vib_fmax:.0f} Hz", delta_color="off")
if a["on_road"]:
    fr = a["front"]
    m2.metric("PPV at nearest footing", f"{fr['ppv']:.2f} mm/s", f"DIN limit {a['din_limit']:.1f}",
              delta_color="off")
    m3.metric("Worst floor PPV", f"{g['ppv_floor']:.2f} mm/s", f"limit {FLOOR_LIMIT:.0f}", delta_color="off")
    m4.metric("Night VDV (worst floor)", f"{g['vdv_night']:.2f}", vdv_rating(g["vdv_night"], "night"),
              delta_color="off")
    dmg_ok = fr["ppv"] <= a["din_limit"] and g["ppv_floor"] <= FLOOR_LIMIT
    (st.success if dmg_ok else st.error)(
        "Structure: " + ("no damage expected (DIN 4150-3)." if dmg_ok else "vibration exceeds DIN 4150-3 guideline values."))
    comfort = vdv_rating(g["vdv_night"], "night")
    (st.success if comfort.startswith("low") else st.warning if "possible" in comfort else st.error)(
        f"Comfort at night: {comfort}. By day: {vdv_rating(g['vdv_day'], 'day')}.")
    st.caption(a["source"][2])

# ---------------- frequencies vs band ----------------
fl = pd.DataFrame(a["floors"])
fig = go.Figure()
fig.add_vrect(x0=b.vib_fmin, x1=b.vib_fmax, fillcolor="#FF8A65", opacity=0.25, line_width=0,
              annotation_text="traffic band", annotation_position="top left")
fig.add_vrect(x0=4, x1=8, fillcolor="#B0BEC5", opacity=0.25, line_width=0,
              annotation_text="people most sensitive", annotation_position="bottom left")
colors = {"inside": "#C62828", "near": "#EF6C00", "clear": "#2E7D32"}
for band, grp in fl.groupby("band"):
    fig.add_trace(go.Scatter(x=grp["f_sys"], y=grp["level"] + " " + grp["panel"], mode="markers", name=f"floor {band}",
                             marker=dict(size=13, color=colors[band], symbol="diamond"),
                             hovertext=[f"slab {r.f_slab:.1f} Hz, beam {r.f_beam:.1f} Hz" for r in grp.itertuples()]))
fig.add_trace(go.Scatter(x=fl["f_slab"], y=fl["level"] + " " + fl["panel"], mode="markers", name="slab alone",
                         marker=dict(size=8, color="#7E57C2", symbol="circle-open")))
fig.add_trace(go.Scatter(x=fl["f_beam"], y=fl["level"] + " " + fl["panel"], mode="markers", name="edge beam alone",
                         marker=dict(size=8, color="#1E88E5", symbol="square-open")))
fig.add_vline(x=a["sway"], line=dict(color="#6D4C41", dash="dot"), annotation_text=f"sway {a['sway']:.1f} Hz")
fig.update_layout(title="Natural frequencies of floors vs traffic band", height=max(360, 22 * len(fl) + 120),
                  xaxis=dict(title="Frequency (Hz)", range=[0, max(40, fl["f_slab"].max() + 5)]),
                  margin=dict(l=10, r=10, t=50, b=10), legend=dict(orientation="h", y=-0.15))
st.plotly_chart(fig, width="stretch")

if a["on_road"]:
    c1, c2 = st.columns(2)
    # ---------------- PPV vs distance ----------------
    with c1:
        r = np.linspace(0.5, max(60, a["columns"][-1]["distance"] + 10), 200)
        v = [ppv_at(b, x) * b.vib_coupling for x in r]
        f2 = go.Figure(go.Scatter(x=r, y=v, mode="lines", line=dict(color="#D84315", width=3), name="footing PPV"))
        f2.add_hline(y=a["din_limit"], line=dict(color="#C62828", dash="dash"),
                     annotation_text=f"DIN 4150-3 {a['din_limit']:.1f} mm/s")
        f2.add_trace(go.Scatter(x=[c["distance"] for c in a["columns"]], y=[c["ppv"] for c in a["columns"]],
                                mode="markers+text", text=[c["column"] for c in a["columns"]], textposition="top center",
                                marker=dict(size=9, color="#37474F"), name="columns"))
        f2.update_layout(title="Vibration at footings vs distance from road", height=380,
                         xaxis_title="Distance from carriageway (m)", yaxis_title="PPV (mm/s)",
                         yaxis=dict(range=[0, max(a["din_limit"] * 1.2, max(v[:5]) * 1.1)]),
                         margin=dict(l=10, r=10, t=50, b=10), showlegend=False)
        st.plotly_chart(f2, width="stretch")
    # ---------------- amplification curve ----------------
    with c2:
        fx = np.linspace(1, 50, 300)
        Au = [amplification(g["f_sys"], f, b.vib_damping, b.vib_cycles) for f in fx]
        f3 = go.Figure()
        f3.add_vrect(x0=b.vib_fmin, x1=b.vib_fmax, fillcolor="#FF8A65", opacity=0.2, line_width=0)
        f3.add_trace(go.Scatter(x=fx, y=Au, line=dict(color="#6A1B9A", width=3), name="resonance upper bound"))
        f3.add_hline(y=b.vib_floor_amp, line=dict(color="#2E7D32", dash="dash"),
                     annotation_text=f"typical ×{b.vib_floor_amp:.1f}")
        f3.update_layout(title=f"Floor amplification — {g['level']} {g['panel']} (f = {g['f_sys']:.1f} Hz)",
                         height=380, xaxis_title="Excitation frequency (Hz)", yaxis_title="floor / footing",
                         margin=dict(l=10, r=10, t=50, b=10), showlegend=False)
        st.plotly_chart(f3, width="stretch")

    # ---------------- plan map of comfort ----------------
    lev = st.radio("Level", list(dict.fromkeys(fl["level"])), horizontal=True)
    sub = fl[fl["level"] == lev]
    f4 = go.Figure()
    lim_n = VDV_LIMITS["night"]
    for rr in sub.itertuples():
        i, j = rr.i, rr.j
        val = rr.vdv_night
        col = "#A5D6A7" if val <= lim_n[0] else "#FFE082" if val <= lim_n[1] else "#FFAB91" if val <= lim_n[2] else "#EF5350"
        f4.add_shape(type="rect", x0=b.x_grid[i], x1=b.x_grid[i + 1], y0=b.y_grid[j], y1=b.y_grid[j + 1],
                     fillcolor=col, line=dict(color="#1565C0", width=3))
        f4.add_annotation(x=rr.x, y=rr.y, text=f"<b>{rr.panel}</b><br>{rr.f_sys:.1f} Hz<br>VDV {val:.2f}",
                          showarrow=False, font=dict(size=11))
    rs = b.road_side
    if rs.startswith("Bottom"):
        f4.add_shape(type="rect", x0=-1, x1=b.Lx + 1, y0=-b.road_distance - 3, y1=-b.road_distance, fillcolor="#616161")
    elif rs.startswith("Top"):
        f4.add_shape(type="rect", x0=-1, x1=b.Lx + 1, y0=b.Ly + b.road_distance, y1=b.Ly + b.road_distance + 3, fillcolor="#616161")
    elif rs.startswith("Left"):
        f4.add_shape(type="rect", x0=-b.road_distance - 3, x1=-b.road_distance, y0=-1, y1=b.Ly + 1, fillcolor="#616161")
    elif rs.startswith("Right"):
        f4.add_shape(type="rect", x0=b.Lx + b.road_distance, x1=b.Lx + b.road_distance + 3, y0=-1, y1=b.Ly + 1, fillcolor="#616161")
    f4.add_trace(go.Scatter(x=[None], y=[None], showlegend=False))
    f4.update_layout(title=f"Night-time comfort (VDV) — {lev}; grey strip = road", height=460, plot_bgcolor="white",
                     xaxis=dict(scaleanchor="y", title="X (m)"), yaxis=dict(title="Y (m)"),
                     margin=dict(l=10, r=10, t=50, b=10))
    st.plotly_chart(f4, width="stretch")
    st.caption("Green = low probability of adverse comment · yellow = possible · orange = probable · red = very likely "
               "(BS 6472-1:2008, residential, night).")

# ---------------- table, advice ----------------
with st.expander("All floor panels"):
    cols_show = ["level", "panel", "f_slab", "f_beam", "f_sys", "band"]
    if a["on_road"]:
        cols_show += ["ppv_floor", "vdv_day", "vdv_night"]
    st.dataframe(fl[cols_show].round(2), hide_index=True, width="stretch")
learn_steps(a["steps"])

st.subheader("What to do")
for x in a["advice"]:
    st.markdown(f"- {x}")
st.markdown(f"- **Foundation soil (SPT N = {b.spt_n:.0f}): {a['soil_risk']} settlement risk.** {a['soil_note']}")
if a["impact_columns"]:
    st.markdown(f"- **Vehicle impact:** road-facing columns {', '.join(a['impact_columns'])} — provide a raised kerb or "
                "bollards in front; do not let parking ramps lead vehicles toward them.")
st.markdown("- Flexible joints where the compound wall and service pipes meet the building; mesh at the masonry–frame "
            "junction to control hairline cracks.")
st.info("Estimates are indicative. Measure PPV on site (vibration meter, or a smartphone accelerometer app for a first "
        "look) with heavy vehicles passing, and enter it above — this replaces the road-condition estimate.")
