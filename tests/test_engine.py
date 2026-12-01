"""Checks against hand calculations."""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import is456 as code
from core.analysis import solve_continuous_beam
from core.design import design_slab_panel, panel_case
from core.model import Building
from core.pipeline import run_all


def test_two_span_beam():
    # two equal spans, UDL w: support moment wL²/8, reactions 3wL/8, 10wL/8
    em, r = solve_continuous_beam([4, 4], [10, 10])
    assert math.isclose(-em[0][1], 10 * 16 / 8, rel_tol=1e-9)
    assert list(r.round(6)) == [15, 50, 15]


def test_three_span_beam():
    # three equal spans: interior support moment 0.1 wL²
    em, _ = solve_continuous_beam([5, 5, 5], [12, 12, 12])
    assert math.isclose(-em[0][1], 0.1 * 12 * 25, rel_tol=1e-9)


def test_ast_and_rlim():
    # Fe415, M20: R_lim = 2.76 N/mm² (SP-16)
    assert math.isclose(code.R_lim(20, 415), 2.76, abs_tol=0.01)
    # Fe500, M25: 3.33
    assert math.isclose(code.R_lim(25, 500), 3.33, abs_tol=0.02)
    # M = 0.87 fy Ast d (1 - Ast fy / (b d fck)) must be satisfied
    Ast = code.ast_required(100, 230, 400, 20, 415)
    M = 0.87 * 415 * Ast * 400 * (1 - Ast * 415 / (230 * 400 * 20)) / 1e6
    assert math.isclose(M, 100, rel_tol=1e-3)  # IS uses 4.6 (rounded)


def test_tau_c_table19():
    # IS 456 Table 19, M20: pt 0.5 → 0.48, pt 1.0 → 0.62
    assert math.isclose(code.tau_c(0.5, 20), 0.48, abs_tol=0.01)
    assert math.isclose(code.tau_c(1.0, 20), 0.62, abs_tol=0.01)


def test_panel_cases():
    b = Building(x_spans=[3.6, 4.2, 3.6], y_spans=[3.9, 4.5, 3.9])
    assert panel_case(b, 1, 1)[0] == 1      # interior
    assert panel_case(b, 0, 0)[0] == 4      # corner
    b1 = Building(x_spans=[4.0], y_spans=[5.0])
    assert panel_case(b1, 0, 0)[0] == 9     # single panel


def test_slab_moment_case9():
    b = Building(x_spans=[4.0], y_spans=[4.0], n_storeys=1)
    p = design_slab_panel(b, 0, 0, roof=True)
    wu = p["wu"]
    assert math.isclose(p["moments"]["short_pos"], 0.056 * wu * 16, rel_tol=1e-6)


def test_full_run_default_house():
    res = run_all(Building())
    assert res["n_revise"] == 0
    # global equilibrium: sum of column service loads = all loads applied
    total_cols = sum(c["P_beams"] for c in res["col_loads"])
    total_beams = sum(sum((d + l) * L for d, l, L in zip(bl.wd, bl.wl, bl.spans)) for bl in res["lines"])
    assert math.isclose(total_cols, total_beams, rel_tol=1e-9)


def test_g_plus_2_runs():
    res = run_all(Building(n_storeys=3, x_spans=[4.5, 4.5], y_spans=[4.0, 5.0, 4.0]))
    assert res["n_members"] > 0


# ---------------- foundations ----------------
from core.foundations import combined, design_foundations, strap


def _col(name, x, y, P):
    return {"column": name, "x": x, "y": y, "P_service": P, "Pu": 1.5 * P, "type": "Edge", "P_self": 0}


def test_combined_rectangular_centroid():
    # textbook: P1 = 600, P2 = 900 kN at 4 m, no boundary → footing centroid on the resultant
    b = Building(sbc=200)
    c1, c2 = _col("A1", 0, 0, 600), _col("A2", 4, 0, 900)
    f = combined(b, c1, c2, "X")
    xs = [p[0] for p in f["polygon"]]
    centre = (min(xs) + max(xs)) / 2
    assert math.isclose(centre, 900 * 4 / 1500, abs_tol=0.01)          # x̄ = 2.4 m
    assert f["plan_area"] >= 1.1 * 1500 / 200 - 1e-6
    d = f["diagram"]
    assert abs(d["V"][-1]) < 0.5 and abs(d["M"][-1]) < 1.0              # equilibrium closes


def test_combined_trapezoidal_at_boundary():
    # heavy column at the property line → trapezoid, wide end at the heavy column
    b = Building(sbc=150)
    c1, c2 = _col("A1", 0, 0, 900), _col("A2", 4, 0, 500)
    f = combined(b, c1, c2, "X", flush1=True)
    assert f["type"] == "Combined (trapezoidal)"
    assert f["B1"] > f["B2"]
    assert min(p[0] for p in f["polygon"]) >= -(b.col_D / 2000 + b.boundary_gap) - 1e-9


def test_strap_lever_rule():
    # R1 = P1·l / (l − e)  (moments about the interior column)
    b = Building(sbc=150)
    c1, c2 = _col("A1", 0, 0, 500), _col("A2", 4.5, 0, 800)
    f = strap(b, c1, [{"dir": "X", "sign": 1, "to": c2}])
    e = f["L"] / 2 - b.col_D / 2000
    assert math.isclose(f["R1"], 500 * 4.5 / (4.5 - e), rel_tol=1e-9)
    assert 1.1 * f["R1"] / f["plan_area"] <= b.sbc + 1e-6
    d = f["diagram"]
    assert abs(d["V"][-1]) < 0.5 and abs(d["M"][-1]) < 1.0


def test_auto_selection_with_boundaries():
    res = run_all(Building(boundary_left=True, boundary_bottom=True))
    types = {f["id"]: f["type"] for f in res["footings"]}
    assert types["SF-A1"].endswith("2 straps")                  # corner on two boundaries
    assert all(t.startswith("Strap") for k, t in types.items() if k[3] == "A" or k.endswith("1"))
    covered = sorted(c for f in res["footings"] for c in f["columns"])
    assert len(covered) == len(set(covered)) == Building().n_columns   # every column exactly once


