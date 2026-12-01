"""Member design to IS 456:2000 — slabs, beams, columns, isolated footings.

Every design function returns a dict with the results, a status
("OK" / "REVISE") and a list of markdown `steps` that explain the calculation
with clause references (used by the teaching view of the app).
"""
from __future__ import annotations

import itertools
import math

import numpy as np

from . import is456 as code
from .loads import GAMMA_F, slab_loads
from .model import Building

# ==========================================================================
# 1. TWO-WAY / ONE-WAY SLABS (IS 456 Annex D, Table 26)
# ==========================================================================
RATIOS = [1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.75, 2.0]
# case: (short-span negative, short-span positive, long-span negative, long-span positive)
TABLE26 = {
    1: ([.032, .037, .043, .047, .051, .053, .060, .065], [.024, .028, .032, .036, .039, .041, .045, .049], .032, .024),
    2: ([.037, .043, .048, .051, .055, .057, .063, .068], [.028, .032, .036, .039, .041, .044, .048, .052], .037, .028),
    3: ([.037, .044, .052, .057, .063, .067, .077, .085], [.028, .033, .039, .044, .047, .051, .059, .065], .037, .028),
    4: ([.047, .053, .060, .065, .071, .075, .084, .091], [.035, .040, .045, .049, .053, .056, .063, .069], .047, .035),
    5: ([.045, .049, .052, .056, .059, .060, .065, .069], [.035, .037, .040, .043, .044, .045, .049, .052], None, .035),
    6: (None, [.035, .043, .051, .057, .063, .068, .080, .088], .045, .035),
    7: ([.057, .064, .071, .076, .080, .084, .091, .097], [.043, .048, .053, .057, .060, .064, .069, .073], None, .043),
    8: (None, [.043, .051, .059, .065, .071, .076, .087, .096], .057, .043),
    9: (None, [.056, .064, .072, .079, .085, .089, .100, .107], None, .056),
}
CASE_NAMES = {
    1: "Interior panel", 2: "One short edge discontinuous", 3: "One long edge discontinuous",
    4: "Two adjacent edges discontinuous", 5: "Two short edges discontinuous",
    6: "Two long edges discontinuous", 7: "Three edges discontinuous (one long edge continuous)",
    8: "Three edges discontinuous (one short edge continuous)", 9: "Four edges discontinuous",
}


def panel_case(b: Building, i: int, j: int):
    """Edge condition (Table 26 case) of slab panel (i, j)."""
    nx, ny = len(b.x_spans), len(b.y_spans)
    sx, sy = b.x_spans[i], b.y_spans[j]
    # edges parallel to Y (left/right) have length sy; edges parallel to X have length sx
    disc_y_edges = (i == 0) + (i == nx - 1)   # left/right, length sy
    disc_x_edges = (j == 0) + (j == ny - 1)   # bottom/top, length sx
    if sx <= sy:   # short span along X: long edges are the Y-parallel edges (length sy)
        dl, ds = disc_y_edges, disc_x_edges
    else:
        dl, ds = disc_x_edges, disc_y_edges
    table = {(0, 0): 1, (0, 1): 2, (1, 0): 3, (1, 1): 4, (0, 2): 5, (2, 0): 6,
             (1, 2): 7, (2, 1): 8, (2, 2): 9}
    return table[(dl, ds)], dl, ds


def _interp(vals, r):
    return None if vals is None else float(np.interp(min(r, 2.0), RATIOS, vals))


def _slab_bars(Ast_req, d, D, fy, main=True, dias=(8, 10, 12)):
    """Pick bar diameter and spacing (rounded down to 10 mm)."""
    smax = min(3 * d, 300) if main else min(5 * d, 450)
    Ast_min = 0.0012 * 1000 * D if fy > 250 else 0.0015 * 1000 * D
    Ast = max(Ast_req, Ast_min)
    for phi in dias:
        s = math.floor(code.bar_area(phi) * 1000 / Ast / 10) * 10
        s = min(s, math.floor(smax / 10) * 10)
        if s >= 100:
            return phi, s, code.bar_area(phi) * 1000 / s, Ast_min
    phi = dias[-1]
    s = max(math.floor(code.bar_area(phi) * 1000 / Ast / 10) * 10, 75)
    return phi, s, code.bar_area(phi) * 1000 / s, Ast_min


