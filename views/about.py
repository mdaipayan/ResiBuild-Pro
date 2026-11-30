import streamlit as st

st.title("🎓 Method, assumptions and limits")

st.markdown("""
### Design flow
```
Project inputs ─► Loads (IS 875) ─► Slab design (Annex D) ─► Slab load to beams (45° rule)
      ─► Continuous-beam analysis (DSM + IS 456 load patterns) ─► Beam design
      ─► Beam reactions summed into columns ─► Column design (biaxial, strain compatibility)
      ─► Foundations: isolated / strap / combined / dummy column, chosen from plot boundaries ─► Quantities ─► BOQ ─► Schedule ─► Site tracking
```

### Codes used
| Topic | Code / clause |
|---|---|
| Dead loads, unit weights | IS 875 (Part 1) |
| Imposed loads (residential) | IS 875 (Part 2): 2.0 kN/m² floors, 1.5 kN/m² accessible roof |
| Load factor | IS 456 Table 18: 1.5 (DL + LL) |
| Two-way slabs | IS 456 Annex D, Table 26 |
| Load patterns for continuous beams | IS 456 Cl. 22.4.1 |
| Flexure, shear, deflection | IS 456 Cl. 38, 40, 23.2 |
| Columns: min. eccentricity, slenderness, biaxial | IS 456 Cl. 25.4, 25.1.2, 39.6 |
| Footings: bending, one-way & punching shear | IS 456 Cl. 34, 31.6 |
| Combined & strap footings | IS 456 Cl. 34 + standard lever / centroid method (e.g. Varghese, Pillai & Menon) |
| Curing / formwork removal | IS 456 Cl. 11.3.1 |

### Assumptions you should know
1. **Earthquake:** by default every beam, column and isolated footing is designed from the 3D frame for all IS 1893 combinations, with IS 13920 detailing in zones III–V (equivalent static method; no response-spectrum analysis; infill not modelled as struts). Combined, strap and dummy-column footings are not yet auto-checked under earthquake. Wind (IS 875 Part 3) is not analysed. For G+1/G+2 houses in
   seismic zone II this is usually not governing, but zones III–V **must** be checked with a frame analysis and
   IS 13920 detailing.
2. 'Gravity only' basis (optional): beams as continuous beams on knife-edge supports, column moments from a
   substitute-frame estimate. The default 'Frame + earthquake' basis uses the 3D frame instead.
3. Beams are designed as rectangular sections (flange of the slab ignored) — slightly conservative.
4. Every column is designed for its ground-storey load; one section and bar group runs full height.
5. Plinth beams use the same section as floor beams.
6. Strap footings: the strap is assumed rigid (depth ≥ l/8) and clear of the soil; the uplift it gives to the
   interior column is not used to reduce that footing (safe side). Combined footings are slab type; beam-and-slab
   type is suggested (not designed) when the slab would be deeper than 900 mm.
7. Dummy column: the transfer beam replaces the plinth beam of that span and carries its wall load; P1 already
   includes part of that load, so the dummy column load is slightly conservative. Not recommended in zones III–V.
8. Staircase concrete is an allowance, not a design. Water tank, lintels, chajjas and sunk slabs are not included.
9. Material constants and rates in the estimate are typical values — **edit them for your site**.

### Good uses
- Quick preliminary design, quantity and cost estimate for a regular-grid house.
- Teaching: switch on **Learn mode** to see every step with clause numbers.
- Site tracking: daily log, material stock, payments and progress against the schedule.

⚠️ This tool helps a qualified engineer. It does not replace a signed structural design.
""")
