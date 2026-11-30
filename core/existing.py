"""Existing building without structural records — assessment for a new floor (vertical extension).

Workflow (IS 15988:2013 approach, knowledge factor as in Eurocode 8-3 / ASCE 41):
  1. Survey data: measured sizes (the Building geometry), scanned bars, in-situ concrete strength (NDT
     calibrated with cores), steel grade, corrosion loss, footing sizes from trial pits, SBC from soil test.
  2. Knowledge factor CF (limited 1.35 / normal 1.20 / full 1.00): existing strengths are divided by CF.
  3. Options:  A. as-is (no new floor) · B. new RCC storey · C. light steel storey · D. independent frame.
  4. For every option: 3D frame + IS 1893 + all load combinations → demand/capacity (DCR) of every EXISTING
     column segment, beam span, slab panel and footing, using the scanned reinforcement.
  5. Strengthening for DCR > 1: RC column jacket (designed), extra steel for beams and slabs, enlarged footings.
  6. Cost = new storey + strengthening (illustrative rates, editable) and a site test plan.

Units: kN, m, mm, N/mm².
"""
from __future__ import annotations

import math
from dataclasses import replace
from functools import lru_cache

import numpy as np

from . import is456 as code
from .design import _bar_layout, design_footing, design_slab_panel
from .framedesign import _pressure
from .pipeline import run_all
from .seismic import analyse

KNOWLEDGE = {"Limited (sizes measured, bars assumed)": 1.35,
             "Normal (scanner + NDT + cores + trial pits)": 1.20,
             "Full (drawings found / extensive tests)": 1.00}

DEFAULT_SURVEY = {
    "knowledge": "Normal (scanner + NDT + cores + trial pits)",
    "fck_insitu": 20.0, "fy": 415.0, "corrosion": 0.0,
    "cols": {"Corner": {"n": 8, "phi": 12, "tie_phi": 8, "tie_s": 175},
             "Edge": {"n": 8, "phi": 12, "tie_phi": 8, "tie_s": 175},
             "Interior": {"n": 8, "phi": 12, "tie_phi": 8, "tie_s": 175}},
    "beams": {"edge": {"top_n": 3, "top_phi": 12, "bot_n": 2, "bot_phi": 12, "st_phi": 8, "st_s": 200},
              "interior": {"top_n": 5, "top_phi": 12, "bot_n": 2, "bot_phi": 16, "st_phi": 8, "st_s": 200},
              "plinth": {"top_n": 2, "top_phi": 12, "bot_n": 2, "bot_phi": 12, "st_phi": 8, "st_s": 250}},
    "slab": {"phi": 8, "s": 150},
    "footings": {"Corner": {"B": 1.0, "L": 1.3, "D": 0.35, "phi": 10, "s": 150},
                 "Edge": {"B": 1.5, "L": 1.8, "D": 0.40, "phi": 12, "s": 180},
                 "Interior": {"B": 1.9, "L": 2.2, "D": 0.45, "phi": 12, "s": 180}},
    "new_floor_h": 3.0,
    "light_roof_dl": 0.6,       # kN/m²: sheets, purlins, trusses, steel columns (light storey)
    "light_roof_ll": 0.75,      # kN/m²: IS 875 Part 2, sloping sheet roof (no access)
    "light_partition": 1.0,     # kN/m²: AAC / dry-wall partitions on the old roof slab
    "jacket_fck": 30.0,
    "eq_factor": 1.0,           # multiplier on earthquake effects for evaluation (IS 15988 allows modified forces)
    "rates": {"rcc_storey": 0.0, "steel_storey_factor": 0.8, "independent_factor": 1.35,
              "jacket_m3": 25000.0, "steel_kg": 100.0, "anchor_each": 350.0,
              "footing_m3": 12000.0, "beam_strengthen_m": 6500.0, "slab_frp_m2": 4500.0},
}


