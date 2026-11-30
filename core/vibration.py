"""Serviceability of a roadside building under traffic-induced ground vibration.

Chain:  vehicle on road → ground wave (attenuation with distance and soil damping)
        → foundation (peak particle velocity, PPV) → floor (resonance amplification)
        → checks: building damage (DIN 4150-3), floor vibration, human comfort (ISO 10137 / BS 6472 base curve).

Natural frequencies
  * slab panel: two-way plate, f = (π/2)·√(D/m)·(1/lx² + 1/ly²) (simply supported: the lowest mode of a
    continuous floor is the checkerboard mode, which has this frequency);
  * beam: T/L-beam (IS 456 Cl. 23.1.2 flange), f = (π/2)·√(EI/m̄)/L² (alternate-span mode);
  * floor system: Dunkerley, 1/f² = 1/f_slab² + 1/f_beam² (most flexible edge beam);
  * dynamic modulus E_d = 1.2 × 5000√fck, gross (uncracked) sections, mass = DL + 10% LL.

Ground attenuation (Bornitz): v(r) = v₀·(r₀/r)^0.5·exp(−α(r − r₀)), α from soil class
(Woods 1997 classes, α ∝ frequency).

All defaults are indicative. A site measurement of PPV is far better than the estimate.
"""
from __future__ import annotations

import math

import numpy as np

from .design import panel_case
from .loads import slab_loads
from .model import Building

G = 9.81

SOIL = {   # class: (alpha at 5 Hz [1/m], default traffic band (fmin, fmax), source multiplier)
    "I – soft (soft clay, loose sand, fill)": (0.020, (5.0, 15.0), 1.5),
    "II – medium (stiff clay, medium sand)": (0.0065, (8.0, 20.0), 1.0),
    "III – hard (dense sand/gravel, hard clay)": (0.0016, (10.0, 30.0), 0.6),
    "IV – rock": (0.0002, (15.0, 40.0), 0.3),
}
# indicative peak particle velocity (mm/s) at 5 m from the carriageway for heavy vehicles, class II soil
ROAD_PPV_5M = {"Smooth": 0.3, "Average": 0.8, "Poor (potholes)": 2.0, "Speed breaker near house": 4.0}


# --------------------------------------------------------------------------
# natural frequencies
# --------------------------------------------------------------------------
def E_dyn(fck):
    return 1.2 * 5000 * math.sqrt(fck) * 1e6       # N/m²


def floor_mass(b: Building, roof: bool) -> float:
    """Vibrating mass of the slab, kg/m² (DL + 10% LL)."""
    sl = slab_loads(b, roof)
    return (sl["dl"] + 0.1 * sl["ll"]) * 1000 / G


def slab_frequency(b: Building, i: int, j: int, roof: bool):
    sx, sy = b.x_spans[i], b.y_spans[j]
    lx, ly = min(sx, sy), max(sx, sy)
    t = b.slab_t / 1000
    D = E_dyn(b.fck) * t ** 3 / (12 * (1 - 0.2 ** 2))
    m = floor_mass(b, roof)
    if ly / lx > 2:      # one-way slab strip
        f_ss = (math.pi / 2) * math.sqrt(D / m) / lx ** 2
        n_cont = 2
    else:
        f_ss = (math.pi / 2) * math.sqrt(D / m) * (1 / lx ** 2 + 1 / ly ** 2)
        case, dl, ds = panel_case(b, i, j)
        n_cont = 4 - dl - ds
    # The lowest mode of a continuous floor is the "checkerboard" mode (neighbouring panels move in
    # opposite directions), whose frequency equals the simply supported panel → no edge-fixity bonus.
    k = 1.0
    return f_ss * k, {"D": D, "m": m, "f_ss": f_ss, "k_edge": k, "n_cont": n_cont}


