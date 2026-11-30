import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core.design import CASE_NAMES
from ui.state import learn_steps, results, status_badge

st.title("🟦 Slab design (IS 456 Annex D)")
b = st.session_state.building
res = results()

levels = [k for k, v in res["slabs"].items() if v]
level = st.radio("Slab", levels, horizontal=True)
panels = res["slabs"][level]


def bar_txt(p, key):
    v = p["bars"].get(key)
    return f"{v['phi']}φ @ {v['spacing']}" if v else "—"


rows = [{"Panel": p["panel"], "lx × ly (m)": f"{p['lx']:.2f} × {p['ly']:.2f}", "ly/lx": round(p["ratio"], 2),
         "Type": "One-way" if p["case"] == 0 else f"Case {p['case']}",
         "Short bottom": bar_txt(p, "short_pos"), "Short top": bar_txt(p, "short_neg"),
         "Long bottom": bar_txt(p, "long_pos"), "Long top": bar_txt(p, "long_neg"),
         "Status": status_badge(p["status"])} for p in panels]
st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

# colour plan by panel case
fig = go.Figure()
xg, yg = b.x_grid, b.y_grid
palette = ["#E3F2FD", "#BBDEFB", "#90CAF9", "#64B5F6", "#42A5F5", "#80DEEA", "#4DD0E1", "#FFCC80", "#FFAB91", "#EF9A9A"]
k = 0
for i in range(len(b.x_spans)):
    for j in range(len(b.y_spans)):
        p = panels[k]
        k += 1
        colr = palette[p["case"]]
        fig.add_shape(type="rect", x0=xg[i], x1=xg[i + 1], y0=yg[j], y1=yg[j + 1], fillcolor=colr,
                      line=dict(color="#1565C0", width=4))
        fig.add_annotation(x=(xg[i] + xg[i + 1]) / 2, y=(yg[j] + yg[j + 1]) / 2, showarrow=False,
                           text=f"<b>{p['panel']}</b><br>{'One-way' if p['case']==0 else 'Case '+str(p['case'])}"
                                f"<br>{bar_txt(p,'short_pos')} (short)<br>{bar_txt(p,'long_pos')} (long)",
                           font=dict(size=11))
fig.update_layout(height=430, title="Panel edge conditions and bottom steel", plot_bgcolor="white",
                  xaxis=dict(scaleanchor="y", title="X (m)"), yaxis=dict(title="Y (m)"),
                  margin=dict(l=20, r=20, t=50, b=20))
st.plotly_chart(fig, width="stretch")
with st.expander("Table 26 edge cases"):
    st.markdown("\n".join(f"- **Case {k}**: {v}" for k, v in CASE_NAMES.items()))

sel = st.selectbox("Panel details", [p["panel"] for p in panels])
p = next(x for x in panels if x["panel"] == sel)
c1, c2, c3 = st.columns(3)
c1.metric("Factored load wu", f"{p['wu']:.2f} kN/m²")
c2.metric("Max moment", f"{max(v for v in p['moments'].values() if v):.2f} kN·m/m")
c3.metric("Status", status_badge(p["status"]))
learn_steps(p["steps"])
