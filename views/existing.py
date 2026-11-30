from dataclasses import replace

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core.estimate import boq
from core.existing import KNOWLEDGE, assess_all, survey_of, test_plan
from ui.state import quantities

st.title("🏚️ Existing building — can we add a floor?")
b = st.session_state.building
st.markdown(
    "Use this when there are **no drawings or design records**. Enter the building as measured on site "
    "(**Project setup** = measured grid, storeys and member sizes) and the survey results below. ResiBuild checks "
    "every existing column, beam, slab and footing with its scanned bars and the knowledge-reduced strengths, for "
    "four options, and designs the strengthening.")
st.warning("A DCR (demand / capacity) above 1.0 means the member does **not meet the code safety margin** at the "
           "reduced (knowledge-factored) strengths — not that it is about to collapse. Decisions must be signed by a "
           "licensed structural engineer on the basis of real tests.")

sv = survey_of(b)
with st.form("survey"):
    st.subheader("1 · Survey results")
    c1, c2, c3, c4 = st.columns(4)
    kn = c1.selectbox("Knowledge level", list(KNOWLEDGE), index=list(KNOWLEDGE).index(sv["knowledge"]),
                      help="Confidence factor divides existing strengths: 1.35 / 1.20 / 1.00 (Eurocode 8-3 idea)")
    fck = c2.number_input("In-situ concrete strength (cube, N/mm²)", 8.0, 50.0, float(sv["fck_insitu"]), 0.5,
                          help="From cores (IS 516 Part 4) used to calibrate rebound hammer + UPV (IS 516 Part 5)")
    fy = c3.selectbox("Steel grade", [250.0, 415.0, 500.0], index=[250.0, 415.0, 500.0].index(float(sv["fy"])),
                      help="From a bar sample, or by age: plain mild steel (Fe 250) in old houses")
    cor = c4.number_input("Bar area lost to corrosion (%)", 0.0, 50.0, float(sv["corrosion"]), 1.0)
    c5, c6, c7, c8 = st.columns(4)
    eqf = c5.number_input("Earthquake factor for evaluation", 0.5, 1.0, float(sv["eq_factor"]), 0.05,
                          help="1.0 = full IS 1893 design force (conservative). IS 15988 allows modified forces "
                               "for existing buildings — check the clause before reducing.")
    nfh = c6.number_input("New floor height (m)", 2.7, 4.0, float(sv["new_floor_h"]), 0.1)
    lrd = c7.number_input("Light storey roof DL (kN/m²)", 0.2, 2.0, float(sv["light_roof_dl"]), 0.05,
                          help="Sheets + purlins + trusses + steel columns")
    lpt = c8.number_input("Light partitions on old roof (kN/m²)", 0.0, 3.0, float(sv["light_partition"]), 0.25,
                          help="AAC / dry walls of the new storey, as an area load")

    st.markdown("**Columns — scanned bars**")
    cdf = pd.DataFrame([{"Type": t, "Bars (nos)": v["n"], "Bar φ (mm)": v["phi"], "Tie φ (mm)": v["tie_phi"],
                         "Tie spacing (mm)": v["tie_s"]} for t, v in sv["cols"].items()])
    cdf = st.data_editor(cdf, hide_index=True, width="stretch", disabled=["Type"], key="ex_cols")
    st.markdown("**Beams — scanned bars**")
    bdf = pd.DataFrame([{"Group": g, "Top bars": v["top_n"], "Top φ": v["top_phi"], "Bottom bars": v["bot_n"],
                         "Bottom φ": v["bot_phi"], "Stirrup φ": v["st_phi"], "Stirrup spacing": v["st_s"]}
                        for g, v in sv["beams"].items()])
    bdf = st.data_editor(bdf, hide_index=True, width="stretch", disabled=["Group"], key="ex_beams")
    s1, s2 = st.columns(2)
    sphi = s1.number_input("Slab bar φ (mm)", 6, 12, int(sv["slab"]["phi"]))
    ss = s2.number_input("Slab bar spacing (mm)", 75, 300, int(sv["slab"]["s"]), 5)
    st.markdown("**Footings — from trial pits** (L along X)")
    fdf = pd.DataFrame([{"Type": t, "L (m)": v["L"], "B (m)": v["B"], "D (m)": v["D"], "Bar φ": v["phi"],
                         "Bar spacing": v["s"]} for t, v in sv["footings"].items()])
    fdf = st.data_editor(fdf, hide_index=True, width="stretch", disabled=["Type"], key="ex_ftg")
    with st.expander("Rates (illustrative — replace with local rates)"):
        r = sv["rates"]
        r1, r2, r3, r4 = st.columns(4)
        rcc = r1.number_input("New RCC storey (₹/m², 0 = from BOQ)", 0.0, 60000.0, float(r["rcc_storey"]), 500.0)
        sf = r2.number_input("Steel storey cost / RCC storey", 0.3, 1.5, float(r["steel_storey_factor"]), 0.05)
        inf = r3.number_input("Independent frame / RCC storey", 1.0, 2.5, float(r["independent_factor"]), 0.05)
        jm3 = r4.number_input("Column jacket (₹/m³ concrete)", 5000.0, 80000.0, float(r["jacket_m3"]), 1000.0)
        r5, r6, r7, r8 = st.columns(4)
        fm3 = r5.number_input("Footing enlargement (₹/m³)", 4000.0, 40000.0, float(r["footing_m3"]), 500.0)
        bm = r6.number_input("Beam strengthening (₹/m)", 1000.0, 30000.0, float(r["beam_strengthen_m"]), 500.0)
        sm2 = r7.number_input("Slab FRP / steel joists (₹/m²)", 1000.0, 20000.0, float(r["slab_frp_m2"]), 500.0)
        ank = r8.number_input("Shear connector / anchor (₹ each)", 50.0, 2000.0, float(r["anchor_each"]), 50.0)
    ok = st.form_submit_button("🔍 Assess all options", type="primary", width="stretch")

