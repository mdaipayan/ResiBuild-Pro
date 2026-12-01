"""Gravity loads per IS 875 Part 1:2026 (dead) and Part 2 (imposed).

Load factor 1.5 for DL + LL (IS 456 Table 18).
"""
from __future__ import annotations

from .model import Building

GAMMA_F = 1.5


def slab_loads(b: Building, roof: bool = False) -> dict:
    """Area loads on a slab panel, kN/m^2."""
    self_wt = b.slab_t / 1000 * b.unit_wt_concrete
    finish = b.roof_finish if roof else b.floor_finish
    dl = self_wt + finish
    ll = b.ll_roof if roof else b.ll_floor
    return {
        "self_wt": self_wt,
        "finish": finish,
        "dl": dl,
        "ll": ll,
        "total": dl + ll,
        "wu": GAMMA_F * (dl + ll),
        "steps": [
            f"Slab self weight = t × γc = {b.slab_t/1000:.3f} × {b.unit_wt_concrete:.0f} = **{self_wt:.2f} kN/m²**",
            f"{'Roof' if roof else 'Floor'} finish = **{finish:.2f} kN/m²** (IS 875 Part 1)",
            f"Imposed load = **{ll:.2f} kN/m²** (IS 875 Part 2, residential {'roof' if roof else 'floor'})",
            f"Total service load w = {dl:.2f} + {ll:.2f} = **{dl+ll:.2f} kN/m²**",
            f"Factored load wu = 1.5 × {dl+ll:.2f} = **{GAMMA_F*(dl+ll):.2f} kN/m²** (IS 456 Table 18)",
        ],
    }


PLASTER_UNIT_WT = 20.4   # kN/m^3, cement mortar/plaster (IS 875 Part 1:2026)


def wall_load(b: Building, height_m: float) -> float:
    """Line load of a masonry wall of given height incl. plaster on both faces, kN/m (no opening deduction)."""
    plaster = 2 * getattr(b, "plaster_mm", 0.0) / 1000 * PLASTER_UNIT_WT
    return height_m * (b.wall_t / 1000 * b.wall_unit_wt + plaster)


def beam_self_weight(b: Building) -> float:
    """Self weight of the beam web below the slab, kN/m."""
    web = max(b.beam_D - b.slab_t, 0) / 1000
    return b.beam_b / 1000 * web * b.unit_wt_concrete


def equivalent_udl_from_slab(w: float, lx: float, ly: float, on_long_edge: bool, one_way: bool) -> float:
    """Equivalent UDL (for bending) transferred from a slab panel to one supporting beam.

    Two-way panel, yield-line (45°) distribution:
      * short-edge beam (span lx) gets a triangle  -> w·lx/3
      * long-edge beam  (span ly) gets a trapezium -> (w·lx/6)·(3 − (lx/ly)²)
    One-way panel: long-edge beams carry w·lx/2 each, short-edge beams nothing.
    """
    if one_way:
        return w * lx / 2 if on_long_edge else 0.0
    if on_long_edge:
        return (w * lx / 6) * (3 - (lx / ly) ** 2)
    return w * lx / 3
