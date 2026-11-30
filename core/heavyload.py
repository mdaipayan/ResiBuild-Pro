"""Heavy area loads on a slab: rooftop / terrace swimming pool, water tank, custom load.

How the load is carried in ResiBuild
  1. The pool (or tank) has a rectangular footprint (x0, y0, Lx, Ly) on one slab level.
     Its weight = water + bed (sand / screed) + shell + upstand walls.
  2. The weight is shared between the slab panels it covers, in proportion to the overlap
     area, and spread over each panel as an extra dead load (kN/m²). The support slab is
     usually thicker than a normal slab; the extra self weight (t_support − t_slab) is added
     on the covered panels too.
  3. The beam lines take this extra panel load through the usual 45° (triangle / trapezium)
     distribution, so beams, columns, footings, the 3D frame, the earthquake mass and the
     existing-building check all include the pool automatically.
  4. The support slab is designed for the full pool intensity over the whole panel
     (conservative when the pool covers only part of a panel). The pool load is taken
     as permanent, so the deflection check always uses the span/depth method of
     Cl. 23.2.1 (the Cl. 24.1 shortcut is not allowed for this load).

Unit weights: water 10 kN/m³ (9.81 rounded up), sand / screed bed 20 kN/m³, RCC 25 kN/m³.
"""
from __future__ import annotations

from dataclasses import replace

GAMMA_W = 10.0
GAMMA_BED = 20.0
GAMMA_RCC = 25.0

# default parameters per kind
KINDS = {
    "Swimming pool – fibreglass shell": dict(depth=1.3, bed_t=0.10, shell=0.5, wall_h=0.0, wall_t=0.0,
                                             tray_t=200.0, upstand_h=0.3, q_custom=0.0),
    "Swimming pool – RCC": dict(depth=1.3, bed_t=0.05, shell=0.3, wall_h=1.5, wall_t=0.20,
                                tray_t=200.0, upstand_h=0.0, q_custom=0.0),
    "Water tank on slab": dict(depth=1.2, bed_t=0.05, shell=0.2, wall_h=0.0, wall_t=0.0,
                               tray_t=150.0, upstand_h=0.0, q_custom=0.0),
    "Custom area load": dict(depth=0.0, bed_t=0.0, shell=0.0, wall_h=0.0, wall_t=0.0,
                             tray_t=150.0, upstand_h=0.0, q_custom=10.0),
}

SUPPORTS = ["Secondary beams on pool edges", "Thicken the whole panel"]

FIELDS = ["name", "kind", "support", "level", "x0", "y0", "Lx", "Ly", "depth", "bed_t", "shell", "wall_h", "wall_t",
          "tray_t", "upstand_h", "q_custom"]


def default_item(b, kind="Swimming pool – fibreglass shell") -> dict:
    d = {"name": "Pool 1", "kind": kind, "support": SUPPORTS[0], "level": max(1, b.n_storeys - 1),
         "x0": 0.3, "y0": round(b.Ly - 2.0, 2), "Lx": 2.8, "Ly": 1.7}
    d.update(KINDS[kind])
    return d


def _clean(item: dict) -> dict:
    it = dict(KINDS.get(item.get("kind"), KINDS["Custom area load"]))
    it.update({k: v for k, v in item.items() if v is not None})
    if it.get("support") not in SUPPORTS:
        it["support"] = SUPPORTS[0]
    for k in FIELDS[3:]:
        it[k] = float(it.get(k, 0.0) or 0.0)
    it["level"] = int(it["level"])
    return it


def level_label(b, li: int) -> str:
    if li >= b.n_storeys:
        return "Roof"
    return f"Floor {li}"


