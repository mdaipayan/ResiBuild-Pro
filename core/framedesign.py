"""Member design from the 3D frame for all IS 1893 load combinations + IS 13920:2016 ductile detailing.

Replaces the gravity (continuous-beam) design of beams and columns, and checks / upsizes isolated
footings for the earthquake combinations.

IS 13920:2016 rules applied when ductile detailing is active (zones III–V by default):
  Beams   – b ≥ 200 mm, b/D ≥ 0.3; ρmin = 0.24√fck/fy on both faces; bottom steel at the support face
            ≥ 50% of top steel; steel at every section ≥ 25% of the maximum top steel;
            capacity-design shear Vu = 1.2(DL+LL)·L/2 + 1.4(Mu_hog + Mu_sag)/L (both sway directions);
            hoops within 2d of each support at ≤ min(d/4, 6φ_min, 100 mm), elsewhere ≤ d/2.
  Columns – minimum dimension 300 mm; strong-column weak-beam ΣMc ≥ 1.4 ΣMb at every joint;
            special confining hoops over lo = max(D, l/6, 450 mm) at spacing ≤ min(b/4, 6φ, 100 mm),
            Ash ≥ 0.18·s·h·(fck/fy)·(Ag/Ak − 1); capacity-design column shear 1.4·ΣMb/h_st.
  Joints  – shear Vj = 1.25·fy·(Ast_top + Asb_bottom) ≤ k√fck·Aj, k = 1.5 / 1.2 / 1.0
            (interior / exterior / corner).
Clause numbers differ between editions — check against your copy.
"""
from __future__ import annotations

import itertools
import math
import re

import numpy as np

from . import is456 as code
from .design import _bar_layout, _uniaxial_capacity, choose_beam_bars, design_beam_span, design_footing
from .seismic import analyse

STEEL = 7850.0


def ductile_on(b) -> bool:
    return b.ductile_detailing == "Always" or (b.ductile_detailing == "Auto" and b.seismic_zone != "II")


def _beam_cap(area, bw, d, fck, fy):
    if area != area or area <= 0:
        return 0.0
    return 0.87 * fy * area * d * (1 - area * fy / (bw * d * fck)) / 1e6


def _floor25(v, lo=75):
    return max(math.floor(v / 25) * 25, lo)


