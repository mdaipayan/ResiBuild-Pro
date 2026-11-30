"""Vastu planning check and room-layout suggestion.

Vastu Shastra is a traditional Indian planning system. Its rules are not engineering requirements and
different schools differ; the table below holds commonly cited guidelines. This module only helps with
room planning — it never changes the structural design, and the practical checks (NBC minimum room sizes,
staircase size, toilets stacked over toilets, staircase on the same panel at every floor) are applied too.

Zones: the building footprint is mapped to the 3×3 Vastu mandala in normalised coordinates
u = (x − xc)/(Lx/2), v = (y − yc)/(Ly/2); the inner ninth (|u|, |v| < 1/3) is the Brahmasthan (centre),
other points take one of 8 directions from their compass bearing (rotated by the true-north angle).
"""
from __future__ import annotations

import itertools
import math

import numpy as np

ZONES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW", "C"]
ZONE_NAMES = {"N": "North (Kubera)", "NE": "North-East (Ishanya)", "E": "East (Indra)", "SE": "South-East (Agneya)",
              "S": "South (Yama)", "SW": "South-West (Nairutya)", "W": "West (Varuna)", "NW": "North-West (Vayavya)",
              "C": "Centre (Brahmasthan)"}

# room: (best zones, acceptable zones, zones to avoid) — commonly cited guidelines
RULES = {
    "Pooja": (["NE"], ["N", "E", "C"], ["S", "SW", "SE"]),
    "Living": (["N", "NE", "E"], ["NW", "W"], ["SW"]),
    "Kitchen": (["SE"], ["NW", "S", "E"], ["NE", "SW", "N", "C"]),
    "Dining": (["W"], ["E", "S", "N"], []),
    "Master bedroom": (["SW"], ["S", "W"], ["NE", "SE", "C"]),
    "Bedroom": (["W", "S", "NW"], ["SW", "N", "E"], ["NE", "SE", "C"]),
    "Guest bedroom": (["NW"], ["W", "N"], ["NE", "SE"]),
    "Kids bedroom": (["W"], ["NW", "E", "N"], ["SE", "C"]),
    "Study": (["E", "NE", "N"], ["W"], ["SE"]),
    "Toilet / bath": (["NW"], ["W", "S", "SE"], ["NE", "SW", "C"]),
    "Staircase": (["SW", "S", "W"], ["SE", "NW"], ["NE", "C", "N"]),
    "Store": (["SW", "W", "S"], ["NW"], ["NE"]),
    "Parking": (["NW", "SE"], ["N", "E"], ["NE", "SW"]),
    "Balcony / verandah": (["N", "E", "NE"], ["NW"], ["SW", "S"]),
    "Open / lobby": (["C", "NE", "N", "E"], ["NW", "W", "S", "SE"], []),
    "Swimming pool": (["NE", "N", "E"], ["NW", "W"], ["SW", "S", "SE", "C"]),
}
UTILITIES = {
    "Main entrance": (["N", "NE", "E"], ["NW", "W", "SE"], ["SW", "S"]),
    "Overhead water tank": (["SW", "W"], ["S"], ["NE", "C", "SE"]),
    "Underground sump / borewell": (["NE", "N", "E"], ["W"], ["SW", "SE", "S", "C"]),
    "Septic tank": (["NW", "W"], ["S"], ["NE", "SW", "SE", "C", "E"]),
}
# NBC 2016 Part 3 minimums (check local building bye-laws)
MIN_SIZE = {"habitable": (9.5, 2.4), "Kitchen": (5.0, 1.8), "Toilet / bath": (1.8, 1.2), "Staircase": None}
HABITABLE = {"Living", "Master bedroom", "Bedroom", "Guest bedroom", "Kids bedroom", "Study", "Dining"}

DEFAULT_ROOMS = {
    0: ["Living", "Kitchen", "Master bedroom", "Pooja", "Toilet / bath", "Staircase"],
    1: ["Bedroom", "Kids bedroom", "Toilet / bath", "Study", "Open / lobby", "Staircase"],
    2: ["Bedroom", "Guest bedroom", "Toilet / bath", "Balcony / verandah", "Open / lobby", "Staircase"],
}


def score(room: str, zone: str, table=RULES) -> int:
    best, ok, bad = table[room]
    return 2 if zone in best else 1 if zone in ok else -2 if zone in bad else 0


