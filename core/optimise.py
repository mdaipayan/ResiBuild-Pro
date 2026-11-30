"""Frame-level optimisation of the RCC system (Stage A).

All member groups are sized together, because they are coupled:
  * beam depth → self weight → column and footing loads, wall height (brickwork);
  * column size → stiffness share of joint moments, footing size, fits in the wall or not;
  * concrete grade → every member;
  * strong-column weak-beam (IS 13920 Cl. 7.2.1) links beams and columns at each joint.

Method: hybrid discrete GA (tournament selection, uniform crossover, ordinal
"step" mutation, elitism) followed by a first-improvement local search over
±1 steps of every gene. Every candidate is checked with the full ResiBuild
engine (analysis → IS 456 design → foundations → quantities → BOQ).

Objective: civil-works cost from the BOQ (concrete, steel, formwork, excavation,
PCC, masonry, finishes) — so foundations and the brickwork lost to deeper beams
are included. Failing members and joint-rule violations are penalised.
"""
from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field, replace

from .estimate import boq, take_off
from .model import Building
from .pipeline import run_all

SLAB_T = [100, 110, 115, 120, 125, 130, 140, 150, 160, 175]
FCK = [20, 25, 30]
BEAM_B = [230, 300]
BEAM_D = list(range(300, 651, 25))
PLINTH_D = list(range(250, 501, 25))
COL_B = [230, 300, 350]
COL_D = [230, 300, 350, 400, 450, 500, 550, 600]


@dataclass
class Settings:
    rates: dict | None = None
    columns_in_wall: bool = True       # column width ≤ wall thickness (no projection into rooms)
    beams_in_wall: bool = True         # beam width ≤ wall thickness
    one_beam_size: bool = False        # same section for edge and interior beams (more repetition)
    one_col_size: bool = False         # same section for all columns
    scwb: bool | None = None           # strong-column weak-beam; None → on for zones III–V
    optimise_grade: bool = True
    optimise_slab: bool = True
    min_slab: float = 120.0            # practical minimums (site practice, crack control)
    min_col_D: float = 300.0
    min_plinth_D: float = 300.0
    grade_step: float = 400.0          # ₹/m³ per concrete grade step (M20 → M25 → M30)
    min_fck: float = 25.0              # IS 456 Table 5: M20 mild, M25 moderate exposure (buried footings)
    min_floor_freq: float = 0.0        # Hz; > 0 → every floor system frequency must reach this (traffic vibration)
    pop: int = 30
    generations: int = 40
    seed: int = 7
    max_evals: int = 1200


@dataclass
class Gene:
    name: str
    options: list
    label: str


def build_genes(b: Building, st: Settings):
    wall = b.wall_t
    bb = [v for v in BEAM_B if (v <= max(wall, 230) or not st.beams_in_wall)]
    cb = [v for v in COL_B if (v <= max(wall, 230) or not st.columns_in_wall)]
    if b.seismic_zone in ("III", "IV", "V"):
        cb = [v for v in cb if v >= 300] or [300]      # IS 13920 minimum dimension 300 mm
    cd = [v for v in COL_D if v >= max(min(cb), st.min_col_D)]
    genes = []
    if st.optimise_slab:
        genes.append(Gene("slab_t", [v for v in SLAB_T if v >= st.min_slab] or [SLAB_T[-1]], "Slab thickness (mm)"))
    if st.optimise_grade:
        genes.append(Gene("fck", [v for v in FCK if v >= st.min_fck] or [FCK[-1]], "Concrete grade (fck)"))
    beam_groups = ["beam"] if st.one_beam_size else ["edge", "interior"]
    for g in beam_groups:
        genes.append(Gene(f"{g}_b", bb, f"{g.capitalize()} beam width"))
        genes.append(Gene(f"{g}_D", BEAM_D, f"{g.capitalize()} beam depth"))
    genes.append(Gene("plinth_b", bb, "Plinth beam width"))
    genes.append(Gene("plinth_D", [v for v in PLINTH_D if v >= st.min_plinth_D] or [PLINTH_D[-1]],
                      "Plinth beam depth"))
    col_groups = ["col"] if st.one_col_size else ["Corner", "Edge", "Interior"]
    for g in col_groups:
        genes.append(Gene(f"{g}_cb", cb, f"{g} column b"))
        genes.append(Gene(f"{g}_cD", cd, f"{g} column D"))
    return genes


