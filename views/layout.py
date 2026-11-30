import io
from dataclasses import asdict

import pandas as pd
import streamlit as st
from PIL import Image

from core import layout as L
from ui.state import keep, kv, remembered_upload

st.title("🧩 Layout options (re-plan rooms on the column grid)")
st.caption("The columns stay where they are (they sit on the floor below). Rooms are re-arranged on the grid bays "
           "and the best different arrangements are shown, ranked by Vastu, size, daylight, access and adjacency. "
           "Options are a starting point for the engineer / architect — doors, furniture and looks are yours.")
ss = st.session_state


@st.cache_data(show_spinner="Reading the plan…")
def read_plan(data: bytes, name: str):
    from core.plancheck import load, run_checks
    p = load(data, name)
    r = run_checks(p)
    rooms = [asdict(x) for x in L.rooms_from_plan(p)]
    return rooms, r["grid"], r.get("vastu_pct")


up = remembered_upload("plan_main", st.file_uploader("Floor plan (PDF / DXF) — or use the one from Plan check",
                                                      type=["pdf", "dxf"]))
b = ss.building
cur_vastu = None
if up is not None:
    rooms0, grid, cur_vastu = read_plan(up.getvalue(), up.name)
    src = f"plan **{up.name}**"
    x_sp, y_sp = grid["x_spans"], grid["y_spans"]
else:
    from core.vastu import DEFAULT_ROOMS
    src = "the **Project setup** grid (no plan uploaded)"
    x_sp, y_sp = list(b.x_spans), list(b.y_spans)
    rooms0 = [asdict(L.Room(name=t, type=t, target={"Living": 18, "Kitchen": 9, "Toilet / bath": 4,
                                                     "Staircase": 8}.get(t, 11.0)))
              for t in DEFAULT_ROOMS[0]]
st.info(f"Using {src}. Columns: X spans {', '.join(f'{v:.2f}' for v in x_sp)} m; "
        f"Y spans {', '.join(f'{v:.2f}' for v in y_sp)} m.")

# ------------------------------------------------------------------ inputs
c1, c2, c3, c4 = st.columns(4)
xs_txt = keep("lo_x", c1.text_input("X spans (m)", kv("lo_x", ", ".join(f"{v:.2f}" for v in x_sp)), key="lo_x",
                                    help="Column grid — from the GROUND floor if it is already built."))
ys_txt = keep("lo_y", c2.text_input("Y spans (m)", kv("lo_y", ", ".join(f"{v:.2f}" for v in y_sp)), key="lo_y"))
north = keep("lo_north", c3.number_input("True north (° clockwise from sheet up)", 0, 359,
                                         int(kv("lo_north", kv("pc_north", 0))), key="lo_north"))
_sides = ["Bottom", "Top", "Left", "Right", "None"]
road = keep("lo_road", c4.selectbox("Road side", _sides, index=_sides.index(kv("lo_road", "Bottom")), key="lo_road"))


def spans(t):
    try:
        v = [float(x) for x in t.replace(";", ",").split(",") if x.strip()]
        return v if v and all(x > 0.5 for x in v) else None
    except ValueError:
        return None


xs, ys = spans(xs_txt), spans(ys_txt)
if not xs or not ys:
    st.error("Spans must be numbers > 0.5 m, separated by commas.")
    st.stop()
xg = [0.0]
for v in xs:
    xg.append(xg[-1] + v)
yg = [0.0]
for v in ys:
    yg.append(yg[-1] + v)
bays = [L.bay_name(i, j) for i in range(len(xs)) for j in range(len(ys))]

# room programme (kept across page changes; reset when the source changes)
pkey = f"lo_prog_{up.file_id if up is not None else 'project'}"
if pkey not in ss:
    ss[pkey] = rooms0
    ss.pop("lo_ed", None)
if "lo_ed" not in ss and f"{pkey}_cur" in ss:
    ss[pkey] = ss[f"{pkey}_cur"]
