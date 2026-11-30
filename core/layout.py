"""Layout options: re-plan the rooms of a floor inside a FIXED column grid.

Idea (honest scope): the columns cannot move (they sit on the floor below), so rooms are placed on the
grid bays. Each free bay is used whole, split in two (at 40 / 50 / 60 %), or merged with a neighbour for a
large room. Rooms are assigned to the resulting cells by the Hungarian method on a cost made of
  * Vastu zone score of the cell centre (core.vastu rules),
  * size fit (target area, NBC minimum area and width — hard),
  * window: rooms that need daylight must touch an outside wall,
  * wet rooms only in allowed bays (to stack over the toilets below),
then improved by pair swaps for access (every room opens to a living / lobby cell, a bath may open to a
bedroom) and adjacency wishes (bath next to master bedroom, kitchen next to living, puja next to living).
Thousands of bay configurations are tried; the best different ones are returned as options.

What it does NOT do: door swings, furniture, elevations, non-rectangular rooms. Options are for the
engineer / architect to choose and refine.
"""
from __future__ import annotations

import io
import math
import random
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linear_sum_assignment

from .vastu import RULES, score as vastu_score

# how much a missing m² hurts, by room type (bedrooms and living matter most)
IMPORTANCE = {"Master bedroom": 1.5, "Living": 1.4, "Bedroom": 1.1, "Guest bedroom": 1.0, "Kids bedroom": 1.0,
              "Kitchen": 1.0, "Dining": 0.9, "Study": 0.8, "Toilet / bath": 0.5, "Store": 0.4, "Pooja": 0.4,
              "Open / lobby": 0.3, "Balcony / verandah": 0.3, "Staircase": 1.0, "Parking": 0.8,
              "Swimming pool": 0.8}
CIRCULATION = {"Living", "Open / lobby", "Dining", "Passage"}
WET = {"Toilet / bath"}
TYPES = list(RULES) + ["Passage"]

# minimum area (m²) and width (m) by type — NBC 2016 Part 3 style values (check local bye-laws)
MINS = {"Living": (9.5, 2.4), "Master bedroom": (9.5, 2.4), "Bedroom": (9.5, 2.4), "Guest bedroom": (9.5, 2.4),
        "Kids bedroom": (9.5, 2.4), "Study": (7.5, 2.1), "Dining": (7.5, 2.1), "Kitchen": (5.0, 1.8),
        "Toilet / bath": (1.8, 1.2), "Pooja": (1.2, 0.9), "Store": (1.5, 1.0), "Open / lobby": (2.0, 1.0),
        "Balcony / verandah": (2.0, 0.9), "Staircase": (4.0, 1.0), "Parking": (12.0, 2.5), "Passage": (0.0, 0.9),
        "Swimming pool": (3.0, 1.5)}
NEEDS_WINDOW = {"Living", "Master bedroom", "Bedroom", "Guest bedroom", "Kids bedroom", "Study", "Kitchen",
                "Dining", "Toilet / bath"}
COLOURS = {"Living": "#FFE082", "Open / lobby": "#E0E0E0", "Dining": "#FFCC80", "Kitchen": "#FFAB91",
           "Master bedroom": "#90CAF9", "Bedroom": "#BBDEFB", "Guest bedroom": "#B3E5FC", "Kids bedroom": "#B2EBF2",
           "Study": "#C5E1A5", "Toilet / bath": "#80CBC4", "Pooja": "#F8BBD0", "Store": "#D7CCC8",
           "Balcony / verandah": "#DCEDC8", "Staircase": "#BCAAA4", "Parking": "#CFD8DC", "Passage": "#F5F5F5",
           "Swimming pool": "#4FC3F7"}


@dataclass
class Room:
    name: str
    type: str
    target: float
    keep: bool = False              # keep at its current position
    x: float = 0.0                  # current centre / size (for keep)
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0
    allowed: tuple = ()             # allowed bay names for this room (e.g. wet stack), empty = any
    window: bool | None = None      # None = by type
    open_sky: bool = False          # kept open area (terrace / open hall): rooms next to it get daylight
    exclusive: bool = False         # its allowed bays are reserved: no other room may use them

    @property
    def min_area(self):
        return MINS.get(self.type, (1.0, 0.9))[0]

    @property
    def min_width(self):
        return MINS.get(self.type, (1.0, 0.9))[1]

    @property
    def needs_window(self):
        return self.type in NEEDS_WINDOW if self.window is None else bool(self.window)


