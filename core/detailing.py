"""Reinforcement detailing and bar bending schedule (BBS) for beams and slabs.

Rules used (numbers only — no code text is reproduced):
  * Cutting lengths are computed from the real bar geometry: centre-line length,
    internal bend radius r = k·φ (k = 4 for HYSD bars, 6 above 25 mm — SP 34
    Table 4.1, IS 2502 Fig. 1), 135° hooks on links with extension max(8φ, 75 mm)
    (IS 2502 cl. 3.3, IS 13920 Amd 1/2). The IS 2502 table formula is shown beside
    it as a cross-check, and the scheduled length is rounded up to the next 25 mm
    (IS 2502 cl. 5.1.1) with the Table XI tolerance.
  * Beams: simplified curtailment of SP 34 Fig. 8.15 (continuous) / 8.16 (simply
    supported): two continuous bars top and bottom, extra bottom bars stop at
    0.10 L (end support) / 0.15 L (interior support), extra top bars run 0.25 L
    from the support centre and not less than Ld from the face.
    End anchorage: Ld (top) and Ld/3 (bottom) beyond the inner face for gravity
    design; Ld + 10φ for ductile frames (IS 13920 cl. 6.2.5). 90° bend counted
    as 8φ (IS 456 cl. 26.2.2.1).
    Laps: max(Ld, 30φ), ×1.4 for top bars with cover < 2φ (IS 456 cl. 26.2.5.1);
    ductile frames lap only in the middle half of a span, links ≤ 150 mm over
    the lap, not more than half of the bars at one section (IS 13920 cl. 6.2.6.1).
    Ductile checks: bottom steel at a face ≥ ½ top steel, any face ≥ ¼ of the
    largest top steel (IS 13920 cl. 6.2.3, 6.2.4).
  * Slabs: SP 34 cl. 9.4 / IS 456 Annex D — bottom bars full span into supports,
    top bars at continuous edges 0.15 l (alternate bars 0.30 l) from the face,
    top bars at discontinuous edges 50 % of mid-span steel for 0.10 l,
    corner torsion mesh 0.2 lx with 75 % of the largest mid-span steel (50 % at a
    corner with one continuous edge).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from core import is456 as code

STOCK = 12000.0          # mm, market length of bars
K_HYSD = 4               # internal bend radius = 4φ (SP 34 Table 4.1, deformed bars)
K_LINK = 2               # links bent round a main bar: 2φ is normal practice for 8/10 mm links


def unit_wt(phi: float) -> float:
    """kg per metre = φ²/162."""
    return phi * phi / 162.0


# ------------------------------------------------------------------ geometry
def k_main(phi: float) -> float:
    """Internal bend radius factor for HYSD/cold-worked bars: 4, raised to 6 above 25 mm (IS 2502 Fig. 1)."""
    return 6 if phi > 25 else K_HYSD


def bend_deduction(phi: float, angle_deg: float = 90, k: float | None = None) -> float:
    """Outside dimensions minus true centre-line length for one bend (mm)."""
    k = k_main(phi) if k is None else k
    r = k * phi
    th = math.radians(angle_deg)
    # two outside tangent lengths replaced by the arc on the centre line
    return 2 * (r + phi) * math.tan(th / 2) - th * (r + phi / 2)


def hook135(phi: float, k: float = K_LINK) -> float:
    """Extra length for one 135° hook beyond the corner (centre line)."""
    r = k * phi
    ext = max(8 * phi, 75.0)
    return math.radians(135) * (r + phi / 2) - (r + phi) + ext


def cl_straight(a: float) -> float:
    return a


def cl_L(a: float, b: float, phi: float) -> float:
    """L-bar, outside dimensions a (run) and b (leg)."""
    return a + b - bend_deduction(phi)


def cl_U(a: float, b: float, c: float, phi: float) -> float:
    """Bar with legs at both ends: b + a + c outside, two 90° bends."""
    return a + b + c - 2 * bend_deduction(phi)


def cl_link(A: float, B: float, phi: float, ext: float | None = None) -> float:
    """Closed rectangular link, outside dimensions A × B, 135° hooks at one corner.

    Centre line: four straight sides between bends, three 90° corners and the
    hooked corner made by two 135° hooks.
    """
    r = K_LINK * phi
    straight = 2 * (A + B) - 8 * (r + phi)
    corners = 3 * (math.pi / 2) * (r + phi / 2)
    ext = max(8 * phi, 75.0) if ext is None else ext
    hooks = 2 * (math.radians(135) * (r + phi / 2) + ext)
    return straight + corners + hooks


def is2502_formula(shape: str, dims: dict, phi: float) -> float:
    """IS 2502 Tables III–VIII (approximate centre-line length), as a cross-check.

    90° bend: deduct ½R + d (R = k·d).  Closed link with 135° hooks (Table VIII, ref. A):
    2(A + E) + 24d on inside dimensions, i.e. 8d hook legs — plus the extra leg needed when
    IS 13920's 75 mm minimum is larger than 8d.
    """
    ded = (k_main(phi) / 2 + 1) * phi
    if shape == "A":
        return dims["A"]
    if shape == "L":
        return dims["A"] + dims["B"] - ded
    if shape == "U":
        return dims["A"] + dims["B"] + dims["C"] - 2 * ded
    if shape == "LINK":
        Ai, Ei = dims["A"] - 2 * phi, dims["B"] - 2 * phi
        return 2 * (Ai + Ei) + 24 * phi + 2 * max(0.0, 75 - 8 * phi)
    if shape == "CHAIR":
        return 2 * dims["A"] + 2 * dims["B"] + dims["C"] - 4 * ded
    if shape == "TIE":     # inside length + 12d per 135° hook (half of Table VIII ref. A allowance)
        return dims["A"] - 2 * phi + 24 * phi + 2 * max(0.0, 75 - 8 * phi)
    return float("nan")


def round_up_25(x: float) -> float:
    """IS 2502 cl. 5.1.1: cutting length to the next greater whole 25 mm."""
    return math.ceil(x / 25 - 1e-9) * 25


def tolerance(shape: str, length: float) -> str:
    """IS 2502 Table XI bending / cutting tolerance (mm)."""
    if shape == "A":
        return "±25"
    for lim, t in ((750, "+3 / −5"), (1500, "+5 / −10"), (2500, "+6 / −15")):
        if length <= lim:
            return t
    return "+7 / −25"


SHAPES = {
    "A": "Straight",
    "L": "L-bar (one 90° bend)",
    "U": "Bar with 90° bends at both ends",
    "LINK": "Closed link, 135° hooks",
    "CHAIR": "Chair",
    "TIE": "Cross-tie, 135° hooks both ends",
}


def cutting_length(shape: str, dims: dict, phi: float) -> float:
    if shape == "A":
        return cl_straight(dims["A"])
    if shape == "L":
        return cl_L(dims["A"], dims["B"], phi)
    if shape == "U":
        return cl_U(dims["A"], dims["B"], dims["C"], phi)
    if shape == "LINK":
        return cl_link(dims["A"], dims["B"], phi)
    if shape == "CHAIR":   # two feet A, two legs B, top C, four 90° bends
        return 2 * dims["A"] + 2 * dims["B"] + dims["C"] - 4 * bend_deduction(phi)
    if shape == "TIE":     # straight A (outside) with a 135° hook at each end
        r = K_LINK * phi
        return dims["A"] - 2 * (r + phi) + 2 * (math.radians(135) * (r + phi / 2) + max(8 * phi, 75.0))
    raise ValueError(shape)


# ------------------------------------------------------------------ schedule rows
@dataclass
class Bar:
    member: str
    mark: str
    position: str
    phi: int
    shape: str
    dims: dict
    n_per: int
    n_mem: int = 1
    remark: str = ""
    kind: str = "beam"           # beam | slab | link | chair
    draw: dict = field(default_factory=dict)   # drawing data (x0, x1, y, etc.)

    @property
    def length_exact(self) -> float:     # mm, true centre line
        return cutting_length(self.shape, self.dims, self.phi)

    @property
    def length(self) -> float:           # mm, as scheduled (IS 2502 cl. 5.1.1)
        return round_up_25(self.length_exact)

    @property
    def length_is2502(self) -> float:
        return is2502_formula(self.shape, self.dims, self.phi)

    @property
    def n_total(self) -> int:
        return self.n_per * self.n_mem

    @property
    def total_m(self) -> float:
        return self.length * self.n_total / 1000

    @property
    def kg(self) -> float:
        return self.total_m * unit_wt(self.phi)

    def row(self) -> dict:
        d = {k: round(v) for k, v in self.dims.items()}
        return {"Member": self.member, "Bar mark": self.mark, "Position": self.position,
                "φ (mm)": self.phi, "Shape": self.shape,
                "A": d.get("A"), "B": d.get("B"), "C": d.get("C"),
                "No./member": self.n_per, "Members": self.n_mem, "Total no.": self.n_total,
                "Exact length (mm)": round(self.length_exact),
                "IS 2502 formula (mm)": round(self.length_is2502),
                "Cutting length (mm)": round(self.length),
                "Tolerance (mm)": tolerance(self.shape, self.length_exact),
                "Total length (m)": round(self.total_m, 2), "Weight (kg)": round(self.kg, 2),
                "Remarks": self.remark}


def parse_group(txt: str):
    """'3-12φ' → (3, 12); '2-12φ + 1-16φ' → [(2,12),(1,16)] as list."""
    return [(int(n), int(p)) for n, p in re.findall(r"(\d+)\s*-\s*(\d+)\s*φ", str(txt))]


def parse_links(txt: str):
    """'2L-8φ @ 70 (2d at ends) / 200 (middle)' → (legs, φ, s_end, s_mid)."""
    m = re.search(r"(\d+)L-(\d+)φ\s*@\s*(\d+)", txt)
    legs, phi, s1 = (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (2, 8, 150)
    m2 = re.search(r"/\s*(\d+)", txt)
    s2 = int(m2.group(1)) if m2 else s1
    return legs, phi, s1, s2


def lap_length(phi, fy, fck, top=False, cover=25):
    Ld = code.dev_length(phi, fy, fck)
    lap = max(Ld, 30 * phi)
    if top and cover < 2 * phi:
        lap *= 1.4
    return math.ceil(lap / 10) * 10


# ------------------------------------------------------------------ beams
def _support_widths(b, line, n_sup):
    """Column size along the beam (same convention as the beam design page)."""
    c = b.col_D if getattr(line, "direction", "X") == "X" else b.col_b
    return [c] * n_sup


def detail_beam(b, bm: dict, ductile: bool, n_members: int = 1, prefix: str = "") -> dict:
    """Bars, links and checks for one continuous beam line (all spans)."""
    line = bm["line"]
    spans = [s * 1000 for s in line.spans]
    ns = len(spans)
    X = [0.0]
    for s in spans:
        X.append(X[-1] + s)
    c = _support_widths(b, line, ns + 1)
    bw, D = line.bw, line.D
    cov = b.clear_cover_beam
    end_cov = max(cov, 40)
    fy, fck = b.fy, b.fck
    x0, x1 = X[0] - c[0] / 2 + end_cov, X[-1] + c[-1] / 2 - end_cov
    rows: list[Bar] = []
    notes: list[str] = []
    name = (prefix + line.name).strip()
    mk = iter(f"{prefix}B{i}" for i in range(1, 99))

    def area(n, p):
        return n * code.bar_area(p)

    sp = bm["spans"]
    bot = [parse_group(s["bottom"]["bars"]) or [(2, 12)] for s in sp]
    tl = [parse_group(s["top_left"]["bars"]) or [(2, 12)] for s in sp]
    tr = [parse_group(s["top_right"]["bars"]) or [(2, 12)] for s in sp]
    stir = [parse_links(s["shear"]["stirrups"]) for s in sp]
    link_phi = max(st[1] for st in stir)
    eff_d = D - cov - link_phi

    # ---- continuous bars (2 top + 2 bottom over the whole line)
    phi_b = min(g[0][1] for g in bot)
    phi_t = min(min(g[0][1] for g in tl), min(g[0][1] for g in tr))
    hang = parse_group(sp[0].get("hanger", ""))
    if hang:
        phi_t = max(phi_t, hang[0][1])

    def leg_for(phi, need):
        """Vertical leg at an end support so that anchorage ≥ need (from inner face)."""
        straight_in = c[0] - end_cov
        leg = max(need - straight_in - 8 * phi, 12 * phi)     # 90° bend counted as 8φ
        cap = D - 2 * cov - 2 * link_phi
        if leg > cap:
            notes.append(f"⚠️ {phi} mm bars: anchorage leg {leg:.0f} mm is longer than the beam depth allows "
                         f"({cap:.0f} mm) — use a bigger column or smaller bars.")
            leg = cap
        return round(leg / 5) * 5

    def anchor_need(phi, top):
        Ld = code.dev_length(phi, fy, fck)
        if ductile:
            return Ld + 10 * phi
        return Ld if top else Ld / 3

    lap_zones = {}          # span index → total lap length inside it (for extra links)

    def run_bars(n, phi, top, label, remark):
        """Continuous bars end to end; laps where longer than stock length, staggered bar by bar."""
        leg0 = leg_for(phi, anchor_need(phi, top))
        total = x1 - x0
        lap = lap_length(phi, fy, fck, top=top, cover=cov)
        if total + 2 * leg0 <= STOCK:
            rows.append(Bar(name, next(mk), label, phi, "U", {"A": total, "B": leg0, "C": leg0}, n, n_members,
                            remark, draw={"x0": x0, "x1": x1, "top": top, "leg": leg0}))
            return area(n, phi)
        # lap centres: top bars and ductile frames in the middle half of a span;
        # gravity design bottom bars over an interior support (compression zone)
        if top or ductile:
            zones = [(X[i] + 0.25 * spans[i], X[i + 1] - 0.25 * spans[i]) for i in range(ns)]
        else:
            zones = [(x, x) for x in X[1:-1]]

        def cuts_for(avoid):
            cuts, start = [], x0
            while (x1 - start) + leg0 + (leg0 if start == x0 else 0) > STOCK:
                reach = start + STOCK - (leg0 if start == x0 else 0) - lap / 2
                ok = []
                for lo, hi in zones:
                    if lo > reach:
                        continue
                    xc = min(hi, reach)
                    # stagger: keep ≥ 1.3 × lap away from laps of the other bar (IS 456 cl. 26.2.5.1)
                    while any(abs(xc - y) < 1.3 * lap for y in avoid) and xc - 25 >= lo:
                        xc -= 25
                    if xc > start + lap and not any(abs(xc - y) < 1.3 * lap for y in avoid):
                        ok.append(xc)
                if not ok:
                    return None
                xc = max(ok)
                cuts.append(xc)
                start = xc - lap / 2
            return cuts

        groups = []
        first = cuts_for([])
        if first is None:
            notes.append(f"⚠️ {label}: no lap position fits inside a {STOCK / 1000:.0f} m bar — check manually "
                         "(longer bars or couplers).")
            first = []
        n1 = math.ceil(n / 2) if n > 1 else n
        groups.append((n1, first))
        if n - n1 > 0:
            second = cuts_for(first)
            if second is None:
                second = first
                notes.append(f"{label}: laps could not be staggered — all bars lapped at one section"
                             + (" (not allowed by IS 13920 — check)." if ductile else "."))
            groups.append((n - n1, second))
        for nb, cuts in groups:
            a = x0
            pieces = []
            for k, xc in enumerate(cuts):
                b_end = xc + lap / 2
                pieces.append(("L", {"A": b_end - a, "B": leg0}) if k == 0 else ("A", {"A": b_end - a}))
                pieces[-1] += (a, b_end)
                a = xc - lap / 2
                for si in range(ns):
                    if X[si] <= xc <= X[si + 1]:
                        lap_zones.setdefault(si, []).append((xc - lap / 2, xc + lap / 2))
            pieces.append(("L", {"A": x1 - a, "B": leg0}, a, x1) if cuts else
                          ("U", {"A": total, "B": leg0, "C": leg0}, x0, x1))
            for shape, dims, a, e in pieces:
                rows.append(Bar(name, next(mk), label, phi, shape, dims, nb, n_members, remark,
                                draw={"x0": a, "x1": e, "top": top, "leg": leg0}))
            if cuts:
                notes.append(f"{label}, {nb}-{phi}φ: lap {lap:.0f} mm centred at x = "
                             + ", ".join(f"{x / 1000:.2f} m" for x in cuts)
                             + (" — links ≤ 150 mm over the lap (IS 13920 cl. 6.2.6.1)." if ductile else "."))
        return area(n, phi)

    A_bc = run_bars(2, phi_b, False, "Bottom, continuous", "anchored at both ends")
    A_tc = run_bars(2, phi_t, True, "Top, continuous (hanger)", "anchored at both ends")

    # ---- extra bottom bars per span
    for i in range(ns):
        g = bot[i]
        Ast_req = sp[i]["bottom"]["Ast"]
        n_g, phi_g = g[0]
        extra = max(0.0, Ast_req - A_bc)
        n_x = 0 if extra <= 0 else math.ceil(extra / code.bar_area(phi_g))
        # ductile: bottom at face ≥ ½ top at face — extra bars then run into the supports
        top_face = max(sp[i]["top_left"]["Ast"], sp[i]["top_right"]["Ast"])
        into_support = ductile and A_bc < 0.5 * top_face
        if into_support:
            need = 0.5 * top_face - A_bc
            n_x = max(n_x, math.ceil(need / code.bar_area(phi_g)))
        if n_x == 0:
            continue
        L = spans[i]
        if into_support:
            Ld = code.dev_length(phi_g, fy, fck)
            a = X[i] - c[i] / 2 + (end_cov if i == 0 else -Ld + c[i])
            e = X[i + 1] + c[i + 1] / 2 - (end_cov if i == ns - 1 else -Ld + c[i + 1])
            a, e = (max(a, x0), min(e, x1))
            rmk = "into supports (IS 13920: bottom ≥ ½ top at face)"
        else:
            a = X[i] + (0.10 if i == 0 else 0.15) * L
            e = X[i + 1] - (0.10 if i == ns - 1 else 0.15) * L
            rmk = "stop 0.10L / 0.15L from supports (SP 34 Fig. 8.15)"
        rows.append(Bar(name, next(mk), f"Bottom extra, span {i + 1}", phi_g, "A", {"A": e - a}, n_x,
                        n_members, rmk, draw={"x0": a, "x1": e, "top": False, "extra": True}))

    # ---- extra top bars at each support
    for k in range(ns + 1):
        req = []
        if k > 0:
            req.append((sp[k - 1]["top_right"]["Ast"], tr[k - 1][0][1], spans[k - 1]))
        if k < ns:
            req.append((sp[k]["top_left"]["Ast"], tl[k][0][1], spans[k]))
        Ast = max(r[0] for r in req)
        phi_g = max(r[1] for r in req)
        extra = Ast - A_tc
        if extra <= 1e-6:
            continue
        n_x = math.ceil(extra / code.bar_area(phi_g))
        Ld = code.dev_length(phi_g, fy, fck)
        reach_l = max(0.25 * spans[k - 1], c[k] / 2 + Ld) if k > 0 else None
        reach_r = max(0.25 * spans[k], c[k] / 2 + Ld) if k < ns else None
        if k == 0:
            a, e = x0, X[0] + reach_r
            leg = leg_for(phi_g, anchor_need(phi_g, True))
            shape, dims = "L", {"A": e - a, "B": leg}
        elif k == ns:
            a, e = X[-1] - reach_l, x1
            leg = leg_for(phi_g, anchor_need(phi_g, True))
            shape, dims = "L", {"A": e - a, "B": leg}
        else:
            a, e = X[k] - reach_l, X[k] + reach_r
            shape, dims = "A", {"A": e - a}
        rows.append(Bar(name, next(mk), f"Top extra, support {k + 1}", phi_g, shape, dims, n_x, n_members,
                        "0.25L from support centre, ≥ Ld from face (SP 34 Fig. 8.15)",
                        draw={"x0": a, "x1": e, "top": True, "extra": True}))

    # ---- ductile face checks (IS 13920 cl. 6.2.3 / 6.2.4)
    if ductile:
        tops = [max(s["top_left"]["Ast"], s["top_right"]["Ast"]) for s in sp]
        quarter = 0.25 * max(tops)
        if min(A_bc, A_tc) < quarter:
            notes.append(f"⚠️ IS 13920 cl. 6.2.4: continuous steel {min(A_bc, A_tc):.0f} mm² is below ¼ of the "
                         f"largest top steel ({quarter:.0f} mm²) — increase the continuous bars.")
        else:
            notes.append("IS 13920 cl. 6.2.4: steel at every face ≥ ¼ of the largest top steel ✅")

    # ---- side-face bars for torsion / deep beams (IS 456 Cl. 26.5.1.3, 26.5.1.7 b)
    for i in range(ns):
        txt = sp[i].get("side_bars")
        if not txt:
            continue
        m_ = re.match(r"(\d+)-(\d+)φ", txt)
        n_f, phi_s = int(m_.group(1)), int(m_.group(2))
        Ld_s = code.dev_length(phi_s, fy, fck)
        a = max(x0, X[i] + c[i] / 2 - Ld_s)
        e = min(x1, X[i + 1] - c[i + 1] / 2 + Ld_s)
        rows.append(Bar(name, next(mk), f"Side-face bars, span {i + 1}", phi_s, "A", {"A": e - a}, 2 * n_f,
                        n_members, f"{txt}, Ld into the supports (torsion, IS 456 Cl. 26.5.1.7)",
                        draw={"x0": a, "x1": e, "top": False, "side": True}))

    # ---- links
    A_out = bw - 2 * cov
    B_out = D - 2 * cov
    phi_long_min = min(p for g in bot + tl + tr for _, p in g)
    for i in range(ns):
        legs, phi_l, s_end, s_mid = stir[i]
        if ductile:     # IS 13920 cl. 6.3.5 (Amd 1): ≤ d/4, 6φ_min, 100 mm near faces; ≤ d/2 elsewhere
            s_end = min(s_end, max(50, math.floor(min(eff_d / 4, 6 * phi_long_min, 100) / 5) * 5))
            s_mid = min(s_mid, math.floor(eff_d / 2 / 5) * 5)
        Lc = spans[i] - c[i] / 2 - c[i + 1] / 2
        first = 50
        if ductile:
            zone = 2 * eff_d
            n_end = 2 * (math.floor((zone - first) / s_end) + 1)
            mid = Lc - 2 * zone
            n_mid = max(0, math.ceil(mid / s_mid) - 1)
            txt = f"{n_end // 2} @ {s_end} each end (2d = {zone:.0f}), {n_mid} @ {s_mid} middle"
        else:
            n_mid = math.floor((Lc - 2 * first) / s_mid) + 1
            n_end = 0
            txt = f"@ {s_mid} c/c, first link 50 mm from face"
        n = n_end + n_mid
        if ductile and s_mid > 150 and lap_zones.get(i):
            iv = sorted(lap_zones[i])
            merged = [list(iv[0])]
            for a_, e_ in iv[1:]:
                if a_ <= merged[-1][1]:
                    merged[-1][1] = max(merged[-1][1], e_)
                else:
                    merged.append([a_, e_])
            Ltot = sum(e_ - a_ for a_, e_ in merged)
            add = math.ceil(Ltot / 150) - math.floor(Ltot / s_mid)
            n += add
            txt += f", +{add} at laps (≤ 150)"
        rows.append(Bar(name, next(mk), f"Links, span {i + 1}", phi_l, "LINK", {"A": A_out, "B": B_out},
                        n * max(1, legs // 2), n_members, txt, kind="link",
                        draw={"x0": X[i] + c[i] / 2, "x1": X[i + 1] - c[i + 1] / 2, "s_end": s_end,
                              "s_mid": s_mid, "zone": 2 * eff_d if ductile else 0}))
        if legs > 2:
            notes.append(f"Span {i + 1}: {legs} legs → {legs // 2} closed links per set.")

    return {"name": name, "line": line, "X": X, "c": c, "bars": rows, "notes": notes,
            "bw": bw, "D": D, "cover": cov, "ductile": ductile}


# ------------------------------------------------------------------ slabs
def _axes_bars(p: dict, sx: float, sy: float):
    """Map designed 'short/long' bars onto X and Y directions."""
    bars = p["bars"]
    if sx <= sy:
        return {"X+": bars["short_pos"], "X-": bars["short_neg"], "Y+": bars["long_pos"], "Y-": bars["long_neg"]}
    return {"Y+": bars["short_pos"], "Y-": bars["short_neg"], "X+": bars["long_pos"], "X-": bars["long_neg"]}


def _n_bars(width: float, s: float) -> int:
    return math.floor(width / s) + 1


def detail_slabs(b, panels: list, level: str, beam_bw: float = 230.0, n_members: int = 1) -> dict:
    """Bars for all panels of one floor (panels as returned by the slab design)."""
    nx, ny = len(b.x_spans), len(b.y_spans)
    Xg = [0.0]
    for s in b.x_spans:
        Xg.append(Xg[-1] + s * 1000)
    Yg = [0.0]
    for s in b.y_spans:
        Yg.append(Yg[-1] + s * 1000)
    D = b.slab_t
    cov = b.clear_cover_slab
    half = beam_bw / 2
    rows: list[Bar] = []
    notes: list[str] = []
    by = {}
    for p in panels:
        m = re.match(r"S(\d+)([A-Z])", p["panel"])
        i, j = int(m.group(1)) - 1, ord(m.group(2)) - 65
        by[(i, j)] = p
    tag = "F" if level.lower().startswith("f") else "R"
    cnt = iter(range(1, 999))

    def mk():
        return f"{tag}S{next(cnt)}"

    leg = D - 2 * cov
    for (i, j), p in sorted(by.items(), key=lambda t: (t[0][1], t[0][0])):
        sx, sy = b.x_spans[i] * 1000, b.y_spans[j] * 1000
        ax = _axes_bars(p, sx, sy)
        lx = min(sx, sy)
        x0, x1, y0, y1 = Xg[i], Xg[i + 1], Yg[j], Yg[j + 1]
        cont = {"W": (i - 1, j) in by, "E": (i + 1, j) in by, "S": (i, j - 1) in by, "N": (i, j + 1) in by}
        mem = f"{level} {p['panel']}"
        # bottom bars X and Y (full span, ends to beam centre at continuous edges, to far face − cover at outer)
        for dirn, bx in (("X", ax["X+"]), ("Y", ax["Y+"])):
            if dirn == "X":
                a = x0 - (0 if cont["W"] else half - cov)
                e = x1 + (0 if cont["E"] else half - cov)
                width = (y1 - y0) - beam_bw
                pos = "Bottom, along X"
            else:
                a = y0 - (0 if cont["S"] else half - cov)
                e = y1 + (0 if cont["N"] else half - cov)
                width = (x1 - x0) - beam_bw
                pos = "Bottom, along Y"
            short = (dirn == "X") == (sx <= sy)
            rows.append(Bar(mem, mk(), pos + (" (short span, outer layer)" if short else " (long span, inner layer)"),
                            int(bx["phi"]), "A", {"A": e - a}, _n_bars(width, bx["spacing"]), n_members,
                            f"@ {bx['spacing']} c/c", kind="slab",
                            draw={"panel": (i, j), "dir": dirn, "layer": "bot", "a": a, "e": e, "s": bx["spacing"]}))
        # top bars at continuous edges: write once per shared edge (owner = W or S panel of the pair)
        for edge, nb, dirn in (("E", (i + 1, j), "X"), ("N", (i, j + 1), "Y")):
            if not cont[edge]:
                continue
            q = by[nb]
            sxq, syq = b.x_spans[nb[0]] * 1000, b.y_spans[nb[1]] * 1000
            axq = _axes_bars(q, sxq, syq)
            key = dirn + "-"
            s = min(ax[key]["spacing"], axq[key]["spacing"])
            phi = max(int(ax[key]["phi"]), int(axq[key]["phi"]))
            l1 = sx if dirn == "X" else sy
            l2 = sxq if dirn == "X" else syq
            sup = x1 if dirn == "X" else y1
            width = ((y1 - y0) if dirn == "X" else (x1 - x0)) - beam_bw
            n_all = _n_bars(width, s)
            n_long = n_all // 2
            for frac, n, txt in ((0.15, n_all - n_long, "0.15 l"), (0.30, n_long, "0.30 l (alternate)")):
                if n <= 0:
                    continue
                a = sup - half - frac * l1
                e = sup + half + frac * l2
                rows.append(Bar(mem, mk(), f"Top over {'E' if dirn == 'X' else 'N'} edge, along {dirn}", phi, "A",
                                {"A": e - a}, n, n_members, f"@ {2 * s} c/c each set, {txt} from face",
                                kind="slab",
                                draw={"panel": (i, j), "dir": dirn, "layer": "top", "a": a, "e": e, "s": s,
                                      "at": sup}))
        # top bars at discontinuous edges (50 % of mid-span steel for 0.1 l, bent down into the beam)
        for edge in ("W", "E", "S", "N"):
            if cont[edge]:
                continue
            dirn = "X" if edge in "WE" else "Y"
            bx = ax[dirn + "+"]
            l = sx if dirn == "X" else sy
            s = min(2 * bx["spacing"], 300)          # IS 456 cl. 26.3.3: ≤ 300 mm
            width = ((y1 - y0) if dirn == "X" else (x1 - x0)) - beam_bw
            run = 0.1 * l + beam_bw - cov
            sup = {"W": x0, "E": x1, "S": y0, "N": y1}[edge]
            sign = 1 if edge in "WS" else -1
            a = sup - sign * (half - cov)
            e = sup + sign * (half + 0.1 * l)
            rows.append(Bar(mem, mk(), f"Top at {edge} edge (discontinuous), along {dirn}", int(bx["phi"]), "L",
                            {"A": run, "B": leg}, _n_bars(width, s), n_members,
                            f"@ {s} c/c, 0.1 l into span, bent down into the beam", kind="slab",
                            draw={"panel": (i, j), "dir": dirn, "layer": "top", "a": min(a, e), "e": max(a, e),
                                  "s": s, "at": sup}))
        # corner torsion mesh (top, both directions)
        Ast_max = max(ax["X+"]["Ast_req"], ax["Y+"]["Ast_req"])
        corners = {"SW": ("S", "W"), "SE": ("S", "E"), "NW": ("N", "W"), "NE": ("N", "E")}
        for cn, (e1, e2) in corners.items():
            n_disc = (not cont[e1]) + (not cont[e2])
            if n_disc == 0:
                continue
            frac = 0.75 if n_disc == 2 else 0.375
            need = frac * Ast_max
            phi = 8
            s = min(math.floor(code.bar_area(phi) * 1000 / need / 10) * 10, 300) if need > 0 else 300
            size = 0.2 * lx
            n = _n_bars(size, s)
            for dirn in ("X", "Y"):
                rows.append(Bar(mem, mk(), f"Corner {cn} torsion mesh (top), along {dirn}", phi, "L",
                                {"A": size + half - cov, "B": leg}, n, n_members,
                                f"@ {s} c/c over 0.2 lx = {size:.0f} mm; {'¾' if n_disc == 2 else '⅜'} of mid-span steel",
                                kind="slab", draw={"panel": (i, j), "corner": cn, "size": size, "s": s}))
            # bottom layers: main bars already give at least this?
            for dirn in ("X", "Y"):
                bx = ax[dirn + "+"]
                if bx["Ast_prov"] < need:
                    notes.append(f"{mem} corner {cn}: bottom {dirn} bars give {bx['Ast_prov']:.0f} mm²/m < "
                                 f"{need:.0f} mm²/m torsion steel — add bottom corner bars.")
        # chairs: about one per square metre
        area_m2 = (sx - beam_bw) * (sy - beam_bw) / 1e6
        h = D - 2 * cov - 2 * 8
        rows.append(Bar(mem, mk(), "Chairs (supporting top bars)", 8, "CHAIR", {"A": 150, "B": h, "C": 200},
                        max(4, math.ceil(area_m2)), n_members, "≈ 1 per m²", kind="chair"))
    notes.append("Bottom bars are taken over the full width of each panel (edge strips not reduced) — slightly "
                 "conservative but simpler on site.")
    return {"level": level, "bars": rows, "notes": notes, "Xg": Xg, "Yg": Yg, "by": by}


# ------------------------------------------------------------------ columns
def _levels(b):
    """Column joint levels (m) measured from ground: plinth, floors…, roof."""
    z1 = b.plinth_height
    return [z1 + k * b.floor_height for k in range(0, b.n_storeys + 1)]


def _restrained(pos_along: list[float], limit: float = 75.0) -> int:
    """Intermediate bars on a face that need their own cross-tie (IS 456 cl. 26.5.3.2 b).

    Corner bars are held by the hoop. If the bars are not more than 75 mm apart, only
    alternate bars need restraint; otherwise every intermediate bar is tied.
    """
    pts = sorted(pos_along)
    m = len(pts) - 2
    if m <= 0:
        return 0
    gaps = [b2 - a2 for a2, b2 in zip(pts, pts[1:])]
    return m if max(gaps) > limit else m // 2


def detail_columns(b, res: dict, ductile: bool) -> dict:
    """Column bars from the footing to the roof, laps, ties and cross-ties; identical columns grouped."""
    levels = _levels(b)
    fby = {f["column"]: f for f in res["footings"] if f.get("column")}
    for f in res["footings"]:
        for c in f.get("columns", []) or []:
            fby.setdefault(c, f)
    beamD = max((bm["line"].D for bm in res["beams"] if bm["line"].level != "Plinth"), default=450)
    groups = {}
    for c in res["columns"]:
        if c.get("status") == "REVISE" or not c.get("n_bars"):
            continue
        f = fby.get(c["column"], {})
        key = (tuple(c["size"]), c["n_bars"], c["phi"], c["tie_phi"], c["pitch"], c.get("pitch_end", c["pitch"]),
               round(c.get("lo", 0)), int(f.get("D", 0) or 0))
        groups.setdefault(key, []).append(c["column"])
    out = []
    notes = []
    fy, fck = b.fy, b.fck
    cov = b.clear_cover_col
    cf = b.clear_cover_footing
    for gi, (key, names) in enumerate(sorted(groups.items(), key=lambda t: -len(t[1])), start=1):
        (bc, Dc), n, phi, tphi, pitch, p_end, lo, Df = key
        Df = Df or 450
        nm = len(names)
        mem = f"Column type CT{gi} ({', '.join(names)})"
        tag = f"CT{gi}-"
        cnt = iter(range(1, 99))
        rows: list[Bar] = []
        Ld = code.dev_length(phi, fy, fck)
        lap = max(lap_length(phi, fy, fck), 30 * phi)
        # bottom of bar: on the footing mat; top: under roof-beam top cover
        z_bot = -b.footing_depth * 1000 + cf + 2 * 12
        z_top = levels[-1] * 1000 - b.clear_cover_beam - 10
        straight_in_ftg = Df - cf - 2 * 12
        foot = max(12 * phi, round((Ld - straight_in_ftg - 8 * phi) / 5) * 5)
        straight_in_beam = beamD - b.clear_cover_beam - 10
        head = max(12 * phi, round((Ld - straight_in_beam - 8 * phi) / 5) * 5)
        joints = [z * 1000 for z in levels[:-1]]          # splice above plinth and each floor
        storeys = [(z * 1000, z2 * 1000) for z, z2 in zip(levels[:-1], levels[1:])]
        if ductile:
            # IS 13920 cl. 7.3.2.1: laps in the central half of the storey, ≤ 50 % bars at one section
            g1, g2 = [], []
            for z0, z1_ in storeys:
                mid = (z0 + z1_) / 2
                a1, a2 = mid - 0.65 * lap, mid + 0.65 * lap
                if a1 - lap / 2 < z0 + (z1_ - z0) / 4 or a2 + lap / 2 > z1_ - (z1_ - z0) / 4:
                    notes.append(f"{mem}: laps of {lap:.0f} mm cannot be staggered inside the central half "
                                 f"of a {(z1_ - z0) / 1000:.2f} m storey — use mechanical couplers or check.")
                g1.append(a1)
                g2.append(a2)
            plans = [(n // 2, g1), (n - n // 2, g2)]
        else:
            plans = [(n, [j + lap / 2 for j in joints])]   # lap starts at floor level
        for nb, centres in plans:
            # ductile: the top storey has no splice above it; gravity: one lap above each joint
            cuts = centres[:len(storeys) - 1] if ductile else centres
            a = z_bot
            pieces = []
            for k, zc in enumerate(cuts):
                e = zc + lap / 2
                pieces.append((("L", {"A": e - a, "B": foot}) if k == 0 else ("A", {"A": e - a}), a, e))
                a = zc - lap / 2
            pieces.append((("L", {"A": z_top - a, "B": head}) if cuts else ("U", {"A": z_top - a, "B": foot, "C": head}),
                           a, z_top))
            for (shape, dims), a, e in pieces:
                pos = ("Starter from footing" if a == z_bot else
                       "Top lift into roof beam" if e == z_top else "Lift")
                if dims["A"] > STOCK:
                    notes.append(f"{mem}: a {dims['A'] / 1000:.1f} m piece exceeds 12 m — add a lap.")
                rows.append(Bar(mem, f"{tag}{next(cnt)}", f"Main bars — {pos}", phi, shape, dims, nb, nm,
                                f"lap {lap:.0f} mm" + (" staggered, central half (IS 13920)" if ductile else
                                                        " just above floor level"), kind="column",
                                draw={"z0": a, "z1": e}))
        # ties
        A_out, B_out = bc - 2 * cov, Dc - 2 * cov
        n_ties = 0
        txt = []
        z_ftg_top = -b.footing_depth * 1000 + Df
        segs = [(z_ftg_top, levels[0] * 1000)] + storeys
        for z0, z1_ in segs:
            h = z1_ - z0
            if ductile and p_end < pitch:
                clear = h - beamD
                zone = max(lo, 0)
                n_e = 2 * (math.floor((zone - 50) / p_end) + 1)
                n_m = max(0, math.ceil((clear - 2 * zone) / pitch) - 1)
                n_j = math.ceil(beamD / p_end)                  # hoops continue through the joint
                n_l = 0
                if pitch > 150:
                    n_l = max(0, math.ceil(2.3 * lap / 150) - math.floor(2.3 * lap / pitch))
                n_ties += n_e + n_m + n_j + n_l
            else:
                n_ties += math.floor(h / pitch) + 1
        if ductile and p_end < pitch:
            n_ties += math.ceil(300 / p_end)        # IS 13920 cl. 7.4.1: hoops ≥ 300 mm into the footing
            txt.append(f"{p_end} c/c over lo = {lo:.0f} mm at each end, through the joint and 300 mm into the "
                       f"footing, {pitch} c/c middle"
                       + (", ≤ 150 over laps" if pitch > 150 else ""))
        else:
            txt.append(f"{pitch} c/c full height")
        rows.append(Bar(mem, f"{tag}{next(cnt)}", "Ties (closed hoops)", tphi, "LINK", {"A": A_out, "B": B_out},
                        n_ties, nm, txt[0], kind="column", draw={"ties": True}))
        # cross-ties for intermediate bars on the long faces
        per_face = (n - 4) // 2
        if per_face > 0:
            ys = [-(Dc / 2 - cov - tphi - phi / 2) + k * (Dc - 2 * (cov + tphi) - phi) / (per_face + 1)
                  for k in range(per_face + 2)]
            n_ct = _restrained(ys, 75)
            if n_ct:
                rows.append(Bar(mem, f"{tag}{next(cnt)}", "Cross-ties (across the width)", tphi, "TIE",
                                {"A": A_out}, n_ct * n_ties, nm,
                                f"{n_ct} per hoop set, 135° hooks round the middle bars (IS 456 cl. 26.5.3.2)",
                                kind="column"))
        out.append({"name": mem, "names": names, "bc": bc, "Dc": Dc, "n": n, "phi": phi, "bars": rows,
                    "levels": levels, "z_bot": z_bot, "z_top": z_top, "lap": lap, "foot": foot, "head": head,
                    "Df": Df, "beamD": beamD, "cover": cov, "tphi": tphi, "ductile": ductile})
    skipped = [c["column"] for c in res["columns"] if c.get("status") == "REVISE" or not c.get("n_bars")]
    if skipped:
        notes.append("Not detailed (design shows REVISE): " + ", ".join(skipped))
    return {"types": out, "notes": notes}


# ------------------------------------------------------------------ footings
def detail_footings(b, res: dict) -> dict:
    rows: list[Bar] = []
    notes = []
    types = []
    cf = b.clear_cover_footing
    groups = {}
    for f in res["footings"]:
        if f.get("type") != "Isolated":
            continue
        key = (f["B"], f["L"], f["D"], f["phi"], f["spacing"])
        groups.setdefault(key, []).append(f)
    for gi, ((B, L, D, phi, s), fs) in enumerate(sorted(groups.items(), key=lambda t: -len(t[1])), start=1):
        Bm, Lm = B * 1000, L * 1000
        col = next((c for c in res["columns"] if c["column"] == fs[0]["column"]), None)
        bc, Dc = col["size"] if col else (b.col_b, b.col_D)
        Ld = code.dev_length(phi, b.fy, b.fck)
        mem = f"Footing type FT{gi} ({', '.join(f['id'] for f in fs)})"
        leg_cap = D - 2 * cf - 2 * phi
        for dirn, run, across, cdim in (("L", Lm, Bm, Dc), ("B", Bm, Lm, bc)):
            proj = (run - cdim) / 2 - cf                       # bar length available beyond the column face
            n = math.floor((across - 2 * cf - phi) / s) + 1
            if proj >= Ld:
                shape, dims, rmk = "A", {"A": run - 2 * cf}, f"@ {s} c/c, straight (Ld = {Ld:.0f} ≤ {proj:.0f} mm)"
            else:
                leg = min(leg_cap, max(12 * phi, round((Ld - proj - 8 * phi) / 5) * 5))
                shape, dims = "U", {"A": run - 2 * cf, "B": leg, "C": leg}
                rmk = f"@ {s} c/c, ends bent up {leg:.0f} mm (Ld {Ld:.0f} > {proj:.0f} mm beyond face)"
                if Ld - proj - 8 * phi > leg_cap:
                    notes.append(f"{mem}: anchorage along {dirn} is short even with bent-up ends — "
                                 "use smaller bars at closer spacing.")
            layer = "bottom layer" if dirn == "L" else "second layer"
            rows.append(Bar(mem, f"FT{gi}-{1 if dirn == 'L' else 2}", f"Mat along {dirn} ({layer})", phi, shape,
                            dims, n, len(fs), rmk, kind="footing"))
        types.append({"name": mem, "tag": f"FT{gi}", "ids": [f["id"] for f in fs], "L": Lm, "B": Bm, "D": D,
                      "phi": phi, "s": s, "col": (bc, Dc), "column": fs[0]["column"],
                      "bars": [r_ for r_ in rows if r_.member == mem], "kind": "isolated"})

    # ---- combined and strap footings, bar by bar from their design strings
    lump = 0.0
    k = 0
    for f in res["footings"]:
        ftyp = f.get("type", "")
        if ftyp == "Isolated" or not f.get("polygon"):
            continue
        xs = [p_[0] for p_ in f["polygon"]]
        ys = [p_[1] for p_ in f["polygon"]]
        Lx, Ly = (max(xs) - min(xs)) * 1000, (max(ys) - min(ys)) * 1000
        D = float(f.get("D", 450))
        mem = f"{ftyp.split(' ')[0]} footing {f['id']}"
        before = len(rows)
        k += 1
        tag = f"SF{k}"
        cnt = iter(range(1, 20))
        txt = str(f.get("bars", ""))
        if ftyp.startswith("Combined"):
            m_top = re.search(r"Top (\d+)φ@(\d+)", txt)
            m_bot = re.search(r"bottom (\d+)φ@(\d+)", txt)
            m_bands = re.findall(r"(\d+)φ@(\d+)", txt.split("bands")[-1]) if "bands" in txt else []
            long_x = Lx >= Ly
            Lg, Bg = (Lx, Ly) if long_x else (Ly, Lx)
            for lab, m_ in (("Top longitudinal (between columns)", m_top), ("Bottom longitudinal", m_bot)):
                if m_:
                    ph_, sp_ = int(m_.group(1)), int(m_.group(2))
                    rows.append(Bar(mem, f"{tag}-{next(cnt)}", lab, ph_, "A", {"A": Lg - 2 * cf},
                                    math.floor((Bg - 2 * cf) / sp_) + 1, 1, f"@ {sp_} c/c, full length", kind="footing"))
            if m_bands:
                ph_, sp_ = max((int(a_), int(b_)) for a_, b_ in m_bands)
                sp_ = min(int(b_) for _, b_ in m_bands)
                rows.append(Bar(mem, f"{tag}-{next(cnt)}", "Bottom transverse (column bands, used full length)", ph_,
                                "A", {"A": Bg - 2 * cf}, math.floor((Lg - 2 * cf) / sp_) + 1, 1,
                                f"@ {sp_} c/c — band spacing used over the whole length (simple, slightly conservative)",
                                kind="footing"))
        elif ftyp.startswith("Strap"):
            m_main = re.search(r"(\d+)φ@(\d+) main", txt)
            m_oth = re.search(r"(\d+)φ@(\d+) other", txt)
            sts = f.get("straps") or []
            two = len(sts) > 1
            dir0 = sts[0]["dir"] if sts else "X"
            for lab, m_, across_x in (("Main (across the strap)", m_main, dir0 == "Y"),
                                      ("Other way", m_oth, dir0 == "X")):
                if not m_:
                    continue
                ph_, sp_ = int(m_.group(1)), int(m_.group(2))
                run = Lx if across_x else Ly
                width = Ly if across_x else Lx
                rows.append(Bar(mem, f"{tag}-{next(cnt)}", f"Footing slab: {lab}" + (" (both ways main)" if two else ""),
                                ph_, "A", {"A": run - 2 * cf}, math.floor((width - 2 * cf) / sp_) + 1, 1,
                                f"@ {sp_} c/c, bottom", kind="footing"))
            for st_ in sts:
                Lsb = math.hypot(st_["to"][0] - st_["from"][0], st_["to"][1] - st_["from"][1]) * 1000
                mm_ = re.match(r"(\d+)-(\d+)φ", st_["bars"])
                n_m, ph_m = (int(mm_.group(1)), int(mm_.group(2))) if mm_ else (3, 16)
                Ld_m = code.dev_length(ph_m, b.fy, b.fck)
                line_ = next((x for x in f.get("steps", []) if f"Strap beam {st_['dir']}" in x), "")
                face = "bottom" if "sagging → main bars at bottom" in line_ else "top"
                st_["main_face"] = face
                rows.append(Bar(mem, f"{tag}-{next(cnt)}", f"Strap beam {st_['dir']}: main bars ({face})", ph_m, "A",
                                {"A": Lsb + 2 * Ld_m}, n_m, 1, f"at the {face}; Ld beyond both column centres",
                                kind="footing"))
                rows.append(Bar(mem, f"{tag}-{next(cnt)}", f"Strap beam {st_['dir']}: other face", 12, "A",
                                {"A": Lsb + 2 * code.dev_length(12, b.fy, b.fck)}, 2, 1, "2-12φ", kind="footing"))
                ms = re.search(r"(\d+)φ@(\d+)", st_.get("stirrups", "2L-10φ@150"))
                ph_s, sv_ = (int(ms.group(1)), int(ms.group(2))) if ms else (10, 150)
                rows.append(Bar(mem, f"{tag}-{next(cnt)}", f"Strap beam {st_['dir']}: links", ph_s, "LINK",
                                {"A": st_["b"] - 2 * 40, "B": st_["D"] - 2 * 40},
                                math.floor(Lsb / sv_) + 1, 1, f"2-legged @ {sv_} c/c", kind="footing"))
        if len(rows) == before:          # dummy column etc.: keep weight from design
            lump += f.get("steel_kg", 0) + sum(st_.get("steel_kg", 0) for st_ in (f.get("straps") or []))
            notes.append(f"{f['id']} ({ftyp}) is not scheduled bar by bar — {f.get('steel_kg', 0):.0f} kg from "
                         "the footing design.")
        else:
            types.append({"name": mem, "tag": tag, "ids": [f["id"]], "L": Lx, "B": Ly, "D": D, "kind": "special",
                          "polygon": f["polygon"], "straps": f.get("straps") or [], "ftype": ftyp,
                          "bars": rows[before:], "columns": f.get("columns", []),
                          "col_xy": [(c_["x"], c_["y"], c_.get("size") or (b.col_b, b.col_D))
                                     for c_ in res["columns"] if c_["column"] in (f.get("columns") or [])]})
    return {"bars": rows, "notes": notes, "lump_kg": lump, "types": types}


# ------------------------------------------------------------------ cantilever slabs
def detail_cantilevers(b, res: dict) -> list[Bar]:
    rows: list[Bar] = []
    cov = b.clear_cover_slab
    for k, (c, dsg) in enumerate(zip(b.cantilevers or [], res.get("cantilevers", [])), start=1):
        spans = b.x_spans if c.get("edge") in ("bottom", "top") else b.y_spans
        i0, i1 = int(c.get("from", 1)) - 1, int(c.get("to", 1)) - 1
        run = sum(spans[i0:i1 + 1]) * 1000
        bw = b.beam_size(True, int(c.get("level", 1)))[0]
        a = float(c["a"]) * 1000
        t = float(c.get("t", 125))
        phi, s_, Ld = dsg["phi"], dsg["spacing"], dsg["Ld"]
        tip_leg = max(0.6 * t, 100) - 2 * cov
        mem = f"Cantilever {c.get('name', k)}"
        rows.append(Bar(mem, f"K{k}-1", "Main bars (top)", phi, "L",
                        {"A": a - cov + bw + Ld, "B": tip_leg}, math.floor((run - 2 * cov) / s_) + 1, 1,
                        f"@ {s_} c/c, over the edge beam and Ld = {Ld:.0f} mm into the floor slab; bent down at the tip",
                        kind="slab"))
        sd = dsg["dist_spacing"]
        L_d = run - 2 * cov
        lap = lap_length(8, b.fy, b.fck)
        pieces = max(1, math.ceil((L_d - lap) / (STOCK - lap)))
        each = (L_d + (pieces - 1) * lap) / pieces
        rows.append(Bar(mem, f"K{k}-2", "Distribution bars (top, under main bars)", 8, "A", {"A": each},
                        (math.floor((a - cov) / sd) + 1) * pieces, 1,
                        f"@ {sd} c/c" + (f", {pieces} pieces lapped {lap:.0f} mm" if pieces > 1 else ""), kind="slab"))
    # corner squares where two balconies meet (SP 34 Cl. 9.5.3)
    from core.analysis import corner_pairs
    dsg_by = {d["name"]: d for d in res.get("cantilevers", [])}
    for k, cp in enumerate(corner_pairs(b), start=1):
        cx, cy = cp["x"], cp["y"]
        dx, dy = dsg_by.get(cx.get("name"), {}), dsg_by.get(cy.get("name"), {})
        if not dx or not dy:
            continue
        mem = f"Balcony corner {cp['corner']} ({cx.get('name')} + {cy.get('name')})"
        bwx = b.beam_size(True, cp["level"])[0]
        for own, other, dd, lab in ((cx, cy, dx, "X-balcony bars run on into the corner"),
                                    (cy, cx, dy, "Y-balcony bars run on into the corner")):
            a_o, a_t = float(own["a"]) * 1000, float(other["a"]) * 1000
            n = math.floor((a_t - cov) / dd["spacing"]) + 1
            rows.append(Bar(mem, f"KC{k}-{1 if own is cx else 2}", f"Corner top bars ({lab})", dd["phi"], "L",
                            {"A": a_o - cov + bwx + dd["Ld"], "B": max(0.6 * float(own.get("t", 125)), 100) - 2 * cov},
                            n, 1, f"@ {dd['spacing']} c/c over the corner square, both layers at the top "
                                  "(no fan bars, SP 34 Cl. 9.5.3)", kind="slab"))
        phi_d = max(dx["phi"], dy["phi"], 10)
        a_min = min(float(cx["a"]), float(cy["a"])) * 1000
        Ld_d = code.dev_length(phi_d, b.fy, b.fck)
        rows.append(Bar(mem, f"KC{k}-3", "Diagonal top bars over the corner column", phi_d, "A",
                        {"A": math.sqrt(2) * (a_min - cov) + Ld_d + bwx}, 3, 1,
                        "3 bars across the corner, Ld into the floor slab (crack control, tie-back)", kind="slab"))
    return rows


# ------------------------------------------------------------------ whole building
def building_bbs(b, res: dict, ductile: bool) -> dict:
    beams = []
    for bm in res["beams"]:
        beams.append(detail_beam(b, bm, ductile))
    slabs = []
    for lvl, panels in res["slabs"].items():
        n = (b.n_storeys - 1) if lvl.lower().startswith("floor") else 1
        if n <= 0:
            continue
        slabs.append(detail_slabs(b, panels, lvl, beam_bw=b.beam_b if hasattr(b, "beam_b") else 230.0,
                                  n_members=n))
    return {"beams": beams, "slabs": slabs, "columns": detail_columns(b, res, ductile),
            "footings": detail_footings(b, res), "cantilevers": detail_cantilevers(b, res)}


def all_bars(det: dict) -> list[Bar]:
    out = []
    for d in det["beams"]:
        out += d["bars"]
    for s in det["slabs"]:
        out += s["bars"]
    for c in det.get("columns", {}).get("types", []):
        out += c["bars"]
    out += det.get("footings", {}).get("bars", [])
    out += det.get("cantilevers", [])
    return out


def steel_by_member(det: dict) -> dict:
    """kg (without wastage) per member group, for the estimate."""
    return {"Footings": sum(x.kg for x in det["footings"]["bars"]) + det["footings"]["lump_kg"],
            "Columns": sum(x.kg for c in det["columns"]["types"] for x in c["bars"]),
            "Beams": sum(x.kg for d in det["beams"] for x in d["bars"]),
            "Slabs": sum(x.kg for s in det["slabs"] for x in s["bars"]) + sum(x.kg for x in det.get("cantilevers", []))}


def summary(bars: list[Bar], wastage: float = 0.0) -> list[dict]:
    by = {}
    for r in bars:
        t = by.setdefault(r.phi, [0.0, 0.0])
        t[0] += r.total_m
        t[1] += r.kg
    out = []
    for phi in sorted(by):
        m, kg = by[phi]
        out.append({"φ (mm)": phi, "kg/m": round(unit_wt(phi), 3), "Total length (m)": round(m, 1),
                    "Weight (kg)": round(kg, 1), f"With {wastage * 100:.0f}% wastage (kg)": round(kg * (1 + wastage), 1),
                    "12 m bars (approx.)": math.ceil(m * (1 + wastage) / 12)})
    return out