def survey_of(b) -> dict:
    s = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_SURVEY.items()}
    for k, v in (b.survey or {}).items():
        if isinstance(v, dict) and isinstance(s.get(k), dict):
            s[k] = {**s[k], **v}
        else:
            s[k] = v
    return s


# --------------------------------------------------------------------------
# capacities with several bar groups (old + jacket)
# --------------------------------------------------------------------------
@lru_cache(maxsize=4096)
def pm_multi(depth, width, bars, fck, fy, nfib=60):
    """P–M curve for a rectangle with bars = tuple of (coord_from_centroid_along_depth, area)."""
    pos = np.array([p for p, _ in bars])
    A = np.array([a for _, a in bars])
    ys = (np.arange(nfib) + 0.5) / nfib * depth
    dy = depth / nfib
    by = depth / 2 - pos

    def forces(xu):
        if xu <= depth:
            eps, es = 0.0035 * (xu - ys) / xu, 0.0035 * (xu - by) / xu
        else:
            k = 0.002 / (xu - 3 * depth / 7)
            eps, es = k * (xu - ys), k * (xu - by)
        e = np.clip(eps, 0, None) / 0.002
        fc = np.where(e < 1, 0.447 * fck * (2 * e - e ** 2), 0.447 * fck)
        C = fc * width * dy
        fs = code.steel_stress_vec(es, fy)
        Fs = (fs - np.where(es > 0, np.interp(by, ys, fc), 0)) * A
        return C.sum() + Fs.sum(), abs((C * (depth / 2 - ys)).sum() + (Fs * (depth / 2 - by)).sum())

    pts = [forces(x) for x in depth * np.geomspace(0.01, 20, 90)]
    P = np.array([-0.87 * fy * A.sum()] + [p for p, _ in pts])
    M = np.array([0.0] + [m for _, m in pts])
    o = np.argsort(P)
    return P[o], M[o]


def cap_multi(P_kN, depth, width, bars, fck, fy):
    Pc, Mc = pm_multi(float(depth), float(width), bars, float(fck), float(fy))
    Pn = P_kN * 1e3
    if Pn >= Pc[-1] or Pn <= Pc[0]:
        return 0.0
    return float(np.interp(Pn, Pc, Mc)) / 1e6


def col_bars(bc, Dc, n, phi, cover, loss):
    pos = _bar_layout(bc, Dc, cover + phi / 2, n)
    A = code.bar_area(phi) * (1 - loss)
    bx = tuple((round(float(p[1]), 2), A) for p in pos)      # along D (major axis)
    by = tuple((round(float(p[0]), 2), A) for p in pos)      # along b
    return bx, by, A * len(pos)


def interaction(P, Mx, My, Dc, bc, bx, by, Asc, fck, fy):
    Ag = bc * Dc
    Puz = (0.45 * fck * (Ag - Asc) + 0.75 * fy * Asc) / 1e3
    if P >= Puz:
        return 99.0
    Mx1 = cap_multi(P, Dc, bc, bx, fck, fy)
    My1 = cap_multi(P, bc, Dc, by, fck, fy)
    if Mx1 <= 0 or My1 <= 0:
        return 99.0
    an = float(np.interp(P / Puz, [0.2, 0.8], [1.0, 2.0]))
    return (Mx / Mx1) ** an + (My / My1) ** an


def beam_cap(area, bw, d, fck, fy):
    if area <= 0:
        return 1e-6
    return max(0.87 * fy * area * d * (1 - area * fy / (bw * d * fck)) / 1e6, 1e-6)


# --------------------------------------------------------------------------
# build the option model
# --------------------------------------------------------------------------
def option_building(b, option, sv):
    n0 = b.n_storeys
    base = replace(b, design_basis="Gravity only (continuous beams)")
    if option == "B":    # new RCC storey on top: old roof becomes a floor
        return replace(base, n_storeys=n0 + 1)
    if option == "C":    # light steel storey: old roof slab becomes the floor of the new storey
        return replace(base, ll_roof=b.ll_floor, roof_finish=b.floor_finish + sv["light_partition"], parapet_h=0.0)
    return base            # A (as-is) and D (independent frame: existing building unchanged)