def weight(item: dict) -> dict:
    """Weight break-up of one item (service loads, kN)."""
    it = _clean(item)
    A = it["Lx"] * it["Ly"]
    per = 2 * (it["Lx"] + it["Ly"])
    parts = {
        "Water": GAMMA_W * A * it["depth"],
        "Bed (sand / screed)": GAMMA_BED * A * it["bed_t"],
        "Shell / lining / tiles": it["shell"] * A,
        "Pool walls (RCC)": GAMMA_RCC * per * it["wall_h"] * it["wall_t"],
        "Tray upstand (RCC)": GAMMA_RCC * per * it["upstand_h"] * 0.15,
        "Custom load": it["q_custom"] * A,
    }
    parts = {k: v for k, v in parts.items() if v > 1e-9}
    W = sum(parts.values())
    steps = [f"#### {it['name']} — {it['kind']}",
             f"Footprint = {it['Lx']:.2f} × {it['Ly']:.2f} = **{A:.2f} m²**, perimeter = {per:.2f} m"]
    if it["depth"]:
        steps.append(f"Water = γw × A × depth = {GAMMA_W:.0f} × {A:.2f} × {it['depth']:.2f} = **{parts['Water']:.1f} kN**")
    if it["bed_t"]:
        steps.append(f"Bed = {GAMMA_BED:.0f} × {A:.2f} × {it['bed_t']:.2f} = **{parts['Bed (sand / screed)']:.1f} kN**")
    if it["shell"]:
        steps.append(f"Shell / lining = {it['shell']:.2f} kN/m² × {A:.2f} = **{parts['Shell / lining / tiles']:.1f} kN**")
    if it["wall_h"] and it["wall_t"]:
        steps.append(f"RCC walls = 25 × {per:.2f} × {it['wall_h']:.2f} × {it['wall_t']:.2f} = "
                     f"**{parts['Pool walls (RCC)']:.1f} kN**")
    if it["upstand_h"]:
        steps.append(f"Tray upstand (150 mm thick) = 25 × {per:.2f} × {it['upstand_h']:.2f} × 0.15 = "
                     f"**{parts['Tray upstand (RCC)']:.1f} kN**")
    if it["q_custom"]:
        steps.append(f"Custom load = {it['q_custom']:.2f} × {A:.2f} = **{parts['Custom load']:.1f} kN**")
    q = W / A if A > 0 else 0.0
    steps.append(f"Total W = **{W:.1f} kN ({W / 9.81:.1f} tonnes)**; intensity q = W / A = **{q:.1f} kN/m²**")
    return {"item": it, "A": A, "parts": parts, "W": W, "q": q, "steps": steps}


def overlaps(b, item: dict) -> list:
    """Share of the footprint on each slab panel: [(i, j, overlap area m²)]."""
    it = _clean(item)
    x0, x1 = it["x0"], it["x0"] + it["Lx"]
    y0, y1 = it["y0"], it["y0"] + it["Ly"]
    xg, yg = b.x_grid, b.y_grid
    out = []
    for i in range(len(b.x_spans)):
        for j in range(len(b.y_spans)):
            dx = min(x1, xg[i + 1]) - max(x0, xg[i])
            dy = min(y1, yg[j + 1]) - max(y0, yg[j])
            if dx > 1e-6 and dy > 1e-6:
                out.append((i, j, dx * dy))
    return out


def panel_extra_dead(b) -> dict:
    """{(level_index, i, j): extra dead load smeared over the whole panel, kN/m²}."""
    extra = {}
    for item in getattr(b, "heavy_loads", []) or []:
        w = weight(item)
        it = w["item"]
        li = min(max(it["level"], 1), b.n_storeys)
        if w["A"] <= 0:
            continue
        t_extra = max(it["tray_t"] - b.slab_t, 0.0) / 1000 * GAMMA_RCC
        for i, j, a in overlaps(b, it):
            Ap = b.x_spans[i] * b.y_spans[j]
            key = (li, i, j)
            extra[key] = extra.get(key, 0.0) + w["W"] * a / w["A"] / Ap
            if it["support"] == SUPPORTS[0]:
                # thick slab only over the pool + two secondary beams (approx. 230 × 400 web)
                extra[key] += t_extra * a / Ap
                extra[key] += 2 * 0.23 * 0.40 * GAMMA_RCC * (it["Lx"] if it["Lx"] >= it["Ly"] else it["Ly"]) * a / w["A"] / Ap
            else:
                tk = ("t", li, i, j)          # whole panel thickened: added once per panel
                if tk not in extra:
                    extra[tk] = t_extra
                    extra[key] += t_extra
    return {k: v for k, v in extra.items() if k[0] != "t"}


def design_support_slab(b, item: dict, i: int, j: int) -> dict:
    """Support slab: smallest thickness (≥ tray_t) that passes.

    "Thicken the whole panel": panel (i, j) designed for q over its full area.
    "Secondary beams on pool edges": the slab under the pool spans only the footprint
    (Lx × Ly), taken as a panel with all four edges discontinuous (Table 26 Case 9).
    """
    from .design import design_slab_panel
    w = weight(item)
    it = w["item"]
    roof = it["level"] >= b.n_storeys
    q = w["q"]
    if it["support"] == SUPPORTS[0]:
        b = replace(b, x_spans=[max(it["Lx"], 0.5)], y_spans=[max(it["Ly"], 0.5)], n_storeys=b.n_storeys)
        i = j = 0
    t0 = max(it["tray_t"], b.slab_t)
    best = None
    t = t0
    while t <= 400:
        # pool load put on the imposed-load side so the Cl. 24.1 shortcut is not used;
        # factored load (1.5 DL + 1.5 LL) is the same either way.
        kw = {"slab_t": t}
        if roof:
            kw["ll_roof"] = b.ll_roof + q
        else:
            kw["ll_floor"] = b.ll_floor + q
        r = design_slab_panel(replace(b, **kw), i, j, roof=roof)
        if best is None:
            first = r
        best = r
        if r["status"] == "OK":
            break
        t += 25
    best["t_given"] = it["tray_t"]
    best["t_required"] = best["D"] if best["status"] == "OK" else None
    best["status_given"] = first["status"]
    best["q_pool"] = q
    best["support"] = it["support"]
    return best