# --------------------------------------------------------------------------
# beams
# --------------------------------------------------------------------------
def is13920_beam(bb, sp, L, w_grav_u, bw, D):
    fck, fy = bb.fck, bb.fy
    d = sp["d"]
    steps = ["**IS 13920 ductile detailing (beam)**"]
    status = sp["status"]
    if bw < 200 or bw / D < 0.3:
        status = "REVISE"
        steps.append(f"❌ b = {bw:.0f} mm, b/D = {bw/D:.2f}: need b ≥ 200 mm and b/D ≥ 0.3")
    Amin = 0.24 * math.sqrt(fck) / fy * bw * d
    cover = bb.clear_cover_beam
    # IS 13920 cl. 7.1.1 (Amd 1): column ≥ 20 × largest beam bar → limit the beam bar size
    phi_max = max(12, min(bb.col_b, bb.col_D) / 20)
    for key in ("bottom", "top_left", "top_right"):
        g = sp[key]
        m = re.findall(r"(\d+)φ", str(g.get("bars", "")))
        if m and max(int(x) for x in m) > phi_max and g.get("Ast", 0) > 0:
            pick = choose_beam_bars(max(g["Ast"], g.get("Asc", 0) or 0), bw, cover, phi_max=phi_max)
            if pick:
                g.update(bars=f"{pick[0]}-{pick[1]}φ", area=pick[2])
                steps.append(f"{key.replace('_', ' ').capitalize()}: bars limited to φ ≤ column/20 = "
                             f"{phi_max:.0f} mm (IS 13920 cl. 7.1.1) → **{g['bars']}**")
            else:
                status = "REVISE"
                steps.append(f"❌ {key}: {g['Ast']:.0f} mm² needs bars larger than column/20 = {phi_max:.0f} mm "
                             "— widen the beam or enlarge the column (IS 13920 cl. 7.1.1).")
    for key in ("top_left", "top_right"):
        a = sp[key]["area"]
        if a == a and a < Amin:
            n, phi, area = choose_beam_bars(Amin, bw, cover, phi_max=phi_max)
            sp[key].update(bars=f"{n}-{phi}φ", area=area)
    top_max = max(sp["top_left"]["area"], sp["top_right"]["area"])
    need_bot = max(Amin, 0.5 * top_max, sp["bottom"]["Ast"])
    if sp["bottom"]["area"] != sp["bottom"]["area"] or sp["bottom"]["area"] < need_bot:
        pick = choose_beam_bars(need_bot, bw, cover, phi_max=phi_max)
        if pick:
            sp["bottom"].update(bars=f"{pick[0]}-{pick[1]}φ", area=pick[2])
        else:
            status = "REVISE"
    steps.append(f"ρmin = 0.24√fck/fy → {Amin:.0f} mm² each face; bottom ≥ 50% of top at the supports "
                 f"({0.5*top_max:.0f} mm²) → bottom **{sp['bottom']['bars']}**")
    # continuous top bars ≥ 25% of max top steel
    hang = 12
    for phi in (12, 16, 20):
        if phi > phi_max and phi > 12:
            break
        if 2 * code.bar_area(phi) >= max(0.25 * top_max, Amin):
            hang = phi
            break
    sp["hanger"] = f"2-{hang}φ"
    steps.append(f"Continuous top bars ≥ 25% of max top steel ({0.25*top_max:.0f} mm²) → **2-{hang}φ** through the span")
    # capacity design shear
    Mh_l = _beam_cap(sp["top_left"]["area"], bw, d, fck, fy)
    Mh_r = _beam_cap(sp["top_right"]["area"], bw, d, fck, fy)
    Ms = _beam_cap(sp["bottom"]["area"], bw, d, fck, fy)
    Vg = w_grav_u * L / 2
    Vcap = Vg + 1.4 * max(Mh_l + Ms, Ms + Mh_r) / L
    Vu = max(sp["shear"]["Vu"], Vcap)
    steps.append(f"Capacity shear: 1.2(DL+LL)·L/2 + 1.4·(M_hog + M_sag)/L = {Vg:.1f} + 1.4×{max(Mh_l + Ms, Ms + Mh_r):.1f}/{L:.2f} "
                 f"= **{Vcap:.1f} kN** (analysis {sp['shear']['Vu']:.1f} kN) → design Vu = {Vu:.1f} kN")
    tc = sp["shear"]["tau_c"]
    tv = Vu * 1e3 / (bw * d)
    if tv > code.tau_c_max(fck):
        status = "REVISE"
        steps.append(f"❌ τv = {tv:.2f} > τc,max — increase the section")
    phi_min = min(int(x.split("-")[1].rstrip("φ")) for x in (sp["bottom"]["bars"], sp["top_left"]["bars"],
                                                           sp["top_right"]["bars"]) if "-" in x)
    s_lim = min(d / 4, 6 * phi_min, 100)
    Vus = Vu * 1e3 - tc * bw * d
    for leg in (8, 10, 12):
        Asv = 2 * code.bar_area(leg)
        s_req = 0.87 * fy * Asv * d / Vus if Vus > 0 else 1e9
        if s_req >= min(s_lim, 75) or leg == 12:      # bigger legs only if shear (not the 6φ rule) needs them
            break
    s_end = max(math.floor(min(s_req, s_lim) / 5) * 5, 50)
    s_mid = _floor25(min(s_req, d / 2, 0.87 * fy * Asv / (0.4 * bw)), 75)
    sp["shear"].update(spacing=s_mid, spacing_end=s_end, Vu_design=Vu, leg=leg,
                       stirrups=f"2L-{leg}φ @ {s_end} (2d at ends) / {s_mid} (middle)")
    steps.append(f"Hoops: within 2d = {2*d:.0f} mm of each support ≤ min(d/4, 6φ_min, 100) → **2L-{leg}φ @ {s_end}**; "
                 f"middle ≤ d/2 → **@ {s_mid}**; first hoop 50 mm from the column face; 135° hooks")
    sp["status"] = status
    sp["steps"] += steps
    return sp