def zone_of(b, x: float, y: float, north_deg: float) -> str:
    """Zone of a plan point. north_deg = angle of true north measured clockwise from plan +Y."""
    u = (x - b.Lx / 2) / (b.Lx / 2)
    v = (y - b.Ly / 2) / (b.Ly / 2)
    if abs(u) < 1 / 3 and abs(v) < 1 / 3:
        return "C"
    bearing = (math.degrees(math.atan2(u, v)) - north_deg) % 360       # 0 = N, 90 = E
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int(((bearing + 22.5) % 360) // 45)]


def panels(b, north_deg):
    out = []
    for i in range(len(b.x_spans)):
        for j in range(len(b.y_spans)):
            xc = (b.x_grid[i] + b.x_grid[i + 1]) / 2
            yc = (b.y_grid[j] + b.y_grid[j + 1]) / 2
            out.append({"panel": f"S{i+1}{chr(65+j)}", "i": i, "j": j, "x": xc, "y": yc,
                        "lx": b.x_spans[i], "ly": b.y_spans[j], "zone": zone_of(b, xc, yc, north_deg)})
    return out


def entrance_point(b, edge: str, pos: float):
    pos = min(max(pos, 0.0), 1.0)
    if edge.startswith("Bottom"):
        return pos * b.Lx, 0.0
    if edge.startswith("Top"):
        return pos * b.Lx, b.Ly
    if edge.startswith("Left"):
        return 0.0, pos * b.Ly
    return b.Lx, pos * b.Ly


def settings(b) -> dict:
    v = {"north_deg": 0.0, "entrance_edge": "Top", "entrance_pos": 0.8, "stair_clockwise": True,
         "rooms": {}, "utilities": {"Overhead water tank": "SW", "Underground sump / borewell": "NE",
                                    "Septic tank": "NW"}}
    v.update(b.vastu or {})
    v["rooms"] = {int(k): dict(r) for k, r in v.get("rooms", {}).items()}
    return v


def size_checks(room, p):
    area, w = p["lx"] * p["ly"], min(p["lx"], p["ly"])
    if room == "Staircase":
        if w < 2.3 or max(p["lx"], p["ly"]) < 3.8:
            return f"Panel {p['lx']:.2f}×{p['ly']:.2f} m is small for a dog-legged stair (≈ 2.3 × 3.8 m for a 3 m storey)"
        return ""
    need = MIN_SIZE["habitable"] if room in HABITABLE else MIN_SIZE.get(room)
    if need and (area < need[0] or w < need[1]):
        return f"Below NBC minimum ({need[0]} m², width {need[1]} m)"
    return ""


def evaluate(b, v=None) -> dict:
    v = v or settings(b)
    P = panels(b, v["north_deg"])
    floors = []
    issues, good = [], []
    total, maxp = 0, 0
    stair_panels = {}
    toilet_panels = {}
    for f in range(b.n_storeys):
        rooms = v["rooms"].get(f, {})
        rows = []
        for p in P:
            room = rooms.get(p["panel"], "")
            if not room:
                rows.append({**p, "room": "", "score": None, "verdict": "", "size": ""})
                continue
            sc = score(room, p["zone"])
            total += sc
            maxp += 2
            verdict = {2: "✅ ideal", 1: "🟢 acceptable", 0: "⚪ neutral", -2: "❌ avoid"}[sc]
            sz = size_checks(room, p)
            rows.append({**p, "room": room, "score": sc, "verdict": verdict, "size": sz})
            lvl = "Ground floor" if f == 0 else f"Floor {f}"
            if sc < 0:
                best = RULES[room][0]
                issues.append(f"{lvl}: **{room}** in {ZONE_NAMES[p['zone']]} ({p['panel']}) — avoid; preferred "
                              + ", ".join(best))
            elif sc == 2:
                good.append(f"{lvl}: {room} in {p['zone']} ({p['panel']})")
            if sz:
                issues.append(f"{lvl}: {room} in {p['panel']} — {sz}")
            if room == "Staircase":
                stair_panels.setdefault(p["panel"], []).append(f)
            if room == "Toilet / bath":
                toilet_panels.setdefault(f, set()).add(p["panel"])
        floors.append(rows)
    # practical checks
    if b.n_storeys > 1:
        if len(stair_panels) > 1:
            issues.append("Staircase is on different panels on different floors — it must be on the same panel "
                          "(continuous stair shaft).")
        elif not stair_panels:
            issues.append("No staircase placed — a G+1 / G+2 house needs one.")
        for f in range(1, b.n_storeys):
            up = toilet_panels.get(f, set())
            below = set().union(*[toilet_panels.get(k, set()) for k in range(f)]) if f else set()
            for t in up - below:
                issues.append(f"Floor {f}: toilet in {t} is not above a ground-floor toilet — plumbing shafts and "
                              "sunk slabs are easier when toilets are stacked (practical, not Vastu).")
    # entrance and utilities
    ex, ey = entrance_point(b, v["entrance_edge"], v["entrance_pos"])
    ez = zone_of(b, ex, ey, v["north_deg"])
    util = []
    for name, zone in [("Main entrance", ez)] + list(v["utilities"].items()):
        sc = score(name, zone, UTILITIES)
        total += sc
        maxp += 2
        util.append({"Item": name, "Zone": zone, "Score": sc,
                     "Verdict": {2: "✅ ideal", 1: "🟢 acceptable", 0: "⚪ neutral", -2: "❌ avoid"}[sc],
                     "Preferred": ", ".join(UTILITIES[name][0])})
        if sc < 0:
            issues.append(f"**{name}** in {ZONE_NAMES[zone]} — avoid; preferred {', '.join(UTILITIES[name][0])}")
    if not v["stair_clockwise"]:
        issues.append("Staircase turns anti-clockwise going up — Vastu prefers clockwise.")
    tilt = v["north_deg"] % 90
    if 10 < tilt < 80:
        issues.append(f"Building axes are {min(tilt, 90 - tilt):.0f}° off the cardinal directions — Vastu prefers "
                      "alignment within about ±10°; zones near the boundaries become ambiguous.")
    pct = 100 * (total + maxp) / (2 * maxp) if maxp else 0.0     # −2…+2 mapped to 0…100 %
    return {"panels": P, "floors": floors, "issues": issues, "good": good, "utilities": util,
            "entrance": (ex, ey, ez), "score_pct": pct, "settings": v}


def suggest(b, room_lists: dict, north_deg: float) -> dict:
    """Best room-to-panel assignment for each floor (maximum Vastu score), with the staircase on the same panel
    at every floor and upper-floor toilets rewarded for being above lower ones. Uses the Hungarian method."""
    from scipy.optimize import linear_sum_assignment
    P = panels(b, north_deg)
    n = len(P)
    lists = {f: (list(room_lists.get(f, [])) + ["Open / lobby"] * n)[:n] for f in range(b.n_storeys)}
    has_stair = any("Staircase" in lists[f] for f in lists)
    stair_options = [k for k in range(n)] if has_stair else [None]
    best = None
    for sp in stair_options:
        total = 0
        plan = {}
        toilets_below = set()
        for f in range(b.n_storeys):
            rooms = [r for r in lists[f] if r != "Staircase"] if sp is not None and "Staircase" in lists[f] else list(lists[f])
            free = [k for k in range(n) if not (sp is not None and "Staircase" in lists[f] and k == sp)]
            rooms = (rooms + ["Open / lobby"] * len(free))[:len(free)]
            C = np.zeros((len(rooms), len(free)))
            for a, r in enumerate(rooms):
                for c_, k in enumerate(free):
                    C[a, c_] = score(r, P[k]["zone"]) + (0.5 if (r == "Toilet / bath" and k in toilets_below) else 0) \
                        - (3 if size_checks(r, P[k]) else 0)
            ri, ci = linear_sum_assignment(-C)
            fl = {}
            for a, c_ in zip(ri, ci):
                fl[P[free[c_]]["panel"]] = rooms[a]
                total += C[a, c_]
                if rooms[a] == "Toilet / bath":
                    toilets_below.add(free[c_])
            if sp is not None and "Staircase" in lists[f]:
                fl[P[sp]["panel"]] = "Staircase"
                total += score("Staircase", P[sp]["zone"]) - (3 if size_checks("Staircase", P[sp]) else 0)
            plan[f] = fl
        if best is None or total > best[0]:
            best = (total, plan)
    return best[1]
