import pandas as pd
import streamlit as st

from core.loads import beam_self_weight, slab_loads, wall_load
from ui.state import learn_steps, results

st.title("⚖️ Loads (IS 875 Part 1 & 2)")
b = st.session_state.building

c1, c2 = st.columns(2)
for col, roof in ((c1, False), (c2, True)):
    sl = slab_loads(b, roof)
    with col:
        st.subheader("Roof slab" if roof else "Floor slab")
        st.dataframe(pd.DataFrame([
            ["Self weight", sl["self_wt"]], ["Finish", sl["finish"]], ["Dead load (DL)", sl["dl"]],
            ["Imposed load (LL)", sl["ll"]], ["Service (DL+LL)", sl["total"]], ["Factored 1.5(DL+LL)", sl["wu"]],
        ], columns=["Load", "kN/m²"]).round(2), hide_index=True, width="stretch")
        learn_steps(sl["steps"])

st.subheader("Line loads on beams")
wall_h = b.floor_height - b.beam_D / 1000
st.markdown(f"- Beam self weight (web below slab): **{beam_self_weight(b):.2f} kN/m**\n"
            f"- Full-height wall ({wall_h:.2f} m): **{wall_load(b, wall_h):.2f} kN/m**, "
            f"after {b.opening_fraction*100:.0f}% openings: **{wall_load(b, wall_h)*(1-b.opening_fraction):.2f} kN/m**\n"
            f"- Parapet ({b.parapet_h:.2f} m) on roof edge beams: **{wall_load(b, b.parapet_h):.2f} kN/m**")
with st.expander("How the slab load reaches the beams"):
    st.markdown(
        "Each slab panel is divided by 45° lines from its corners (IS 456 Cl. 24.5). "
        "The **short-edge beam** gets a triangle and the **long-edge beam** gets a trapezium. "
        "For bending, these are replaced by equivalent uniform loads:\n\n"
        "- triangle: w·lx/3\n- trapezium: (w·lx/6)·(3 − (lx/ly)²)\n\n"
        "A one-way slab (ly/lx > 2) sends w·lx/2 to each long-edge beam only.")

res = results()
rows = []
for bm in res["beams"]:
    bl = bm["line"]
    for k, (d, l, L) in enumerate(zip(bl.wd, bl.wl, bl.spans), start=1):
        rows.append({"Beam": bl.name, "Span": k, "L (m)": L, "Edge beam": "Yes" if bl.external else "No",
                     "DL (kN/m)": round(d, 2), "LL (kN/m)": round(l, 2), "wu (kN/m)": round(1.5 * (d + l), 2)})
df = pd.DataFrame(rows)
level = st.radio("Level", df["Beam"].str.split("– ").str[1].unique(), horizontal=True)
st.dataframe(df[df["Beam"].str.endswith(level)], hide_index=True, width="stretch")