if ok:
    new = {"knowledge": kn, "fck_insitu": fck, "fy": fy, "corrosion": cor, "eq_factor": eqf, "new_floor_h": nfh,
           "light_roof_dl": lrd, "light_partition": lpt,
           "cols": {r_["Type"]: {"n": int(r_["Bars (nos)"]), "phi": float(r_["Bar φ (mm)"]),
                                 "tie_phi": float(r_["Tie φ (mm)"]), "tie_s": float(r_["Tie spacing (mm)"])}
                    for _, r_ in cdf.iterrows()},
           "beams": {r_["Group"]: {"top_n": int(r_["Top bars"]), "top_phi": float(r_["Top φ"]),
                                   "bot_n": int(r_["Bottom bars"]), "bot_phi": float(r_["Bottom φ"]),
                                   "st_phi": float(r_["Stirrup φ"]), "st_s": float(r_["Stirrup spacing"])}
                     for _, r_ in bdf.iterrows()},
           "slab": {"phi": float(sphi), "s": float(ss)},
           "footings": {r_["Type"]: {"L": float(r_["L (m)"]), "B": float(r_["B (m)"]), "D": float(r_["D (m)"]),
                                     "phi": float(r_["Bar φ"]), "s": float(r_["Bar spacing"])} for _, r_ in fdf.iterrows()},
           "rates": {"rcc_storey": rcc, "steel_storey_factor": sf, "independent_factor": inf, "jacket_m3": jm3,
                     "steel_kg": sv["rates"]["steel_kg"], "anchor_each": ank, "footing_m3": fm3,
                     "beam_strengthen_m": bm, "slab_frp_m2": sm2}}
    bad = [t for t, v in new["cols"].items() if v["n"] < 4 or v["n"] % 2]
    if bad:
        st.error(f"Column bars must be an even number ≥ 4 ({', '.join(bad)}).")
    else:
        st.session_state.building = replace(b, survey=new)
        st.rerun()

# RCC storey rate from this project's BOQ (civil works per m² built-up)
q = quantities()
df = boq(q, {k: tuple(v) for k, v in st.session_state.rates.items()}, st.session_state.extras, fck=b.fck)
rate_auto = df["Amount (₹)"].sum() / (b.plinth_area * b.n_storeys)


@st.cache_data(show_spinner="Checking every existing member for four options…")
def run(bjson, rate):
    from core.model import Building
    return assess_all(Building.from_json(bjson), rate)