def test_dummy_column_lever():
    from core.foundations import dummy_column
    b = Building(sbc=150, dummy_offset=0.6)
    c1, c2 = _col("A1", 0, 0, 300), _col("A2", 3.6, 0, 600)
    f = dummy_column(b, c1, {"dir": "X", "sign": 1, "to": c2}, w_plinth_u=0.0)
    a = f["transfer"]["a"]
    assert math.isclose(f["transfer"]["Rd"], 300 * 3.6 / (3.6 - a), rel_tol=1e-9)
    d = f["diagram"]
    assert abs(d["V"][-1]) < 0.5 and abs(d["M"][-1]) < 1.0
    # hogging at the dummy column ≈ Pu1·a (column loads spread over their width → a little less)
    assert 0.85 * 450 * a <= f["transfer"]["Mu"] <= 1.0 * 450 * a
    # dummy footing must stay inside the property line
    assert min(p[0] for p in f["polygon"]) >= -(b.col_D / 2000 + b.boundary_gap) - 1e-9


# ---------------- optimiser ----------------
def test_group_sizes_flow_through():
    b = Building(beam_groups={"edge": [230, 500], "interior": [230, 400], "plinth": [230, 300]},
                 col_groups={"Corner": [230, 300], "Edge": [230, 350], "Interior": [230, 450]})
    res = run_all(b)
    lines = {bl.name: bl for bl in res["lines"]}
    assert lines["Beam A (X-dir) – Floor 1"].D == 500       # edge
    assert lines["Beam B (X-dir) – Floor 1"].D == 400       # interior
    assert lines["Beam B (X-dir) – Plinth"].D == 300        # plinth
    sizes = {c["column"]: c["size"] for c in res["columns"]}
    assert sizes["A1"] == (230, 300) and sizes["B2"] == (230, 450)


def test_optimiser_not_worse_than_baseline():
    from core.optimise import Settings, optimise
    r = optimise(Building(), Settings(pop=10, generations=4, max_evals=60))
    assert r.best_info["n_revise"] == 0
    assert r.best_cost <= r.base_cost + 1e-6
    assert r.best.fck >= 25                                  # moderate exposure minimum


# ---------------- vibration ----------------
def test_slab_frequency_simply_supported_plate():
    from core.vibration import slab_frequency
    b = Building(x_spans=[4.0], y_spans=[4.0], n_storeys=1, fck=25, slab_t=125)
    f, d = slab_frequency(b, 0, 0, True)
    E = 1.2 * 5000 * 5 * 1e6
    D = E * 0.125 ** 3 / (12 * 0.96)
    m = (0.125 * 25 + 1.5 + 0.1 * 1.5) * 1000 / 9.81
    assert math.isclose(f, math.pi / 2 * math.sqrt(D / m) * (2 / 16), rel_tol=1e-9)


def test_bornitz_attenuation_and_limits():
    from core.vibration import din_limit, evdv, ppv_at
    b = Building(road_side="Bottom (grid A)", ppv_measured=2.0, ppv_ref_distance=5.0)
    assert math.isclose(ppv_at(b, 5.0), 2.0, rel_tol=1e-9)
    assert ppv_at(b, 20.0) < 2.0 * (5 / 20) ** 0.5           # geometric + material damping
    assert din_limit(5, False) == 5 and din_limit(50, False) == 15 and din_limit(5, True) == 3
    # eVDV scales with (n·t)^0.25
    assert math.isclose(evdv(1.0, 10, 160, 1) / evdv(1.0, 10, 10, 1), 2.0, rel_tol=1e-9)


def test_vibration_assessment_runs():
    from core.vibration import assess
    b = Building(road_side="Bottom (grid A)", road_distance=4.0)
    a = assess(b, run_all(b))
    assert a["front"]["column"][0] == "A"                      # row A faces the road
    assert all(3 < f["f_sys"] < 40 for f in a["floors"])


# ---------------- 3D frame & IS 1893 ----------------
def test_sa_g_and_period():
    from core.seismic import sa_g
    assert sa_g(0.05, "II (medium)") == 2.5          # equivalent static: no (1+15T) ramp (Cl. 6.4.2 a)
    assert math.isclose(sa_g(5.0, "I (rock/hard)"), 0.25)
    assert sa_g(0.3, "II (medium)") == 2.5
    assert math.isclose(sa_g(1.0, "II (medium)"), 1.36)
    assert math.isclose(sa_g(1.0, "III (soft)"), 1.67)


def test_frame_equilibrium_and_base_shear():
    from core.seismic import analyse
    b = Building(n_storeys=3, seismic_zone="III")
    s = analyse(b, run_all(b))
    Rz = s["equilibrium"]["DL"][2]
    assert math.isclose(Rz, s["applied_DL"], rel_tol=1e-6)
    assert math.isclose(-s["equilibrium"]["EQX+e"][0], s["dir"]["X"]["VB"], rel_tol=1e-6)
    assert math.isclose(-s["equilibrium"]["EQY+e"][1], s["dir"]["Y"]["VB"], rel_tol=1e-6)
    # storey shear at the top storey equals the roof force
    assert math.isclose(s["storeys"][-1]["Vx"], s["Q"]["X"][-1], rel_tol=1e-9)


def test_single_storey_sway_matches_hand_formula():
    """One-bay, ground-only frame, rigid diaphragm, beams much stiffer than columns →
    lateral stiffness ≈ Σ 12EI/h³ of the storey above plinth (fixed-fixed columns)."""
    from core.frame3d import build_model, reduction, solve_cases
    b = Building(x_spans=[4.0], y_spans=[4.0], n_storeys=1, col_b=300, col_D=300, beam_b=300, beam_D=1200)
    res = run_all(b)
    m = build_model(b, res["lines"])
    m.cm = {k: (2.0, 2.0) for k in range(len(m.zs))}
    m.diaphragm = [2]
    reduction(m)
    U = solve_cases(m, {"P": (None, None, {("Ux", 2): 100.0})})["P"]
    roof = [nd for (i, j, k), nd in m.nid.items() if k == 2]
    plinth = [nd for (i, j, k), nd in m.nid.items() if k == 1]
    drift = U[6 * roof[0]] - U[6 * plinth[0]]
    E = 5000 * math.sqrt(b.fck) * 1000
    I = 0.7 * 0.3 ** 4 / 12
    h = b.floor_height
    k_hand = 4 * 12 * E * I / h ** 3
    # the plinth level also moves; the storey drift should be close to V / k_hand (beams nearly rigid)
    assert 0.85 < (100.0 / k_hand) / drift < 1.15