def light_points(b, res, sv):
    """Light storey roof load on each roof column by tributary area (kN, dead and live)."""
    xs, ys = b.x_grid, b.y_grid
    pts = {}
    for c in res["col_loads"]:
        i, j = int(c["column"][1:]) - 1, ord(c["column"][0]) - 65
        tx = ((xs[i] - xs[i - 1]) / 2 if i > 0 else 0) + ((xs[i + 1] - xs[i]) / 2 if i < len(xs) - 1 else 0)
        ty = ((ys[j] - ys[j - 1]) / 2 if j > 0 else 0) + ((ys[j + 1] - ys[j]) / 2 if j < len(ys) - 1 else 0)
        A = tx * ty
        pts[c["column"]] = (sv["light_roof_dl"] * A, sv["light_roof_ll"] * A)
    return pts


# --------------------------------------------------------------------------
# checks of existing members
# --------------------------------------------------------------------------
def check_option(b, option, sv):
    CF = KNOWLEDGE[sv["knowledge"]]
    fck_e, fy_e = sv["fck_insitu"] / CF, sv["fy"] / CF
    loss = sv["corrosion"] / 100
    n0 = b.n_storeys
    bo = option_building(b, option, sv)
    res = run_all(bo)
    extra = {"roof_points": light_points(bo, res, sv), "storey_h": sv["new_floor_h"]} if option == "C" else None
    s = analyse(bo, res, check_members=False, extra=extra)
    m, F = s["model"], s["forces"]
    kq = sv["eq_factor"]
    combos = [(n_, {c: (v * kq if c.startswith("EQ") else v) for c, v in fac.items()}) for n_, fac in s["combos"]]
    s = dict(s, combos=combos)
    names = m.level_names
    exist_levels = set(names[1:n0 + 2])          # plinth … old roof
    out_cols, out_beams = [], []
    for ei, e in enumerate(m.elems):
        if e.kind == "C":
            if e.tag["storey_index"] > n0:
                continue
            cs = sv["cols"][e.tag["type"]]
            bx, by, Asc = col_bars(e.b, e.D, cs["n"], cs["phi"], b.clear_cover_col + cs["tie_phi"], loss)
            worst = (0.0, "", None)
            grav = 0.0
            ex = max(e.L * 1000 / 500 + e.D / 30, 20)
            ey = max(e.L * 1000 / 500 + e.b / 30, 20)
            for name, fac in combos:
                f = sum(v * F[c][ei] for c, v in fac.items())
                P = max(f[0], -f[6])
                Mx = max(abs(f[5]), abs(f[11]), P * ex / 1000)
                My = max(abs(f[4]), abs(f[10]), P * ey / 1000)
                r = interaction(P, Mx, My, e.D, e.b, bx, by, Asc, fck_e, fy_e)
                if name == "1.5(DL+LL)":
                    grav = r
                if r > worst[0]:
                    worst = (r, name, (P, Mx, My))
            # shear with existing ties
            tie_A = 2 * code.bar_area(cs["tie_phi"]) * (1 - loss)
            dsh = min(e.b, e.D) - b.clear_cover_col - cs["tie_phi"] - cs["phi"] / 2
            Vcap = (code.tau_c(100 * Asc / (e.b * e.D) / 2, fck_e) * max(e.b, e.D) * dsh
                    + 0.87 * fy_e * tie_A * dsh / cs["tie_s"]) / 1e3
            Vmax = max(max(math.hypot(sum(v * F[c][ei] for c, v in fac.items())[1],
                                      sum(v * F[c][ei] for c, v in fac.items())[2]) for _, fac in combos), 1e-6)
            out_cols.append({"Column": e.tag["col"], "Storey": e.tag["storey"], "storey_index": e.tag["storey_index"],
                             "Type": e.tag["type"], "Size": f"{e.b:.0f}×{e.D:.0f}", "Bars": f"{cs['n']}-{cs['phi']}φ",
                             "DCR gravity": grav, "DCR": worst[0], "DCR shear": Vmax / Vcap, "Governing": worst[1],
                             "Pu": worst[2][0], "Mux": worst[2][1], "Muy": worst[2][2], "b": e.b, "D": e.D, "ei": ei})
        else:
            if e.tag["level"] not in exist_levels:
                continue
            bl = next(x for x in res["lines"] if x.name == e.tag["line"])
            g = "plinth" if bl.level_index == 0 else ("edge" if bl.external else "interior")
            bs = sv["beams"][g]
            At = bs["top_n"] * code.bar_area(bs["top_phi"]) * (1 - loss)
            Ab = bs["bot_n"] * code.bar_area(bs["bot_phi"]) * (1 - loss)
            d = e.D - b.clear_cover_beam - bs["st_phi"] - max(bs["top_phi"], bs["bot_phi"]) / 2
            ch, csg = beam_cap(At, e.b, d, fck_e, fy_e), beam_cap(Ab, e.b, d, fck_e, fy_e)
            Asv = 2 * code.bar_area(bs["st_phi"]) * (1 - loss)
            Vc = (code.tau_c(100 * At / (e.b * d), fck_e) * e.b * d + 0.87 * fy_e * Asv * d / bs["st_s"]) / 1e3
            hog = sag = V = 0.0
            grav = 0.0
            xx = np.linspace(0, e.L, 21)
            for name, fac in combos:
                f = sum(v * F[c][ei] for c, v in fac.items())
                w = sum(v * e.udl.get(c, 0.0) for c, v in fac.items())
                Mi, Mj = f[4], -f[10]
                Mx = Mi + f[2] * xx - w * xx ** 2 / 2
                if name == "1.5(DL+LL)":
                    grav = max(max(-Mi, -Mj, 0) / ch, max(Mx.max(), 0) / csg, max(abs(f[2]), abs(f[8])) / Vc)
                hog = max(hog, -Mi, -Mj)
                sag = max(sag, Mx.max())
                V = max(V, abs(f[2]), abs(f[8]))
            out_beams.append({"Beam": e.tag["line"], "Span": e.tag["span"] + 1, "Level": e.tag["level"],
                              "Size": f"{e.b:.0f}×{e.D:.0f}", "Top": f"{bs['top_n']}-{bs['top_phi']}φ",
                              "Bottom": f"{bs['bot_n']}-{bs['bot_phi']}φ",
                              "DCR hogging": hog / ch, "DCR sagging": sag / csg, "DCR shear": V / Vc,
                              "DCR gravity": grav, "DCR": max(hog / ch, sag / csg, V / Vc), "Mu_hog": hog, "Mu_sag": sag, "Vu": V,
                              "L": e.L, "b": e.b, "d": d, "At": At, "Ab": Ab})
    # ---- slabs (existing floors + old roof) ----
    out_slabs = []
    phi, sp = sv["slab"]["phi"], sv["slab"]["s"]
    Ast = code.bar_area(phi) * 1000 / sp * (1 - loss)
    d_s = b.slab_t - b.clear_cover_slab - phi / 2
    Ms = beam_cap(Ast, 1000, d_s, fck_e, fy_e)
    Ml = beam_cap(Ast, 1000, d_s - phi, fck_e, fy_e)
    bchk = replace(bo, fck=fck_e, fy=fy_e)
    for k in range(1, n0 + 1):
        lev = f"Floor {k}" if k < n0 else "Old roof"
        for i in range(len(b.x_spans)):
            for j in range(len(b.y_spans)):
                if lev != "Old roof":
                    p, load = design_slab_panel(bchk, i, j, roof=False), "floor"
                elif option == "A":
                    p, load = design_slab_panel(bchk, i, j, roof=True), "roof (as now)"
                elif option == "B":
                    p, load = design_slab_panel(bchk, i, j, roof=False), "floor (new storey above)"
                else:
                    p = design_slab_panel(replace(bchk, floor_finish=bo.roof_finish), i, j, roof=False)
                    load = "floor + light partitions"
                mm = p["moments"]
                r = max((mm.get("short_pos") or 0) / Ms, (mm.get("short_neg") or 0) / Ms,
                        (mm.get("long_pos") or 0) / Ml, (mm.get("long_neg") or 0) / Ml)
                out_slabs.append({"Level": lev, "Panel": p["panel"], "Load": load, "wu (kN/m²)": p["wu"],
                                  "Mmax": max(v for v in mm.values() if v), "Mcap short": Ms, "DCR": r, "i": i, "j": j})
    # ---- footings (existing sizes) ----
    out_ftg = footing_checks_existing(b, bo, s, sv, fck_e, fy_e, loss)
    return {"option": option, "b_option": bo, "res": res, "s": s, "cols": out_cols, "beams": out_beams,
            "slabs": out_slabs, "footings": out_ftg, "CF": CF, "fck_e": fck_e, "fy_e": fy_e}


