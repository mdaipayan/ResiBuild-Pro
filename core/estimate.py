"""Quantity take-off, material requirement and bill of quantities (BOQ).

Quantities are computed from the designed members, so a change in a section or in
reinforcement updates the estimate. Rates are placeholders that the user must
replace with the current DSR / State PWD SOR / local market rates.
"""
from __future__ import annotations

import math

import pandas as pd

from .is456 import bar_area
from .model import Building

STEEL_DENSITY = 7850.0  # kg/m^3

# Material consumption per unit (typical thumb-rule values, editable in the app)
MATERIAL_NORMS = {
    # item: {material: quantity per unit}
    "RCC": {"Cement (bags)": 7.6, "Sand (m³)": 0.45, "Aggregate 20 mm (m³)": 0.85},     # M25 design mix ≈ 380 kg/m³
    "PCC M10": {"Cement (bags)": 4.4, "Sand (m³)": 0.47, "Aggregate 40 mm (m³)": 0.94},
    "Brickwork 1:6": {"Bricks (nos)": 500, "Cement (bags)": 1.37, "Sand (m³)": 0.29},
    "Plaster 12 mm 1:6": {"Cement (bags)": 0.062, "Sand (m³)": 0.013},
    "Plaster 20 mm 1:4": {"Cement (bags)": 0.146, "Sand (m³)": 0.020},
    "Ceiling plaster 6 mm 1:3": {"Cement (bags)": 0.054, "Sand (m³)": 0.006},
}

# Illustrative rates, INR — replace with current DSR / SOR before use
DEFAULT_RATES = {
    "Earthwork in excavation": ("m³", 320),
    "Backfilling with excavated soil": ("m³", 180),
    "PCC M10 below footings & floors": ("m³", 5800),
    "RCC M25 (footings, columns, beams, slabs, stairs)": ("m³", 7600),
    "Centering & shuttering": ("m²", 650),
    "Reinforcement steel Fe500 (cut, bend, place)": ("kg", 88),
    "Brick masonry 230 mm in CM 1:6": ("m³", 6800),
    "Internal plaster 12 mm CM 1:6": ("m²", 340),
    "External plaster 20 mm CM 1:4": ("m²", 460),
    "Ceiling plaster 6 mm CM 1:3": ("m²", 300),
    "Vitrified tile flooring with skirting": ("m²", 1150),
    "Painting (putty + primer + 2 coats)": ("m²", 190),
    "Doors and windows (frames, shutters, grills)": ("m²", 6500),
}


def _beam_steel_kg(b: Building, span_design: dict, L: float) -> float:
    bot = span_design["bottom"]["area"]
    tl = span_design["top_left"]["area"]
    tr = span_design["top_right"]["area"]
    if any(math.isnan(v) for v in (bot, tl, tr)):
        bot = tl = tr = 0.012 * b.beam_b * b.beam_D / 3
    vol = bot * 1e-6 * (L + 0.6)                      # bottom bars, with anchorage
    vol += (tl + tr) * 1e-6 * 0.33 * L                # top bars over supports (≈ L/3 each)
    vol += 2 * bar_area(12) * 1e-6 * L                # hanger bars
    s = span_design["shear"]["spacing"]
    s = 150 if (s != s) else s
    s_end = span_design["shear"].get("spacing_end", s)
    d2 = min(2 * span_design.get("d", 400) / 1000, L / 2)
    n_st = math.ceil((L - 2 * d2) * 1000 / s) + 2 * math.ceil(d2 * 1000 / s_end) + 1
    c = b.clear_cover_beam
    st_len = (2 * (b.beam_b - 2 * c) + 2 * (b.beam_D - 2 * c) + 24 * 8) / 1000
    vol += n_st * st_len * bar_area(8) * 1e-6
    return vol * STEEL_DENSITY


def _slab_steel_kg(panel: dict) -> float:
    lx, ly = panel["lx"], panel["ly"]
    vol = 0.0
    bars = panel["bars"]
    for key, width, length in [("short_pos", ly, lx + 0.2), ("long_pos", lx, ly + 0.2),
                               ("dist", lx, ly + 0.2)]:
        if key in bars:
            vol += bars[key]["Ast_prov"] * 1e-6 * width * length
    for key, width, length in [("short_neg", ly, 0.3 * lx * 2), ("long_neg", lx, 0.3 * ly * 2)]:
        if key in bars:
            vol += bars[key]["Ast_prov"] * 1e-6 * width * length
    # top steel at discontinuous edges + corner torsion steel ≈ 25% of bottom steel
    vol *= 1.25
    return vol * STEEL_DENSITY


