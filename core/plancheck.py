"""Automatic check of an architectural floor plan (vector PDF from CAD, or DXF).

1. Read   – text with positions and line segments (PDF via PyMuPDF, page rotation applied; DXF via ezdxf,
            blocks exploded). Everything is converted to metres, x to the right, y up.
2. Scale  – PDF plots are often "fit to paper", so the scale is calibrated from the drawing itself: every
            dimension text (34'-7", 10.54 …) is matched with the dimension line it sits on (gaps for the text
            bridged); the ratio most dimensions agree on wins. A title scale (1:100) is only the fallback.
3. Parse  – columns (crossed-square symbols), rooms (name + "W M X H M" label), opening tags and the opening
            schedule, stairs ("UP"), all text for spelling.
4. Check  – column grid (offset / floating columns, partial rows, long spans), room sizes (NBC 2016 Part 3),
            windows and ventilation (NBC Part 8: openings ≥ 1/10 floor area), opening schedule counts,
            spelling, Vastu from room positions, and the grid for ResiBuild's structural design.

Heuristic by nature: results depend on how the drawing was made. Every finding is a prompt for an engineer.
"""
from __future__ import annotations

import collections
import difflib
import io
import math
import re
from dataclasses import dataclass, field

import numpy as np

FT = 0.3048


# --------------------------------------------------------------------------
# reading
# --------------------------------------------------------------------------
@dataclass
class Raw:
    texts: list            # dict(t, x, y, w, h) in drawing units (PDF points, y down for PDF)
    segs: np.ndarray       # (n, 4) x1 y1 x2 y2 in drawing units
    kind: str              # "pdf" or "dxf"
    y_down: bool
    png: bytes | None = None
    zoom: float = 1.0       # pixels per drawing unit for png
    origin: tuple = (0.0, 0.0)   # drawing-unit coordinate of pixel (0, 0) (dxf render)


def read_pdf(data: bytes, page_no: int = 0, zoom: float = 1.6) -> Raw:
    import pymupdf as fitz
    doc = fitz.open(stream=data, filetype="pdf")
    p = doc[page_no]
    M = p.rotation_matrix
    segs = []
    for d in p.get_drawings():
        for it in d["items"]:
            if it[0] == "l":
                a, b = it[1] * M, it[2] * M
                segs.append((a.x, a.y, b.x, b.y))
            elif it[0] == "re":
                r = it[1]
                q = [fitz.Point(r.x0, r.y0) * M, fitz.Point(r.x1, r.y0) * M,
                     fitz.Point(r.x1, r.y1) * M, fitz.Point(r.x0, r.y1) * M]
                segs += [(q[k].x, q[k].y, q[(k + 1) % 4].x, q[(k + 1) % 4].y) for k in range(4)]
            elif it[0] == "c":                       # Bezier → chord (door swings)
                a, b = it[1] * M, it[4] * M
                segs.append((a.x, a.y, b.x, b.y))
    texts = []
    for bl in p.get_text("dict")["blocks"]:
        if bl["type"] != 0:
            continue
        for ln in bl["lines"]:
            t = " ".join(s["text"] for s in ln["spans"]).strip()
            if not t:
                continue
            r = fitz.Rect(ln["bbox"]) * M
            texts.append({"t": t, "x": (r.x0 + r.x1) / 2, "y": (r.y0 + r.y1) / 2,
                          "w": abs(r.x1 - r.x0), "h": abs(r.y1 - r.y0)})
    pix = p.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
    return Raw(texts, np.array(segs, float).reshape(-1, 4), "pdf", True, pix.tobytes("png"), zoom)