def footing_checks_existing(b, bo, s, sv, fck_e, fy_e, loss):
    m, F = s["model"], s["forces"]
    allow_eq = b.sbc * (1 + b.bearing_increase / 100)
    serv = [("DL+LL", {"DL": 1, "LL": 1}, b.sbc)]
    fact = [("1.5(DL+LL)", {"DL": 1.5, "LL": 1.5})]
    kq = sv["eq_factor"]
    for d in ("X", "Y"):
        for ecc in ("+e", "−e"):
            for sg in (1, -1):
                q = f"EQ{d}{ecc}"
                serv.append((f"DL+LL±{q}", {"DL": 1, "LL": 1, q: sg * kq}, allow_eq))
                fact.append((f"1.2(DL+LL±{q})", {"DL": 1.2, "LL": 1.2, q: 1.2 * sg * kq}))
                fact.append((f"1.5(DL±{q})", {"DL": 1.5, q: 1.5 * sg * kq}))
    out = []
    for ei, e in enumerate(m.elems):
        if not (e.kind == "C" and e.tag["storey_index"] == 0):
            continue
        fs = sv["footings"][e.tag["type"]]
        B, L, Dm = fs["B"], fs["L"], fs["D"]
        a, c = e.b / 1000, e.D / 1000

        def react(fac):
            f = sum(v * F[k][ei] for k, v in fac.items())
            fg = e.T.T @ f
            return fg[2], abs(fg[4]) + abs(fg[0]) * Dm, abs(fg[3]) + abs(fg[1]) * Dm

        bear = max(_pressure(1.1 * react(fac)[0], *react(fac)[1:], L, B) / allow for _, fac, allow in serv)
        bear_g = _pressure(1.1 * react(serv[0][1])[0], *react(serv[0][1])[1:], L, B) / b.sbc
        qu = max(_pressure(*react(fac), L, B) for _, fac in fact)
        d = Dm * 1000 - 50 - fs["phi"]
        Ast_m = code.bar_area(fs["phi"]) * 1000 / fs["s"] * (1 - loss)
        if math.isfinite(qu):
            p = max((L - c) / 2, (B - a) / 2)
            Mu = qu * p ** 2 / 2                       # per m width
            Mcap = beam_cap(Ast_m, 1000, d, fck_e, fy_e)
            V1 = qu * max(p - d / 1000, 0)
            tc = code.tau_c(100 * Ast_m / (1000 * d), fck_e)
            r1 = V1 * 1e3 / (1000 * d) / tc
            b0 = 2 * ((a + d / 1000) + (c + d / 1000))
            Vp = qu * (B * L - (a + d / 1000) * (c + d / 1000))
            rp = Vp * 1e3 / (b0 * 1000 * d) / (min(0.5 + a / c, 1.0) * 0.25 * math.sqrt(fck_e))
            rb = Mu / Mcap
        else:
            rb = r1 = rp = 99.0
        Pserv = react(serv[0][1])[0]
        out.append({"Footing": f"F-{e.tag['col']}", "Column": e.tag["col"], "Type": e.tag["type"],
                    "Size (m)": f"{L:.2f}×{B:.2f}×{Dm:.2f}", "P service (kN)": Pserv,
                    "DCR bearing (gravity)": bear_g, "DCR bearing": bear, "DCR bending": rb, "DCR one-way shear": r1, "DCR punching": rp,
                    "DCR": max(bear, rb, r1, rp), "qu": qu, "B": B, "L": L, "D": Dm, "a": a, "c": c})
    return out


