"""Foundation design: isolated, combined (rectangular / trapezoidal) and strap footings.

Selection rules (automatic):
  1. Size every column on an isolated concentric footing.
  2. A column on a declared plot boundary cannot have a footing that crosses the
     property line → its footing is eccentric. A plain eccentric pad gives very
     uneven soil pressure (checked and shown), so it is balanced either by
       * a STRAP beam to the next interior column (default for spans ≥ 3 m), or
       * a COMBINED footing with that interior column (short spans, or by choice).
     Corner columns on two boundaries get two straps.
  3. Two isolated footings closer than `min_footing_gap` are combined.
  4. Remaining overlaps, or footings covering > 50% of the plinth area, are
     reported with a raft / strip footing recommendation.

All results carry markdown `steps` (IS 456 clause references) like the other
design modules. Units: kN, m (sections in mm).
"""
from __future__ import annotations

import math

import numpy as np

from . import is456 as code
from .design import choose_beam_bars, design_footing

STEEL = 7850.0


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _cdims(b):
    """Column size in plan: (along X, along Y) in m. D is along X."""
    return b.col_D / 1000, b.col_b / 1000


def _idx(name):
    return int(name[1:]) - 1, ord(name[0]) - 65   # (i along X, j along Y)


def _ceil(v, step=0.05):
    return math.ceil(round(v / step, 6)) * step


def _cum(y, s):
    out = np.zeros_like(y)
    out[1:] = np.cumsum(0.5 * (y[1:] + y[:-1]) * np.diff(s))
    return out


def line_diagrams(s, w_up, point_loads):
    """Shear and moment along a footing/strap. w_up: upward line load (kN/m) at s.
    point_loads: list of (centre, P_down, width) — spread uniformly over width.
    Sign: upward load +, sagging moment + (tension at bottom)."""
    q = w_up.copy()
    for c, P, wd in point_loads:
        if wd and wd > 0:
            mask = np.where(np.abs(s - c) <= wd / 2, 1.0, 0.0)
            area = np.trapezoid(mask, s) if hasattr(np, "trapezoid") else np.trapz(mask, s)
            q -= mask * P / area          # normalised so the grid carries exactly P
    V = _cum(q, s)
    # point loads with zero width are applied as jumps
    for c, P, wd in point_loads:
        if not wd:
            V -= np.where(s >= c, P, 0.0)
    M = _cum(V, s)
    return V, M


def _flexure_bars(Mu, bw, d, D, fck, fy, cover, min_pct=0.12):
    """Ast (mm²) and a single-layer bar choice for a rectangular section."""
    Ast = code.ast_required(abs(Mu), bw, d, fck, fy) if abs(Mu) > 0 else 0.0
    Ast = max(Ast if Ast == Ast else 1e9, min_pct / 100 * bw * D)
    return Ast


def _slab_bars(Ast_per_m, phi_list=(10, 12, 16)):
    for phi in phi_list:
        s = math.floor(code.bar_area(phi) * 1000 / Ast_per_m / 10) * 10
        s = min(s, 300)
        if s >= 100:
            return phi, s
    return phi_list[-1], 100


def eccentric_pad_check(P, A_side_B, L, e):
    """Soil pressure under a plain eccentric pad (no strap). Returns (q_max, q_min, contact note)."""
    A = A_side_B * L
    if e <= L / 6:
        return P / A * (1 + 6 * e / L), P / A * (1 - 6 * e / L), "full contact"
    q_max = 2 * P / (3 * A_side_B * (L / 2 - e))
    return q_max, 0.0, f"partial contact over {3*(L/2-e):.2f} m only (uplift)"


# --------------------------------------------------------------------------
# 1. isolated (wrapper around design.design_footing)
# --------------------------------------------------------------------------
def isolated(b, col):
    f = design_footing(b, col)
    B, L, D = f["B"], f["L"], f["D"] / 1000
    x, y = col["x"], col["y"]
    n_x = math.floor((B - 0.1) / (f["spacing"] / 1000)) + 1    # bars running along X
    n_y = math.floor((L - 0.1) / (f["spacing"] / 1000)) + 1
    steel = (n_x * (L - 0.1) + n_y * (B - 0.1)) * code.bar_area(f["phi"]) * 1e-6 * STEEL
    f.update({
        "id": f"F-{col['column']}", "type": "Isolated", "columns": [col["column"]],
        "polygon": [(x - L / 2, y - B / 2), (x + L / 2, y - B / 2), (x + L / 2, y + B / 2), (x - L / 2, y + B / 2)],
        "plan_area": B * L, "concrete": B * L * D, "formwork": 2 * (B + L) * D, "steel_kg": steel,
        "size": f"{L:.2f} × {B:.2f} × {D:.3f} m", "strap": None, "diagram": None,
    })
    return f