def design_slab_panel(b: Building, i: int, j: int, roof: bool = False) -> dict:
    sx, sy = b.x_spans[i], b.y_spans[j]
    lx, ly = min(sx, sy), max(sx, sy)
    r = ly / lx
    sl = slab_loads(b, roof)
    wu = sl["wu"]
    D = b.slab_t
    phi_assumed = 10
    d = D - b.clear_cover_slab - phi_assumed / 2
    d_long = d - phi_assumed
    steps = [f"### Slab panel S{i+1}{chr(65+j)} — {'Roof' if roof else 'Floor'}",
             f"Clear spans: lx = {lx:.2f} m (short), ly = {ly:.2f} m (long); ly/lx = **{r:.2f}**"]
    steps += sl["steps"]
    out = {"panel": f"S{i+1}{chr(65+j)}", "lx": lx, "ly": ly, "ratio": r, "wu": wu, "D": D, "d": d}
    status = "OK"

    if r > 2.0:
        # one-way slab, continuous: IS 456 Table 12 coefficients
        case = 0
        steps.append("ly/lx > 2 → **one-way slab** (spans along short direction).")
        Mpos = wu * lx ** 2 / 12
        Mneg = wu * lx ** 2 / 10
        steps.append(f"Mu(+) ≈ wu·lx²/12 = **{Mpos:.2f} kN·m/m**, Mu(−) ≈ wu·lx²/10 = **{Mneg:.2f} kN·m/m** (IS 456 Table 12)")
        moments = {"short_pos": Mpos, "short_neg": Mneg, "long_pos": 0.0, "long_neg": None}
    else:
        case, dl, ds = panel_case(b, i, j)
        an, ap, bn, bp = TABLE26[case]
        moments = {
            "short_neg": None if an is None else _interp(an, r) * wu * lx ** 2,
            "short_pos": _interp(ap, r) * wu * lx ** 2,
            "long_neg": None if bn is None else bn * wu * lx ** 2,
            "long_pos": bp * wu * lx ** 2,
        }
        steps.append(f"ly/lx ≤ 2 → **two-way restrained slab**, IS 456 Annex D. "
                     f"Edge condition: **Case {case} – {CASE_NAMES[case]}** "
                     f"({dl} long and {ds} short edge(s) discontinuous).")
        for key, label, coef in [("short_neg", "αx (−)", an), ("short_pos", "αx (+)", ap),
                                 ("long_neg", "αy (−)", bn), ("long_pos", "αy (+)", bp)]:
            if moments[key] is None:
                continue
            a = _interp(coef, r) if isinstance(coef, list) else coef
            steps.append(f"{label} = {a:.3f} → M = {a:.3f} × {wu:.2f} × {lx:.2f}² = **{moments[key]:.2f} kN·m/m**")
    out["case"] = case
    out["moments"] = moments

    # depth check for bending
    Mmax = max(v for v in moments.values() if v is not None)
    Rl = code.R_lim(b.fck, b.fy)
    d_req = math.sqrt(Mmax * 1e6 / (Rl * 1000))
    steps.append(f"Effective depth d = {D:.0f} − {b.clear_cover_slab:.0f} − {phi_assumed}/2 = **{d:.0f} mm**; "
                 f"d required = √(Mu,max / (R_lim·b)) = √({Mmax:.2f}×10⁶ / ({Rl:.3f}×1000)) = **{d_req:.0f} mm**")
    if d_req > d:
        status = "REVISE"
        steps.append("❌ Depth not enough for bending — increase slab thickness.")
    else:
        steps.append("✅ Depth is enough for bending.")

    # reinforcement
    bars = {}
    for key, dd, label in [("short_pos", d, "Short span, mid-span (bottom)"),
                           ("short_neg", d, "Short span, continuous edge (top)"),
                           ("long_pos", d_long, "Long span, mid-span (bottom)"),
                           ("long_neg", d_long, "Long span, continuous edge (top)")]:
        M = moments.get(key)
        if M is None or (M == 0 and key.startswith("long") and r > 2):
            continue
        Ast = code.ast_required(M, 1000, dd, b.fck, b.fy)
        phi, s, prov, Amin = _slab_bars(Ast, dd, D, b.fy, main=key.startswith("short") or r <= 2)
        bars[key] = {"label": label, "Mu": M, "d": dd, "Ast_req": Ast, "phi": phi, "spacing": s, "Ast_prov": prov}
        steps.append(f"{label}: Ast = 0.5·fck/fy·[1 − √(1 − 4.6Mu/(fck·b·d²))]·b·d = {Ast:.0f} mm²/m "
                     f"(min {Amin:.0f}) → provide **{phi} mm @ {s} mm c/c** ({prov:.0f} mm²/m)")
    if r > 2:
        Amin = 0.0012 * 1000 * D
        phi, s, prov, _ = _slab_bars(Amin, d_long, D, b.fy, main=False)
        bars["dist"] = {"label": "Distribution steel (long direction)", "Mu": 0, "d": d_long,
                        "Ast_req": Amin, "phi": phi, "spacing": s, "Ast_prov": prov}
        steps.append(f"Distribution steel = 0.12% × b × D = {Amin:.0f} mm²/m → **{phi} mm @ {s} mm c/c**")
    out["bars"] = bars

    # deflection — IS 456 Cl. 24.1 Note 2 (two-way slabs, span ≤ 3.5 m, LL ≤ 3 kN/m²)
    ast_prov = bars["short_pos"]["Ast_prov"]
    if r <= 2 and lx <= 3.5 and sl["ll"] <= 3.0:
        limit = 40 * (0.8 if b.fy > 250 else 1.0)
        ratio = lx * 1000 / D
        steps.append(f"Deflection (Cl. 24.1 Note 2): lx/D = {ratio:.1f} ≤ 40 × 0.8 = {limit:.0f} for continuous slabs")
        ok = ratio <= limit
    else:
        pt = 100 * ast_prov / (1000 * d)
        fs = 0.58 * b.fy * bars["short_pos"]["Ast_req"] / ast_prov
        mf = code.mod_factor_tension(fs, pt)
        limit = 26 * mf
        ratio = lx * 1000 / d
        steps.append(f"Deflection (Cl. 23.2.1): pt = {pt:.2f}%, fs = {fs:.0f} N/mm², modification factor = {mf:.2f}; "
                     f"allowed l/d = 26 × {mf:.2f} = {limit:.1f}; actual l/d = {ratio:.1f}")
        ok = ratio <= limit
    steps.append("✅ Deflection OK." if ok else "❌ Deflection check fails — increase slab thickness.")
    if not ok:
        status = "REVISE"

    # shear
    Vu = wu * lx / 2
    tv = Vu * 1e3 / (1000 * d)
    pt = 100 * ast_prov / (1000 * d)
    tcs = code.slab_shear_k(D) * code.tau_c(pt, b.fck)
    steps.append(f"Shear: Vu = wu·lx/2 = {Vu:.2f} kN/m; τv = {tv:.3f} N/mm²; k·τc = {tcs:.3f} N/mm²"
                 + (" ✅" if tv <= tcs else " ❌ increase thickness"))
    if tv > tcs:
        status = "REVISE"
    if r <= 2:
        steps.append("Detailing: at discontinuous edges give top steel = 50% of mid-span steel for 0.1·l (D-1.5); "
                     "corner torsion steel = ¾ of short-span mid-span steel over lx/5 each way, top and bottom (D-1.8).")
    out.update({"status": status, "steps": steps, "Vu": Vu, "tau_v": tv, "tau_c": tcs})
    return out