st.subheader("Rooms")
st.caption("Read from the plan — edit freely. **Keep** = stays where it is now (open hall, porch, staircase). "
           "**Open to sky** = rooms beside it get daylight. **Allowed bays** = e.g. toilets only over the toilets "
           f"below (bays: {', '.join(bays)}). Add rows for new rooms.")
df = pd.DataFrame(ss[pkey])
for col, dv in (("allowed", ()), ("window", None), ("open_sky", False), ("exclusive", False)):
    if col not in df:
        df[col] = [dv] * len(df)
df["allowed"] = df["allowed"].apply(lambda v: ", ".join(v) if isinstance(v, (list, tuple)) else (v or ""))
df["window"] = df["window"].apply(lambda v: "Yes" if v is True else "No" if v is False else
                                  (v if v in ("Auto", "Yes", "No") else "Auto"))
df.insert(0, "use", True)
ed = st.data_editor(
    df[["use", "name", "type", "target", "keep", "open_sky", "allowed", "exclusive", "window", "x", "y", "w", "h"]],
    num_rows="dynamic", hide_index=True, width="stretch", key="lo_ed",
    column_config={
        "use": st.column_config.CheckboxColumn("Use", default=True, width="small"),
        "name": st.column_config.TextColumn("Room", width="medium"),
        "type": st.column_config.SelectboxColumn("Type (Vastu rules)", options=L.TYPES[:-1], width="medium"),
        "target": st.column_config.NumberColumn("Target m²", min_value=0.5, step=0.5, format="%.1f"),
        "keep": st.column_config.CheckboxColumn("Keep", default=False, width="small"),
        "open_sky": st.column_config.CheckboxColumn("Open to sky", default=False, width="small"),
        "allowed": st.column_config.TextColumn("Allowed bays", width="small"),
        "exclusive": st.column_config.CheckboxColumn("Reserve bays", default=False, width="small",
                                                     help="Its allowed bays are only for such rooms "
                                                          "(e.g. pool strip)"),
        "window": st.column_config.SelectboxColumn("Needs window", options=["Auto", "Yes", "No"], default="Auto",
                                                   width="small"),
        "x": None, "y": None, "w": None, "h": None,
    })
recs = ed.fillna({"use": True, "name": "", "type": "Bedroom", "target": 10.0, "keep": False, "open_sky": False,
                  "exclusive": False,
                  "allowed": "", "window": "Auto", "x": 0.0, "y": 0.0, "w": 0.0, "h": 0.0}).to_dict("records")
ss[f"{pkey}_cur"] = [{k: v for k, v in r.items() if k != "use"} | {
    "allowed": r["allowed"], "window": r["window"]} for r in recs]
rooms = []
for r in recs:
    if not r["use"] or not str(r["name"]).strip():
        continue
    allowed = tuple(x.strip().upper() for x in str(r["allowed"]).split(",") if x.strip())
    rooms.append(L.Room(name=str(r["name"]), type=r["type"], target=float(r["target"]), keep=bool(r["keep"]),
                        x=float(r["x"]), y=float(r["y"]), w=float(r["w"]), h=float(r["h"]),
                        allowed=allowed, window={"Yes": True, "No": False}.get(r["window"]),
                        open_sky=bool(r["open_sky"]), exclusive=bool(r["exclusive"])))
bad_keep = [r.name for r in rooms if r.keep and (r.w <= 0 or r.h <= 0)]
if bad_keep:
    st.warning(f"Keep is ticked for {', '.join(bad_keep)} but its position is unknown (added by hand) — "
               "untick Keep or it is left out.")
    rooms = [r for r in rooms if r.name not in bad_keep]