# --------------------------------------------------------------------------
# strengthening
# --------------------------------------------------------------------------
def design_jacket(b, chk, row, sv):
    """RC jacket for a failing column segment: thickness and new bars so that DCR ≤ 1.
    Monolithic behaviour with 0.9 factor on capacity; old concrete strength governs (conservative)."""
    s = chk["s"]
    F, combos, e = s["forces"], s["combos"], s["model"].elems[row["ei"]]
    cs = sv["cols"][row["Type"]]
    loss = sv["corrosion"] / 100
    fck = min(chk["fck_e"], sv["jacket_fck"])
    fy_old, fy_new = chk["fy_e"], 500.0
    best = None
    for t in (100, 125, 150):
        bj, Dj = e.b + 2 * t, e.D + 2 * t
        for n, phi in ((4, 12), (4, 16), (8, 12), (4, 20), (8, 16), (12, 16), (8, 20), (12, 20)):
            old_x, old_y, A_old = col_bars(e.b, e.D, cs["n"], cs["phi"], b.clear_cover_col + cs["tie_phi"], loss)
            new = _bar_layout(bj, Dj, 40 + 8 + phi / 2, n)
            An = code.bar_area(phi)
            # old bars at their reduced design stress: scale area by fy_old/fy_new (same curve for both)
            k_old = fy_old / fy_new
            bx = tuple((p, a * k_old) for p, a in old_x) + tuple((round(float(q[1]), 2), An) for q in new)
            by = tuple((p, a * k_old) for p, a in old_y) + tuple((round(float(q[0]), 2), An) for q in new)
            Asc = A_old * k_old + n * An
            worst = 0.0
            for name, fac in combos:
                f = sum(v * F[c][row["ei"]] for c, v in fac.items())
                P = max(f[0], -f[6])
                Mx = max(abs(f[5]), abs(f[11]), P * max(e.L * 2 + Dj / 30, 20) / 1000)
                My = max(abs(f[4]), abs(f[10]), P * max(e.L * 2 + bj / 30, 20) / 1000)
                worst = max(worst, interaction(P, Mx, My, Dj, bj, bx, by, Asc, fck, fy_new) / 0.9)
            if worst <= 1.0:
                vol = (bj * Dj - e.b * e.D) / 1e6 * e.L
                cost_key = vol * 1e4 + n * An
                if best is None or cost_key < best["key"]:
                    best = {"t": t, "bars": f"{n}-{phi}φ", "n": n, "phi": phi, "DCR": worst, "vol": vol,
                            "steel": (n * An * 1e-6 * (e.L + 0.8) + (2 * (bj + Dj) / 1000 * code.bar_area(8) * 1e-6)
                                      * math.ceil(e.L * 1000 / 100)) * 7850,
                            "size": f"{bj:.0f}×{Dj:.0f}", "key": cost_key}
        if best:
            break
    return best