# ==========================================================================
# 2. BEAMS
# ==========================================================================
BEAM_BARS = [12, 16, 20, 25]


def choose_beam_bars(Ast: float, b_w: float, cover: float, stirrup=8, min_bars=2, phi_max=None):
    """Smallest single-layer bar group meeting Ast and clear spacing ≥ max(φ, 25 mm)."""
    best = None
    width = b_w - 2 * cover - 2 * stirrup
    for phi in BEAM_BARS:
        if phi_max and phi > phi_max:
            continue
        for n in range(min_bars, 7):
            clear = (width - n * phi) / (n - 1)
            if clear < max(phi, 25):
                break
            area = n * code.bar_area(phi)
            if area >= Ast and (best is None or area < best[2]):
                best = (n, phi, area)
    return best   # None → needs two layers / wider beam


def design_beam_span(b: Building, sv: dict, name="") -> dict:
    bw, D = b.beam_b, b.beam_D
    cover = b.clear_cover_beam
    d = D - cover - 8 - 16 / 2
    dd = cover + 8 + 16 / 2
    fck, fy = b.fck, b.fy
    Rl = code.R_lim(fck, fy)
    Mlim = Rl * bw * d ** 2 / 1e6
    Ast_min = 0.85 * bw * d / fy
    steps = [f"### {name} – span {sv['span']} (L = {sv['L']:.2f} m)",
             f"Section {bw:.0f} × {D:.0f} mm, d = {D:.0f} − {cover:.0f} − 8 − 16/2 = **{d:.0f} mm** "
             "(designed as rectangular; T-beam action ignored → conservative)",
             f"Mu,lim = R_lim·b·d² = {Rl:.3f} × {bw:.0f} × {d:.0f}² = **{Mlim:.1f} kN·m** (IS 456 Annex G)"]
    status = "OK"
    out = {"span": sv["span"], "L": sv["L"], "d": d, "Mu_lim": Mlim}

    def flex(Mu, where):
        nonlocal status
        if Mu <= 0.01:
            n, phi, area = choose_beam_bars(Ast_min, bw, cover)
            steps.append(f"{where}: no design moment → minimum steel {Ast_min:.0f} mm² → **{n}-{phi}φ**")
            return {"Mu": 0.0, "Ast": Ast_min, "Asc": 0.0, "bars": f"{n}-{phi}φ", "area": area, "doubly": False}
        if Mu <= Mlim:
            Ast = max(code.ast_required(Mu, bw, d, fck, fy), Ast_min)
            Asc = 0.0
            steps.append(f"{where}: Mu = {Mu:.1f} kN·m ≤ Mu,lim → singly reinforced; Ast = **{Ast:.0f} mm²**")
        else:
            fsc = code.fsc_for(fy)
            Ast1 = code.ast_required(Mlim, bw, d, fck, fy)
            Asc = (Mu - Mlim) * 1e6 / (fsc * (d - dd))
            Ast = Ast1 + Asc * fsc / (0.87 * fy)
            steps.append(f"{where}: Mu = {Mu:.1f} > Mu,lim → **doubly reinforced**; "
                         f"Asc = (Mu − Mu,lim)/(fsc(d−d')) = {Asc:.0f} mm², Ast = {Ast:.0f} mm²")
        if Ast > 0.04 * bw * D:
            status = "REVISE"
            steps.append("❌ Steel exceeds 4% of bD — increase beam depth.")
        pick = choose_beam_bars(Ast, bw, cover)
        if pick is None:
            status = "REVISE"
            steps.append(f"❌ {Ast:.0f} mm² cannot be placed in one layer in {bw:.0f} mm width — increase section.")
            return {"Mu": Mu, "Ast": Ast, "Asc": Asc, "bars": "two layers needed", "area": float("nan"), "doubly": Asc > 0}
        n, phi, area = pick
        steps.append(f"→ provide **{n}-{phi}φ** ({area:.0f} mm²)")
        return {"Mu": Mu, "Ast": Ast, "Asc": Asc, "bars": f"{n}-{phi}φ", "area": area, "doubly": Asc > 0}

    out["bottom"] = flex(sv["Mu_sag"], "Mid-span (bottom)")
    out["top_left"] = flex(sv["Mu_hog_left"], "Left support (top)")
    out["top_right"] = flex(sv["Mu_hog_right"], "Right support (top)")

    # shear (IS 456 Cl. 40)
    Vu = sv["Vu"]
    tv = Vu * 1e3 / (bw * d)
    pt = 100 * max(out["top_left"]["area"], out["top_right"]["area"], out["bottom"]["area"]) / (bw * d) \
        if not math.isnan(out["bottom"]["area"]) else 0.25
    pt_sup = 100 * min(a for a in [out["top_left"]["area"], out["top_right"]["area"]] if not math.isnan(a)) / (bw * d)
    tc = code.tau_c(pt_sup, fck)
    tcmax = code.tau_c_max(fck)
    Asv = 2 * code.bar_area(8)
    sv_max = min(0.75 * d, 300)
    sv_min = 0.87 * fy * Asv / (0.4 * bw)
    steps.append(f"Shear: Vu = **{Vu:.1f} kN**, τv = Vu/(b·d) = {tv:.3f} N/mm², τc (pt = {pt_sup:.2f}%) = {tc:.3f}, "
                 f"τc,max = {tcmax:.1f} N/mm²")
    if tv > tcmax:
        status = "REVISE"
        steps.append("❌ τv > τc,max — increase section.")
        spacing = float("nan")
    else:
        if tv > tc:
            Vus = Vu * 1e3 - tc * bw * d
            s_req = 0.87 * fy * Asv * d / Vus
            spacing = min(s_req, sv_max, sv_min)
            steps.append(f"Vus = Vu − τc·b·d = {Vus/1e3:.1f} kN → sv = 0.87·fy·Asv·d/Vus = {s_req:.0f} mm")
        else:
            spacing = min(sv_max, sv_min)
            steps.append("τv ≤ τc → minimum shear reinforcement (Cl. 26.5.1.6)")
        spacing = max(math.floor(spacing / 25) * 25, 75)
        steps.append(f"→ provide **2-legged 8φ stirrups @ {spacing:.0f} mm c/c** "
                     f"(max {sv_max:.0f}, min-steel limit {sv_min:.0f} mm)")
    out["shear"] = {"Vu": Vu, "tau_v": tv, "tau_c": tc, "stirrups": f"2L-8φ @ {spacing:.0f}", "spacing": spacing}

    # deflection (Cl. 23.2.1)
    if not math.isnan(out["bottom"]["area"]):
        pt_b = 100 * out["bottom"]["area"] / (bw * d)
        fs = 0.58 * fy * out["bottom"]["Ast"] / out["bottom"]["area"]
        mf = code.mod_factor_tension(fs, pt_b)
        allowed = 26 * mf
        actual = sv["L"] * 1000 / d
        ok = actual <= allowed
        steps.append(f"Deflection: allowed l/d = 26 × {mf:.2f} = {allowed:.1f}; actual = {actual:.1f} "
                     + ("✅" if ok else "❌ increase depth"))
        if not ok:
            status = "REVISE"
    out["status"] = status
    out["steps"] = steps
    return out


