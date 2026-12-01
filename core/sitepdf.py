"""Site drawing set (A3 landscape PDF): notes, layout, beams, slabs, columns, BBS — with a title block.

Everything is generated from the current design and detailing; nothing is copied from codes.
"""
from __future__ import annotations

import io
from datetime import date

from core import detailing as dt
from core import detailing_draw as dd
from core.billing import _fonts
from core.engineer import name_tag, profile

A3 = (420 * 2.83465, 297 * 2.83465)          # points
MM = 2.83465


def general_notes(b, res: dict, ductile: bool, client: str) -> list[str]:
    fr = res.get("frame", {})
    sbc = getattr(b, "sbc", 0)
    notes = [
        "All dimensions are in mm and levels in m unless noted. Do not scale from the drawing; ask the engineer "
        "if a dimension is missing.",
        f"Concrete M{b.fck:.0f} (design mix or nominal mix as approved); steel Fe {b.fy:.0f}D bars to IS 1786.",
        f"Clear cover: footings {b.clear_cover_footing:.0f}, columns {b.clear_cover_col:.0f}, beams "
        f"{b.clear_cover_beam:.0f}, slabs {b.clear_cover_slab:.0f}. Use one concrete cover block per point.",
        f"Footings rest at {b.footing_depth:.2f} m below ground on soil of safe bearing capacity {sbc:.0f} kN/m². "
        "If the soil at that depth is different (filled soil, black cotton soil, water), stop and inform the engineer.",
        "Bends: internal radius 4φ for main bars (6φ above 25 mm), 2φ for links. Links closed with 135° hooks "
        "and 8φ (min. 75 mm) straight legs. Bend cold; do not re-straighten bent bars.",
        "Cutting lengths in the schedule are rounded up to the next 25 mm; bending tolerances per IS 2502.",
        "Laps only where shown in the schedule, never at the same section for all bars. Lap length as given in "
        "the remarks. Tie crossing bars with 0.9 mm (or thicker) annealed binding wire.",
        "Column bars: starters on the footing mat with the L-leg; lifts lapped as shown. Keep columns vertical "
        "and on grid within ±10 mm.",
        "No holes, sleeves or chases in beams within 2 × depth of a column face or through the top/bottom third "
        "of the depth; slab cut-outs only where shown with trimming bars.",
        "Formwork removal (IS 456 Cl. 11.3.1, Amd 5) — OPC / PPC or fly-ash cement: column, beam sides 16–24 h; "
        "slab soffit 3 / 7 days; beam soffit 7 / 10 days; props under slabs up to 4.5 m 7 / 10 days, over 4.5 m "
        "14 days; props under beams up to 6 m 14 days, over 6 m 21 days. Re-prop at once after each panel.",
        "Cure concrete for at least 7 days (OPC) or 10 days (PPC / fly ash) by keeping it continuously wet.",
        "Call the engineer for inspection before concreting: footings, column starters, each floor slab and beams, "
        "balcony / pool support beams.",
    ]
    if ductile:
        notes.insert(7, "Earthquake ductile detailing (IS 13920) applies: close links near beam ends and column "
                        "ends as shown in yellow zones; links 135° hooks; no laps in the yellow zones or in joints.")
    if fr:
        notes.append(f"Design basis: 3D frame, IS 1893 zone {b.seismic_zone} ({fr.get('frame_type', '')}), "
                     f"wind per IS 875-3 (Vb = {b.wind_speed:.0f} m/s)" + ("." if b.wind_on else " — wind off."))
    if getattr(b, "cantilevers", None):
        notes.append("Balconies: keep props under cantilever slabs until the concrete reaches full design "
                     "strength (28 days) and the floor slab behind is cast and cured.")
    return notes