def decode(b: Building, genes, genome) -> Building:
    v = {g.name: g.options[k] for g, k in zip(genes, genome)}
    nb = replace(b, beam_groups={}, col_groups={})
    if "slab_t" in v:
        nb.slab_t = float(v["slab_t"])
    if "fck" in v:
        nb.fck = float(v["fck"])
    if "beam_b" in v:
        e = i = [v["beam_b"], v["beam_D"]]
    else:
        e, i = [v["edge_b"], v["edge_D"]], [v["interior_b"], v["interior_D"]]
    nb.beam_groups = {"edge": e, "interior": i, "plinth": [v["plinth_b"], v["plinth_D"]]}
    if "col_cb" in v:
        c = [v["col_cb"], v["col_cD"]]
        nb.col_groups = {"Corner": c, "Edge": c, "Interior": c}
    else:
        nb.col_groups = {t: [v[f"{t}_cb"], v[f"{t}_cD"]] for t in ("Corner", "Edge", "Interior")}
    nb.beam_b, nb.beam_D = float(i[0]), float(i[1])          # globals shown on setup page
    nb.col_b, nb.col_D = map(float, nb.col_groups["Interior"])
    return nb


def encode(b: Building, genes):
    """Nearest genome to the current (baseline) design."""
    def near(opts, x):
        return min(range(len(opts)), key=lambda k: abs(opts[k] - x))
    vals = {"slab_t": b.slab_t, "fck": b.fck}
    for g in ("beam", "edge", "interior"):
        bw, D = b.beam_size(g == "edge", 1)
        vals[f"{g}_b"], vals[f"{g}_D"] = bw, D
    vals["plinth_b"], vals["plinth_D"] = b.beam_size(True, 0)
    for t in ("Corner", "Edge", "Interior"):
        vals[f"{t}_cb"], vals[f"{t}_cD"] = b.col_size(t)
    vals["col_cb"], vals["col_cD"] = b.col_size("Interior")
    return tuple(near(g.options, vals[g.name]) for g in genes)


# --------------------------------------------------------------------------
def _beam_cap(area, bw, d, fck, fy):
    if area != area or area <= 0:
        return 0.0
    return 0.87 * fy * area * d * (1 - area * fy / (bw * d * fck)) / 1e6


def scwb_check(b: Building, res: dict) -> list:
    """IS 13920 Cl. 7.2.1: ΣMc ≥ 1.4 ΣMb at every first-floor joint (both directions).

    Returns a list of (joint, direction, ratio) with ratio < 1.4.
    Column capacity at the design axial load (strain compatibility) is used for the
    column above and below the joint.
    """
    level = "Floor 1" if b.n_storeys > 1 else "Roof"
    cols = {c["column"]: c for c in res["columns"]}
    bad = []
    for bm in res["beams"]:
        bl = bm["line"]
        if bl.level != level:
            continue
        n = len(bl.spans)
        for node in range(n + 1):
            name = f"{bl.grid}{node + 1}" if bl.direction == "X" else f"{chr(65 + node)}{bl.grid}"
            c = cols.get(name)
            if not c or c["status"] == "REVISE":
                continue
            Mc = 2 * (c.get("Mux1", 0) if bl.direction == "X" else c.get("Muy1", 0))
            caps = []
            left = bm["spans"][node - 1] if node > 0 else None
            right = bm["spans"][node] if node < n else None
            for sp, top_key in ((left, "top_right"), (right, "top_left")):
                if sp is None:
                    caps.append((0.0, 0.0))
                    continue
                d = sp["d"]
                caps.append((_beam_cap(sp[top_key]["area"], bl.bw, d, b.fck, b.fy),
                             _beam_cap(sp["bottom"]["area"], bl.bw, d, b.fck, b.fy)))
            # sway either way: hogging on one side + sagging on the other
            Mb = max(caps[0][0] + caps[1][1], caps[0][1] + caps[1][0])
            if Mb > 0 and Mc / Mb < 1.4:
                bad.append((name, bl.direction, Mc / Mb))
    return bad


def civil_cost(b: Building, res: dict, rates=None, grade_step=400.0) -> tuple:
    q = take_off(b, res)
    df = boq(q, rates, fck=b.fck, grade_step=grade_step)
    df = df[df["Unit"] != "LS"]                 # civil items only (the % add-ons scale with them)
    return float(df["Amount (₹)"].sum()), q, df


@dataclass
class Result:
    best: Building
    best_cost: float
    best_info: dict
    base: Building
    base_cost: float
    base_info: dict
    history: list = field(default_factory=list)       # (evaluations, best penalised cost)
    evals: int = 0
    seconds: float = 0.0
    genes: list = field(default_factory=list)
    best_genome: tuple = ()
    top: list = field(default_factory=list)            # [(cost, genome)] best feasible distinct designs