def beam_frequency(b: Building, bl, span: int):
    L = bl.spans[span]
    bw, Dm = bl.bw / 1000, bl.D / 1000
    Df = b.slab_t / 1000
    l0 = 0.7 * L
    bf = (l0 / 12 + bw + 3 * Df) if bl.external else (l0 / 6 + bw + 6 * Df)
    # T-section second moment of area (gross)
    A1, y1 = bf * Df, Df / 2
    A2, y2 = bw * (Dm - Df), Df + (Dm - Df) / 2
    yc = (A1 * y1 + A2 * y2) / (A1 + A2)
    I = bf * Df ** 3 / 12 + A1 * (yc - y1) ** 2 + bw * (Dm - Df) ** 3 / 12 + A2 * (yc - y2) ** 2
    mbar = (bl.wd[span] + 0.1 * bl.wl[span]) * 1000 / G      # kg/m (beam + walls + slab share)
    k = 1.0   # continuous beams: lowest mode = alternate spans up/down = simply supported span
    f = (math.pi / 2) * math.sqrt(E_dyn(b.fck) * I / mbar) / L ** 2 * k
    return f, {"I": I, "bf": bf, "m": mbar, "k_end": k}


def floor_frequencies(b: Building, res: dict) -> list:
    """System frequency of every slab panel at every suspended level."""
    nx, ny = len(b.x_spans), len(b.y_spans)
    out = []
    levels = [lv for lv in dict.fromkeys(bl.level for bl in res["lines"]) if lv != "Plinth"]
    lines = {(bl.level, bl.direction, bl.grid): bl for bl in res["lines"]}
    for lev in levels:
        roof = lev == "Roof"
        for i in range(nx):
            for j in range(ny):
                fs, sd = slab_frequency(b, i, j, roof)
                fb = []
                for g in (chr(65 + j), chr(66 + j)):           # X beams on the two lettered lines
                    bl = lines[(lev, "X", g)]
                    fb.append((beam_frequency(b, bl, i)[0], bl.name))
                for g in (str(i + 1), str(i + 2)):             # Y beams on the two numbered lines
                    bl = lines[(lev, "Y", g)]
                    fb.append((beam_frequency(b, bl, j)[0], bl.name))
                fbm, bname = min(fb)
                fsys = 1 / math.sqrt(1 / fs ** 2 + 1 / fbm ** 2)
                out.append({"level": lev, "panel": f"S{i+1}{chr(65+j)}", "i": i, "j": j,
                            "f_slab": fs, "f_beam": fbm, "beam": bname, "f_sys": fsys,
                            "x": (b.x_grid[i] + b.x_grid[i + 1]) / 2, "y": (b.y_grid[j] + b.y_grid[j + 1]) / 2,
                            "slab": sd})
    return out


def sway_frequency(b: Building) -> float:
    """Whole-building fundamental frequency, IS 1893 (Part 1):2016 Cl. 7.6.2 (RC frame with infill)."""
    h = b.plinth_height + b.n_storeys * b.floor_height
    d = min(b.Lx, b.Ly)
    T = 0.09 * h / math.sqrt(d)
    return 1 / T


def min_floor_frequency(b: Building, res: dict) -> float:
    return min(f["f_sys"] for f in floor_frequencies(b, res))


# --------------------------------------------------------------------------
# ground vibration and response
# --------------------------------------------------------------------------
def alpha(b: Building, f: float) -> float:
    return SOIL[b.soil_class][0] * f / 5.0


def source_ppv(b: Building):
    """(PPV at reference distance, reference distance, note)."""
    if b.ppv_measured > 0:
        return b.ppv_measured, b.ppv_ref_distance, f"measured {b.ppv_measured:.2f} mm/s at {b.ppv_ref_distance:.1f} m"
    v = ROAD_PPV_5M[b.road_condition] * SOIL[b.soil_class][2]
    return v, 5.0, (f"estimated {v:.2f} mm/s at 5 m ({b.road_condition.lower()} road, soil class "
                    f"{b.soil_class.split(' ')[0]}) — indicative only, measure on site")