def design_beams_from_frame(b, res, s, ductile):
    m, F, combos = s["model"], s["forces"], s["combos"]
    lines = {bl.name: bl for bl in res["lines"]}
    out = {bm["line"].name: {"line": bm["line"], "spans": list(bm["spans"])} for bm in res["beams"]}
    g_fac = dict(combos)["1.5(DL+LL)"]
    for ei, e in enumerate(m.elems):
        if e.kind == "C":
            continue
        hog_i = hog_j = sag = V = 0.0
        gov = {}
        xx = np.linspace(0, e.L, 21)
        for name, fac in combos:
            f = sum(v * F[c][ei] for c, v in fac.items())
            w = sum(v * e.udl.get(c, 0.0) for c, v in fac.items())
            Mi, Mj = f[4], -f[10]
            Mx = Mi + f[2] * xx - w * xx ** 2 / 2
            for key, val in (("hog_i", -Mi), ("hog_j", -Mj), ("sag", Mx.max()), ("V", max(abs(f[2]), abs(f[8])))):
                if val > {"hog_i": hog_i, "hog_j": hog_j, "sag": sag, "V": V}[key]:
                    gov[key] = name
            hog_i, hog_j = max(hog_i, -Mi), max(hog_j, -Mj)
            sag, V = max(sag, Mx.max()), max(V, abs(f[2]), abs(f[8]))
        bl = lines[e.tag["line"]]
        bb = b.with_beam(bl.bw, bl.D)
        from .analysis import span_torque
        T_fr = 0.0                                   # compatibility torsion from the 3D frame (cracked J)
        for name, fac in combos:
            f = sum(v * F[c][ei] for c, v in fac.items())
            T_fr = max(T_fr, abs(f[3]), abs(f[9]))
        T_eq = span_torque(bl, e.tag["span"])
        sv = {"span": e.tag["span"] + 1, "L": e.L, "Mu_sag": max(sag, 0), "Mu_hog_left": max(hog_i, 0),
              "Mu_hog_right": max(hog_j, 0), "Vu": V,
              "Tu": T_eq + (T_fr if getattr(b, "design_compat_torsion", False) else 0.0),
              "T_eq": T_eq, "T_frame": T_fr}
        sp = design_beam_span(bb, sv, bl.name)
        sp["steps"].insert(1, f"Design forces = envelope of {len(combos)} IS 1893 combinations from the 3D frame: "
                              f"hogging L {hog_i:.1f} ({gov.get('hog_i', '—')}), hogging R {hog_j:.1f} "
                              f"({gov.get('hog_j', '—')}), sagging {sag:.1f} kN·m ({gov.get('sag', '—')}), "
                              f"Vu {V:.1f} kN ({gov.get('V', '—')})")
        sp["frame_env"] = {"hog_i": hog_i, "hog_j": hog_j, "sag": sag, "V": V, "T": T_fr}
        if T_fr > 0.5:
            sp["steps"].insert(2, f"Compatibility torsion from the frame (10 % of uncracked GJ): {T_fr:.1f} kN·m — "
                                  + ("**included** in Tu (option on)" if getattr(b, "design_compat_torsion", False)
                                     else "not designed, allowed by IS 456 Cl. 41.1 (option off)"))
        if ductile:
            w_g = 1.2 * (e.udl["DL"] + e.udl["LL"])
            tors = sp["shear"].get("torsion")
            s_t, leg_t = sp["shear"]["spacing"], sp["shear"].get("leg", 8)
            sp = is13920_beam(bb, sp, e.L, w_g, bl.bw, bl.D)
            if tors:      # torsion links govern if closer / bigger than the IS 13920 hoops
                sh = sp["shear"]
                leg = max(sh.get("leg", 8), leg_t)
                s_end = min(sh["spacing_end"], s_t)
                s_mid = min(sh["spacing"], s_t)
                sh.update(spacing=s_mid, spacing_end=s_end, leg=leg, torsion=tors,
                          stirrups=f"2L-{leg}φ @ {s_end} (2d at ends) / {s_mid} (middle)")
                sp["steps"].append(f"Torsion links and IS 13920 hoops combined → **{sh['stirrups']}**")
        out[bl.name]["spans"][e.tag["span"]] = sp
    return [out[bm["line"].name] for bm in res["beams"]]


