"""Client sheet: turn plan-check findings into a simple marked plan + a WhatsApp message.

The engineer's findings (technical, one per item) are grouped into a few plain-language
points (e.g. all "no window" rooms → one point), written in English or Hinglish, with
numbered markers on the drawing. Everything is editable before export:
  * points  — include / number / colour / title / text / marker positions (% of the page)
  * header  — client name, title, subtitle, footer note
  * message — the WhatsApp text (generated from the points, then free to edit)

Marker positions are stored as percentages of the full page image, so they do not
depend on the zoom used to render the drawing.
"""
from __future__ import annotations

import io
import re
import textwrap

COLOURS = {"Red": "#D32F2F", "Orange": "#EF6C00", "Blue": "#1565C0", "Purple": "#6A1B9A", "Grey": "#455A64",
           "Green": "#2E7D32"}
CAT_COLOUR = {"Structure": "Red", "Ventilation": "Orange", "Room size": "Orange", "Drawing": "Blue",
              "Vastu": "Purple"}

# group key → (match function on message, colour, {lang: (title, text template)})
TEXTS = {
    "col_offset": ("Red", {
        "English": ("Columns not in line", "These columns are not on the line of the other columns. They must "
                                           "sit exactly on the ground-floor columns, otherwise they become "
                                           "floating columns (unsafe)."),
        "Hinglish": ("Column line match nahi", "Ye column baaki columns ki line me nahi hai. GF ke column ke "
                                               "theek upar aane chahiye, warna floating column banega (unsafe)."),
    }),
    "floating": ("Red", {
        "English": ("Floating column", "No column below this column on the lower floor. It must be shifted onto a "
                                       "lower column. IS 1893 (Amd 2, 2020) does not allow floating columns in the "
                                       "frame that resists earthquake — a transfer beam is not an option here."),
        "Hinglish": ("Floating column", "Is column ke neeche, neeche wale floor me column nahi hai. Ise neeche ke "
                                        "column par shift karna hoga. IS 1893 (Amendment 2, 2020) ke hisaab se "
                                        "floating column allowed nahi hai — beam par column nahi chalega."),
    }),
    "long_span": ("Red", {
        "English": ("Column missing / long span", "Here a column is missing, so the beam span becomes about {span} m. "
                                                  "The beam will be very deep and heavy. Column positions to be "
                                                  "fixed after seeing the ground floor."),
        "Hinglish": ("Yahan column nahi", "Beam ka span lagbhag {span} m ho raha hai – beam bahut gehri/bhari "
                                          "lagegi. Column position GF dekh ke tay karenge."),
    }),
    "no_window": ("Orange", {
        "English": ("No window", "{rooms}: no window. A window is needed for light and air "
                                 "(must for the kitchen)."),
        "Hinglish": ("Window nahi", "{rooms} me window nahi hai – hawa aur roshni ke liye window chahiye "
                                    "(kitchen me zaroor)."),
    }),
    "small_window": ("Orange", {
        "English": ("Window too small", "{rooms}: window area less than 1/10 of the floor area."),
        "Hinglish": ("Window chhoti", "{rooms}: window floor area ke 1/10 se kam hai – badi karni chahiye."),
    }),
    "ventilator": ("Orange", {
        "English": ("Bathroom ventilator", "{rooms}: ventilator is small or missing — keep about 0.6 × 0.6 m."),
        "Hinglish": ("Bathroom ventilator", "{rooms}: ventilator chhota ya nahi hai – lagbhag 0.6 × 0.6 m rakho."),
    }),
    "room_size": ("Orange", {
        "English": ("Room too small", "{rooms}: smaller than the NBC minimum size."),
        "Hinglish": ("Room chhota", "{rooms}: NBC ke minimum size se chhota hai."),
    }),
    "open_area": ("Blue", {
        "English": ("Clarify '{name}'", "Is this area roofed or open? It changes the loads and the design."),
        "Hinglish": ("'{name}' clear karo", "Is jagah chhat hai ya khula? Isse load aur design badalta hai."),
    }),
    "schedule": ("Blue", {
        "English": ("Door / window count", "Opening schedule and plan do not match: {items}."),
        "Hinglish": ("Door / window ginti", "Schedule aur plan me ginti match nahi: {items}."),
    }),
    "spelling": ("Grey", {
        "English": ("Spelling", "{words}"),
        "Hinglish": ("Spelling", "{words}"),
    }),
    "vastu": ("Purple", {
        "English": ("Vastu", "{items}. The layout has to be changed to suit the existing columns."),
        "Hinglish": ("Vastu", "{items}. Layout existing columns ke hisab se badalna padega."),
    }),
}

