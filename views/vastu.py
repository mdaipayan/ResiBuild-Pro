import math
from dataclasses import replace

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core.vastu import (DEFAULT_ROOMS, RULES, UTILITIES, ZONE_NAMES, ZONES, entrance_point, evaluate, settings,
                        suggest, zone_of)

st.title("🪔 Vastu planning")
b = st.session_state.building
st.info("Vastu Shastra is a traditional planning system, not an engineering code, and its schools differ. ResiBuild "
        "uses commonly cited guidelines to **check and suggest room positions only** — it never changes the "
        "structural design. Light, ventilation, NBC room sizes, fire exits and structural safety come first.")

v = settings(b)
floors = list(range(b.n_storeys))
fname = {f: "Ground floor" if f == 0 else f"Floor {f}" for f in floors}

with st.form("vastu"):
    c1, c2, c3 = st.columns(3)
    with c1:
        st.subheader("Orientation")
        nd = st.slider("True north (degrees clockwise from plan +Y / 'up')", 0, 359, int(v["north_deg"]),
                       help="0 = north is up on the plan. Use a compass on site; magnetic declination in India is small.")
        cw = st.checkbox("Staircase turns clockwise going up", v["stair_clockwise"])
    with c2:
        st.subheader("Main entrance")
        edges = ["Bottom (grid A)", f"Top (grid {chr(65+len(b.y_spans))})", "Left (grid 1)", f"Right (grid {len(b.x_spans)+1})"]
        ei = next((k for k, e_ in enumerate(edges) if e_.split(" ")[0] == v["entrance_edge"].split(" ")[0]), 1)
        edge = st.selectbox("Door on side", edges, index=ei)
        pos = st.slider("Position along that side (0 = start, 1 = end)", 0.0, 1.0, float(v["entrance_pos"]), 0.05)
    with c3:
        st.subheader("Services")
        util = {}
        for name in ("Overhead water tank", "Underground sump / borewell", "Septic tank"):
            util[name] = st.selectbox(name, ZONES[:8], index=ZONES.index(v["utilities"].get(name, "N")))
    st.subheader("Rooms on each panel")
    edited = {}
    room_opts = [""] + list(RULES)
    cols = st.columns(len(floors))
    for f, col in zip(floors, cols):
        with col:
            st.markdown(f"**{fname[f]}**")
            cur = v["rooms"].get(f, {})
            panels_ = [f"S{i+1}{chr(65+j)}" for i in range(len(b.x_spans)) for j in range(len(b.y_spans))]
            df = pd.DataFrame({"Panel": panels_, "Room": [cur.get(p, "") for p in panels_]})
            edited[f] = st.data_editor(df, hide_index=True, width="stretch", key=f"vroom{f}", disabled=["Panel"],
                                       column_config={"Room": st.column_config.SelectboxColumn(options=room_opts)})
    b1, b2 = st.columns(2)
    apply = b1.form_submit_button("✅ Apply and check", type="primary", width="stretch")
    sug = b2.form_submit_button("✨ Suggest best layout for these rooms", width="stretch",
                                help="Keeps your room list per floor (or a typical list if empty) and finds the "
                                     "arrangement with the best Vastu score; staircase on the same panel on every floor")

if apply or sug:
    rooms = {f: {r["Panel"]: r["Room"] for _, r in edited[f].iterrows() if r["Room"]} for f in floors}
    if sug:
        lists = {f: (list(rooms[f].values()) or DEFAULT_ROOMS.get(f, DEFAULT_ROOMS[1])) for f in floors}
        rooms = suggest(b, lists, nd)
    st.session_state.building = replace(b, vastu={"north_deg": nd, "entrance_edge": edge, "entrance_pos": pos,
                                                  "stair_clockwise": cw, "rooms": rooms, "utilities": util})
    st.rerun()

ev = evaluate(b)
m1, m2, m3 = st.columns(3)
m1.metric("Vastu score", f"{ev['score_pct']:.0f} %", help="All placed rooms, entrance and services; ideal = 100%")
m2.metric("Points to improve", len(ev["issues"]))
m3.metric("Entrance zone", ZONE_NAMES[ev["entrance"][2]])
if not any(ev["settings"]["rooms"].values()):
    st.warning("No rooms placed yet — fill the tables, or press **Suggest best layout** to start from a typical "
               "room list.")

# ---------------- plans ----------------
VC = {2: "#A5D6A7", 1: "#DCEDC8", 0: "#ECEFF1", -2: "#EF9A9A", None: "#FFFFFF"}