# --------------------------------------------------------------------------
# columns
# --------------------------------------------------------------------------
def design_columns_from_frame(b, res, s, beams, ductile):
    m, F, combos = s["model"], s["forces"], s["combos"]
    segs = {}
    for ei, e in enumerate(m.elems):
        if e.kind == "C":
            segs.setdefault(e.tag["col"], []).append((ei, e))
    span_des = {(bm["line"].name, k): sp for bm in beams for k, sp in enumerate(bm["spans"])}
    line_by = {(bm["line"].level, bm["line"].direction, bm["line"].grid): bm["line"] for bm in beams}
    names = m.level_names
    nx, ny = len(b.x_spans), len(b.y_spans)
    grav = dict(combos)["1.2(DL+LL+EQX+e)"]
    grav = {"DL": 1.2, "LL": 1.2}
    out = []
    old = {c["column"]: c for c in res["columns"]}
    for cname, lst in segs.items():
        i, j = int(cname[1:]) - 1, ord(cname[0]) - 65
        ctype = lst[0][1].tag["type"]
        bc, Dc = lst[0][1].b, lst[0][1].D
        Ag = bc * Dc
        steps = [f"### Column {cname} ({ctype}) — designed from the 3D frame, all storeys, {len(combos)} combinations"]
        status = "OK"
        if ductile and min(bc, Dc) < 300:
            status = "REVISE"
            steps.append(f"❌ IS 13920: minimum column dimension 300 mm (current {min(bc, Dc):.0f} mm)")
        # demands per segment and combination (with minimum eccentricity)
        dem = []
        for ei, e in lst:
            ex = max(e.L * 1000 / 500 + e.D / 30, 20)
            ey = max(e.L * 1000 / 500 + e.b / 30, 20)
            rows = []
            for name, fac in combos:
                f = sum(v * F[c][ei] for c, v in fac.items())
                P = max(f[0], -f[6])
                Mx = max(abs(f[5]), abs(f[11]), P * ex / 1000)
                My = max(abs(f[4]), abs(f[10]), P * ey / 1000)
                rows.append((P, Mx, My, name))
            fg = sum(v * F[c][ei] for c, v in grav.items())
            V_an = 0.0
            for name, fac in combos:
                f = sum(v * F[c][ei] for c, v in fac.items())
                V_an = max(V_an, math.hypot(f[1], f[2]))
            dem.append({"ei": ei, "e": e, "rows": rows, "P_grav": max(fg[0], -fg[6]), "V_an": V_an})
        # beam capacities at each joint (for strong-column weak-beam, column shear)
        joints = []
        for k in range(1, len(names) - 1):
            jt = {"level": names[k], "k": k}
            for dname, comp in (("X", "X"), ("Y", "Y")):
                bl = line_by.get((names[k], dname, chr(65 + j) if dname == "X" else str(i + 1)))
                idx = i if dname == "X" else j
                n = len(b.x_spans) if dname == "X" else len(b.y_spans)
                caps = []
                for spn, top_key in ((idx - 1, "top_right"), (idx, "top_left")):
                    if 0 <= spn < n and bl is not None:
                        sp = span_des[(bl.name, spn)]
                        caps.append((_beam_cap(sp[top_key]["area"], bl.bw, sp["d"], b.fck, b.fy),
                                     _beam_cap(sp["bottom"]["area"], bl.bw, sp["d"], b.fck, b.fy), sp[top_key]["area"],
                                     sp["bottom"]["area"], bl.bw))
                    else:
                        caps.append((0.0, 0.0, 0.0, 0.0, 0.0))
                Mb = max(caps[0][0] + caps[1][1], caps[0][1] + caps[1][0])
                Ast = max(caps[0][2] + caps[1][3], caps[0][3] + caps[1][2])
                jt[dname] = {"Mb": Mb, "Ast": Ast, "bb": max(c[4] for c in caps)}
            joints.append(jt)
        chosen = None
        cover_c = b.clear_cover_col + 8
        for n_bars, phi in sorted(itertools.product([4, 6, 8, 10, 12], [12, 16, 20, 25]), key=lambda t: t[0] * t[1] ** 2):
            Asc = n_bars * code.bar_area(phi)
            p = 100 * Asc / Ag
            if p < 0.8 or p > 4.0:
                continue
            per_face = 2 + (n_bars - 4) // 2
            if (Dc - 2 * (cover_c + phi / 2)) / (per_face - 1) - phi < max(phi, 25):
                continue
            pos = _bar_layout(bc, Dc, cover_c + phi / 2, n_bars)
            A1 = code.bar_area(phi)
            Puz = (0.45 * b.fck * (Ag - Asc) + 0.75 * b.fy * Asc) / 1e3
            worst = (0, None)
            for dd in dem:
                for P, Mx, My, name in dd["rows"]:
                    Mx1 = _uniaxial_capacity(P * 1e3, Dc, bc, pos[:, 1], A1, b.fck, b.fy)
                    My1 = _uniaxial_capacity(P * 1e3, bc, Dc, pos[:, 0], A1, b.fck, b.fy)
                    an = float(np.interp(P / Puz, [0.2, 0.8], [1.0, 2.0]))
                    dcr = 99 if (P >= Puz or Mx1 <= 0 or My1 <= 0) else (Mx / Mx1) ** an + (My / My1) ** an
                    if dcr > worst[0]:
                        worst = (dcr, (dd["e"].tag["storey"], name, P, Mx, My, Mx1, My1))
            if worst[0] > 1.0:
                continue
            scwb_ok, scwb_min = True, math.inf
            if ductile:
                for jt in joints:
                    k = jt["k"]
                    below = next(dd for dd in dem if dd["e"].tag["storey_index"] == k - 1)
                    above = next((dd for dd in dem if dd["e"].tag["storey_index"] == k), None)
                    if above is None:
                        continue
                    for dname, depth, width, bpos in (("X", Dc, bc, pos[:, 1]), ("Y", bc, Dc, pos[:, 0])):
                        Mb = jt[dname]["Mb"]
                        if Mb <= 0:
                            continue
                        Mc = sum(_uniaxial_capacity(dd["P_grav"] * 1e3, depth, width, bpos, A1, b.fck, b.fy)
                                 for dd in (below, above))
                        r = Mc / Mb
                        scwb_min = min(scwb_min, r)
                        if r < 1.4:
                            scwb_ok = False
                if not scwb_ok:
                    continue
            chosen = dict(n=n_bars, phi=phi, Asc=Asc, p=p, Puz=Puz, worst=worst, scwb=scwb_min, pos=pos)
            break
        if chosen is None:
            status = "REVISE"
            steps.append("❌ No bar arrangement up to 4% satisfies all combinations"
                         + (" and strong-column weak-beam" if ductile else "") + " — increase the column size.")
            c_old = old[cname]
            out.append({**c_old, "status": "REVISE", "steps": steps, "util": float("nan")})
            continue
        c = chosen
        st_, cmb, P, Mx, My, Mx1, My1 = c["worst"][1]
        steps.append(f"Main bars **{c['n']}-{c['phi']}φ** (p = {c['p']:.2f}%). Governing: {st_}, {cmb}: "
                     f"Pu = {P:.0f} kN, Mux = {Mx:.1f}, Muy = {My:.1f} kN·m (incl. min. eccentricity); capacities "
                     f"Mux1 = {Mx1:.1f}, Muy1 = {My1:.1f} → interaction **{c['worst'][0]:.2f} ≤ 1.0** ✅")
        if ductile:
            steps.append(f"Strong-column weak-beam (IS 13920): ΣMc/ΣMb ≥ 1.4 at every joint → minimum "
                         f"**{c['scwb']:.2f}** ✅")
            # IS 13920:2016 Amd 2 (cl. 7.1): factored axial stress in EQ combinations ≤ 0.40 fck
            P_max = max(P for dd in dem for P, *_ in dd["rows"])
            sig = P_max * 1e3 / Ag
            if sig > 0.40 * b.fck:
                status = "REVISE"
                steps.append(f"❌ Axial stress {sig:.1f} MPa > 0.40·fck = {0.40 * b.fck:.1f} MPa "
                             "(IS 13920 cl. 7.1, Amd 2) — increase the column size.")
            else:
                steps.append(f"Axial stress {sig:.1f} MPa ≤ 0.40·fck = {0.40 * b.fck:.1f} MPa (IS 13920 cl. 7.1, Amd 2) ✅")
            # IS 13920 cl. 7.1.1 (Amd 1): min. column size ≥ 20 × largest beam bar passing/anchoring
            db = max((int(x) for bm in res["beams"] for sp in bm["spans"]
                      for g in (sp["bottom"], sp["top_left"], sp["top_right"])
                      for x in re.findall(r"(\d+)φ", str(g.get("bars", "")))), default=12)
            if min(bc, Dc) < 20 * db:
                status = "REVISE"
                steps.append(f"❌ Column {min(bc, Dc):.0f} mm < 20 × {db} mm beam bar = {20 * db} mm "
                             "(IS 13920 cl. 7.1.1, Amd 1) — use smaller beam bars or a bigger column.")
        # ---- ties / hoops ----
        tie_phi = 8 if max(6, c["phi"] / 4) <= 8 else 10
        pitch = math.floor(min(min(bc, Dc), 16 * c["phi"], 300) / 25) * 25
        h_clear = b.floor_height - max(bl.D for bl in res["lines"] if bl.level != "Plinth") / 1000
        lo = max(Dc, h_clear * 1000 / 6, 450)
        pitch_end = pitch
        Vcol_cap_note = ""
        if ductile:
            s_e = min(min(bc, Dc) / 4, 6 * c["phi"], 100)
            pitch_end = max(math.floor(s_e / 5) * 5, 50)
            core_b, core_D = bc - 2 * b.clear_cover_col, Dc - 2 * b.clear_cover_col
            h_leg = max(core_b, core_D)
            n_seg = 1 if h_leg <= 300 else 2
            h = h_leg / n_seg
            Ak = core_b * core_D
            Ash = max(0.18 * pitch_end * h * b.fck / b.fy * (Ag / Ak - 1), 0.05 * pitch_end * h * b.fck / b.fy)
            for tie_phi in (8, 10, 12):
                if code.bar_area(tie_phi) >= Ash:
                    break
            steps.append(f"Special confining hoops over lo = max(D, l/6, 450) = **{lo:.0f} mm** at each end: "
                         f"spacing ≤ min(b/4, 6φ, 100) → **{pitch_end} mm**; h = {h:.0f} mm "
                         f"({'with cross-tie' if n_seg == 2 else 'single hoop'}), Ash ≥ 0.18·s·h·fck/fy·(Ag/Ak − 1) = "
                         f"{Ash:.0f} mm² → **{tie_phi}φ hoops**{' + cross-ties' if n_seg == 2 else ''}; "
                         f"middle zone {pitch} mm; 135° hooks")
            # column shear: capacity design from beams + analysis
            Mb_max = max((max(jt["X"]["Mb"], jt["Y"]["Mb"]) for jt in joints), default=0.0)
            Vu_c = max(1.4 * Mb_max / b.floor_height, max(dd["V_an"] for dd in dem))
            d_c = min(bc, Dc) - b.clear_cover_col - tie_phi - c["phi"] / 2
            legs = 2 * n_seg
            Asv = legs * code.bar_area(tie_phi)
            tcc = code.tau_c(c["p"] / 2, b.fck)
            Vcap = (tcc * max(bc, Dc) * d_c + 0.87 * b.fy * Asv * d_c / pitch) / 1e3
            ok_v = Vcap >= Vu_c
            steps.append(f"Column shear (capacity design 1.4·ΣMb/h_st): Vu = {Vu_c:.1f} kN; capacity with "
                         f"{legs}-leg {tie_phi}φ @ {pitch} = {Vcap:.1f} kN " + ("✅" if ok_v else "❌ reduce hoop spacing"))
            if not ok_v:
                pitch = _floor25(0.87 * b.fy * Asv * d_c / max(Vu_c * 1e3 - tcc * max(bc, Dc) * d_c, 1), 75)
                steps.append(f"→ middle hoop spacing reduced to {pitch} mm")
            # joint shear
            kj = {"Interior": 1.5, "Edge": 1.2, "Corner": 1.0}[ctype]
            worst_j = 0.0
            for jt in joints:
                for dname, hc, bcol in (("X", Dc, bc), ("Y", bc, Dc)):
                    Ast = jt[dname]["Ast"]
                    if Ast <= 0:
                        continue
                    Vcol = 1.25 * jt[dname]["Mb"] / b.floor_height      # column shear at beam over-strength
                    Vj = max(1.25 * b.fy * Ast / 1000 - Vcol, 0)
                    bj = min(bcol, jt[dname]["bb"] + hc / 2)
                    Vall = kj * math.sqrt(b.fck) * bj * hc / 1000
                    worst_j = max(worst_j, Vj / Vall)
            steps.append(f"Joint shear: Vj = 1.25·fy·(Ast_top + Asb_bottom) − V_col ≤ {kj}√fck·Aj → worst ratio "
                         f"**{worst_j:.2f}** " + ("✅" if worst_j <= 1 else "❌ enlarge the column (joint)"))
            if worst_j > 1:
                status = "REVISE"
        else:
            steps.append(f"Lateral ties (IS 456 Cl. 26.5.3.2): **{tie_phi}φ @ {pitch} mm** (ductile detailing not "
                         "required in zone II; recommended near joints)")
        seg_rows = []
        for dd in dem:
            wst = 0.0
            for P, Mx, My, name in dd["rows"]:
                Mx1 = _uniaxial_capacity(P * 1e3, Dc, bc, c["pos"][:, 1], code.bar_area(c["phi"]), b.fck, b.fy)
                My1 = _uniaxial_capacity(P * 1e3, bc, Dc, c["pos"][:, 0], code.bar_area(c["phi"]), b.fck, b.fy)
                an = float(np.interp(P / c["Puz"], [0.2, 0.8], [1.0, 2.0]))
                if Mx1 > 0 and My1 > 0 and P < c["Puz"]:
                    wst = max(wst, (Mx / Mx1) ** an + (My / My1) ** an)
            seg_rows.append({"storey": dd["e"].tag["storey"], "DCR": wst})
        co = old[cname]
        out.append({**co, "status": status, "steps": steps, "bars": f"{c['n']}-{c['phi']}φ", "Asc": c["Asc"],
                    "p": c["p"], "n_bars": c["n"], "phi": c["phi"], "tie_phi": tie_phi, "pitch": pitch,
                    "pitch_end": pitch_end, "lo": lo if ductile else 0.0,
                    "ties": (f"{tie_phi}φ @ {pitch_end} (ends, {lo:.0f} mm) / {pitch}" if ductile else f"{tie_phi}φ @ {pitch}"),
                    "Pu": P, "Mux": Mx, "Muy": My, "Mux1": Mx1, "Muy1": My1, "util": c["worst"][0],
                    "segments": seg_rows, "scwb": c["scwb"] if ductile else None})
    order = [c["column"] for c in res["columns"]]
    return sorted(out, key=lambda c: order.index(c["column"]))