# ready-made points the plan reader cannot detect (engineer adds them by hand)
EXTRA = {
    "Swimming pool": ("Blue", {
        "English": ("Swimming pool", "About 7–8 tonnes. No column / beam line under it — needs its own RCC "
                                     "support and waterproofing design."),
        "Hinglish": ("Swimming pool", "7–8 ton wazan. Neeche column/beam ki line nahi hai – alag RCC support "
                                      "aur waterproofing ka design chahiye.")}),
    "Water tank on roof": ("Blue", {
        "English": ("Water tank", "Place the tank over columns / beams, not in the middle of a slab."),
        "Hinglish": ("Water tank", "Tank column/beam ke upar rakho, slab ke beech me nahi.")}),
    "Ground floor check needed": ("Red", {
        "English": ("Ground floor check", "The ground floor was built for one storey. Its columns and footings "
                                          "must be checked before adding a floor."),
        "Hinglish": ("GF checking zaroori", "Ground floor ek hi floor ke hisab se bana hoga – upar ka load "
                                            "uthayega ya nahi, column aur footing check karna padega.")}),
    "Floating column": ("Red", {
        "English": ("Floating column", "This column has no column below it — shift it or design a transfer beam."),
        "Hinglish": ("Floating column", "Is column ke neeche column nahi hai – shift karo ya alag beam design "
                                        "karni padegi.")}),
    "Staircase": ("Blue", {
        "English": ("Staircase", "Check the stair width, riser / tread and headroom."),
        "Hinglish": ("Seedhi (staircase)", "Seedhi ki chaudai, riser/tread aur upar ki unchai check karni hai.")}),
    "Balcony / cantilever": ("Orange", {
        "English": ("Balcony cantilever", "Long cantilever — needs proper back-span and top steel."),
        "Hinglish": ("Balcony (cantilever)", "Lamba cantilever hai – andar tak beam/saria (top steel) chahiye.")}),
    "Road traffic vibration": ("Orange", {
        "English": ("Road traffic vibration", "Heavy vehicles near the house shake the floors. Long spans make it "
                                              "worse — stiffer beams / extra columns, flexible waterproofing for the "
                                              "pool, and a crack check of the ground floor are needed."),
        "Hinglish": ("Road ki vibration", "Bhari gaadiyon se floor hilta hai. Lambe span me zyada – beam majboot / "
                                          "extra column, pool ki waterproofing flexible, aur GF ki cracks check "
                                          "karni padegi.")}),
    "Blank point": ("Grey", {"English": ("New point", "Write here"), "Hinglish": ("Naya point", "Yahan likho")}),
}


def extra_point(name: str, lang: str, no: int) -> dict:
    colour, t = EXTRA[name]
    title, text = t[lang]
    return {"include": True, "no": no, "colour": colour, "title": title, "text": text, "markers": "50,50"}


ZONE_HI = {"N": "North", "NE": "North-East", "E": "East", "SE": "South-East", "S": "South", "SW": "South-West",
           "W": "West", "NW": "North-West", "Centre": "Centre (Brahmasthan)"}


def _key(f) -> str | None:
    m = f["msg"]
    if f["sev"] == "info":
        return None
    if "FLOATING COLUMN" in m:
        return "floating"
    if "off the column line" in m:
        return "col_offset"
    if m.startswith("Column row") or m.startswith("Beam span"):
        return "long_span"
    if "has no window" in m or "has no ventilator" in m:
        return "no_window"
    if "< 1/10 of floor area" in m:
        return "small_window"
    if "ventilator" in m:
        return "ventilator"
    if f["cat"] == "Room size":
        return "room_size"
    if "state whether" in m:
        return "open_area"
    if m.startswith("Opening ") and "schedule says" in m:
        return "schedule"
    if m.startswith("Spelling"):
        return "spelling"
    if f["cat"] == "Vastu":
        return "vastu"
    return "other"


def _room(m: str) -> str:
    name = re.split(r"[\(:,]| \d", m, maxsplit=1)[0].strip()
    return name.title()


