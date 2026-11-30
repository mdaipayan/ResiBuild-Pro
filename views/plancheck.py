from dataclasses import replace

import pandas as pd
import streamlit as st

from core.plancheck import load, markup, run_checks
from ui.state import forget_upload, keep, kv, remembered_upload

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
up = remembered_upload("plan_main", c1.file_uploader("Floor plan to check (PDF / DXF)", type=["pdf", "dxf"]))
low = remembered_upload("plan_low", c2.file_uploader("Floor below, optional (PDF / DXF) — for floating columns",
                                                     type=["pdf", "dxf"]))
if up is not None and not hasattr(up, "size"):
    k1, k2 = c1.columns([3, 1])
    k1.caption(f"📎 Using the plan uploaded earlier: **{up.name}**")
    if k2.button("✖ Clear", key="pc_clear_main"):
        forget_upload("plan_main")
        st.rerun()
if low is not None and not hasattr(low, "size"):
    k1, k2 = c2.columns([3, 1])
    k1.caption(f"📎 Using the lower-floor plan uploaded earlier: **{low.name}**")
    if k2.button("✖ Clear", key="pc_clear_low"):
        forget_upload("plan_low")
        st.rerun()
with st.expander("Options"):
    o1, o2, o3 = st.columns(3)
    north = keep("pc_north", o1.slider("True north (° clockwise from 'up' on the sheet)", 0, 359,
                                       kv("pc_north", 0), key="pc_north"))
    sc_txt = keep("pc_scale", o2.text_input("Scale override (leave empty = automatic)", kv("pc_scale", ""),
                                            key="pc_scale",
                                            help="e.g. 1:100, or drawing units per metre. Automatic uses the "
                                                 "dimension lines."))
    _units = ["millimetres", "metres", "centimetres", "feet", "inches"]
    dxf_units = keep("pc_units", o3.selectbox("DXF drawing units", _units,
                                              index=_units.index(kv("pc_units", "millimetres")), key="pc_units"))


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

