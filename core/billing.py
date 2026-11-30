"""Quotation / invoice / receipt for consultancy work — A4 PDF + WhatsApp text.

One reference number follows a job from quotation to invoice to receipt
(e.g. DM/2026/001 → sheets DM/2026/001-R0, R1 …). Amounts in ₹, Indian digit grouping,
amount in words in the Indian system (lakh, crore). GST is optional (only when registered).
"""
from __future__ import annotations

import io
from datetime import date

ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
        "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]

DOC_TYPES = ["Quotation", "Invoice", "Receipt"]


def _two(n: int) -> str:
    return ONES[n] if n < 20 else (TENS[n // 10] + (" " + ONES[n % 10] if n % 10 else ""))


def _three(n: int) -> str:
    h, r = divmod(n, 100)
    return ((ONES[h] + " Hundred" + (" " if r else "")) if h else "") + (_two(r) if r else "")


def in_words(amount: float) -> str:
    """1234567.5 → 'Rupees Twelve Lakh Thirty Four Thousand Five Hundred Sixty Seven and Fifty Paise Only'."""
    amount = round(float(amount), 2)
    rupees = int(amount)
    paise = int(round((amount - rupees) * 100))
    if rupees == 0 and paise == 0:
        return "Rupees Zero Only"
    parts = []
    crore, rest = divmod(rupees, 10 ** 7)
    lakh, rest = divmod(rest, 10 ** 5)
    thou, rest = divmod(rest, 1000)
    if crore:
        parts.append((in_words(crore).replace("Rupees ", "").replace(" Only", "") if crore > 99 else _two(crore))
                     + " Crore")
    if lakh:
        parts.append(_two(lakh) + " Lakh")
    if thou:
        parts.append(_two(thou) + " Thousand")
    if rest:
        parts.append(_three(rest))
    s = "Rupees " + " ".join(parts) if parts else "Rupees Zero"
    if paise:
        s += f" and {_two(paise)} Paise"
    return s + " Only"


def inr(x: float) -> str:
    """Indian digit grouping: 1234567 → 12,34,567."""
    neg = x < 0
    x = round(abs(float(x)), 2)
    r, p = divmod(round(x * 100), 100)
    s = str(int(r))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups) + "," + tail
    return ("-" if neg else "") + "₹ " + s + (f".{int(p):02d}" if p else "")


def _engineer() -> dict:
    from .engineer import profile, title_line
    p = profile()
    return {"name": p["name"], "title": title_line(p), "address": p["address"], "phone": p["phone"],
            "email": p["email"], "payment": p["payment"]}


def default_doc() -> dict:
    return {
        "type": "Quotation", "ref": f"DM/{date.today().year}/001", "date": date.today().isoformat(),
        "validity_days": 15,
        "engineer": _engineer(),
        "client": {"name": "Shri Yogesh Kale", "address": "Ramtek", "phone": ""},
        "project": "Structural checking and design – first floor over existing ground floor, Ramtek",
        "items": [
            {"include": True, "code": "A", "desc": "Site visit and checking of the existing ground floor "
                                                  "(lab tests, if needed, at actual cost)", "amount": 2000.0},
            {"include": True, "code": "B", "desc": "Vastu-based layout of the first floor (up to 2 revisions)",
             "amount": 2000.0},
            {"include": True, "code": "C", "desc": "Structural design of the first floor – column layout, beams, "
                                                  "slabs, footing check, reinforcement details", "amount": 6000.0},
            {"include": True, "code": "D", "desc": "Swimming pool – RCC support, waterproofing detail and extra "
                                                  "column / footing check", "amount": 3000.0},
        ],
        "gst": {"on": False, "gstin": "", "rate": 18.0},
        "advance_pct": 50.0, "received": 0.0,
        "notes": ["Strengthening design of the ground floor, if found necessary after checking, will be quoted "
                  "separately.",
                  "Work starts after the advance payment.",
                  "Drawings are issued for construction only after the final structural design."],
    }


def totals(doc: dict) -> dict:
    items = [i for i in doc.get("items", []) if i.get("include", True) and str(i.get("desc", "")).strip()]
    sub = sum(float(i.get("amount") or 0) for i in items)
    g = doc.get("gst", {})
    tax = sub * float(g.get("rate", 18)) / 100 if g.get("on") else 0.0
    total = sub + tax
    adv = total * float(doc.get("advance_pct", 0)) / 100
    rec = float(doc.get("received") or 0)
    return {"items": items, "sub": sub, "tax": tax, "total": total, "advance": adv, "received": rec,
            "balance": total - rec}


# ---------------------------------------------------------------- PDF
def _fonts():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from .fonts import _DIR, _SYS
    if "DV" in pdfmetrics.getRegisteredFontNames():
        return "DV", "DVB"
    for folder in (_DIR, _SYS):
        r, b = folder / "DejaVuSans.ttf", folder / "DejaVuSans-Bold.ttf"
        if r.exists() and b.exists():
            pdfmetrics.registerFont(TTFont("DV", str(r)))
            pdfmetrics.registerFont(TTFont("DVB", str(b)))
            from reportlab.lib.fonts import addMapping
            addMapping("DV", 0, 0, "DV")
            addMapping("DV", 1, 0, "DVB")
            addMapping("DV", 0, 1, "DV")
            addMapping("DV", 1, 1, "DVB")
            return "DV", "DVB"
    return "Helvetica", "Helvetica-Bold"


def pdf(doc: dict) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    R, B = _fonts()
    BLUE, RED, GREY = colors.HexColor("#0D47A1"), colors.HexColor("#C62828"), colors.HexColor("#455A64")
    st = {
        "name": ParagraphStyle("n", fontName=B, fontSize=17, leading=21, textColor=BLUE),
        "sub": ParagraphStyle("s", fontName=R, fontSize=9.5, leading=12.5, textColor=GREY),
        "h": ParagraphStyle("h", fontName=B, fontSize=15, leading=19, textColor=colors.black, spaceBefore=4),
        "b": ParagraphStyle("b", fontName=R, fontSize=10, leading=13.5),
        "bb": ParagraphStyle("bb", fontName=B, fontSize=10, leading=13.5),
        "small": ParagraphStyle("sm", fontName=R, fontSize=8.5, leading=11, textColor=GREY),
        "right": ParagraphStyle("r", fontName=R, fontSize=10, leading=13.5, alignment=2),
        "rightb": ParagraphStyle("rb", fontName=B, fontSize=10.5, leading=14, alignment=2),
    }
    e, c, t = doc["engineer"], doc["client"], totals(doc)
    kind = doc.get("type", "Quotation")
    buf = io.BytesIO()
    W = A4[0] - 36 * mm

    def esc(s):
        return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    story = []
    contact = " | ".join(x for x in (e.get("phone"), e.get("email")) if x)
    head = [Paragraph(esc(e.get("name")), st["name"]), Paragraph(esc(e.get("title")), st["sub"]),
            Paragraph(esc(e.get("address")) + (" | " + esc(contact) if contact else ""), st["sub"])]
    story.append(Table([[head]], colWidths=[W], style=TableStyle([
        ("LINEBELOW", (0, 0), (-1, -1), 2, BLUE), ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ("LEFTPADDING", (0, 0), (-1, -1), 0)])))
    story.append(Spacer(1, 8))
    dt = doc.get("date") or date.today().isoformat()
    try:
        dshow = date.fromisoformat(str(dt)).strftime("%d/%m/%Y")
    except ValueError:
        dshow = str(dt)
    ref_lines = [Paragraph(f"<b>{kind.upper()}</b>", st["h"]),
                 Paragraph(f"Ref. no.: <b>{esc(doc.get('ref'))}</b>", st["b"]),
                 Paragraph(f"Date: {dshow}", st["b"])]
    if kind == "Quotation" and doc.get("validity_days"):
        ref_lines.append(Paragraph(f"Valid for {int(doc['validity_days'])} days", st["small"]))
    to = [Paragraph("To,", st["b"]), Paragraph(f"<b>{esc(c.get('name'))}</b>", st["b"]),
          Paragraph(esc(c.get("address")), st["b"])]
    if c.get("phone"):
        to.append(Paragraph(esc(c["phone"]), st["b"]))
    if doc.get("gst", {}).get("on") and doc["gst"].get("gstin"):
        ref_lines.append(Paragraph(f"GSTIN: {esc(doc['gst']['gstin'])}", st["small"]))
    story.append(Table([[to, ref_lines]], colWidths=[W * 0.55, W * 0.45], style=TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)])))
    story.append(Spacer(1, 8))
    story.append(Paragraph(f"<b>Subject / project:</b> {esc(doc.get('project'))}", st["b"]))
    story.append(Spacer(1, 8))

    rows = [[Paragraph("<b>No.</b>", st["b"]), Paragraph("<b>Description of work</b>", st["b"]),
             Paragraph("<b>Amount</b>", st["rightb"])]]
    for it in t["items"]:
        rows.append([Paragraph(esc(it.get("code")), st["b"]), Paragraph(esc(it.get("desc")), st["b"]),
                     Paragraph(inr(float(it.get("amount") or 0)), st["right"])])
    rows.append(["", Paragraph("Sub-total", st["rightb"]), Paragraph(inr(t["sub"]), st["right"])])
    if doc.get("gst", {}).get("on"):
        rows.append(["", Paragraph(f"GST @ {float(doc['gst'].get('rate', 18)):g}%", st["right"]),
                     Paragraph(inr(t["tax"]), st["right"])])
    rows.append(["", Paragraph("TOTAL", st["rightb"]), Paragraph(f"<b>{inr(t['total'])}</b>", st["rightb"])])
    n_items = len(t["items"])
    tbl = Table(rows, colWidths=[W * 0.08, W * 0.67, W * 0.25], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E3F2FD")),
        ("GRID", (0, 0), (-1, n_items), 0.5, colors.HexColor("#90A4AE")),
        ("LINEABOVE", (1, n_items + 1), (-1, n_items + 1), 0.8, colors.HexColor("#90A4AE")),
        ("LINEABOVE", (1, -1), (-1, -1), 1.2, BLUE), ("LINEBELOW", (1, -1), (-1, -1), 1.2, BLUE),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    story.append(tbl)
    story.append(Spacer(1, 6))
    story.append(Paragraph(f"<b>Amount in words:</b> {in_words(t['total'])}", st["b"]))
    story.append(Spacer(1, 8))

    pay = []
    if kind == "Quotation" and doc.get("advance_pct"):
        pay.append(f"Advance {float(doc['advance_pct']):g}% = <b>{inr(t['advance'])}</b> before start of work; "
                   f"balance {inr(t['total'] - t['advance'])} on delivery.")
    if kind == "Invoice":
        pay.append(f"Amount received: {inr(t['received'])} &nbsp;&nbsp; <b>Balance due: {inr(t['balance'])}</b>")
    if kind == "Receipt":
        pay.append(f"Received with thanks from <b>{esc(c.get('name'))}</b> the sum of <b>{inr(t['received'])}</b> "
                   f"({in_words(t['received'])}) against the above work. Balance: {inr(t['balance'])}.")
    for p_ in pay:
        story.append(Paragraph(p_, st["b"]))
    if e.get("payment") and kind != "Receipt":
        story.append(Spacer(1, 4))
        story.append(Paragraph(f"<b>Payment details:</b> {esc(e['payment'])}", st["b"]))
    notes = [n for n in doc.get("notes", []) if str(n).strip()]
    if notes:
        story.append(Spacer(1, 8))
        story.append(Paragraph("<b>Notes</b>", st["b"]))
        for k, n in enumerate(notes, 1):
            story.append(Paragraph(f"{k}. {esc(n)}", st["b"]))
    if not doc.get("gst", {}).get("on"):
        story.append(Spacer(1, 6))
        story.append(Paragraph("Not registered under GST.", st["small"]))
    story.append(Spacer(1, 30))
    story.append(Table([["", [Paragraph("For " + esc(e.get("name")), st["bb"]), Spacer(1, 26),
                              Paragraph("(Signature)", st["small"])]]],
                       colWidths=[W * 0.6, W * 0.4]))

    def footer(canvas, _doc):
        canvas.saveState()
        canvas.setFont(R, 7.5)
        canvas.setFillColor(GREY)
        canvas.drawString(18 * mm, 10 * mm, f"{kind} {doc.get('ref', '')} | {e.get('name', '')}")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {_doc.page}")
        canvas.restoreState()

    SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                      bottomMargin=18 * mm, title=f"{kind} {doc.get('ref', '')}",
                      author=e.get("name", "")).build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