@dataclass
class Cell:
    x0: float
    y0: float
    x1: float
    y1: float
    bays: tuple
    fixed: str | None = None        # name of a kept room
    light: tuple = ()               # sides with daylight: outside walls + 'open' (next to an open-to-sky area)

    @property
    def w(self):
        return self.x1 - self.x0

    @property
    def h(self):
        return self.y1 - self.y0

    @property
    def area(self):
        return self.w * self.h

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2

    @property
    def cy(self):
        return (self.y0 + self.y1) / 2


def bay_name(i, j):
    return f"S{i + 1}{chr(65 + j)}"


class _B:      # minimal object for vastu.zone_of
    def __init__(self, Lx, Ly):
        self.Lx, self.Ly = Lx, Ly


def zone(xg, yg, x, y, north):
    from .vastu import zone_of
    return zone_of(_B(xg[-1], yg[-1]), x, y, north)


# ---------------------------------------------------------------- reading rooms from a checked plan
def rooms_from_plan(plan) -> list:
    out = []
    for r in plan.rooms:
        name = r["name"].title()
        t = r.get("type") or "Open / lobby"
        nm = r["name"].upper()
        keep = False
        if "BALCONY" in nm or t == "Balcony / verandah":
            continue                                  # outside the grid (cantilever)
        sky = False
        if "OPEN" in nm or "PORCH" in nm or "LOBBY" in nm or "PASSAGE" in nm:
            t, keep = "Open / lobby", True
            sky = "OPEN" in nm or "TERRACE" in nm
        if "CHANGING" in nm or "DRESS" in nm:
            t = "Store"
        out.append(Room(name=name, type=t if t in RULES else "Open / lobby", target=round(r["area"], 1),
                        keep=keep, x=r["x"], y=r["y"], w=r["w"], h=r["h"], open_sky=sky))
    seen = {}
    for r in out:                                   # Bed Room, Bed Room 2 …
        seen[r.name] = seen.get(r.name, 0) + 1
        if seen[r.name] > 1:
            r.name = f"{r.name} {seen[r.name]}"
    return out


def pool_strip_rooms(xs, ys, depth, pool_w=2.8, pool_l=1.7, side="Top"):
    """Rooms for a new strip of bays (default at the back = top of the sheet) holding a pool + open terrace."""
    j = len(ys) if side == "Top" else 0
    names = tuple(bay_name(i, j) for i in range(len(xs)))
    total = sum(xs) * depth
    pool = Room("Swimming pool", "Swimming pool", round(pool_w * pool_l, 1), allowed=names, window=False,
                exclusive=True)
    terrace = Room("Back terrace", "Open / lobby", round(max(total - pool.target, 2.0), 1), allowed=names,
                   window=False, open_sky=True, exclusive=True)
    return pool, terrace


