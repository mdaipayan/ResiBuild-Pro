from dataclasses import asdict

import pandas as pd
import streamlit as st

from core import stair as S
from ui.state import keep, kv, learn_steps, status_badge

st.title("🪜 Staircase design")
st.caption("Geometry by NBC 2016 (Part 3 / 4) and the RCC waist slab by IS 456:2000 Cl. 33 — dog-legged or "
           "straight, with section drawing, bar schedule summary and quantities.")
b = st.session_state.building

c1, c2, c3, c4 = st.columns(4)
kind = keep("st_kind", c1.selectbox("Type", S.KINDS, index=S.KINDS.index(kv("st_kind", S.KINDS[0])), key="st_kind"))
H = keep("st_H", c2.number_input("Floor-to-floor height (m)", 2.4, 5.0, float(kv("st_H", b.floor_height)), 0.05,
                                 key="st_H", help="Yogesh plan: slab at 11 ft ≈ 3.35 m"))
width = keep("st_w", c3.number_input("Flight width (m)", 0.75, 2.0, float(kv("st_w", 1.0)), 0.05, key="st_w"))
landing = keep("st_land", c4.number_input("Landing width (m)", 0.75, 2.5, float(kv("st_land", 1.0)), 0.05,
                                          key="st_land"))
c5, c6, c7, c8 = st.columns(4)
rmax = keep("st_r", c5.number_input("Target max riser (mm)", 140, 200, int(kv("st_r", 175)), 5, key="st_r",
                                    help="NBC limit for residential is 190 mm; 165–175 mm is comfortable"))
tread = keep("st_t", c6.number_input("Tread (mm)", 220, 330, int(kv("st_t", 250)), 5, key="st_t"))
sup_keys = list(S.SUPPORTS)
sup = keep("st_sup", c7.selectbox("Support (IS 456 Cl. 33.1)", sup_keys,
                                  index=sup_keys.index(kv("st_sup", "c")), format_func=lambda k: S.SUPPORTS[k],
                                  key="st_sup"))
live = keep("st_ll", c8.number_input("Imposed load (kN/m²)", 2.0, 5.0, float(kv("st_ll", 3.0)), 0.5, key="st_ll",
                                     help="IS 875 Part 2: 3.0 kN/m² for stairs in residential buildings"))
with st.expander("Materials, finish and code limits"):
    m1, m2, m3, m4, m5 = st.columns(5)
    fck = keep("st_fck", m1.selectbox("Concrete", [20.0, 25.0, 30.0], index=[20.0, 25.0, 30.0].index(
        float(kv("st_fck", b.fck if b.fck in (20.0, 25.0, 30.0) else 25.0))), format_func=lambda v: f"M{v:.0f}",
        key="st_fck"))
    fy = keep("st_fy", m2.selectbox("Steel", [415.0, 500.0], index=[415.0, 500.0].index(
        float(kv("st_fy", b.fy if b.fy in (415.0, 500.0) else 500.0))), format_func=lambda v: f"Fe{v:.0f}",
        key="st_fy"))
    finish = keep("st_fin", m3.number_input("Finish (kN/m²)", 0.5, 2.5, float(kv("st_fin", 1.0)), 0.25, key="st_fin"))
    cover = keep("st_cov", m4.number_input("Clear cover (mm)", 15, 40, int(kv("st_cov", 20)), 5, key="st_cov"))
    gap = keep("st_gap", m5.number_input("Gap between flights (m)", 0.0, 1.0, float(kv("st_gap", 0.10)), 0.05,
                                         key="st_gap"))
    l1, l2, l3, l4 = st.columns(4)
    lim_r = keep("st_lr", l1.number_input("Max riser limit (mm)", 150, 200, int(kv("st_lr", 190)), 5, key="st_lr"))
    lim_t = keep("st_lt", l2.number_input("Min tread limit (mm)", 200, 300, int(kv("st_lt", 250)), 5, key="st_lt"))
    lim_w = keep("st_lw", l3.number_input("Min width limit (m)", 0.6, 1.5, float(kv("st_lw", 0.9)), 0.05, key="st_lw"))
    lim_n = keep("st_ln", l4.number_input("Max risers per flight", 8, 20, int(kv("st_ln", 15)), 1, key="st_ln"))
    st.caption("Default limits follow NBC 2016 for residential buildings — check your local bye-laws.")

s = S.StairInput(kind=kind, H=H, width=width, riser_max=rmax / 1000, tread=tread / 1000, landing=landing, gap=gap,
                 support=sup, fck=fck, fy=fy, finish=finish, live=live, cover=cover, lim_riser=lim_r / 1000,
                 lim_tread=lim_t / 1000, lim_width=lim_w, lim_risers_flight=int(lim_n))
r = S.design(s)
g = r["geom"]

m = st.columns(5)
m[0].metric("Risers", f"{g['N']} × {g['R'] * 1000:.0f} mm")
m[1].metric("Flights", " + ".join(str(n) for n in g["flights"]))
m[2].metric("Stair hall (plan)", f"{g['length']:.2f} × {g['breadth']:.2f} m")
m[3].metric("Waist", f"{r.get('t', 0):.0f} mm" if "t" in r else "—")
m[4].metric("Status", status_badge(r["status"]))

a, bcol = st.columns([3, 2])
with a:
    st.subheader("Section with reinforcement")
    if "t" in r:
        st.image(S.section_png(s, r), width="stretch")
with bcol:
    st.subheader("Plan")
    st.image(S.plan_png(s, r), width="stretch")

st.subheader("Checks")
st.dataframe(pd.DataFrame([{"Check": c, "Value": v, "OK": "✅" if ok else "❌"} for c, v, ok in g["checks"]]
                          + ([{"Check": "Deflection L/d", "Value": f"{r['ratio']:.1f} ≤ {r['allow']:.1f}",
                               "OK": "✅" if r["ratio"] <= r["allow"] else "❌"},
                              {"Check": "Shear τv ≤ k·τc", "Value": f"{r['tv']:.3f} ≤ {r['tc']:.3f} N/mm²",
                               "OK": "✅" if r["tv"] <= r["tc"] else "❌"}] if "t" in r else [])),
             hide_index=True, width="stretch")
if "t" in r:
    st.subheader("Reinforcement and quantities (one staircase, one floor)")
    st.dataframe(pd.DataFrame([
        {"Item": "Main bars (bottom, along the flight)", "Detail": f"{r['main'][0]} mm @ {r['main'][1]} c/c"},
        {"Item": "Top bars over supports (0.3 L)", "Detail": f"{r['main'][0]} mm @ {2 * r['main'][1]} c/c"},
        {"Item": "Distribution bars", "Detail": f"8 mm @ {r['dist'][1]} c/c"},
        {"Item": "Development length Ld", "Detail": f"{r['Ld']:.0f} mm"},
        {"Item": "Concrete (approx.)", "Detail": f"{r['concrete']:.2f} m³"},
        {"Item": "Steel (approx., incl. laps)", "Detail": f"{r['steel']:.0f} kg"},
    ]), hide_index=True, width="stretch")
learn_steps(r["steps"], "Step-by-step design (IS 456)")
st.caption("Simply supported model (conservative for the bottom steel); top bars give the partial fixity at the "
           "supports. Headroom under the floor above must be ≥ 2.2 m — check it on the section of your building.")
