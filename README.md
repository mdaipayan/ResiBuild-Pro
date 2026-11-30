# ResiBuild 🏗️ — Residential building design, estimate and site management

A Streamlit app for regular-grid RCC-framed houses (G, G+1, G+2) in India.
It takes the building from **inputs → loads → analysis → design → quantities → BOQ → schedule → site tracking**.

## Run
```bash
pip install -r requirements.txt
streamlit run app.py
```
Tests (hand-calculation checks): `python -m pytest -q tests`

## Modules
| Page | What it does |
|---|---|
| Project setup | Grid spans, storeys, materials, member sizes, loads, SBC; plan view and design summary |
| Plan check (upload drawing) | Reads AutoCAD PDF / DXF plans: calibrates scale from dimension lines, finds columns, rooms, openings and the schedule; checks grid offsets, floating columns (with lower-floor plan), partial rows, long spans, NBC room sizes, windows/ventilation, schedule counts, spelling, Vastu; marked-up plan; sends the grid to the design |
| Vastu planning | Room-to-panel check against commonly cited Vastu zones (8 directions + Brahmasthan, true-north rotation), entrance and services, layout suggestion by assignment (staircase on the same panel, toilets stacked), NBC minimum room sizes; never changes the structure |
| Loads | IS 875 slab loads, wall and parapet loads, equivalent UDL on every beam span |
| Analysis | Continuous beams by Direct Stiffness Method with IS 456 Cl. 22.4.1 load patterns; BMD/SFD envelopes; column loads |
| Slab design | IS 456 Annex D (Table 26 cases auto-detected), one-way slabs, deflection and shear checks |
| Beam design | Singly/doubly reinforced, bar selection with spacing check, stirrups, deflection; reinforcement sketch |
| Column design | Min. eccentricity, slenderness, substitute-frame moments, biaxial check by strain compatibility (Cl. 39.6) |
| Foundation design | Automatic choice of **isolated**, **strap (eccentric)** and **combined (rectangular / trapezoidal)** footings and **dummy column + transfer beam** from plot boundaries and footing clashes; strap beam and footing BMD/SFD; raft warning |
| Quantities & BOQ | Concrete, steel (from designed bars), masonry, plaster, finishes; materials; editable rates; Excel export |
| Frame & earthquake | 3D frame (DSM, cracked sections, rigid diaphragms), IS 1893:2016 equivalent static (W, Ta, Sa/g, Ah, VB, Qi, accidental torsion), 25 load combinations, storey drift, torsion and soft-storey checks, demand/capacity of current members, 3D deformed shape and frame BMD |
| Roadside vibration | Floor natural frequencies (slab, T-beam, Dunkerley), ground attenuation (Bornitz, Woods soil classes), soil–footing coupling, floor amplification (typical / resonance upper bound), DIN 4150-3 damage, BS 6472-1 VDV comfort day/night, settlement and vehicle-impact advice |
| Optimise frame | Beams + columns + slab + grade sized together by GA + local search; cost from the BOQ incl. foundations; IS 456 checks, IS 13920 strong-column weak-beam, exposure grade, practical rules; apply optimum to project |
| Schedule | Activity network from quantities ÷ crew output, critical path, Gantt chart |
| Existing building + new floor | Survey inputs (scanned bars, in-situ strength, corrosion, trial-pit footings), knowledge factor, checks of every existing member for: as-is, new RCC storey, light steel storey, independent frame; RC column jacket design, beam/slab/footing strengthening, cost comparison, site test plan |
| Site management | Daily log, material receipts vs required, payments vs budget, planned vs actual progress |
| Design report | Full step-by-step calculation + BOQ as printable HTML |

**Learn mode** (sidebar) shows each calculation step with IS clause references — useful for teaching.
**Save / Open project** keeps all inputs, rates, logs and payments in one JSON file.

## Code layout
```
core/   plancheck.py  vastu.py  model.py  frame3d.py  seismic.py  framedesign.py  existing.py  loads.py  analysis.py  is456.py  design.py  foundations.py  optimise.py  vibration.py  pipeline.py  estimate.py  schedule.py
ui/     state.py  (session state, caching, plan drawing)
views/  one file per page
tests/  test_engine.py
```

## Version history
- v1.0 — Plan check: upload an AutoCAD PDF/DXF plan and get an automatic engineering review with a marked-up drawing
- v0.9 — Vastu planning page (check + layout suggestion) and Vastu section in the report
- v0.8 — existing building assessment for a new floor (IS 15988 approach, knowledge factor, strengthening and option costs)
- v0.7 — members designed from the 3D frame for all IS 1893 combinations (default); IS 13920 ductile detailing (beams, columns, joints, strong-column weak-beam); isolated footings checked and enlarged under earthquake; cached P–M curves (30× faster columns)
- v0.6 — 3D frame solver and IS 1893 seismic analysis (delivery 1: analysis, drift, checks)
- v0.5 — roadside traffic vibration check; optional minimum floor frequency in the optimiser
- v0.4 — frame-level RCC optimisation (Stage A), member groups with their own sizes, grade-dependent RCC rate
- v0.3 — dummy column with transfer beam at plinth for boundary columns
- v0.2 — eccentric (strap) and combined footings, plot boundaries, foundation plan with straps
- v0.1 — full chain with isolated footings

## Limits
Earthquake by the equivalent static method only (no response spectrum), masonry infill not modelled as struts, combined / strap / dummy footings not auto-checked under earthquake, no wind load, rectangular beam sections,
staircase as a concrete allowance, illustrative rates. See the *Method & limits* page.
All output must be checked by a qualified structural engineer.

## Deploy on Streamlit Community Cloud (with login)

1. Push this folder to a GitHub repository (private is fine), e.g. `mdaipayan/resibuild`.
   `.streamlit/secrets.toml` is git-ignored — passwords never go to GitHub.
2. Go to https://share.streamlit.io → **Create app** → choose the repo, branch `main`, main file `app.py`.
3. Before (or after) deploying: **App → Settings → Secrets**, paste:

   ```toml
   [passwords]
   daipayan = "a-long-password"
   tester1  = "another-long-password"
   ```
4. Keep the app **public** on Community Cloud — the login screen inside the app controls access.
   One line per person; delete a line to remove that person (takes effect at their next login).
5. Local run: copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml`, edit, then
   `streamlit run app.py`. Without a `[passwords]` section the app stays locked.

Notes
* The free tier has about 1 GB memory and the app sleeps after a period without visitors
  (the first visit wakes it in under a minute).
* The login is a simple gate, good for invited testers. It is not bank-level security:
  use long passwords and do not store client-confidential data in the deployed app.