def design_secondary_beams(b, item: dict) -> list:
    """Two secondary beams along the long edges of the pool, simply supported on the main beams.

    Span = the grid span they cross (the panel width in that direction). Each beam takes half the
    pool weight as a UDL over the pool length + its own weight. Width 230 mm, depth = main beam depth.
    """
    from . import is456 as code
    w = weight(item)
    it = w["item"]
    if it["support"] != SUPPORTS[0] or w["A"] <= 0:
        return []
    ov = overlaps(b, it)
    if not ov:
        return []
    along_x = it["Lx"] >= it["Ly"]          # long edges run along X -> beams span in X
    i, j, _ = max(ov, key=lambda t: t[2])
    L = b.x_spans[i] if along_x else b.y_spans[j]
    a = min(it["Lx"] if along_x else it["Ly"], L)
    bw, D = 230.0, max(b.beam_D, 300.0)
    sw = bw / 1000 * (D - it["tray_t"]) / 1000 * GAMMA_RCC
    wpool = w["W"] / 2 / a                      # kN/m over length a
    # pool load centred on the span (worst case) + self weight
    Mu = 1.5 * (wpool * a * (2 * L - a) / 8 + sw * L ** 2 / 8)
    Vu = 1.5 * (wpool * a / 2 + sw * L / 2)
    d = D - b.clear_cover_beam - 8 - 8
    Mlim = code.R_lim(b.fck, b.fy) * bw * d ** 2 / 1e6
    Ast = code.ast_required(Mu, bw, d, b.fck, b.fy) if Mu <= Mlim else None
    tv = Vu * 1e3 / (bw * d)
    status = "OK" if Ast is not None and tv <= code.tau_c_max(b.fck) else "REVISE"
    steps = [f"Secondary beam {bw:.0f} × {D:.0f} mm, span L = {L:.2f} m (simply supported on main beams)",
             f"Pool load per beam = W/2 / a = {w['W']:.1f}/2 / {a:.2f} = **{wpool:.1f} kN/m** over a = {a:.2f} m "
             f"(centred); self weight {sw:.2f} kN/m",
             f"Mu = 1.5 × [w·a·(2L − a)/8 + sw·L²/8] = **{Mu:.1f} kN·m**; Mu,lim = {Mlim:.1f} kN·m",
             f"Vu = **{Vu:.1f} kN**, τv = {tv:.2f} N/mm²"]
    if Ast is not None:
        steps.append(f"Ast = **{Ast:.0f} mm²** (bottom)")
    else:
        steps.append("❌ Mu > Mu,lim — increase the depth.")
    return [{"Beam": f"SB-{k} ({it['name']})", "Size (mm)": f"{bw:.0f} × {D:.0f}", "Span (m)": round(L, 2),
             "Mu (kN·m)": round(Mu, 1), "Vu (kN)": round(Vu, 1),
             "Ast bottom (mm²)": round(Ast) if Ast else None, "Status": status, "steps": steps}
            for k in (1, 2)]


