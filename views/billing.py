import copy
from datetime import date

import pandas as pd
import streamlit as st

from core import billing as BL

st.title("🧾 Quotation, invoice & receipt")
st.caption("One reference number per job: quotation → invoice → receipt. The client sheet of the same job uses "
           "the same number with -R0, -R1 … Downloads: A4 PDF + WhatsApp text.")

ss = st.session_state
if "billing" not in ss:
    ss.billing = BL.default_doc()
doc = ss.billing

c1, c2, c3, c4 = st.columns([1.2, 1.2, 1, 1])
doc["type"] = c1.radio("Document", BL.DOC_TYPES, index=BL.DOC_TYPES.index(doc.get("type", "Quotation")),
                       horizontal=True)
doc["ref"] = c2.text_input("Reference no.", doc.get("ref", ""),
                           help="Same number for the quotation, invoice and receipt of one job, e.g. DM/2026/001")
try:
    d0 = date.fromisoformat(str(doc.get("date")))
except ValueError:
    d0 = date.today()
doc["date"] = c3.date_input("Date", d0, format="DD/MM/YYYY").isoformat()
lang = c4.radio("WhatsApp text", ["Hinglish", "English"], horizontal=True)

with st.expander("👤 Your details (letterhead)", expanded=False):
    e = doc["engineer"]
    a1, a2 = st.columns(2)
    e["name"] = a1.text_input("Name", e.get("name", ""))
    e["title"] = a2.text_input("Qualification / title", e.get("title", ""))
    e["address"] = a1.text_input("Address", e.get("address", ""))
    e["phone"] = a2.text_input("Phone", e.get("phone", ""))
    e["email"] = a1.text_input("Email", e.get("email", ""))
    e["payment"] = a2.text_input("Payment details (UPI ID / bank)", e.get("payment", ""),
                                 help="Shown on quotation and invoice. Keep it to a UPI ID if you share the PDF widely.")
    g = doc["gst"]
    g1, g2, g3 = st.columns([1, 2, 1])
    g["on"] = g1.toggle("GST registered", g.get("on", False))
    if g["on"]:
        g["gstin"] = g2.text_input("GSTIN", g.get("gstin", ""))
        g["rate"] = g3.number_input("GST %", 0.0, 28.0, float(g.get("rate", 18.0)), 1.0)

st.subheader("Client and work")
cl = doc["client"]
b1, b2, b3 = st.columns([1.2, 1.5, 1])
cl["name"] = b1.text_input("Client name", cl.get("name", ""))
cl["address"] = b2.text_input("Client address", cl.get("address", ""))
cl["phone"] = b3.text_input("Client phone", cl.get("phone", ""))
doc["project"] = st.text_input("Subject / project", doc.get("project", ""))

items = st.data_editor(
    pd.DataFrame(doc["items"], columns=["include", "code", "desc", "amount"]), num_rows="dynamic",
    hide_index=True, width="stretch", key="bill_items",
    column_config={
        "include": st.column_config.CheckboxColumn("Show", default=True, width="small"),
        "code": st.column_config.TextColumn("No.", width="small"),
        "desc": st.column_config.TextColumn("Description of work", width="large"),
        "amount": st.column_config.NumberColumn("Amount (₹)", min_value=0.0, step=500.0, format="%.0f"),
    })
doc["items"] = items.fillna({"include": True, "code": "", "desc": "", "amount": 0.0}).to_dict("records")

p1, p2, p3 = st.columns(3)
if doc["type"] == "Quotation":
    doc["advance_pct"] = p1.number_input("Advance %", 0.0, 100.0, float(doc.get("advance_pct", 50)), 5.0)
    doc["validity_days"] = p2.number_input("Valid for (days)", 0, 365, int(doc.get("validity_days", 15)), 5)
else:
    doc["received"] = p1.number_input("Amount received so far (₹)", 0.0, 1e8, float(doc.get("received", 0)), 500.0)
notes = st.text_area("Notes (one per line)", "\n".join(doc.get("notes", [])), height=110)
doc["notes"] = [n.strip() for n in notes.splitlines() if n.strip()]

t = BL.totals(doc)
m1, m2, m3, m4 = st.columns(4)
m1.metric("Sub-total", BL.inr(t["sub"]))
m2.metric("Total", BL.inr(t["total"]))
if doc["type"] == "Quotation":
    m3.metric(f"Advance {doc['advance_pct']:g}%", BL.inr(t["advance"]))
else:
    m3.metric("Received", BL.inr(t["received"]))
    m4.metric("Balance", BL.inr(t["balance"]))
st.caption(BL.in_words(t["total"]))

safe = doc["ref"].replace("/", "-") or "document"
d1, d2 = st.columns(2)
d1.download_button(f"⬇️ {doc['type']} (PDF)", BL.pdf(doc), f"{doc['type']}_{safe}.pdf", "application/pdf",
                   type="primary", width="stretch")
msg = BL.whatsapp(doc, lang)
d2.download_button("⬇️ WhatsApp text (.txt)", msg, f"{doc['type']}_{safe}.txt", "text/plain", width="stretch")
st.code(msg, language=None)

with st.expander("Next document for this job"):
    st.markdown("Make the **invoice** when the work is delivered and the **receipt** when money comes in — the "
                "items and reference stay the same; only the type and the amount received change.")
    n1, n2 = st.columns(2)
    if n1.button("➡️ New job (next reference number)"):
        nd = BL.default_doc()
        try:
            head, num = doc["ref"].rsplit("/", 1)
            nd["ref"] = f"{head}/{int(num) + 1:03d}"
        except ValueError:
            pass
        nd["engineer"] = copy.deepcopy(doc["engineer"])
        nd["gst"] = copy.deepcopy(doc["gst"])
        nd["client"] = {"name": "", "address": "", "phone": ""}
        nd["project"] = ""
        nd["items"] = [{"include": True, "code": "A", "desc": "", "amount": 0.0}]
        ss.billing = nd
        st.session_state.pop("bill_items", None)
        st.rerun()
    n2.caption("Your details and GST setting are kept; client, work and amounts are cleared.")
st.caption("Saved with the project file (sidebar → Save project). Not legal or tax advice — check GST "
           "rules with a CA if your yearly consultancy income grows.")