def strengthening(b, chk, sv):
    items = []
    rates = sv["rates"]
    cost = 0.0
    for r in chk["cols"]:
        if r["DCR"] > 1.0 or r["DCR shear"] > 1.0:
            j = design_jacket(b, chk, r, sv)
            if j:
                Lc = chk["s"]["model"].elems[r["ei"]].L
                n_anchor = max(int(2 * (r["b"] + r["D"]) / 1000 / 0.3 * Lc / 0.3), 8)   # shear connectors @ 300 × 300
                c_ = j["vol"] * rates["jacket_m3"] + j["steel"] * rates["steel_kg"] + n_anchor * rates["anchor_each"]
                cost += c_
                items.append({"Member": f"Column {r['Column']}", "Where": r["Storey"], "DCR now": r["DCR"],
                              "Strengthening": f"RC jacket {j['t']} mm (M{sv['jacket_fck']:.0f} micro-concrete), "
                                               f"new size {j['size']}, {j['bars']} + 8φ ties @ 100, "
                                               f"{n_anchor} shear connectors",
                              "DCR after": j["DCR"], "Cost (₹)": c_})
            else:
                items.append({"Member": f"Column {r['Column']}", "Where": r["Storey"], "DCR now": r["DCR"],
                              "Strengthening": "Jacket up to 150 mm not enough — steel/independent support needed",
                              "DCR after": float("nan"), "Cost (₹)": 0.0})
    for r in chk["beams"]:
        if r["DCR"] > 1.0:
            need = []
            if r["DCR hogging"] > 1:
                At_req = code.ast_required(r["Mu_hog"], r["b"], r["d"], chk["fck_e"], 500)
                need.append(f"top +{max(At_req - r['At'] * chk['fy_e'] / 500, 0):.0f} mm²")
            if r["DCR sagging"] > 1:
                Ab_req = code.ast_required(r["Mu_sag"], r["b"], r["d"], chk["fck_e"], 500)
                need.append(f"bottom +{max(Ab_req - r['Ab'] * chk['fy_e'] / 500, 0):.0f} mm²")
            if r["DCR shear"] > 1:
                need.append("shear: U-jacket links / FRP U-wraps")
            c_ = r["L"] * rates["beam_strengthen_m"]
            cost += c_
            items.append({"Member": f"{r['Beam']} span {r['Span']}", "Where": r["Level"], "DCR now": r["DCR"],
                          "Strengthening": "RC U-jacket (100 mm) or bonded steel plate: " + ", ".join(need),
                          "DCR after": 1.0, "Cost (₹)": c_})
    for r in chk["slabs"]:
        if r["DCR"] > 1.0:
            area = b.x_spans[r["i"]] * b.y_spans[r["j"]]
            c_ = area * rates["slab_frp_m2"]
            cost += c_
            items.append({"Member": f"Slab {r['Panel']}", "Where": r["Level"], "DCR now": r["DCR"],
                          "Strengthening": "FRP strips at soffit / steel joists below / lighter finishes",
                          "DCR after": 1.0, "Cost (₹)": c_})
    for r in chk["footings"]:
        if r["DCR"] > 1.0:
            # new footing size for the new loads (enlarge existing with dowelled RC jacket)
            B, L = r["B"], r["L"]
            for _ in range(40):
                if r["DCR bearing"] * (r["B"] * r["L"]) / (B * L) <= 1.0:
                    break
                B, L = round(B + 0.1, 2), round(L + 0.1, 2)
            fake = {"column": r["Column"], "type": r["Type"], "P_service": B * L * b.sbc / 1.1 - 1e-6,
                    "Pu": max(r["qu"], 1) * B * L if math.isfinite(r["qu"]) else r["P service (kN)"] * 1.5 * 1.5}
            nf = design_footing(b.for_col(r["Type"]), fake)
            vol = nf["B"] * nf["L"] * nf["D"] / 1000 - r["B"] * r["L"] * r["D"] * 0.5
            c_ = max(vol, 0.3) * rates["footing_m3"]
            cost += c_
            items.append({"Member": r["Footing"], "Where": "Foundation", "DCR now": r["DCR"],
                          "Strengthening": f"Enlarge to {nf['L']:.2f}×{nf['B']:.2f}×{nf['D']/1000:.2f} m (RC jacket "
                                           f"dowelled to the old footing, {nf['bars']}) — or micropiles",
                          "DCR after": 1.0, "Cost (₹)": c_})
    return items, cost