def read_dxf(data: bytes) -> Raw:
    import ezdxf
    from ezdxf import recover
    doc, _ = recover.read(io.BytesIO(data))
    msp = doc.modelspace()
    segs, texts = [], []

    def add(e):
        t = e.dxftype()
        if t == "LINE":
            segs.append((e.dxf.start.x, e.dxf.start.y, e.dxf.end.x, e.dxf.end.y))
        elif t in ("LWPOLYLINE", "POLYLINE"):
            pts = [(p[0], p[1]) for p in (e.get_points("xy") if t == "LWPOLYLINE" else
                                          [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices])]
            closed = e.closed if t == "LWPOLYLINE" else e.is_closed
            if closed and pts:
                pts.append(pts[0])
            segs.extend((a[0], a[1], b[0], b[1]) for a, b in zip(pts, pts[1:]))
        elif t in ("TEXT", "MTEXT"):
            s = e.plain_text() if t == "MTEXT" else e.dxf.text
            ins = e.dxf.insert
            h = e.dxf.char_height if t == "MTEXT" else e.dxf.height
            for k, line in enumerate(str(s).split("\n")):
                if line.strip():
                    texts.append({"t": line.strip(), "x": ins.x + 0.3 * h * len(line), "y": ins.y - k * 1.4 * h,
                                  "w": 0.6 * h * len(line), "h": h})
        elif t == "INSERT":
            try:
                for v in e.virtual_entities():
                    add(v)
            except Exception:
                pass
    for e in msp:
        add(e)
    return Raw(texts, np.array(segs, float).reshape(-1, 4), "dxf", False)


# --------------------------------------------------------------------------
# scale
# --------------------------------------------------------------------------
def dim_value(t: str):
    t = t.replace("’", "'").replace("”", '"').strip()
    m = re.match(r"^(\d+)'(?:\s*-?\s*(\d+(?:\.\d+)?)\")?$", t)
    if m:
        return (int(m.group(1)) + float(m.group(2) or 0) / 12) * FT
    m = re.match(r"^(\d+\.\d+)\s*(?:M|m)?$", t)
    if m and 0.5 < float(m.group(1)) < 200:
        return float(m.group(1))
    return None


def calibrate(raw: Raw):
    """Drawing units per metre, from dimension texts and their dimension lines. Returns (u_per_m, support)."""
    S = raw.segs
    dxs, dys = np.abs(S[:, 2] - S[:, 0]), np.abs(S[:, 3] - S[:, 1])
    horiz = (dys <= 0.002 * dxs) & (dxs > 0)
    vert = (dxs <= 0.002 * dys) & (dys > 0)
    ratios = []
    for tx in raw.texts:
        v = dim_value(tx["t"])
        if not v:
            continue
        best = 0.0
        band = 3.0 * tx["h"] + 1e-9
        for orient, mask in (("h", horiz), ("v", vert)):
            sub = S[mask]
            if orient == "h":
                near = sub[np.abs(sub[:, 1] - tx["y"]) < band]
                keys, a0, a1, c, gap = np.round(near[:, 1], 1), np.minimum(near[:, 0], near[:, 2]), \
                    np.maximum(near[:, 0], near[:, 2]), tx["x"], tx["w"] + 4 * tx["h"]
            else:
                near = sub[np.abs(sub[:, 0] - tx["x"]) < band]
                keys, a0, a1, c, gap = np.round(near[:, 0], 1), np.minimum(near[:, 1], near[:, 3]), \
                    np.maximum(near[:, 1], near[:, 3]), tx["y"], tx["h"] + 4 * tx["h"]
            groups = collections.defaultdict(list)
            for k, s0, s1 in zip(keys, a0, a1):
                if s1 - s0 > 1e-6:
                    groups[k].append((s0, s1))
            for iv in groups.values():
                iv.sort()
                runs = []
                for s0, s1 in iv:
                    if runs and s0 <= runs[-1][1] + gap:
                        runs[-1][1] = max(runs[-1][1], s1)
                    else:
                        runs.append([s0, s1])
                for s0, s1 in runs:
                    if s0 - tx["h"] <= c <= s1 + tx["h"] and s1 - s0 > 4 * tx["h"]:
                        best = max(best, s1 - s0)
        if best:
            ratios.append((best / v, tx["t"]))
    if not ratios:
        return None, []
    rs = [r for r, _ in ratios]
    best = max(rs, key=lambda r0: sum(1 for r in rs if abs(r - r0) / r0 < 0.02))
    sup = sorted({t for r, t in ratios if abs(r - best) / best < 0.02})
    inl = [r for r in rs if abs(r - best) / best < 0.02]
    return float(np.median(inl)), sup


def title_scale(raw: Raw):
    for tx in raw.texts:
        m = re.search(r"1\s*:\s*(\d{2,4})", tx["t"])
        if m:
            return int(m.group(1))
    return None