def assess(b, res_with: dict, res_without: dict) -> dict:
    """Everything the page needs: weights, panel shares, slab design, member increases."""
    items = [weight(it) for it in (b.heavy_loads or [])]
    warnings = []
    panels = []
    slabs = []
    for w in items:
        it = w["item"]
        ov = overlaps(b, it)
        inside = sum(a for _, _, a in ov)
        if w["A"] > 0 and inside < 0.98 * w["A"]:
            warnings.append(f"{it['name']}: {100 * (1 - inside / w['A']):.0f}% of the footprint is outside the "
                            "column grid. That part has no beams or columns under it — extend the grid "
                            "(add a bay with columns) or move the pool inside the grid.")
        for i, j, a in ov:
            Ap = b.x_spans[i] * b.y_spans[j]
            panels.append({"Item": it["name"], "Panel": f"S{i + 1}{chr(65 + j)}", "Level": level_label(b, it["level"]),
                           "Panel area (m²)": round(Ap, 2), "Covered (m²)": round(a, 2),
                           "Covered %": round(100 * a / Ap), "Load on panel (kN)": round(w["W"] * a / w["A"], 1),
                           "i": i, "j": j})
            if it["support"] != SUPPORTS[0] or not any(sd["item"] == it["name"] for sd in slabs):
                sd = design_support_slab(b, it, i, j)
                sd["item"] = it["name"]
                if it["support"] == SUPPORTS[0]:
                    sd["panel"] = f"Pool slab {it['Lx']:.2f} × {it['Ly']:.2f}"
                slabs.append(sd)
            if a / Ap < 0.5 and it["support"] != SUPPORTS[0]:
                warnings.append(f"{it['name']} covers only {100 * a / Ap:.0f}% of panel S{i + 1}{chr(65 + j)}. "
                                "The slab is designed for the pool intensity over the whole panel "
                                "(safe but heavy). A cheaper way: add secondary beams along the pool edges.")
    # columns
    before = {c["column"]: c for c in res_without["col_loads"]}
    cols = []
    for c in res_with["col_loads"]:
        p0 = before[c["column"]]["P_service"]
        p1 = c["P_service"]
        cols.append({"column": c["column"], "x": c["x"], "y": c["y"], "P0": p0, "P1": p1, "dP": p1 - p0,
                     "pct": 100 * (p1 - p0) / p0 if p0 else 0.0})
    st_col0 = {c["column"]: c["status"] for c in res_without["columns"]}
    st_col1 = {c["column"]: c["status"] for c in res_with["columns"]}
    for c in cols:
        c["status_before"] = st_col0.get(c["column"], "")
        c["status_after"] = st_col1.get(c["column"], "")

    def foot_map(res):
        by_id = {f["id"]: f for f in res["footings"]}
        return {cn: by_id.get(fid) for cn, fid in res["footing_of"].items()}
    f0, f1 = foot_map(res_without), foot_map(res_with)
    for c in cols:
        a, bb = f0.get(c["column"]), f1.get(c["column"])
        c["foot_before"] = _foot_size(a)
        c["foot_after"] = _foot_size(bb)
        c["foot_status"] = bb["status"] if bb else ""

    # beams whose status changed or load rose
    beams = []
    b0 = {bm["line"].name: bm for bm in res_without["beams"]}
    for bm in res_with["beams"]:
        old = b0.get(bm["line"].name)
        if old is None:
            continue
        for sp1, sp0 in zip(bm["spans"], old["spans"]):
            m1, m0 = float(sp1["bottom"]["Mu"]), float(sp0["bottom"]["Mu"])
            if m1 > m0 * 1.05 + 0.5:
                beams.append({"Beam": bm["line"].name, "Span": sp1.get("span", ""),
                              "Mu before (kN·m)": round(m0, 1), "Mu after (kN·m)": round(m1, 1),
                              "Increase %": round(100 * (m1 - m0) / m0) if m0 else None,
                              "Status before": sp0["status"], "Status after": sp1["status"]})
    beams.sort(key=lambda r: -(r["Mu after (kN·m)"] - r["Mu before (kN·m)"]))
    secondary = [sb for w in items for sb in design_secondary_beams(b, w["item"])]
    W_total = sum(w["W"] for w in items)
    dP_total = sum(c["dP"] for c in cols)
    return {"items": items, "panels": panels, "slabs": slabs, "cols": cols, "beams": beams, "secondary": secondary,
            "warnings": warnings, "W_total": W_total, "dP_total": dP_total,
            "n_revise_before": res_without["n_revise"], "n_revise_after": res_with["n_revise"]}


def _foot_size(f):
    if not f:
        return "—"
    return f"{f.get('type', '')} {f.get('size', '')}".strip()


CHECKLIST = [
    ("Waterproofing", "Two lines of defence: RCC tray with upstand + membrane under the shell. "
                      "Pond test the tray for 48 h before the shell goes in."),
    ("Drain and overflow", "Floor drain in the tray and an overflow pipe to the rainwater line. "
                           "Backwash water must not run on the terrace."),
    ("Permanent load", "Water is a permanent load: creep raises long-term deflection. Keep the support "
                       "slab and beams stiff; the shell edge must stay level (check with the supplier's limit)."),
    ("Shell support", "A fibreglass shell needs full, even support on the bed — never on points or battens."),
    ("Columns and footings below", "Every column under the pool carries the extra load down to the footing. "
                                   "For an existing ground floor, check them on the 'Existing building' page."),
    ("Empty / full", "Design for the full pool. An empty pool is lighter; it does not govern on a slab."),
    ("Earthquake", "The water mass is included in the seismic weight. Sloshing is small for shallow pools "
                   "in zones II–III; check it for deep tanks in zones IV–V."),
    ("Access and services", "One-piece shell: check the crane / lifting route. Pump on an RCD/ELCB; "
                            "railing or cover for child safety."),
]