# --------------------------------------------------------------------------
def assess_all(b, rcc_rate_m2: float) -> dict:
    sv = survey_of(b)
    rates = sv["rates"]
    rcc_rate = rates["rcc_storey"] or rcc_rate_m2
    area = b.plinth_area
    opts = {}
    for key, title in (("A", "As-is (no new floor)"), ("B", "New RCC storey"), ("C", "Light steel storey"),
                       ("D", "Independent frame")):
        chk = check_option(b, "A" if key == "D" else key, sv)
        items, scost = strengthening(b, chk, sv)
        if key == "A":
            new_cost = 0.0
        elif key == "B":
            new_cost = rcc_rate * area
        elif key == "C":
            new_cost = rcc_rate * rates["steel_storey_factor"] * area
        else:
            new_cost = rcc_rate * rates["independent_factor"] * area
        # independent frame: the existing building keeps only its own (as-is) deficiencies
        n_fail = sum(r["DCR"] > 1 for r in chk["cols"]) + sum(r["DCR"] > 1 for r in chk["beams"]) \
            + sum(r["DCR"] > 1 for r in chk["slabs"]) + sum(r["DCR"] > 1 for r in chk["footings"])
        n_grav = sum(r["DCR gravity"] > 1 for r in chk["cols"]) + sum(r["DCR gravity"] > 1 for r in chk["beams"]) \
            + sum(r["DCR"] > 1 for r in chk["slabs"]) + sum(r["DCR bearing (gravity)"] > 1 for r in chk["footings"])
        opts[key] = {"title": title, "chk": chk, "items": items, "strengthen_cost": scost, "new_cost": new_cost,
                     "total": new_cost + scost, "n_fail": n_fail, "n_fail_gravity": n_grav}
    return {"survey": sv, "options": opts, "CF": KNOWLEDGE[sv["knowledge"]], "rcc_rate": rcc_rate}


