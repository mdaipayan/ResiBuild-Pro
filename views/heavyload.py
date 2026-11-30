from dataclasses import replace

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core import heavyload as H
from core.model import Building
from ui.state import _run, learn_steps, results, status_badge

st.title("🏊 Pool / water tank on a slab")
st.caption("A rooftop or terrace pool is a heavy, permanent load — about 15–20 kN/m² against 1.5–2 kN/m² "
           "for a normal slab. Enter it here; ResiBuild adds it to the beams, columns, footings, earthquake "
           "mass and the existing-building check.")
b = st.session_state.building

# ------------------------------------------------------------------ input table
levels = {li: H.level_label(b, li) for li in range(1, b.n_storeys + 1)}
items = [dict(H._clean(it)) for it in (b.heavy_loads or [])]

c1, c2 = st.columns([3, 1])
with c2:
    kind_new = st.selectbox("Type to add", list(H.KINDS))
    if st.button("➕ Add item", width="stretch"):
        new = H.default_item(b, kind_new)
        new["name"] = f"Item {len(items) + 1}"
        st.session_state.building = replace(b, heavy_loads=items + [new])
        st.rerun()
    if items and st.button("🗑️ Remove all", width="stretch"):
        st.session_state.building = replace(b, heavy_loads=[])
        st.rerun()
    st.caption(f"Grid: X 0 – {b.Lx:.2f} m, Y 0 – {b.Ly:.2f} m. (x0, y0) is the pool corner nearest grid A1.")

with c1:
    if not items:
        st.info("No pool or tank yet. Choose a type and press **Add item**.")
    else:
        df = pd.DataFrame(items)[H.FIELDS]
        df["level"] = df["level"].map(levels).fillna(levels[max(levels)])
        edited = st.data_editor(
            df, hide_index=True, width="stretch", num_rows="fixed",
            column_config={
                "name": "Name",
                "kind": st.column_config.SelectboxColumn("Type", options=list(H.KINDS), width="medium"),
                "support": st.column_config.SelectboxColumn("Support", options=H.SUPPORTS, width="medium"),
                "level": st.column_config.SelectboxColumn("On slab", options=list(levels.values())),
                "x0": st.column_config.NumberColumn("x0 (m)", step=0.05, format="%.2f"),
                "y0": st.column_config.NumberColumn("y0 (m)", step=0.05, format="%.2f"),
                "Lx": st.column_config.NumberColumn("Length X (m)", min_value=0.3, step=0.1, format="%.2f"),
                "Ly": st.column_config.NumberColumn("Width Y (m)", min_value=0.3, step=0.1, format="%.2f"),
                "depth": st.column_config.NumberColumn("Water depth (m)", min_value=0.0, step=0.1, format="%.2f"),
                "bed_t": st.column_config.NumberColumn("Bed (m)", min_value=0.0, step=0.025, format="%.3f"),
                "shell": st.column_config.NumberColumn("Shell (kN/m²)", min_value=0.0, step=0.1, format="%.2f"),
                "wall_h": st.column_config.NumberColumn("RCC wall h (m)", min_value=0.0, step=0.1, format="%.2f"),
                "wall_t": st.column_config.NumberColumn("RCC wall t (m)", min_value=0.0, step=0.025, format="%.3f"),
                "tray_t": st.column_config.NumberColumn("Support slab (mm)", min_value=100, step=25, format="%d"),
                "upstand_h": st.column_config.NumberColumn("Tray upstand (m)", min_value=0.0, step=0.05,
                                                           format="%.2f"),
                "q_custom": st.column_config.NumberColumn("Custom q (kN/m²)", min_value=0.0, step=0.5,
                                                          format="%.1f"),
            }, key="hl_editor")
        if st.button("✅ Apply changes", type="primary"):
            inv = {v: k for k, v in levels.items()}
            recs = edited.to_dict("records")
            for r in recs:
                r["level"] = inv.get(r["level"], max(levels))
            st.session_state.building = replace(b, heavy_loads=recs)
            st.rerun()

if not items:
    st.stop()


# ------------------------------------------------------------------ analysis
@st.cache_data(show_spinner="Comparing with and without the pool…")
def _assess(js: str):
    bb = Building.from_json(js)
    r1 = _run(js)
    r0 = _run(replace(bb, heavy_loads=[]).to_json())
    return H.assess(bb, r1, r0)


