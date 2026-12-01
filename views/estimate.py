import io

import pandas as pd
import plotly.express as px
import streamlit as st

from core.estimate import boq, materials
from ui.state import quantities

st.title("💰 Quantities, materials & BOQ")
b = st.session_state.building
st.session_state.stair_m3 = st.number_input("Staircase concrete allowance per storey (m³)", 0.0, 5.0,
                                            float(st.session_state.stair_m3), 0.1)
st.session_state.steel_from_bbs = st.toggle(
    "Steel from the bar bending schedule (detailed)", st.session_state.get("steel_from_bbs", True),
    help="On: footings, columns, beams and slabs are taken bar by bar from the Detailing & BBS page. "
         "Off: quick estimate from designed bar areas + 8% for laps and wastage.")
q = quantities()
if q.get("steel_source") == "bbs":
    st.caption(f"Steel from the bar bending schedule: {q['steel_kg']:,.0f} kg "
               f"(quick method would give {q['steel_thumb_kg']:,.0f} kg).")

t1, t2, t3 = st.tabs(["📐 Quantities", "🧱 Materials", "🧾 BOQ & cost"])
with t1:
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total RCC", f"{q['rcc_total']:.1f} m³")
    c2.metric("Steel", f"{q['steel_kg']/1000:.2f} t", f"{q['steel_kg']/q['rcc_total']:.0f} kg/m³", delta_color="off")
    c3.metric("Brickwork", f"{q['brickwork']:.1f} m³")
    c4.metric("Formwork", f"{q['formwork']:.0f} m²")
    rcc = pd.DataFrame({"Element": ["Footings", "Columns", "Beams", "Slabs", "Stairs"],
                        "Concrete (m³)": [q["footings_rcc"], q["columns_rcc"], q["beams_rcc"],
                                          q["slabs_rcc"], q["stairs_rcc"]],
                        "Steel (kg)": [q["steel_breakup"][k] for k in ["Footings", "Columns", "Beams", "Slabs", "Stairs"]]})
    cc1, cc2 = st.columns(2)
    cc1.plotly_chart(px.bar(rcc, x="Element", y="Concrete (m³)", color="Element", title="Concrete by element",
                            color_discrete_sequence=px.colors.qualitative.Set2), width="stretch")
    cc2.plotly_chart(px.bar(rcc, x="Element", y="Steel (kg)", color="Element", title="Steel by element",
                            color_discrete_sequence=px.colors.qualitative.Set2), width="stretch")
    st.dataframe(rcc.round(2), hide_index=True, width="stretch")
    with st.expander("How quantities are measured"):
        for k, v in q["notes"].items():
            st.markdown(f"- **{k}**: {v}")
        st.markdown("- Concrete of beams is counted below the slab only (no double counting with slabs).\n"
                    "- Steel is taken from the designed bars of every member, not from a thumb rule.")

with t2:
    st.markdown("Material constants per unit of work (edit to match your mix design / site practice):")
    from core.estimate import MATERIAL_NORMS
    norms_df = pd.DataFrame([{"Item": it, "Material": m, "Per unit": v}
                             for it, d in MATERIAL_NORMS.items() for m, v in d.items()])
    norms_ed = st.data_editor(norms_df, hide_index=True, width="stretch", disabled=["Item", "Material"])
    norms = {}
    for _, r in norms_ed.iterrows():
        norms.setdefault(r["Item"], {})[r["Material"]] = float(r["Per unit"])
    mat = materials(q, norms)
    st.subheader("Total material required")
    st.dataframe(mat, hide_index=True, width="stretch")
    st.session_state["materials_required"] = mat

with t3:
    st.caption("The RCC rate is entered for M25; M20 / M30 are adjusted by ₹400/m³ per grade step.")
    st.warning("Rates below are **illustrative only**. Replace them with the current DSR / State PWD SOR "
               "or local market rates for your district before using the estimate.")
    rates_df = pd.DataFrame([{"Item": k, "Unit": v[0], "Rate (₹)": float(v[1])}
                             for k, v in st.session_state.rates.items()])
    ed = st.data_editor(rates_df, hide_index=True, width="stretch", disabled=["Item", "Unit"], key="rate_ed")
    st.session_state.rates = {r["Item"]: [r["Unit"], float(r["Rate (₹)"])] for _, r in ed.iterrows()}
    e1, e2, e3 = st.columns(3)
    ex = st.session_state.extras
    ex["Electrical works"] = e1.number_input("Electrical (% of civil)", 0.0, 20.0, float(ex["Electrical works"]), 0.5)
    ex["Plumbing & sanitary"] = e2.number_input("Plumbing (% of civil)", 0.0, 20.0, float(ex["Plumbing & sanitary"]), 0.5)
    ex["Contingencies"] = e3.number_input("Contingencies (%)", 0.0, 10.0, float(ex["Contingencies"]), 0.5)

    df = boq(q, {k: tuple(v) for k, v in st.session_state.rates.items()}, ex, fck=b.fck)
    total = df["Amount (₹)"].sum()
    bua = b.plinth_area * b.n_storeys
    m1, m2, m3 = st.columns(3)
    m1.metric("Total estimated cost", f"₹ {total/1e5:.2f} lakh")
    m2.metric("Cost per m² built-up", f"₹ {total/bua:,.0f}")
    m3.metric("Cost per sq ft", f"₹ {total/(bua*10.764):,.0f}")
    st.dataframe(df, hide_index=True, width="stretch",
                 column_config={"Amount (₹)": st.column_config.NumberColumn(format="%.0f"),
                                "Quantity": st.column_config.NumberColumn(format="%.2f")})
    pie = df.copy()
    pie["Group"] = pie["Item"].str.split("(").str[0].str.strip().str[:32]
    st.plotly_chart(px.pie(pie, names="Group", values="Amount (₹)", hole=0.45, title="Cost break-up",
                           color_discrete_sequence=px.colors.qualitative.Bold), width="stretch")
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        df.to_excel(xw, sheet_name="BOQ", index=False)
        materials(q).to_excel(xw, sheet_name="Materials", index=False)
    st.download_button("⬇️ Download BOQ (Excel)", buf.getvalue(), "BOQ.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.session_state["boq_total"] = total