# ---------------------------------------------------------------- cells
def _snap_fixed(rooms, xg, yg):
    """Kept rooms → cells on the grid. Returns (fixed cells, used bay set, partial-bay splits, notes)."""
    cells, used, partial, notes = [], set(), {}, []
    nx, ny = len(xg) - 1, len(yg) - 1
    for r in rooms:
        if not r.keep:
            continue
        x0, x1, y0, y1 = r.x - r.w / 2, r.x + r.w / 2, r.y - r.h / 2, r.y + r.h / 2
        cover = []
        for i in range(nx):
            for j in range(ny):
                dx = min(x1, xg[i + 1]) - max(x0, xg[i])
                dy = min(y1, yg[j + 1]) - max(y0, yg[j])
                if dx > 0 and dy > 0:
                    cover.append((i, j, dx * dy / ((xg[i + 1] - xg[i]) * (yg[j + 1] - yg[j]))))
        whole = [(i, j) for i, j, f in cover if f >= 0.5]
        if whole:
            bx = [i for i, _ in whole]
            by = [j for _, j in whole]
            cells.append(Cell(xg[min(bx)], yg[min(by)], xg[max(bx) + 1], yg[max(by) + 1],
                              tuple(bay_name(i, j) for i, j in whole), fixed=r.name))
            used.update(whole)
            continue
        if not cover:
            notes.append(f"{r.name}: outside the column grid — left out.")
            continue
        i, j, _ = max(cover, key=lambda t: t[2])
        bw, bh = xg[i + 1] - xg[i], yg[j + 1] - yg[j]
        if r.w >= 0.7 * bw:          # full-width strip at the bottom or top of the bay
            f = min(max(r.h / bh, 0.25), 0.75)
            bottom = r.y < (yg[j] + yg[j + 1]) / 2
            ys = (yg[j], yg[j] + f * bh) if bottom else (yg[j + 1] - f * bh, yg[j + 1])
            cells.append(Cell(xg[i], ys[0], xg[i + 1], ys[1], (bay_name(i, j),), fixed=r.name))
            rest = (yg[j] + f * bh, yg[j + 1]) if bottom else (yg[j], yg[j + 1] - f * bh)
            partial[(i, j)] = Cell(xg[i], rest[0], xg[i + 1], rest[1], (bay_name(i, j),))
        elif r.h >= 0.7 * bh:
            f = min(max(r.w / bw, 0.25), 0.75)
            left = r.x < (xg[i] + xg[i + 1]) / 2
            xs = (xg[i], xg[i] + f * bw) if left else (xg[i + 1] - f * bw, xg[i + 1])
            cells.append(Cell(xs[0], yg[j], xs[1], yg[j + 1], (bay_name(i, j),), fixed=r.name))
            rest = (xg[i] + f * bw, xg[i + 1]) if left else (xg[i], xg[i + 1] - f * bw)
            partial[(i, j)] = Cell(rest[0], yg[j], rest[1], yg[j + 1], (bay_name(i, j),))
        else:
            cells.append(Cell(xg[i], yg[j], xg[i + 1], yg[j + 1], (bay_name(i, j),), fixed=r.name))
            notes.append(f"{r.name}: small kept room — given the whole bay {bay_name(i, j)}.")
        used.add((i, j))
    return cells, used, partial, notes


def _split(c: Cell, how: str, r: float):
    if how == "x":
        xm = c.x0 + r * c.w
        return [Cell(c.x0, c.y0, xm, c.y1, c.bays), Cell(xm, c.y0, c.x1, c.y1, c.bays)]
    ym = c.y0 + r * c.h
    return [Cell(c.x0, c.y0, c.x1, ym, c.bays), Cell(c.x0, ym, c.x1, c.y1, c.bays)]


SPLITS = [0.35, 0.4, 0.5, 0.6, 0.65]


def random_spec(c: Cell, rng, partial=False):
    """How to use one bay: whole, split once, or split once and one part again."""
    if partial:
        if rng.random() < 0.6 or min(c.w, c.h) < 2.0:
            return ("whole",)
        return ("x" if c.w >= c.h else "y", rng.choice([0.4, 0.5, 0.6]))
    o = rng.random()
    if o < 0.3:
        return ("whole",)
    how = rng.choice(["x", "y"]) if o < 0.5 else ("x" if c.w >= c.h else "y")
    r = rng.choice(SPLITS)
    if rng.random() < 0.25:
        return (how, r, rng.randrange(2), rng.choice([0.4, 0.5, 0.6]))
    return (how, r)


def apply_spec(c: Cell, spec):
    if spec[0] == "whole":
        return [c]
    parts = _split(c, spec[0], spec[1])
    if len(spec) == 4:
        k, r2 = spec[2], spec[3]
        p = parts[k]
        parts = parts[:k] + _split(p, "x" if p.w >= p.h else "y", r2) + parts[k + 1:]
    return parts


