"""IS 456:2000 helper functions (limit state method)."""
from __future__ import annotations

import math

import numpy as np

ES = 2.0e5  # N/mm^2


def xu_max_ratio(fy: float) -> float:
    """xu,max / d  (IS 456 Cl. 38.1, Note)."""
    if fy <= 250:
        return 0.53
    if fy <= 415:
        return 0.48
    return 0.46


def R_lim(fck: float, fy: float) -> float:
    """Mu,lim / (b d²) in N/mm² (IS 456 Annex G-1.1)."""
    k = xu_max_ratio(fy)
    return 0.36 * fck * k * (1 - 0.42 * k)


def ast_required(Mu_kNm: float, b: float, d: float, fck: float, fy: float) -> float:
    """Tension steel (mm²) for a singly reinforced rectangular section, IS 456 G-1.1(b)."""
    Mu = Mu_kNm * 1e6
    if Mu <= 0:
        return 0.0
    disc = 1 - 4.6 * Mu / (fck * b * d ** 2)
    if disc < 0:
        return float("nan")  # section too small for singly reinforced
    return 0.5 * fck / fy * (1 - math.sqrt(disc)) * b * d


def tau_c(pt_percent: float, fck: float) -> float:
    """Design shear strength of concrete (IS 456 Table 19), SP-16 closed form."""
    pt = min(max(pt_percent, 0.15), 3.0)
    beta = max(0.8 * min(fck, 40) / (6.89 * pt), 1.0)
    return 0.85 * math.sqrt(0.8 * min(fck, 40)) * (math.sqrt(1 + 5 * beta) - 1) / (6 * beta)


def tau_c_max(fck: float) -> float:
    """Maximum shear stress (IS 456 Table 20)."""
    table = {15: 2.5, 20: 2.8, 25: 3.1, 30: 3.5, 35: 3.7, 40: 4.0}
    keys = sorted(table)
    return float(np.interp(fck, keys, [table[k] for k in keys]))


def slab_shear_k(D: float) -> float:
    """Factor k for solid slabs (IS 456 Cl. 40.2.1.1)."""
    Ds = [150, 175, 200, 225, 250, 275, 300]
    ks = [1.30, 1.25, 1.20, 1.15, 1.10, 1.05, 1.00]
    return float(np.interp(D, Ds, ks))


def tau_bd(fck: float) -> float:
    """Design bond stress for deformed bars in tension (Cl. 26.2.1.1, +60%)."""
    table = {20: 1.2, 25: 1.4, 30: 1.5, 35: 1.7, 40: 1.9}
    keys = sorted(table)
    return 1.6 * float(np.interp(fck, keys, [table[k] for k in keys]))


def dev_length(phi: float, fy: float, fck: float) -> float:
    """Development length Ld (mm), Cl. 26.2.1."""
    return phi * 0.87 * fy / (4 * tau_bd(fck))


def mod_factor_tension(fs: float, pt: float) -> float:
    """Modification factor for tension steel (IS 456 Fig. 4) — common curve fit."""
    pt = max(pt, 0.1)
    mf = 1 / (0.225 + 0.003225 * fs - 0.625 * math.log10(1 / pt))
    return min(max(mf, 0.0), 2.0)


def bar_area(phi: float) -> float:
    return math.pi * phi ** 2 / 4


def fsc_for(fy: float, d_dash_by_d: float = 0.1) -> float:
    """Stress in compression steel (SP-16 Table F, d'/d ≈ 0.10)."""
    if fy <= 250:
        return 217.0
    if fy <= 415:
        return 353.0
    return 412.0


# ---------- design stress-strain curve of HYSD steel (IS 456 Fig. 23A, SP-16 Table A) ----------
_CURVE = {
    415: ([0.80, 0.85, 0.90, 0.95, 0.975, 1.0], [0.00144, 0.00163, 0.00192, 0.00241, 0.00276, 0.00380]),
    500: ([0.80, 0.85, 0.90, 0.95, 0.975, 1.0], [0.00174, 0.00195, 0.00226, 0.00277, 0.00312, 0.00417]),
}


def steel_stress(strain: float, fy: float) -> float:
    """Design stress (N/mm²) for a given strain; sign follows strain."""
    s = abs(strain)
    fyd = 0.87 * fy
    if fy <= 250:
        f = min(ES * s, fyd)
    else:
        key = 415 if fy <= 450 else 500
        ratios, strains = _CURVE[key]
        e_el = 0.8 * fyd / ES
        if s <= e_el:
            f = ES * s
        elif s >= strains[-1]:
            f = fyd
        else:
            f = fyd * float(np.interp(s, [e_el] + strains, [0.8] + ratios))
    return math.copysign(f, strain)


def steel_stress_vec(strain, fy: float):
    """Vectorised steel_stress for an array of strains."""
    e = np.asarray(strain, float)
    s = np.abs(e)
    fyd = 0.87 * fy
    if fy <= 250:
        f = np.minimum(ES * s, fyd)
    else:
        key = 415 if fy <= 450 else 500
        ratios, strains = _CURVE[key]
        f = np.where(s <= 0.8 * fyd / ES, ES * s, fyd * np.interp(s, strains, ratios))
    return np.sign(e) * f