def build_points(plan, findings: list, lang: str = "Hinglish", page_size=None) -> list:
    """Group findings into editable client points. Markers are (x%, y%) of the page image."""
    W, H = page_size or (1, 1)
    groups: dict = {}
    order: list = []
    for f in findings:
        k = _key(f)
        if k is None:
            continue
        gk = k if k != "other" else f"other{f['no']}"
        if k == "open_area":
            gk = f"open_area{f['no']}"
        if gk not in groups:
            groups[gk] = {"key": k, "items": [], "markers": []}
            order.append(gk)
        groups[gk]["items"].append(f)
        if f.get("x") is not None and f.get("y") is not None:
            px, py = plan.to_px(f["x"], f["y"])
            groups[gk]["markers"].append((round(100 * px / W, 1), round(100 * py / H, 1)))
    rank = {"col_offset": 0, "floating": 0, "long_span": 1, "no_window": 2, "small_window": 2, "ventilator": 3,
            "room_size": 3, "open_area": 4, "schedule": 5, "vastu": 6, "spelling": 7, "other": 8}
    order.sort(key=lambda g: rank[groups[g]["key"]])
    pts = []
    for n, gk in enumerate(order, 1):
        g = groups[gk]
        k, its = g["key"], g["items"]
        if k == "other":
            colour = CAT_COLOUR.get(its[0]["cat"], "Grey")
            title, text = its[0]["cat"], its[0]["msg"]
        else:
            colour, tmpl = TEXTS[k]
            title, text = tmpl[lang]
            spans = [float(x) for f in its for x in re.findall(r"span (\d+\.\d+) m", f["msg"])]
            rooms = []
            for f in its:
                r = _room(f["msg"])
                if r not in rooms:
                    rooms.append(r)
            words = []
            if k == "spelling":
                for f in its:
                    a = re.search(r"'(.+?)'", f["msg"])
                    b2 = re.search(r"→ '(.+?)'", f["msg"])
                    if a and b2:
                        words.append(a.group(1) + " → " + b2.group(1).upper())
            items = []
            if k == "vastu":
                for f in its:
                    mm = re.match(r"(.+?) \((.+?)\) is in the (\w+) .*preferred (.+)$", f["msg"])
                    if mm:
                        nm, typ, z, pref = mm.groups()
                        if lang == "Hinglish":
                            items.append(f"{typ} {ZONE_HI.get(z, z)} me hai; Vastu me "
                                         f"{', '.join(ZONE_HI.get(p.strip(), p.strip()) for p in pref.split(','))} better")
                        else:
                            items.append(f"{typ} is in the {ZONE_HI.get(z, z)}; Vastu prefers "
                                         f"{', '.join(ZONE_HI.get(p.strip(), p.strip()) for p in pref.split(','))}")
            if k == "schedule":
                items = [f["msg"].replace("Opening ", "").rstrip(".") for f in its]
            name = ""
            if k == "open_area":
                mm = re.search(r"'(.+?)'", its[0]["msg"])
                name = mm.group(1).title() if mm else "Open area"
            joiner = " aur " if lang == "Hinglish" else " and "
            fill = {"span": f"{max(spans):.1f}" if spans else "5.5",
                    "rooms": joiner.join([", ".join(rooms[:-1]), rooms[-1]]) if len(rooms) > 1 else (rooms[0] if rooms else ""),
                    "words": ", ".join(words), "items": "; ".join(items), "name": name}
            title, text = title.format(**fill), text.format(**fill)
        pts.append({"include": True, "no": n, "colour": colour, "title": title, "text": text,
                    "markers": "; ".join(f"{x:.1f},{y:.1f}" for x, y in g["markers"])})
    return pts


def ordered(points: list, renumber: bool = False) -> list:
    """Shown points sorted by their No.; with renumber=True they become 1, 2, 3 … without gaps."""
    def num(p):
        try:
            return float(p.get("no") or 0)
        except (TypeError, ValueError):
            return 0.0
    shown = [dict(p) for p in points if p.get("include", True) and str(p.get("title", "")).strip()]
    shown.sort(key=num)
    if renumber:
        for k, p in enumerate(shown, 1):
            p["no"] = k
    else:
        for p in shown:
            p["no"] = int(num(p)) if num(p) == int(num(p)) else num(p)
    return shown


def set_marker(points: list, no, x: float, y: float, mode: str = "replace") -> list:
    """Return a copy of points with the marker of point `no` replaced (or one added) at (x %, y %)."""
    out = []
    for p in points:
        p = dict(p)
        if str(p.get("no")) == str(no) or (isinstance(no, (int, float)) and _num(p.get("no")) == float(no)):
            pos = f"{x:.1f},{y:.1f}"
            if mode == "add" and str(p.get("markers") or "").strip():
                p["markers"] = f"{p['markers']}; {pos}"
            else:
                p["markers"] = pos
        out.append(p)
    return out


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return -1.0