def bay_cell(xg, yg, i, j):
    return Cell(xg[i], yg[j], xg[i + 1], yg[j + 1], (bay_name(i, j),))


def random_genes(xg, yg, used, partial, rng, big_rooms=0):
    nx, ny = len(xg) - 1, len(yg) - 1
    free = [(i, j) for i in range(nx) for j in range(ny) if (i, j) not in used]
    merges, taken = [], set()
    order = free[:]
    rng.shuffle(order)
    for (i, j) in order:
        if len(merges) >= big_rooms or (i, j) in taken:
            continue
        nbr = [(i + 1, j), (i, j + 1)]
        rng.shuffle(nbr)
        for nb in nbr:
            if nb in free and nb not in taken and rng.random() < 0.6:
                merges.append(((i, j), nb))
                taken.update({(i, j), nb})
                break
    bays = {b: random_spec(bay_cell(xg, yg, *b), rng) for b in free if b not in taken}
    parts = {b: random_spec(c, rng, partial=True) for b, c in partial.items()}
    return {"merges": merges, "bays": bays, "partial": parts}


def mark_light(cells, xg, yg, sky=(), blocked=(), open_bays=()):
    """Daylight sides: outside walls (not blocked) + 'open' if next to an open-to-sky kept room or an open
    reserved strip (pool / terrace bays)."""
    ob = set(open_bays)

    def is_open(f):
        return f.fixed in sky or (ob and set(f.bays) <= ob)
    for c in cells:
        e = [x for x in outside_edges(c, xg, yg) if x not in blocked]
        if not is_open(c) and any(is_open(f) and f is not c and shared_edge(c, f) >= 0.9 for f in cells):
            e.append("open")
        c.light = tuple(e)
    return cells


def cells_from_genes(xg, yg, fixed_cells, partial, g, sky=(), blocked=(), open_bays=()):
    cells = list(fixed_cells)
    for (i, j), (a, b2) in g["merges"]:
        cells.append(Cell(xg[min(i, a)], yg[min(j, b2)], xg[max(i, a) + 1], yg[max(j, b2) + 1],
                          (bay_name(i, j), bay_name(a, b2))))
    for b, spec in g["partial"].items():
        cells.extend(apply_spec(partial[b], spec))
    for (i, j), spec in sorted(g["bays"].items()):
        cells.extend(apply_spec(bay_cell(xg, yg, i, j), spec))
    return mark_light(cells, xg, yg, sky, blocked, open_bays)


def mutate(g, xg, yg, partial, rng):
    g = {"merges": list(g["merges"]), "bays": dict(g["bays"]), "partial": dict(g["partial"])}
    r = rng.random()
    if r < 0.15 and g["merges"]:                         # undo a merge
        a, b = g["merges"].pop(rng.randrange(len(g["merges"])))
        for x in (a, b):
            g["bays"][x] = random_spec(bay_cell(xg, yg, *x), rng)
    elif r < 0.3:                                        # merge two neighbouring free bays
        keys = list(g["bays"])
        rng.shuffle(keys)
        for (i, j) in keys:
            nb = [(i + 1, j), (i, j + 1)]
            nb = [x for x in nb if x in g["bays"]]
            if nb:
                x = rng.choice(nb)
                g["bays"].pop((i, j))
                g["bays"].pop(x)
                g["merges"].append(((i, j), x))
                break
    elif r < 0.4 and g["partial"]:
        b = rng.choice(list(g["partial"]))
        g["partial"][b] = random_spec(partial[b], rng, partial=True)
    elif g["bays"]:
        b = rng.choice(list(g["bays"]))
        g["bays"][b] = ("whole",) if rng.random() < 0.35 else random_spec(bay_cell(xg, yg, *b), rng)
    return g


# ---------------------------------------------------------------- geometry helpers
def shared_edge(a: Cell, b: Cell, tol=1e-6) -> float:
    if abs(a.x1 - b.x0) < tol or abs(b.x1 - a.x0) < tol:
        return max(0.0, min(a.y1, b.y1) - max(a.y0, b.y0))
    if abs(a.y1 - b.y0) < tol or abs(b.y1 - a.y0) < tol:
        return max(0.0, min(a.x1, b.x1) - max(a.x0, b.x0))
    return 0.0


