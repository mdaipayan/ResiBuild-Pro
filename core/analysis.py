"""Gravity analysis of the beam grid.

Every grid line is treated as a continuous beam on simple (knife-edge) supports
at the columns, solved by the Direct Stiffness Method (rotational DOFs only).
Imposed-load patterns follow IS 456 Cl. 22.4.1:
  (a) dead load on all spans + imposed load on two adjacent spans (and alternate beyond),
  (b) dead load on all spans + imposed load on alternate spans,
plus the "all spans loaded" case. The envelope of all patterns is used for design.

Simplifications (stated so the user can judge):
  * column stiffness is ignored (conservative for span moments, slightly
    unconservative for exterior support moments, which are taken as zero);
  * the slab load is converted to an equivalent UDL (triangle / trapezium);
  * gravity loads only — no wind or earthquake.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import string

import numpy as np

from .loads import GAMMA_F, beam_self_weight, equivalent_udl_from_slab, slab_loads, wall_load
from .model import Building

LETTERS = string.ascii_uppercase


# --------------------------------------------------------------------------
# Continuous beam solver (DSM)
# --------------------------------------------------------------------------
def solve_continuous_beam(spans, w):
    """Solve a continuous beam on pinned supports with a UDL w[i] on span i.

    Returns end moments per span (counter-clockwise positive, kN·m) and
    support reactions (kN, upward positive).
    """
    spans = np.asarray(spans, float)
    w = np.asarray(w, float)
    n = len(spans)
    K = np.zeros((n + 1, n + 1))
    F = np.zeros(n + 1)          # fixed-end moment vector
    fem = []
    for i, (L, wi) in enumerate(zip(spans, w)):
        k = 1.0 / L * np.array([[4.0, 2.0], [2.0, 4.0]])   # EI = 1 (constant section)
        K[i:i + 2, i:i + 2] += k
        f = np.array([wi * L ** 2 / 12, -wi * L ** 2 / 12])
        F[i:i + 2] += f
        fem.append(f)
    theta = np.linalg.solve(K, -F)
    end_m, reactions = [], np.zeros(n + 1)
    for i, (L, wi) in enumerate(zip(spans, w)):
        k = 1.0 / L * np.array([[4.0, 2.0], [2.0, 4.0]])
        m = fem[i] + k @ theta[i:i + 2]
        m[np.abs(m) < 1e-9] = 0.0
        Mi, Mj = m
        Vi = wi * L / 2 + (Mi + Mj) / L
        Vj = wi * L - Vi
        reactions[i] += Vi
        reactions[i + 1] += Vj
        end_m.append((Mi, Mj, Vi))
    return end_m, reactions


def span_diagrams(spans, w, end_m, npts=41):
    """Bending moment (sagging +) and shear along the whole beam."""
    xs, Ms, Vs = [], [], []
    x0 = 0.0
    for L, wi, (Mi, Mj, Vi) in zip(spans, w, end_m):
        x = np.linspace(0, L, npts)
        M = -Mi + Vi * x - wi * x ** 2 / 2
        V = Vi - wi * x
        xs.append(x0 + x)
        Ms.append(M)
        Vs.append(V)
        x0 += L
    return np.concatenate(xs), np.concatenate(Ms), np.concatenate(Vs)


def ll_patterns(n):
    """Imposed-load patterns per IS 456 Cl. 22.4.1. Each pattern is a 0/1 list."""
    pats = {"All spans": [1] * n}
    if n >= 2:
        pats["Alternate (odd spans)"] = [1 if i % 2 == 0 else 0 for i in range(n)]
        pats["Alternate (even spans)"] = [1 if i % 2 == 1 else 0 for i in range(n)]
        for s in range(1, n):            # interior support s, between span s-1 and s
            p = [0] * n
            p[s - 1] = p[s] = 1
            for i in range(s + 2, n, 2):
                p[i] = 1
            for i in range(s - 3, -1, -2):
                p[i] = 1
            pats[f"Adjacent spans at support {s + 1}"] = p
    # remove duplicates
    uniq, seen = {}, set()
    for k, v in pats.items():
        if tuple(v) not in seen:
            seen.add(tuple(v))
            uniq[k] = v
    return uniq


# --------------------------------------------------------------------------
# Beam lines of the building
# --------------------------------------------------------------------------
@dataclass
class BeamLine:
    name: str              # e.g. "Beam A (X-dir) – Floor 1"
    grid: str              # e.g. "A" or "2"
    direction: str         # "X" or "Y"
    level: str             # "Plinth", "Floor 1", "Roof"
    level_index: int       # 0 = plinth, 1..n
    spans: list
    external: bool
    bw: float = 230.0      # beam width, mm
    D: float = 450.0       # beam depth, mm
    wd: list = field(default_factory=list)   # service dead UDL per span, kN/m
    wl: list = field(default_factory=list)   # service live UDL per span, kN/m
    load_notes: list = field(default_factory=list)
    td: list = field(default_factory=list)   # service dead torque per span, kN·m/m (cantilever slabs)
    tl: list = field(default_factory=list)   # service live torque per span, kN·m/m
    cant: list = field(default_factory=list) # names of cantilevers on each span
    # results
    x: np.ndarray = None
    M_pos: np.ndarray = None
    M_neg: np.ndarray = None
    V_env: np.ndarray = None
    reactions_service: np.ndarray = None
    reactions_factored: np.ndarray = None
    pattern_results: dict = field(default_factory=dict)

    @property
    def length(self):
        return float(sum(self.spans))


def level_names(b: Building):
    names = ["Plinth"] + [f"Floor {i}" for i in range(1, b.n_storeys)] + ["Roof"]
    return names


def cantilever_line_loads(b: Building, c: dict, bw_mm: float) -> dict:
    """Service loads a cantilever slab puts on its supporting edge beam, per metre run.

    Vertical: w·a + P.  Torque about the beam centre line: w·a·(a/2 + b/2) + P·(a + b/2).
    """
    a = float(c.get("a", 1.0))
    t = float(c.get("t", 125)) / 1000
    half = bw_mm / 2000
    g = t * b.unit_wt_concrete + b.floor_finish          # dead load of the slab, kN/m²
    q = float(c.get("ll", 3.0))                          # IS 875-2: balconies 3.0 kN/m²
    P = float(c.get("edge_load", 0.0))                   # railing / parapet at the tip, kN/m
    return {"wd": g * a + P, "wl": q * a,
            "td": g * a * (a / 2 + half) + P * (a + half), "tl": q * a * (a / 2 + half)}


def _cant_on(b: Building, li: int, edge: str, span: int):
    """Cantilevers at level li on the given outer edge covering span index (0-based)."""
    for c in getattr(b, "cantilevers", []) or []:
        if int(c.get("level", 1)) == li and c.get("edge") == edge and \
                int(c.get("from", 1)) - 1 <= span <= int(c.get("to", 1)) - 1:
            yield c


CORNER_OF = {("bottom", "left"): "bottom-left", ("bottom", "right"): "bottom-right",
             ("top", "left"): "top-left", ("top", "right"): "top-right"}


def corner_pairs(b: Building) -> list:
    """Cantilevers on two adjacent edges that meet at a building corner (SP 34 Cl. 9.5.3)."""
    nx, ny = len(b.x_spans), len(b.y_spans)
    cs = getattr(b, "cantilevers", None) or []
    out = []
    for c1 in cs:
        if c1.get("edge") not in ("bottom", "top"):
            continue
        for c2 in cs:
            if c2.get("edge") not in ("left", "right") or int(c2.get("level", 1)) != int(c1.get("level", 1)):
                continue
            at_x = (c2["edge"] == "left" and int(c1.get("from", 1)) == 1) or \
                   (c2["edge"] == "right" and int(c1.get("to", 1)) == nx)
            at_y = (c1["edge"] == "bottom" and int(c2.get("from", 1)) == 1) or \
                   (c1["edge"] == "top" and int(c2.get("to", 1)) == ny)
            if at_x and at_y:
                out.append({"x": c1, "y": c2, "corner": CORNER_OF[(c1["edge"], c2["edge"])],
                            "level": int(c1.get("level", 1))})
    return out


def corner_share(b: Building, li: int, edge: str, span: int, bw_mm: float):
    """Extra service UDL and torque on the end span of an edge beam from a balcony corner square.

    The corner square a1 × a2 (plus its railing) hangs from both balconies; half goes to each edge
    beam, spread over the end span, acting at a lever a_own/2 + b/2 from the beam axis.
    """
    nx, ny = len(b.x_spans), len(b.y_spans)
    wd = wl = td = tl = 0.0
    names = []
    for cp in corner_pairs(b):
        if cp["level"] != li:
            continue
        if edge in ("bottom", "top"):
            own, other = cp["x"], cp["y"]
            end = 0 if cp["y"]["edge"] == "left" else nx - 1
            L = b.x_spans[end]
        else:
            own, other = cp["y"], cp["x"]
            end = 0 if cp["x"]["edge"] == "bottom" else ny - 1
            L = b.y_spans[end]
        if own.get("edge") != edge or span != end:
            continue
        a1, a2 = float(own["a"]), float(other["a"])
        t = max(float(own.get("t", 125)), float(other.get("t", 125))) / 1000
        g = t * b.unit_wt_concrete + b.floor_finish
        q = max(float(own.get("ll", 3.0)), float(other.get("ll", 3.0)))
        P = max(float(own.get("edge_load", 0)), float(other.get("edge_load", 0)))
        half = bw_mm / 2000
        Ws = g * a1 * a2 / 2 / L                  # slab of the corner square (half to this beam)
        Wr = P * (a1 + a2) / 2 / L                # railing round the corner (half to this beam)
        Wl = q * a1 * a2 / 2 / L
        wd, wl = wd + Ws + Wr, wl + Wl
        td += Ws * (a1 / 2 + half) + Wr * (a1 + half)     # railing taken at the tip (conservative)
        tl += Wl * (a1 / 2 + half)
        names.append(f"corner {cp['corner']}")
    return wd, wl, td, tl, names


def _ecc_on(b: Building, li: int, direction: str, grid: str, span: int):
    for e in getattr(b, "eccentric_loads", None) or []:
        if int(e.get("level", 1)) == li and e.get("dir") == direction and str(e.get("grid")) == grid and \
                int(e.get("from", 1)) - 1 <= span <= int(e.get("to", 1)) - 1:
            yield e


def build_beam_lines(b: Building) -> list:
    """Create all beam lines with their dead and live UDLs (sizes per member group)."""
    from .heavyload import panel_extra_dead
    lines = []
    nx, ny = len(b.x_spans), len(b.y_spans)
    levels = level_names(b)
    extra = panel_extra_dead(b)          # {(level, i, j): kN/m²} from pools / tanks

    for li, lev in enumerate(levels):
        is_plinth = li == 0
        is_roof = li == len(levels) - 1
        sl = None if is_plinth else slab_loads(b, roof=is_roof)

        def base(ext):
            bw, D = b.beam_size(ext, li)
            web = D if is_plinth else max(D - b.slab_t, 0)
            sw = bw / 1000 * web / 1000 * b.unit_wt_concrete
            if is_roof:
                wall = wall_load(b, b.parapet_h) if ext else 0.0
                note = f"parapet {b.parapet_h:.2f} m"
            else:
                h = b.floor_height - D / 1000
                full = wall_load(b, h) * (1 - b.opening_fraction)
                wall = full if ext else full * b.internal_wall_fraction
                note = f"wall {h:.2f} m high, {b.opening_fraction*100:.0f}% openings"
            return bw, D, sw, wall, f"self weight {sw:.2f} kN/m; {note}"

        # X-direction beams on lettered grid lines (y = const)
        for j in range(ny + 1):
            ext = j in (0, ny)
            bw, D, sw, wall, note = base(ext)
            wd, wlv, tq_d, tq_l, cn = [], [], [], [], []
            for i, sx in enumerate(b.x_spans):
                d, l = sw + wall, 0.0
                if sl is not None:
                    for pj in (j - 1, j):
                        if 0 <= pj < ny:
                            sy = b.y_spans[pj]
                            lx, ly = min(sx, sy), max(sx, sy)
                            one_way = ly / lx > 2
                            long_edge = sx >= sy
                            dl_p = sl["dl"] + extra.get((li, i, pj), 0.0)
                            d += equivalent_udl_from_slab(dl_p, lx, ly, long_edge, one_way)
                            l += equivalent_udl_from_slab(sl["ll"], lx, ly, long_edge, one_way)
                tdd = tll = 0.0
                names_ = []
                edge = "bottom" if j == 0 else "top" if j == ny else None
                if edge and li > 0:
                    for c in _cant_on(b, li, edge, i):
                        cl = cantilever_line_loads(b, c, bw)
                        d, l, tdd, tll = d + cl["wd"], l + cl["wl"], tdd + cl["td"], tll + cl["tl"]
                        names_.append(c.get("name", "cantilever"))
                    cwd, cwl, ctd, ctl, cnm = corner_share(b, li, edge, i, bw)
                    d, l, tdd, tll = d + cwd, l + cwl, tdd + ctd, tll + ctl
                    names_ += cnm
                for e in _ecc_on(b, li, "X", LETTERS[j], i):
                    if not e.get("torque_only"):
                        d, l = d + float(e.get("wd", 0)), l + float(e.get("wl", 0))
                    tdd += float(e.get("wd", 0)) * abs(float(e.get("e", 0)))
                    tll += float(e.get("wl", 0)) * abs(float(e.get("e", 0)))
                    names_.append(e.get("name", "off-centre load"))
                wd.append(d)
                wlv.append(l)
                tq_d.append(tdd)
                tq_l.append(tll)
                cn.append(names_)
            lines.append(BeamLine(
                name=f"Beam {LETTERS[j]} (X-dir) – {lev}", grid=LETTERS[j], direction="X",
                level=lev, level_index=li, spans=list(b.x_spans), external=ext, bw=bw, D=D,
                wd=wd, wl=wlv, load_notes=[note], td=tq_d, tl=tq_l, cant=cn))

        # Y-direction beams on numbered grid lines (x = const)
        for i in range(nx + 1):
            ext = i in (0, nx)
            bw, D, sw, wall, note = base(ext)
            wd, wlv, tq_d, tq_l, cn = [], [], [], [], []
            for j, sy in enumerate(b.y_spans):
                d, l = sw + wall, 0.0
                if sl is not None:
                    for pi in (i - 1, i):
                        if 0 <= pi < nx:
                            sx = b.x_spans[pi]
                            lx, ly = min(sx, sy), max(sx, sy)
                            one_way = ly / lx > 2
                            long_edge = sy > sx
                            dl_p = sl["dl"] + extra.get((li, pi, j), 0.0)
                            d += equivalent_udl_from_slab(dl_p, lx, ly, long_edge, one_way)
                            l += equivalent_udl_from_slab(sl["ll"], lx, ly, long_edge, one_way)
                tdd = tll = 0.0
                names_ = []
                edge = "left" if i == 0 else "right" if i == nx else None
                if edge and li > 0:
                    for c in _cant_on(b, li, edge, j):
                        cl = cantilever_line_loads(b, c, bw)
                        d, l, tdd, tll = d + cl["wd"], l + cl["wl"], tdd + cl["td"], tll + cl["tl"]
                        names_.append(c.get("name", "cantilever"))
                    cwd, cwl, ctd, ctl, cnm = corner_share(b, li, edge, j, bw)
                    d, l, tdd, tll = d + cwd, l + cwl, tdd + ctd, tll + ctl
                    names_ += cnm
                for e in _ecc_on(b, li, "Y", str(i + 1), j):
                    if not e.get("torque_only"):
                        d, l = d + float(e.get("wd", 0)), l + float(e.get("wl", 0))
                    tdd += float(e.get("wd", 0)) * abs(float(e.get("e", 0)))
                    tll += float(e.get("wl", 0)) * abs(float(e.get("e", 0)))
                    names_.append(e.get("name", "off-centre load"))
                wd.append(d)
                wlv.append(l)
                tq_d.append(tdd)
                tq_l.append(tll)
                cn.append(names_)
            lines.append(BeamLine(
                name=f"Beam {i + 1} (Y-dir) – {lev}", grid=str(i + 1), direction="Y",
                level=lev, level_index=li, spans=list(b.y_spans), external=ext, bw=bw, D=D,
                wd=wd, wl=wlv, load_notes=[note], td=tq_d, tl=tq_l, cant=cn))
    return lines


def analyse_beam_line(bl: BeamLine) -> BeamLine:
    """Run all imposed-load patterns and store the envelope (factored, 1.5 DL + 1.5 LL)."""
    n = len(bl.spans)
    env_pos = env_neg = env_v = None
    for pname, pat in ll_patterns(n).items():
        wu = [GAMMA_F * (d + l * p) for d, l, p in zip(bl.wd, bl.wl, pat)]
        end_m, reac = solve_continuous_beam(bl.spans, wu)
        x, M, V = span_diagrams(bl.spans, wu, end_m)
        bl.pattern_results[pname] = {"pattern": pat, "M": M, "V": V, "reactions": reac}
        if env_pos is None:
            env_pos, env_neg, env_v = M.copy(), M.copy(), np.abs(V)
        else:
            env_pos = np.maximum(env_pos, M)
            env_neg = np.minimum(env_neg, M)
            env_v = np.maximum(env_v, np.abs(V))
    bl.x, bl.M_pos, bl.M_neg, bl.V_env = x, env_pos, env_neg, env_v
    # all-loaded reactions for column loads
    _, rs = solve_continuous_beam(bl.spans, [d + l for d, l in zip(bl.wd, bl.wl)])
    bl.reactions_service = rs
    bl.reactions_factored = GAMMA_F * rs
    return bl


def span_design_values(bl: BeamLine) -> list:
    """Max sagging, max hogging at each end and max shear per span (factored)."""
    out = []
    npts = len(bl.x) // len(bl.spans)
    for i, L in enumerate(bl.spans):
        seg = slice(i * npts, (i + 1) * npts)
        Mp = bl.M_pos[seg]
        Mn = bl.M_neg[seg]
        out.append({
            "span": i + 1,
            "L": L,
            "Mu_sag": float(max(Mp.max(), 0.0)),
            "Mu_hog_left": float(max(-Mn[0], 0.0)),
            "Mu_hog_right": float(max(-Mn[-1], 0.0)),
            "Vu": float(bl.V_env[seg].max()),
            "Tu": span_torque(bl, i),
        })
    return out


def span_torque(bl: BeamLine, i: int) -> float:
    """Factored equilibrium torque at the supports of span i (kN·m): beam held against twist at both
    columns, uniform torque t → T = t·L/2 at each end (IS 456 Cl. 41, load factor 1.5)."""
    if not bl.td:
        return 0.0
    return 1.5 * (bl.td[i] + bl.tl[i]) * bl.spans[i] / 2


# --------------------------------------------------------------------------
# Column loads
# --------------------------------------------------------------------------
def column_loads(b: Building, lines: list) -> list:
    """Axial load in each ground-storey column (the most heavily loaded storey).

    Sum of the all-spans-loaded reactions of the X and Y beams framing into the
    column at every level, plus column self weight from footing top to roof.
    """
    nx, ny = len(b.x_spans), len(b.y_spans)
    P = np.zeros((nx + 1, ny + 1))
    for bl in lines:
        r = bl.reactions_service
        if bl.direction == "X":
            j = LETTERS.index(bl.grid)
            for i in range(nx + 1):
                P[i, j] += r[i]
        else:
            i = int(bl.grid) - 1
            for j in range(ny + 1):
                P[i, j] += r[j]
    col_height = b.footing_depth + b.plinth_height + b.n_storeys * b.floor_height
    out = []
    for i in range(nx + 1):
        for j in range(ny + 1):
            corner = i in (0, nx) and j in (0, ny)
            edge = (i in (0, nx) or j in (0, ny)) and not corner
            cb, cD = b.col_size("Corner" if corner else ("Edge" if edge else "Interior"))
            col_sw = cb / 1000 * cD / 1000 * col_height * b.unit_wt_concrete
            out.append({
                "column": f"{LETTERS[j]}{i + 1}",
                "x": b.x_grid[i], "y": b.y_grid[j],
                "type": "Corner" if corner else ("Edge" if edge else "Interior"),
                "P_beams": float(P[i, j]),
                "P_self": col_sw,
                "P_service": float(P[i, j] + col_sw),
                "Pu": float(GAMMA_F * (P[i, j] + col_sw)),
            })
    return out


def run_full_analysis(b: Building):
    lines = [analyse_beam_line(bl) for bl in build_beam_lines(b)]
    cols = column_loads(b, lines)
    return lines, cols
