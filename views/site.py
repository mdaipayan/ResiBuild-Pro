from datetime import date

import pandas as pd
import plotly.express as px
import streamlit as st

from core.estimate import materials
from core.schedule import build_schedule
from ui.state import quantities

st.title("📝 Site management")
st.caption("Entries are kept in this session. Use **Save project** in the sidebar to keep them in the project file.")
b = st.session_state.building
q = quantities()

t1, t2, t3, t4 = st.tabs(["📒 Daily site log", "📦 Material stock", "💵 Payments", "📊 Progress"])

with t1:
    sched = build_schedule(b, q, st.session_state.start_date, st.session_state.productivity)
    with st.form("log", clear_on_submit=True):
        c1, c2, c3 = st.columns(3)
        d = c1.date_input("Date", date.today())
        act = c2.selectbox("Activity", sched["Activity"].tolist())
        lab = c3.number_input("Labour on site (nos)", 0, 200, 8)
        work = st.text_input("Work done today", placeholder="e.g. Footing F2 concreted, 4.2 m³")
        c4, c5 = st.columns([1, 2])
        weather = c4.selectbox("Weather", ["Clear", "Cloudy", "Rain", "Hot"])
        rem = c5.text_input("Remarks / issues", placeholder="e.g. Cement delivery late by 1 day")
        if st.form_submit_button("➕ Add entry", type="primary"):
            new = pd.DataFrame([{"Date": str(d), "Activity": act, "Labour (nos)": lab, "Work done": work,
                                 "Weather": weather, "Remarks": rem}])
            st.session_state.site_log = pd.concat([st.session_state.site_log, new], ignore_index=True)
    st.session_state.site_log = st.data_editor(st.session_state.site_log, num_rows="dynamic",
                                               width="stretch", key="log_ed")
    st.download_button("⬇️ Site log (CSV)", st.session_state.site_log.to_csv(index=False), "site_log.csv")

with t2:
    req = materials(q)
    with st.form("rcpt", clear_on_submit=True):
        c1, c2, c3, c4, c5 = st.columns(5)
        d = c1.date_input("Date", date.today(), key="rd")
        mat = c2.selectbox("Material", req["Material"].tolist())
        qty = c3.number_input("Quantity received", 0.0, 1e6, 0.0)
        sup = c4.text_input("Supplier")
        bill = c5.text_input("Bill / challan no.")
        if st.form_submit_button("➕ Add receipt", type="primary"):
            new = pd.DataFrame([{"Date": str(d), "Material": mat, "Quantity": qty, "Supplier": sup, "Bill no.": bill}])
            st.session_state.receipts = pd.concat([st.session_state.receipts, new], ignore_index=True)
    st.session_state.receipts = st.data_editor(st.session_state.receipts, num_rows="dynamic",
                                               width="stretch", key="rc_ed")
    rec = st.session_state.receipts.copy()
    rec["Quantity"] = pd.to_numeric(rec["Quantity"], errors="coerce").fillna(0)
    got = rec.groupby("Material")["Quantity"].sum()
    stock = req.rename(columns={"Quantity": "Required"})
    stock["Received"] = stock["Material"].map(got).fillna(0.0)
    stock["Balance to procure"] = (stock["Required"] - stock["Received"]).clip(lower=0).round(1)
    stock["% received"] = (100 * stock["Received"] / stock["Required"]).round(0)
    st.subheader("Required vs received")
    st.dataframe(stock, hide_index=True, width="stretch")
    st.plotly_chart(px.bar(stock, x="Material", y="% received", color="% received", range_y=[0, 110],
                           color_continuous_scale="RdYlGn", range_color=[0, 100]), width="stretch")

with t3:
    with st.form("pay", clear_on_submit=True):
        c1, c2, c3, c4 = st.columns(4)
        d = c1.date_input("Date", date.today(), key="pd")
        to = c2.text_input("Paid to")
        purpose = c3.selectbox("Purpose", ["Labour", "Material", "Contractor bill", "Machinery", "Other"])
        amt = c4.number_input("Amount (₹)", 0.0, 1e8, 0.0, 1000.0)
        if st.form_submit_button("➕ Add payment", type="primary"):
            new = pd.DataFrame([{"Date": str(d), "Paid to": to, "Purpose": purpose, "Amount (₹)": amt}])
            st.session_state.payments = pd.concat([st.session_state.payments, new], ignore_index=True)
    st.session_state.payments = st.data_editor(st.session_state.payments, num_rows="dynamic",
                                               width="stretch", key="pay_ed")
    pay = st.session_state.payments.copy()
    pay["Amount (₹)"] = pd.to_numeric(pay["Amount (₹)"], errors="coerce").fillna(0)
    spent = pay["Amount (₹)"].sum()
    budget = st.session_state.get("boq_total")
    c1, c2 = st.columns(2)
    c1.metric("Spent so far", f"₹ {spent/1e5:.2f} lakh")
    if budget:
        c2.metric("Budget used", f"{100*spent/budget:.1f} %", f"of ₹ {budget/1e5:.2f} lakh (BOQ)", delta_color="off")
    else:
        c2.info("Open the BOQ page once to set the budget.")
    if spent > 0:
        st.plotly_chart(px.pie(pay, names="Purpose", values="Amount (₹)", hole=0.4,
                               color_discrete_sequence=px.colors.qualitative.Pastel), width="stretch")

with t4:
    st.markdown("Mark the activities that are complete to see planned vs actual progress.")
    done = st.multiselect("Completed activities", sched["Activity"].tolist(),
                          default=st.session_state.get("done_acts", []))
    st.session_state["done_acts"] = done
    total = sched["Duration"].sum()
    done_w = sched[sched["Activity"].isin(done)]["Duration"].sum()
    today = date.today()
    planned = sched[sched["Finish"] <= today]["Duration"].sum()
    c1, c2 = st.columns(2)
    c1.metric("Actual progress (by duration)", f"{100*done_w/total:.0f} %")
    c2.metric("Planned progress as of today", f"{100*planned/total:.0f} %")
    st.progress(min(done_w / total, 1.0))
    late = sched[(sched["Finish"] < today) & (~sched["Activity"].isin(done))]
    if len(late):
        st.error(f"{len(late)} activit{'y is' if len(late)==1 else 'ies are'} past the planned finish date:")
        st.dataframe(late[["ID", "Activity", "Finish", "Critical"]], hide_index=True, width="stretch")