# ==========================================================================
# 3. COLUMNS — strain compatibility, biaxial bending (IS 456 Cl. 39.6)
# ==========================================================================
def _bar_layout(bc, Dc, cover_to_centre, n_bars):
    """Bar coordinates (x along b, y along D), origin at centroid. Extra bars on long faces."""
    xb = bc / 2 - cover_to_centre
    yb = Dc / 2 - cover_to_centre
    pts = [(-xb, -yb), (xb, -yb), (-xb, yb), (xb, yb)]
    extra = n_bars - 4
    per_face = extra // 2
    if per_face > 0:
        ys = np.linspace(-yb, yb, per_face + 2)[1:-1]
        for y in ys:
            pts += [(-xb, y), (xb, y)]
    if extra % 2:  # odd extra not used; layouts always even
        pass
    return np.array(pts)


from functools import lru_cache


@lru_cache(maxsize=4096)
def pm_curve(depth, width, bar_pos, A_bar, fck, fy, nfib=60):
    """P–M interaction curve (N, N·mm) about one axis by strain compatibility (IS 456 Cl. 39.4).

    bar_pos: tuple of bar coordinates from the centroid along the bending depth.
    Cached: the same section + bars is evaluated only once (design loops, optimiser).
    """
    bp = np.asarray(bar_pos, float)
    ys = (np.arange(nfib) + 0.5) / nfib * depth
    dy = depth / nfib
    bar_y = depth / 2 - bp

    def forces(xu):
        if xu <= depth:
            eps = 0.0035 * (xu - ys) / xu
            eps_s = 0.0035 * (xu - bar_y) / xu
        else:
            k = 0.002 / (xu - 3 * depth / 7)
            eps = k * (xu - ys)
            eps_s = k * (xu - bar_y)
        e = np.clip(eps, 0, None) / 0.002
        fc = np.where(e < 1, 0.447 * fck * (2 * e - e ** 2), 0.447 * fck)
        C = fc * width * dy
        fs = code.steel_stress_vec(eps_s, fy)
        fcc = np.interp(bar_y, ys, fc)
        Fs = (fs - np.where(eps_s > 0, fcc, 0)) * A_bar
        return C.sum() + Fs.sum(), (C * (depth / 2 - ys)).sum() + (Fs * (depth / 2 - bar_y)).sum()

    xus = depth * np.geomspace(0.01, 20, 90)
    pts = [forces(x) for x in xus]
    P = np.array([-0.87 * fy * A_bar * len(bp)] + [p_ for p_, _ in pts])
    M = np.array([0.0] + [abs(m_) for _, m_ in pts])
    order = np.argsort(P)
    return P[order], M[order]