# --------------------------------------------------------------------------
# isolated footings under earthquake
# --------------------------------------------------------------------------
def _pressure(P, ML, MB, L, B):
    """Max soil pressure under a rectangular footing; no tension (Meyerhof effective area if outside kern)."""
    if P <= 0:
        return math.inf
    eL, eB = ML / P, MB / P
    if eL / L + eB / B <= 1 / 6:
        return P / (B * L) * (1 + 6 * eL / L + 6 * eB / B)
    Le, Be = L - 2 * eL, B - 2 * eB
    if Le <= 0.2 * L or Be <= 0.2 * B:
        return math.inf
    return P / (Le * Be)


def footing_checks(b, res, s):
    m, F = s["model"], s["forces"]
    base = {}
    for ei, e in enumerate(m.elems):
        if e.kind == "C" and e.tag["storey_index"] == 0:
            base[e.tag["col"]] = (ei, e)
    allow_eq = b.sbc * (1 + b.bearing_increase / 100)
    serv = [("DL+LL", {"DL": 1, "LL": 1}, b.sbc)]
    fact = [("1.5(DL+LL)", {"DL": 1.5, "LL": 1.5})]
    for d in ("X", "Y"):
        for ecc in ("+e", "−e"):
            for sg in (1, -1):
                q = f"EQ{d}{ecc}"
                sgn = "+" if sg > 0 else "−"
                serv.append((f"DL+LL{sgn}{q}", {"DL": 1, "LL": 1, q: sg}, allow_eq))
                serv.append((f"DL{sgn}{q}", {"DL": 1, q: sg}, allow_eq))
                fact.append((f"1.2(DL+LL{sgn}{q})", {"DL": 1.2, "LL": 1.2, q: 1.2 * sg}))
                fact.append((f"1.5(DL{sgn}{q})", {"DL": 1.5, q: 1.5 * sg}))
    if s.get("wind"):
        for d in ("X", "Y"):
            for sg in (1, -1):
                q = f"WL{d}"
                sgn = "+" if sg > 0 else "−"
                serv.append((f"DL+LL{sgn}{q}", {"DL": 1, "LL": 1, q: sg}, allow_eq))
                serv.append((f"DL{sgn}{q}", {"DL": 1, q: sg}, allow_eq))
                fact.append((f"1.2(DL+LL{sgn}{q})", {"DL": 1.2, "LL": 1.2, q: 1.2 * sg}))
                fact.append((f"1.5(DL{sgn}{q})", {"DL": 1.5, q: 1.5 * sg}))

    def react(ei, e, fac, Df):
        f = sum(v * F[c][ei] for c, v in fac.items())
        fg = e.T.T @ f
        P = fg[2]
        ML = abs(fg[4]) + abs(fg[0]) * Df       # moment about Y → eccentricity along X (length L)
        MB = abs(fg[3]) + abs(fg[1]) * Df       # moment about X → eccentricity along Y (width B)
        return P, ML, MB

    col_by = {c["column"]: c for c in res["col_loads"]}
    new = []
    notes = []
    for f in res["footings"]:
        if f["type"] != "Isolated":
            if f["polygon"]:
                worst = 0.0
                for c in f["columns"]:
                    ei, e = base[c]
                    for name, fac, allow in serv[1:]:
                        P, ML, MB = react(ei, e, fac, f["D"] / 1000)
                        worst = max(worst, (ML + MB) / max(P, 1))
                notes.append(f"{f['id']} ({f['type']}): earthquake moments at the base give eccentricity up to "
                             f"{worst:.2f} m — check this footing for the IS 1893 combinations by hand (not automated).")
            new.append(f)
            continue
        cname = f["columns"][0]
        ei, e = base[cname]
        L, B = f["L"], f["B"]
        Df = f["D"] / 1000
        upsized = False
        for _ in range(40):
            ok = True
            worst = (0, "", 0)
            for name, fac, allow in serv:
                P, ML, MB = react(ei, e, fac, Df)
                q = _pressure(1.1 * P, ML, MB, L, B)
                if q / allow > worst[0]:
                    worst = (q / allow, name, q)
                if q > allow:
                    ok = False
            for name, fac in fact:                  # factored combinations must stay inside the footing
                P, ML, MB = react(ei, e, fac, Df)
                if not math.isfinite(_pressure(P, ML, MB, L, B)):
                    ok = False
                    break
            if ok:
                break
            L, B = round(L + 0.1, 2), round(B + 0.1, 2)
            upsized = True
        qu = 0.0
        qu_c = ""
        for name, fac in fact:
            P, ML, MB = react(ei, e, fac, Df)
            qq = _pressure(P, ML, MB, L, B)
            if qq > qu:
                qu, qu_c = qq, name
        if not math.isfinite(qu) or not math.isfinite(worst[2]):
            f = dict(f)
            f["status"] = "REVISE"
            f["steps"] = f["steps"] + ["❌ Earthquake overturning: the load falls outside the footing even at "
                                       f"{L:.2f} × {B:.2f} m — use a combined / strip footing, tie beams, or a raft."]
            new.append(f)
            continue
        col = dict(col_by[cname])
        col["P_service"] = B * L * b.sbc / 1.1 - 1e-6
        col["Pu"] = max(qu * B * L, col_by[cname]["Pu"])
        nf = design_footing(b.for_col(col["type"]), col)
        x, y = col_by[cname]["x"], col_by[cname]["y"]
        Lf, Bf, Dn = nf["L"], nf["B"], nf["D"] / 1000
        n_x = math.floor((Bf - 0.1) / (nf["spacing"] / 1000)) + 1
        n_y = math.floor((Lf - 0.1) / (nf["spacing"] / 1000)) + 1
        steel = (n_x * (Lf - 0.1) + n_y * (Bf - 0.1)) * code.bar_area(nf["phi"]) * 1e-6 * STEEL
        extra = [f"**Earthquake check (IS 1893):** allowable bearing under earthquake = SBC × (1 + {b.bearing_increase:.0f}%) "
                 f"= {allow_eq:.0f} kN/m²; pressures with base moments (no tension, effective area outside the kern)",
                 f"Worst service combination {worst[1]}: q = {worst[2]:.0f} kN/m² → ratio {worst[0]:.2f}"
                 + (f" — **footing enlarged to {L:.2f} × {B:.2f} m**" if upsized else " ✅"),
                 f"Structural design pressure: max factored pressure {qu:.0f} kN/m² ({qu_c}) → design load "
                 f"Pu,eff = {qu*B*L:.0f} kN"]
        nf.update({"id": f["id"], "type": "Isolated", "columns": f["columns"],
                   "polygon": [(x - Lf / 2, y - Bf / 2), (x + Lf / 2, y - Bf / 2), (x + Lf / 2, y + Bf / 2), (x - Lf / 2, y + Bf / 2)],
                   "plan_area": Bf * Lf, "concrete": Bf * Lf * Dn, "formwork": 2 * (Bf + Lf) * Dn, "steel_kg": steel,
                   "size": f"{Lf:.2f} × {Bf:.2f} × {Dn:.3f} m", "strap": None, "diagram": None,
                   "steps": f["steps"][:1] + extra + nf["steps"][1:], "eq_upsized": upsized, "eq_ratio": worst[0]})
        new.append(nf)
    return new, notes