# ---------------- frame-based design + IS 13920 ----------------
def test_frame_design_passes_independent_recheck():
    from core.seismic import analyse
    # 350 mm: IS 13920 Amd 1 needs column ≥ 20 × largest beam bar (16 mm → 320 mm)
    for b in (Building(), Building(n_storeys=3, seismic_zone="III", col_b=350, col_D=450)):
        res = run_all(b)
        assert res["basis"] == "frame" and res["n_revise"] == 0
        s = analyse(b, res)
        assert s["n_col_fail"] == 0 and s["n_beam_fail"] == 0


def test_is13920_rules_applied():
    b = Building(n_storeys=3, seismic_zone="III", col_b=300, col_D=450)
    res = run_all(b)
    for bm in res["beams"]:
        for sp in bm["spans"]:
            top = max(sp["top_left"]["area"], sp["top_right"]["area"])
            assert sp["bottom"]["area"] >= 0.5 * top - 1e-6                 # bottom ≥ 50% top at supports
            assert sp["shear"]["spacing_end"] <= 100                        # confined hoops near supports
    for c in res["columns"]:
        assert c["scwb"] is None or c["scwb"] >= 1.4                        # strong column – weak beam
        assert c["pitch_end"] <= 100


def test_small_columns_rejected_in_zone_iii():
    res = run_all(Building(seismic_zone="III", col_b=230, col_D=450))
    assert all(c["status"] == "REVISE" for c in res["columns"])          # IS 13920 minimum dimension 300 mm


def test_footing_pressure_under_earthquake():
    from core.framedesign import _pressure
    # concentric: P/A ; inside kern: linear formula
    assert math.isclose(_pressure(100, 0, 0, 2, 2), 25.0)
    assert math.isclose(_pressure(100, 20, 0, 2, 2), 100 / 4 * (1 + 6 * 0.2 / 2))
    # outside kern: Meyerhof effective area
    assert math.isclose(_pressure(100, 50, 0, 2, 2), 100 / ((2 - 1.0) * 2))


# ---------------- existing building + new floor ----------------
def test_light_storey_equilibrium():
    from core.seismic import analyse
    b = Building(design_basis="Gravity only (continuous beams)")
    r = run_all(b)
    pts = {c["column"]: (20.0, 10.0) for c in r["col_loads"]}
    s = analyse(b, r, check_members=False, extra={"roof_points": pts, "storey_h": 3.0})
    assert math.isclose(s["equilibrium"]["DL"][2], s["applied_DL"], rel_tol=1e-6)
    assert math.isclose(-s["equilibrium"]["EQX+e"][0], s["dir"]["X"]["VB"], rel_tol=1e-6)
    assert abs(s["equilibrium"]["EQX+e"][2]) < 1e-6              # overturning couple is self-balanced
    assert s["Wv"] == 20.0 * len(pts)


def test_knowledge_factor_and_corrosion_reduce_capacity():
    from core.existing import assess_all
    base = assess_all(Building(), 14000)["options"]["A"]
    worse = assess_all(Building(survey={"knowledge": "Limited (sizes measured, bars assumed)", "corrosion": 20}),
                       14000)["options"]["A"]
    assert worse["n_fail"] >= base["n_fail"]
    assert max(r["DCR"] for r in worse["chk"]["cols"]) > max(r["DCR"] for r in base["chk"]["cols"])


def test_new_rcc_storey_is_heavier_than_light_storey():
    from core.existing import assess_all
    o = assess_all(Building(), 14000)["options"]
    fb = max(r["DCR"] for r in o["B"]["chk"]["footings"])
    fc = max(r["DCR"] for r in o["C"]["chk"]["footings"])
    assert fb > fc
    # every failing column of option B gets a jacket that brings DCR ≤ 1
    for it in o["B"]["items"]:
        if it["Member"].startswith("Column") and it["DCR after"] == it["DCR after"]:
            assert it["DCR after"] <= 1.0


# ---------------- Vastu ----------------
def test_vastu_zones_and_rotation():
    from core.vastu import zone_of
    b = Building(x_spans=[3.0, 3.0, 3.0], y_spans=[3.0, 3.0, 3.0])
    assert zone_of(b, 8.5, 8.5, 0) == "NE" and zone_of(b, 0.5, 0.5, 0) == "SW"
    assert zone_of(b, 4.5, 4.5, 0) == "C"                       # Brahmasthan
    assert zone_of(b, 8.5, 8.5, 90) == "NW"                     # north points along +X → top-right is NW
    assert zone_of(b, 4.5, 8.5, 0) == "N" and zone_of(b, 8.5, 4.5, 0) == "E"


def test_vastu_suggestion_rules():
    from core.vastu import DEFAULT_ROOMS, evaluate, suggest
    b = Building()
    plan = suggest(b, DEFAULT_ROOMS, 0)
    stairs = {p for f in plan for p, r in plan[f].items() if r == "Staircase"}
    assert len(stairs) == 1                                     # same panel on every floor
    assert plan[0][[p for p, r in plan[0].items() if r == "Kitchen"][0]] == "Kitchen"
    ev = evaluate(Building(vastu={"rooms": plan}))
    kitchen_zone = next(r["zone"] for r in ev["floors"][0] if r["room"] == "Kitchen")
    assert kitchen_zone == "SE"
    assert ev["score_pct"] >= 85


# ---------------- plan check (synthetic DXF) ----------------
def _make_dxf(offset=0.0):
    import ezdxf, io
    doc = ezdxf.new()
    msp = doc.modelspace()
    xs, ys = [0, 3000, 7000], [0, 4000, 8000]
    for x in xs:
        for y in ys:
            xx = x + (offset if (x == 3000 and y == 0) else 0)
            for (a, b_), (c, d) in (((-150, -150), (150, 150)), ((-150, 150), (150, -150))):
                msp.add_line((xx + a, y + b_), (xx + c, y + d))
            msp.add_lwpolyline([(xx - 150, y - 150), (xx + 150, y - 150), (xx + 150, y + 150), (xx - 150, y + 150)], close=True)
    msp.add_text("KITCHEN", dxfattribs={"height": 200, "insert": (4000, 6300)})
    msp.add_text("3.00 M X 3.20 M", dxfattribs={"height": 150, "insert": (3900, 5900)})
    msp.add_text("BED ROOM", dxfattribs={"height": 200, "insert": (500, 2300)})
    msp.add_text("2.70 M X 3.50 M", dxfattribs={"height": 150, "insert": (400, 1900)})
    msp.add_text("W", dxfattribs={"height": 200, "insert": (-600, 1800)})
    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue().encode()