def parse_markers(s) -> list:
    out = []
    for part in str(s or "").split(";"):
        nums = re.findall(r"-?\d+(?:\.\d+)?", part)
        if len(nums) >= 2:
            out.append((float(nums[0]), float(nums[1])))
    return out


def _content_box(im, pad=20):
    from PIL import ImageChops, Image
    bg = Image.new(im.mode, im.size, (255, 255, 255))
    diff = ImageChops.difference(im, bg).convert("L").point(lambda v: 255 if v > 30 else 0)
    bb = diff.getbbox()
    if not bb:
        return (0, 0, im.width, im.height)
    return (max(bb[0] - pad, 0), max(bb[1] - pad, 0), min(bb[2] + pad, im.width), min(bb[3] + pad, im.height))


def render(page_png: bytes, points: list, header: dict, crop_pct=None, show_grid: bool = False,
           hide_title_block_pct: float = 0.0) -> bytes:
    """Marked plan (left) + numbered legend (right) + footer note → PNG bytes.

    crop_pct: (left, top, right, bottom) in % of the page; None = automatic content box.
    hide_title_block_pct: cut this % off the bottom of the page first (title block / border).
    """
    from PIL import Image, ImageDraw, ImageFont

    from .fonts import font

    page = Image.open(io.BytesIO(page_png)).convert("RGB")
    W, H = page.size
    if hide_title_block_pct > 0:
        page = page.crop((0, 0, W, int(H * (1 - hide_title_block_pct / 100))))
    d = ImageDraw.Draw(page)
    s = max(W, H) / 1800                     # scale for marker size
    pts = ordered(points)
    if show_grid:
        for k in range(0, 101, 5):
            c = "#90CAF9" if k % 10 else "#1E88E5"
            x, y = W * k / 100, H * k / 100
            d.line([(x, 0), (x, H)], fill=c, width=1)
            d.line([(0, y), (W, y)], fill=c, width=1)
            if k % 10 == 0:
                d.text((x + 3, 3), str(k), fill="#0D47A1", font=font(int(18 * s), True))
                d.text((3, y + 3), str(k), fill="#0D47A1", font=font(int(18 * s), True))
    r = int(24 * s)
    for p in pts:
        col = COLOURS.get(p.get("colour"), COLOURS["Grey"])
        for x, y in parse_markers(p.get("markers")):
            X, Y = W * x / 100, H * y / 100
            d.ellipse([X - r, Y - r, X + r, Y + r], fill=col, outline="white", width=max(2, int(3 * s)))
            d.text((X, Y), str(p["no"]), fill="white", font=font(int(26 * s), True), anchor="mm")
    if crop_pct:
        l, t, rr, b = crop_pct
        box = (int(W * l / 100), int(page.height * t / 100), int(W * rr / 100), int(page.height * b / 100))
    else:
        box = _content_box(page)
    plan = page.crop(box)

    # legend
    LW = max(820, int(plan.width * 0.55))
    fs = max(24, int(plan.height / 60))
    wrap = max(28, int(LW / (fs * 0.58)) - 4)
    lines_h = 0
    blocks = []
    for p in pts:
        body = textwrap.fill(str(p.get("text", "")), wrap)
        blocks.append((p, body))
        lines_h += int(fs * 1.5) + (body.count("\n") + 1) * int(fs * 1.35) + int(fs * 1.4)
    footer = textwrap.fill(str(header.get("footer", "")), wrap) if header.get("footer") else ""
    head_h = int(fs * 4.5)
    foot_h = (footer.count("\n") + 1) * int(fs * 1.35) + int(fs * 1.6) if footer else 0
    eng_full = str(header.get("engineer", "")).strip()
    sig = [x.strip() for x in eng_full.split(",", 1)] if eng_full else []
    if str(header.get("contact", "")).strip():
        sig.append(str(header["contact"]).strip())
    sig = [x for x in sig if x]
    meta = " | ".join(x for x in (f"Ref: {header['ref']}" if header.get("ref") else "",
                                  f"Date: {header['date']}" if header.get("date") else "") if x)
    stamp = str(header.get("stamp", "")).strip()
    sig_lines = sig + ([meta] if meta else []) + ([stamp] if stamp else [])
    sig_h = (len(sig_lines) * int(fs * 1.3) + int(fs * 2.2)) if sig_lines else 0
    H2 = max(plan.height, head_h + lines_h + foot_h + sig_h + 80)
    out = Image.new("RGB", (plan.width + LW + 60, H2), "white")
    out.paste(plan, (0, 0))
    o = ImageDraw.Draw(out)
    x0, y = plan.width + 40, 30
    o.text((x0, y), str(header.get("title", "")), fill="#0D47A1", font=font(int(fs * 1.45), True))
    y += int(fs * 2.0)
    if header.get("subtitle"):
        o.text((x0, y), str(header["subtitle"]), fill="#555555", font=font(fs))
    y = head_h
    for p, body in blocks:
        col = COLOURS.get(p.get("colour"), COLOURS["Grey"])
        rr = int(fs * 0.95)
        o.ellipse([x0, y, x0 + 2 * rr, y + 2 * rr], fill=col)
        o.text((x0 + rr, y + rr), str(p["no"]), fill="white", font=font(int(fs * 1.05), True), anchor="mm")
        o.text((x0 + 2 * rr + 16, y + 2), str(p["title"]), fill=col, font=font(int(fs * 1.15), True))
        y += int(fs * 1.9)
        o.multiline_text((x0 + 2 * rr + 16, y), body, fill="#222222", font=font(fs), spacing=int(fs * 0.35))
        y += (body.count("\n") + 1) * int(fs * 1.35) + int(fs * 1.4)
    if footer:
        o.rectangle([x0 - 10, y, out.width - 20, y + foot_h], fill="#FFF8E1", outline="#F9A825", width=3)
        o.multiline_text((x0 + 8, y + int(fs * 0.6)), footer, fill="#5D4037", font=font(fs, True),
                         spacing=int(fs * 0.35))
        y += foot_h
    if sig_lines:
        y = max(y + int(fs * 0.8), H2 - sig_h)
        o.line([(x0 - 10, y), (out.width - 20, y)], fill="#90A4AE", width=2)
        y += int(fs * 0.5)
        for k, line in enumerate(sig_lines):
            is_stamp = stamp and line == stamp
            o.text((x0, y), line, fill="#C62828" if is_stamp else ("#263238" if k == 0 else "#455A64"),
                   font=font(int(fs * (1.0 if k == 0 else 0.85)), k == 0 or is_stamp))
            y += int(fs * 1.3)
    if meta:
        # own strip under everything, so the reference never covers drawing text and survives a crop
        strip = int(fs * 1.6)
        full = Image.new("RGB", (out.width, out.height + strip), "white")
        full.paste(out, (0, 0))
        fo = ImageDraw.Draw(full)
        fo.rectangle([0, out.height, full.width, full.height], fill="#ECEFF1")
        fo.text((16, out.height + strip // 2), meta + (f" | {eng_full}" if eng_full else "")
                + (f" | {stamp}" if stamp else ""), fill="#37474F", font=font(int(fs * 0.75)), anchor="lm")
        out = full
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()


def to_pdf(png: bytes, dpi: int = 200) -> bytes:
    """Wrap the sheet in a one-page PDF (landscape-friendly, prints well, opens on any phone)."""
    from PIL import Image
    im = Image.open(io.BytesIO(png)).convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "PDF", resolution=dpi)
    return buf.getvalue()