# --------------------------------------------------------------------------
# plan model in metres
# --------------------------------------------------------------------------
@dataclass
class Plan:
    raw: Raw
    upm: float                       # drawing units per metre
    support: list
    texts: list = field(default_factory=list)       # in metres
    segs: np.ndarray = None
    columns: list = field(default_factory=list)     # dict(x, y, sx, sy)
    rooms: list = field(default_factory=list)
    tags: list = field(default_factory=list)
    schedule: dict = field(default_factory=dict)
    ups: list = field(default_factory=list)
    offset: tuple = (0.0, 0.0)       # metres: plan origin (first column) in drawing coordinates

    def to_px(self, x, y):
        """plan metres → pixel of the rendered page."""
        x, y = x + self.offset[0], y + self.offset[1]
        u = x * self.upm
        v = -y * self.upm if self.raw.y_down else y * self.upm
        if self.raw.y_down:
            return u * self.raw.zoom, v * self.raw.zoom
        return (u - self.raw.origin[0]) * self.raw.zoom, (self.raw.origin[1] - v) * self.raw.zoom


def to_metres(raw: Raw, upm: float):
    sgn = -1.0 if raw.y_down else 1.0
    texts = [{**t, "x": t["x"] / upm, "y": sgn * t["y"] / upm, "w": t["w"] / upm, "h": t["h"] / upm}
             for t in raw.texts]
    S = raw.segs.copy() / upm
    S[:, 1] *= sgn
    S[:, 3] *= sgn
    return texts, S


def detect_columns(S: np.ndarray):
    """Crossed-square column symbols: two diagonals of opposite slope sharing a midpoint, size 0.15–1.0 m."""
    dx, dy = S[:, 2] - S[:, 0], S[:, 3] - S[:, 1]
    ax, ay = np.abs(dx), np.abs(dy)
    L = np.hypot(dx, dy)
    ok = (L > 0.15) & (L < 1.5) & (ax > 0.05) & (ay > 0.05) & (ax / np.maximum(ay, 1e-9) > 0.5) & \
         (ax / np.maximum(ay, 1e-9) < 2.0)
    D = S[ok]
    if not len(D):
        return []
    mx, my = (D[:, 0] + D[:, 2]) / 2, (D[:, 1] + D[:, 3]) / 2
    sx, sy = np.abs(D[:, 2] - D[:, 0]), np.abs(D[:, 3] - D[:, 1])
    slope = np.sign((D[:, 2] - D[:, 0]) * (D[:, 3] - D[:, 1]))
    marks = []
    used = set()
    for i in range(len(D)):
        if i in used:
            continue
        close = np.where((np.abs(mx - mx[i]) < 0.03) & (np.abs(my - my[i]) < 0.03) & (slope != slope[i]) &
                         (np.abs(sx - sx[i]) < 0.03) & (np.abs(sy - sy[i]) < 0.03))[0]
        close = [j for j in close if j not in used]
        if close:
            used.update([i, close[0]])
            marks.append({"x": float(mx[i]), "y": float(my[i]), "sx": float(sx[i]), "sy": float(sy[i])})
    if not marks:
        return []
    # keep the dominant symbol size (columns); drop small X marks (hob, taps) and duplicates
    sizes = np.array([min(m["sx"], m["sy"]) for m in marks])
    ref = np.median(sizes[sizes >= 0.6 * sizes.max()])
    cols = [m for m, s in zip(marks, sizes) if s > 0.6 * ref]
    out = []
    for c in cols:
        if not any(abs(c["x"] - o["x"]) < 0.05 and abs(c["y"] - o["y"]) < 0.05 for o in out):
            out.append(c)
    return out


SIZE_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*M\s*[X×x]\s*(\d+(?:\.\d+)?)\s*M$", re.I)
FEET_RE = re.compile(r"^\d+'\s*-?\d*\"?\s*F?\s*[X×x]", re.I)
TAG_RE = re.compile(r"^(?:[A-Z]{1,2}\d{0,2})$")