def plan(f):
    rows = ev["floors"][f]
    fig = go.Figure()
    for r in rows:
        x0, x1 = b.x_grid[r["i"]], b.x_grid[r["i"] + 1]
        y0, y1 = b.y_grid[r["j"]], b.y_grid[r["j"] + 1]
        fig.add_shape(type="rect", x0=x0, x1=x1, y0=y0, y1=y1, fillcolor=VC[r["score"]],
                      line=dict(color="#1565C0", width=3))
        txt = f"<b>{r['room'] or '—'}</b><br>{r['panel']} · {r['zone']}"
        if r["verdict"]:
            txt += f"<br>{r['verdict']}"
        if r["size"]:
            txt += "<br>⚠️ size"
        fig.add_annotation(x=(x0 + x1) / 2, y=(y0 + y1) / 2, text=txt, showarrow=False, font=dict(size=11))
    # mandala thirds and Brahmasthan
    for k in (1, 2):
        fig.add_shape(type="line", x0=b.Lx * k / 3, x1=b.Lx * k / 3, y0=0, y1=b.Ly,
                      line=dict(color="#8D6E63", dash="dot", width=1))
        fig.add_shape(type="line", x0=0, x1=b.Lx, y0=b.Ly * k / 3, y1=b.Ly * k / 3,
                      line=dict(color="#8D6E63", dash="dot", width=1))
    fig.add_shape(type="rect", x0=b.Lx / 3, x1=2 * b.Lx / 3, y0=b.Ly / 3, y1=2 * b.Ly / 3,
                  line=dict(color="#FF8F00", dash="dash", width=2))
    # columns
    fig.add_trace(go.Scatter(x=[x for x in b.x_grid for _ in b.y_grid], y=[y for _ in b.x_grid for y in b.y_grid],
                             mode="markers", marker=dict(symbol="square", size=10, color="#C62828"), showlegend=False,
                             hoverinfo="skip"))
    # entrance
    ex, ey, ez = ev["entrance"]
    if f == 0:
        fig.add_trace(go.Scatter(x=[ex], y=[ey], mode="markers+text", text=[f"Entrance ({ez})"], textposition="top center",
                                 marker=dict(symbol="star", size=18, color="#FF6F00"), showlegend=False))
    # compass
    ang = math.radians(ev["settings"]["north_deg"])
    cx, cy, L = b.Lx + 1.6, b.Ly - 1.0, 0.9
    fig.add_annotation(x=cx + L * math.sin(ang), y=cy + L * math.cos(ang), ax=cx, ay=cy, xref="x", yref="y",
                       axref="x", ayref="y", showarrow=True, arrowhead=2, arrowwidth=3, arrowcolor="#B71C1C", text="")
    fig.add_annotation(x=cx + 1.25 * L * math.sin(ang), y=cy + 1.25 * L * math.cos(ang), text="<b>N</b>",
                       showarrow=False, font=dict(color="#B71C1C", size=14))
    fig.update_layout(title=fname[f], height=440, plot_bgcolor="white", margin=dict(l=10, r=10, t=40, b=10),
                      xaxis=dict(scaleanchor="y", range=[-0.6, b.Lx + 2.8], showgrid=False, title="X (m)"),
                      yaxis=dict(range=[-0.8, b.Ly + 0.8], showgrid=False, title="Y (m)"))
    return fig


tabs = st.tabs([fname[f] for f in floors])
for f, t in zip(floors, tabs):
    with t:
        st.plotly_chart(plan(f), width="stretch")
st.caption("Green = ideal zone · light green = acceptable · grey = neutral · red = avoid. Dotted lines = 3×3 Vastu "
           "mandala; orange box = Brahmasthan (keep open and light). Red squares = structural columns — they stay "
           "where the structure needs them.")

c1, c2 = st.columns(2)
with c1:
    st.subheader("Points to improve")
    for x in ev["issues"] or ["Nothing — all placed items are in acceptable zones."]:
        st.markdown(f"- {x}")
with c2:
    st.subheader("Entrance & services")
    st.dataframe(pd.DataFrame(ev["utilities"]), hide_index=True, width="stretch")
    st.caption("Overhead tank in the SW is a heavy load on the SW corner columns — include it in the roof loads "
               "(≈ 10 kN per 1000 L of water + the tank stand).")

with st.expander("Room guide (commonly cited Vastu zones)"):
    st.dataframe(pd.DataFrame([{"Room": r, "Ideal": ", ".join(a), "Acceptable": ", ".join(o), "Avoid": ", ".join(x)}
                               for r, (a, o, x) in {**RULES, **UTILITIES}.items()]), hide_index=True, width="stretch")
    st.markdown("Practical checks also applied: NBC 2016 Part 3 minimum sizes (habitable room 9.5 m², width 2.4 m; "
                "kitchen 5.0 m²; bath 1.8 m² — check your local bye-laws), staircase panel ≥ about 2.3 × 3.8 m, "
                "staircase on the same panel on every floor, toilets stacked above toilets.")
