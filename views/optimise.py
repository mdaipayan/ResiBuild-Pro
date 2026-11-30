import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core.optimise import Settings, decode, optimise

st.title("🧬 Optimise the RCC frame (beams + columns together)")
b = st.session_state.building
st.markdown(
    "All member groups are sized **together** with a hybrid genetic algorithm + local search. "
    "Every candidate goes through the full engine (analysis → IS 456 design → foundations → BOQ), "
    "so deeper beams, heavier columns and bigger footings are all priced. "
    "Rates come from the **Quantities & BOQ** page.")

with st.form("opt"):
    c1, c2, c3 = st.columns(3)
    with c1:
        st.subheader("Practical rules")
        col_wall = st.checkbox(f"Columns fit in the wall (b ≤ {b.wall_t:.0f} mm)", True)
        beam_wall = st.checkbox(f"Beams fit in the wall (b ≤ {b.wall_t:.0f} mm)", True)
        one_beam = st.checkbox("Same section for edge and interior beams", False)
        one_col = st.checkbox("Same section for all columns", False)
    with c2:
        st.subheader("Code rules")
        exposure = st.selectbox("Exposure (IS 456 Table 3 & 5)", ["Moderate (min M25)", "Mild (min M20)"],
                                help="Footings in soil are usually 'moderate' → minimum M25 for RCC.")
        scwb_opt = st.selectbox("Strong-column weak-beam (IS 13920 Cl. 7.2.1)",
                                ["Auto (zones III–V)", "Always check", "Do not check"])
        opt_grade = st.checkbox("Optimise concrete grade", True)
        opt_slab = st.checkbox("Optimise slab thickness", True)
    with c3:
        st.subheader("Minimum sizes & cost")
        min_slab = st.number_input("Minimum slab thickness (mm)", 100, 175, 120, 5)
        min_col = st.number_input("Minimum column depth D (mm)", 230, 450, 300, 10)
        min_pl = st.number_input("Minimum plinth beam depth (mm)", 250, 450, 300, 25)
        gstep = st.number_input("RCC rate change per grade step (₹/m³)", 0, 2000, 400, 50)
        ffl = st.number_input("Minimum floor frequency (Hz, 0 = off)", 0.0, 30.0, 0.0, 1.0,
                              help="Roadside buildings: ask every floor system to be stiffer than this "
                                   "(see the Roadside vibration page).")
    with st.expander("Search settings"):
        s1, s2, s3 = st.columns(3)
        pop = s1.slider("Population", 10, 60, 30, 2)
        gens = s2.slider("Generations", 5, 80, 40, 5)
        seed = s3.number_input("Random seed", 0, 9999, 7)
    go_btn = st.form_submit_button("🚀 Run optimisation", type="primary", width="stretch")

if go_btn:
    stg = Settings(rates={k: tuple(v) for k, v in st.session_state.rates.items()},
                   columns_in_wall=col_wall, beams_in_wall=beam_wall, one_beam_size=one_beam, one_col_size=one_col,
                   scwb={"Auto (zones III–V)": None, "Always check": True, "Do not check": False}[scwb_opt],
                   optimise_grade=opt_grade, optimise_slab=opt_slab, min_slab=min_slab, min_col_D=min_col,
                   min_plinth_D=min_pl, grade_step=gstep, min_fck=25.0 if exposure.startswith("Moderate") else 20.0,
                   pop=pop, generations=gens, seed=int(seed), max_evals=pop * gens, min_floor_freq=ffl)
    bar = st.progress(0.0, "Starting…")

    def prog(frac, n, best):
        bar.progress(frac, f"{n} designs checked · best ₹ {best/1e5:.2f} lakh")

    st.session_state.opt_result = optimise(b, stg, prog)
    st.session_state.opt_for = b.to_json()
    bar.empty()

r = st.session_state.get("opt_result")
if r is None:
    st.info("Set the rules and press **Run optimisation** (about 20–60 s).")
    st.stop()
if st.session_state.get("opt_for") != b.to_json() and r.best.to_json() != b.to_json():
    st.warning("The project has changed since this optimisation was run — run it again.")

save = r.base_cost - r.best_cost
m1, m2, m3, m4 = st.columns(4)
m1.metric("Current design (civil works)", f"₹ {r.base_cost/1e5:.2f} lakh",
          f"{r.base_info['n_revise']} failing members, {len(r.base_info['scwb_bad'])} joint-rule fails",
          delta_color="off")
m2.metric("Optimum", f"₹ {r.best_cost/1e5:.2f} lakh", f"−₹ {save/1e3:,.0f} k ({100*save/r.base_cost:.1f}%)",
          delta_color="inverse" if save < 0 else "normal")
m3.metric("Concrete", f"{r.best_info['rcc']:.1f} m³", f"{r.best_info['rcc']-r.base_info['rcc']:+.1f} m³",
          delta_color="inverse")
m4.metric("Steel", f"{r.best_info['steel']/1000:.2f} t", f"{(r.best_info['steel']-r.base_info['steel'])/1000:+.2f} t",
          delta_color="inverse")
st.caption(f"{r.evals} designs checked in {r.seconds:.0f} s. "
           + ("Base design had failing members — part of the 'saving' is the cost of making it safe."
              if r.base_info["n_revise"] else ""))