def outside_edges(c: Cell, xg, yg, tol=1e-6) -> list:
    e = []
    if abs(c.x0 - xg[0]) < tol:
        e.append("W")
    if abs(c.x1 - xg[-1]) < tol:
        e.append("E")
    if abs(c.y0 - yg[0]) < tol:
        e.append("S")
    if abs(c.y1 - yg[-1]) < tol:
        e.append("N")
    return e


# ---------------------------------------------------------------- scoring
@dataclass
class Weights:
    vastu: float = 1.0
    size: float = 1.0
    window: float = 1.5
    access: float = 1.5
    adjacency: float = 0.8
    reserved: tuple = ()            # bays only for rooms that list them in 'allowed'


def unary_cost(room: Room, c: Cell, xg, yg, north, W: Weights, blocked=()):
    if c.fixed:
        return 0.0 if c.fixed == room.name else 1e6
    if room.keep:
        return 1e6
    z = zone(xg, yg, c.cx, c.cy, north)
    vs = vastu_score(room.type, z) if room.type in RULES else 0
    cost = -W.vastu * vs + (W.vastu * 2.5 if vs < 0 else 0.0)     # an 'avoid' zone costs extra
    if c.area < room.min_area * 0.98 or min(c.w, c.h) < room.min_width * 0.98:
        cost += 20.0
    rel = (c.area - room.target) / max(room.target, 1.0)
    imp = IMPORTANCE.get(room.type, 0.7)
    cost += W.size * imp * (8.0 * -rel if rel < 0 else 1.0 * rel)  # too small is worse than too big
    if rel < -0.25:
        cost += W.size * imp * 3.0
    if room.needs_window:
        if not c.light:
            cost += W.window * 3.0
    if room.allowed and not set(c.bays) & set(room.allowed):
        cost += 50.0
    if W.reserved and set(c.bays) & set(W.reserved) and not set(c.bays) <= set(room.allowed):
        cost += 50.0
    return cost


def evaluate(rooms, cells, assign, xg, yg, north, W: Weights, blocked=()):
    """assign: dict cell index → room index (or absent = passage). Returns (cost, details)."""
    occ = {ci: rooms[ri] for ci, ri in assign.items()}
    total = sum(unary_cost(rooms[ri], cells[ci], xg, yg, north, W, blocked) for ci, ri in assign.items())
    m = len(cells)
    adj = [[shared_edge(cells[a], cells[b]) for b in range(m)] for a in range(m)]

    def typ(ci):
        return occ[ci].type if ci in occ else "Passage"

    access_fail, adj_ok = [], []
    for ci, r in occ.items():
        if r.type in CIRCULATION or cells[ci].fixed:
            continue
        ok = any(adj[ci][cj] >= 0.9 and typ(cj) in CIRCULATION for cj in range(m) if cj != ci)
        if not ok and r.type in WET | {"Store", "Pooja"}:
            ok = any(adj[ci][cj] >= 0.75 and typ(cj) in {"Master bedroom", "Bedroom", "Guest bedroom",
                                                       "Kids bedroom", "Kitchen", "Living"} for cj in range(m))
        if not ok:
            access_fail.append(r.name)
            total += W.access * 4.0

    def near(t1, t2s, need=0.9):
        for ci, r in occ.items():
            if r.type == t1:
                if any(adj[ci][cj] >= need and typ(cj) in t2s for cj in range(m) if cj != ci):
                    return True
        return False
    wishes = [("Bath next to master bedroom", "Master bedroom", {"Toilet / bath"}, 2.0),
              ("Kitchen next to living / dining", "Kitchen", {"Living", "Dining", "Open / lobby"}, 1.5),
              ("Puja next to living", "Pooja", {"Living", "Open / lobby", "Dining"}, 1.0),
              ("Dress / store next to master bedroom", "Store", {"Master bedroom"}, 0.5)]
    for label, t1, t2s, wgt in wishes:
        if any(r.type == t1 for r in occ.values()):
            if near(t1, t2s):
                adj_ok.append(label)
                total -= W.adjacency * wgt
            else:
                total += W.adjacency * wgt * 0.5
    # unused area (passages) beyond 12 % of the floor is wasted space
    floor = (xg[-1] - xg[0]) * (yg[-1] - yg[0])
    spare = sum(cells[ci].area for ci in range(m) if ci not in occ)
    if spare > 0.10 * floor:
        total += (spare - 0.10 * floor) / floor * 40
    return total, {"access_fail": access_fail, "adjacency": adj_ok, "spare": spare}