# ---------------------------------------------------------------- WhatsApp text
def whatsapp(doc: dict, lang: str = "Hinglish") -> str:
    t, c, e = totals(doc), doc["client"], doc["engineer"]
    kind = doc.get("type", "Quotation")
    first = (c.get("name") or "").replace("Shri ", "").split(" ")[0]
    hi = lang == "Hinglish"
    greet = f"{first} bhau, namaskar 🙏" if hi else f"Dear {c.get('name')},"
    lines = [greet]
    if kind == "Quotation":
        lines.append("Kaam aur fees:" if hi else "Scope of work and fees:")
    elif kind == "Invoice":
        lines.append(f"Bill ({doc.get('ref')}):" if hi else f"Invoice ({doc.get('ref')}):")
    else:
        lines.append(f"Payment mil gaya, dhanyavaad 🙏 ({doc.get('ref')})" if hi
                     else f"Payment received with thanks ({doc.get('ref')}).")
    if kind != "Receipt":
        for it in t["items"]:
            lines.append(f"({it.get('code')}) {it.get('desc')} – {inr(float(it.get('amount') or 0))}")
        if doc.get("gst", {}).get("on"):
            lines.append(f"GST {float(doc['gst'].get('rate', 18)):g}% – {inr(t['tax'])}")
        lines.append(f"Total – {inr(t['total'])}")
    if kind == "Quotation" and doc.get("advance_pct"):
        lines.append(f"{float(doc['advance_pct']):g}% advance ({inr(t['advance'])}) ke baad kaam shuru karte hai."
                     if hi else f"Work starts after {float(doc['advance_pct']):g}% advance ({inr(t['advance'])}).")
    if kind == "Invoice":
        lines.append(f"Mila: {inr(t['received'])} | Baaki: {inr(t['balance'])}" if hi
                     else f"Received: {inr(t['received'])} | Balance due: {inr(t['balance'])}")
    if kind == "Receipt":
        lines.append(f"Mila: {inr(t['received'])} | Baaki: {inr(t['balance'])}" if hi
                     else f"Received: {inr(t['received'])} | Balance: {inr(t['balance'])}")
    if e.get("payment") and kind != "Receipt":
        lines.append(e["payment"])
    lines += ["", f"– {e.get('name')}", f"Ref: {doc.get('ref')}"]
    return "\n".join(lines)