def parse(plan: Plan):
    texts = plan.texts
    # ---- opening schedule rows: tag + ≥ 2 decimals on the same row ----
    sched = {}
    used_sched = set()
    for k, t in enumerate(texts):
        if not TAG_RE.match(t["t"]):
            continue
        row = [u for u in texts if abs(u["y"] - t["y"]) < 0.6 * t["h"] and u is not t]
        toks = [{"t": tok, "x": u["x"] + i * 1e-3} for u in row for i, tok in enumerate(u["t"].split())]
        nums = sorted([u for u in toks if re.match(r"^\d+\.\d+$", u["t"]) and u["x"] > t["x"]], key=lambda u: u["x"])
        ints = sorted([u for u in toks if re.match(r"^\d{1,3}$", u["t"])], key=lambda u: u["x"])
        desc = " ".join(u["t"] for u in sorted(row, key=lambda u: u["x"]) if re.search(r"[A-Za-z]{3,}", u["t"]))
        is_row = re.search(r"DOOR|WINDOW|VENT|OPENIN|GLAZ|SHUTTER|LOUVR|ROLLING", desc, re.I) and \
            not any(SIZE_RE.match(u["t"]) for u in row)
        if len(nums) >= 2 and is_row:
            after = [u for u in ints if u["x"] > nums[1]["x"]]
            sched[t["t"]] = {"length": float(nums[0]["t"]), "height": float(nums[1]["t"]),
                             "count": int(after[0]["t"]) if after else None, "desc": desc,
                             "window": bool(re.search(r"WINDOW|VENT|LOUVR", desc, re.I)),
                             "opening": bool(re.search(r"OPENING|OPENINIG|OPENINGS?", desc, re.I)) and
                             not re.search(r"DOOR", desc, re.I)}
            used_sched.add(k)
    plan.schedule = sched
    # ---- tags on the plan ----
    names = set(sched) or None
    plan.tags = [t for k, t in enumerate(texts) if k not in used_sched and TAG_RE.match(t["t"])
                 and (names is None and re.match(r"^(D|W|V)\d*$", t["t"]) or (names and t["t"] in names))]
    # ---- rooms ----
    rooms = []
    taken = set()
    for t in texts:
        m = SIZE_RE.match(t["t"])
        if not m:
            continue
        w, h = float(m.group(1)), float(m.group(2))
        cands = [u for u in texts if u is not t and re.search(r"[A-Za-z]{3,}", u["t"]) and not SIZE_RE.match(u["t"])
                 and not FEET_RE.match(u["t"]) and abs(u["x"] - t["x"]) < max(w, 2.5) / 2
                 and 0 < u["y"] - t["y"] < 1.6 and id(u) not in taken]
        if not cands:
            continue
        nm = min(cands, key=lambda u: math.hypot(u["x"] - t["x"], u["y"] - t["y"]))
        taken.add(id(nm))
        rooms.append({"name": nm["t"].upper(), "w": w, "h": h, "area": w * h,
                      "x": (nm["x"] + t["x"]) / 2, "y": (nm["y"] + t["y"]) / 2})
    plan.rooms = rooms
    plan.ups = [t for t in texts if t["t"].upper() == "UP"]
    return plan


def load(data: bytes, filename: str, upm_override: float | None = None, dxf_units_per_m: float = 1000.0) -> Plan:
    raw = read_pdf(data) if filename.lower().endswith(".pdf") else read_dxf(data)
    if upm_override:
        upm, sup = upm_override, ["user value"]
    elif raw.kind == "pdf":
        upm, sup = calibrate(raw)
        if not upm:
            sc = title_scale(raw) or 100
            upm, sup = 72 / 25.4 * 1000 / sc, [f"title scale 1:{sc} (no dimension could be matched)"]
    else:
        upm, sup = dxf_units_per_m, ["DXF drawing units"]
    if raw.kind == "dxf":                       # render a picture for the markup
        raw = render_dxf(raw)
    texts, S = to_metres(raw, upm)
    cols = detect_columns(S)
    ox = min((c["x"] for c in cols), default=float(S[:, [0, 2]].min()) if len(S) else 0.0)
    oy = min((c["y"] for c in cols), default=float(S[:, [1, 3]].min()) if len(S) else 0.0)
    for t in texts:
        t["x"] -= ox
        t["y"] -= oy
    if len(S):
        S[:, [0, 2]] -= ox
        S[:, [1, 3]] -= oy
    for c in cols:
        c["x"] -= ox
        c["y"] -= oy
    plan = Plan(raw, upm, sup, texts, S)
    plan.offset = (ox, oy)
    plan.columns = cols
    return parse(plan)