def ppv_at(b: Building, r: float, f: float | None = None) -> float:
    v0, r0, _ = source_ppv(b)
    f = f or b.vib_fdom
    r = max(r, 0.5)
    return v0 * (r0 / r) ** 0.5 * math.exp(-alpha(b, f) * (r - r0))


def distance_to_road(b: Building, x: float, y: float) -> float:
    s = b.road_side
    if s.startswith("Bottom"):
        return b.road_distance + y
    if s.startswith("Top"):
        return b.road_distance + (b.Ly - y)
    if s.startswith("Left"):
        return b.road_distance + x
    if s.startswith("Right"):
        return b.road_distance + (b.Lx - x)
    return math.inf


def amplification(fn: float, f: float, zeta: float, cycles: float) -> float:
    """Floor/ground velocity ratio: base-excitation transmissibility, limited by the
    build-up possible in a short vehicle pulse of `cycles` cycles: (1 − e^(−2πζN)) / (2ζ)."""
    r = f / fn
    T = math.sqrt((1 + (2 * zeta * r) ** 2) / ((1 - r ** 2) ** 2 + (2 * zeta * r) ** 2))
    cap = (1 - math.exp(-2 * math.pi * zeta * cycles)) / (2 * zeta)
    return min(T, max(cap, 1.0))


def din_limit(f: float, sensitive: bool) -> float:
    """DIN 4150-3 short-term guideline PPV at the foundation (mm/s). Line 2 residential, line 3 sensitive."""
    if sensitive:
        pts = ([1, 10, 50, 100], [3, 3, 8, 10])
    else:
        pts = ([1, 10, 50, 100], [5, 5, 15, 20])
    return float(np.interp(f, *pts))


FLOOR_LIMIT = 10.0   # mm/s, vertical floor vibration (DIN 4150-3, long-term guideline)

VDV_LIMITS = {  # BS 6472-1:2008 residential, m/s^1.75: (low probability upper, possible upper, probable upper)
    "day": (0.4, 0.8, 1.6), "night": (0.2, 0.4, 0.8)}


def wb(f: float) -> float:
    """Approximate BS 6472-1 / ISO 2631 vertical weighting Wb (flat ≈ 1 between 5 and 16 Hz)."""
    if f < 4:
        return 0.4 + 0.6 * (max(f, 1) - 1) / 3
    if f < 5:
        return 0.9 + 0.1 * (f - 4)
    if f <= 16:
        return 1.0
    return 16 / f


def evdv(v_peak_mm: float, f: float, n: float, t: float) -> float:
    """Estimated VDV (m/s^1.75): eVDV = 1.4·a_w,rms·(n·t)^0.25 (BS 6472-1, low crest factor sources)."""
    a_rms = wb(f) * 2 * math.pi * f * v_peak_mm / 1000 / math.sqrt(2)
    return 1.4 * a_rms * (max(n, 0) * t) ** 0.25


def vdv_rating(v: float, period: str) -> str:
    lo, mid, hi = VDV_LIMITS[period]
    if v <= lo:
        return "low probability of adverse comment"
    if v <= mid:
        return "adverse comment possible"
    if v <= hi:
        return "adverse comment probable"
    return "adverse comment very likely"


def comfort_base(f: float) -> float:
    """ISO 10137 / BS 6472 vertical base curve as rms velocity (mm/s)."""
    f = max(f, 1.0)
    if f >= 8:
        return 0.1
    a = 0.005 if f >= 4 else 0.005 * math.sqrt(4 / f)
    return a / (2 * math.pi * f) * 1000


