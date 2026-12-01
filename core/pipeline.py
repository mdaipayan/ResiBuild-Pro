"""Run the whole chain: loads → analysis → design of every member."""
from __future__ import annotations

from .analysis import run_full_analysis, span_design_values
from .design import (design_beam_span, design_cantilever, design_column, design_slab_panel,
                     frame_moments_at_column)
from .foundations import design_foundations
from .model import Building


def run_all(b: Building) -> dict:
    lines, cols = run_full_analysis(b)
    nx, ny = len(b.x_spans), len(b.y_spans)

    slabs = {"Floor": [], "Roof": []}
    for i in range(nx):
        for j in range(ny):
            if b.n_storeys > 1:
                slabs["Floor"].append(design_slab_panel(b, i, j, roof=False))
            slabs["Roof"].append(design_slab_panel(b, i, j, roof=True))

    beams = []
    for bl in lines:
        bb = b.with_beam(bl.bw, bl.D)
        spans = [design_beam_span(bb, sv, bl.name) for sv in span_design_values(bl)]
        beams.append({"line": bl, "spans": spans})

    columns = []
    for c in cols:
        bc = b.for_col(c["type"])
        mx, my = frame_moments_at_column(bc, lines, c["column"])
        cd = design_column(bc, c, mx, my)
        cd["size"] = (bc.col_b, bc.col_D)
        cd["x"], cd["y"] = c["x"], c["y"]
        columns.append(cd)
    footings, f_notes, f_map = design_foundations(b, cols, lines)

    cants = [design_cantilever(b, c, b.beam_size(True, int(c.get("level", 1)))[0])
             for c in (getattr(b, "cantilevers", None) or [])]
    from .analysis import corner_pairs
    corners = []
    for cp in corner_pairs(b):
        a1, a2 = float(cp["x"]["a"]), float(cp["y"]["a"])
        corners.append({"corner": cp["corner"], "level": cp["level"], "a": (a1, a2), "steps": [
            f"### Balcony corner {cp['corner']} — {cp['x'].get('name')} meets {cp['y'].get('name')}",
            f"Corner square {a1:.2f} × {a2:.2f} m hangs from the corner column. Half of its weight and railing "
            "is given to each edge beam (end span), with its torque (SP 34 Cl. 9.5.3: account for tie-back "
            "loading at corners).",
            "Detailing: top bars of both balconies continue over the corner square (two layers), 3 diagonal top "
            "bars across the corner, Ld into the floor slab; no fan-type bars; keep the drain outlet away from "
            "the corner."]})
    statuses = ([s["status"] for v in slabs.values() for s in v] + [c["status"] for c in cants]
                + [sp["status"] for bm in beams for sp in bm["spans"]]
                + [c["status"] for c in columns] + [f["status"] for f in footings])
    out = {"lines": lines, "col_loads": cols, "slabs": slabs, "beams": beams, "cantilevers": cants, "corners": corners,
            "columns": columns, "footings": footings,
            "foundation_notes": f_notes, "footing_of": f_map,
            "n_revise": sum(s == "REVISE" for s in statuses), "n_members": len(statuses), "basis": "gravity"}
    if b.design_basis.startswith("Frame"):
        from .framedesign import frame_design
        out = frame_design(b, out)
    return out