def test_plan(b) -> list:
    nx, ny = len(b.x_spans) + 1, len(b.y_spans) + 1
    ncol = nx * ny
    n_cores = max(3, math.ceil(ncol * b.n_storeys / 6))
    interior = f"{chr(65 + ny // 2)}{nx // 2 + 1}"
    return [
        ("Visual condition survey", "All members; photograph cracks, spalling, rust stains, sagging, dampness"),
        ("Rebar scanning (cover meter / GPR)", f"All {ncol} columns at every storey, ≥ 4 beams per floor, 2 slab panels per floor"),
        ("Cover breaking (confirm bar size & ties)", "2–3 columns per storey, 1 beam end per floor"),
        ("Rebound hammer + UPV (IS 516 Part 5)", f"All columns of the ground storey, 50% of others; beams at supports"),
        ("Concrete cores (IS 516 Part 4)", f"{n_cores} cores (≥ 3), from columns of different storeys + 1 from slab; "
                                         "use them to calibrate NDT"),
        ("Carbonation depth + half-cell potential", "Same locations as cores; columns near wet areas"),
        ("Steel sample (tensile test)", "1–2 bar pieces from a non-critical location (or assume by age)"),
        ("Trial pits beside footings", f"Heaviest interior column ({interior}), one edge and one corner column: "
                                       "size, depth, thickness, bars"),
        ("Soil investigation (SPT, SBC)", "1 borehole to 2× footing width below founding level, or plate load test"),
        ("Roof slab check", "Thickness by drilling, bars by scanner, waterproofing/terrace weight to be removed"),
    ]