def test_plancheck_dxf_grid_and_offset():
    from core.plancheck import load, run_checks
    plan = load(_make_dxf(offset=300), "t.dxf", None, 1000.0)
    assert len(plan.columns) == 9
    res = run_checks(plan)
    assert any("300 mm off" in f["msg"] for f in res["findings"])
    assert res["grid"]["x_spans"] == [3.0, 4.0] and res["grid"]["y_spans"] == [4.0, 4.0]
    kitchen = [f for f in res["findings"] if "KITCHEN" in f["msg"] and "no window" in f["msg"]]
    assert kitchen                                              # kitchen has no W tag nearby
    bed = next(r for r in plan.rooms if r["name"] == "BED ROOM")
    assert bed["windows"] == ["W"]


def test_plancheck_floating_column_with_lower_floor():
    from core.plancheck import load, run_checks
    upper = load(_make_dxf(offset=0), "u.dxf", None, 1000.0)
    lower = load(_make_dxf(offset=900), "l.dxf", None, 1000.0)
    res = run_checks(upper, lower)
    assert sum("FLOATING COLUMN" in f["msg"] for f in res["findings"]) == 1


def test_dimension_value_parser():
    from core.plancheck import dim_value
    assert math.isclose(dim_value("34'-7\""), (34 + 7 / 12) * 0.3048)
    assert math.isclose(dim_value("36'"), 36 * 0.3048)
    assert dim_value("10.54") == 10.54 and dim_value("D1") is None


# ---------------------------------------------------------------- heavy loads (pool / tank)
def test_heavy_load_weight_hand_check():
    from core import heavyload as H
    it = {"name": "P", "kind": "Swimming pool – fibreglass shell", "level": 1, "x0": 0.5, "y0": 0.5,
          "Lx": 2.8, "Ly": 1.7, "depth": 1.3, "bed_t": 0.10, "shell": 0.5, "upstand_h": 0.0, "tray_t": 200}
    w = H.weight(it)
    A = 2.8 * 1.7
    assert abs(w["W"] - (10 * A * 1.3 + 20 * A * 0.10 + 0.5 * A)) < 1e-6
    assert abs(w["q"] - (13 + 2 + 0.5)) < 1e-6


def test_heavy_load_reaches_columns_and_is_conserved():
    from dataclasses import replace
    from core import heavyload as H
    from core.analysis import run_full_analysis
    b = Building(design_basis="Gravity only (continuous beams)")
    it = H.default_item(b)
    it.update(x0=0.5, y0=b.Ly - 2.2, support=H.SUPPORTS[1], tray_t=b.slab_t)   # no extra slab weight
    b2 = replace(b, heavy_loads=[it])
    _, c0 = run_full_analysis(b)
    _, c1 = run_full_analysis(b2)
    dP = sum(c["P_service"] for c in c1) - sum(c["P_service"] for c in c0)
    W = H.weight(it)["W"]
    # bending-equivalent slab-to-beam transfer is conservative: between 1.0 W and 1.4 W
    assert W * 0.999 <= dP <= 1.4 * W
    # columns far from the pool hardly change, columns at the pool panel change most
    inc = {a["column"]: b_["P_service"] - a["P_service"] for a, b_ in zip(c0, c1)}
    assert max(inc, key=inc.get) in ("A1", "A2", "B1", "B2", "C1", "C2")
    assert inc["A4"] < 0.02 * W


def test_heavy_load_support_slab_thicker_than_normal():
    from dataclasses import replace
    from core import heavyload as H
    from core.pipeline import run_all
    b = Building(design_basis="Gravity only (continuous beams)")
    it = H.default_item(b)
    it.update(x0=0.2, y0=0.2, Lx=3.4, Ly=3.6, support=H.SUPPORTS[1], tray_t=125)
    b2 = replace(b, heavy_loads=[it])
    a = H.assess(b2, run_all(b2), run_all(b))
    s = a["slabs"][0]
    assert s["status_given"] == "REVISE" and s["t_required"] >= 175
    # outside-grid warning
    it2 = dict(it, x0=b.Lx - 1.0, Lx=2.8, name="Out")
    a2 = H.assess(replace(b, heavy_loads=[it2]), run_all(replace(b, heavy_loads=[it2])), run_all(b))
    assert any("outside the column grid" in w for w in a2["warnings"])


# ---------------------------------------------------------------- client sheet
def test_client_sheet_groups_and_renders():
    import io
    from PIL import Image
    from core import clientsheet as CS

    class P:          # minimal plan stub: metres → pixels
        def to_px(self, x, y):
            return 100 + 50 * x, 900 - 50 * y
    F = [{"no": 1, "sev": "high", "cat": "Structure", "msg": "Column at (2.78, 0.00) m is 220 mm off the column line", "x": 2.78, "y": 0},
         {"no": 2, "sev": "high", "cat": "Structure", "msg": "Column at (7.69, 0.00) m is 759 mm off the column line", "x": 7.69, "y": 0},
         {"no": 3, "sev": "high", "cat": "Ventilation", "msg": "KITCHEN (3.15×3.09 m), 9.7 m², has no window — NBC", "x": 8, "y": 8},
         {"no": 4, "sev": "medium", "cat": "Structure", "msg": "Beam span 5.50 m on column line x = 0.00 m", "x": 0, "y": 7},
         {"no": 5, "sev": "low", "cat": "Drawing", "msg": "Spelling: 'OPENINIG' → 'opening'?", "x": 15, "y": 15},
         {"no": 6, "sev": "info", "cat": "Structure", "msg": "Lower-floor plan matched", "x": None, "y": None}]
    pts = CS.build_points(P(), F, "Hinglish", (1000, 1000))
    assert [p["title"] for p in pts][:3] == ["Column line match nahi", "Yahan column nahi", "Window nahi"]
    assert len(CS.parse_markers(pts[0]["markers"])) == 2
    assert "5.5 m" in pts[1]["text"] and "Kitchen" in pts[2]["text"]
    img = Image.new("RGB", (1000, 1000), "white")
    buf = io.BytesIO(); img.save(buf, "PNG")
    pts.append({"include": True, "no": 9, "colour": "Blue", "title": "Swimming pool", "text": "custom", "markers": "50,50"})
    png = CS.render(buf.getvalue(), pts, {"title": "T", "subtitle": "s", "footer": "f"})
    assert Image.open(io.BytesIO(png)).width > 1000
    msg = CS.message(pts, "Bhau", "Hinglish")
    assert "Sabse zaroori 1 aur 2" in msg and "9) Swimming pool" in msg