def take_off(b: Building, res: dict, staircase_m3_per_storey: float = 1.6,
             wastage_steel: float = 0.08, steel_bbs: dict | None = None, wastage_bbs: float = 0.03) -> dict:
    """Return a dict of quantities (with short descriptions of how they were found)."""
    q = {}
    notes = {}
    nx, ny = len(b.x_spans), len(b.y_spans)
    ncol = b.n_columns
    sizes = [c.get("size", (b.col_b, b.col_D)) for c in res["columns"]]
    cb = sum(z[0] for z in sizes) / len(sizes) / 1000      # average column size (for clear lengths)
    cD = sum(z[1] for z in sizes) / len(sizes) / 1000

    # ---------- foundations (isolated, combined, strap) ----------
    exc = pcc_f = ftg = 0.0
    ftg_form = 0.0
    strap_rcc = strap_form = 0.0
    for f in res["footings"]:
        if not f["polygon"]:
            continue
        x0 = min(p[0] for p in f["polygon"]); x1 = max(p[0] for p in f["polygon"])
        y0 = min(p[1] for p in f["polygon"]); y1 = max(p[1] for p in f["polygon"])
        exc += (x1 - x0 + 0.6) * (y1 - y0 + 0.6) * (b.footing_depth + 0.1)
        pcc_f += (f["plan_area"] + 0.1 * 2 * ((x1 - x0) + (y1 - y0))) * 0.1
        ftg += f["concrete"]
        ftg_form += f["formwork"]
        for st in f.get("straps") or []:
            strap_rcc += st["concrete"]
            strap_form += st["formwork"]
            L_st = abs(st["to"][0] - st["from"][0]) + abs(st["to"][1] - st["from"][1])
            exc += (st["b"] / 1000 + 0.6) * L_st * 0.5 * b.footing_depth
    col_below_gl = ncol * cb * cD * max(b.footing_depth - 0.45, 0)
    q["excavation"] = exc
    q["backfill"] = max(exc - pcc_f - ftg - strap_rcc - col_below_gl, 0) * 0.9
    notes["excavation"] = "Footing plan + 300 mm working space each side, depth to PCC bottom; strap trenches"

    # ---------- columns ----------
    Ds = [f["D"] for f in res["footings"] if f["D"]]
    avg_ftg_D = sum(Ds) / len(Ds) / 1000
    col_h = b.footing_depth - avg_ftg_D + b.plinth_height + b.n_storeys * b.floor_height
    q["columns_rcc"] = sum(c["size"][0] * c["size"][1] / 1e6 for c in res["columns"]) * col_h
    col_form = sum(2 * (c["size"][0] + c["size"][1]) / 1000 for c in res["columns"]) * col_h

    # ---------- beams ----------
    beam_rcc = beam_form = 0.0
    beam_len_total = 0.0
    for bm in res["beams"]:
        bl = bm["line"]
        web = bl.D / 1000 if bl.level == "Plinth" else (bl.D - b.slab_t) / 1000
        for L in bl.spans:
            clear = L - (cD if bl.direction == "X" else cb)
            beam_rcc += bl.bw / 1000 * web * clear
            beam_form += (bl.bw / 1000 + 2 * web) * clear
            beam_len_total += clear
    q["beams_rcc"] = beam_rcc

    # ---------- slabs ----------
    n_slabs = b.n_storeys
    slab_area = b.Lx * b.Ly
    q["slabs_rcc"] = n_slabs * slab_area * b.slab_t / 1000
    slab_form = n_slabs * slab_area
    q["stairs_rcc"] = staircase_m3_per_storey * max(b.n_storeys - 1, 0) + (staircase_m3_per_storey * 0.6)
    notes["stairs_rcc"] = "Allowance (dog-legged stair per storey + headroom/mumty flight)"

    q["rcc_total"] = ftg + strap_rcc + q["columns_rcc"] + beam_rcc + q["slabs_rcc"] + q["stairs_rcc"]
    q["footings_rcc"] = ftg + strap_rcc
    q["strap_rcc"] = strap_rcc
    q["pcc"] = pcc_f + slab_area * 0.075          # + 75 mm PCC under ground floor
    q["formwork"] = ftg_form + strap_form + col_form + beam_form + slab_form + q["stairs_rcc"] * 8

    # ---------- steel ----------
    steel = {"Footings": 0.0, "Columns": 0.0, "Beams": 0.0, "Slabs": 0.0}
    for f in res["footings"]:
        steel["Footings"] += f["steel_kg"] + sum(st["steel_kg"] for st in (f.get("straps") or []))
    for c in res["columns"]:
        cbm, cDm = c.get("size", (b.col_b, b.col_D))
        if c["status"] == "REVISE":
            area = 0.025 * cbm * cDm
            n_bars, phi, tie_phi, pitch = 8, 16, 8, 150
        else:
            area, n_bars, phi, tie_phi, pitch = c["Asc"], c["n_bars"], c["phi"], c["tie_phi"], c["pitch"]
        laps = (b.n_storeys + 1) * 50 * phi / 1000
        steel["Columns"] += area * 1e-6 * (col_h + 0.6 + laps) * STEEL_DENSITY
        n_ties = math.ceil(col_h * 1000 / pitch) + 1
        if c.get("pitch_end") and c.get("lo"):
            n_joints = b.n_storeys + 2                        # base, plinth, floors, roof
            zone = 2 * c["lo"] * n_joints                     # confined length (mm), both sides of joints
            n_ties += math.ceil(zone / c["pitch_end"]) - math.ceil(zone / pitch)
        tie_len = (2 * (cbm + cDm - 4 * b.clear_cover_col) + 24 * tie_phi) / 1000
        steel["Columns"] += n_ties * tie_len * bar_area(tie_phi) * 1e-6 * STEEL_DENSITY
    for bm in res["beams"]:
        for sp, L in zip(bm["spans"], bm["line"].spans):
            steel["Beams"] += _beam_steel_kg(b.with_beam(bm["line"].bw, bm["line"].D), sp, L)
    for lvl, panels in res["slabs"].items():
        for p in panels:
            steel["Slabs"] += _slab_steel_kg(p)
    steel["Stairs"] = q["stairs_rcc"] * 90.0   # kg/m³ thumb rule
    for k in steel:
        steel[k] *= (1 + wastage_steel)
    q["steel_kg"] = sum(steel.values())
    q["steel_breakup"] = steel
    notes["steel_kg"] = f"From designed bars + {wastage_steel*100:.0f}% laps, chairs and wastage"
    q["steel_source"] = "thumb"
    if steel_bbs:
        # bar bending schedule already counts laps, hooks, chairs and anchorages: only rolling/cutting margin
        q["steel_thumb_kg"] = q["steel_kg"]
        for k in ("Footings", "Columns", "Beams", "Slabs"):
            if k in steel_bbs:
                steel[k] = steel_bbs[k] * (1 + wastage_bbs)
        q["steel_kg"] = sum(steel.values())
        q["steel_source"] = "bbs"
        notes["steel_kg"] = (f"Footings, columns, beams and slabs from the bar bending schedule (laps, hooks, chairs "
                             f"included) + {wastage_bbs*100:.0f}% cutting/rolling margin; stairs by thumb rule "
                             f"(90 kg/m³ + {wastage_steel*100:.0f}%)")

    # ---------- masonry ----------
    wall_h = b.floor_height - b.beam_size(True, 1)[1] / 1000
    wall_h_int = b.floor_height - b.beam_size(False, 1)[1] / 1000
    perim_clear = 2 * (b.Lx + b.Ly) - (2 * (nx + ny)) * cD
    internal_len = 0.0
    for j in range(1, ny):
        internal_len += b.Lx - nx * cD
    for i in range(1, nx):
        internal_len += b.Ly - ny * cb
    internal_len *= b.internal_wall_fraction
    t = b.wall_t / 1000
    ext_area = perim_clear * wall_h * b.n_storeys
    int_area = internal_len * wall_h_int * b.n_storeys
    opening_area = (ext_area + int_area) * b.opening_fraction
    net_ext = ext_area * (1 - b.opening_fraction)
    net_int = int_area * (1 - b.opening_fraction)
    parapet = 2 * (b.Lx + b.Ly) * b.parapet_h
    q["brickwork"] = (net_ext + net_int) * t + parapet * t
    q["opening_area"] = opening_area
    notes["brickwork"] = (f"External {perim_clear:.1f} m + internal {internal_len:.1f} m per storey, "
                          f"height {wall_h:.2f} m, {b.opening_fraction*100:.0f}% openings deducted, plus parapet")

    # ---------- finishes ----------
    # plaster covers walls AND beam/column faces → measure on the clear storey height,
    # so the plastered area does not depend on beam depth
    clear_h = b.floor_height - b.slab_t / 1000
    pl_ext = perim_clear * clear_h * b.n_storeys * (1 - b.opening_fraction)
    pl_int = internal_len * clear_h * b.n_storeys * (1 - b.opening_fraction)
    q["plaster_int"] = pl_ext + 2 * pl_int + parapet
    q["plaster_ext"] = pl_ext + 2 * (b.Lx + b.Ly) * (b.plinth_height + 0.3) + parapet
    q["ceiling_plaster"] = n_slabs * slab_area * 0.9
    q["flooring"] = n_slabs * slab_area * 0.88 + slab_area * 0.0
    q["painting"] = q["plaster_int"] + q["plaster_ext"] + q["ceiling_plaster"]
    q["notes"] = notes
    return q