with st.expander("🏊 Swimming pool / back strip outside the grid"):
    st.markdown("A pool on the floor must sit on its **own columns** (7–8 t of water). If it is outside the grid "
                "(e.g. a back strip behind the balcony), add that strip as a new row of bays: the columns at its "
                "edge come down to new footings. Then check the support on the **Pool / tank on slab** page.")
    p1, p2, p3, p4 = st.columns(4)
    depth = p1.number_input("Strip depth (m)", 1.5, 6.0, 3.4, 0.1, key="lo_pool_d",
                            help="Yogesh plan: balcony 0.89 m + back strip 8'-3\" (2.51 m) ≈ 3.4 m")
    pw = p2.number_input("Pool length (m)", 1.0, 10.0, 2.8, 0.1, key="lo_pool_w")
    pl = p3.number_input("Pool width (m)", 1.0, 6.0, 1.7, 0.1, key="lo_pool_l")
    side = p4.selectbox("Strip at", ["Top", "Bottom"], key="lo_pool_side",
                        help="Top = back of the sheet (north when north is up)")
    if st.button("➕ Add strip with pool + terrace"):
        pool, ter = L.pool_strip_rooms(xs, ys, depth, pw, pl, side)
        new_ys = (ys + [depth]) if side == "Top" else ([depth] + ys)
        if side == "Bottom":      # existing kept rooms move up by the strip depth
            for r in ss[f"{pkey}_cur"]:
                r["y"] = float(r.get("y") or 0) + depth
        ss.setdefault("_keep", {})["lo_y"] = ", ".join(f"{v:.2f}" for v in new_ys)
        ss.pop("lo_y", None)
        base = [r for r in ss[f"{pkey}_cur"] if r["name"] not in ("Swimming pool", "Back terrace")]
        for rm in (pool, ter):
            d = asdict(rm)
            d["allowed"] = ", ".join(rm.allowed)
            d["window"] = "No"
            base.append(d)
        ss[pkey] = base
        ss[f"{pkey}_cur"] = base
        ss.pop("lo_ed", None)
        st.rerun()

free_area = (xg[-1] * yg[-1]) - sum(r.w * r.h for r in rooms if r.keep)
need = sum(r.target for r in rooms if not r.keep)
m1, m2, m3 = st.columns(3)
m1.metric("Floor area inside grid", f"{xg[-1] * yg[-1]:.1f} m²")
m2.metric("Free for re-planning", f"{free_area:.1f} m²")
m3.metric("Rooms ask for", f"{need:.1f} m²", f"{need - free_area:+.1f} m²", delta_color="inverse")
if need > free_area * 1.02:
    st.warning("The rooms ask for more area than is free — every option will shrink some rooms. "
               "Reduce some targets or drop a room.")

with st.expander("⚖️ Priorities and search"):
    w1, w2, w3, w4, w5 = st.columns(5)
    Wt = L.Weights(
        vastu=keep("lo_wv", w1.slider("Vastu", 0.0, 3.0, kv("lo_wv", 1.0), 0.1, key="lo_wv")),
        size=keep("lo_ws", w2.slider("Room size", 0.0, 3.0, kv("lo_ws", 1.0), 0.1, key="lo_ws")),
        window=keep("lo_ww", w3.slider("Daylight", 0.0, 3.0, kv("lo_ww", 1.5), 0.1, key="lo_ww")),
        access=keep("lo_wa", w4.slider("Access", 0.0, 3.0, kv("lo_wa", 1.5), 0.1, key="lo_wa")),
        adjacency=keep("lo_wj", w5.slider("Adjacency", 0.0, 3.0, kv("lo_wj", 0.8), 0.1, key="lo_wj")))
    s1, s2, s3 = st.columns(3)
    n_opt = keep("lo_n", s1.slider("Options to show", 2, 6, kv("lo_n", 4), key="lo_n"))
    effort = keep("lo_eff", s2.select_slider("Search effort", ["Quick", "Normal", "Thorough"],
                                             kv("lo_eff", "Normal"), key="lo_eff"))
    blocked = keep("lo_blk", s3.multiselect("Sides with NO windows (neighbour wall, staircase)",
                                            ["N", "S", "E", "W"], kv("lo_blk", []), key="lo_blk",
                                            help="Sides of the grid, after the north angle is ignored: "
                                                 "N = top, S = bottom, E = right, W = left of the sheet."))