def _assign(rooms, cells, xg, yg, north, W, blocked):
    n, m = len(rooms), len(cells)
    if m < n:
        return None
    C = np.array([[unary_cost(r, c, xg, yg, north, W, blocked) for c in cells] for r in rooms])
    ri, ci = linear_sum_assignment(C)
    if C[ri, ci].max() >= 1e5:
        return None
    return {int(c): int(r) for r, c in zip(ri, ci)}, float(C[ri, ci].sum())


def _improve(rooms, cells, assign, xg, yg, north, W, blocked, passes=3):
    best, _ = evaluate(rooms, cells, assign, xg, yg, north, W, blocked)
    m = len(cells)
    for _ in range(passes):
        improved = False
        for a in range(m):
            for b in range(a + 1, m):
                if cells[a].fixed or cells[b].fixed:
                    continue
                ra, rb = assign.get(a), assign.get(b)
                if ra is None and rb is None:
                    continue
                new = dict(assign)
                new.pop(a, None)
                new.pop(b, None)
                if ra is not None:
                    new[b] = ra
                if rb is not None:
                    new[a] = rb
                c, _ = evaluate(rooms, cells, new, xg, yg, north, W, blocked)
                if c < best - 1e-9:
                    best, assign, improved = c, new, True
        if not improved:
            break
    return assign, best


def _score_genes(g, rooms, xg, yg, fixed_cells, partial, north, W, blocked, sky=()):
    cells = cells_from_genes(xg, yg, fixed_cells, partial, g, sky, blocked, W.reserved)
    res = _assign(rooms, cells, xg, yg, north, W, blocked)
    if res is None:
        return None
    assign, _ = res
    cost, _ = evaluate(rooms, cells, assign, xg, yg, north, W, blocked)
    return cost, cells, assign


def generate(xg, yg, rooms: list, north: float = 0.0, n_options: int = 4, tries: int = 1500,
             seed: int = 1, W: Weights | None = None, blocked=(), climb_steps: int = 120) -> dict:
    """Phase 1: random bay layouts. Phase 2: hill-climb the best ones (change one bay at a time)."""
    from dataclasses import replace as _rep
    W = _rep(W or Weights(), reserved=tuple(sorted({b for r in rooms if r.exclusive for b in r.allowed})))
    rng = random.Random(seed)
    fixed_cells, used, partial, notes = _snap_fixed(rooms, xg, yg)
    sky = {r.name for r in rooms if r.keep and r.open_sky}
    bay_areas = [(xg[i + 1] - xg[i]) * (yg[j + 1] - yg[j]) for i in range(len(xg) - 1) for j in range(len(yg) - 1)]
    big = sum(1 for r in rooms if not r.keep and r.target > max(bay_areas) * 1.15)
    pool = []
    for t in range(tries):
        g = random_genes(xg, yg, used, partial, rng, big_rooms=big if t % 3 else big + 1)
        sc = _score_genes(g, rooms, xg, yg, fixed_cells, partial, north, W, blocked, sky)
        if sc:
            pool.append((sc[0], g))
    pool.sort(key=lambda p: p[0])
    climbed = []
    starts, seen = [], set()
    for cost, g in pool:
        k = repr(sorted(g["bays"].items())) + repr(g["merges"])
        if k not in seen:
            seen.add(k)
            starts.append((cost, g))
        if len(starts) >= max(10, 3 * n_options):
            break
    for cost, g in starts:
        for _ in range(climb_steps):
            g2 = mutate(g, xg, yg, partial, rng)
            sc = _score_genes(g2, rooms, xg, yg, fixed_cells, partial, north, W, blocked, sky)
            if sc and sc[0] < cost - 1e-9:
                cost, g = sc[0], g2
        climbed.append((cost, g))
    finals = []
    for cost, g in climbed + pool[:20]:
        cells = cells_from_genes(xg, yg, fixed_cells, partial, g, sky, blocked, W.reserved)
        res = _assign(rooms, cells, xg, yg, north, W, blocked)
        if res is None:
            continue
        a2, c2 = _improve(rooms, cells, res[0], xg, yg, north, W, blocked)
        finals.append((c2, cells, a2))
    finals.sort(key=lambda f: f[0])
    options, sigs = [], []
    key_types = {"Master bedroom", "Kitchen", "Living", "Bedroom", "Dining"}
    for cost, cells, assign in finals:
        # options must differ in WHICH BAY the main rooms use, not just in small splits
        sig = tuple(sorted((rooms[ri].name, cells[ci].bays)
                           for ci, ri in assign.items() if rooms[ri].type in key_types))
        if sig in sigs:
            continue
        sigs.append(sig)
        options.append(describe(rooms, cells, assign, xg, yg, north, W, cost, blocked))
        if len(options) >= n_options:
            break
    return {"options": options, "notes": notes, "tried": len(pool) + len(starts) * climb_steps}