# ---------------------------------------------------------------- billing
def test_billing_words_grouping_pdf():
    from core import billing as BL
    assert BL.in_words(13000) == "Rupees Thirteen Thousand Only"
    assert BL.in_words(1234567.5) == "Rupees Twelve Lakh Thirty Four Thousand Five Hundred Sixty Seven and Fifty Paise Only"
    assert BL.in_words(25000000) == "Rupees Two Crore Fifty Lakh Only"
    assert BL.inr(1234567) == "₹ 12,34,567" and BL.inr(500) == "₹ 500"
    d = BL.default_doc()
    t = BL.totals(d)
    assert t["total"] == 13000 and t["advance"] == 6500
    d["gst"]["on"] = True
    assert abs(BL.totals(d)["total"] - 15340) < 1e-6
    for kind in BL.DOC_TYPES:
        d["type"] = kind
        d["received"] = 6500
        b = BL.pdf(d)
        assert b[:4] == b"%PDF" and len(b) > 2000
        assert "Ref: DM/" in BL.whatsapp(d)


# ---------------------------------------------------------------- layout options
def test_layout_options_respect_hard_rules():
    from core import layout as L
    xg, yg = [0, 3.0, 6.9, 10.3], [0, 4.7, 10.2, 13.6]
    rooms = [L.Room("Hall Open", "Open / lobby", 44, keep=True, x=5.15, y=2.35, w=10.3, h=4.7, open_sky=True),
             L.Room("Living", "Living", 21), L.Room("Master", "Master bedroom", 16),
             L.Room("Bed 2", "Bedroom", 10), L.Room("Kitchen", "Kitchen", 9.5),
             L.Room("Bath 1", "Toilet / bath", 3, allowed=("S1C",)), L.Room("Bath 2", "Toilet / bath", 4),
             L.Room("Puja", "Pooja", 2)]
    res = L.generate(xg, yg, rooms, north=0, n_options=3, tries=500, climb_steps=60, seed=3)
    assert len(res["options"]) >= 2
    sigs = set()
    for o in res["options"]:
        rows = {r["Room"]: r for r in o["rows"]}
        hall = rows["Hall Open"]
        assert hall["Kept"] and abs(hall["y0"]) < 1e-9 and abs(hall["y1"] - 4.7) < 1e-9     # kept room unmoved
        assert "S1C" in rows["Bath 1"]["Bays"]                                               # allowed bay
        for r in rooms:
            if not r.keep:
                assert rows[r.name]["Size OK"], r.name                                       # NBC minimums
        sigs.add(tuple(sorted((k, v["Bays"]) for k, v in rows.items() if k in ("Living", "Master", "Kitchen", "Bed 2"))))
        assert L.draw(o, xg, yg, "t")[:4] == b"\x89PNG"
    assert len(sigs) == len(res["options"])                                                 # options differ


# ---------------------------------------------------------------- staircase
def test_stair_geometry_and_hand_check():
    from core import stair as S
    s = S.StairInput(H=3.35, riser_max=0.175, tread=0.25, width=1.0, landing=1.0, support="b")
    r = S.design(s)
    g = r["geom"]
    assert g["N"] == 20 and abs(g["R"] - 0.1675) < 1e-9 and g["flights"] == [10, 10]
    assert abs(g["goings"][0] - 2.25) < 1e-9 and abs(r["L"] - 3.25) < 1e-9
    # hand check of the moment for the chosen waist
    t = r["t"] / 1000
    sec = (0.1675 ** 2 + 0.25 ** 2) ** 0.5 / 0.25
    wu = 1.5 * (25 * t * sec + 25 * 0.1675 / 2 + 1.0 + 3.0)
    assert abs(r["Mu"] - wu * 3.25 ** 2 / 8) / r["Mu"] < 0.01
    assert r["status"] == "OK" and r["ratio"] <= r["allow"] and r["tv"] <= r["tc"]
    # a too-steep stair is flagged
    bad = S.design(S.StairInput(riser_max=0.20, tread=0.22))
    assert bad["status"] == "REVISE"


# ---------------------------------------------------------------- detailing & BBS
def test_cutting_length_geometry():
    import math as m
    from core import detailing as dt
    # IS 2502 Table II: hook / bend allowance 9d/5d (k=2), 13d/6d (k=4), 17d/7d (k=6)
    for k, H, B in ((2, 9, 5), (4, 13, 6), (6, 17, 7)):
        h = m.pi * (k + 0.5) + 4 - (k + 1)
        bnd = m.pi / 2 * (k + 0.5) + 4 - (k + 1)
        assert abs(h - H) < 0.5 and abs(bnd - B) < 0.25
        assert abs(dt.bend_deduction(1, 90, k) - (k / 2 + 1)) < 0.25        # IS 2502: ½R + d
    # IS 2502 Table VIII ref. A: link 2(A+E) + 24d (inside dims), same 8d legs → within 0.5 %
    for A, B, p in ((180, 400, 8), (230, 500, 10), (300, 600, 10)):
        assert abs(dt.cl_link(A, B, p, ext=8 * p) - dt.is2502_formula("LINK", {"A": A, "B": B}, p)
                   + 2 * max(0, 75 - 8 * p)) < 0.005 * dt.cl_link(A, B, p)
    # IS 2502 cl. 5.1.1 rounding and Table XI tolerances
    assert dt.round_up_25(1281) == 1300 and dt.round_up_25(1300) == 1300
    assert dt.tolerance("A", 5000) == "±25" and dt.tolerance("LINK", 1300) == "+5 / −10"
    assert dt.k_main(32) == 6 and dt.k_main(16) == 4
    # 90° bend, HYSD r = 4φ: deduction ≈ 2.93φ (site rule uses 2φ)
    assert abs(dt.bend_deduction(10) / 10 - 2.93) < 0.01
    # SP 34 Table 5.10 example link: 8φ, 260 × 480 mm → 1.59 m (pre-amendment hook 65 mm)
    assert abs(dt.cl_link(260, 480, 8, ext=65) - 1590) / 1590 < 0.02
    # IS 13920 Amd 1: hook extension 8φ ≥ 75 mm makes the link longer, never shorter
    assert dt.cl_link(260, 480, 8) > dt.cl_link(260, 480, 8, ext=65)
    assert abs(dt.unit_wt(12) - 0.889) < 1e-3


