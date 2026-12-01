"""Seismic analysis to IS 1893 (Part 1):2016 — equivalent static method — on the 3D frame.

Steps
  1. Seismic weight W: DL + 25% IL (IL ≤ 3 kN/m²; 50% above), no IL on the roof (Cl. 7.3.1, Table 10).
  2. Period: Ta = 0.09·h/√d with masonry infill, or 0.075·h^0.75 bare RC frame (Cl. 7.6.2).
  3. Ah = (Z/2)·(Sa/g)/(R/I), not less than the minimum of Table 7 (Cl. 7.2.1, 7.2.2).
  4. VB = Ah·W; Qi = VB·Wi·hi² / Σ Wj·hj² (Cl. 7.6.3).
  5. Accidental eccentricity ±0.05·b at every diaphragm (Cl. 7.8.2) → 4 lateral cases.
  6. Load combinations (Cl. 6.3.4.1): 1.5(DL+IL); 1.2(DL+IL±EL); 1.5(DL±EL); 0.9DL±1.5EL.
  7. Storey drift ≤ 0.004·h under the design lateral force with load factor 1.0 (Cl. 7.11.1).
  8. Torsional irregularity per Amd 2: Δmax/Δave with Δave = (Δmax+Δmin)/2 of total floor displacement;
     1.2–1.4 → revise + dynamic analysis, > 1.4 → configuration must be revised. Soft storey (Table 6).
  9. Wind (IS 875-3:2015) as separate load cases WLX, WLY with their own combinations.
  9. Check of the members designed by ResiBuild under all combinations (demand/capacity ratios).

Delivery 2 (next) designs members for these combinations and adds IS 13920 detailing.
"""
from __future__ import annotations

import math

import numpy as np

from . import is456 as code
from .design import _bar_layout, _uniaxial_capacity
from .frame3d import build_model, member_forces, reduction, solve_cases
from .model import Building

Z = {"II": 0.10, "III": 0.16, "IV": 0.24, "V": 0.36}
AH_MIN = {"II": 0.007, "III": 0.011, "IV": 0.016, "V": 0.024}


def sa_g(T: float, soil: str) -> float:
    """Design acceleration coefficient, IS 1893:2016 Cl. 6.4.2(a) — equivalent static method.

    The (1 + 15T) rise below 0.1 s belongs to the response spectrum method (6.4.2 b) only;
    for the equivalent static method Sa/g = 2.5 from T = 0 up to the corner period.
    """
    s = soil.split(" ")[0]
    plateau_end, k, tail = {"I": (0.40, 1.00, 0.25), "II": (0.55, 1.36, 0.34), "III": (0.67, 1.67, 0.42)}[s]
    if T <= plateau_end:
        return 2.5
    if T <= 4.0:
        return k / T
    return tail


def r_factor(b: Building):
    ft = b.frame_type
    if ft == "Auto":
        ft = "OMRF" if b.seismic_zone == "II" else "SMRF"
    if ft == "OMRF" and b.seismic_zone != "II":
        # IS 1893:2016 Table 9 Note 1: RC structures in zones III–V shall be ductile — OMRF not allowed
        ft = "SMRF"
    return (3.0 if ft == "OMRF" else 5.0), ft


# ------------------------------------------------------------------ wind (IS 875 Part 3 : 2015)
K2 = {1: [(10, 1.05), (15, 1.09), (20, 1.12), (30, 1.15)],
      2: [(10, 1.00), (15, 1.05), (20, 1.07), (30, 1.12)],
      3: [(10, 0.91), (15, 0.97), (20, 1.01), (30, 1.06)],
      4: [(10, 0.80), (15, 0.80), (20, 0.80), (30, 0.97)]}


def k2_factor(z: float, cat: int) -> float:
    """Terrain and height multiplier, Table 2 (constant below 10 m, linear in between)."""
    pts = K2[int(cat)]
    return float(np.interp(max(z, 10.0), [p[0] for p in pts], [p[1] for p in pts]))