def describe(rooms, cells, assign, xg, yg, north, W, cost, blocked=()):
    _, det = evaluate(rooms, cells, assign, xg, yg, north, W, blocked)
    rows = []
    vs = []
    for ci, c in enumerate(cells):
        r = rooms[assign[ci]] if ci in assign else None
        t = r.type if r else "Passage"
        z = zone(xg, yg, c.cx, c.cy, north)
        sc = vastu_score(t, z) if t in RULES else None
        if r is not None and t in RULES and not c.fixed:
            vs.append(sc)
        size_ok = r is None or (c.area >= r.min_area * 0.98 and min(c.w, c.h) >= r.min_width * 0.98)
        win = list(c.light)
        in_strip = bool(W.reserved) and set(c.bays) <= set(W.reserved)
        label = r.name if r else ("Terrace (open)" if in_strip else "Passage / lobby")
        rows.append({"cell": ci, "Room": label, "Type": t if r or not in_strip else "Open / lobby",
                     "Size (m)": f"{c.w:.2f} × {c.h:.2f}", "Area (m²)": round(c.area, 1),
                     "Target (m²)": r.target if r else None, "Zone": z, "Vastu": sc,
                     "Size OK": size_ok, "Outside wall": ",".join(win) or "—",
                     "Window OK": (not r) or (not r.needs_window) or bool(win),
                     "Bays": ",".join(c.bays), "Kept": bool(c.fixed),
                     "x0": c.x0, "y0": c.y0, "x1": c.x1, "y1": c.y1})
    vastu_pct = 100 * np.mean([(s + 2) / 4 for s in vs]) if vs else 0
    placed = [x for x in rows if x["Room"] not in ("Passage / lobby", "Terrace (open)")]
    return {"cost": cost, "rows": rows, "vastu_pct": float(vastu_pct),
            "size_ok": sum(x["Size OK"] for x in placed), "window_ok": sum(x["Window OK"] for x in placed),
            "n": len(placed), "access_fail": det["access_fail"], "adjacency": det["adjacency"],
            "spare": det["spare"]}