t1, t2, t3, t4, t5 = st.tabs(["🏗️ Grid → structural design", "🚪 Rooms & openings", "🪔 Vastu", "📄 Findings table",
                              "📨 Client sheet (editable)"])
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
with t5:
    import io as _io
    from PIL import Image as _Image
    from core import clientsheet as CS

    st.markdown("Make a **simple marked plan + WhatsApp message** for the client. The technical findings are "
                "grouped into a few plain points; edit anything, add your own points, then download.")
    page_size = _Image.open(_io.BytesIO(plan.raw.png)).size
    h1, h2, h3 = st.columns([1, 2, 2])
    _langs = ["Hinglish", "English"]
    lang = keep("cs_lang", h1.radio("Language", _langs, index=_langs.index(kv("cs_lang", "Hinglish")),
                                    horizontal=False, key="cs_lang"))
    client = keep("cs_client", h2.text_input("Client name", kv("cs_client", "Yogesh bhau" if "YOGESH" in
                                                              up.name.upper() else "Sir"), key="cs_client"))
    skey = f"cs_{up.file_id}_{lang}"
    if h3.button("🔄 Rebuild points from findings", width="stretch") or skey not in st.session_state:
        st.session_state[skey] = CS.build_points(plan, F, lang, page_size)
        for k_ in (skey + "_msg", f"{skey}_cur", f"{skey}_ed"):
            st.session_state.pop(k_, None)
    hi = lang == "Hinglish"
    _k = f"{skey}_title"
    t_title = keep(_k, st.text_input("Sheet title", kv(_k, f"{client} – plan me mile points" if hi else
                                                       f"{client} – points found in the plan"), key=_k))
    g1, g2 = st.columns(2)
    _k = f"{skey}_sub"
    t_sub = keep(_k, g1.text_input("Subtitle", kv(_k, f"({up.name.rsplit('.', 1)[0]})"), key=_k))
    _k = f"{skey}_foot"
    t_foot = keep(_k, g2.text_input("Note at the bottom", kv(_k,
                                    "Sabse pehle: GF ka plan, footing size/gehrai aur site visit – uske baad hi final "
                                    "column layout aur Vastu layout banega." if hi else
                                    "First: ground-floor plan, footing size/depth and a site visit — then the final "
                                    "column and Vastu layout."), key=_k))

    import datetime as _dt
    with st.expander("✍️ Name tag, date and reference", expanded=True):
        n1, n2 = st.columns(2)
        from core.engineer import name_tag, profile as _prof
        _p = _prof()
        eng = keep("cs_eng", n1.text_input("Your name / title", kv("cs_eng", name_tag(_p)), key="cs_eng"))
        contact = keep("cs_contact", n2.text_input(
            "Contact (optional)", kv("cs_contact", " | ".join(x for x in (_p["phone"], _p["email"]) if x)),
            key="cs_contact"))
        n3, n4, n5 = st.columns([1, 1, 2])
        _k = f"{skey}_ref"
        ref = keep(_k, n3.text_input("Reference no.", kv(_k, f"DM/{_dt.date.today().year}/001-R0"), key=_k,
                                     help="Keep the same number on the invoice; change R0 → R1 for each revised "
                                          "sheet."))
        _k = f"{skey}_date"
        dt = keep(_k, n4.date_input("Date", kv(_k, _dt.date.today()), key=_k, format="DD/MM/YYYY"))
        _k = f"{skey}_stamp"
        stamp = keep(_k, n5.text_input("Stamp line", kv(_k, "Preliminary review – not for construction"), key=_k))
    qa1, qa2 = st.columns([3, 1])
    extra = qa1.selectbox("➕ Quick add a point the reader cannot see (pool, tank, …)", list(CS.EXTRA),
                          key=f"{skey}_extra")
    if qa2.button("Add point", width="stretch"):
        base = st.session_state.get(f"{skey}_cur", st.session_state[skey])
        nxt = max([int(p.get("no") or 0) for p in base] + [0]) + 1
        st.session_state[skey] = base + [CS.extra_point(extra, lang, nxt)]
        st.session_state[f"{skey}_cur"] = st.session_state[skey]
        st.session_state.pop(f"{skey}_ed", None)
        st.session_state.pop(skey + "_msg", None)
        st.rerun()
    st.caption("A new point appears at the centre of the page (50,50). Switch on the position grid and type "
               "its real position, e.g. `32,22`.")
    st.markdown("**Points** — tick *Show* to include. Markers are positions in % of the page: `x,y; x,y` "
                "(switch on the position grid to read them). Add a row for your own point (e.g. the swimming pool).")
    if f"{skey}_ed" not in st.session_state and f"{skey}_cur" in st.session_state:
        st.session_state[skey] = st.session_state[f"{skey}_cur"]      # back from another page: keep table edits
    edited = st.data_editor(
        pd.DataFrame(st.session_state[skey]), num_rows="dynamic", hide_index=True, width="stretch",
        key=f"{skey}_ed",
        column_config={
            "include": st.column_config.CheckboxColumn("Show", default=True, width="small"),
            "no": st.column_config.NumberColumn("No.", min_value=0.5, step=0.5, width="small",
                                             help="Order of the point. Type 6.5 to put it between 6 and 7."),
            "colour": st.column_config.SelectboxColumn("Colour", options=list(CS.COLOURS), default="Blue",
                                                       width="small"),
            "title": st.column_config.TextColumn("Title", width="medium"),
            "text": st.column_config.TextColumn("Text", width="large"),
            "markers": st.column_config.TextColumn("Markers (x,y %)", width="medium"),
        })
    pts = [r for r in edited.fillna({"include": True, "no": 0, "colour": "Blue", "title": "", "text": "",
                                     "markers": ""}).to_dict("records")]
    for k, r in enumerate(pts, 1):
        r["no"] = int(r["no"]) if r["no"] else k
    st.session_state[f"{skey}_cur"] = pts          # keeps table edits when a quick-add point is added
    _k = f"{skey}_renum"
    renum = keep(_k, st.toggle("Auto-number shown points 1, 2, 3 … in No. order (hidden points leave no gap)",
                               kv(_k, True), key=_k))
    pts = CS.ordered(pts, renum)                   # legend, markers and message all follow this order

    with st.expander("📍 Place a marker by clicking on the plan", expanded=False):
        import plotly.graph_objects as _go
        opts = {f"{p['no']} – {p['title']}": p["no"] for p in pts}
        if opts:
            c_a, c_b = st.columns([3, 2])
            which = c_a.selectbox("Point", list(opts), key=f"{skey}_pick")
            mode = c_b.radio("Click will", ["Move marker here", "Add another marker"], horizontal=True,
                             key=f"{skey}_mode")
            small = _Image.open(_io.BytesIO(plan.raw.png)).convert("RGB")
            small.thumbnail((1100, 1100))
            fig = _go.Figure()
            fig.add_layout_image(dict(source=small, xref="x", yref="y", x=0, y=0, sizex=100, sizey=100,
                                      sizing="stretch", layer="below"))
            gx = [i / 1.0 for i in range(0, 101) for _ in range(0, 101)]
            gy = [j / 1.0 for _ in range(0, 101) for j in range(0, 101)]
            fig.add_trace(_go.Scattergl(x=gx, y=gy, mode="markers", hoverinfo="x+y", name="click",
                                        marker=dict(size=9, color="rgba(0,0,0,0)"), showlegend=False,
                                        selected=dict(marker=dict(color="rgba(0,0,0,0)")),
                                        unselected=dict(marker=dict(opacity=0))))
            for p in pts:
                ms = CS.parse_markers(p.get("markers"))
                if ms:
                    fig.add_trace(_go.Scatter(
                        x=[m[0] for m in ms], y=[m[1] for m in ms], mode="markers+text", showlegend=False,
                        marker=dict(size=22, color=CS.COLOURS.get(p.get("colour"), "#455A64"),
                                    line=dict(color="white", width=2)),
                        text=[str(p["no"])] * len(ms), textfont=dict(color="white", size=12), hoverinfo="skip",
                        unselected=dict(marker=dict(opacity=1), textfont=dict(color="white"))))
            fig.update_xaxes(range=[0, 100], visible=False, constrain="domain")
            fig.update_yaxes(range=[100, 0], visible=False, scaleanchor="x",
                             scaleratio=small.height / small.width)
            fig.update_layout(height=int(760 * small.height / small.width) if small.width else 700,
                              margin=dict(l=0, r=0, t=0, b=0), dragmode=False, clickmode="event+select",
                              plot_bgcolor="white")
            ev = st.plotly_chart(fig, on_select="rerun", selection_mode="points", key=f"{skey}_click",
                                 config={"displayModeBar": False}, width="stretch")
            sel = (ev or {}).get("selection", {}).get("points", []) if isinstance(ev, dict) else \
                getattr(getattr(ev, "selection", None), "points", []) or []
            if sel:
                pt = sel[0]
                x, y = float(pt["x"]), float(pt["y"])
                sig = (which, round(x, 1), round(y, 1), mode)
                if st.session_state.get(f"{skey}_lastclick") != sig:
                    st.session_state[f"{skey}_lastclick"] = sig
                    base = st.session_state.get(f"{skey}_cur", st.session_state[skey])
                    # pts are renumbered; map the shown number back to the row by title
                    title = which.split(" – ", 1)[1]
                    for row in base:
                        if row.get("title") == title:
                            row["markers"] = (f"{row['markers']}; {x:.1f},{y:.1f}"
                                              if mode.startswith("Add") and str(row.get("markers") or "").strip()
                                              else f"{x:.1f},{y:.1f}")
                            break
                    st.session_state[skey] = base
                    st.session_state[f"{skey}_cur"] = base
                    st.session_state.pop(f"{skey}_ed", None)
                    st.rerun()
            st.caption("Choose the point, then click on the plan. 'Move' puts the marker there; 'Add another' keeps "
                       "the old ones (e.g. two columns with the same problem).")
    v1, v2, v3 = st.columns(3)
    _k = f"{skey}_grid"
    grid = keep(_k, v1.toggle("Show position grid (preview only)", kv(_k, False), key=_k))
    _k = f"{skey}_tb"
    hide_tb = keep(_k, v2.slider("Cut off bottom of page (title block), %", 0, 40, kv(_k, 0), key=_k))
    _k = f"{skey}_auto"
    auto = keep(_k, v3.toggle("Auto crop to drawing", kv(_k, True), key=_k))
    crop = None
    if not auto:
        cc1, cc2 = st.columns(2)
        _k = f"{skey}_lr"
        lr = keep(_k, cc1.slider("Keep left–right (%)", 0, 100, kv(_k, (0, 100)), key=_k))
        _k = f"{skey}_tbk"
        tb = keep(_k, cc2.slider("Keep top–bottom (%)", 0, 100, kv(_k, (0, 100)), key=_k))
        crop = (lr[0], tb[0], lr[1], tb[1])
    header = {"title": t_title, "subtitle": t_sub, "footer": t_foot, "engineer": eng, "contact": contact,
              "ref": ref, "date": dt.strftime("%d/%m/%Y"), "stamp": stamp}
    preview = CS.render(plan.raw.png, pts, header, crop, grid, hide_tb)
    st.image(preview, width="stretch")
    final = preview if not grid else CS.render(plan.raw.png, pts, header, crop, False, hide_tb)
    dl1, dl2 = st.columns(2)
    dl1.download_button("⬇️ Download client sheet (PNG – for WhatsApp)", final,
                        f"{up.name.rsplit('.', 1)[0]}_client_points.png", "image/png", type="primary", width="stretch")
    dl2.download_button("⬇️ Download client sheet (PDF – for print / record)", CS.to_pdf(final),
                        f"{up.name.rsplit('.', 1)[0]}_client_points.pdf", "application/pdf", width="stretch")

    st.markdown("**WhatsApp message**")
    mkey = skey + "_msg"
    auto_msg = CS.message(pts, client, lang, sign={"engineer": eng.split(",")[0], "ref": ref})
    if mkey not in st.session_state and mkey in st.session_state.get("_keep", {}):
        st.session_state[mkey] = st.session_state["_keep"][mkey]       # restore after a page change
    last = st.session_state.get(mkey + "_auto")
    untouched = mkey not in st.session_state or st.session_state[mkey] == last
    if st.button("🔄 Rebuild message from the points") or untouched:
        st.session_state[mkey] = auto_msg
    st.session_state[mkey + "_auto"] = auto_msg
    st.caption("The message follows the points automatically until you type in it; then use Rebuild to reset it.")
    msg = keep(mkey, st.text_area("Edit the message", key=mkey, height=260))
    st.code(msg, language=None)
    st.caption("Copy with the icon at the top-right of the box above, or download it.")
    st.download_button("⬇️ Message (.txt)", msg, "message.txt", "text/plain")
st.info("Automatic reading is heuristic — every finding is a prompt for an engineer to look at the drawing, not a "
        "certificate. Clause values (NBC room sizes, 1/10 window rule, ventilator 0.37 m²) should be checked against "
        "your local bye-laws.")