# --------------------------------------------------------------------------
def frame_design(b, res):
    s = analyse(b, res, check_members=False)
    ductile = ductile_on(b)
    beams = design_beams_from_frame(b, res, s, ductile)
    columns = design_columns_from_frame(b, res, s, beams, ductile)
    for c in columns:
        c["size"] = (c.get("size") or (b.col_b, b.col_D))
    footings, f_notes = footing_checks(b, res, s)
    res = dict(res)
    res.update(beams=beams, columns=columns, footings=footings,
               foundation_notes=res["foundation_notes"] + f_notes,
               frame={"VB": {d: s["dir"][d]["VB"] for d in s["dir"]}, "drift": s["worst_drift"],
                      "frame_type": s["frame_type"], "ductile": ductile, "R": s["R"]},
               basis="frame")
    statuses = ([sp["status"] for v in res["slabs"].values() for sp in v]
                + [c["status"] for c in res.get("cantilevers", [])]
                + [sp["status"] for bm in beams for sp in bm["spans"]]
                + [c["status"] for c in columns] + [f["status"] for f in footings])
    drift_fail = s["worst_drift"] > 0.004
    if drift_fail:
        res["foundation_notes"] = res["foundation_notes"] + [
            f"❌ Storey drift {s['worst_drift']*1000:.2f}‰ exceeds 4‰ (IS 1893 Cl. 7.11.1) — increase column sizes "
            "(the Optimiser can do this)."]
    res["n_revise"] = sum(x == "REVISE" for x in statuses) + int(drift_fail)
    res["n_members"] = len(statuses) + 1
    res["frame"]["drift_fail"] = drift_fail
    return res