def test_beam_detailing_rules():
    from dataclasses import replace
    from core import detailing as dt
    b = replace(Building(), x_spans=[4.0, 4.5, 4.5, 4.0], col_b=300, col_D=300)
    res = run_all(b)
    bm = res["beams"][0]
    d = dt.detail_beam(b, bm, ductile=False)
    X, Ld = d["X"], code.dev_length(12, b.fy, b.fck)
    for bar in d["bars"]:
        assert bar.length <= dt.STOCK + 1                               # every piece fits a 12 m bar
        if "Top extra" in bar.position and bar.shape == "A":           # interior supports
            k = int(bar.position.split()[-1]) - 1
            left, right = X[k] - bar.draw["x0"], bar.draw["x1"] - X[k]
            assert left >= 0.25 * (X[k] - X[k - 1]) - 1 and right >= 0.25 * (X[k + 1] - X[k]) - 1
            assert left - 150 >= Ld - 1 and right - 150 >= Ld - 1     # ≥ Ld beyond the column face
    cont_bot = [x for x in d["bars"] if x.position == "Bottom, continuous"]
    assert sum(x.n_per for x in cont_bot if x.draw["x0"] < X[0]) == 2   # two bars start at the left end
    # ductile: laps in the middle half of a span and staggered by ≥ 1.3 × lap
    dd = dt.detail_beam(b, bm, ductile=True)
    lap = dt.lap_length(12, b.fy, b.fck, top=True, cover=b.clear_cover_beam)
    for pos in ("Bottom, continuous", "Top, continuous (hanger)"):
        pcs = [x for x in dd["bars"] if x.position == pos]
        centres = sorted((p.draw["x1"] + q.draw["x0"]) / 2 for p in pcs for q in pcs
                         if p is not q and 0 < p.draw["x1"] - q.draw["x0"] < 2 * lap and p.draw["x0"] < q.draw["x0"])
        assert centres, pos
        for c in centres:
            i = max(k for k in range(len(X) - 1) if X[k] <= c)
            assert X[i] + 0.25 * (X[i + 1] - X[i]) - 1 <= c <= X[i + 1] - 0.25 * (X[i + 1] - X[i]) + 1
        assert all(b2 - a2 >= 1.3 * lap * 0.99 for a2, b2 in zip(centres, centres[1:]))
    d_eff = bm["line"].D - b.clear_cover_beam - 8
    for x in dd["bars"]:
        if x.kind == "link":                                        # IS 13920 end zone ≤ d/4, 6φ, 100
            assert "each end" in x.remark and x.draw["s_end"] <= min(d_eff / 4, 6 * 12, 100)
            assert x.draw["s_mid"] <= d_eff / 2


def test_slab_detailing_rules():
    from core import detailing as dt
    b = Building()
    res = run_all(b)
    sd = dt.detail_slabs(b, res["slabs"]["Floor"], "Floor")
    corners = {}
    for bar in sd["bars"]:
        if "torsion" in bar.position:
            corners.setdefault(bar.member, set()).add(bar.position.split()[1])
    nx, ny = len(b.x_spans), len(b.y_spans)
    # corner panel S1A: SW has two outer edges → ¾ mesh present
    assert "SW" in corners["Floor S1A"]
    for bar in sd["bars"]:
        if bar.member == "Floor S1A" and "Corner SW" in bar.position:
            assert "¾" in bar.remark
        if "Top at" in bar.position:
            assert int(bar.remark.split("@ ")[1].split()[0]) <= 300           # IS 456 max spacing
    # shared edges listed once: number of 'Top over' sets = 2 × number of interior edges
    n_int = (nx - 1) * ny + nx * (ny - 1)
    assert sum(1 for x in sd["bars"] if x.position.startswith("Top over")) == 2 * n_int
    assert all(x.length > 0 for x in sd["bars"])


def test_is13920_amendment_column_checks():
    from dataclasses import replace
    b = replace(Building(), seismic_zone="III", col_b=300, col_D=300)
    res = run_all(b)
    txt = " ".join(" ".join(c["steps"]) for c in res["columns"])
    assert "0.40·fck" in txt and "cl. 7.1" in txt


def test_column_detailing_rules():
    from dataclasses import replace
    from core import detailing as dt
    assert dt._restrained([0, 60, 120, 180]) == 1          # bars ≤ 75 mm apart → alternate bars tied
    assert dt._restrained([0, 114, 228, 342]) == 2         # > 75 mm → every intermediate bar tied
    for b, duct in ((Building(), False), (replace(Building(), n_storeys=3, seismic_zone="III",
                                                  col_b=350, col_D=450), True)):
        res = run_all(b)
        cols = dt.detail_columns(b, res, duct)
        assert cols["types"] and not [n for n in cols["notes"] if "exceeds 12 m" in n]
        for ct in cols["types"]:
            main = [x for x in ct["bars"] if x.position.startswith("Main")]
            assert sum(x.n_per for x in main if x.draw["z0"] == ct["z_bot"]) == ct["n"]   # every bar starts
            assert sum(x.n_per for x in main if x.draw["z1"] == ct["z_top"]) == ct["n"]   # and reaches the roof
            lv = [z * 1000 for z in ct["levels"]]
            starts = sorted({x.draw["z0"] for x in main if x.draw["z0"] != ct["z_bot"]})
            for a in starts:                                   # lap from a to a + lap
                c = a + ct["lap"] / 2
                if duct:
                    k = max(i for i in range(len(lv) - 1) if lv[i] <= c)
                    h = lv[k + 1] - lv[k]
                    assert lv[k] + h / 4 - 1 <= a and a + ct["lap"] <= lv[k + 1] - h / 4 + 1
                else:
                    assert any(abs(a - z) < 1 for z in lv)    # gravity: lap starts at floor level
            if duct:
                tie = next(x for x in ct["bars"] if x.position.startswith("Ties"))
                assert "300 mm into the footing" in tie.remark


