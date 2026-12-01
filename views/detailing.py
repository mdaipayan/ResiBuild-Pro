import io

import pandas as pd
import streamlit as st

from core import detailing as dt
from core.detailing_draw import beam_elevation, beam_section, column_elevation, column_section, slab_plan
from core.framedesign import ductile_on
from ui.state import keep, kv, results

st.title("🧾 Detailing & bar bending schedule")
st.caption("Beams, slabs, columns, footings · SP 34 (curtailment, schedule layout) · IS 2502 (bends, hooks, cutting lengths, "
           "tolerances) · IS 456 Cl. 26 (anchorage, laps) · IS 13920 Amd 1–2 (hooks 8φ ≥ 75 mm, laps, links).")
b = st.session_state.building
res = results()
ductile_auto = ductile_on(b)

c1, c2, c3 = st.columns(3)
ductile = c1.toggle("IS 13920 ductile detailing", kv(f"dt_ductile_{ductile_auto}", ductile_auto),
                    help="On automatically for seismic zone III–V (or when set to 'Always' on Project setup).")
keep(f"dt_ductile_{ductile_auto}", ductile)
wastage = c2.number_input("Wastage / rolling margin (%)", 0.0, 15.0, kv("dt_waste", 5.0), 0.5)
keep("dt_waste", wastage)
c3.metric("Stock bar length", "12 m")
if ductile != ductile_auto:
    st.warning("Detailing mode differs from the design basis on Project setup — make sure this is intended.")


@st.cache_data(show_spinner="Detailing all beams and slabs…")
def _detail(_b, _res, ductile, key):
    return dt.building_bbs(_b, _res, ductile)


det = _detail(b, res, ductile, (repr(b), ductile, res.get("n_members"), res.get("basis")))
bars = dt.all_bars(det)

with st.expander("📐 Site drawing set (PDF, A3) — notes, layout, beams, slabs, columns, bar bending schedule"):
    from datetime import date as _date
    from core.sitepdf import build as _site_pdf
    s1, s2, s3, s4 = st.columns(4)
    client = s1.text_input("Client name", kv("sd_client", ""), key="sd_client_w")
    keep("sd_client", client)
    dno = s2.text_input("Drawing number prefix", kv("sd_dno", "S"), key="sd_dno_w")
    keep("sd_dno", dno)
    rev = s3.text_input("Revision", kv("sd_rev", "R0"), key="sd_rev_w")
    keep("sd_rev", rev)
    purp = s4.selectbox("Issued for", ["FOR CONSTRUCTION", "FOR APPROVAL", "FOR TENDER", "PRELIMINARY"],
                        key="sd_purpose")
    n_rev = res.get("n_revise", 0)
    if n_rev and purp == "FOR CONSTRUCTION":
        st.error(f"{n_rev} member(s) are marked REVISE — fix them before issuing drawings for construction.")
    if st.button("Prepare drawing set", type="primary", disabled=bool(n_rev and purp == "FOR CONSTRUCTION")):
        with st.spinner("Drawing sheets…"):
            st.session_state["_site_pdf"] = _site_pdf(b, res, ductile, client=client, drawing_no=dno,
                                                      revision=rev, issue_date=_date.today(), purpose=purp)
    if st.session_state.get("_site_pdf"):
        st.download_button("⬇️ Download site drawings (PDF)", st.session_state["_site_pdf"],
                           f"{b.name.replace(' ', '_')}_structural_{rev}.pdf", "application/pdf")
        st.caption("Sheets: general notes and index · column & footing layout with schedules · beam elevations "
                   "and sections · slab plans · column elevations and sections · full bar bending schedule. "
                   "Print on A3; sign each sheet before issue.")

t1, t2, t5, t6, t3, t4 = st.tabs(["📏 Beams", "🟦 Slabs", "🏛️ Columns", "🟫 Footings", "🧮 BBS & totals",
                                   "📚 Rules used"])

with t1:
    levels = list(dict.fromkeys(d["line"].level for d in det["beams"]))
    lvl = st.radio("Level", levels, horizontal=True, key="dt_lvl", index=min(kv("dt_lvl_i", 0), len(levels) - 1))
    keep("dt_lvl_i", levels.index(lvl))
    names = [d["name"] for d in det["beams"] if d["line"].level == lvl]
    nm = st.selectbox("Beam line", names, key="dt_beam")
    d = next(x for x in det["beams"] if x["name"] == nm)
    st.image(beam_elevation(d), width="stretch")
    s1, s2, s3 = st.columns([1, 1, 3])
    s1.image(beam_section(d, "support"))
    s2.image(beam_section(d, "mid"))
    with s3:
        for n in d["notes"]:
            st.markdown(("- " if not n.startswith("⚠️") else "- ") + n)
        if d["D"] > 750:
            st.warning("Depth > 750 mm: add side-face bars (IS 456 Cl. 26.5.1.3).")
        st.caption("Yellow = closely spaced links (2d from each face, IS 13920). Orange/green = extra bars. "
                   "Depth is drawn exaggerated so the bars can be read.")
    st.dataframe(pd.DataFrame([x.row() for x in d["bars"]]), hide_index=True, width="stretch")