def render_dxf(raw: Raw, width_px: int = 1800) -> Raw:
    from PIL import Image, ImageDraw
    S = raw.segs
    if not len(S):
        return raw
    x0, x1 = min(S[:, 0].min(), S[:, 2].min()), max(S[:, 0].max(), S[:, 2].max())
    y0, y1 = min(S[:, 1].min(), S[:, 3].min()), max(S[:, 1].max(), S[:, 3].max())
    z = width_px / max(x1 - x0, 1e-9)
    im = Image.new("RGB", (width_px + 40, int((y1 - y0) * z) + 40), "white")
    d = ImageDraw.Draw(im)
    for a, b, c, e in S:
        d.line([(20 + (a - x0) * z, 20 + (y1 - b) * z), (20 + (c - x0) * z, 20 + (y1 - e) * z)], fill="black")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    raw.png, raw.zoom, raw.origin = buf.getvalue(), z, (x0 - 20 / z, y1 + 20 / z)
    return raw


# --------------------------------------------------------------------------
# checks
# --------------------------------------------------------------------------
def cluster(vals, tol):
    out = []
    for v in sorted(vals):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [float(np.mean(c)) for c in out]


def room_type(name):
    n = name.upper()
    for key, typ in (("PUJA", "Pooja"), ("POOJA", "Pooja"), ("KITCHEN", "Kitchen"), ("BATH", "Toilet / bath"),
                     ("TOILET", "Toilet / bath"), ("W.C", "Toilet / bath"), ("WC", "Toilet / bath"),
                     ("STAIR", "Staircase"), ("STORE", "Store"), ("DINING", "Dining"), ("STUDY", "Study"),
                     ("BED", "Bedroom"), ("LIVING", "Living"), ("DRAWING", "Living"), ("HALL", "Living"),
                     ("BALCON", "Balcony / verandah"), ("VERANDA", "Balcony / verandah"), ("PORCH", "Parking"),
                     ("PARKING", "Parking"), ("GARAGE", "Parking"), ("CHANGING", "Store"), ("DRESS", "Store"),
                     ("LOBBY", "Open / lobby"), ("PASSAGE", "Open / lobby")):
        if key in n:
            return typ
    return None


HABITABLE = {"Bedroom", "Living", "Dining", "Study", "Master bedroom"}
VOCAB = set("""ROOM ROOMS BED BEDROOM BATH BATHROOM TOILET KITCHEN LIVING HALL DINING DRAWING PUJA POOJA PLACE STORE
STAIR STAIRCASE BALCONY PORCH AREA OPEN CHANGING DRESSING PASSAGE LOBBY PARKING GARAGE VERANDAH TERRACE UP DOWN
SCHEDULE FOR OPENING OPENINGS DOOR DOORS WINDOW WINDOWS VENTILATION VENTILATOR VENTILATORS DOUBLE SINGLE FULLY
PANELLED PANELED FLUSH GLAZED STEEL ALUMINIUM ALUMINUM WOODEN TEAK SLIDING LENGTH HEIGHT DESCRIPTION NAME NO SR
FIRST GROUND SECOND THIRD FLOOR PLAN SCALE PROJECT OWNER NORTH DRAWING TITLE ENGINEER PROPOSED CIVIL CONTRACTOR
CONSTRUCTION WARD LAYOUT FEET SLAB LEVEL SHRI SMT MAHATMA ROAD PLOT SECTION ELEVATION COLUMN BEAM FOOTING""".split())