def assess(b: Building, res: dict) -> dict:
    steps = []
    on_road = b.road_side != "None"
    v0, r0, src = source_ppv(b)
    fmin, fmax = b.vib_fmin, b.vib_fmax
    sens = b.vib_building_class.startswith("Sensitive")
    steps.append(f"Source: {src}.")
    steps.append(f"Soil class {b.soil_class}: α = {SOIL[b.soil_class][0]:.4f} 1/m at 5 Hz (∝ f). "
                 f"Dominant traffic band {fmin:.0f}–{fmax:.0f} Hz, dominant frequency {b.vib_fdom:.0f} Hz.")
    # ---- foundations ----
    cols = []
    for c in res["col_loads"]:
        r = distance_to_road(b, c["x"], c["y"])
        v = ppv_at(b, r) if on_road else 0.0
        cols.append({"column": c["column"], "distance": r, "ppv_ground": v, "ppv": v * b.vib_coupling})
    front = min(cols, key=lambda c: c["distance"]) if on_road else None
    lim = din_limit(b.vib_fdom, sens)
    if on_road:
        steps.append(f"Ground PPV at the nearest column {front['column']} (r = {front['distance']:.1f} m): "
                     f"v = v₀·(r₀/r)^0.5·e^(−α(r−r₀)) = **{front['ppv_ground']:.2f} mm/s**; at the footing "
                     f"(soil–footing coupling {b.vib_coupling:.2f}) = **{front['ppv']:.2f} mm/s**")
        steps.append(f"DIN 4150-3 guideline at {b.vib_fdom:.0f} Hz ({'line 3, sensitive' if sens else 'line 2, residential'}): "
                     f"**{lim:.1f} mm/s** → " + ("✅ no damage expected" if front["ppv"] <= lim else "❌ damage risk"))

    # ---- floors ----
    floors = floor_frequencies(b, res)
    fband = np.linspace(fmin, fmax, 41)
    upper = b.vib_model.startswith("Upper")
    for fl in floors:
        r = distance_to_road(b, fl["x"], fl["y"])
        fl["band"] = ("inside" if fmin <= fl["f_sys"] <= fmax else
                      "near" if fmin / 1.2 <= fl["f_sys"] <= fmax * 1.2 else "clear")
        best_u, best_e = (0.0, fmin, 1.0), (0.0, fmin, 1.0)
        for f in fband:
            vg = (ppv_at(b, r, f) * b.vib_coupling) if on_road else 0.0
            A_u = amplification(fl["f_sys"], f, b.vib_damping, b.vib_cycles)
            A_e = b.vib_floor_amp if fl["band"] != "clear" else max(1.0, b.vib_floor_amp * 0.65)
            if vg * A_u > best_u[0]:
                best_u = (vg * A_u, f, A_u)
            if vg * A_e > best_e[0]:
                best_e = (vg * A_e, f, A_e)
        use = best_u if upper else best_e
        fl["ppv_floor"], fl["f_resp"], fl["A"] = use
        fl["ppv_floor_upper"], fl["A_upper"] = best_u[0], best_u[2]
        fl["ppv_floor_typ"], fl["A_typ"] = best_e[0], best_e[2]
        fresp = fl["f_sys"] if fl["band"] != "clear" else use[1]
        fl["vdv_day"] = evdv(fl["ppv_floor"], fresp, b.heavy_day, b.event_s) if on_road else 0.0
        fl["vdv_night"] = evdv(fl["ppv_floor"], fresp, b.heavy_night, b.event_s) if on_road else 0.0
        fl["R"] = fl["vdv_night"] / VDV_LIMITS["night"][0]     # ≤ 1 → low probability of comment at night
    gov = max(floors, key=lambda x: x["R"]) if on_road else min(floors, key=lambda x: x["f_sys"])
    sd = gov["slab"]
    steps.append(f"Governing panel **{gov['panel']} ({gov['level']})**: slab f = (π/2)√(D/m)(1/lx²+1/ly²) × k_edge "
                 f"= {sd['f_ss']:.1f} × {sd['k_edge']:.2f} = **{gov['f_slab']:.1f} Hz** "
                 f"(D = {sd['D']/1e6:.2f} MN·m, m = {sd['m']:.0f} kg/m², {sd['n_cont']} continuous edges)")
    steps.append(f"Most flexible edge beam ({gov['beam']}): **{gov['f_beam']:.1f} Hz**; floor system (Dunkerley) "
                 f"1/f² = 1/{gov['f_slab']:.1f}² + 1/{gov['f_beam']:.1f}² → **f = {gov['f_sys']:.1f} Hz** — "
                 + {"inside": "❗ inside the traffic band (resonance possible)",
                    "near": "⚠️ close to the traffic band", "clear": "✅ clear of the traffic band"}[gov["band"]])
    if on_road:
        steps.append(f"Floor response ({b.vib_model.lower()}): footing PPV × floor amplification "
                     f"{gov['A']:.1f} → floor PPV = **{gov['ppv_floor']:.2f} mm/s** (limit {FLOOR_LIMIT:.0f} mm/s). "
                     f"Typical model ×{gov['A_typ']:.1f} → {gov['ppv_floor_typ']:.2f} mm/s; resonance upper bound "
                     f"×{gov['A_upper']:.1f} (ζ = {b.vib_damping:.2f}, {b.vib_cycles:.0f}-cycle build-up) → "
                     f"{gov['ppv_floor_upper']:.2f} mm/s")
        steps.append(f"Comfort (BS 6472-1:2008): eVDV = 1.4·a_w,rms·(n·t)^0.25 with {b.heavy_day:.0f} heavy vehicles "
                     f"by day and {b.heavy_night:.0f} by night, {b.event_s:.1f} s each → "
                     f"**day {gov['vdv_day']:.2f}** ({vdv_rating(gov['vdv_day'], 'day')}), "
                     f"**night {gov['vdv_night']:.2f} m/s^1.75** ({vdv_rating(gov['vdv_night'], 'night')})")

    # ---- stiffening advice ----
    advice = []
    target = 1.2 * fmax
    if gov["band"] != "clear" and target <= 30:
        ratio = target / gov["f_sys"]
        D_new = math.ceil(next(bl.D for bl in res["lines"] if bl.name == gov["beam"]) * ratio ** (2 / 3) / 25) * 25
        t_new = math.ceil(b.slab_t * ratio / 5) * 5
        advice.append(f"To move floors above the band (≥ {target:.0f} Hz) the frequency must rise ×{ratio:.2f}: "
                      f"roughly beams {D_new:.0f} mm deep and slab {t_new:.0f} mm — check if that is economical.")
    elif gov["band"] != "clear":
        advice.append(f"Moving floors above {target:.0f} Hz is not practical for a house — control the response instead "
                      "(source, damping, partitions).")
    if on_road and gov["R"] > 1.0:
        advice.append("Biggest gain: remove speed breakers / repair potholes in front of the house "
                      "(source PPV can drop 2–5×). Then: heavier floor finishes and full-height partitions (damping).")
    # ---- soil settlement ----
    granular = b.soil_class.startswith("I –") or "sand" in b.soil_class
    risk = "High" if (b.spt_n < 10 and granular) else ("Moderate" if b.spt_n < 20 and granular else "Low")
    soil_note = {"High": "Loose granular soil — repeated traffic vibration can densify it and cause extra settlement "
                         "of road-side footings. Compact the founding soil, go to N ≥ 15 strata, or use a raft / ground improvement.",
                 "Moderate": "Medium-dense soil — keep footings on undisturbed soil, compact backfill in layers, "
                             "tie footings with plinth beams.",
                 "Low": "Dense / cohesive soil — vibration-induced settlement unlikely."}[risk]
    impact = []
    if on_road:
        face = [c["column"] for c in cols if abs(c["distance"] - front["distance"]) < 1e-6]
        impact = face
    return {"on_road": on_road, "source": (v0, r0, src), "columns": cols, "front": front, "din_limit": lim,
            "floors": floors, "gov": gov, "sway": sway_frequency(b), "steps": steps, "advice": advice,
            "soil_risk": risk, "soil_note": soil_note, "impact_columns": impact}
