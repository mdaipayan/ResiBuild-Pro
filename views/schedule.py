import pandas as pd
import plotly.express as px
import streamlit as st

from core.schedule import PHASE_COLORS, PRODUCTIVITY, build_schedule
from ui.state import quantities

st.title("📅 Construction schedule")
b = st.session_state.building
q = quantities()

c1, c2 = st.columns([1, 2])
with c1:
    st.session_state.start_date = st.date_input("Start date", st.session_state.start_date)
    sunday = st.checkbox("Sunday holiday", value=True)
    with st.expander("Crew output per day (edit for your site)"):
        prod = {}
        units = {"excavation": "m³", "pcc": "m³", "steel": "kg", "formwork": "m²", "concrete": "m³",
                 "brickwork": "m³", "plaster": "m²", "flooring": "m²", "painting": "m²"}
        for k, v in PRODUCTIVITY.items():
            prod[k] = st.number_input(f"{k.capitalize()} ({units[k]}/day)",
                                      value=float(st.session_state.productivity.get(k, v)), min_value=0.1)
        st.session_state.productivity = prod

df = build_schedule(b, q, st.session_state.start_date, st.session_state.productivity, sunday)
end = df["Finish"].max()
months = (end - st.session_state.start_date).days / 30.4
with c2:
    m1, m2, m3 = st.columns(3)
    m1.metric("Working days", int(df["EF"].max()))
    m2.metric("Completion", end.strftime("%d %b %Y"))
    m3.metric("Duration", f"{months:.1f} months")
    st.caption("Critical activities (zero float) decide the finish date — a delay in any of them delays handover.")

g = df.copy()
g["Task"] = g["ID"] + "  " + g["Activity"]
g["Critical path"] = g["Critical"].map({True: "Critical", False: "Has float"})
fig = px.timeline(g, x_start="Start", x_end="Finish", y="Task", color="Phase", color_discrete_map=PHASE_COLORS,
                  pattern_shape="Critical path", pattern_shape_map={"Critical": "", "Has float": "/"},
                  hover_data=["Duration", "Float", "Predecessors"])
fig.update_yaxes(autorange="reversed", title=None)
fig.update_layout(height=max(500, 24 * len(g)), margin=dict(l=10, r=10, t=30, b=10),
                  legend=dict(orientation="h", y=1.04))
st.plotly_chart(fig, width="stretch")

st.dataframe(df[["ID", "Activity", "Phase", "Duration", "Predecessors", "Start", "Finish", "Float", "Critical"]],
             hide_index=True, width="stretch")
st.download_button("⬇️ Schedule (CSV)", df.to_csv(index=False), "schedule.csv", "text/csv")
with st.expander("Rules used"):
    st.markdown("- Durations = quantity ÷ crew output, rounded up to whole days.\n"
                "- Curing / de-shuttering wait of 14 days after each slab (IS 456 Cl. 11.3.1: beam soffit props 14 days).\n"
                "- Columns of the next storey start after the slab below is cast (props stay in place).\n"
                "- Masonry of a storey starts after its roof slab is de-shuttered.\n"
                "- Weather, material delays and approvals are not included — add a buffer of 10–15%.")
st.session_state["schedule_df"] = df