def run_checks(plan: Plan, lower: Plan | None = None, north_deg: float = 0.0) -> dict:
    F = []

    def add(cat, sev, msg, x=None, y=None):
        F.append({"cat": cat, "sev": sev, "msg": msg, "x": x, "y": y})

    cols = plan.columns
    # ---------------- column grid ----------------
    grid = {"x": [], "y": [], "x_spans": [], "y_spans": []}
    if len(cols) >= 4:
        xs = cluster([c["x"] for c in cols], 0.08)
        ys = cluster([c["y"] for c in cols], 0.08)
        on_x = {gx: [c for c in cols if abs(c["x"] - gx) <= 0.08] for gx in xs}
        on_y = {gy: [c for c in cols if abs(c["y"] - gy) <= 0.08] for gy in ys}
        # misaligned lines: two grid lines closer than 1.0 m
        main_x = [gx for gx in xs if len(on_x[gx]) >= 2]
        for a, b_ in zip(xs, xs[1:]):
            if b_ - a < 1.0:
                minor = a if len(on_x[a]) < len(on_x[b_]) else b_
                major = b_ if minor == a else a
                for c in on_x[minor]:
                    add("Structure", "high", f"Column at ({c['x']:.2f}, {c['y']:.2f}) m is {abs(minor-major)*1000:.0f} mm "
                        f"off the column line at x = {major:.2f} m — beams will be cranked or columns eccentric. "
                        "Check it sits on a column of the floor below.", c["x"], c["y"])
        for a, b_ in zip(ys, ys[1:]):
            if b_ - a < 1.0:
                minor = a if len(on_y[a]) < len(on_y[b_]) else b_
                major = b_ if minor == a else a
                for c in on_y[minor]:
                    add("Structure", "high", f"Column at ({c['x']:.2f}, {c['y']:.2f}) m is {abs(minor-major)*1000:.0f} mm "
                        f"off the column row at y = {major:.2f} m.", c["x"], c["y"])
        # partial rows / lines
        nmax_x = max(len(v) for v in on_y.values())
        for gy, cs in on_y.items():
            if 1 < len(cs) < nmax_x - 1 and len(cs) <= 2:
                add("Structure", "medium", f"Column row at y = {gy:.2f} m has only {len(cs)} columns — the column "
                    "lines that miss this row get long beam spans; check them.", cs[0]["x"], gy)
        # long spans along each main line
        for gx in main_x:
            yy = sorted(c["y"] for c in on_x[gx])
            for a, b_ in zip(yy, yy[1:]):
                if b_ - a > 5.0:
                    add("Structure", "high" if b_ - a > 6.0 else "medium",
                        f"Beam span {b_-a:.2f} m on column line x = {gx:.2f} m (y {a:.2f} → {b_:.2f}) — deeper beam "
                        "(≈ L/10) and slab deflection check needed.", gx, (a + b_) / 2)
        main_y = [gy for gy in ys if len(on_y[gy]) >= 2]
        for gy in main_y:
            xx = sorted(c["x"] for c in on_y[gy])
            for a, b_ in zip(xx, xx[1:]):
                if b_ - a > 5.0:
                    add("Structure", "high" if b_ - a > 6.0 else "medium",
                        f"Beam span {b_-a:.2f} m on column row y = {gy:.2f} m.", (a + b_) / 2, gy)
        # regular grid for design: lines closer than 1 m form one group (counts added, best-supported line
        # kept); groups with few columns (stray columns, partial rows) are dropped, except the outer lines
        def design_lines(vals, on):
            groups = []
            for v in vals:
                if groups and v - groups[-1][-1] < 1.0:
                    groups[-1].append(v)
                else:
                    groups.append([v])
            counts = [sum(len(on[v]) for v in g) for g in groups]
            reps = [max(g, key=lambda v: len(on[v])) for g in groups]
            top = max(counts)
            return [r for k, (r, c) in enumerate(zip(reps, counts))
                    if c >= max(2, 0.5 * top) or k in (0, len(groups) - 1)]
        gxs, gys = design_lines(xs, on_x), design_lines(ys, on_y)
        grid = {"x": gxs, "y": gys, "x_spans": [round(b_ - a, 2) for a, b_ in zip(gxs, gxs[1:])],
                "y_spans": [round(b_ - a, 2) for a, b_ in zip(gys, gys[1:])]}
    else:
        add("Structure", "medium", f"Only {len(cols)} column symbols were recognised — draw columns as crossed "
            "squares (or check the scale) to get the grid checks.")
    # ---------------- floating columns (lower floor uploaded) ----------------
    if lower is not None and lower.columns and cols:
        best = (0, 0.0, 0.0)
        for cu in cols:
            for cl in lower.columns:
                dx, dy = cl["x"] - cu["x"], cl["y"] - cu["y"]
                n = sum(any(abs(c["x"] + dx - d["x"]) < 0.15 and abs(c["y"] + dy - d["y"]) < 0.15
                            for d in lower.columns) for c in cols)
                if n > best[0]:
                    best = (n, dx, dy)
        n, dx, dy = best
        for c in cols:
            if not any(abs(c["x"] + dx - d["x"]) < 0.15 and abs(c["y"] + dy - d["y"]) < 0.15 for d in lower.columns):
                add("Structure", "high", f"FLOATING COLUMN: column at ({c['x']:.2f}, {c['y']:.2f}) m has no column below "
                    "it on the lower-floor plan — needs a designed transfer beam; avoid in seismic zones III–V "
                    "(IS 1893 vertical irregularity).", c["x"], c["y"])
        add("Structure", "info", f"Lower-floor plan matched: {n} of {len(cols)} columns line up "
            f"(shift {dx:.2f}, {dy:.2f} m).")
    # ---------------- rooms: NBC sizes ----------------
    rooms = plan.rooms
    for r in rooms:
        r["type"] = room_type(r["name"])
        r["label"] = f"{r['name']} ({r['w']:.2f}×{r['h']:.2f} m)"
    beds = [r for r in rooms if r["type"] == "Bedroom"]
    if beds:
        max(beds, key=lambda r: r["area"])["type"] = "Master bedroom"
    hab = sorted([r for r in rooms if r["type"] in HABITABLE and "OPEN" not in r["name"]], key=lambda r: -r["area"])
    for k, r in enumerate(hab):
        need, wmin = (9.5, 2.4) if k == 0 else (7.5, 2.1)
        if r["area"] < need - 0.05 or min(r["w"], r["h"]) < wmin - 0.01:
            add("Room size", "medium", f"{r['name']} {r['w']:.2f} × {r['h']:.2f} m ({r['area']:.1f} m²) is below the NBC "
                f"2016 Part 3 minimum ({need} m², width {wmin} m) — check local bye-laws.", r["x"], r["y"])
    for r in rooms:
        if r["type"] == "Kitchen" and (r["area"] < 5.0 or min(r["w"], r["h"]) < 1.8):
            add("Room size", "medium", f"Kitchen {r['area']:.1f} m² below NBC minimum (5.0 m², width 1.8 m).", r["x"], r["y"])
        if r["type"] == "Toilet / bath" and (r["area"] < 1.8 or min(r["w"], r["h"]) < 1.2):
            add("Room size", "low", f"{r['name']} {r['area']:.1f} m² small for a bathroom (NBC 1.8 m², width 1.2 m).",
                r["x"], r["y"])
    # ---------------- windows / ventilation ----------------
    win_tags = [t for t in plan.tags if plan.schedule.get(t["t"], {}).get("window") or
                (not plan.schedule and re.match(r"^(W|V)\d*$", t["t"]))]
    for r in rooms:
        r["windows"] = []
    for t in win_tags:
        best, bd = None, 1e9
        for r in rooms:
            if abs(t["x"] - r["x"]) <= r["w"] / 2 + 0.9 and abs(t["y"] - r["y"]) <= r["h"] / 2 + 0.9:
                d = math.hypot(t["x"] - r["x"], t["y"] - r["y"])
                if d < bd:
                    best, bd = r, d
        if best:
            best["windows"].append(t["t"])
    for r in rooms:
        if r["type"] is None or "OPEN" in r["name"] or r["type"] in ("Balcony / verandah", "Parking", "Store", "Pooja"):
            continue
        area_w = sum(plan.schedule.get(w, {}).get("length", 1.0) * plan.schedule.get(w, {}).get("height", 1.0)
                     for w in r["windows"])
        if r["type"] == "Toilet / bath":
            if not r["windows"]:
                add("Ventilation", "high", f"{r['label']} has no ventilator / window — needs one opening to outside "
                    "(or a duct with exhaust).", r["x"], r["y"])
            elif area_w < 0.37:
                add("Ventilation", "low", f"{r['label']}: ventilator {area_w:.2f} m² — about 0.37 m² is the usual bye-law "
                    "minimum; check.", r["x"], r["y"])
            continue
        need = r["area"] / 10
        if not r["windows"]:
            add("Ventilation", "high", f"{r['label']}, {r['area']:.1f} m², has no window — NBC Part 8 asks for openings "
                f"≥ 1/10 of floor area (≈ {need:.1f} m²) to the outside.", r["x"], r["y"])
        elif area_w < need:
            add("Ventilation", "medium", f"{r['label']}: windows {area_w:.2f} m² < 1/10 of floor area ({need:.2f} m²).",
                r["x"], r["y"])
    for r in rooms:
        if "OPEN" in r["name"] and r["type"] == "Living":
            add("Drawing", "medium", f"'{r['name']}' ({r['w']:.2f} × {r['h']:.2f} m): state whether it is an open terrace "
                "(slope, outlets, waterproofing, parapet) or a covered hall (windows needed).", r["x"], r["y"])
    # ---------------- opening schedule ----------------
    if plan.schedule:
        counts = collections.Counter(t["t"] for t in plan.tags)
        for tag, s in plan.schedule.items():
            n_plan = counts.get(tag, 0)
            if s["count"] is not None and s["count"] != n_plan:
                xy = next(((t["x"], t["y"]) for t in plan.tags if t["t"] == tag), (None, None))
                add("Drawing", "medium", f"Opening {tag}: schedule says {s['count']}, plan shows {n_plan}.", *xy)
        for tag in counts:
            if tag not in plan.schedule:
                add("Drawing", "low", f"Tag {tag} appears on the plan but not in the opening schedule.")
    else:
        add("Drawing", "low", "No opening schedule found (door/window sizes) — add one.")
    # ---------------- spelling ----------------
    seen = set()
    for t in plan.texts:
        for w in re.findall(r"[A-Za-z]{5,}", t["t"]):
            W = w.upper()
            if W in VOCAB or W in seen:
                continue
            m = difflib.get_close_matches(W, VOCAB, n=1, cutoff=0.8)
            if m:
                seen.add(W)
                add("Drawing", "low", f"Spelling: '{w}' → '{m[0].lower()}'?", t["x"], t["y"])
    # ---------------- stairs ----------------
    if not plan.ups and len(rooms) > 3:
        add("Drawing", "low", "No 'UP' arrow found — show stair direction, risers, treads and headroom.")
    # ---------------- Vastu (from room labels) ----------------
    from .vastu import RULES, score
    vastu = []
    pts = [(c["x"], c["y"]) for c in cols] or [(r["x"], r["y"]) for r in rooms]
    if pts and rooms:
        x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
        y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
        cx, cy, hx, hy = (x0 + x1) / 2, (y0 + y1) / 2, max((x1 - x0) / 2, 1e-6), max((y1 - y0) / 2, 1e-6)
        tot = mx = 0
        for r in rooms:
            if r["type"] not in RULES:
                continue
            u, v = (r["x"] - cx) / hx, (r["y"] - cy) / hy
            if abs(u) < 1 / 3 and abs(v) < 1 / 3:
                z = "C"
            else:
                brg = (math.degrees(math.atan2(u, v)) - north_deg) % 360
                z = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int(((brg + 22.5) % 360) // 45)]
            sc = score(r["type"], z)
            r["zone"], r["vastu"] = z, sc
            tot += sc
            mx += 2
            vastu.append({"Room": r["name"], "As": r["type"], "Zone": z, "Score": sc})
            if sc < 0:
                add("Vastu", "low", f"{r['name']} ({r['type']}) is in the {z} — Vastu advises against; preferred "
                    + ", ".join(RULES[r['type']][0]), r["x"], r["y"])
        vpct = 100 * (tot + mx) / (2 * mx) if mx else None
    else:
        vpct = None
    order = {"high": 0, "medium": 1, "low": 2, "info": 3}
    F.sort(key=lambda f: (order[f["sev"]], f["cat"]))
    for k, f in enumerate(F, 1):
        f["no"] = k
    return {"findings": F, "grid": grid, "vastu": vastu, "vastu_pct": vpct}


def markup(plan: Plan, findings: list) -> bytes:
    from PIL import Image, ImageDraw, ImageFont
    im = Image.open(io.BytesIO(plan.raw.png)).convert("RGB")
    d = ImageDraw.Draw(im)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 22)
    except Exception:
        font = ImageFont.load_default()
    col = {"Structure": "#D50000", "Ventilation": "#FF6D00", "Room size": "#FF6D00", "Drawing": "#0277BD",
           "Vastu": "#6A1B9A"}
    placed = []
    for c in plan.columns:
        px, py = plan.to_px(c["x"], c["y"])
        d.rectangle((px - 9, py - 9, px + 9, py + 9), outline="#2E7D32", width=3)
    for f in findings:
        if f["x"] is None or f["sev"] == "info":
            continue
        px, py = plan.to_px(f["x"], f["y"])
        for qx, qy in placed:                     # nudge overlapping markers
            if abs(qx - px) < 30 and abs(qy - py) < 30:
                px += 32
        placed.append((px, py))
        r = 18
        d.ellipse((px - r, py - r, px + r, py + r), fill=col.get(f["cat"], "#455A64"), outline="white", width=3)
        s = str(f["no"])
        d.text((px - d.textlength(s, font=font) / 2, py - 13), s, fill="white", font=font)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()