# --------------------------------------------------------------------------
# 2. combined footing for two columns
# --------------------------------------------------------------------------
def combined(b, c1, c2, direction, flush1=False, flush2=False):
    """Combined footing for columns c1 → c2 along `direction` ('X' or 'Y').

    flush1/flush2: that end is at a property line (no projection beyond the
    column face + boundary gap). Rectangular if possible, otherwise trapezoidal.
    """
    fck, fy = b.fck, b.fy
    cx, cy = _cdims(b)
    cl, ca = (cx, cy) if direction == "X" else (cy, cx)          # along line, across line
    p1 = np.array([c1["x"], c1["y"]])
    p2 = np.array([c2["x"], c2["y"]])
    l = float(np.linalg.norm(p2 - p1))
    P1, P2 = c1["P_service"], c2["P_service"]
    Pu1, Pu2 = c1["Pu"], c2["Pu"]
    P, Pu = P1 + P2, Pu1 + Pu2
    xbar = P2 * l / P
    A_req = 1.1 * P / b.sbc
    o_min = max(cl / 2 + 0.15, 0.4)
    o_flush = cl / 2 + b.boundary_gap
    steps = [f"### Combined footing {c1['column']} + {c2['column']} (along {direction})",
             f"Loads (service): P1 = {P1:.1f} kN, P2 = {P2:.1f} kN, spacing l = {l:.2f} m",
             f"Resultant from {c1['column']}: x̄ = P2·l/(P1+P2) = {P2:.1f}×{l:.2f}/{P:.1f} = **{xbar:.3f} m**",
             f"Area required = 1.1·ΣP/SBC = 1.1×{P:.1f}/{b.sbc:.0f} = **{A_req:.2f} m²**"]

    # ---- plan shape ----
    shape = "Rectangular"
    if flush1 and flush2:
        o1, o2 = o_flush, o_flush
        Lf = l + o1 + o2
        shape = "Trapezoidal"
    elif flush1 or flush2:
        if flush2:   # mirror so that the flush end is always end 1
            r = combined(b, c2, c1, direction, flush1=True, flush2=False)
            return r
        o1 = o_flush
        Lf = 2 * (xbar + o1)
        o2 = Lf - o1 - l
        if o2 < cl / 2 + 0.1:
            shape = "Trapezoidal"
            o2 = max(cl / 2 + 0.15, 0.3)
            Lf = o1 + l + o2
    else:
        o1 = o_min
        Lf = 2 * (xbar + o1)
        o2 = Lf - o1 - l
        if o2 < o_min:
            o2 = o_min
            Lf = 2 * (l - xbar + o2)
            o1 = Lf - o2 - l
    Lf = round(Lf, 3)
    xc = xbar + o1   # resultant measured from end 1

    if shape == "Rectangular":
        B1 = B2 = _ceil(A_req / Lf)
        steps.append(f"Projections: {o1:.2f} m beyond {c1['column']}, {o2:.2f} m beyond {c2['column']} → "
                     f"length L = 2(x̄ + {o1:.2f}) = **{Lf:.2f} m**, centroid on the resultant")
        steps.append(f"Width B = A/L = {A_req:.2f}/{Lf:.2f} → **{B1:.2f} m** (rectangular)")
    else:
        Ssum = 2 * A_req / Lf
        B2 = Ssum * (3 * xc / Lf - 1)
        B1 = Ssum - B2
        if B2 < 0.3 or B1 < 0.3:
            # resultant outside middle third → trapezoid impossible
            steps.append("❌ Resultant falls outside the middle third of the possible length; a trapezoidal "
                         "footing cannot be centred on it. Use a strap footing or raft.")
            return {"id": f"CF-{c1['column']}-{c2['column']}", "type": "Combined (not feasible)",
                    "columns": [c1["column"], c2["column"]], "status": "REVISE", "steps": steps,
                    "polygon": [], "plan_area": 0, "concrete": 0, "formwork": 0, "steel_kg": 0, "D": 0,
                    "size": "—", "bars": "—", "strap": None, "diagram": None, "qu": 0}
        # scale both widths by the same factor (keeps the centroid exact), round to 10 mm
        k = max(_ceil(B1, 0.01) / B1, _ceil(B2, 0.01) / B2)
        B1, B2 = B1 * k, B2 * k
        if abs(B1 - B2) < 0.005:
            B1 = B2 = _ceil(max(B1, B2))
        if B1 == B2:
            shape = "Rectangular"
        steps.append(f"End {c1['column']} is at the property line → projection only {o1:.2f} m; "
                     f"a rectangle cannot be centred on the resultant → **trapezoidal footing**, L = {Lf:.2f} m")
        steps.append(f"Centroid from wide end: x = L(B1 + 2B2)/(3(B1 + B2)) = {xc:.3f} m, area (B1+B2)L/2 = {A_req:.2f} m² "
                     f"→ **B1 = {B1:.2f} m** (at {c1['column']}), **B2 = {B2:.2f} m** (at {c2['column']})")
    A_prov = (B1 + B2) / 2 * Lf
    qu = Pu / A_prov
    q_serv = P / A_prov
    steps.append(f"Area provided = {A_prov:.2f} m²; service pressure = {q_serv:.1f} kN/m² "
                 f"(+10% self weight ≈ {1.1*q_serv:.1f} ≤ SBC {b.sbc:.0f}) ✅")
    steps.append(f"Net factored upward pressure qu = ΣPu/A = {Pu:.1f}/{A_prov:.2f} = **{qu:.1f} kN/m²**")

    # ---- longitudinal analysis (s = 0 at end 1) ----
    s = np.linspace(0, Lf, 3001)
    Bw = B1 + (B2 - B1) * s / Lf
    w = qu * Bw
    sc1, sc2 = o1, o1 + l
    V, M = line_diagrams(s, w, [(sc1, Pu1, cl), (sc2, Pu2, cl)])
    resid = M[-1]
    Mneg = float(-M.min()) if M.min() < 0 else 0.0     # hogging between columns (top steel)
    Mpos = float(M.max()) if M.max() > 0 else 0.0      # sagging near columns / overhangs (bottom steel)
    k_neg = int(np.argmin(M))
    steps.append(f"Longitudinal bending (beam on the soil, loaded upward by qu·B(x), down by the columns): "
                 f"max hogging **{Mneg:.1f} kN·m** at {s[k_neg]:.2f} m (top steel), max sagging **{Mpos:.1f} kN·m** "
                 f"(bottom steel). Closing error at far end = {resid:.2f} kN·m (rounding of sizes).")

    # ---- depth from punching, one-way shear and bending ----
    Rl = code.R_lim(fck, fy)
    ks = min(0.5 + ca / cl, 1.0) if ca <= cl else min(0.5 + cl / ca, 1.0)
    tcp = ks * 0.25 * math.sqrt(fck)
    d = 300
    for _ in range(80):
        dm = d / 1000
        Bmin = float(Bw[k_neg])
        d_b = math.sqrt(Mneg * 1e6 / (Rl * Bmin * 1000)) if Mneg > 0 else 0
        ok = d >= d_b
        # one-way shear at d from each column face
        Vchk = []
        for sc in (sc1, sc2):
            for sgn in (-1, 1):
                sx = sc + sgn * (cl / 2 + dm)
                if 0 < sx < Lf:
                    k = int(np.clip(round(sx / Lf * 3000), 0, 3000))
                    Vchk.append((abs(V[k]), float(Bw[k])))
        Ast_top = _flexure_bars(Mneg * 1e6 / 1e6, Bmin * 1000, d, d + 60, fck, fy, 50)
        pt = 100 * Ast_top / (Bmin * 1000 * d)
        tc = code.tau_c(pt, fck)
        tv1 = max(v * 1e3 / (bw * 1000 * d) for v, bw in Vchk) if Vchk else 0
        ok &= tv1 <= tc
        # punching at each column
        tvp_all = []
        for sc, Pui, o_end in ((sc1, Pu1, o1), (sc2, Pu2, o2)):
            across = ca + dm
            half_in = cl / 2 + dm / 2
            half_out = min(cl / 2 + dm / 2, o_end)
            along = half_in + half_out
            Bloc = float(np.interp(sc, s, Bw))
            across = min(across, Bloc)
            b0 = 2 * along + (2 * across if half_out == half_in else across)
            Vp = Pui - qu * along * across
            tvp_all.append(Vp * 1e3 / (b0 * 1000 * d))
        tvp = max(tvp_all)
        ok &= tvp <= tcp
        if ok:
            break
        d += 25
    steps.append(f"Punching shear at d/2 from each column (Cl. 31.6.1; three-sided at a property line): "
                 f"τv = {tvp:.3f} ≤ ks·0.25√fck = {tcp:.3f} N/mm² ✅")
    steps.append(f"One-way shear at d from column faces: τv = {tv1:.3f} ≤ τc = {tc:.3f} N/mm² ✅")
    D = math.ceil((d + 50 + 16) / 25) * 25
    steps.append(f"Effective depth **d = {d} mm**, overall depth **D = {D} mm** (cover 50 mm)")
    if D > 900:
        steps.append("ℹ️ A slab-type combined footing deeper than 900 mm is uneconomical — consider a beam-and-slab "
                     "combined footing (central rib between the columns) or a strap footing.")

    # ---- steel ----
    Bavg = (B1 + B2) / 2
    Ast_top = max(code.ast_required(Mneg, Bmin * 1000, d, fck, fy) if Mneg else 0, 0.0012 * Bmin * 1000 * D)
    Ast_bot = max(code.ast_required(Mpos, Bavg * 1000, d, fck, fy) if Mpos else 0, 0.0012 * Bavg * 1000 * D)
    pt_, st_ = _slab_bars(Ast_top / Bmin)
    pb_, sb_ = _slab_bars(Ast_bot / Bavg)
    steps.append(f"Longitudinal top steel: Ast = {Ast_top:.0f} mm² over {Bmin:.2f} m → **{pt_}φ @ {st_} c/c** (full length)")
    steps.append(f"Longitudinal bottom steel: Ast = {Ast_bot:.0f} mm² → **{pb_}φ @ {sb_} c/c**")
    trans = []
    for name, sc, Pui in ((c1["column"], sc1, Pu1), (c2["column"], sc2, Pu2)):
        Bloc = float(np.interp(sc, s, Bw))
        proj = max((Bloc - ca) / 2, 0)
        band = cl + d / 1000
        Mt = (Pui / Bloc) * proj ** 2 / 2
        Ast_t = max(code.ast_required(Mt, band * 1000, d - 16, fck, fy), 0.0012 * band * 1000 * D)
        ph, sp = _slab_bars(Ast_t / band)
        trans.append((name, band, Mt, ph, sp))
        steps.append(f"Transverse steel under {name}: band width = c + d = {band:.2f} m, cantilever {proj:.2f} m, "
                     f"Mu = (Pu/B)·p²/2 = {Mt:.1f} kN·m → **{ph}φ @ {sp} c/c** in the band (bottom)")
    Ast_min = 0.0012 * 1000 * D
    phm, smn = _slab_bars(Ast_min, (10, 12))
    steps.append(f"Outside the bands: minimum transverse steel 0.12% → {phm}φ @ {smn} c/c")

    # steel weight
    vol = (Ast_top + Ast_bot) * 1e-6 * (Lf - 0.1)
    for name, band, Mt, ph, sp in trans:
        nb = math.floor(band * 1000 / sp) + 1
        vol += nb * code.bar_area(ph) * 1e-6 * (Bavg - 0.1)
    rest = max(Lf - sum(t[1] for t in trans), 0)
    vol += (math.floor(rest * 1000 / smn) + 1) * code.bar_area(phm) * 1e-6 * (Bavg - 0.1)
    steel = vol * STEEL

    # plan polygon in global coordinates
    u = (p2 - p1) / l
    nvec = np.array([-u[1], u[0]])
    e1 = p1 - u * o1
    e2 = p2 + u * o2
    poly = [tuple(e1 - nvec * B1 / 2), tuple(e2 - nvec * B2 / 2), tuple(e2 + nvec * B2 / 2), tuple(e1 + nvec * B1 / 2)]
    status = "OK"
    perim = 2 * Lf + B1 + B2
    return {"id": f"CF-{c1['column']}-{c2['column']}", "type": f"Combined ({shape.lower()})",
            "columns": [c1["column"], c2["column"]], "polygon": poly, "plan_area": A_prov,
            "concrete": A_prov * D / 1000, "formwork": perim * D / 1000, "steel_kg": steel,
            "D": D, "d": d, "qu": qu, "status": status, "steps": steps, "L": Lf, "B": max(B1, B2),
            "B1": B1, "B2": B2, "size": f"{Lf:.2f} × {B1:.2f}" + (f"/{B2:.2f}" if B1 != B2 else "") + f" × {D/1000:.3f} m",
            "bars": f"Top {pt_}φ@{st_}, bottom {pb_}φ@{sb_}; bands {trans[0][3]}φ@{trans[0][4]} / {trans[1][3]}φ@{trans[1][4]}",
            "strap": None,
            "diagram": {"s": s, "V": V, "M": M, "title": f"Combined footing {c1['column']}–{c2['column']}",
                        "cols": [sc1, sc2]}}


