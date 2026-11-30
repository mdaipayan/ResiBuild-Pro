"""RCC staircase: geometry (NBC 2016 Part 3 / 4) + waist-slab design (IS 456:2000 Cl. 33).

Types
  * Dog-legged   — two flights side by side, half landing between them (most common in houses)
  * Straight     — one flight (with an optional mid landing if there are too many risers)

Structural model (IS 456 Cl. 33.1 effective span, flight spans along its length)
  (a) "Beams at top and bottom of the flight"           L = going + one bearing
  (b) "Flight spans onto landings that span sideways"  L = going + at each end min(landing/2, 1.0 m)
  (c) "Flight + landings act as one slab"               L = going + landing at each end (c/c of supports)
Loads per m² of plan: waist (inclined) + steps + finish + imposed (IS 875-2: 3.0 kN/m² for stairs in
houses), factor 1.5. Simply supported (conservative; continuity steel at supports is still detailed).
Depth by deflection (Cl. 23.2.1, basic l/d = 20 for simply supported), shear (Cl. 40.2 with k for slabs).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from . import is456 as code

SUPPORTS = {
    "a": "(a) Beams at top and bottom of the flight",
    "b": "(b) Flight spans onto landings that span sideways",
    "c": "(c) Flight + landings act as one slab (supported at landing ends)",
}
KINDS = ["Dog-legged (2 flights)", "Straight (1 flight)"]


@dataclass
class StairInput:
    kind: str = KINDS[0]
    H: float = 3.35                 # floor-to-floor height, m
    width: float = 1.0              # clear width of one flight, m
    riser_max: float = 0.175        # target maximum riser, m (NBC residential limit 0.19)
    tread: float = 0.25             # tread (going of one step), m
    landing: float = 1.0            # landing width (along the flight direction), m
    gap: float = 0.10               # gap between the two flights (dog-legged), m
    support: str = "c"
    bearing: float = 0.23           # wall / beam width at supports, m
    fck: float = 25.0
    fy: float = 500.0
    finish: float = 1.0             # kN/m² of plan
    live: float = 3.0               # kN/m² (IS 875-2, stairs in residential buildings)
    cover: float = 20.0             # mm
    # code limits (editable)
    lim_riser: float = 0.19
    lim_tread: float = 0.25
    lim_width: float = 0.90
    lim_risers_flight: int = 15
    lim_headroom: float = 2.2


def geometry(s: StairInput) -> dict:
    N = max(2, math.ceil(s.H / s.riser_max - 1e-9))
    R = s.H / N
    if s.kind.startswith("Dog"):
        n1 = math.ceil(N / 2)
        flights = [n1, N - n1]
    else:
        flights = [N] if N <= s.lim_risers_flight else [math.ceil(N / 2), N - math.ceil(N / 2)]
    T = s.tread
    goings = [(n - 1) * T for n in flights]
    blondel = 2 * R + T
    if s.kind.startswith("Dog"):
        length = max(goings) + 2 * s.landing          # floor landing + half landing
        breadth = 2 * s.width + s.gap
    else:
        length = sum(goings) + (s.landing if len(flights) > 1 else 0) + s.landing
        breadth = s.width
    theta = math.degrees(math.atan2(R, T))
    checks = [
        ("Riser ≤ limit", f"{R * 1000:.0f} mm ≤ {s.lim_riser * 1000:.0f} mm", R <= s.lim_riser + 1e-9),
        ("Tread ≥ limit", f"{T * 1000:.0f} mm ≥ {s.lim_tread * 1000:.0f} mm", T >= s.lim_tread - 1e-9),
        ("Comfort 2R + T = 550–700 mm", f"{blondel * 1000:.0f} mm", 0.55 <= blondel <= 0.70),
        ("Width ≥ limit", f"{s.width:.2f} m ≥ {s.lim_width:.2f} m", s.width >= s.lim_width - 1e-9),
        ("Risers per flight ≤ limit", f"{max(flights)} ≤ {s.lim_risers_flight}",
         max(flights) <= s.lim_risers_flight),
        ("Landing ≥ flight width", f"{s.landing:.2f} m ≥ {s.width:.2f} m", s.landing >= s.width - 1e-9),
        ("Slope 25°–40°", f"{theta:.1f}°", 25 <= theta <= 40),
    ]
    return {"N": N, "R": R, "T": T, "flights": flights, "goings": goings, "blondel": blondel, "theta": theta,
            "length": length, "breadth": breadth, "checks": checks}


def _max_moment(L, segs):
    """Simply supported beam with piecewise UDL segs [(x0, x1, w)] → (Mmax, R_left, R_right)."""
    W = sum((b - a) * w for a, b, w in segs)
    Mo = sum((b - a) * w * (a + b) / 2 for a, b, w in segs)
    Rb = Mo / L
    Ra = W - Rb
    xs = np.linspace(0, L, 801)
    M = []
    for x in xs:
        m = Ra * x
        for a, b, w in segs:
            if x > a:
                l_ = min(x, b) - a
                m -= w * l_ * (x - (a + min(x, b)) / 2)
        M.append(m)
    return float(max(M)), Ra, Rb


def design(s: StairInput) -> dict:
    g = geometry(s)
    R, T = g["R"], g["T"]
    going = max(g["goings"])
    land = s.landing
    if s.support == "a":
        L = going + s.bearing
        land_l = land_r = 0.0
    elif s.support == "b":
        land_l = land_r = min(land / 2, 1.0)
        L = going + land_l + land_r
    else:
        land_l = land_r = land
        L = going + land_l + land_r + s.bearing
    steps = [f"**Geometry:** H = {s.H:.2f} m → N = ⌈H / {s.riser_max * 1000:.0f} mm⌉ = {g['N']} risers, "
             f"R = {R * 1000:.1f} mm; tread T = {T * 1000:.0f} mm; flights {g['flights']} risers; "
             f"longest going = (n − 1)·T = {going:.2f} m; slope θ = {g['theta']:.1f}°",
             f"**Effective span (IS 456 Cl. 33.1 {s.support}):** L = {L:.2f} m"]
    secant = math.sqrt(R ** 2 + T ** 2) / T
    best = None
    t = max(100.0, math.ceil(L * 1000 / 25 / 10) * 10)
    while t <= 300:
        d = t - s.cover - 6
        w_waist = 25 * t / 1000 * secant
        w_steps = 25 * R / 2
        wf = 1.5 * (w_waist + w_steps + s.finish + s.live)
        wl = 1.5 * (25 * t / 1000 + s.finish + s.live)
        if s.support == "c":
            segs = [(0, land_l + s.bearing / 2, wl), (land_l + s.bearing / 2, land_l + s.bearing / 2 + going, wf),
                    (land_l + s.bearing / 2 + going, L, wl)]
        else:
            segs = [(0, L, wf)]
        Mu, Ra, Rb = _max_moment(L, segs)
        Mlim = code.R_lim(s.fck, s.fy) * 1000 * d ** 2 / 1e6
        if Mu > Mlim:
            t += 10
            continue
        Ast = code.ast_required(Mu, 1000, d, s.fck, s.fy)
        Ast_min = 0.0012 * 1000 * t
        Ast_d = max(Ast, Ast_min)
        phi, sp = None, None
        for ph in (10, 12, 16):
            s_ = math.floor(code.bar_area(ph) * 1000 / Ast_d / 10) * 10
            s_ = min(s_, math.floor(min(3 * d, 300) / 10) * 10)
            if s_ >= 100:
                phi, sp = ph, s_
                break
        if phi is None:
            t += 10
            continue
        Ast_p = code.bar_area(phi) * 1000 / sp
        pt = 100 * Ast_p / (1000 * d)
        fs = 0.58 * s.fy * Ast_d / Ast_p
        mf = code.mod_factor_tension(fs, pt)
        allow = 20 * mf
        ratio = L * 1000 / d
        Vu = max(Ra, Rb)
        tv = Vu * 1e3 / (1000 * d)
        tc = code.slab_shear_k(t) * code.tau_c(pt, s.fck)
        ok = ratio <= allow and tv <= tc
        best = dict(t=t, d=d, wf=wf, wl=wl, w_waist=w_waist, w_steps=w_steps, Mu=Mu, Mlim=Mlim, Ast=Ast,
                    Ast_min=Ast_min, phi=phi, sp=sp, Ast_p=Ast_p, pt=pt, fs=fs, mf=mf, allow=allow, ratio=ratio,
                    Vu=Vu, tv=tv, tc=tc, ok=ok, segs=segs)
        if ok:
            break
        t += 10
    if best is None:
        return {"geom": g, "L": L, "status": "REVISE", "steps": steps + ["❌ No waist up to 300 mm works — "
                                                                       "shorten the span (add a landing beam)."]}
    b = best
    # distribution steel 0.12 %
    Ad = 0.0012 * 1000 * b["t"]
    dphi = 8
    dsp = min(math.floor(code.bar_area(dphi) * 1000 / Ad / 10) * 10, math.floor(min(5 * b["d"], 450) / 10) * 10)
    Ld = code.dev_length(b["phi"], s.fy, s.fck)
    steps += [
        f"**Waist** t = {b['t']:.0f} mm (d = {b['d']:.0f} mm)",
        f"Flight load (per m² of plan): waist 25 × {b['t'] / 1000:.3f} × √(R²+T²)/T = {b['w_waist']:.2f}; "
        f"steps 25 × R/2 = {b['w_steps']:.2f}; finish {s.finish:.1f}; imposed {s.live:.1f} → "
        f"wu = 1.5 × Σ = **{b['wf']:.2f} kN/m²**" + (f"; landing wu = {b['wl']:.2f} kN/m²" if s.support == "c" else ""),
        f"Mu (per m width) = **{b['Mu']:.1f} kN·m** ≤ Mu,lim = {b['Mlim']:.1f} kN·m",
        f"Ast required = {b['Ast']:.0f} mm²/m (min 0.12 % = {b['Ast_min']:.0f}) → **{b['phi']} mm @ {b['sp']} c/c** "
        f"({b['Ast_p']:.0f} mm²/m)",
        f"Deflection (Cl. 23.2.1): pt = {b['pt']:.2f} %, fs = {b['fs']:.0f} N/mm², MF = {b['mf']:.2f} → "
        f"allowed L/d = 20 × {b['mf']:.2f} = {b['allow']:.1f}; actual {b['ratio']:.1f} "
        + ("✅" if b["ratio"] <= b["allow"] else "❌"),
        f"Shear: Vu = {b['Vu']:.1f} kN/m, τv = {b['tv']:.3f} ≤ k·τc = {b['tc']:.3f} N/mm² "
        + ("✅" if b["tv"] <= b["tc"] else "❌"),
        f"Distribution: 0.12 % = {Ad:.0f} mm²/m → **8 mm @ {dsp} c/c**",
        f"Anchorage: main bars extend Ld = {Ld:.0f} mm beyond the kink / into the support; provide top bars "
        f"{b['phi']} mm @ {2 * b['sp']} c/c over each support (0.3 L) for partial fixity.",
    ]
    # quantities (per flight + landings)
    nfl = len(g["flights"])
    inc = sum(g["goings"]) * secant
    conc = (inc * s.width * b["t"] / 1000 + sum(n - 1 for n in g["flights"]) * 0.5 * R * T * s.width
            + (2 if s.kind.startswith("Dog") else nfl) * s.landing * (g["breadth"] if s.kind.startswith("Dog")
                                                                     else s.width) * b["t"] / 1000)
    bar_len_main = (inc / nfl + 2 * s.landing + 2 * Ld / 1000) * (s.width * 1000 / b["sp"] + 1) * nfl
    bar_len_dist = (s.width + 0.1) * ((inc + 2 * s.landing * nfl) * 1000 / dsp + 1)
    steel = bar_len_main * b["phi"] ** 2 / 162.2 + bar_len_dist * 64 / 162.2
    steel *= 1.25                                   # top bars over supports + laps
    return {"geom": g, "L": L, "t": b["t"], "d": b["d"], "main": (b["phi"], b["sp"]), "dist": (8, dsp),
            "Mu": b["Mu"], "Vu": b["Vu"], "ratio": b["ratio"], "allow": b["allow"], "tv": b["tv"], "tc": b["tc"],
            "status": "OK" if b["ok"] and all(c[2] for c in g["checks"]) else "REVISE",
            "structural_ok": b["ok"], "steps": steps, "concrete": conc, "steel": steel, "Ld": Ld,
            "landing_l": land_l, "landing_r": land_r}


# ---------------------------------------------------------------- drawings
def section_png(s: StairInput, r: dict) -> bytes:
    """Longitudinal section of the (first) flight with waist, steps and reinforcement."""
    import io
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Polygon
    g = r["geom"]
    R, T, n = g["R"], g["T"], g["flights"][0]
    t = r["t"] / 1000
    land = s.landing
    th = math.atan2(R, T)
    tv = t / math.cos(th)                              # vertical thickness of waist
    fig, ax = plt.subplots(figsize=(9, 4.6))
    # steps polygon (top surface)
    pts = [(-land, 0.0), (0.0, 0.0)]
    x, y = 0.0, 0.0
    for k in range(n - 1):
        y += R
        pts.append((x, y))
        x += T
        pts.append((x, y))
    y += R
    pts.append((x, y))
    pts.append((x + land, y))
    top_y = y
    # inclined soffit: parallel to the nosing line, through (0, R - tv)
    X0 = (-t - R + tv) * T / R                         # meets the bottom landing soffit
    X1 = (top_y - t - R + tv) * T / R                  # meets the top landing soffit
    poly = pts + [(x + land, top_y - t), (X1, top_y - t), (X0, -t), (-land, -t)]
    ax.add_patch(Polygon(poly, closed=True, fc="#CFD8DC", ec="#37474F", lw=1.2))
    # main bars along soffit (cover)
    c = (s.cover + 6) / 1000
    cv = c / math.cos(th)
    bx = [-land + 0.05, X0 + cv * T / R * 0, X1, x + land - 0.05]
    by = [-t + c, -t + c, top_y - t + c, top_y - t + c]
    bx[1] = (-t + c - R + tv - cv) * T / R             # kink points shifted by the cover
    bx[2] = (top_y - t + c - R + tv - cv) * T / R
    ax.plot(bx, by, color="#C62828", lw=2.2, label=f"Main {r['main'][0]} mm @ {r['main'][1]} c/c")
    # top bars at supports
    ax.plot([-land + 0.05, 0.35], [-c, -c], color="#1565C0", lw=1.6)
    ax.plot([x + land - 0.05, x - 0.35], [top_y - c, top_y - c], color="#1565C0", lw=1.6,
            label=f"Top bars {r['main'][0]} mm @ {2 * r['main'][1]} c/c (0.3 L)")
    # distribution dots
    for k in np.linspace(0.1, 0.9, 9):
        px = x * k
        py = R - tv + cv + (R / T) * px + 0.015
        ax.plot(px, py, "o", color="#2E7D32", ms=3)
    ax.plot([], [], "o", color="#2E7D32", ms=3, label=f"Distribution 8 mm @ {r['dist'][1]} c/c")
    ax.annotate(f"waist t = {r['t']:.0f} mm", xy=(x * 0.5, (top_y + R) / 2 - tv / 2), xytext=(x * 0.55, -0.45),
                arrowprops=dict(arrowstyle="->", color="#455A64"), fontsize=9, color="#263238")
    ax.text(x / 2, top_y + 0.15, f"{n} risers × {R * 1000:.0f} mm, {n - 1} treads × {T * 1000:.0f} mm "
            f"(going {g['goings'][0]:.2f} m)", ha="center", fontsize=9)
    ax.text(-land / 2, 0.06, "landing", ha="center", fontsize=8, color="#455A64")
    ax.text(x + land / 2, top_y + 0.06, "landing", ha="center", fontsize=8, color="#455A64")
    ax.set_aspect("equal")
    ax.set_xlim(-land - 0.2, x + land + 0.2)
    ax.set_ylim(-0.95, top_y + 0.45)
    ax.axis("off")
    ax.legend(loc="lower right", fontsize=8, frameon=False)
    ax.annotate("bottom kink: CROSS the bars,\neach extended Ld = %d mm\n(never bend round the inside corner)"
                % round(r["Ld"]), xy=(X0, -t), xytext=(-land - 0.1, -0.62), fontsize=7.5, color="#B71C1C",
                arrowprops=dict(arrowstyle="->", color="#B71C1C", lw=0.8))
    buf = io.BytesIO()
    fig.tight_layout()
    fig.savefig(buf, dpi=150)
    plt.close(fig)
    return buf.getvalue()


def plan_png(s: StairInput, r: dict) -> bytes:
    import io
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    g = r["geom"]
    T = g["T"]
    fig, ax = plt.subplots(figsize=(5.2, 5.2))
    if s.kind.startswith("Dog"):
        n1, n2 = g["flights"]
        L1, L2 = g["goings"]
        # flight 1 (left, going up), landing on top, flight 2 (right, coming back)
        ax.add_patch(Rectangle((0, 0), s.width, s.landing, fc="#ECEFF1", ec="#37474F"))
        ax.add_patch(Rectangle((0, s.landing), s.width, L1, fc="#FFF3E0", ec="#37474F"))
        ax.add_patch(Rectangle((s.width + s.gap, s.landing + L1 - L2), s.width, L2, fc="#E3F2FD", ec="#37474F"))
        ax.add_patch(Rectangle((0, s.landing + max(L1, L2)), 2 * s.width + s.gap, s.landing, fc="#ECEFF1",
                               ec="#37474F"))
        for k in range(1, n1 - 1 + 1):
            ax.plot([0, s.width], [s.landing + k * T] * 2, color="#8D6E63", lw=0.8)
        for k in range(1, n2):
            yy = s.landing + L1 - L2 + k * T
            ax.plot([s.width + s.gap, 2 * s.width + s.gap], [yy] * 2, color="#8D6E63", lw=0.8)
        ax.annotate("", xy=(s.width / 2, s.landing + L1 - 0.1), xytext=(s.width / 2, s.landing + 0.1),
                    arrowprops=dict(arrowstyle="->", lw=1.4, color="#C62828"))
        ax.annotate("", xy=(1.5 * s.width + s.gap, s.landing + L1 - L2 + 0.1),
                    xytext=(1.5 * s.width + s.gap, s.landing + L1 - 0.1),
                    arrowprops=dict(arrowstyle="->", lw=1.4, color="#C62828"))
        ax.text(s.width / 2, s.landing / 2, "floor landing", ha="center", va="center", fontsize=8)
        ax.text(s.width + s.gap / 2, s.landing + max(L1, L2) + s.landing / 2, "half landing", ha="center",
                va="center", fontsize=8)
        ax.text(s.width / 2, s.landing + L1 / 2, f"UP\n{n1} R", ha="center", va="center", fontsize=8,
                color="#BF360C")
        ax.text(1.5 * s.width + s.gap, s.landing + L1 - L2 / 2, f"UP\n{n2} R", ha="center", va="center",
                fontsize=8, color="#0D47A1")
        ax.text(1.5 * s.width + s.gap, s.landing + L1 - L2 - 0.3, "to floor above", ha="center", va="center",
                fontsize=7.5, color="#0D47A1")
        W_, H_ = 2 * s.width + s.gap, 2 * s.landing + max(L1, L2)
    else:
        L1 = sum(g["goings"])
        ax.add_patch(Rectangle((0, 0), s.width, s.landing, fc="#ECEFF1", ec="#37474F"))
        ax.add_patch(Rectangle((0, s.landing), s.width, L1, fc="#FFF3E0", ec="#37474F"))
        for k in range(1, int(round(L1 / T))):
            ax.plot([0, s.width], [s.landing + k * T] * 2, color="#8D6E63", lw=0.8)
        ax.annotate("", xy=(s.width / 2, s.landing + L1 - 0.1), xytext=(s.width / 2, s.landing + 0.1),
                    arrowprops=dict(arrowstyle="->", lw=1.4, color="#C62828"))
        W_, H_ = s.width, s.landing + L1
    ax.text(W_ / 2, -0.25, f"{W_:.2f} m", ha="center", fontsize=9)
    ax.text(-0.25, H_ / 2, f"{H_:.2f} m", va="center", rotation=90, fontsize=9)
    ax.set_aspect("equal")
    ax.set_xlim(-0.5, W_ + 0.3)
    ax.set_ylim(-0.5, H_ + 0.3)
    ax.axis("off")
    buf = io.BytesIO()
    fig.tight_layout()
    fig.savefig(buf, dpi=150)
    plt.close(fig)
    return buf.getvalue()
