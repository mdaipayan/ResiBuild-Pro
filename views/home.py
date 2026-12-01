from dataclasses import replace
import streamlit as st

from core.model import Building
from ui.state import plan_figure, results, status_badge

st.title("🏠 Project setup")
b: Building = st.session_state.building


def parse_spans(text):
    vals = [float(v) for v in text.replace(";", ",").split(",") if v.strip()]
    if not vals:
        raise ValueError
    return vals


with st.form("setup"):
    c1, c2, c3 = st.columns(3)
    with c1:
        st.subheader("General")
        name = st.text_input("Project name", b.name)
        location = st.text_input("Location", b.location)
        n_storeys = st.selectbox("Building type", [1, 2, 3], index=b.n_storeys - 1,
                                 format_func=lambda n: {1: "G (ground only)", 2: "G+1", 3: "G+2"}[n])
        zone = st.selectbox("Seismic zone (IS 1893)", ["II", "III", "IV", "V"],
                            index=["II", "III", "IV", "V"].index(b.seismic_zone))
        sbc = st.number_input("Safe bearing capacity of soil (kN/m²)", 50.0, 600.0, float(b.sbc), 10.0)
    with c2:
        st.subheader("Geometry (m)")
        xs = st.text_input("Spans along X (comma separated)", ", ".join(f"{v:g}" for v in b.x_spans))
        ys = st.text_input("Spans along Y (comma separated)", ", ".join(f"{v:g}" for v in b.y_spans))
        fh = st.number_input("Floor-to-floor height", 2.7, 4.5, float(b.floor_height), 0.1)
        ph = st.number_input("Plinth height above GL", 0.3, 1.5, float(b.plinth_height), 0.05)
        fd = st.number_input("Footing depth below GL", 1.0, 3.0, float(b.footing_depth), 0.1)
    with c3:
        st.subheader("Materials & sizes")
        fck = st.selectbox("Concrete grade", [20, 25, 30], index=[20, 25, 30].index(int(b.fck)),
                           format_func=lambda v: f"M{v}")
        fy = st.selectbox("Steel grade", [415, 500], index=[415, 500].index(int(b.fy)),
                          format_func=lambda v: f"Fe{v}")
        slab_t = st.number_input("Slab thickness (mm)", 100, 200, int(b.slab_t), 5)
        bb = st.columns(2)
        beam_b = bb[0].number_input("Beam width (mm)", 200, 400, int(b.beam_b), 5)
        beam_D = bb[1].number_input("Beam depth (mm)", 300, 750, int(b.beam_D), 25)
        cc = st.columns(2)
        col_b = cc[0].number_input("Column b (mm)", 230, 600, int(b.col_b), 5)
        col_D = cc[1].number_input("Column D (mm, along X)", 230, 750, int(b.col_D), 5)

    with st.expander("Loads and walls (IS 875)"):
        l1, l2, l3 = st.columns(3)
        ll_floor = l1.number_input("Imposed load – floors (kN/m²)", 1.0, 5.0, float(b.ll_floor), 0.5)
        ll_roof = l1.number_input("Imposed load – roof (kN/m²)", 0.75, 3.0, float(b.ll_roof), 0.25)
        ff = l2.number_input("Floor finish (kN/m²)", 0.5, 2.5, float(b.floor_finish), 0.25)
        rf = l2.number_input("Roof finish / waterproofing (kN/m²)", 0.5, 3.0, float(b.roof_finish), 0.25)
        wall_t = l3.selectbox("Wall thickness (mm)", [115, 150, 200, 230], index=[115, 150, 200, 230].index(int(b.wall_t)))
        wall_wt = l3.number_input("Masonry unit weight (kN/m³)", 4.0, 22.0, float(b.wall_unit_wt), 0.25,
                                  help="IS 875-1:2026 (without plaster): burnt clay brick 19.25, solid concrete "
                                       "block 18.15, hollow block 12–15.4, AAC block 9.1–11.1")
        plas = l3.number_input("Plaster on each face (mm)", 0.0, 25.0, float(b.plaster_mm), 1.0,
                               help="Cement plaster 20.4 kN/m³ (IS 875-1:2026), added to both faces of every wall")
        w1, w2, w3 = st.columns(3)
        iwf = w1.slider("Internal beams carrying walls", 0.0, 1.0, float(b.internal_wall_fraction), 0.05)
        opf = w2.slider("Openings (doors + windows) in walls", 0.0, 0.5, float(b.opening_fraction), 0.05)
        par = w3.number_input("Parapet height (m)", 0.0, 1.5, float(b.parapet_h), 0.1)
    with st.expander("Plot boundaries (decides eccentric, strap and combined footings)"):
        st.caption("Tick the sides where the property line is flush with the outer columns "
                   "(no setback, footing cannot cross).")
        k1, k2, k3, k4 = st.columns(4)
        bl_ = k1.checkbox("Left (grid 1)", b.boundary_left)
        br_ = k2.checkbox(f"Right (grid {len(b.x_spans)+1})", b.boundary_right)
        bb_ = k3.checkbox("Bottom (grid A)", b.boundary_bottom)
        bt_ = k4.checkbox(f"Top (grid {chr(65+len(b.y_spans))})", b.boundary_top)
        g1, g2, g3, g4 = st.columns(4)
        gap = g1.number_input("Gap from column face to property line (m)", 0.0, 1.0, float(b.boundary_gap), 0.05)
        opts = ["Auto", "Strap footing", "Combined footing", "Dummy column"]
        pref = g2.selectbox("Footing at boundary columns", opts, index=opts.index(b.boundary_footing),
                            help="Auto: combined footing if the next column is closer than 3 m, else strap footing. "
                                 "Dummy column: boundary column stops at plinth on a transfer beam; "
                                 "a set-back dummy column carries the load to a concentric footing.")
        dof = g3.number_input("Dummy column offset a (m)", 0.3, 1.5, float(b.dummy_offset), 0.05,
                              help="Centre of boundary column to centre of dummy column. Increased automatically "
                                   "if the dummy footing would cross the property line.")
        mgap = g4.number_input("Combine footings when clear gap < (m)", 0.0, 1.0,
                               float(b.min_footing_gap), 0.05)
    keep_groups = True
    if b.beam_groups or b.col_groups:
        keep_groups = st.checkbox("Keep optimised member sizes (beam and column groups from the Optimiser)", True,
                                  help="Untick to use the single beam and column sizes above for every member.")
    ok = st.form_submit_button("✅ Apply and run design", type="primary", width="stretch")