def _uniaxial_capacity(Pu_N, depth, width, bar_pos, A_bar, fck, fy, nfib=60):
    """Moment capacity (kN·m) about one axis at axial load Pu (N) — from the cached P–M curve."""
    key = tuple(np.round(np.asarray(bar_pos, float), 2))
    P, M = pm_curve(float(depth), float(width), key, float(A_bar), float(fck), float(fy), nfib)
    if Pu_N >= P[-1] or Pu_N <= P[0]:
        return 0.0
    return float(np.interp(Pu_N, P, M)) / 1e6


def design_column(b: Building, col: dict, Mux_extra=0.0, Muy_extra=0.0) -> dict:
    bc, Dc = b.col_b, b.col_D
    Ag = bc * Dc
    fck, fy = b.fck, b.fy
    Pu = col["Pu"]
    # longest unsupported length in the ground storey (footing top → plinth beam → first floor)
    l_ground = max(b.footing_depth + b.plinth_height - 0.3, b.floor_height - b.beam_D / 1000)
    lex = ley = 1.0 * l_ground * 1000   # k = 1.0, conservative for braced frame (Table 28: 0.65–1.0)
    steps = [f"### Column {col['column']} ({col['type']}) — ground storey",
             f"Section {bc:.0f} × {Dc:.0f} mm; Pu = 1.5 × {col['P_service']:.1f} = **{Pu:.1f} kN** "
             f"(beam reactions from all levels + self weight {col['P_self']:.1f} kN)",
             f"Unsupported length l = {l_ground:.2f} m; effective length lef = 1.0·l = {lex/1000:.2f} m "
             "(braced frame, conservative k = 1.0)"]
    status = "OK"
    sl_D, sl_b = lex / Dc, ley / bc
    short = sl_D < 12 and sl_b < 12
    steps.append(f"Slenderness lef/D = {sl_D:.1f}, lef/b = {sl_b:.1f} → "
                 + ("**short column** (< 12, Cl. 25.1.2)" if short else "**slender column** — additional moments added (Cl. 39.7.1)"))
    ex = max(l_ground * 1000 / 500 + Dc / 30, 20)
    ey = max(l_ground * 1000 / 500 + bc / 30, 20)
    Mux = max(Pu * ex / 1000, Mux_extra)
    Muy = max(Pu * ey / 1000, Muy_extra)
    steps.append(f"Minimum eccentricity (Cl. 25.4): ex = l/500 + D/30 = {ex:.1f} mm, ey = {ey:.1f} mm")
    steps.append(f"Design moments: Mux = max(Pu·ex, frame moment {Mux_extra:.1f}) = **{Mux:.1f} kN·m**, "
                 f"Muy = max(Pu·ey, {Muy_extra:.1f}) = **{Muy:.1f} kN·m**")
    if not short:
        Max = Pu * Dc / 2000 * (lex / Dc) ** 2 / 1000
        May = Pu * bc / 2000 * (ley / bc) ** 2 / 1000
        Mux += Max
        Muy += May
        steps.append(f"Additional slenderness moments: {Max:.1f}, {May:.1f} kN·m")

    cover_c = b.clear_cover_col + 8
    chosen = None
    trials = []
    for n_bars, phi in sorted(itertools.product([4, 6, 8, 10, 12], [12, 16, 20, 25]),
                              key=lambda t: t[0] * t[1] ** 2):
        Asc = n_bars * code.bar_area(phi)
        p = 100 * Asc / Ag
        if p < 0.8 or p > 4.0:
            continue
        # clear spacing check on the long face
        per_face = 2 + (n_bars - 4) // 2
        clear = (Dc - 2 * (cover_c + phi / 2)) / (per_face - 1) - phi
        if clear < max(phi, 25):
            continue
        pos = _bar_layout(bc, Dc, cover_c + phi / 2, n_bars)
        A = code.bar_area(phi)
        Puz = (0.45 * fck * (Ag - Asc) + 0.75 * fy * Asc) / 1e3
        if Pu >= Puz:
            trials.append((n_bars, phi, p, None))
            continue
        Mux1 = _uniaxial_capacity(Pu * 1e3, Dc, bc, pos[:, 1], A, fck, fy)
        Muy1 = _uniaxial_capacity(Pu * 1e3, bc, Dc, pos[:, 0], A, fck, fy)
        ratio = Pu / Puz
        an = float(np.interp(ratio, [0.2, 0.8], [1.0, 2.0]))
        util = (Mux / Mux1) ** an + (Muy / Muy1) ** an if Mux1 > 0 and Muy1 > 0 else 99
        trials.append((n_bars, phi, p, util))
        if util <= 1.0:
            chosen = dict(n=n_bars, phi=phi, Asc=Asc, p=p, Puz=Puz, Mux1=Mux1, Muy1=Muy1, an=an, util=util)
            break
    if chosen is None:
        status = "REVISE"
        steps.append("❌ No bar arrangement up to 4% steel satisfies the biaxial check — increase column size.")
        out = {"column": col["column"], "status": status, "steps": steps, "bars": "—", "p": float("nan"),
               "ties": "—", "Pu": Pu, "Mux": Mux, "Muy": Muy, "util": float("nan")}
        return out
    c = chosen
    steps.append(f"Trial: **{c['n']}-{c['phi']}φ**, Asc = {c['Asc']:.0f} mm² (p = {c['p']:.2f}%, limits 0.8–4%)")
    steps.append(f"Puz = 0.45·fck·Ac + 0.75·fy·Asc = **{c['Puz']:.0f} kN**; Pu/Puz = {Pu/c['Puz']:.2f} → αn = {c['an']:.2f}")
    steps.append(f"Uniaxial capacities at Pu (strain compatibility, IS 456 Cl. 39.4): Mux1 = {c['Mux1']:.1f} kN·m, "
                 f"Muy1 = {c['Muy1']:.1f} kN·m")
    steps.append(f"Biaxial check (Cl. 39.6): (Mux/Mux1)^αn + (Muy/Muy1)^αn = **{c['util']:.2f} ≤ 1.0** ✅")
    tie_phi = max(6, c["phi"] / 4)
    tie_phi = 8 if tie_phi <= 8 else 10
    pitch = min(bc, 16 * c["phi"], 300)
    pitch = math.floor(pitch / 25) * 25
    steps.append(f"Lateral ties (Cl. 26.5.3.2): φ ≥ max(6, φ/4) → **{tie_phi} mm**; pitch ≤ min(b, 16φ, 300) → **{pitch} mm c/c**")
    return {"column": col["column"], "type": col["type"], "status": status, "steps": steps,
            "bars": f"{c['n']}-{c['phi']}φ", "Asc": c["Asc"], "p": c["p"], "ties": f"{tie_phi}φ @ {pitch}",
            "Pu": Pu, "Mux": Mux, "Muy": Muy, "util": c["util"], "n_bars": c["n"], "phi": c["phi"],
            "Mux1": c["Mux1"], "Muy1": c["Muy1"],
            "tie_phi": tie_phi, "pitch": pitch}