tries, steps = {"Quick": (700, 60), "Normal": (2500, 150), "Thorough": (6000, 300)}[effort]

sig = repr((xs, ys, north, [asdict(r) for r in rooms], asdict(Wt), n_opt, effort, blocked))
if st.button("🧩 Generate layout options", type="primary") or (ss.get("lo_sig") == sig and "lo_res" in ss):
    if ss.get("lo_sig") != sig:
        with st.spinner("Trying thousands of arrangements…"):
            ss["lo_res"] = L.generate(xg, yg, rooms, north=north, n_options=n_opt, tries=tries,
                                      climb_steps=steps, W=Wt, blocked=tuple(blocked))
            ss["lo_sig"] = sig
else:
    if "lo_res" in ss:
        st.info("Inputs changed — press **Generate layout options** again.")
    st.stop()

res = ss["lo_res"]
for n in res["notes"]:
    st.warning(n)
opts = res["options"]
if not opts:
    st.error("No arrangement satisfies the hard rules (sizes, kept rooms, allowed bays). Relax a target or an "
             "allowed-bay rule.")
    st.stop()

summary = pd.DataFrame([{
    "Option": f"Option {k + 1}", "Vastu %": round(o["vastu_pct"]),
    "Sizes OK": f"{o['size_ok']}/{o['n']}", "Daylight OK": f"{o['window_ok']}/{o['n']}",
    "No direct access": ", ".join(o["access_fail"]) or "—", "Wishes met": len(o["adjacency"]),
    "Spare / passage m²": round(o["spare"], 1)} for k, o in enumerate(opts)])
st.subheader("Options")
if cur_vastu is not None:
    st.caption(f"Current plan: Vastu {cur_vastu:.0f}% (from Plan check). Searched {res['tried']:,} arrangements.")
st.dataframe(summary, hide_index=True, width="stretch")

road_side = None if road == "None" else road
imgs = [L.draw(o, xg, yg, f"Option {k + 1} – Vastu {o['vastu_pct']:.0f}%", north, road_side or "")
        for k, o in enumerate(opts)]
tabs = st.tabs([f"Option {k + 1}" for k in range(len(opts))] + ["🖼️ All options"])
for k, (o, png) in enumerate(zip(opts, imgs)):
    with tabs[k]:
        a, bcol = st.columns([3, 2])
        a.image(png, width="stretch")
        a.download_button("⬇️ This option (PNG)", png, f"layout_option_{k + 1}.png", "image/png",
                          key=f"lo_dl_{k}")
        with bcol:
            st.markdown("**Wishes met:** " + (", ".join(o["adjacency"]) or "—"))
            if o["access_fail"]:
                st.warning("No direct door to a living / lobby space: " + ", ".join(o["access_fail"]))
            t = pd.DataFrame(o["rows"])[["Room", "Size (m)", "Area (m²)", "Target (m²)", "Zone", "Vastu",
                                         "Size OK", "Outside wall", "Bays"]]
            t = t.rename(columns={"Outside wall": "Daylight from"})
            st.dataframe(t, hide_index=True, width="stretch")
with tabs[-1]:
    ims = [Image.open(io.BytesIO(p)).convert("RGB") for p in imgs]
    w, h = ims[0].size
    cols = 2 if len(ims) > 2 else len(ims)
    rows_n = (len(ims) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * w + (cols - 1) * 20, rows_n * h + (rows_n - 1) * 20), "white")
    for k, im in enumerate(ims):
        sheet.paste(im, ((k % cols) * (w + 20), (k // cols) * (h + 20)))
    buf = io.BytesIO()
    sheet.save(buf, "PNG")
    st.image(buf.getvalue(), width="stretch")
    st.download_button("⬇️ All options on one sheet (PNG)", buf.getvalue(), "layout_options.png", "image/png")

st.caption("Vastu zones use the same rules as the Vastu page (3×3 mandala, Brahmasthan in the centre). Sizes use "
           "NBC 2016 Part 3 minimums — check local bye-laws. Columns never move; spans stay as given.")