def optimise(b: Building, st: Settings | None = None, progress=None) -> Result:
    st = st or Settings()
    rng = random.Random(st.seed)
    genes = build_genes(b, st)
    use_scwb = st.scwb if st.scwb is not None else b.seismic_zone in ("III", "IV", "V")
    cache = {}
    t0 = time.time()
    state = {"evals": 0, "best": math.inf}
    history = []

    def evaluate(genome):
        genome = tuple(genome)
        if genome in cache:
            return cache[genome][0]
        nb = decode(b, genes, genome)
        res = run_all(nb)
        cost, q, df = civil_cost(nb, res, st.rates, st.grade_step)
        bad = scwb_check(nb, res) if use_scwb else []
        penalty = 0.10 * cost * res["n_revise"] + 0.02 * cost * len(bad)
        f_floor = None
        if st.min_floor_freq > 0:
            from .vibration import min_floor_frequency
            f_floor = min_floor_frequency(nb, res)
            if f_floor < st.min_floor_freq:
                penalty += 0.5 * cost * (st.min_floor_freq - f_floor) / st.min_floor_freq + 0.01 * cost
        total = cost + penalty
        cache[genome] = (total, {"cost": cost, "n_revise": res["n_revise"], "scwb_bad": bad, "f_floor": f_floor,
                                 "rcc": q["rcc_total"], "steel": q["steel_kg"], "boq": df})
        state["evals"] += 1
        if total < state["best"]:
            state["best"] = total
        history.append((state["evals"], state["best"]))
        if progress and state["evals"] % 5 == 0:
            progress(min(state["evals"] / st.max_evals, 1.0), state["evals"], state["best"])
        return total

    base_genome = encode(b, genes)
    # baseline = the user's current design exactly (not the nearest genome)
    base_res = run_all(b)
    base_cost, bq, bdf = civil_cost(b, base_res, st.rates, st.grade_step)
    base_info = {"cost": base_cost, "n_revise": base_res["n_revise"], "f_floor": None,
                 "scwb_bad": scwb_check(b, base_res) if use_scwb else [],
                 "rcc": bq["rcc_total"], "steel": bq["steel_kg"], "boq": bdf}

    # ---------------- GA ----------------
    def rand_genome():
        return tuple(rng.randrange(len(g.options)) for g in genes)

    def mutate(gn):
        gn = list(gn)
        pm = 1.5 / len(genes)
        for k, g in enumerate(genes):
            if rng.random() < pm:
                step = rng.choice([-2, -1, 1, 2])
                gn[k] = min(max(gn[k] + step, 0), len(g.options) - 1)
        return tuple(gn)

    pop = [base_genome] + [mutate(base_genome) for _ in range(st.pop // 3)]
    pop += [rand_genome() for _ in range(st.pop - len(pop))]
    for gen in range(st.generations):
        scored = sorted(pop, key=evaluate)
        if state["evals"] >= st.max_evals * 0.75:
            break
        new = scored[:2]                                    # elitism
        while len(new) < st.pop:
            p1 = min(rng.sample(scored, 3), key=evaluate)
            p2 = min(rng.sample(scored, 3), key=evaluate)
            child = tuple(a if rng.random() < 0.5 else c for a, c in zip(p1, p2)) if rng.random() < 0.9 else p1
            new.append(mutate(child))
        pop = new
    best = min(cache, key=lambda g: cache[g][0])

    # ---------------- local search (±1 step on each gene) ----------------
    improved = True
    while improved and state["evals"] < st.max_evals:
        improved = False
        for k, g in enumerate(genes):
            for step in (-1, 1, 2, -2):
                cand = list(best)
                cand[k] = cand[k] + step
                if not 0 <= cand[k] < len(g.options):
                    continue
                cand = tuple(cand)
                if evaluate(cand) < cache[best][0] - 1e-6:
                    best, improved = cand, True
                if state["evals"] >= st.max_evals:
                    break
    if progress:
        progress(1.0, state["evals"], cache[best][0])

    def ok(v):
        return (v["n_revise"] == 0 and not v["scwb_bad"]
                and (st.min_floor_freq <= 0 or (v["f_floor"] or 0) >= st.min_floor_freq))
    feas = sorted((v[0], g) for g, v in cache.items() if ok(v[1]))
    return Result(best=decode(b, genes, best), best_cost=cache[best][1]["cost"], best_info=cache[best][1],
                  base=b, base_cost=base_cost, base_info=base_info, history=history, evals=state["evals"],
                  seconds=time.time() - t0, genes=genes, best_genome=best, top=feas[:5])