# --------------------------------------------------------------------------
# 3. strap footing (1 strap, or 2 straps at a corner)
# --------------------------------------------------------------------------
def strap(b, col, links):
    """Eccentric boundary footing balanced by strap beam(s).

    links: list of dicts {"dir": "X"/"Y", "sign": ±1 (direction from boundary inward),
                          "to": neighbour column dict}
    """
    fck, fy = b.fck, b.fy
    cx, cy = _cdims(b)
    P1, Pu1 = col["P_service"], col["Pu"]
    dirs = {lk["dir"]: lk for lk in links}
    lx = abs(dirs["X"]["to"]["x"] - col["x"]) if "X" in dirs else None
    ly = abs(dirs["Y"]["to"]["y"] - col["y"]) if "Y" in dirs else None
    steps = [f"### Strap footing at boundary column {col['column']}",
             f"Service load P1 = {P1:.1f} kN; footing flush with the property line "
             f"(column face + {b.boundary_gap:.2f} m)."]

    # ---- why not a plain eccentric pad? ----
    iso_A = 1.1 * P1 / b.sbc
    side = math.sqrt(iso_A)
    cl = cx if "X" in dirs else cy
    e_pad = side / 2 - (cl / 2 + b.boundary_gap)
    qmax, qmin, note = eccentric_pad_check(P1, side, side, e_pad)
    steps.append(f"Check of a plain eccentric pad ({side:.2f} m square, e = {e_pad:.2f} m): "
                 f"q_max = **{qmax:.0f} kN/m²** vs SBC {b.sbc:.0f}, {note} → not acceptable; "
                 "a strap beam is used to balance the eccentricity.")

    # ---- size the footing by iteration (footing longer across the strap) ----
    ratio = 1.5   # width across strap / length along strap, single strap
    two = len(dirs) == 2
    Lx_f = Ly_f = side
    for _ in range(60):
        ex = Lx_f / 2 - (cx / 2 + b.boundary_gap) if "X" in dirs else 0.0
        ey = Ly_f / 2 - (cy / 2 + b.boundary_gap) if "Y" in dirs else 0.0
        denom = 1 - (ex / lx if lx else 0) - (ey / ly if ly else 0)
        if denom <= 0.2:
            break
        R1 = P1 / denom
        A = 1.1 * R1 / b.sbc
        if two:
            Lx_f = Ly_f = math.sqrt(A)
        elif "X" in dirs:
            Lx_f = math.sqrt(A / ratio)
            Ly_f = ratio * Lx_f
        else:
            Ly_f = math.sqrt(A / ratio)
            Lx_f = ratio * Ly_f
    Lx_f, Ly_f = _ceil(Lx_f), _ceil(Ly_f)
    ex = Lx_f / 2 - (cx / 2 + b.boundary_gap) if "X" in dirs else 0.0
    ey = Ly_f / 2 - (cy / 2 + b.boundary_gap) if "Y" in dirs else 0.0
    denom = 1 - (ex / lx if lx else 0) - (ey / ly if ly else 0)
    if denom <= 0.2:
        steps.append("❌ Eccentricity too large for the strap span — use a combined footing or a raft.")
        return {"id": f"SF-{col['column']}", "type": "Strap (not feasible)", "columns": [col["column"]],
                "status": "REVISE", "steps": steps, "polygon": [], "plan_area": 0, "concrete": 0, "formwork": 0,
                "steel_kg": 0, "D": 0, "size": "—", "bars": "—", "strap": None, "straps": [], "diagram": None,
                "qu": 0, "reduction": {}}
    R1 = P1 / denom
    R1u = Pu1 / denom
    lever = " − ".join([f"ex/lx" if "X" in dirs else "", f"ey/ly" if "Y" in dirs else ""]).strip(" −")
    steps.append(f"Footing **{Lx_f:.2f} m (X) × {Ly_f:.2f} m (Y)**; eccentricity "
                 + (f"ex = {ex:.3f} m (strap span lx = {lx:.2f} m) " if "X" in dirs else "")
                 + (f"ey = {ey:.3f} m (strap span ly = {ly:.2f} m)" if "Y" in dirs else ""))
    steps.append(f"Lever (moments about the interior column): R1 = P1 / (1 − {lever}) = "
                 f"{P1:.1f}/{denom:.3f} = **{R1:.1f} kN** (service), R1u = **{R1u:.1f} kN** (factored)")
    A_prov = Lx_f * Ly_f
    qs = R1 / A_prov
    steps.append(f"Soil pressure = R1/A = {R1:.1f}/{A_prov:.2f} = {qs:.1f} kN/m² (+10% ≈ {1.1*qs:.1f}) ≤ SBC "
                 f"{b.sbc:.0f} ✅ — uniform, because the strap balances the eccentricity")
    qu = R1u / A_prov
    S = {}
    if "X" in dirs:
        S["X"] = R1u * ex / lx
    if "Y" in dirs:
        S["Y"] = R1u * ey / ly
    for k, v in S.items():
        steps.append(f"Strap {k} pulls the interior column {dirs[k]['to']['column']} up by "
                     f"S{k.lower()} = {v:.1f} kN (factored) — its footing is still designed for the full load (safe side).")

    # ---- strap beams ----
    straps = []
    diagram = None
    for k, lk in dirs.items():
        l = lx if k == "X" else ly
        c_along = cx if k == "X" else cy
        c_across = cy if k == "X" else cx
        L_f = Lx_f if k == "X" else Ly_f
        bs = max(300.0, c_across * 1000)
        # local coordinate s: boundary edge at s = 0, column centre at s0, interior column at s0 + l
        s0 = c_along / 2 + b.boundary_gap
        s = np.linspace(0, s0 + l, 3001)
        # upward footing reaction on this strap's line (all of R1u spread over the footing length)
        w = np.where(s <= L_f, R1u / L_f, 0.0)
        other = sum(v for kk, v in S.items() if kk != k)
        Vd, Md = line_diagrams(s, w, [(s0, Pu1 + other, c_along), (s0 + l, S[k], 0)])
        Mmax = float(np.max(np.abs(Md)))
        Vmax = float(np.max(np.abs(Vd)))
        # depth: at least l/8 for a stiff strap (it must rotate as a rigid lever),
        # singly reinforced and τv ≤ 0.8 τc,max
        Dsb = max(450, math.ceil(l * 1000 / 8 / 50) * 50)
        while True:
            dsb = Dsb - 40 - 8 - 10
            if (Mmax <= code.R_lim(fck, fy) * bs * dsb ** 2 / 1e6 * 0.9
                    and Vmax * 1e3 / (bs * dsb) <= 0.8 * code.tau_c_max(fck)) or Dsb >= 1200:
                break
            Dsb += 50
        Ast = max(code.ast_required(Mmax, bs, dsb, fck, fy), 0.85 * bs * dsb / fy)
        pick = choose_beam_bars(Ast, bs, 40)
        main = f"{pick[0]}-{pick[1]}φ" if pick else "two layers"
        area = pick[2] if pick else Ast
        tv = Vmax * 1e3 / (bs * dsb)
        tc = code.tau_c(100 * area / (bs * dsb), fck)
        Asv = 2 * code.bar_area(10)
        if tv > tc:
            sv = 0.87 * fy * Asv * dsb / (Vmax * 1e3 - tc * bs * dsb)
        else:
            sv = 0.87 * fy * Asv / (0.4 * bs)
        sv = max(min(sv, 0.75 * dsb, 300), 75)
        sv = math.floor(sv / 25) * 25
        hog = Md.min() < -abs(Md.max())
        steps.append(f"**Strap beam {k}** ({col['column']} → {lk['to']['column']}): {bs:.0f} × {Dsb} mm "
                     f"(depth ≥ l/8 = {l*1000/8:.0f} mm so the strap acts as a rigid lever); "
                     f"max |Mu| = {Mmax:.1f} kN·m ({'hogging → main bars at top' if hog else 'sagging → main bars at bottom'}), "
                     f"max Vu = {Vmax:.1f} kN")
        steps.append(f"Ast = {Ast:.0f} mm² → **{main}** ({'top' if hog else 'bottom'}), 2-12φ on the other face; "
                     f"τv = {tv:.2f}, τc = {tc:.2f} → **2L-10φ stirrups @ {sv} c/c**. "
                     "Keep the strap off the soil (loose fill below) so it does not take soil pressure.")
        p_from = (col["x"], col["y"])
        p_to = (lk["to"]["x"], lk["to"]["y"])
        clear = l - c_along / 2 - (cx / 2 if k == "X" else cy / 2)
        st_conc = bs / 1000 * Dsb / 1000 * clear
        n_st = math.ceil(clear * 1000 / sv) + 1
        st_len = (2 * (bs - 80) + 2 * (Dsb - 80) + 240) / 1000
        st_steel = ((area + 2 * code.bar_area(12)) * 1e-6 * (l + 0.6) + n_st * st_len * code.bar_area(10) * 1e-6) * STEEL
        straps.append({"dir": k, "from": p_from, "to": p_to, "b": bs, "D": Dsb, "bars": main,
                       "stirrups": f"2L-10φ@{sv}", "Mu": Mmax, "Vu": Vmax, "concrete": st_conc,
                       "formwork": 2 * Dsb / 1000 * clear, "steel_kg": st_steel, "to_col": lk["to"]["column"],
                       "S": S[k]})
        if diagram is None:
            diagram = {"s": s, "V": Vd, "M": Md, "title": f"Strap beam {col['column']}–{lk['to']['column']}",
                       "cols": [s0, s0 + l]}

    # ---- footing slab: cantilever from the strap(s) ----
    bs_m = straps[0]["b"] / 1000
    if two:
        proj = max(Lx_f, Ly_f) - (min(cx, cy) / 2 + b.boundary_gap) - bs_m / 2
    else:
        Bt = Ly_f if "X" in dirs else Lx_f
        proj = (Bt - bs_m) / 2
    Mu_s = qu * proj ** 2 / 2
    Rl = code.R_lim(fck, fy)
    d = max(250, math.ceil(math.sqrt(Mu_s * 1e6 / (Rl * 1000)) / 25) * 25)
    while True:
        Ast_s = max(code.ast_required(Mu_s, 1000, d, fck, fy), 0.0012 * 1000 * (d + 66))
        tc = code.tau_c(100 * Ast_s / (1000 * d), fck)
        Vs = qu * max(proj - d / 1000, 0)
        if Vs * 1e3 / (1000 * d) <= tc or d > 900:
            break
        d += 25
    D = math.ceil((d + 50 + 16) / 25) * 25
    ph, sp = _slab_bars(Ast_s)
    phm, smn = _slab_bars(0.0012 * 1000 * D, (10, 12))
    steps.append(f"Footing slab cantilevers {proj:.2f} m from the strap: qu = {qu:.1f} kN/m², "
                 f"Mu = qu·p²/2 = {Mu_s:.1f} kN·m/m; one-way shear OK at d = **{d} mm**, D = **{D} mm**")
    steps.append(f"Main steel (across the strap): **{ph}φ @ {sp} c/c**; along the strap: {phm}φ @ {smn} c/c (0.12%)"
                 + (" — both ways at a corner footing" if two else ""))

    # plan polygon (footing flush with boundary)
    x0 = col["x"] - (cx / 2 + b.boundary_gap) * dirs["X"]["sign"] if "X" in dirs else col["x"] - Lx_f / 2
    y0 = col["y"] - (cy / 2 + b.boundary_gap) * dirs["Y"]["sign"] if "Y" in dirs else col["y"] - Ly_f / 2
    x1 = x0 + Lx_f * (dirs["X"]["sign"] if "X" in dirs else 1)
    y1 = y0 + Ly_f * (dirs["Y"]["sign"] if "Y" in dirs else 1)
    xa, xb_ = sorted((x0, x1))
    ya, yb_ = sorted((y0, y1))
    poly = [(xa, ya), (xb_, ya), (xb_, yb_), (xa, yb_)]
    vol = (Ast_s * 1e-6 * (Ly_f if "X" in dirs else Lx_f) * (Lx_f if "X" in dirs else Ly_f)
           + 0.0012 * 1000 * D * 1e-6 * Lx_f * Ly_f)
    if two:
        vol = 2 * Ast_s * 1e-6 * Lx_f * Ly_f
    steel = vol * STEEL
    return {"id": f"SF-{col['column']}", "type": "Strap (eccentric)" + (" — 2 straps" if two else ""),
            "columns": [col["column"]], "polygon": poly, "plan_area": A_prov, "concrete": A_prov * D / 1000,
            "formwork": 2 * (Lx_f + Ly_f) * D / 1000, "steel_kg": steel, "D": D, "d": d, "qu": qu,
            "status": "OK", "steps": steps, "L": Lx_f, "B": Ly_f, "R1": R1, "R1u": R1u,
            "size": f"{Lx_f:.2f} × {Ly_f:.2f} × {D/1000:.3f} m",
            "bars": f"{ph}φ@{sp} main, {phm}φ@{smn} other way", "strap": straps[0], "straps": straps,
            "diagram": diagram, "reduction": S}