if ok:
    try:
        st.session_state.building = replace(
            b,
            name=name, location=location, x_spans=parse_spans(xs), y_spans=parse_spans(ys),
            n_storeys=n_storeys, floor_height=fh, plinth_height=ph, footing_depth=fd,
            fck=float(fck), fy=float(fy), slab_t=float(slab_t), beam_b=float(beam_b), beam_D=float(beam_D),
            col_b=float(col_b), col_D=float(col_D), ll_floor=ll_floor, ll_roof=ll_roof, floor_finish=ff,
            roof_finish=rf, wall_t=float(wall_t), wall_unit_wt=wall_wt, plaster_mm=plas, parapet_h=par,
            internal_wall_fraction=iwf, opening_fraction=opf, sbc=sbc, seismic_zone=zone,
            boundary_left=bl_, boundary_right=br_, boundary_bottom=bb_, boundary_top=bt_,
            boundary_gap=gap, boundary_footing=pref, min_footing_gap=mgap, dummy_offset=dof,
            beam_groups=b.beam_groups if keep_groups else {}, col_groups=b.col_groups if keep_groups else {})
        st.rerun()
    except ValueError:
        st.error("Spans must be numbers separated by commas, for example: 3.6, 4.2, 3.6")

b = st.session_state.building
if b.beam_groups or b.col_groups:
    st.info("Optimised member groups are active — beams: "
            + ", ".join(f"{k} {v[0]}×{v[1]}" for k, v in b.beam_groups.items())
            + "; columns: " + ", ".join(f"{k} {v[0]}×{v[1]}" for k, v in b.col_groups.items()))
for w in b.validate():
    st.warning(w)

res = results()
if res.get("basis") == "frame":
    fr = res["frame"]
    st.caption(f"Design basis: 3D frame + IS 1893 earthquake (zone {b.seismic_zone}, {fr['frame_type']}, "
               f"VB = {fr['VB']['X']:.0f} kN, drift {fr['drift']*1000:.2f}‰"
               + (", IS 13920 detailing" if fr["ductile"] else "") + "). Change it on the Frame & earthquake page.")
for n in res.get("foundation_notes", []):
    if n.startswith("❌"):
        st.error(n)
m1, m2, m3, m4, m5 = st.columns(5)
m1.metric("Plinth area", f"{b.plinth_area:.1f} m²", f"{b.plinth_area*10.764:.0f} sq ft", delta_color="off")
m2.metric("Built-up area", f"{b.plinth_area*b.n_storeys:.1f} m²", f"{b.plinth_area*b.n_storeys*10.764:.0f} sq ft",
          delta_color="off")
m3.metric("Columns", b.n_columns)
m4.metric("Members designed", res["n_members"])
m5.metric("Members to revise", res["n_revise"], delta=None)
if res["n_revise"]:
    st.error(f"{res['n_revise']} member(s) fail a check. Open the design pages and look for 🔴 REVISE.")
else:
    st.success("All slabs, beams, columns and footings pass the IS 456 gravity checks.")

st.plotly_chart(plan_figure(b), width="stretch")
st.caption("Grid numbering: numbers 1, 2, 3… along X; letters A, B, C… along Y. Column A1 is at the origin. "
           "Blue lines = beams, red squares = columns, shaded areas = slab panels.")

st.subheader("Design summary")
rows = []
for c in res["columns"]:
    rows.append({"Member": f"Column {c['column']}", "Result": f"{c['bars']}, ties {c['ties']}", "Status": status_badge(c["status"])})
for f in res["footings"]:
    rows.append({"Member": f"{f['id']} ({f['type']})", "Result": f"{f['size']}, {f['bars']}",
                 "Status": status_badge(f["status"])})
st.dataframe(rows, width="stretch", hide_index=True, height=300)
