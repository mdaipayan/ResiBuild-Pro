from dataclasses import replace

import pandas as pd
import streamlit as st

from core.plancheck import load, markup, run_checks

st.title("🔎 Plan check — upload a drawing")
st.markdown(
    "Upload a floor plan exported from AutoCAD as **PDF** (vector, not scanned) or **DXF**. ResiBuild reads the text "
    "and linework, finds the columns, rooms, doors and windows, calibrates the scale from the dimension lines, and "
    "checks the column grid, room sizes, ventilation, opening schedule, spelling and Vastu. Optionally upload the "
    "floor **below** to find floating columns.")
st.caption("Works best when columns are drawn as crossed squares, rooms are labelled 'NAME' with 'W M X H M' below, "
           "and openings carry tags (D, D1, W, V …) with an opening schedule. Scanned or hand-drawn plans cannot be "
           "read — they need the AI review (planned).")

c1, c2 = st.columns(2)
up = c1.file_uploader("Floor plan to check (PDF / DXF)", type=["pdf", "dxf"])
low = c2.file_uploader("Floor below, optional (PDF / DXF) — for floating columns", type=["pdf", "dxf"])
with st.expander("Options"):
    o1, o2, o3 = st.columns(3)
    north = o1.slider("True north (° clockwise from 'up' on the sheet)", 0, 359, 0)
    sc_txt = o2.text_input("Scale override (leave empty = automatic)", "",
                           help="e.g. 1:100, or drawing units per metre. Automatic uses the dimension lines.")
    dxf_units = o3.selectbox("DXF drawing units", ["millimetres", "metres", "centimetres", "feet", "inches"])


def parse_override(s):
    s = s.strip()
    if not s:
        return None
    if ":" in s:
        try:
            return 72 / 25.4 * 1000 / float(s.split(":")[1])
        except ValueError:
            return None
    try:
        return float(s)
    except ValueError:
        return None


UNITS = {"millimetres": 1000.0, "metres": 1.0, "centimetres": 100.0, "feet": 1 / 0.3048, "inches": 1 / 0.0254}


@st.cache_data(show_spinner="Reading the drawing…")
def analyse(data, name, low_data, low_name, north, override, units):
    plan = load(data, name, override, units)
    lower = load(low_data, low_name, None, units) if low_data else None
    res = run_checks(plan, lower, north)
    return plan, res, markup(plan, res["findings"])


if up is None:
    st.info("Upload a plan to start.")
    st.stop()

plan, res, png = analyse(up.getvalue(), up.name, low.getvalue() if low else None, low.name if low else None,
                         north, parse_override(sc_txt), UNITS[dxf_units])
F = res["findings"]
sev = pd.Series([f["sev"] for f in F]).value_counts()
m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Scale", f"{plan.upm:.2f} units/m", f"from {len(plan.support)} dimension(s)" if plan.support and
          plan.support[0][0].isdigit() else plan.support[0] if plan.support else "", delta_color="off")
m2.metric("Columns found", len(plan.columns))
m3.metric("Rooms found", len(plan.rooms))
m4.metric("High / medium", f"{sev.get('high', 0)} / {sev.get('medium', 0)}")
m5.metric("Vastu", f"{res['vastu_pct']:.0f} %" if res["vastu_pct"] is not None else "—")
if plan.support and plan.support[0][0].isdigit():
    st.caption("Scale confirmed by: " + ", ".join(plan.support))
else:
    st.warning("Scale could not be confirmed from dimension lines — check it, or enter it under Options.")

c1, c2 = st.columns([3, 2])
with c1:
    st.image(png, caption="Green boxes = columns found. Red = structure, orange = ventilation / size, "
                          "blue = drawing, purple = Vastu.", width="stretch")
    st.download_button("⬇️ Marked-up plan (PNG)", png, f"{up.name.rsplit('.', 1)[0]}_checked.png", "image/png")
with c2:
    cats = sorted({f["cat"] for f in F})
    pick = st.multiselect("Show", cats, default=cats)
    icon = {"high": "🔴", "medium": "🟠", "low": "🔵", "info": "⚪"}
    for f in F:
        if f["cat"] in pick:
            st.markdown(f"**{f['no']}.** {icon[f['sev']]} *{f['cat']}* — {f['msg']}")

t1, t2, t3, t4 = st.tabs(["🏗️ Grid → structural design", "🚪 Rooms & openings", "🪔 Vastu", "📄 Findings table"])
with t1:
    g = res["grid"]
    if g["x_spans"] and g["y_spans"]:
        st.markdown(f"Regular column grid for design (stray / offset columns merged into the main lines): "
                    f"**X spans {g['x_spans']} m**, **Y spans {g['y_spans']} m**.")
        k1, k2, k3 = st.columns(3)
        n = k1.number_input("Storeys (G = 1, G+1 = 2 …)", 1, 3, 2)
        fh = k2.number_input("Floor-to-floor height (m)", 2.7, 4.5, 3.0, 0.05)
        if k3.button("➡️ Use this grid in Project setup", type="primary", width="stretch"):
            b = st.session_state.building
            st.session_state.building = replace(b, x_spans=list(g["x_spans"]), y_spans=list(g["y_spans"]),
                                                n_storeys=int(n), floor_height=float(fh), beam_groups={}, col_groups={},
                                                name=up.name.rsplit(".", 1)[0])
            st.success("Grid sent. Open the design pages — every member is designed for this grid.")
        st.caption("The regular grid ignores the offsets listed in the findings; resolve those on the drawing first.")
    else:
        st.info("Not enough columns recognised to build a grid.")
with t2:
    if plan.rooms:
        st.dataframe(pd.DataFrame([{"Room": r["name"], "Type": r.get("type"), "W (m)": r["w"], "H (m)": r["h"],
                                    "Area (m²)": round(r["area"], 2), "Windows / vents": ", ".join(r.get("windows", []))}
                                   for r in plan.rooms]), hide_index=True, width="stretch")
    if plan.schedule:
        cnt = pd.Series([t["t"] for t in plan.tags]).value_counts()
        st.dataframe(pd.DataFrame([{"Tag": k, "Size (m)": f"{v['length']} × {v['height']}", "Description": v["desc"],
                                    "Schedule": v["count"], "On plan": int(cnt.get(k, 0)),
                                    "Match": "✅" if v["count"] == cnt.get(k, 0) else "❌"}
                                   for k, v in plan.schedule.items()]), hide_index=True, width="stretch")
with t3:
    if res["vastu"]:
        st.dataframe(pd.DataFrame(res["vastu"]), hide_index=True, width="stretch")
        st.caption("Zones from the room-label positions over the column footprint; set true north under Options. "
                   "Traditional guidelines only.")
with t4:
    df = pd.DataFrame([{k: f[k] for k in ("no", "sev", "cat", "msg")} for f in F])
    st.dataframe(df, hide_index=True, width="stretch")
    st.download_button("⬇️ Findings (CSV)", df.to_csv(index=False), "plan_findings.csv", "text/csv")
st.info("Automatic reading is heuristic — every finding is a prompt for an engineer to look at the drawing, not a "
        "certificate. Clause values (NBC room sizes, 1/10 window rule, ventilator 0.37 m²) should be checked against "
        "your local bye-laws.")