GRADE_STEP = 400.0   # ₹/m³ extra per 5 N/mm² concrete grade step above M25 (cement content), editable


def boq(q: dict, rates: dict | None = None, extras: dict | None = None, fck: float = 25.0,
        grade_step: float = GRADE_STEP) -> pd.DataFrame:
    """Bill of quantities. The RCC rate entered is for M25; other grades are adjusted by
    `grade_step` per 5 N/mm² (M20 cheaper, M30 dearer)."""
    rates = rates or DEFAULT_RATES
    rows = [
        ("Earthwork in excavation", q["excavation"]),
        ("Backfilling with excavated soil", q["backfill"]),
        ("PCC M10 below footings & floors", q["pcc"]),
        ("RCC M25 (footings, columns, beams, slabs, stairs)", q["rcc_total"]),
        ("Centering & shuttering", q["formwork"]),
        ("Reinforcement steel Fe500 (cut, bend, place)", q["steel_kg"]),
        ("Brick masonry 230 mm in CM 1:6", q["brickwork"]),
        ("Internal plaster 12 mm CM 1:6", q["plaster_int"]),
        ("External plaster 20 mm CM 1:4", q["plaster_ext"]),
        ("Ceiling plaster 6 mm CM 1:3", q["ceiling_plaster"]),
        ("Vitrified tile flooring with skirting", q["flooring"]),
        ("Painting (putty + primer + 2 coats)", q["painting"]),
        ("Doors and windows (frames, shutters, grills)", q["opening_area"]),
    ]
    data = []
    for k, (item, qty) in enumerate(rows, start=1):
        unit, rate = rates[item]
        name = item
        if item.startswith("RCC M25"):
            rate = rate + (fck - 25) / 5 * grade_step
            name = item.replace("M25", f"M{fck:.0f}")
        data.append({"No.": k, "Item": name, "Unit": unit, "Quantity": round(qty, 2),
                     "Rate (₹)": rate, "Amount (₹)": round(qty * rate, 0)})
    df = pd.DataFrame(data)
    civil = df["Amount (₹)"].sum()
    extras = extras or {"Electrical works": 8.0, "Plumbing & sanitary": 7.0, "Contingencies": 3.0}
    k = len(df)
    for name, pct in extras.items():
        k += 1
        df.loc[len(df)] = {"No.": k, "Item": f"{name} ({pct:.1f}% of civil works)", "Unit": "LS",
                           "Quantity": 1, "Rate (₹)": round(civil * pct / 100, 0),
                           "Amount (₹)": round(civil * pct / 100, 0)}
    return df


def materials(q: dict, norms: dict | None = None) -> pd.DataFrame:
    norms = norms or MATERIAL_NORMS
    basis = {
        "RCC": q["rcc_total"], "PCC M10": q["pcc"], "Brickwork 1:6": q["brickwork"],
        "Plaster 12 mm 1:6": q["plaster_int"], "Plaster 20 mm 1:4": q["plaster_ext"],
        "Ceiling plaster 6 mm 1:3": q["ceiling_plaster"],
    }
    tot = {}
    for item, qty in basis.items():
        for mat, per in norms[item].items():
            tot[mat] = tot.get(mat, 0.0) + per * qty
    tot["Steel (kg)"] = q["steel_kg"]
    return pd.DataFrame([{"Material": k, "Quantity": round(v, 1)} for k, v in tot.items()])
