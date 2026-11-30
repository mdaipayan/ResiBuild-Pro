"""3D frame analysis of the RCC building (Direct Stiffness Method).

* Nodes at every grid intersection on every level: base (top of footing, fixed), plinth, floors, roof.
* 12-DOF space-frame elements for columns and beams (shear deformation ignored).
* Cracked section stiffness for lateral analysis, IS 1893 (Part 1):2016 Cl. 6.4.3.1:
  0.70·Ig for columns, 0.35·Ig for beams. Torsion constant reduced to 10% (cracked).
* Rigid floor diaphragm at every slab level (floors, roof): in-plane DOFs (ux, uy, θz) of all
  nodes follow a master node at the centre of mass. The plinth level has no slab → no diaphragm.
* Units: kN, m.

Local axes
  X-beam : x = +X, y = +Y, z = +Z      (vertical bending about local y)
  Y-beam : x = +Y, y = −X, z = +Z
  column : x = +Z, y = +X, z = +Y      (section depth D along X → Iz = b·D³/12)
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .model import Building

LAMBDA = {
    "X": np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1]], float),
    "Y": np.array([[0, 1, 0], [-1, 0, 0], [0, 0, 1]], float),
    "C": np.array([[0, 0, 1], [1, 0, 0], [0, 1, 0]], float),
}
FOOTING_D_ASSUMED = 0.4   # m, top of footing below founding level (for the model base)


def k_local(E, G, A, Iy, Iz, J, L):
    k = np.zeros((12, 12))
    EA, GJ = E * A / L, G * J / L
    k[0, 0] = k[6, 6] = EA
    k[0, 6] = k[6, 0] = -EA
    k[3, 3] = k[9, 9] = GJ
    k[3, 9] = k[9, 3] = -GJ
    # bending in local x-y plane (about z): v, θz
    a, bb, c, d = 12 * E * Iz / L ** 3, 6 * E * Iz / L ** 2, 4 * E * Iz / L, 2 * E * Iz / L
    for (i, j, v) in [(1, 1, a), (1, 5, bb), (1, 7, -a), (1, 11, bb), (5, 5, c), (5, 7, -bb), (5, 11, d),
                      (7, 7, a), (7, 11, -bb), (11, 11, c)]:
        k[i, j] = k[j, i] = v
    # bending in local x-z plane (about y): w, θy
    a, bb, c, d = 12 * E * Iy / L ** 3, 6 * E * Iy / L ** 2, 4 * E * Iy / L, 2 * E * Iy / L
    for (i, j, v) in [(2, 2, a), (2, 4, -bb), (2, 8, -a), (2, 10, -bb), (4, 4, c), (4, 8, bb), (4, 10, d),
                      (8, 8, a), (8, 10, bb), (10, 10, c)]:
        k[i, j] = k[j, i] = v
    return k


def T_mat(lam):
    T = np.zeros((12, 12))
    for b in range(4):
        T[3 * b:3 * b + 3, 3 * b:3 * b + 3] = lam
    return T


def udl_local_loads(w, L):
    """Equivalent nodal loads (local) for a downward UDL w (kN/m) on a horizontal beam (local z up)."""
    q = -w
    p = np.zeros(12)
    p[2] = p[8] = q * L / 2
    p[4] = -q * L ** 2 / 12
    p[10] = q * L ** 2 / 12
    return p


@dataclass
class Element:
    kind: str               # "X", "Y" (beams) or "C" (column)
    n1: int
    n2: int
    L: float
    b: float                # mm
    D: float                # mm
    tag: dict
    k: np.ndarray = None
    T: np.ndarray = None
    loads: dict = field(default_factory=dict)   # case → local equivalent nodal load vector
    udl: dict = field(default_factory=dict)     # case → w (kN/m, downward)


@dataclass
class FrameModel:
    b: Building
    xs: list
    ys: list
    zs: list
    level_names: list
    nodes: np.ndarray
    nid: dict
    elems: list
    diaphragm: list          # level indices with a rigid diaphragm
    cm: dict = field(default_factory=dict)        # level → (xc, yc)
    node_w: dict = field(default_factory=dict)    # node → seismic weight (kN)
    Tr: np.ndarray = None
    free_names: list = field(default_factory=list)


def level_z(b: Building):
    z1 = (b.footing_depth - FOOTING_D_ASSUMED) + b.plinth_height
    zs = [0.0, z1] + [z1 + k * b.floor_height for k in range(1, b.n_storeys + 1)]
    names = ["Base", "Plinth"] + [f"Floor {k}" for k in range(1, b.n_storeys)] + ["Roof"]
    return zs, names


def build_model(b: Building, beam_lines) -> FrameModel:
    xs, ys = b.x_grid, b.y_grid
    zs, names = level_z(b)
    nid, coords = {}, []
    for k, z in enumerate(zs):
        for j, y in enumerate(ys):
            for i, x in enumerate(xs):
                nid[(i, j, k)] = len(coords)
                coords.append((x, y, z))
    nodes = np.array(coords)
    E = 5000 * math.sqrt(b.fck) * 1000          # kN/m² (IS 456 Cl. 6.2.3.1)
    G = E / (2 * 1.2)
    elems = []
    nx, ny = len(xs) - 1, len(ys) - 1

    def ctype(i, j):
        corner = i in (0, nx) and j in (0, ny)
        edge = (i in (0, nx) or j in (0, ny)) and not corner
        return "Corner" if corner else ("Edge" if edge else "Interior")

    # columns
    for k in range(len(zs) - 1):
        for j in range(ny + 1):
            for i in range(nx + 1):
                cb, cD = b.col_size(ctype(i, j))
                bm, Dm = cb / 1000, cD / 1000
                A = bm * Dm
                Iz = 0.70 * bm * Dm ** 3 / 12
                Iy = 0.70 * Dm * bm ** 3 / 12
                a_, b_ = max(bm, Dm), min(bm, Dm)
                J = 0.10 * (1 / 3) * (1 - 0.63 * b_ / a_) * a_ * b_ ** 3
                L = zs[k + 1] - zs[k]
                e = Element("C", nid[(i, j, k)], nid[(i, j, k + 1)], L, cb, cD,
                            {"col": f"{chr(65 + j)}{i + 1}", "storey": f"{names[k]}–{names[k + 1]}",
                             "storey_index": k, "type": ctype(i, j)})
                e.k = k_local(E, G, A, Iy, Iz, J, L)
                e.T = T_mat(LAMBDA["C"])
                elems.append(e)
    # beams (one element per span) at plinth, floors, roof
    lines = {(bl.level, bl.direction, bl.grid): bl for bl in beam_lines}
    for k in range(1, len(zs)):
        lev = names[k]
        for j in range(ny + 1):
            bl = lines[(lev, "X", chr(65 + j))]
            for i in range(nx):
                elems.append(_beam(b, E, G, "X", nid[(i, j, k)], nid[(i + 1, j, k)], bl, i, lev))
        for i in range(nx + 1):
            bl = lines[(lev, "Y", str(i + 1))]
            for j in range(ny):
                elems.append(_beam(b, E, G, "Y", nid[(i, j, k)], nid[(i, j + 1, k)], bl, j, lev))
    model = FrameModel(b, xs, ys, zs, names, nodes, nid, elems, diaphragm=list(range(2, len(zs))))
    return model


def _beam(b, E, G, kind, n1, n2, bl, span, lev):
    L = bl.spans[span]
    bw, D = bl.bw / 1000, bl.D / 1000
    A = bw * D
    Iy = 0.35 * bw * D ** 3 / 12        # vertical bending
    Iz = 0.35 * D * bw ** 3 / 12
    a_, b_ = max(bw, D), min(bw, D)
    J = 0.10 * (1 / 3) * (1 - 0.63 * b_ / a_) * a_ * b_ ** 3
    e = Element(kind, n1, n2, L, bl.bw, bl.D,
                {"line": bl.name, "level": lev, "grid": bl.grid, "span": span, "dir": kind})
    e.k = k_local(E, G, A, Iy, Iz, J, L)
    e.T = T_mat(LAMBDA[kind])
    e.udl = {"DL": bl.wd[span], "LL": bl.wl[span]}
    e.loads = {c: udl_local_loads(w, L) for c, w in e.udl.items()}
    return e


# --------------------------------------------------------------------------
def assemble(model: FrameModel):
    n = len(model.nodes) * 6
    K = np.zeros((n, n))
    for e in model.elems:
        kg = e.T.T @ e.k @ e.T
        dofs = np.r_[6 * e.n1:6 * e.n1 + 6, 6 * e.n2:6 * e.n2 + 6]
        K[np.ix_(dofs, dofs)] += kg
    return K


def reduction(model: FrameModel):
    """Matrix Tr (full DOFs × reduced DOFs): fixed base, rigid diaphragms (master at centre of mass)."""
    n_nodes = len(model.nodes)
    cols = []          # each reduced DOF → dict {full_dof: coefficient}
    names = []
    base_level = 0
    nodes_by_level = {}
    for (i, j, k), nd in model.nid.items():
        nodes_by_level.setdefault(k, []).append(nd)
    for k in sorted(nodes_by_level):
        if k == base_level:
            continue
        lvl_nodes = nodes_by_level[k]
        if k in model.diaphragm:
            xc, yc = model.cm[k]
            ux, uy, rz = {}, {}, {}
            for nd in lvl_nodes:
                x, y, _ = model.nodes[nd]
                ux[6 * nd + 0] = 1.0
                uy[6 * nd + 1] = 1.0
                rz[6 * nd + 0] = -(y - yc)
                rz[6 * nd + 1] = (x - xc)
                rz[6 * nd + 5] = 1.0
            for d_, nm in ((ux, "Ux"), (uy, "Uy"), (rz, "Rz")):
                cols.append(d_)
                names.append((nm, k))
            for nd in lvl_nodes:
                for loc in (2, 3, 4):
                    cols.append({6 * nd + loc: 1.0})
                    names.append((loc, nd))
        else:
            for nd in lvl_nodes:
                for loc in range(6):
                    cols.append({6 * nd + loc: 1.0})
                    names.append((loc, nd))
    Tr = np.zeros((6 * n_nodes, len(cols)))
    for c, d_ in enumerate(cols):
        for r, v in d_.items():
            Tr[r, c] = v
    model.Tr = Tr
    model.free_names = names
    return Tr


def solve_cases(model: FrameModel, cases: dict):
    """cases: name → (element-load case key or None, extra full nodal load vector or None,
    master loads {(name, level): value} or None). Returns full displacement vectors."""
    K = assemble(model)
    Tr = model.Tr if model.Tr is not None else reduction(model)
    Kr = Tr.T @ K @ Tr
    out = {}
    master_index = {nm: c for c, nm in enumerate(model.free_names) if isinstance(nm[0], str)}
    for name, (eload, F_full, master) in cases.items():
        F = np.zeros(K.shape[0]) if F_full is None else F_full.copy()
        if eload:
            for e in model.elems:
                if eload in e.loads:
                    pg = e.T.T @ e.loads[eload]
                    F[6 * e.n1:6 * e.n1 + 6] += pg[:6]
                    F[6 * e.n2:6 * e.n2 + 6] += pg[6:]
        Fr = Tr.T @ F
        if master:
            for key, v in master.items():
                Fr[master_index[key]] += v
        ur = np.linalg.solve(Kr, Fr)
        out[name] = Tr @ ur
    return out


def member_forces(model: FrameModel, u: np.ndarray, eload: str | None):
    """Local end forces of every element (12-vector: forces/moments exerted ON the element)."""
    res = []
    for e in model.elems:
        ug = np.r_[u[6 * e.n1:6 * e.n1 + 6], u[6 * e.n2:6 * e.n2 + 6]]
        f = e.k @ (e.T @ ug)
        if eload and eload in e.loads:
            f = f - e.loads[eload]
        res.append(f)
    return np.array(res)