def test_footing_detailing_and_estimate_link():
    from core import detailing as dt
    from core.estimate import take_off
    b = Building()
    res = run_all(b)
    ft = dt.detail_footings(b, res)
    for x in ft["bars"]:
        Ld = code.dev_length(x.phi, b.fy, b.fck)
        proj = float(x.remark.split("> " if x.shape == "U" else "≤ ")[1].split()[0])
        assert (x.shape == "U") == (proj < Ld)
    det = dt.building_bbs(b, res, False)
    by = dt.steel_by_member(det)
    q = take_off(b, res, steel_bbs=by)
    assert q["steel_source"] == "bbs"
    assert abs(q["steel_breakup"]["Beams"] - by["Beams"] * 1.03) < 1e-6
    assert q["steel_kg"] < q["steel_thumb_kg"] * 1.3


# ---------------- IS 1893 Amd 2, IS 875 Parts 1 and 3 ----------------
def test_omrf_not_allowed_in_zone_iii():
    from dataclasses import replace
    from core.seismic import r_factor
    assert r_factor(replace(Building(), seismic_zone="III", frame_type="OMRF")) == (5.0, "SMRF")
    assert r_factor(replace(Building(), seismic_zone="II", frame_type="OMRF")) == (3.0, "OMRF")


def test_wind_is875_part3():
    from core.seismic import cp_net, k2_factor, ka_factor, wind_forces
    assert k2_factor(6, 2) == 1.00 and k2_factor(10, 3) == 0.91 and math.isclose(k2_factor(12.5, 1), 1.07)
    assert ka_factor(10) == 1.0 and ka_factor(25) == 0.9 and ka_factor(100) == 0.8
    assert cp_net(7, 10, 12, True) == 0.95 and cp_net(4, 10, 20, True) == 0.8   # Table 5
    b = Building()
    zs = [0.0, 1.8, 4.8, 7.8]
    w = wind_forces(b, zs, 1.2)
    # hand check of the roof level: tributary from mid-storey to top of parapet
    hi = 7.8 - 1.2 + b.parapet_h
    trib = hi - ((4.8 + 7.8) / 2 - 1.2)
    Vz = 44 * 0.91                                      # terrain 3, below 10 m
    pz = 0.6 * Vz ** 2 / 1000
    Ka = ka_factor(min(b.x_spans + b.y_spans) * 3.0)
    pd = max(0.9 * Ka * pz, 0.7 * pz)
    Lx, Ly = b.Lx, b.Ly
    cp = cp_net(hi, min(Lx, Ly), max(Lx, Ly), Ly >= Lx)
    assert math.isclose(w["X"][3], pd * cp * Ly * trib, rel_tol=1e-9)
    res = run_all(b)
    assert res["basis"] == "frame"


def test_wall_load_is875_part1_2026():
    from core.loads import wall_load
    b = Building()
    # 230 mm brick (19.25 kN/m³) + 2 × 12 mm plaster (20.4 kN/m³), 3 m high
    assert math.isclose(wall_load(b, 3.0), 3.0 * (0.23 * 19.25 + 2 * 0.012 * 20.4))


# ---------------- torsion (IS 456 Cl. 41) and cantilever slabs ----------------
def test_cantilever_slab_and_edge_beam_torsion():
    from dataclasses import replace
    from core.analysis import cantilever_line_loads
    from core.design import design_cantilever
    c = {"name": "Balcony", "level": 1, "edge": "bottom", "from": 1, "to": 3, "a": 1.2, "t": 150, "ll": 3.0,
         "edge_load": 2.0}
    b = replace(Building(), cantilevers=[c], beam_groups={"edge": (300, 600)})
    g = 0.15 * 25 + b.floor_finish
    cl = cantilever_line_loads(b, c, 300)
    assert math.isclose(cl["td"], g * 1.2 * (0.6 + 0.15) + 2.0 * (1.2 + 0.15))       # torque about beam axis
    assert math.isclose(cl["wl"], 3.0 * 1.2)
    cd = design_cantilever(b, c, 300)
    assert math.isclose(cd["Mu"], 1.5 * ((g + 3.0) * 1.2 ** 2 / 2 + 2.0 * 1.2)) and cd["status"] == "OK"
    res = run_all(b)
    assert res["n_revise"] == 0
    bm = next(x for x in res["beams"] if x["line"].name.startswith("Beam A (X-dir) – Floor 1"))
    for sp, L in zip(bm["spans"], bm["line"].spans):
        t = sp["shear"]["torsion"]
        assert math.isclose(t["Tu"], 1.5 * (cl["td"] + cl["tl"]) * L / 2)               # T = t·L/2 at the support
        d = sp["d"]
        assert math.isclose(t["Ve"], sp["shear"]["Vu"] + 1.6 * t["Tu"] / 0.3)         # Cl. 41.3.1
        assert math.isclose(t["Mt"], t["Tu"] * (1 + 600 / 300) / 1.7)                   # Cl. 41.4.2
        Me1 = max(sp["frame_env"]["hog_i"], 0) + t["Mt"]
        assert sp["top_left"]["area"] >= code.ast_required(Me1, 300, d, b.fck, b.fy) - 1
        x1, y1 = 300 - 2 * 25 - 8, 600 - 2 * 25 - 8
        assert sp["shear"]["spacing"] <= min(x1, (x1 + y1) / 4, 300)                    # Cl. 26.5.1.7
        assert sp.get("side_bars")                                                      # D > 450 mm
    # the interior parallel beam has no torsion
    bm_b = next(x for x in res["beams"] if x["line"].name.startswith("Beam B (X-dir) – Floor 1"))
    assert not any(sp["shear"].get("torsion") for sp in bm_b["spans"])
    # a 230 × 450 edge beam is too small → REVISE with a suggested size
    r2 = run_all(replace(b, beam_groups={}))
    bad = [sp for bm in r2["beams"] for sp in bm["spans"] if sp["shear"].get("torsion", {}).get("suggest")]
    assert bad and r2["n_revise"] > 0