A = run(b.to_json(), rate_auto)
opts = A["options"]
st.caption(f"Existing: G+{b.n_storeys-1}, {b.n_columns} columns. Strengths used: concrete {A['survey']['fck_insitu']:.1f}"
           f"/{A['CF']:.2f} = {opts['A']['chk']['fck_e']:.1f} N/mm², steel {A['survey']['fy']:.0f}/{A['CF']:.2f} = "
           f"{opts['A']['chk']['fy_e']:.0f} N/mm². RCC storey rate ₹ {A['rcc_rate']:,.0f}/m²"
           + (" (from this project's BOQ)" if not A["survey"]["rates"]["rcc_storey"] else "") + ".")

# ---------------- comparison ----------------
st.subheader("2 · Options compared")
rows = []
for k, o in opts.items():
    c = o["chk"]
    rows.append({"Option": f"{k}. {o['title']}",
                 "Members below margin (all combos)": o["n_fail"],
                 "…under gravity alone": o["n_fail_gravity"],
                 "Max DCR column": round(max(r["DCR"] for r in c["cols"]), 2),
                 "Max DCR beam": round(max(r["DCR"] for r in c["beams"]), 2),
                 "Max DCR slab": round(max(r["DCR"] for r in c["slabs"]), 2),
                 "Max DCR footing": round(max(r["DCR"] for r in c["footings"]), 2),
                 "New storey (₹ L)": round(o["new_cost"] / 1e5, 2),
                 "Strengthening (₹ L)": round(o["strengthen_cost"] / 1e5, 2),
                 "Total (₹ L)": round(o["total"] / 1e5, 2)})
cmp = pd.DataFrame(rows)
st.dataframe(cmp, hide_index=True, width="stretch")
fig = go.Figure()
fig.add_trace(go.Bar(x=cmp["Option"], y=cmp["New storey (₹ L)"], name="New storey", marker_color="#1E88E5"))
fig.add_trace(go.Bar(x=cmp["Option"], y=cmp["Strengthening (₹ L)"], name="Strengthening", marker_color="#E53935"))
fig.update_layout(barmode="stack", height=340, yaxis_title="₹ lakh", margin=dict(l=10, r=10, t=30, b=10),
                  legend=dict(orientation="h", y=1.12))
st.plotly_chart(fig, width="stretch")
best = min(("B", "C", "D"), key=lambda k: opts[k]["total"])
st.success(f"Lowest total cost to add a floor: **{best}. {opts[best]['title']}** — ₹ {opts[best]['total']/1e5:.1f} lakh "
           f"(new storey ₹ {opts[best]['new_cost']/1e5:.1f} L + strengthening ₹ {opts[best]['strengthen_cost']/1e5:.1f} L).")
if opts["A"]["n_fail_gravity"]:
    st.error(f"Even without a new floor, {opts['A']['n_fail_gravity']} existing members are below the gravity safety "
             "margin. These must be strengthened whatever you decide (option A row).")
st.caption("Option D (independent frame) leaves the existing building as it is, so its strengthening is the as-is "
           "deficiency only; its new-storey cost includes its own columns and footings (factor above).")

# ---------------- details per option ----------------
st.subheader("3 · Member checks and strengthening")
key = st.radio("Option", list(opts), format_func=lambda k: f"{k}. {opts[k]['title']}", horizontal=True,
               index=list(opts).index(best))
o = opts[key]
c = o["chk"]
cols = pd.DataFrame(c["cols"])
storey = st.selectbox("Storey (column plan)", list(dict.fromkeys(cols["Storey"])))
sub = cols[cols["Storey"] == storey]
f2 = go.Figure()
for rr in sub.itertuples():
    i, j = int(rr.Column[1:]) - 1, ord(rr.Column[0]) - 65
    f2.add_trace(go.Scatter(x=[b.x_grid[i]], y=[b.y_grid[j]], mode="markers+text", showlegend=False,
                            text=[f"{rr.Column}<br>{rr.DCR:.2f}"], textposition="top center",
                            marker=dict(size=28, symbol="square", color=[min(rr.DCR, 2.0)], cmin=0, cmax=2.0,
                                        colorscale=[[0, "#43A047"], [0.45, "#C0CA33"], [0.5, "#FB8C00"], [1, "#B71C1C"]],
                                        line=dict(color="black", width=1))))