a = _assess(b.to_json())
for w in a["warnings"]:
    st.warning(w)

W = a["W_total"]
q_max = max(w["q"] for w in a["items"])
ll = b.ll_floor
m1, m2, m3, m4 = st.columns(4)
m1.metric("Total weight", f"{W:.0f} kN", f"{W / 9.81:.1f} tonnes", delta_color="off")
m2.metric("Load intensity", f"{q_max:.1f} kN/m²", f"{q_max / ll:.0f} × normal floor live load", delta_color="inverse")
worst = max(a["cols"], key=lambda c: c["pct"])
m3.metric("Worst column increase", f"{worst['pct']:+.0f}%", worst["column"], delta_color="off")
m4.metric("Members to REVISE", f"{a['n_revise_after']}", f"{a['n_revise_after'] - a['n_revise_before']:+d} vs no pool",
          delta_color="inverse")

# ------------------------------------------------------------------ colour plan
fig = go.Figure()
xg, yg = b.x_grid, b.y_grid
for x in xg:
    fig.add_shape(type="line", x0=x, x1=x, y0=0, y1=b.Ly, line=dict(color="#90A4AE", width=3))
for y in yg:
    fig.add_shape(type="line", x0=0, x1=b.Lx, y0=y, y1=y, line=dict(color="#90A4AE", width=3))
for p in a["panels"]:
    i, j = p["i"], p["j"]
    fig.add_shape(type="rect", x0=xg[i], x1=xg[i + 1], y0=yg[j], y1=yg[j + 1], fillcolor="#FFF3E0",
                  line=dict(width=0), layer="below")
for w in a["items"]:
    it = w["item"]
    fig.add_shape(type="rect", x0=it["x0"], x1=it["x0"] + it["Lx"], y0=it["y0"], y1=it["y0"] + it["Ly"],
                  fillcolor="rgba(30,136,229,0.45)", line=dict(color="#0D47A1", width=2))
    fig.add_annotation(x=it["x0"] + it["Lx"] / 2, y=it["y0"] + it["Ly"] / 2, showarrow=False,
                       text=f"<b>{it['name']}</b><br>{w['W']:.0f} kN<br>{w['q']:.1f} kN/m²",
                       font=dict(color="#0D47A1", size=12))
    if it["support"] == H.SUPPORTS[0]:
        ov = H.overlaps(b, it)
        if ov:
            i, j, _ = max(ov, key=lambda t: t[2])
            if it["Lx"] >= it["Ly"]:
                for y in (it["y0"], it["y0"] + it["Ly"]):
                    fig.add_shape(type="line", x0=xg[i], x1=xg[i + 1], y0=y, y1=y,
                                  line=dict(color="#EF6C00", width=4, dash="dash"))
            else:
                for x in (it["x0"], it["x0"] + it["Lx"]):
                    fig.add_shape(type="line", x0=x, x1=x, y0=yg[j], y1=yg[j + 1],
                                  line=dict(color="#EF6C00", width=4, dash="dash"))
cols = a["cols"]
fig.add_trace(go.Scatter(
    x=[c["x"] for c in cols], y=[c["y"] for c in cols], mode="markers+text",
    marker=dict(symbol="square", size=22, color=[c["pct"] for c in cols], colorscale="YlOrRd", cmin=0,
                cmax=max(20, worst["pct"]), line=dict(color="#424242", width=1),
                colorbar=dict(title="Column load<br>increase %")),
    text=[f"<b>{c['column']}</b> {c['pct']:+.0f}%" for c in cols], textposition="bottom right",
    hovertext=[f"{c['column']}: {c['P0']:.0f} → {c['P1']:.0f} kN ({c['pct']:+.0f}%)" for c in cols],
    hoverinfo="text", showlegend=False))
fig.update_layout(height=520, plot_bgcolor="white", title="Blue: pool · orange dashes: secondary beams · colour: column load increase",
                  xaxis=dict(scaleanchor="y", title="X (m)", range=[-0.8, max(b.Lx, 1) + 0.8]),
                  yaxis=dict(title="Y (m)", range=[-0.8, max(b.Ly, 1) + 0.8]), margin=dict(l=20, r=20, t=60, b=20))