def cp_net(h: float, w: float, l: float, wind_on_long_face: bool) -> float:
    """Windward minus leeward external pressure coefficient, Table 5 (walls of rectangular clad buildings)."""
    r = h / w
    plan = l / w
    if r <= 0.5:
        rows = ((0.9, 0.9), (0.95, 0.8))
    elif r <= 1.5:
        rows = ((0.95, 0.95), (1.0, 0.8))
    else:
        rows = ((1.05, 1.05), (1.1, 0.9))
    short, long_ = rows[0] if plan <= 1.5 else rows[1]
    return long_ if wind_on_long_face else short


def ka_factor(area: float) -> float:
    """Area averaging factor, Table 4."""
    return float(np.interp(area, [10, 25, 100], [1.0, 0.9, 0.8]))


def wind_forces(b: Building, zs: list, z_gl: float) -> dict:
    """Storey wind forces (kN) for wind along X and along Y, IS 875 (Part 3):2015 Cl. 6–7."""
    nlev = len(zs)
    h_bld = zs[-1] - z_gl + b.parapet_h
    out = {"steps": []}
    Kd = 0.9                                   # buildings (7.2.1)
    bay = min(b.x_spans + b.y_spans)
    for d, face, depth in (("X", b.Ly, b.Lx), ("Y", b.Lx, b.Ly)):
        w, l = min(b.Lx, b.Ly), max(b.Lx, b.Ly)
        on_long = face >= depth
        cp = cp_net(h_bld, w, l, on_long)
        F = np.zeros(nlev)
        rows = []
        for k in range(1, nlev):
            z = zs[k] - z_gl
            lo = (zs[k - 1] + zs[k]) / 2 - z_gl if k > 1 else 0.0
            hi = (zs[k] + zs[k + 1]) / 2 - z_gl if k + 1 < nlev else z + b.parapet_h
            trib = max(hi - max(lo, 0.0), 0.0)
            Ka = ka_factor(bay * (zs[k] - zs[k - 1]))
            Vz = b.wind_speed * 1.0 * k2_factor(hi, b.terrain_cat) * b.wind_k3 * b.wind_k4
            pz = 0.6 * Vz ** 2 / 1000
            pd = max(Kd * Ka * pz, 0.7 * pz)
            F[k] = pd * cp * face * trib
            rows.append(f"{k}: z ≤ {hi:.1f} m, Vz = {Vz:.1f} m/s, pd = {pd:.2f} kN/m², F = {F[k]:.1f} kN")
        out[d] = F
        out["steps"].append(f"Wind along {d} (face {face:.1f} m, Cp,net = {cp:.2f} from Table 5): "
                            + "; ".join(rows) + f" → **base shear {F.sum():.1f} kN**")
    out["steps"].insert(0, f"Wind (IS 875-3:2015): Vb = {b.wind_speed:.0f} m/s, k1 = 1.0 (50 yr), terrain category "
                           f"{b.terrain_cat} (k2 Table 2), k3 = {b.wind_k3}, k4 = {b.wind_k4}, Kd = 0.9, Ka (Table 4); "
                           "pz = 0.6 Vz², pd = Kd·Ka·pz ≥ 0.7 pz; building height incl. parapet "
                           f"{h_bld:.1f} m")
    return out


def combinations(wind: bool = False):
    combos = [("1.5(DL+LL)", {"DL": 1.5, "LL": 1.5})]
    if wind:   # IS 875 (Part 5) / IS 456 Table 18 — wind and earthquake are not taken together
        for d in ("X", "Y"):
            for s, sg in (("+", 1), ("−", -1)):
                q = f"WL{d}"
                combos.append((f"1.2(DL+LL{s}WL{d})", {"DL": 1.2, "LL": 1.2, q: 1.2 * sg}))
                combos.append((f"1.5(DL{s}WL{d})", {"DL": 1.5, q: 1.5 * sg}))
                combos.append((f"0.9DL{s}1.5WL{d}", {"DL": 0.9, q: 1.5 * sg}))
    for d in ("X", "Y"):
        for ecc in ("+e", "−e"):
            q = f"EQ{d}{ecc}"
            for s, sg in (("+", 1), ("−", -1)):
                combos.append((f"1.2(DL+LL{s}EQ{d}{ecc})", {"DL": 1.2, "LL": 1.2, q: 1.2 * sg}))
                combos.append((f"1.5(DL{s}EQ{d}{ecc})", {"DL": 1.5, q: 1.5 * sg}))
                combos.append((f"0.9DL{s}1.5EQ{d}{ecc}", {"DL": 0.9, q: 1.5 * sg}))
    return combos


