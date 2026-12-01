"""Building data model for a regular RCC-framed residential building (G+1 / G+2).

Units: lengths in m (sections in mm), loads in kN, kN/m, kN/m^2, stresses in N/mm^2.

The plan is a rectangular grid. Columns stand at every grid intersection,
beams run along every grid line, and each grid rectangle is one slab panel.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
import json


@dataclass
class Building:
    name: str = "Residential House G+1"
    location: str = "Ramtek, Maharashtra"
    # ---- Geometry ----
    x_spans: list = field(default_factory=lambda: [3.6, 4.2, 3.6])   # m, along X
    y_spans: list = field(default_factory=lambda: [3.9, 4.5])        # m, along Y
    n_storeys: int = 2            # G+1 = 2 storeys
    floor_height: float = 3.0     # m, floor-to-floor
    plinth_height: float = 0.6    # m, above ground level
    footing_depth: float = 1.5    # m, below ground level
    # ---- Materials ----
    fck: float = 25.0             # N/mm^2 (M25)
    fy: float = 500.0             # N/mm^2 (Fe500)
    unit_wt_concrete: float = 25.0  # kN/m^3
    # ---- Member sizes ----
    slab_t: float = 125.0         # mm
    beam_b: float = 230.0         # mm
    beam_D: float = 450.0         # mm
    col_b: float = 230.0          # mm
    col_D: float = 450.0          # mm
    clear_cover_slab: float = 20.0
    clear_cover_beam: float = 25.0
    clear_cover_col: float = 40.0
    clear_cover_footing: float = 50.0
    # ---- Loads (IS 875 Part 1 & 2) ----
    ll_floor: float = 2.0         # kN/m^2, residential floors
    ll_roof: float = 1.5          # kN/m^2, accessible roof
    floor_finish: float = 1.0     # kN/m^2
    roof_finish: float = 1.5      # kN/m^2 (waterproofing + screed)
    wall_t: float = 230.0         # mm, brick wall on beams
    wall_unit_wt: float = 19.25   # kN/m^3, common burnt clay brick masonry without plaster (IS 875-1:2026)
    plaster_mm: float = 12.0      # mm cement plaster on each face of walls (20.4 kN/m^3, IS 875-1:2026)
    parapet_h: float = 1.0        # m
    internal_wall_fraction: float = 0.7  # share of internal beam length carrying a wall
    opening_fraction: float = 0.2        # doors + windows, share of wall area
    # ---- Soil ----
    sbc: float = 150.0            # kN/m^2, safe bearing capacity
    # ---- Plot boundaries (property line flush with outer columns) ----
    boundary_left: bool = False     # at x = 0   (grid line 1)
    boundary_right: bool = False    # at x = Lx  (last numbered line)
    boundary_bottom: bool = False   # at y = 0   (grid line A)
    boundary_top: bool = False      # at y = Ly  (last lettered line)
    boundary_gap: float = 0.0       # m, clear distance from outer column face to property line
    boundary_footing: str = "Auto"  # "Auto", "Strap footing", "Combined footing", "Dummy column"
    dummy_offset: float = 0.6       # m, C1 centre to dummy column centre (minimum; increased if needed)
    min_footing_gap: float = 0.3    # m, below this two footings are combined
    # ---- Member groups (filled by the optimiser; empty = use the sizes above) ----
    beam_groups: dict = field(default_factory=dict)   # {"edge": [b, D], "interior": [b, D], "plinth": [b, D]}
    col_groups: dict = field(default_factory=dict)    # {"Corner": [b, D], "Edge": [b, D], "Interior": [b, D]}
    # ---- Roadside traffic vibration ----
    road_side: str = "None"          # "None", "Bottom (grid A)", "Top", "Left (grid 1)", "Right"
    road_distance: float = 6.0       # m, carriageway edge to building line
    road_condition: str = "Average"  # "Smooth", "Average", "Poor (potholes)", "Speed breaker near house"
    ppv_measured: float = 0.0        # mm/s at ppv_ref_distance (0 = not measured, use estimate)
    ppv_ref_distance: float = 5.0    # m
    soil_class: str = "II – medium (stiff clay, medium sand)"
    spt_n: float = 15.0              # SPT N at footing level
    vib_fmin: float = 8.0            # Hz, dominant traffic band (editable)
    vib_fmax: float = 20.0
    vib_fdom: float = 12.0           # Hz, dominant frequency for the damage limit
    vib_damping: float = 0.05        # ratio; 0.03 bare floor, 0.05 with finishes & partitions
    vib_cycles: float = 5.0          # cycles in one vehicle pulse (limits resonance build-up)
    vib_building_class: str = "Residential"   # or "Sensitive / old masonry"
    vib_model: str = "Typical (empirical)"     # or "Upper bound (resonance)"
    vib_coupling: float = 0.56       # soil → footing coupling (FTA: about −5 dB for 1–2 storey houses)
    vib_floor_amp: float = 2.0       # floor resonance amplification, empirical (FTA: about +6 dB)
    heavy_day: float = 300.0         # heavy vehicles, day (16 h)
    heavy_night: float = 30.0        # heavy vehicles, night (8 h)
    event_s: float = 2.0             # duration of strong vibration per vehicle, s
    # ---- Existing building survey (vertical extension module) ----
    survey: dict = field(default_factory=dict)
    # ---- Heavy area loads on slabs: swimming pool, water tank (see core/heavyload.py) ----
    heavy_loads: list = field(default_factory=list)
    # ---- Cantilever slabs (balconies, chajjas) on outer edge beams → equilibrium torsion (IS 456 Cl. 41) ----
    # each: {"name", "level" (1 = Floor 1 … n = Roof), "edge" (bottom/top/left/right), "from", "to" (span
    #        numbers, 1-based), "a" projection m, "t" root thickness mm, "ll" kN/m², "edge_load" kN/m at the tip}
    cantilevers: list = field(default_factory=list)
    # ---- Off-centre line loads on beams (pool walls, walls set to one side, ledges) → torsion ----
    # each: {"name", "level" (0 = plinth … n = roof), "dir" (X/Y), "grid" ("A".. or "1"..), "from", "to",
    #        "wd", "wl" kN/m, "e" offset from beam centre line m, "torque_only" (load already counted elsewhere)}
    eccentric_loads: list = field(default_factory=list)
    design_compat_torsion: bool = False           # also design the frame (compatibility) torsion, Cl. 41.1
    # ---- Vastu planning (traditional guidelines; does not affect structural design) ----
    vastu: dict = field(default_factory=dict)
    # ---- Seismic (IS 1893 Part 1:2016) ----
    seismic_zone: str = "II"
    seismic_soil: str = "II (medium)"   # I (rock/hard), II (medium), III (soft)
    importance: float = 1.0             # Table 8: 1.0 houses; 1.2 if > 200 occupants
    frame_type: str = "Auto"            # "Auto" (OMRF zone II, SMRF III–V), "OMRF", "SMRF"
    period_formula: str = "With masonry infill"   # or "Bare frame"
    design_basis: str = "Frame + earthquake"      # or "Gravity only (continuous beams)"
    ductile_detailing: str = "Auto"               # "Auto" (IS 13920 in zones III–V), "Always", "Never"
    bearing_increase: float = 25.0                # % increase of SBC under earthquake (IS 1893 Cl. 6.3.5.2)
    # ---- Wind (IS 875 Part 3:2015) ----
    wind_on: bool = True
    wind_speed: float = 44.0            # Vb, m/s (Annex A: Nagpur 44)
    terrain_cat: int = 3                # 1 open sea/flat … 2 open, scattered … 3 suburbs/towns … 4 city centre
    wind_k3: float = 1.0                # topography
    wind_k4: float = 1.0                # cyclonic importance (1.0 outside the 60 km coastal belt)

    # ---------- derived geometry ----------
    @property
    def Lx(self) -> float:
        return float(sum(self.x_spans))

    @property
    def Ly(self) -> float:
        return float(sum(self.y_spans))

    @property
    def x_grid(self) -> list:
        g = [0.0]
        for s in self.x_spans:
            g.append(round(g[-1] + s, 4))
        return g

    @property
    def y_grid(self) -> list:
        g = [0.0]
        for s in self.y_spans:
            g.append(round(g[-1] + s, 4))
        return g

    @property
    def n_columns(self) -> int:
        return (len(self.x_spans) + 1) * (len(self.y_spans) + 1)

    @property
    def plinth_area(self) -> float:
        return self.Lx * self.Ly

    # ---------- member groups ----------
    @staticmethod
    def beam_group(external: bool, level_index: int) -> str:
        return "plinth" if level_index == 0 else ("edge" if external else "interior")

    def beam_size(self, external: bool, level_index: int):
        v = self.beam_groups.get(self.beam_group(external, level_index))
        return (float(v[0]), float(v[1])) if v else (self.beam_b, self.beam_D)

    def col_size(self, ctype: str):
        v = self.col_groups.get(ctype)
        return (float(v[0]), float(v[1])) if v else (self.col_b, self.col_D)

    def with_beam(self, bw, D) -> "Building":
        return replace(self, beam_b=float(bw), beam_D=float(D))

    def with_col(self, cb, cD) -> "Building":
        return replace(self, col_b=float(cb), col_D=float(cD))

    def for_col(self, ctype: str) -> "Building":
        return self.with_col(*self.col_size(ctype))

    # ---------- serialisation ----------
    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    @classmethod
    def from_json(cls, text: str) -> "Building":
        data = json.loads(text)
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    def validate(self) -> list:
        """Return a list of warning strings (empty list = all fine)."""
        w = []
        if self.n_storeys < 1 or self.n_storeys > 3:
            w.append("This version is meant for G to G+2 buildings (1 to 3 storeys).")
        for s in self.x_spans + self.y_spans:
            if s < 2.0 or s > 6.0:
                w.append(f"Span {s} m is outside the usual 2–6 m range for houses.")
                break
        if self.slab_t < 100:
            w.append("Slab thickness below 100 mm is not practical for residential floors.")
        if self.col_b < 230 or self.col_D < 230:
            w.append("Columns smaller than 230 mm are not recommended.")
        if self.seismic_zone in ("III", "IV", "V"):
            w.append(
                f"Seismic zone {self.seismic_zone}: earthquake analysis (IS 1893) and ductile "
                "detailing (IS 13920) are required. This version designs for gravity loads only."
            )
        return w