def frame_moments_at_column(b: Building, lines, col_name: str):
    """Unbalanced beam moment at the first-floor joint, shared to the column below (substitute frame).

    Worst case: full factored load on the longer adjacent span, dead load only on the other.
    Column share = Kc / (2·Kc + ΣKb), K = I/L.
    """
    letter, num = col_name[0], int(col_name[1:])
    i, j = num - 1, ord(letter) - 65
    level = "Floor 1" if b.n_storeys > 1 else "Roof"
    Ic_x = b.col_b * b.col_D ** 3 / 12
    Ic_y = b.col_D * b.col_b ** 3 / 12
    h = b.floor_height * 1000
    res = {}
    for bl in lines:
        if bl.level != level:
            continue
        if bl.direction == "X" and bl.grid == letter:
            node, Ic, key = i, Ic_x, "Mux"   # X-beams bend the column about its major axis (D along X)
        elif bl.direction == "Y" and bl.grid == str(num):
            node, Ic, key = j, Ic_y, "Muy"
        else:
            continue
        spans = bl.spans
        Ib = bl.bw * bl.D ** 3 / 12
        fem = []
        for s in (node - 1, node):
            if 0 <= s < len(spans):
                L = spans[s]
                full = GAMMA_F * (bl.wd[s] + bl.wl[s]) * L ** 2 / 12
                dead = GAMMA_F * bl.wd[s] * L ** 2 / 12
                fem.append((full, dead, L))
            else:
                fem.append((0.0, 0.0, None))
        (fl, dl_, Ll), (fr, dr, Lr) = fem
        unb = max(abs(fl - dr), abs(fr - dl_))
        Kc = Ic / h
        Kb = sum(Ib / (L * 1000) for L in (Ll, Lr) if L)
        share = Kc / (2 * Kc + Kb)
        res[key] = unb * share
    return res.get("Mux", 0.0), res.get("Muy", 0.0)