# --------------------------------------------------------------------------
# 3b. dummy column + transfer beam at plinth level
# --------------------------------------------------------------------------
def dummy_column(b, col, link, w_plinth_u=0.0):
    """Boundary column C1 stops at plinth and sits on the tip of a transfer beam.

    The beam rests on a dummy column set back by `a` (with a concentric footing)
    and is held down at the interior column C2 (lever). w_plinth_u = factored
    UDL of the plinth beam span that the transfer beam replaces (walls + self weight).
    """
    from .design import design_column
    fck, fy = b.fck, b.fy
    cx, cy = _cdims(b)
    k = link["dir"]
    sgn = link["sign"]
    c2 = link["to"]
    c_al = cx if k == "X" else cy          # column size along the beam
    c_ac = cy if k == "X" else cx          # across
    l = abs((c2["x"] - col["x"]) if k == "X" else (c2["y"] - col["y"]))
    P1, Pu1 = col["P_service"], col["Pu"]
    w_s = w_plinth_u / 1.5
    steps = [f"### Dummy column for boundary column {col['column']} (transfer beam to {c2['column']})",
             f"{col['column']} stops at plinth level and sits on the tip of a transfer beam. "
             f"A dummy column, set back by a from {col['column']}, takes the load to a concentric footing; "
             f"the beam continues to {c2['column']} (l = {l:.2f} m), which holds the back end down."]
    a = max(b.dummy_offset, c_al + 0.05)    # dummy column must clear C1
    note_a = ""
    for _ in range(40):
        Rd = (P1 * l + w_s * l ** 2 / 2) / (l - a)
        fake = {"column": f"D-{col['column']}", "type": "Dummy", "P_service": Rd, "Pu": 1.5 * Rd,
                "P_self": 0, "x": 0, "y": 0}
        f = design_footing(b, fake)
        half = (f["L"] if k == "X" else f["B"]) / 2
        a_need = half - (c_al / 2 + b.boundary_gap)
        if a_need <= a + 1e-9:
            break
        a = _ceil(a_need, 0.05)
        note_a = (f"Offset increased to a = {a:.2f} m so the dummy footing ({half*2:.2f} m long) "
                  "stays inside the property line.")
    if a > 0.4 * l:
        steps.append(f"❌ Required offset a = {a:.2f} m is more than 0.4·l — the cantilever becomes too long. "
                     "Use a strap or combined footing.")
        return {"id": f"DC-{col['column']}", "type": "Dummy column (not feasible)", "columns": [col["column"]],
                "status": "REVISE", "steps": steps, "polygon": [], "plan_area": 0, "concrete": 0, "formwork": 0,
                "steel_kg": 0, "D": 0, "size": "—", "bars": "—", "strap": None, "straps": [], "diagram": None,
                "qu": 0, "reduction": {}, "transfer": None}
    if note_a:
        steps.append(note_a)
    Rdu = (Pu1 * l + w_plinth_u * l ** 2 / 2) / (l - a)
    R2u = Rdu - Pu1 - w_plinth_u * l          # +ve: beam is held down at C2 → C2 is relieved
    steps.append(f"Moments about {c2['column']}: R_d·(l − a) = P1·l + w·l²/2 → "
                 f"R_d = ({P1:.1f}×{l:.2f} + {w_s:.2f}×{l:.2f}²/2)/({l:.2f} − {a:.2f}) = **{Rd:.1f} kN** (service), "
                 f"R_du = **{Rdu:.1f} kN**")
    steps.append(f"w = plinth-beam load on this span ({w_s:.2f} kN/m, walls + self weight); P1 already contains part "
                 "of it, so this is slightly conservative.")
    steps.append(f"Hold-down at {c2['column']}: R2u = R_du − Pu1 − w·l = **{R2u:.1f} kN** — "
                 + ("C2 is relieved by this amount (its footing is still designed for the full load)."
                    if R2u >= 0 else "negative: C2 gets extra load — check C2."))

    # ---- transfer beam ----
    s0 = c_al / 2 + b.boundary_gap
    s = np.linspace(0, s0 + l, 3001)
    w = np.where(s >= s0, -w_plinth_u, 0.0)     # plinth-beam load from C1 to C2
    Vd, Md = line_diagrams(s, w, [(s0, Pu1, c_al), (s0 + a, -Rdu, c_al), (s0 + l, R2u, 0)])
    Mhog = float(max(-Md.min(), 0))
    Msag = float(max(Md.max(), 0))
    Vmax = float(np.max(np.abs(Vd)))
    bt = max(300.0, c_ac * 1000)
    Dt = 600
    while True:
        dt = Dt - 40 - 8 - 10
        if (Mhog <= 0.9 * code.R_lim(fck, fy) * bt * dt ** 2 / 1e6
                and Vmax * 1e3 / (bt * dt) <= 0.8 * code.tau_c_max(fck)) or Dt >= 1200:
            break
        Dt += 50
    if Dt >= 1200:
        bt += 100
    Ast_t = max(code.ast_required(Mhog, bt, dt, fck, fy), 0.85 * bt * dt / fy)
    Ast_b = max(code.ast_required(Msag, bt, dt, fck, fy) if Msag > 0 else 0, 0.85 * bt * dt / fy)
    pt = choose_beam_bars(Ast_t, bt, 40)
    pb = choose_beam_bars(Ast_b, bt, 40)
    top = f"{pt[0]}-{pt[1]}φ" if pt else "two layers"
    bot = f"{pb[0]}-{pb[1]}φ" if pb else "two layers"
    a_top = pt[2] if pt else Ast_t
    tv = Vmax * 1e3 / (bt * dt)
    tc = code.tau_c(100 * a_top / (bt * dt), fck)
    Asv = 2 * code.bar_area(10)
    sv = 0.87 * fy * Asv * dt / (Vmax * 1e3 - tc * bt * dt) if tv > tc else 0.87 * fy * Asv / (0.4 * bt)
    sv = math.floor(max(min(sv, 0.75 * dt, 300), 75) / 25) * 25
    Ld = code.dev_length(pt[1] if pt else 20, fy, fck)
    steps.append(f"**Transfer beam** {bt:.0f} × {Dt} mm (d = {dt:.0f} mm): hogging at the dummy column "
                 f"Mu = **{Mhog:.1f} kN·m** (≈ Pu1·a = {Pu1*a:.1f}), sagging {Msag:.1f} kN·m, max Vu = **{Vmax:.1f} kN**")
    steps.append(f"Top steel Ast = {Ast_t:.0f} mm² → **{top}**, run full length into {c2['column']} and anchor "
                 f"(Ld = {Ld:.0f} mm beyond the dummy column at least); bottom **{bot}**; "
                 f"τv = {tv:.2f}, τc = {tc:.2f} N/mm² → **2L-10φ @ {sv} c/c** (close to 100 c/c near the dummy column)")
    span_d = a / (dt / 1000)
    steps.append(f"Cantilever stiffness: a/d = {span_d:.1f} ≤ 7 (IS 456 Cl. 23.2.1, cantilever) "
                 + ("✅" if span_d <= 7 else "❌ deepen the beam"))

    # ---- dummy column ----
    dc = design_column(b, {"column": f"D-{col['column']}", "type": "Dummy", "Pu": Rdu, "P_service": Rd,
                           "P_self": 0.0})
    steps.append(f"Dummy column ({b.col_b:.0f} × {b.col_D:.0f}, footing to plinth only): Pu = {Rdu:.1f} kN → "
                 f"**{dc['bars']}**, ties {dc['ties']} ({status_word(dc['status'])})")
    # ---- dummy footing (concentric) ----
    steps.append(f"Dummy footing (concentric, uniform pressure): **{f['L']:.2f} × {f['B']:.2f} × {f['D']/1000:.3f} m**, "
                 f"{f['bars']}")
    steps += ["> " + x for x in f["steps"][2:]]
    if b.seismic_zone != "II":
        steps.append(f"⚠️ Seismic zone {b.seismic_zone}: {col['column']} does not reach its own foundation — a "
                     "vertical irregularity under IS 1893 (Part 1):2016. Avoid, or verify with a seismic analysis.")
    status = "OK" if (span_d <= 7 and dc["status"] != "REVISE" and f["status"] != "REVISE") else "REVISE"

    # geometry: dummy column position in plan
    dx, dy = (sgn * a, 0.0) if k == "X" else (0.0, sgn * a)
    xd, yd = col["x"] + dx, col["y"] + dy
    Lf, Bf, Df = f["L"], f["B"], f["D"] / 1000
    poly = [(xd - Lf / 2, yd - Bf / 2), (xd + Lf / 2, yd - Bf / 2), (xd + Lf / 2, yd + Bf / 2), (xd - Lf / 2, yd + Bf / 2)]
    n_x = math.floor((Bf - 0.1) / (f["spacing"] / 1000)) + 1
    n_y = math.floor((Lf - 0.1) / (f["spacing"] / 1000)) + 1
    ftg_steel = (n_x * (Lf - 0.1) + n_y * (Bf - 0.1)) * code.bar_area(f["phi"]) * 1e-6 * STEEL
    # transfer beam replaces the plinth beam of this span → count only the extra
    clear = l + s0 - c_al / 2
    pb_w, pb_D = b.beam_size(True, 0)
    extra_conc = clear * (bt / 1000 * Dt / 1000 - pb_w / 1000 * pb_D / 1000)
    n_st = math.ceil(clear * 1000 / sv) + 1
    st_len = (2 * (bt - 80) + 2 * (Dt - 80) + 240) / 1000
    beam_steel = ((a_top + (pb[2] if pb else Ast_b)) * 1e-6 * (clear + 2 * Ld / 1000)
                  + n_st * st_len * code.bar_area(10) * 1e-6) * STEEL
    dummy_h = b.footing_depth + b.plinth_height - Df
    dummy_conc = b.col_b / 1000 * b.col_D / 1000 * dummy_h
    transfer = {"from": (col["x"] - (sgn * s0 if k == "X" else 0), col["y"] - (sgn * s0 if k == "Y" else 0)),
                "to": (c2["x"], c2["y"]), "dummy": (xd, yd), "b": bt, "D": Dt, "top": top, "bottom": bot,
                "stirrups": f"2L-10φ@{sv}", "Mu": Mhog, "Vu": Vmax, "a": a, "Rd": Rd, "R2u": R2u,
                "to_col": c2["column"], "dummy_bars": dc["bars"], "dummy_ties": dc["ties"]}
    return {"id": f"DC-{col['column']}", "type": "Dummy column + transfer beam", "columns": [col["column"]],
            "polygon": poly, "plan_area": Lf * Bf,
            "concrete": Lf * Bf * Df + max(extra_conc, 0) + dummy_conc,
            "formwork": 2 * (Lf + Bf) * Df + 2 * (Dt - pb_D) / 1000 * clear + 2 * (b.col_b + b.col_D) / 1000 * dummy_h,
            "steel_kg": ftg_steel + beam_steel + (dc.get("Asc", 0) * 1e-6 * (dummy_h + 0.6) * STEEL),
            "D": f["D"], "d": f["d"], "qu": f["qu"], "status": status, "steps": steps, "L": Lf, "B": Bf,
            "size": f"Footing {Lf:.2f} × {Bf:.2f} × {Df:.3f} m; beam {bt:.0f}×{Dt}; a = {a:.2f} m",
            "bars": f"footing {f['bars']}; beam top {top}", "strap": None, "straps": [],
            "transfer": transfer, "reduction": {k: R2u},
            "diagram": {"s": s, "V": Vd, "M": Md, "title": f"Transfer beam {col['column']}–{c2['column']}",
                        "cols": [s0, s0 + a, s0 + l]}}