with t2:
    if not det["slabs"]:
        st.info("No slab panels designed.")
    else:
        sl = st.radio("Slab", [s["level"] for s in det["slabs"]], horizontal=True, key="dt_slab")
        sd = next(s for s in det["slabs"] if s["level"] == sl)
        st.image(slab_plan(sd, b), width="stretch")
        for n in sd["notes"]:
            st.markdown("- " + n)
        st.caption("Short-span bottom bars go in the outer (lowest) layer at mid-span (SP 34 cl. 5.10.2). "
                   "Top bars over a shared edge are listed once, under the panel on the west/south side.")
        st.dataframe(pd.DataFrame([x.row() for x in sd["bars"]]), hide_index=True, width="stretch")

with t5:
    cols = det["columns"]
    if not cols["types"]:
        st.info("No column could be detailed (check the column design page).")
    else:
        names = [c["name"] for c in cols["types"]]
        nm = st.selectbox("Column type (identical columns grouped)", names, key="dt_col")
        ct = next(c for c in cols["types"] if c["name"] == nm)
        e1, e2 = st.columns([2, 1])
        e1.image(column_elevation(ct, b), width="stretch")
        with e2:
            st.image(column_section(ct))
            st.markdown(f"- Lap length **{ct['lap']:.0f} mm** (max of Ld, 30φ)\n"
                        f"- Starter bars rest on the footing mat with a **{ct['foot']:.0f} mm** leg\n"
                        f"- Top bars bent **{ct['head']:.0f} mm** into the roof beam")
            if ct["ductile"]:
                st.markdown("- Yellow = special confining hoops (IS 13920 cl. 7.4): lo at both ends, "
                            "through the joint and 300 mm into the footing")
        st.dataframe(pd.DataFrame([x.row() for x in ct["bars"]]), hide_index=True, width="stretch")
    for n in cols["notes"]:
        st.warning(n)

with t6:
    ft = det["footings"]
    from core.detailing_draw import footing_detail
    ctmap = {n: ct for ct in det["columns"]["types"] for n in ct["names"]}
    if ft.get("types"):
        sel = st.selectbox("Footing", [t["name"] for t in ft["types"]], key="dt_ftg")
        t_ = next(t for t in ft["types"] if t["name"] == sel)
        st.image(footing_detail(t_, b, ctmap.get(t_.get("column"))), width="stretch")
    if ft["bars"]:
        st.dataframe(pd.DataFrame([x.row() for x in ft["bars"]]), hide_index=True, width="stretch")
        st.caption("Bars along L go in the bottom layer. Ends are bent up only where the bar beyond the column "
                   "face is shorter than Ld. Column starter bars: see the Columns tab.")
    for n in ft["notes"]:
        st.info(n)