def message(points: list, client: str, lang: str = "Hinglish", top: str = "1", sign: dict | None = None) -> str:
    pts = ordered(points)
    high = [str(p["no"]) for p in pts if p.get("colour") == "Red"]
    imp = " aur ".join(high) if lang == "Hinglish" else " and ".join(high)
    if lang == "Hinglish":
        lines = [f"{client}, map me jo points mile wo is photo me number ke saath mark kar diye hai 👆"]
        if high:
            lines.append(f"Sabse zaroori {imp} hai (column / structure).")
        lines += ["", *[f"{p['no']}) {p['title']}" for p in pts], "",
                  "Inka final solution GF ka plan, footing ki details aur site visit ke baad denge 🙏"]
    else:
        lines = [f"{client}, the points found in the plan are marked with numbers in this picture 👆"]
        if high:
            lines.append(f"Most important: {imp} (columns / structure).")
        lines += ["", *[f"{p['no']}) {p['title']}" for p in pts], "",
                  "The final solution will follow after the ground-floor plan, footing details and a site visit 🙏"]
    sign = sign or {}
    tail = [x for x in (sign.get("engineer", ""), f"Ref: {sign['ref']}" if sign.get("ref") else "") if x]
    if tail:
        lines += ["", "– " + tail[0]] + tail[1:]
    return "\n".join(lines)