def build(b, res: dict, ductile: bool, client: str = "", drawing_no: str = "S", revision: str = "R0",
          issue_date: date | None = None, purpose: str = "FOR CONSTRUCTION") -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    from reportlab.platypus import Paragraph, Table, TableStyle
    from reportlab.lib.styles import ParagraphStyle

    F, FB = _fonts()
    det = dt.building_bbs(b, res, ductile)
    issue_date = issue_date or date.today()
    eng = profile()
    W, H = A3
    buf = io.BytesIO()
    cv = canvas.Canvas(buf, pagesize=A3)
    cv.setTitle(f"{b.name} — structural drawings")
    sheets = []                         # (title, painter)
    margin = 10 * MM
    tb_h = 28 * MM

    def frame(title, sheet_no, total):
        cv.setLineWidth(1.2)
        cv.rect(margin, margin, W - 2 * margin, H - 2 * margin)
        # title block
        x0, y0, w = W - margin - 190 * MM, margin, 190 * MM
        cv.setLineWidth(0.8)
        cv.rect(x0, y0, w, tb_h)
        for xx in (x0 + 62 * MM, x0 + 130 * MM):
            cv.line(xx, y0, xx, y0 + tb_h)
        cv.setFont(FB, 9)
        cv.drawString(x0 + 2 * MM, y0 + tb_h - 5 * MM, (b.name or "Project")[:38])
        cv.setFont(F, 7.5)
        cv.drawString(x0 + 2 * MM, y0 + tb_h - 10 * MM, f"Client: {client}"[:44])
        cv.drawString(x0 + 2 * MM, y0 + tb_h - 15 * MM, f"Site: {b.location}"[:44])
        cv.drawString(x0 + 2 * MM, y0 + 3 * MM, "Structural drawings – RCC")
        cv.setFont(FB, 8.5)
        cv.drawString(x0 + 64 * MM, y0 + tb_h - 5 * MM, title[:40])
        cv.setFont(F, 7.5)
        cv.drawString(x0 + 64 * MM, y0 + tb_h - 10 * MM, f"Sheet {drawing_no}-{sheet_no:02d} of {total}")
        cv.drawString(x0 + 64 * MM, y0 + tb_h - 15 * MM, f"Rev {revision} · {issue_date:%d-%m-%Y} · Scale NTS")
        cv.setFont(FB, 7.5)
        cv.drawString(x0 + 64 * MM, y0 + 3 * MM, purpose)
        cv.setFont(FB, 7.5)
        cv.drawString(x0 + 132 * MM, y0 + tb_h - 5 * MM, "Designed & checked by")
        cv.setFont(F, 7)
        tag = name_tag(eng)
        import textwrap
        lines = textwrap.wrap(tag, 40)[:3]
        if eng.get("phone"):
            lines = lines[:2] + [eng["phone"][:40]]
        for k, line in enumerate(lines):
            cv.drawString(x0 + 132 * MM, y0 + tb_h - (9 + 3.6 * k) * MM, line)
        cv.drawString(x0 + 132 * MM, y0 + 3 * MM, "Sign: ______________________")
        cv.setFont(F, 6.5)
        cv.setFillColor(colors.HexColor("#616161"))
        cv.drawString(margin + 2 * MM, margin + 2 * MM,
                      "Generated with ResiBuild from the current design. Read with the bar bending schedule. "
                      "Any change at site must be approved by the engineer.")
        cv.setFillColor(colors.black)

    def image(png: bytes, x, y, w, h):
        img = ImageReader(io.BytesIO(png))
        iw, ih = img.getSize()
        s = min(w / iw, h / ih)
        cv.drawImage(img, x + (w - iw * s) / 2, y + (h - ih * s) / 2, iw * s, ih * s, mask="auto")

    def table(rows, x, y_top, col_w, font=6.6, head_bg="#ECEFF1"):
        t = Table(rows, colWidths=col_w, repeatRows=1)
        t.setStyle(TableStyle([
            ("FONT", (0, 0), (-1, -1), F, font), ("FONT", (0, 0), (-1, 0), FB, font),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(head_bg)),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#9E9E9E")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 1.2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2)]))
        tw, th = t.wrapOn(cv, sum(col_w), H)
        t.drawOn(cv, x, y_top - th)
        return th

    area_x, area_y = margin + 4 * MM, margin + tb_h + 4 * MM
    area_w, area_h = W - 2 * margin - 8 * MM, H - 2 * margin - tb_h - 8 * MM

    # ---------------- sheet: notes + index
    def p_notes():
        cv.setFont(FB, 14)
        cv.drawString(area_x, area_y + area_h - 6 * MM, f"{b.name} — Structural drawings")
        cv.setFont(F, 9)
        cv.drawString(area_x, area_y + area_h - 12 * MM,
                      f"{['G', 'G+1', 'G+2'][b.n_storeys - 1]} RCC framed house · {b.location} · client {client}")
        st = ParagraphStyle("n", fontName=F, fontSize=8.2, leading=10.5)
        y = area_y + area_h - 20 * MM
        cv.setFont(FB, 10)
        cv.drawString(area_x, y, "GENERAL NOTES")
        y -= 3 * MM
        for k, n in enumerate(general_notes(b, res, ductile, client), start=1):
            p = Paragraph(f"{k}. {n}", st)
            _, ph = p.wrapOn(cv, area_w * 0.58, H)
            y -= ph + 1.2 * MM
            p.drawOn(cv, area_x, y)
        # index
        cv.setFont(FB, 10)
        ix = area_x + area_w * 0.63
        cv.drawString(ix, area_y + area_h - 20 * MM, "DRAWING INDEX")
        rows = [["Sheet", "Title"]] + [[f"{drawing_no}-{i:02d}", t] for i, (t, _) in enumerate(sheets, start=1)]
        table(rows, ix, area_y + area_h - 23 * MM, [22 * MM, 105 * MM], font=7.5)
        # steel summary
        by = dt.steel_by_member(det)
        summ = dt.summary(dt.all_bars(det), 0.03)
        rows = [["φ (mm)", "Length (m)", "Weight (kg)", "+3 % (kg)", "12 m bars"]] + \
               [[r_["φ (mm)"], r_["Total length (m)"], r_["Weight (kg)"], r_["With 3% wastage (kg)"],
                 r_["12 m bars (approx.)"]] for r_ in summ]
        rows.append(["Total", "", f"{sum(r_['Weight (kg)'] for r_ in summ):,.0f}",
                     f"{sum(r_['With 3% wastage (kg)'] for r_ in summ):,.0f}", ""])
        cv.setFont(FB, 10)
        yy = area_y + area_h - 23 * MM - (len(sheets) + 1) * 4.2 * MM - 10 * MM
        cv.drawString(ix, yy, "REINFORCEMENT QUANTITY (from the bar bending schedule)")
        th = table(rows, ix, yy - 3 * MM, [20 * MM, 26 * MM, 26 * MM, 26 * MM, 22 * MM], font=7.5)
        cv.setFont(F, 7.5)
        cv.drawString(ix, yy - 6 * MM - th, "By member (kg): " + ", ".join(f"{k} {v:,.0f}" for k, v in by.items()))
    sheets.append(("General notes and index", p_notes))

    # ---------------- sheet: layout + schedules
    def p_layout():
        image(dd.layout_plan(b, res, det), area_x, area_y, area_w * 0.58, area_h)
        x = area_x + area_w * 0.60
        y = area_y + area_h
        cv.setFont(FB, 10)
        cv.drawString(x, y - 5 * MM, "COLUMN SCHEDULE")
        rows = [["Type", "Columns", "Size", "Main bars", "Ties"]]
        for ct in det["columns"]["types"]:
            tie = next(z for z in ct["bars"] if z.position.startswith("Ties"))
            rows.append([ct["name"].split()[2], Paragraph(", ".join(ct["names"]),
                                                          ParagraphStyle("c", fontName=F, fontSize=6.5)),
                         f"{ct['bc']:.0f}×{ct['Dc']:.0f}", f"{ct['n']}-{ct['phi']}φ",
                         Paragraph(f"{tie.phi}φ: {tie.remark}", ParagraphStyle("c", fontName=F, fontSize=6.3))])
        th = table(rows, x, y - 8 * MM, [12 * MM, 36 * MM, 18 * MM, 18 * MM, 82 * MM])
        y = y - 8 * MM - th - 8 * MM
        cv.setFont(FB, 10)
        cv.drawString(x, y, "FOOTING SCHEDULE")
        rows = [["Type", "Footings", "Size (m)", "Bars"]]
        fsz = {f["id"]: f for f in res["footings"]}
        stp = ParagraphStyle("c", fontName=F, fontSize=6.3, leading=7.2)
        for t in det["footings"].get("types", []):
            f0 = fsz.get(t["ids"][0], {})
            bar_txt = "; ".join(f"{z.mark} {z.n_per}-{z.phi}φ {z.position.split('(')[0].strip()}" for z in t["bars"][:6])
            rows.append([t["tag"], Paragraph(", ".join(t["ids"]), stp), f0.get("size", ""), Paragraph(bar_txt, stp)])
        th = table(rows, x, y - 3 * MM, [12 * MM, 40 * MM, 32 * MM, 82 * MM])
        if det["footings"]["notes"]:
            cv.setFont(F, 7)
            for k, n in enumerate(det["footings"]["notes"]):
                cv.drawString(x, y - 6 * MM - th - 4 * k * MM, n[:120])
    sheets.append(("Column & footing layout", p_layout))

    # ---------------- beam elevations, 3 per sheet, by level
    beams = det["beams"]
    for lvl in dict.fromkeys(d_["line"].level for d_ in beams):
        lb = [d_ for d_ in beams if d_["line"].level == lvl]
        for k in range(0, len(lb), 3):
            chunk = lb[k:k + 3]

            def p_beams(chunk=chunk):
                h = area_h / 3
                for i, d_ in enumerate(chunk):
                    yb = area_y + area_h - (i + 1) * h
                    image(dd.beam_elevation(d_), area_x, yb, area_w * 0.80, h)
                    image(dd.beam_section(d_, "support"), area_x + area_w * 0.81, yb + h / 2, area_w * 0.09, h / 2)
                    image(dd.beam_section(d_, "mid"), area_x + area_w * 0.90, yb + h / 2, area_w * 0.09, h / 2)
                    import textwrap
                    st_n = ParagraphStyle("bn", fontName=F, fontSize=6.3, leading=7.4)
                    p_ = Paragraph("<br/>".join(n.replace("&", "&amp;") for n in d_["notes"][:5]), st_n)
                    _, ph = p_.wrapOn(cv, area_w * 0.18, h)
                    p_.drawOn(cv, area_x + area_w * 0.81, yb + h / 2 - 2 * MM - ph)
            sheets.append((f"Beams – {lvl} ({k // 3 + 1})", p_beams))

    # ---------------- slabs
    for sd in det["slabs"]:
        def p_slab(sd=sd):
            image(dd.slab_plan(sd, b), area_x, area_y, area_w * 0.70, area_h)
            cv.setFont(F, 7.5)
            y = area_y + area_h - 5 * MM
            for n in sd["notes"] + ["Short-span bottom bars in the outer (lowest) layer.",
                                    "Top bars over shared edges listed once (west/south panel)."]:
                cv.drawString(area_x + area_w * 0.71, y, n[:80])
                y -= 4 * MM
        sheets.append((f"Slab reinforcement – {sd['level']}", p_slab))

    # ---------------- columns, 3 per sheet
    cts = det["columns"]["types"]
    for k in range(0, len(cts), 3):
        chunk = cts[k:k + 3]

        def p_cols(chunk=chunk):
            w = area_w / 3
            for i, ct in enumerate(chunk):
                xb = area_x + i * w
                image(dd.column_elevation(ct, b), xb, area_y + area_h * 0.25, w * 0.72, area_h * 0.75)
                image(dd.column_section(ct), xb + w * 0.72, area_y + area_h * 0.55, w * 0.26, area_h * 0.4)
                cv.setFont(F, 6.8)
                lines = [f"Lap {ct['lap']:.0f} mm; starter leg {ct['foot']:.0f}; roof leg {ct['head']:.0f}"] + \
                        [f"{z.mark}: {z.n_per}-{z.phi}φ {z.position.replace('Main bars — ', '')}, "
                         f"L = {z.length:.0f}" for z in ct["bars"]]
                for j, ln in enumerate(lines[:12]):
                    cv.drawString(xb + 2 * MM, area_y + area_h * 0.23 - j * 3.6 * MM, ln[:62])
        sheets.append((f"Columns ({k // 3 + 1})", p_cols))

    # ---------------- footing details, 2 per sheet
    ctmap = {n: ct for ct in det["columns"]["types"] for n in ct["names"]}
    fts = det["footings"].get("types", [])
    for k in range(0, len(fts), 2):
        chunk = fts[k:k + 2]

        def p_ftg(chunk=chunk):
            h = area_h / 2
            for i, ft in enumerate(chunk):
                png = dd.footing_detail(ft, b, ctmap.get(ft.get("column")))
                image(png, area_x, area_y + area_h - (i + 1) * h, area_w, h)
        sheets.append((f"Footing details ({k // 2 + 1})", p_ftg))

    # ---------------- BBS tables
    allb = dt.all_bars(det)
    per = 46
    head = ["Member", "Mark", "Position", "φ", "Shape", "A", "B", "C", "No./mem", "Mem", "Total", "Cut L (mm)",
            "Tol.", "Total m", "kg", "Remarks"]
    cw = [52, 14, 46, 7, 12, 13, 11, 11, 13, 9, 11, 17, 15, 15, 13, 125]
    for k in range(0, len(allb), per):
        chunk = allb[k:k + per]

        def p_bbs(chunk=chunk):
            st = ParagraphStyle("r", fontName=F, fontSize=5.8, leading=6.6)
            rows = [head]
            for z in chunk:
                r_ = z.row()
                rows.append([Paragraph(r_["Member"], st), r_["Bar mark"], Paragraph(r_["Position"], st),
                             r_["φ (mm)"], r_["Shape"], r_["A"] if r_["A"] is not None else "",
                             r_["B"] if r_["B"] is not None else "", r_["C"] if r_["C"] is not None else "",
                             r_["No./member"], r_["Members"], r_["Total no."], r_["Cutting length (mm)"],
                             r_["Tolerance (mm)"], r_["Total length (m)"], r_["Weight (kg)"],
                             Paragraph(r_["Remarks"], st)])
            table(rows, area_x, area_y + area_h, [c * MM * area_w / (sum(cw) * MM) for c in cw], font=6.0)
            cv.setFont(F, 6.5)
            cv.drawString(area_x, area_y + 2 * MM, "Shapes: A straight · L one 90° bend (A run, B leg) · U both ends "
                          "(B, A, C) · LINK closed, 135° hooks (A × B outside) · TIE cross-tie · CHAIR. "
                          "Dimensions outside, mm.")
        sheets.append((f"Bar bending schedule ({k // per + 1})", p_bbs))

    total = len(sheets)
    for i, (title, painter) in enumerate(sheets, start=1):
        frame(title, i, total)
        painter()
        cv.showPage()
    cv.save()
    return buf.getvalue()