st.plotly_chart(fig, width="stretch")

tabs = st.tabs(["⚖️ Weight", "🟦 Support slab & beams", "🏛️ Columns & footings", "📏 Main beams", "✅ Checklist"])

with tabs[0]:
    rows = []
    for w in a["items"]:
        for k, v in w["parts"].items():
            rows.append({"Item": w["item"]["name"], "Part": k, "kN": round(v, 1), "% of total": round(100 * v / w["W"])})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    comp = go.Figure(go.Bar(x=["Roof live load", "Floor live load", "Pool / tank"],
                            y=[b.ll_roof, b.ll_floor, q_max], marker_color=["#90A4AE", "#78909C", "#1E88E5"],
                            text=[f"{b.ll_roof:.1f}", f"{b.ll_floor:.1f}", f"{q_max:.1f}"], textposition="outside"))
    comp.update_layout(height=320, yaxis_title="kN/m²", title="Load intensity compared with normal design loads",
                       plot_bgcolor="white", margin=dict(l=20, r=20, t=50, b=20))
    st.plotly_chart(comp, width="stretch")
    st.dataframe(pd.DataFrame([{k: v for k, v in p.items() if k not in ("i", "j")} for p in a["panels"]]),
                 hide_index=True, width="stretch")
    for w in a["items"]:
        learn_steps(w["steps"], f"Weight calculation — {w['item']['name']}")

with tabs[1]:
    srows = []
    for s in a["slabs"]:
        main = s["bars"].get("short_pos", {})
        srows.append({"Item": s["item"], "Slab": s["panel"], "Support": s["support"],
                      "Given (mm)": int(s["t_given"]),
                      "Required (mm)": int(s["t_required"]) if s["t_required"] else "> 400",
                      "Main steel": f"{main.get('phi', '')}φ @ {main.get('spacing', '')}" if main else "—",
                      "Status with given t": status_badge(s["status_given"])})
    st.dataframe(pd.DataFrame(srows), hide_index=True, width="stretch")
    st.caption("Required = smallest thickness (25 mm steps) that passes bending, shear and deflection "
               "(IS 456 Cl. 23.2.1, used because the water load is permanent). "
               "Put the required value in 'Support slab (mm)' and press Apply.")
    if a["secondary"]:
        st.markdown("**Secondary beams along the long pool edges**")
        st.dataframe(pd.DataFrame([{k: v for k, v in sb.items() if k != "steps"} for sb in a["secondary"]]),
                     hide_index=True, width="stretch")
        learn_steps(a["secondary"][0]["steps"], "Secondary beam calculation")
    for s in a["slabs"]:
        learn_steps(s["steps"], f"Support slab calculation — {s['item']}")

with tabs[2]:
    crow = sorted(a["cols"], key=lambda c: -c["pct"])
    st.dataframe(pd.DataFrame([{
        "Column": c["column"], "Load before (kN)": round(c["P0"]), "Load after (kN)": round(c["P1"]),
        "Increase %": round(c["pct"]), "Column status": status_badge(c["status_after"]),
        "Footing before": c["foot_before"], "Footing after": c["foot_after"],
        "Footing status": status_badge(c["foot_status"])} for c in crow]), hide_index=True, width="stretch")
    st.info(f"Sum of column load increases = {a['dP_total']:.0f} kN for {W:.0f} kN of pool weight "
            "(plus the thicker slab and secondary beams). The beam-to-column transfer uses the bending-equivalent "
            "slab loads, which is about 20–30% on the safe side.")
    if b.survey:
        st.warning("This project has an existing-building survey. Open **Existing building + new floor** — "
                   "its column and footing checks already include the pool load.")
    else:
        st.caption("If the floor below is already built, enter the survey on **Existing building + new floor**: "
                   "the existing columns and footings are then checked with the pool load included.")

with tabs[3]:
    if a["beams"]:
        st.dataframe(pd.DataFrame(a["beams"]).assign(**{
            "Status before": lambda d: d["Status before"].map(status_badge),
            "Status after": lambda d: d["Status after"].map(status_badge)}), hide_index=True, width="stretch")
    else:
        st.success("No main beam moment rises by more than 5%.")

with tabs[4]:
    for t, txt in H.CHECKLIST:
        st.markdown(f"- **{t}** — {txt}")
