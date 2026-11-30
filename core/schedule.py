"""Stage-wise construction schedule (critical path, finish-to-start links).

Durations come from the estimated quantities divided by crew output per day.
Curing / de-shuttering waits follow IS 456 Cl. 11.3.1 (beam soffits 14 days,
slab soffits 7 days for spans ≤ 4.5 m) — here a single 14-day wait is used before
loading a slab with masonry or the next floor's work.
"""
from __future__ import annotations

import math
from datetime import date, timedelta

import pandas as pd

from .model import Building

# Default crew outputs (per working day for one gang) — editable in the app
PRODUCTIVITY = {
    "excavation": 18.0,     # m³/day (manual gang with some machine help)
    "pcc": 8.0,             # m³/day
    "steel": 450.0,         # kg/day (bar-bending gang)
    "formwork": 35.0,       # m²/day
    "concrete": 25.0,       # m³/day (mixer + vibrator gang)
    "brickwork": 3.5,       # m³/day (2 masons + helpers)
    "plaster": 30.0,        # m²/day
    "flooring": 18.0,       # m²/day
    "painting": 60.0,       # m²/day
}

PHASE_COLORS = {"Substructure": "#8D6E63", "Superstructure": "#1E88E5", "Masonry": "#E53935",
                "Finishing": "#43A047", "Services": "#FB8C00", "Curing": "#B0BEC5", "Site": "#6D4C41"}


def _d(q, rate, minimum=1):
    return max(minimum, math.ceil(q / rate))


def build_schedule(b: Building, q: dict, start: date, prod: dict | None = None,
                   sunday_off: bool = True) -> pd.DataFrame:
    p = {**PRODUCTIVITY, **(prod or {})}
    n = b.n_storeys
    acts = []

    def add(aid, name, phase, dur, preds=(), lag=0):
        acts.append({"ID": aid, "Activity": name, "Phase": phase, "Duration": int(dur),
                     "Predecessors": list(preds), "Lag": lag})

    ftg_share = q["footings_rcc"] / max(q["rcc_total"], 1)
    steel_ftg = q["steel_breakup"]["Footings"]
    steel_col = q["steel_breakup"]["Columns"]
    steel_beam = q["steel_breakup"]["Beams"]
    steel_slab = q["steel_breakup"]["Slabs"] + q["steel_breakup"]["Stairs"]

    add("A1", "Site clearing, layout & centre-line marking", "Site", 2)
    add("A2", "Excavation for footings", "Substructure", _d(q["excavation"], p["excavation"]), ["A1"])
    add("A3", "PCC bed below footings", "Substructure", _d(q["pcc"] * 0.4, p["pcc"]), ["A2"])
    add("A4", "Footing reinforcement + column starters", "Substructure", _d(steel_ftg, p["steel"]) + 1, ["A3"])
    add("A5", "Footing shuttering & concreting", "Substructure",
        _d(q["footings_rcc"], p["concrete"]) + 1, ["A4"])
    add("A6", "Curing of footings", "Curing", 7, ["A5"])
    add("A7", "Columns up to plinth", "Substructure", 3, ["A6"])
    add("A8", "Plinth beams (steel, formwork, concrete)", "Substructure", 5, ["A7"])
    add("A9", "Backfilling & compaction", "Substructure", _d(q["backfill"], p["excavation"] * 1.5), ["A8"], lag=3)
    add("A10", "Anti-termite treatment + ground floor PCC", "Substructure", 3, ["A9"])

    prev = "A8"
    slab_ids = []
    col_h_share = 1 / n
    for s in range(1, n + 1):
        lvl = "Roof" if s == n else f"Floor {s}"
        c_id, bs_id, cr_id = f"S{s}C", f"S{s}B", f"S{s}K"
        col_dur = _d(steel_col * col_h_share, p["steel"]) + 3
        slab_form = q["formwork"] * 0.55 / n
        bs_dur = (_d(slab_form, p["formwork"]) + _d((steel_beam + steel_slab) / n, p["steel"])
                  + _d((q["rcc_total"] * (1 - ftg_share)) / n * 0.75, p["concrete"]))
        add(c_id, f"Storey {s}: columns (steel, formwork, concrete)", "Superstructure", col_dur, [prev])
        add(bs_id, f"Storey {s}: beams + slab at {lvl} level", "Superstructure", bs_dur, [c_id])
        add(cr_id, f"Storey {s}: curing & de-shuttering ({lvl} slab)", "Curing", 14, [bs_id])
        slab_ids.append(cr_id)
        prev = bs_id   # next storey's columns start after this slab is cast (props stay)

    # masonry, plaster, flooring per storey
    brick_per = q["brickwork"] / (n + 0.3)
    plaster_per = (q["plaster_int"] + q["plaster_ext"]) / n
    floor_per = q["flooring"] / n
    last_finish = []
    for s in range(1, n + 1):
        m_id, e_id, p_id, f_id = f"M{s}", f"E{s}", f"P{s}", f"F{s}"
        add(m_id, f"Storey {s}: brick masonry", "Masonry", _d(brick_per, p["brickwork"]), [slab_ids[s - 1]])
        add(e_id, f"Storey {s}: electrical & plumbing conduits / chasing", "Services", 4, [m_id])
        add(p_id, f"Storey {s}: plastering (internal + external)", "Finishing", _d(plaster_per, p["plaster"]), [e_id])
        add(f_id, f"Storey {s}: flooring & dado", "Finishing", _d(floor_per, p["flooring"]), [p_id])
        last_finish.append(f_id)
    add("R1", "Parapet + roof waterproofing", "Finishing", 5, [slab_ids[-1]])
    add("Z1", "Doors, windows, grills", "Finishing", 8, last_finish)
    add("Z2", "Painting (interior + exterior)", "Finishing", _d(q["painting"], p["painting"]), ["Z1", "R1"])
    add("Z3", "Electrical fixtures, sanitary fittings, testing", "Services", 6, ["Z2"])
    add("Z4", "Cleaning, snag list & handover", "Site", 3, ["Z3"])

    # forward pass (working days)
    df = pd.DataFrame(acts).set_index("ID")
    es, ef = {}, {}
    for aid, row in df.iterrows():
        s = max([ef[pid] + row["Lag"] for pid in row["Predecessors"]] or [0])
        es[aid], ef[aid] = s, s + row["Duration"]
    df["ES"] = pd.Series(es)
    df["EF"] = pd.Series(ef)
    # backward pass → critical path
    end = max(ef.values())
    lf, ls = {}, {}
    succ = {a: [] for a in df.index}
    for aid, row in df.iterrows():
        for pid in row["Predecessors"]:
            succ[pid].append(aid)
    for aid in reversed(df.index.tolist()):
        f = min([ls[s] - df.loc[s, "Lag"] for s in succ[aid]] or [end])
        lf[aid], ls[aid] = f, f - df.loc[aid, "Duration"]
    df["Float"] = pd.Series({a: ls[a] - es[a] for a in df.index})
    df["Critical"] = df["Float"] == 0

    def to_date(wd):
        d = start
        k = 0
        while k < wd:
            d += timedelta(days=1)
            if not (sunday_off and d.weekday() == 6):
                k += 1
        return d

    df["Start"] = [to_date(v) for v in df["ES"]]
    df["Finish"] = [to_date(v) for v in df["EF"]]
    df["Predecessors"] = df["Predecessors"].apply(lambda x: ", ".join(x))
    return df.reset_index()