with t3:
    summ = pd.DataFrame(dt.summary(bars, wastage / 100))
    tot = summ["Weight (kg)"].sum()
    by = dt.steel_by_member(det)
    k = st.columns(5)
    for col_, (lab, v) in zip(k, by.items()):
        col_.metric(f"{lab} (kg)", f"{v:,.0f}")
    k[4].metric(f"Total incl. {wastage:.0f}% (kg)", f"{(sum(by.values())) * (1 + wastage / 100):,.0f}")
    if det["footings"]["lump_kg"]:
        st.caption(f"Footings include {det['footings']['lump_kg']:.0f} kg of combined/strap footings taken from "
                   "the footing design (not bar-by-bar).")
    st.dataframe(summ, hide_index=True, width="stretch")
    full = pd.DataFrame([x.row() for x in bars])
    with st.expander("Full bar bending schedule", expanded=False):
        st.dataframe(full, hide_index=True, width="stretch")
    diff = (full["Exact length (mm)"] - full["IS 2502 formula (mm)"]).abs()
    st.caption(f"Cross-check: true centre-line length vs IS 2502 table formula — largest difference "
               f"{diff.max():.0f} mm per bar. Scheduled lengths are rounded up to the next 25 mm "
               "(IS 2502 cl. 5.1.1); bending tolerance from IS 2502 Table XI.")

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        summ.to_excel(xw, sheet_name="Summary", index=False)
        pd.DataFrame([x.row() for d in det["beams"] for x in d["bars"]]).to_excel(xw, sheet_name="Beams", index=False)
        pd.DataFrame([x.row() for s in det["slabs"] for x in s["bars"]]).to_excel(xw, sheet_name="Slabs", index=False)
        pd.DataFrame([x.row() for c in det["columns"]["types"] for x in c["bars"]]).to_excel(
            xw, sheet_name="Columns", index=False)
        if det["footings"]["bars"]:
            pd.DataFrame([x.row() for x in det["footings"]["bars"]]).to_excel(xw, sheet_name="Footings", index=False)
        for ws in xw.book.worksheets:
            for col in ws.columns:
                ws.column_dimensions[col[0].column_letter].width = min(
                    45, max(8, max(len(str(c.value or "")) for c in col) + 2))
    st.download_button("⬇️ BBS (Excel)", buf.getvalue(), "BBS.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.download_button("⬇️ BBS (CSV)", full.to_csv(index=False), "BBS.csv", "text/csv")
    st.info("Shapes: **A** straight · **L** one 90° bend (A run, B leg) · **U** bends both ends (B, A, C) · "
            "**LINK** closed link A × B outside, 135° hooks · **CHAIR** feet A, legs B, top C. "
            "Dimensions are outside dimensions in mm.")

with t4:
    st.markdown("""
**Cutting length (IS 2502 : 1963, SP 34)** — true centre-line length of the bent bar. Internal bend
radius 4φ for HYSD main bars (6φ above 25 mm) and 2φ for links. Link hooks 135° with a straight leg of
**8φ, not less than 75 mm** (IS 2502 cl. 3.3; IS 13920 Amd 1 & 2 adds the 75 mm minimum).
The IS 2502 table formula is shown beside it (90° bend: deduct ½R + d; link: 2(A+E) + 24d on inside
dimensions). They agree within a few mm. The scheduled length is rounded **up to the next 25 mm**
(cl. 5.1.1) and each bar carries its Table XI tolerance (straight bars ±25 mm).
Tie crossing bars with annealed binding wire of at least 0.9 mm; use one cover block per point (IS 2502 cl. 7).

**Beams (SP 34 Fig. 8.15/8.17, IS 456 Cl. 26.2):**
- 2 bars continuous at top and bottom over the whole line.
- Extra bottom bars stop at 0.10 L from an end support and 0.15 L from an interior support.
- Extra top bars run 0.25 L from the support centre, and never less than Ld beyond the face.
- End anchorage beyond the inner face: Ld (top), Ld/3 (bottom) for gravity design; Ld + 10φ for ductile
  frames (IS 13920 Cl. 6.2.5). A 90° bend counts as 8φ.
- Laps: max(Ld, 30φ), ×1.4 for top bars with cover < 2φ; laps staggered ≥ 1.3 × lap.
  Gravity: bottom bars lapped over interior supports, top bars in the middle half of a span.
  Ductile: all laps in the middle half of a span, links ≤ 150 mm over the lap, ≤ 50 % bars lapped at one section.
- Ductile links: 2d from each face at the design end spacing, first link 50 mm from the face.

**Torsion (IS 456 Cl. 41, 26.5.1.7):** edge beams that carry a balcony get closed links at the torsion
spacing (≤ x1, (x1 + y1)/4, 300 mm), extra top bars for Me1 = Mu + Mt and side-face bars when D > 450 mm,
anchored Ld into the supports.

**Cantilever slabs (SP 34 Fig. 9.7):** main bars at the top, bent down at the tip, taken over the edge beam
and Ld into the floor slab; top distribution bars 8φ at 0.12 %.

**Slabs (SP 34 Cl. 9.4, IS 456 Annex D):**
- Bottom bars full span into the supports (short span bars in the outer layer).
- Top bars over continuous edges 0.15 l from the face; alternate bars 0.30 l.
- Top bars at outer edges: 50 % of mid-span steel (spacing ≤ 300 mm) for 0.1 l, bent down into the beam.
- Corner torsion mesh 0.2 lx, ¾ of the largest mid-span steel (⅜ where one edge is continuous).
- Chairs about 1 per m².

**Columns (IS 456 Cl. 26.5.3, IS 13920 Cl. 7.3–7.4, SP 34 Sec. 6):**
- Bars start on the footing mat with an L-leg (anchorage Ld counted from the mat, 90° bend = 8φ) and end
  in the roof beam with a bent leg.
- Gravity frames: one lift per storey, lap max(Ld, 30φ) starting at floor level.
- Ductile frames: laps only in the central half of a storey, half the bars at each of two staggered
  positions (≥ 1.3 × lap apart), hoops ≤ 150 mm over laps; special confining hoops over lo at both ends,
  through the joint and 300 mm into the footing.
- Cross-ties: every intermediate bar when bars are more than 75 mm apart, otherwise alternate bars.
- Identical columns (same size, bars, ties and footing depth) are grouped into one column type.

**Footings (IS 456 Cl. 34):** isolated footings get a two-way bottom mat (bars along L at the bottom);
ends are bent up when the bar beyond the column face is shorter than Ld; column starters rest on the mat
with an L-leg and 3 ties inside the footing; 100 mm PCC bed, 100 mm wider all round.
Combined footings: top and bottom longitudinal bars full length, bottom transverse bars at the column-band
spacing (used over the whole length — simple and slightly conservative). Strap footings: footing slab bars
both ways, strap beam main bars on the design face with Ld beyond both column centres, 2-12φ on the other
face, 2-legged links. Dummy-column footings are still taken as a weight from the footing design.

**Limits of this version:** stairs are not scheduled (thumb rule in the estimate); combined/strap footings
are not scheduled bar-by-bar; cranked bars are not used; slab bottom bars are not reduced in edge strips.
Always check the drawing before issuing it for construction.
""")