for x in b.x_grid:
    f2.add_shape(type="line", x0=x, x1=x, y0=0, y1=b.Ly, line=dict(color="#90A4AE", width=3), layer="below")
for y in b.y_grid:
    f2.add_shape(type="line", x0=0, x1=b.Lx, y0=y, y1=y, line=dict(color="#90A4AE", width=3), layer="below")
f2.update_layout(height=400, title=f"Column DCR — {storey} (green ≤ 0.9 · orange ≈ 1 · red > 1)", plot_bgcolor="white",
                 xaxis=dict(scaleanchor="y", title="X (m)"), yaxis=dict(title="Y (m)"), margin=dict(l=10, r=10, t=40, b=10))
st.plotly_chart(f2, width="stretch")

t1, t2, t3, t4, t5 = st.tabs(["🔧 Strengthening schedule", "Columns", "Beams", "Slabs", "Footings"])
with t1:
    it = pd.DataFrame(o["items"])
    if len(it):
        st.dataframe(it.round(2), hide_index=True, width="stretch",
                     column_config={"Cost (₹)": st.column_config.NumberColumn(format="%.0f")})
        st.download_button("⬇️ Strengthening schedule (CSV)", it.to_csv(index=False), f"strengthening_option_{key}.csv")
        st.caption("Column jackets are designed for the forces of this analysis (jacket stiffness not fed back — "
                   "re-run after adopting the jackets). Old concrete strength governs; capacity × 0.9 for "
                   "monolithic action. Beams/slabs: extra steel area shown; detail the jacket or plate accordingly.")
    else:
        st.success("No strengthening needed for this option.")
with t2:
    st.dataframe(cols.drop(columns=["ei", "b", "D", "storey_index"]).round(2).sort_values("DCR", ascending=False),
                 hide_index=True, width="stretch")
with t3:
    st.dataframe(pd.DataFrame(c["beams"]).drop(columns=["L", "b", "d", "At", "Ab"]).round(2)
                 .sort_values("DCR", ascending=False), hide_index=True, width="stretch")
with t4:
    st.dataframe(pd.DataFrame(c["slabs"]).drop(columns=["i", "j"]).round(2).sort_values("DCR", ascending=False),
                 hide_index=True, width="stretch")
    if key in ("B", "C"):
        st.caption("The old roof slab becomes a floor: remove the terrace/waterproofing layers before building on it.")
with t5:
    st.dataframe(pd.DataFrame(c["footings"]).drop(columns=["B", "L", "D", "a", "c", "qu"]).round(2)
                 .sort_values("DCR", ascending=False), hide_index=True, width="stretch")

if key == "C":
    st.info("The light steel storey itself (columns on the old roof columns, trusses, purlins, connections with "
            "anchor bolts / base plates) must be designed to IS 800; here it is represented by its weight, its "
            "seismic force and its overturning couple on the roof.")
if key == "B":
    st.info("New storey columns start from the old roof columns: use existing starter bars only if sound, else "
            "drill-and-epoxy dowels with pull-out tests; the new storey members are designed on the Column/Beam pages "
            "after you increase the storeys on Project setup.")

# ---------------- test plan ----------------
st.subheader("4 · Site test plan for this building")
st.dataframe(pd.DataFrame(test_plan(b), columns=["Test", "Scope"]), hide_index=True, width="stretch")
with st.expander("Method and assumptions"):
    st.markdown("""
- Existing strengths = in-situ values ÷ confidence factor; IS 456 partial safety factors are kept (conservative).
- Bar areas reduced by the corrosion loss; bar layout from the scanned count (corners + long faces).
- Analysis: the 3D frame with IS 1893 load combinations (earthquake × evaluation factor), cracked stiffness.
- Option B: one more RCC storey of the same layout; the old roof slab and beams become a floor.
- Option C: the old roof becomes the floor of a light steel storey (floor live load + light partitions; parapet removed);
  the steel roof load is applied at the roof columns, its seismic force at the roof diaphragm with its overturning couple.
- Option D: a separate frame carries the new floor; the existing building is checked as it is.
- Footings: bearing with base moments (no tension), one-way shear, punching and bending with the pit-measured size and bars.
- Strengthening costs and storey rates are illustrative; edit them for your district.
""")