# ---------------------------------------------------------------- drawing
def draw(option: dict, xg, yg, title: str = "", north: float = 0.0, road: str = "", scale: int = 70) -> bytes:
    from PIL import Image, ImageDraw
    from .fonts import font
    W_m, H_m = xg[-1] - xg[0], yg[-1] - yg[0]
    mg = 90
    Wp, Hp = int(W_m * scale) + 2 * mg, int(H_m * scale) + 2 * mg + 50
    im = Image.new("RGB", (Wp, Hp), "white")
    d = ImageDraw.Draw(im)

    def P(x, y):
        return mg + (x - xg[0]) * scale, mg + 50 + (yg[-1] - y) * scale

    if title:
        d.text((mg, 18), title, fill="#0D47A1", font=font(26, True))
    for r in option["rows"]:
        x0, y0 = P(r["x0"], r["y1"])
        x1, y1 = P(r["x1"], r["y0"])
        col = COLOURS.get(r["Type"], "#EEEEEE")
        d.rectangle([x0, y0, x1, y1], fill=col, outline="#37474F", width=4)
        if r["Kept"]:
            for k in range(int(x0), int(x1), 14):
                d.line([(k, y1 - 3), (min(k + 10, x1), y1 - 13)], fill="#90A4AE", width=1)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        lines = [r["Room"], r["Size (m)"] + " m"]
        if r["Vastu"] is not None and r["Room"] not in ("Passage / lobby", "Terrace (open)"):
            mark = "✓" if r["Vastu"] >= 1 else ("✗" if r["Vastu"] < 0 else "•")
            lines.append(f"{r['Zone']} {mark}")
        if not r["Window OK"]:
            lines.append("no window!")
        # largest font (17 → 9) at which every line fits inside the cell
        box_w, box_h = (x1 - x0) - 10, (y1 - y0) - 8
        fs = 17
        while fs > 9:
            widths = [d.textlength(t, font=font(fs + 1 if k == 0 else fs, k == 0)) for k, t in enumerate(lines)]
            if max(widths) <= box_w and len(lines) * (fs + 5) <= box_h:
                break
            fs -= 1
        while len(lines) > 1 and len(lines) * (fs + 5) > box_h:
            lines = lines[:-1]
        hh = len(lines) * (fs + 5)
        for k, t in enumerate(lines):
            bold = k == 0
            colr = "#B71C1C" if t == "no window!" or t.endswith("✗") else ("#1B5E20" if t.endswith("✓") else "#212121")
            d.text((cx, cy - hh / 2 + k * (fs + 5) + fs / 2), t, fill=colr, font=font(fs if k else fs + 1, bold),
                   anchor="mm")
    # grid and columns
    for x in xg:
        a, b = P(x, yg[0]), P(x, yg[-1])
        d.line([a, b], fill="#B0BEC5", width=1)
    for y in yg:
        a, b = P(xg[0], y), P(xg[-1], y)
        d.line([a, b], fill="#B0BEC5", width=1)
    for x in xg:
        for y in yg:
            cx, cy = P(x, y)
            d.rectangle([cx - 9, cy - 9, cx + 9, cy + 9], fill="#263238")
    # dimensions
    for k in range(len(xg) - 1):
        a, _ = P(xg[k], yg[0])
        b, yb = P(xg[k + 1], yg[0])
        d.text(((a + b) / 2, yb + 28), f"{xg[k + 1] - xg[k]:.2f}", fill="#455A64", font=font(15), anchor="mm")
    for k in range(len(yg) - 1):
        xa, a = P(xg[0], yg[k])
        _, b = P(xg[0], yg[k + 1])
        d.text((xa - 40, (a + b) / 2), f"{yg[k + 1] - yg[k]:.2f}", fill="#455A64", font=font(15), anchor="mm")
    # north arrow
    ax, ay = Wp - 55, 60
    ang = math.radians(north)
    tip = (ax + 28 * math.sin(ang), ay - 28 * math.cos(ang))
    tail = (ax - 22 * math.sin(ang), ay + 22 * math.cos(ang))
    d.line([tail, tip], fill="#C62828", width=4)
    d.ellipse([tip[0] - 5, tip[1] - 5, tip[0] + 5, tip[1] + 5], fill="#C62828")
    d.text((tip[0], tip[1] - 16), "N", fill="#C62828", font=font(18, True), anchor="mm")
    if road:
        side = {"Bottom": (Wp / 2, Hp - 22), "Top": (Wp / 2, mg + 30), "Left": (30, Hp / 2), "Right": (Wp - 40, Hp / 2)}
        if road in side:
            d.text(side[road], "ROAD", fill="#6D4C41", font=font(18, True), anchor="mm")
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()