if r.best_info.get("f_floor"):
    st.caption(f"Lowest floor frequency of the optimum: {r.best_info['f_floor']:.1f} Hz")
if r.best_info["n_revise"] or r.best_info["scwb_bad"]:
    st.error("The best design found still fails some checks — relax the practical rules or widen the size ranges.")


def sizes(bld):
    rows = {"Slab thickness (mm)": f"{bld.slab_t:.0f}", "Concrete grade": f"M{bld.fck:.0f}"}
    for g, lab in (("edge", "Edge beams"), ("interior", "Interior beams"), ("plinth", "Plinth beams")):
        bw, D = bld.beam_size(g == "edge", 0 if g == "plinth" else 1)
        rows[f"{lab} (mm)"] = f"{bw:.0f} × {D:.0f}"
    for t in ("Corner", "Edge", "Interior"):
        cb, cD = bld.col_size(t)
        rows[f"{t} columns (mm)"] = f"{cb:.0f} × {cD:.0f}"
    return rows


cmp = pd.DataFrame({"Current": sizes(r.base), "Optimum": sizes(r.best)})
cmp["Changed"] = ["✏️" if a != o else "" for a, o in zip(cmp["Current"], cmp["Optimum"])]
c1, c2 = st.columns([2, 3])
with c1:
    st.subheader("Member sizes")
    st.dataframe(cmp, width="stretch")
    if st.button("✅ Apply optimum to project", type="primary", width="stretch"):
        st.session_state.building = r.best
        st.session_state.opt_for = r.best.to_json()
        st.success("Applied. All design, estimate and schedule pages now use the optimum sizes.")
        st.rerun()
with c2:
    h = pd.DataFrame(r.history, columns=["Designs checked", "Best cost"])
    fig = go.Figure(go.Scatter(x=h["Designs checked"], y=h["Best cost"] / 1e5, mode="lines",
                               line=dict(color="#6A1B9A", width=3), fill="tozeroy", fillcolor="rgba(106,27,154,0.08)"))
    fig.add_hline(y=r.base_cost / 1e5, line=dict(color="#E53935", dash="dash"), annotation_text="current design")
    fig.update_layout(title="Convergence (penalised cost)", height=330, yaxis_title="₹ lakh",
                      xaxis_title="Designs checked", margin=dict(l=10, r=10, t=40, b=10),
                      yaxis=dict(range=[min(h["Best cost"]) / 1e5 * 0.98, max(r.base_cost, h["Best cost"].iloc[0]) / 1e5 * 1.02]))
    st.plotly_chart(fig, width="stretch")

st.subheader("Where the money moves")
bq0 = r.base_info["boq"].set_index("No.")
bq1 = r.best_info["boq"].set_index("No.")
d = pd.DataFrame({"Item": bq1["Item"].str.split("(").str[0].str.strip().str[:34],
                  "Current": bq0["Amount (₹)"], "Optimum": bq1["Amount (₹)"]})
d["Change (₹)"] = d["Optimum"] - d["Current"]
d = d[d["Change (₹)"].abs() > 1]
fig2 = go.Figure(go.Bar(x=d["Change (₹)"] / 1e3, y=d["Item"], orientation="h",
                        marker_color=["#2E7D32" if v < 0 else "#C62828" for v in d["Change (₹)"]],
                        text=[f"{v/1e3:+.1f} k" for v in d["Change (₹)"]], textposition="outside"))
fig2.update_layout(height=max(260, 36 * len(d)), xaxis_title="Change in cost (₹ thousand) — green = saving",
                   margin=dict(l=10, r=40, t=10, b=10), yaxis=dict(autorange="reversed"))
st.plotly_chart(fig2, width="stretch")

if r.top:
    st.subheader("Best alternative designs (all checks pass)")
    rows = []
    for cost, g in r.top:
        bd = decode(b, r.genes, g)
        z = sizes(bd)
        rows.append({"Cost (₹ lakh)": round(cost / 1e5, 3), **{k.replace(" (mm)", ""): v for k, v in z.items()}})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption("Designs within ~1% of each other are practically equal — pick the one that is easiest to build.")

with st.expander("How the optimiser works"):
    st.markdown("""
**Variables (discrete):** slab thickness, concrete grade, width and depth of edge / interior / plinth beams,
b and D of corner / edge / interior columns — about 14 genes. Grouping keeps repetition (formwork reuse).

**Objective:** civil-works cost from the BOQ — excavation, PCC, RCC (grade-adjusted rate), formwork, steel from the
designed bars, masonry, plaster, finishes. Foundations change with self weight and column size, so they are inside the cost.

**Constraints (penalties):** every slab, beam, column and footing must pass IS 456; optional IS 13920 strong-column
weak-beam ΣMc ≥ 1.4 ΣMb at first-floor joints; minimum grade by exposure (IS 456 Table 5); practical minimum sizes;
columns/beams within the wall thickness.

**Search:** genetic algorithm (tournament selection, uniform crossover, ±1/±2 step mutation, elitism, starting from
your current design) → first-improvement local search on every gene. Duplicate designs are cached.

**Limits:** gravity loads only; rates decide the answer — re-run after changing rates; the optimum is the best of the
designs checked, not a proof of the global optimum.
""")