# ==========================================================================
# 4. ISOLATED FOOTINGS
# ==========================================================================
def design_footing(b: Building, col: dict) -> dict:
    P = col["P_service"]
    Pu = col["Pu"]
    a, c = b.col_b / 1000, b.col_D / 1000
    fck, fy = b.fck, b.fy
    steps = [f"### Footing F-{col['column']} (under {col['type'].lower()} column)",
             f"Service load P = {P:.1f} kN; SBC = {b.sbc:.0f} kN/m²"]
    A_req = 1.1 * P / b.sbc
    delta = c - a
    B = (-delta + math.sqrt(delta ** 2 + 4 * A_req)) / 2
    B = math.ceil(B * 10) / 10
    L = round(B + delta, 2)
    L = math.ceil(L * 10) / 10
    steps.append(f"Area required = 1.1·P / SBC = {A_req:.2f} m² (10% for self weight and soil) → "
                 f"equal projections: **B × L = {B:.2f} × {L:.2f} m** ({B*L:.2f} m²)")
    qu = Pu / (B * L)
    steps.append(f"Net factored soil pressure qu = Pu/(B·L) = {Pu:.1f}/{B*L:.2f} = **{qu:.1f} kN/m²**")
    proj = (L - c) / 2          # same in both directions (equal projections)
    Mu = qu * B * proj ** 2 / 2     # about long face, full width B
    Rl = code.R_lim(fck, fy)
    d_bend = math.sqrt(Mu * 1e6 / (Rl * B * 1000))
    steps.append(f"Projection beyond column face = {proj:.3f} m; Mu at column face = qu·B·p²/2 = **{Mu:.1f} kN·m**; "
                 f"d for bending = {d_bend:.0f} mm")
    ks = min(0.5 + a / c, 1.0)
    tcp = ks * 0.25 * math.sqrt(fck)
    d = max(250, math.ceil(d_bend / 25) * 25)
    for _ in range(80):
        dm = d / 1000
        # punching (two-way) shear at d/2 from face
        b0 = 2 * ((a + dm) + (c + dm))
        Vp = qu * (B * L - (a + dm) * (c + dm))
        tvp = Vp * 1e3 / (b0 * 1000 * d)
        # one-way shear at d from face
        Ast_b = max(code.ast_required(Mu, B * 1000, d, fck, fy), 0.0012 * B * 1000 * (d + 60))
        pt = 100 * Ast_b / (B * 1000 * d)
        tc = code.tau_c(pt, fck)
        V1 = qu * B * max(proj - dm, 0)
        tv1 = V1 * 1e3 / (B * 1000 * d)
        if tvp <= tcp and tv1 <= tc:
            break
        d += 25
    steps.append(f"Punching shear at d/2 (Cl. 31.6): b₀ = {b0:.2f} m, Vu = {Vp:.1f} kN, τv = {tvp:.3f} ≤ "
                 f"ks·0.25√fck = {tcp:.3f} N/mm² ✅")
    steps.append(f"One-way shear at d (Cl. 34.2.4.1): Vu = {V1:.1f} kN, τv = {tv1:.3f} ≤ τc = {tc:.3f} N/mm² ✅")
    phi = 12
    Dtot = d + b.clear_cover_footing + phi
    Dtot = math.ceil(Dtot / 25) * 25
    steps.append(f"Effective depth adopted d = **{d} mm** → overall depth D = d + cover + φ ≈ **{Dtot} mm**")
    Ast = max(code.ast_required(Mu, B * 1000, d, fck, fy), 0.0012 * B * 1000 * Dtot)
    n = math.ceil(Ast / code.bar_area(phi))
    spacing = math.floor((B * 1000 - 2 * b.clear_cover_footing) / max(n - 1, 1) / 10) * 10
    spacing = min(spacing, 300)
    n = math.floor((B * 1000 - 2 * b.clear_cover_footing) / spacing) + 1
    steps.append(f"Steel each way: Ast = {Ast:.0f} mm² (min 0.12%) → **{phi}φ @ {spacing} mm c/c** both ways "
                 f"({n} bars across)")
    Ld = code.dev_length(phi, fy, fck)
    avail = proj * 1000 - b.clear_cover_footing
    ok_ld = avail >= Ld
    steps.append(f"Development length Ld = φ·0.87fy/(4τbd) = {Ld:.0f} mm; available = {avail:.0f} mm "
                 + ("✅" if ok_ld else "❌ provide bends/hooks at bar ends"))
    status = "OK" if ok_ld else "CHECK"
    return {"footing": f"F-{col['column']}", "column": col["column"], "B": B, "L": L, "D": Dtot, "d": d,
            "qu": qu, "Mu": Mu, "bars": f"{phi}φ @ {spacing} both ways", "phi": phi, "spacing": spacing,
            "n_bars_each_way": n, "status": status, "steps": steps}