def test_torsion_detailing_rows():
    from dataclasses import replace
    from core import detailing as dt
    c = {"name": "Balcony", "level": 1, "edge": "bottom", "from": 1, "to": 3, "a": 1.2, "t": 150, "ll": 3.0,
         "edge_load": 2.0}
    b = replace(Building(), cantilevers=[c], beam_groups={"edge": (300, 600)})
    res = run_all(b)
    det = dt.building_bbs(b, res, False)
    d = next(x for x in det["beams"] if x["name"].startswith("Beam A (X-dir) – Floor 1"))
    assert any(x.position.startswith("Side-face") for x in d["bars"])
    k = det["cantilevers"]
    main = next(x for x in k if x.position.startswith("Main"))
    Ld = code.dev_length(main.phi, b.fy, b.fck)
    assert main.dims["A"] >= 1200 - b.clear_cover_slab + 300 + Ld - 1          # tip → over beam → Ld into slab
    assert dt.steel_by_member(det)["Slabs"] > sum(x.kg for s in det["slabs"] for x in s["bars"])


def test_corner_balcony_offcentre_load_and_compat_torsion():
    from dataclasses import replace
    from core import detailing as dt
    from core.analysis import corner_pairs
    c1 = {"name": "Front", "level": 1, "edge": "bottom", "from": 1, "to": 3, "a": 1.2, "t": 150, "ll": 3.0,
          "edge_load": 1.0}
    c2 = {"name": "Side", "level": 1, "edge": "left", "from": 1, "to": 1, "a": 1.0, "t": 150, "ll": 3.0,
          "edge_load": 1.0}
    ecc = {"name": "Pool wall", "level": 1, "dir": "Y", "grid": "3", "from": 2, "to": 2, "wd": 8.0, "wl": 0.0,
           "e": 0.1, "torque_only": True}
    b = replace(Building(), cantilevers=[c1, c2], eccentric_loads=[ecc], beam_groups={"edge": (300, 600)})
    assert [p["corner"] for p in corner_pairs(b)] == ["bottom-left"]
    b0 = replace(b, cantilevers=[c1])
    r, r0 = run_all(b), run_all(b0)
    line = lambda res, n: next(x for x in res["beams"] if x["line"].name == n)["line"]
    A, A0 = line(r, "Beam A (X-dir) – Floor 1"), line(r0, "Beam A (X-dir) – Floor 1")
    # corner square adds load and torque to the end span only
    assert A.wd[0] > A0.wd[0] and A.td[0] > A0.td[0] and math.isclose(A.wd[1], A0.wd[1])
    g = 0.15 * 25 + b.floor_finish
    assert math.isclose(A.wd[0] - A0.wd[0], (g * 1.2 * 1.0 + 1.0 * 2.2) / 2 / b.x_spans[0])
    # off-centre wall: torque only, no extra vertical load
    Y3, Y30 = line(r, "Beam 3 (Y-dir) – Floor 1"), line(run_all(replace(b, eccentric_loads=[])), "Beam 3 (Y-dir) – Floor 1")
    assert math.isclose(Y3.td[1], 8.0 * 0.1) and math.isclose(Y3.wd[1], Y30.wd[1])
    sp = next(x for x in r["beams"] if x["line"].name == "Beam 3 (Y-dir) – Floor 1")["spans"][1]
    assert math.isclose(sp["shear"]["torsion"]["Tu"], 1.5 * 0.8 * b.y_spans[1] / 2)
    # corner bars in the BBS
    det = dt.building_bbs(b, r, False)
    assert any("Diagonal" in x.position for x in det["cantilevers"])
    # compatibility torsion option adds the frame torque
    rc = run_all(replace(b, design_compat_torsion=True))
    spc = next(x for x in rc["beams"] if x["line"].name == "Beam A (X-dir) – Floor 1")["spans"][1]
    sp0 = next(x for x in r["beams"] if x["line"].name == "Beam A (X-dir) – Floor 1")["spans"][1]
    assert spc["shear"]["torsion"]["Tu"] >= sp0["shear"]["torsion"]["Tu"]
    assert math.isclose(spc["shear"]["torsion"]["Tu"], sp0["shear"]["torsion"]["Tu"] + spc["frame_env"]["T"], rel_tol=1e-6)


def test_site_drawing_set_pdf():
    import pymupdf
    from core import sitepdf
    b = Building()
    res = run_all(b)
    pdf = sitepdf.build(b, res, False, client="Test Client", drawing_no="T")
    doc = pymupdf.open(stream=pdf)
    text = "".join(p.get_text() for p in doc)
    assert doc.page_count >= 6
    for s in ("GENERAL NOTES", "DRAWING INDEX", "COLUMN SCHEDULE", "FOOTING SCHEDULE", "Test Client",
              f"T-01 of {doc.page_count}"):
        assert s in text, s
    w, h = doc[0].rect.width, doc[0].rect.height
    assert abs(w / 2.83465 - 420) < 1 and abs(h / 2.83465 - 297) < 1          # A3 landscape


def test_special_footings_scheduled():
    from dataclasses import replace
    from core import detailing as dt
    from core.detailing_draw import footing_detail
    for pref in ("Strap footing", "Combined footing"):
        b = replace(Building(), boundary_left=True, boundary_bottom=True, boundary_gap=0.0, boundary_footing=pref)
        res = run_all(b)
        ft = dt.detail_footings(b, res)
        special = [f for f in res["footings"] if f["type"] != "Isolated"]
        assert special
        ids = {i for t in ft["types"] for i in t["ids"]}
        assert all(f["id"] in ids for f in special if not f["type"].startswith("Dummy"))
        assert ft["lump_kg"] == 0
        for t in ft["types"]:
            assert footing_detail(t, b)[:4] == b"\x89PNG"
        straps = [t for t in ft["types"] if t["kind"] == "special" and t.get("straps")]
        if pref == "Strap footing":
            assert straps and any("Strap beam" in z.position and z.shape == "LINK" for t in straps for z in t["bars"])