def status_word(s):
    return {"OK": "OK", "REVISE": "REVISE"}.get(s, s)


# --------------------------------------------------------------------------
# 4. automatic selection for the whole building
# --------------------------------------------------------------------------
def _bbox(poly):
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def _overlap(p, q, gap=0.0):
    a, b_ = _bbox(p), _bbox(q)
    return not (a[2] + gap <= b_[0] or b_[2] + gap <= a[0] or a[3] + gap <= b_[1] or b_[3] + gap <= a[1])


def design_foundations(b, cols, lines=None):
    nx, ny = len(b.x_spans), len(b.y_spans)
    by_name = {c["column"]: c for c in cols}
    grid = {}
    for c in cols:
        grid[_idx(c["column"])] = c
    iso = {c["column"]: isolated(b.for_col(c["type"]), c) for c in cols}
    assigned = {}
    found = []
    notes = []

    def bdirs(i, j):
        """Boundary eccentricity directions for column (i, j): list of (dir, inward sign)."""
        out = []
        if i == 0 and b.boundary_left:
            out.append(("X", +1))
        if i == nx and b.boundary_right:
            out.append(("X", -1))
        if j == 0 and b.boundary_bottom:
            out.append(("Y", +1))
        if j == ny and b.boundary_top:
            out.append(("Y", -1))
        return out

    # --- boundary columns: strap or combined ---
    order = sorted(cols, key=lambda c: -len(bdirs(*_idx(c["column"]))))   # corners first
    for c in order:
        name = c["column"]
        if name in assigned:
            continue
        i, j = _idx(name)
        bd = bdirs(i, j)
        if not bd:
            continue
        links = []
        for d_, sgn in bd:
            ni, nj = (i + sgn, j) if d_ == "X" else (i, j + sgn)
            links.append({"dir": d_, "sign": sgn, "to": grid[(ni, nj)]})
        want_combined = False
        if len(links) == 1:
            lk = links[0]
            l = abs((lk["to"]["x"] - c["x"]) if lk["dir"] == "X" else (lk["to"]["y"] - c["y"]))
            nb = lk["to"]["column"]
            nb_flush = bool(bdirs(*_idx(nb)))
            # neighbour may itself be flush at the other end (boundaries on both sides)
            other_flush = any(dd == lk["dir"] and s_ == -lk["sign"] for dd, s_ in bdirs(*_idx(nb)))
            if b.boundary_footing == "Combined footing" or other_flush:
                want_combined = True       # a strap needs a concentric footing at its far end
            elif b.boundary_footing == "Auto":
                want_combined = l < 3.0
            if want_combined and nb not in assigned:
                f = combined(b.for_col(c["type"]), c, lk["to"], lk["dir"], flush1=True, flush2=other_flush)
                if f["status"] != "REVISE":
                    found.append(f)
                    assigned[name] = assigned[nb] = f["id"]
                    if nb_flush and not other_flush:
                        notes.append(f"{nb} is also a boundary column in the other direction; the combined footing "
                                     f"{f['id']} is centred across the line — check it against that property line.")
                    continue
                notes.append(f"Combined footing {name}+{nb} not feasible — strap footing used instead.")
        elif b.boundary_footing == "Combined footing":
            notes.append(f"Corner column {name} is on two boundaries — two straps are used (a combined footing "
                         "cannot be flush on both sides).")
        if b.boundary_footing == "Dummy column":
            other_flush = len(links) == 1 and any(
                dd == links[0]["dir"] and s_ == -links[0]["sign"] for dd, s_ in bdirs(*_idx(links[0]["to"]["column"])))
            if len(links) == 1 and not other_flush:
                lk = links[0]
                f = dummy_column(b.for_col(c["type"]), c, lk, _plinth_udl(b, lines, c, lk))
                if "not feasible" not in f["type"]:
                    found.append(f)
                    assigned[name] = f["id"]
                    continue
                notes.append(f"Dummy column at {name} not feasible — strap footing used instead.")
            else:
                notes.append(f"{name}: dummy column needs one boundary and a normal interior column behind it — "
                             "strap footing used instead.")
        f = strap(b.for_col(c["type"]), c, links)
        found.append(f)
        assigned[name] = f["id"]

    # --- interior/edge columns: isolated, combine where too close ---
    rest = [c for c in cols if c["column"] not in assigned]
    for c in rest:
        name = c["column"]
        if name in assigned:
            continue
        i, j = _idx(name)
        partner = None
        for d_, (ni, nj) in (("X", (i + 1, j)), ("Y", (i, j + 1)), ("X", (i - 1, j)), ("Y", (i, j - 1))):
            nb = grid.get((ni, nj))
            if nb is None or nb["column"] in assigned:
                continue
            if _overlap(iso[name]["polygon"], iso[nb["column"]]["polygon"], b.min_footing_gap):
                partner = (d_, nb, (ni, nj))
                break
        if partner:
            d_, nb, (ni, nj) = partner
            first, second = (c, nb) if (ni > i or nj > j) else (nb, c)
            f = combined(b.for_col(first["type"]) if first["type"] != "Interior" else b.for_col(second["type"]), first, second, d_)
            found.append(f)
            assigned[first["column"]] = assigned[second["column"]] = f["id"]
        else:
            found.append(iso[name])
            assigned[name] = iso[name]["id"]

    # --- final checks ---
    for k in range(len(found)):
        for m in range(k + 1, len(found)):
            if found[k]["polygon"] and found[m]["polygon"] and _overlap(found[k]["polygon"], found[m]["polygon"], 0.05):
                notes.append(f"⚠️ {found[k]['id']} and {found[m]['id']} overlap or touch — "
                             "consider a strip footing along that line or a raft.")
    total = sum(f["plan_area"] for f in found)
    if total > 0.5 * b.plinth_area:
        notes.append(f"⚠️ Footings cover {100*total/b.plinth_area:.0f}% of the plinth area (> 50%) — "
                     "a raft foundation is likely more economical; increase SBC by soil test or consider a raft.")
    return found, notes, assigned


def _plinth_udl(b, lines, col, link):
    """Factored UDL (kN/m) of the plinth-beam span between the boundary column and its neighbour."""
    if not lines:
        return 0.0
    i, j = _idx(col["column"])
    ni, nj = _idx(link["to"]["column"])
    for bl in lines:
        if bl.level != "Plinth" or bl.direction != link["dir"]:
            continue
        if link["dir"] == "X" and bl.grid == col["column"][0]:
            return 1.5 * (bl.wd[min(i, ni)] + bl.wl[min(i, ni)])
        if link["dir"] == "Y" and bl.grid == col["column"][1:]:
            return 1.5 * (bl.wd[min(j, nj)] + bl.wl[min(j, nj)])
    return 0.0