def analyse(b: Building, res: dict, check_members: bool = True, extra: dict | None = None) -> dict:
    """extra (optional, for a light steel storey on the roof):
         {"roof_points": {column: (P_dead, P_live)}, "storey_h": h} — the light storey's weight is applied at
         the roof columns; its seismic force (from its own height) is applied at the roof diaphragm together
         with the overturning couple Q·h as vertical forces on the roof columns."""
    lines = res["lines"]
    model = build_model(b, lines)
    zs, names = model.zs, model.level_names
    nlev = len(zs)
    steps = []

    # ---------------- seismic weights (lumped at nodes) ----------------
    ll_frac = 0.25 if b.ll_floor <= 3.0 else 0.5
    node_w = np.zeros(len(model.nodes))
    node_g = np.zeros(len(model.nodes))        # gravity nodal load from column self weight
    for e in model.elems:
        if e.kind == "C":
            wcol = e.b / 1000 * e.D / 1000 * e.L * b.unit_wt_concrete
            node_w[e.n1] += wcol / 2
            node_w[e.n2] += wcol / 2
            node_g[e.n2] += wcol            # column weight applied at its top node (gravity case)
        else:
            lev = e.tag["level"]
            frac = 0.0 if lev == "Roof" else ll_frac
            wspan = (e.udl["DL"] + frac * e.udl["LL"]) * e.L
            node_w[e.n1] += wspan / 2
            node_w[e.n2] += wspan / 2
    top = nlev - 1
    roof_nodes = {f"{chr(65 + j)}{i + 1}": nd for (i, j, k), nd in model.nid.items() if k == top}
    node_ll = np.zeros(len(model.nodes))
    Wv, hs = 0.0, 0.0
    if extra:
        for cn, (pd_, pl_) in extra.get("roof_points", {}).items():
            node_g[roof_nodes[cn]] += pd_
            node_ll[roof_nodes[cn]] += pl_
            Wv += pd_
        hs = extra.get("storey_h", 3.0)
    level_of = {nd: k for (i, j, k), nd in model.nid.items()}
    W = np.zeros(nlev)
    for nd, k in level_of.items():
        W[k] += node_w[nd]
    for k in model.diaphragm + [1]:
        nds = [nd for nd, kk in level_of.items() if kk == k]
        wsum = node_w[nds].sum()
        model.cm[k] = (float((node_w[nds] * model.nodes[nds, 0]).sum() / wsum),
                       float((node_w[nds] * model.nodes[nds, 1]).sum() / wsum))
    W[0] = 0.0                                     # base: no inertia
    Wtot = W.sum() + Wv
    steps.append(f"Seismic weight: DL + {ll_frac*100:.0f}% IL on floors, no IL on roof (IS 1893 Cl. 7.3.1) → "
                 + ", ".join(f"{names[k]} {W[k]:.0f} kN" for k in range(1, nlev))
                 + (f", light storey {Wv:.0f} kN" if Wv else "") + f"; **W = {Wtot:.0f} kN**")

    # ---------------- base shear ----------------
    h = zs[-1]
    R, ft = r_factor(b)
    Zf = Z[b.seismic_zone]
    out_dir = {}
    for d, dim in (("X", b.Lx), ("Y", b.Ly)):
        T = 0.09 * h / math.sqrt(dim) if b.period_formula.startswith("With") else 0.075 * h ** 0.75
        sa = sa_g(T, b.seismic_soil)
        Ah = Zf / 2 * sa / (R / b.importance)
        Ah_use = max(Ah, AH_MIN[b.seismic_zone])
        VB = Ah_use * Wtot
        out_dir[d] = {"T": T, "Sa": sa, "Ah": Ah, "Ah_use": Ah_use, "VB": VB}
        steps.append(f"Direction {d}: Ta = {'0.09h/√d' if b.period_formula.startswith('With') else '0.075h^0.75'} = "
                     f"{T:.3f} s (h = {h:.2f} m, d = {dim:.2f} m) → Sa/g = {sa:.2f} (soil {b.seismic_soil}); "
                     f"Ah = (Z/2)(Sa/g)/(R/I) = ({Zf}/2)({sa:.2f})/({R:.0f}/{b.importance:.1f}) = {Ah:.4f}"
                     + (f" → minimum {AH_MIN[b.seismic_zone]:.3f} governs" if Ah_use > Ah else "")
                     + f"; **VB = {Ah_use:.4f} × {Wtot:.0f} = {VB:.1f} kN**")
    steps.append(f"Frame type **{ft}**, R = {R:.0f}, Z = {Zf} (zone {b.seismic_zone}), I = {b.importance:.1f}")

    # vertical distribution Qi = VB Wi hi² / Σ Wj hj²
    wh2 = W * np.array(zs) ** 2
    whv = Wv * (zs[-1] + hs) ** 2
    Q = {d: out_dir[d]["VB"] * wh2 / (wh2.sum() + whv) for d in out_dir}
    Qv = {d: out_dir[d]["VB"] * whv / (wh2.sum() + whv) for d in out_dir}
    steps.append("Lateral force at each level Qi = VB·Wi·hi²/ΣWj·hj² (Cl. 7.6.3): "
                 + "; ".join(f"{names[k]}: Qx {Q['X'][k]:.1f}, Qy {Q['Y'][k]:.1f} kN" for k in range(1, nlev)))

    # ---------------- load cases ----------------
    reduction(model)
    Fg = np.zeros(len(model.nodes) * 6)
    Fg[2::6] = -node_g
    Fl = np.zeros(len(model.nodes) * 6)
    Fl[2::6] = -node_ll
    cases = {"DL": ("DL", Fg, None), "LL": ("LL", Fl, None)}
    rn = list(roof_nodes.values())
    xc_t, yc_t = model.cm.get(top, (b.Lx / 2, b.Ly / 2))
    for d in ("X", "Y"):
        for sgn, tag in ((1, "+e"), (-1, "−e")):
            F = np.zeros(len(model.nodes) * 6)
            master = {}
            for k in range(1, nlev):
                if k in model.diaphragm:
                    bdim = b.Ly if d == "X" else b.Lx
                    e_acc = sgn * 0.05 * bdim
                    master[("Ux" if d == "X" else "Uy", k)] = Q[d][k]
                    # force in X at y = yc + e gives Mz = −Fx·e ; force in Y at x = xc + e gives Mz = +Fy·e
                    master[("Rz", k)] = (-Q[d][k] * e_acc) if d == "X" else (Q[d][k] * e_acc)
                else:   # plinth: no diaphragm → spread to nodes by weight
                    nds = [nd for nd, kk in level_of.items() if kk == k]
                    ws = node_w[nds].sum()
                    for nd in nds:
                        F[6 * nd + (0 if d == "X" else 1)] += Q[d][k] * node_w[nd] / ws
            if Wv > 0:
                k = top
                bdim = b.Ly if d == "X" else b.Lx
                e_acc = sgn * 0.05 * bdim
                key = ("Ux" if d == "X" else "Uy", k)
                master[key] = master.get(key, 0.0) + Qv[d]
                master[("Rz", k)] = master.get(("Rz", k), 0.0) + ((-Qv[d] * e_acc) if d == "X" else (Qv[d] * e_acc))
                Mo = Qv[d] * hs                         # overturning of the light storey → couple on roof columns
                ax = 0 if d == "X" else 1
                c0 = xc_t if d == "X" else yc_t
                arm = np.array([model.nodes[nd, ax] - c0 for nd in rn])
                if (arm ** 2).sum() > 0:
                    for nd, a_ in zip(rn, arm):
                        F[6 * nd + 2] += -Mo * a_ / (arm ** 2).sum()
            cases[f"EQ{d}{tag}"] = (None, F, master)
    wind = None
    if getattr(b, "wind_on", False):
        from .frame3d import FOOTING_D_ASSUMED
        wind = wind_forces(b, list(zs), b.footing_depth - FOOTING_D_ASSUMED)
        steps += wind["steps"]
        for d in ("X", "Y"):
            F = np.zeros(len(model.nodes) * 6)
            master = {}
            for k in range(1, nlev):
                if k in model.diaphragm:
                    master[("Ux" if d == "X" else "Uy", k)] = wind[d][k]
                else:
                    nds = [nd for nd, kk in level_of.items() if kk == k]
                    for nd in nds:
                        F[6 * nd + (0 if d == "X" else 1)] += wind[d][k] / len(nds)
            cases[f"WL{d}"] = (None, F, master)
        for d in ("X", "Y"):
            ratio = wind[d].sum() / out_dir[d]["VB"]
            steps.append(f"Wind base shear along {d} = {wind[d].sum():.1f} kN vs earthquake VB = "
                         f"{out_dir[d]['VB']:.1f} kN → " + ("**wind governs**" if ratio > 1 else "earthquake governs")
                         + " (both are checked in the load combinations)")
    U = solve_cases(model, cases)
    forces = {c: member_forces(model, U[c], cases[c][0]) for c in U}

    # equilibrium check: base reactions vs applied
    base_nodes = [nd for (i, j, k), nd in model.nid.items() if k == 0]
    eq = {}
    for c in ("DL", "EQX+e", "EQY+e"):
        Rx = Ry = Rz = 0.0
        for e, f in zip(model.elems, forces[c]):
            if e.kind == "C" and e.n1 in base_nodes:
                fg = e.T.T @ f            # global end forces on element at base
                Rx += fg[0]
                Ry += fg[1]
                Rz += fg[2]
        eq[c] = (Rx, Ry, Rz)
    applied_DL = node_g.sum() + sum(e.udl["DL"] * e.L for e in model.elems if e.kind != "C")
    applied_LL = node_ll.sum() + sum(e.udl["LL"] * e.L for e in model.elems if e.kind != "C")
    steps.append(f"Equilibrium: base vertical reaction (DL) = {eq['DL'][2]:.1f} kN vs applied {applied_DL:.1f} kN; "
                 f"base shear EQX = {-eq['EQX+e'][0]:.1f} kN vs VB = {out_dir['X']['VB']:.1f} kN")

    # ---------------- drift ----------------
    storeys = []
    for k in range(1, nlev):
        hst = zs[k] - zs[k - 1]
        row = {"storey": f"{names[k-1]} → {names[k]}", "level": names[k], "h": hst, "W": W[k],
               "Qx": Q["X"][k], "Qy": Q["Y"][k],
               "Vx": Q["X"][k:].sum() + Qv["X"], "Vy": Q["Y"][k:].sum() + Qv["Y"]}
        for d, comp in (("X", 0), ("Y", 1)):
            worst = None
            for c in (f"EQ{d}+e", f"EQ{d}−e"):
                u = U[c]
                drifts, disp = [], []
                for (i, j, kk), nd in model.nid.items():
                    if kk == k:
                        below = model.nid[(i, j, k - 1)]
                        drifts.append(abs(u[6 * nd + comp] - u[6 * below + comp]))
                        disp.append(abs(u[6 * nd + comp]))
                dmax, davg = max(drifts), sum(drifts) / len(drifts)
                # IS 1893 Amd 2, Table 5(i): total displacement, Δave = (Δmax + Δmin)/2
                tors = max(disp) / ((max(disp) + min(disp)) / 2) if max(disp) > 0 else 1.0
                if worst is None or dmax > worst[0]:
                    worst = (dmax, davg, tors)
                else:
                    worst = (worst[0], worst[1], max(worst[2], tors))
            row[f"drift_{d}"] = worst[0]
            row[f"ratio_{d}"] = worst[0] / hst
            row[f"torsion_{d}"] = worst[2]
            row[f"K_{d}"] = row[f"V{d.lower()}"] / worst[1] if worst[1] > 0 else math.inf
        storeys.append(row)
    for k, row in enumerate(storeys):
        for d in ("X", "Y"):
            above = storeys[k + 1][f"K_{d}"] if k + 1 < len(storeys) else None
            row[f"soft_{d}"] = (row[f"K_{d}"] / above) if above else None
    worst_ratio = max(max(r["ratio_X"], r["ratio_Y"]) for r in storeys)
    steps.append(f"Storey drift (load factor 1.0, cracked sections): worst drift ratio **{worst_ratio:.5f}** "
                 f"vs limit 0.004 (Cl. 7.11.1) → " + ("✅ OK" if worst_ratio <= 0.004 else "❌ exceeds — stiffen the frame"))

    # ---------------- member checks ----------------
    combos = combinations(wind is not None)
    if not check_members:
        return {"model": model, "U": U, "forces": forces, "W": W, "Wtot": Wtot, "dir": out_dir, "Q": Q,
                "storeys": storeys, "worst_drift": worst_ratio, "R": R, "frame_type": ft, "steps": steps,
                "combos": combos, "equilibrium": eq, "applied_DL": applied_DL, "level_of": level_of,
                "Qv": Qv, "Wv": Wv, "applied_LL": applied_LL, "wind": wind}
    col_des = {c["column"]: c for c in res["columns"]}
    beam_des = {}
    for bm in res["beams"]:
        for sp in bm["spans"]:
            beam_des[(bm["line"].name, sp["span"] - 1)] = sp
    col_rows, beam_rows = [], []
    cap_cache = {}
    for ei, e in enumerate(model.elems):
        if e.kind == "C":
            cd = col_des.get(e.tag["col"])
            if not cd or cd["status"] == "REVISE":
                continue
            worst = (0, None, None)
            grav = 0.0
            pos = _bar_layout(e.b, e.D, b.clear_cover_col + 8 + cd["phi"] / 2, cd["n_bars"])
            A1 = code.bar_area(cd["phi"])
            Ag = e.b * e.D
            Puz = (0.45 * b.fck * (Ag - cd["Asc"]) + 0.75 * b.fy * cd["Asc"]) / 1e3
            for ci, (cname, fac) in enumerate(combos):
                f = sum(v * forces[c][ei] for c, v in fac.items())
                P = max(f[0], -f[6])                   # compression positive (largest end)
                Mx = max(abs(f[5]), abs(f[11]))        # about local z → depth D (Mux)
                My = max(abs(f[4]), abs(f[10]))        # about local y → depth b (Muy)
                l_un = e.L * 1000
                ex = max(l_un / 500 + e.D / 30, 20)
                ey = max(l_un / 500 + e.b / 30, 20)
                Mx = max(Mx, P * ex / 1000)
                My = max(My, P * ey / 1000)
                key = (e.tag["col"], round(P, 0))
                if key not in cap_cache:
                    cap_cache[key] = (_uniaxial_capacity(P * 1e3, e.D, e.b, pos[:, 1], A1, b.fck, b.fy),
                                      _uniaxial_capacity(P * 1e3, e.b, e.D, pos[:, 0], A1, b.fck, b.fy))
                Mx1, My1 = cap_cache[key]
                an = float(np.interp(P / Puz, [0.2, 0.8], [1.0, 2.0]))
                dcr = 99.0 if (P >= Puz or Mx1 <= 0 or My1 <= 0) else (Mx / Mx1) ** an + (My / My1) ** an
                if ci == 0:
                    grav = dcr
                if dcr > worst[0]:
                    worst = (dcr, cname, (P, Mx, My, Mx1, My1))
            P, Mx, My, Mx1, My1 = worst[2]
            col_rows.append({"Column": e.tag["col"], "Storey": e.tag["storey"], "Bars": cd["bars"],
                             "Governing combo": worst[1], "Pu (kN)": P, "Mux (kN·m)": Mx, "Muy (kN·m)": My,
                             "Mux1": Mx1, "Muy1": My1, "DCR gravity only": grav, "DCR": worst[0],
                             "storey_index": e.tag["storey_index"]})
        else:
            sp = beam_des.get((e.tag["line"], e.tag["span"]))
            if sp is None:
                continue
            d = sp["d"]
            bw = e.b

            def cap(area):
                if area != area or area <= 0:
                    return 1e-6
                return 0.87 * b.fy * area * d * (1 - area * b.fy / (bw * d * b.fck)) / 1e6
            cap_top_i, cap_top_j = cap(sp["top_left"]["area"]), cap(sp["top_right"]["area"])
            cap_bot = cap(sp["bottom"]["area"])
            s_ = sp["shear"]["spacing"]
            Vcap = (sp["shear"]["tau_c"] * bw * d + (0.87 * b.fy * 2 * code.bar_area(8) * d / s_ if s_ == s_ else 0)) / 1e3
            worst = {"hog": (0, ""), "sag": (0, ""), "V": (0, "")}
            grav = 0.0
            for ci, (cname, fac) in enumerate(combos):
                f = sum(v * forces[c][ei] for c, v in fac.items())
                Mi, Mj = f[4], -f[10]                  # internal moment, sagging +
                wcomb = sum(v * e.udl.get(c, 0.0) for c, v in fac.items())
                xx = np.linspace(0, e.L, 21)
                Mx_ = Mi + f[2] * xx - wcomb * xx ** 2 / 2
                hog = max(-Mi / cap_top_i, -Mj / cap_top_j, 0)
                sag = max(Mx_.max(), 0) / cap_bot
                V = max(abs(f[2]), abs(f[8])) / Vcap
                if ci == 0:
                    grav = max(hog, sag, V)
                for key, val in (("hog", hog), ("sag", sag), ("V", V)):
                    if val > worst[key][0]:
                        worst[key] = (val, cname)
            beam_rows.append({"Beam": e.tag["line"], "Span": e.tag["span"] + 1,
                              "DCR hogging": worst["hog"][0], "DCR sagging": worst["sag"][0],
                              "DCR shear": worst["V"][0], "DCR gravity only": grav,
                              "Governing": max(worst.values(), key=lambda t: t[0])[1],
                              "DCR": max(v[0] for v in worst.values()), "level": e.tag["level"]})
    n_col_fail = sum(r["DCR"] > 1.0 for r in col_rows)
    n_beam_fail = sum(r["DCR"] > 1.0 for r in beam_rows)
    n_beam_grav = sum(r["DCR gravity only"] > 1.0 for r in beam_rows)
    n_col_grav = sum(r["DCR gravity only"] > 1.0 for r in col_rows)
    steps.append(f"Check of the current members under {len(combos)} combinations: "
                 f"{n_col_fail} column segment(s) and {n_beam_fail} beam span(s) with demand/capacity > 1.0 "
                 f"(of these, {n_col_grav} columns and {n_beam_grav} beams already fail under gravity alone in the "
                 "frame model — mainly hogging at exterior supports, which the continuous-beam design took as zero)")
    return {"model": model, "U": U, "forces": forces, "W": W, "Wtot": Wtot, "dir": out_dir, "Q": Q,
            "storeys": storeys, "worst_drift": worst_ratio, "R": R, "frame_type": ft, "steps": steps,
            "col_checks": col_rows, "beam_checks": beam_rows, "combos": combos, "equilibrium": eq,
            "applied_DL": applied_DL, "n_col_fail": n_col_fail, "n_beam_fail": n_beam_fail,
            "n_beam_grav": n_beam_grav, "n_col_grav": n_col_grav, "wind": wind}
