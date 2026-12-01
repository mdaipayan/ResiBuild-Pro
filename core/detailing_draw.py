"""Colour drawings for the detailing module: beam elevation + sections, slab plan."""
from __future__ import annotations

import io
import re

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Circle, Rectangle

COL = {"bot": "#1565C0", "top": "#C62828", "bot_x": "#2E7D32", "top_x": "#EF6C00", "link": "#757575",
       "conc": "#ECEFF1", "col": "#B0BEC5", "dense": "#FFF59D", "corner": "#8E24AA"}


def _png(fig) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()


def beam_elevation(det: dict) -> bytes:
    X, c, D, bw = det["X"], det["c"], det["D"], det["bw"]
    L = X[-1] - X[0]
    vx = max(1.0, L / 12000 * 4)           # vertical exaggeration so bars are readable
    H = D * vx
    fig, ax = plt.subplots(figsize=(min(18, 4 + L / 900), 4.6))
    ax.add_patch(Rectangle((X[0] - c[0] / 2, 0), L + c[0] / 2 + c[-1] / 2, H, fc=COL["conc"], ec="k", lw=1, zorder=0.2))
    for x, w in zip(X, c):
        ax.add_patch(Rectangle((x - w / 2, -0.9 * H), w, 2.8 * H, fc=COL["col"], ec="k", lw=0.8, zorder=1))
        ax.text(x, -1.0 * H, "col", ha="center", va="top", fontsize=7, color="#455A64")
    cov = det["cover"] * vx
    # dense link zones and links
    for b in det["bars"]:
        if b.kind != "link":
            continue
        d = b.draw
        if d.get("zone"):
            for a in (d["x0"], d["x1"] - d["zone"]):
                ax.add_patch(Rectangle((a, 0), d["zone"], H, fc=COL["dense"], ec="none", alpha=0.7, zorder=0.5))
        x, end = d["x0"] + 50, d["x1"] - 50
        while x <= end:
            s = d["s_end"] if d.get("zone") and (x < d["x0"] + d["zone"] or x > d["x1"] - d["zone"]) else d["s_mid"]
            ax.plot([x, x], [cov, H - cov], color=COL["link"], lw=0.5, zorder=2)
            x += s
        mid = (d["x0"] + d["x1"]) / 2
        cap = re.sub(r"\s*\(2d = \d+\)", "", b.remark).replace(", first link", "\nfirst link").replace(", ", "\n")
        ax.text(mid, -0.18 * H, f"{b.mark}: {b.phi}φ links\n{cap}", ha="center", va="top", fontsize=6.5,
                color="#424242")
    # longitudinal bars — offset per bar so laps and extras are visible
    lvl = {"top": 0, "bot": 0}
    for b in det["bars"]:
        if b.kind == "link":
            continue
        d = b.draw
        top = d["top"]
        k = "top" if top else "bot"
        off = lvl[k] * 0.07 * H
        lvl[k] = (lvl[k] + 1) % 4
        y = (H - cov - off) if top else (cov + off)
        if d.get("side"):
            y = H / 2
        colr = (COL["top_x"] if d.get("extra") else COL["top"]) if top else (COL["bot_x"] if d.get("extra") else COL["bot"])
        ax.plot([d["x0"], d["x1"]], [y, y], color=colr, lw=2.2, solid_capstyle="butt", zorder=3)
        if b.shape in ("L", "U"):
            leg = b.dims["B"] * vx
            sgn = -1 if top else 1
            ends = []
            if b.shape == "U":
                ends = [d["x0"], d["x1"]]
            else:
                ends = [d["x0"] if abs(d["x0"] - (X[0] - c[0] / 2)) < c[0] else d["x1"]]
                if abs(d["x1"] - (X[-1] + c[-1] / 2)) < c[-1] and b.shape == "L" and d["x0"] > X[0]:
                    ends = [d["x1"]]
            for e in ends:
                ax.plot([e, e], [y, y + sgn * leg], color=colr, lw=2.2, zorder=3)
        tx = (d["x0"] + d["x1"]) / 2
        ax.text(tx, y + (0.06 * H if top else -0.06 * H), f"{b.mark} {b.n_per}-{b.phi}φ", ha="center",
                va="bottom" if top else "top", fontsize=7, color=colr, fontweight="bold", zorder=4,
                bbox=dict(fc="white", ec="none", alpha=0.8, pad=0.4))
    for i in range(len(X) - 1):
        ax.annotate("", (X[i], 1.95 * H), (X[i + 1], 1.95 * H), arrowprops=dict(arrowstyle="<->", lw=0.8))
        ax.text((X[i] + X[i + 1]) / 2, 2.0 * H, f"{(X[i + 1] - X[i]) / 1000:.2f} m c/c", ha="center",
                va="bottom", fontsize=8)
    ax.set_xlim(X[0] - c[0] - 200, X[-1] + c[-1] + 200)
    ax.set_ylim(-1.6 * H, 2.4 * H)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title(f"{det['name']} — elevation (depth drawn ×{vx:.1f}); {bw:.0f} × {D:.0f} mm, "
                 f"{'IS 13920 ductile' if det['ductile'] else 'gravity'} detailing", fontsize=10, loc="left")
    return _png(fig)


def beam_section(det: dict, which: str = "support") -> bytes:
    """Cross-section at an interior support (top bars max) or at mid-span (bottom max)."""
    bw, D, cov = det["bw"], det["D"], det["cover"]
    fig, ax = plt.subplots(figsize=(2.3, 2.3 * D / bw if D / bw < 3 else 6))
    ax.add_patch(Rectangle((0, 0), bw, D, fc=COL["conc"], ec="k", lw=1.2))
    lp = max(b.phi for b in det["bars"] if b.kind == "link")
    ax.add_patch(Rectangle((cov + lp / 2, cov + lp / 2), bw - 2 * cov - lp, D - 2 * cov - lp, fc="none",
                           ec=COL["link"], lw=1.5))
    cont_t = [b for b in det["bars"] if b.kind != "link" and b.draw["top"] and not b.draw.get("extra")]
    cont_b = [b for b in det["bars"] if b.kind != "link" and not b.draw["top"] and not b.draw.get("extra")]
    ex_t = [b for b in det["bars"] if b.kind != "link" and b.draw["top"] and b.draw.get("extra")]
    ex_b = [b for b in det["bars"] if b.kind != "link" and not b.draw["top"] and b.draw.get("extra")]

    def row(phis, y, colr):
        n = len(phis)
        if n == 0:
            return
        phis = sorted(phis, reverse=True)
        phis = phis[::2] + phis[1::2][::-1]          # big bars at the corners
        x0 = cov + lp + phis[0] / 2
        x1 = bw - cov - lp - phis[-1] / 2
        for k, p in enumerate(phis):
            x = x0 + (x1 - x0) * (k / (n - 1) if n > 1 else 0.5)
            ax.add_patch(Circle((x, y), p / 2, fc=colr, ec="k", lw=0.5))

    ct = [cont_t[0].phi] * 2 if cont_t else []
    cb = [cont_b[0].phi] * 2 if cont_b else []
    et = max(ex_t, key=lambda b: b.n_per * b.phi ** 2, default=None)
    eb = max(ex_b, key=lambda b: b.n_per * b.phi ** 2, default=None)
    yt = D - cov - lp - 8
    yb = cov + lp + 8
    if which == "support":
        row(ct + ([et.phi] * et.n_per if et else []), yt, COL["top"])
        row(cb, yb, COL["bot"])
        title = "At support (worst)"
    else:
        row(ct, yt, COL["top"])
        row(cb + ([eb.phi] * eb.n_per if eb else []), yb, COL["bot"])
        title = "At mid-span (worst)"
    ax.set_xlim(-30, bw + 30)
    ax.set_ylim(-30, D + 30)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title(title, fontsize=9)
    return _png(fig)


def slab_plan(sd: dict, b) -> bytes:
    Xg, Yg = sd["Xg"], sd["Yg"]
    W, H = Xg[-1], Yg[-1]
    fig, ax = plt.subplots(figsize=(min(14, 3 + W / 1000 * 1.2), min(14, 3 + H / 1000 * 1.2)))
    bw = 230
    for x in Xg:
        ax.add_patch(Rectangle((x - bw / 2, -bw / 2), bw, H + bw, fc=COL["col"], ec="none", alpha=0.6))
    for y in Yg:
        ax.add_patch(Rectangle((-bw / 2, y - bw / 2), W + bw, bw, fc=COL["col"], ec="none", alpha=0.6))
    for (i, j), p in sd["by"].items():
        ax.text((Xg[i] + Xg[i + 1]) / 2, (Yg[j] + Yg[j + 1]) / 2, p["panel"], ha="center", va="center",
                fontsize=11, color="#9E9E9E", fontweight="bold")
    for r in sd["bars"]:
        d = r.draw
        if not d:
            continue
        i, j = d["panel"]
        cx, cy = (Xg[i] + Xg[i + 1]) / 2, (Yg[j] + Yg[j + 1]) / 2
        if "corner" in d:
            if d.get("_drawn"):
                continue
            s = d["size"]
            xx = Xg[i] if "W" in d["corner"] else Xg[i + 1] - s
            yy = Yg[j] if "S" in d["corner"] else Yg[j + 1] - s
            ax.add_patch(Rectangle((xx, yy), s, s, fc="none", ec=COL["corner"], hatch="++", lw=0.8, alpha=0.8))
            if r.position.endswith("X"):
                ax.text(xx + s / 2, yy + s / 2, r.mark, fontsize=6, color=COL["corner"], ha="center",
                        va="center", bbox=dict(fc="white", ec="none", alpha=0.85, pad=0.3))
            continue
        top = d["layer"] == "top"
        colr = (COL["top"] if "Top over" in r.position else COL["top_x"]) if top else \
            (COL["bot"] if d["dir"] == "X" else COL["bot_x"])
        off = (0.18 if top else -0.12) * ((Yg[j + 1] - Yg[j]) if d["dir"] == "X" else (Xg[i + 1] - Xg[i]))
        if top and "at" in d:
            # place the top bar next to its edge
            pass
        if d["dir"] == "X":
            alt = "0.30" in r.remark
            y = cy + off + (350 if alt else 0)
            ax.plot([d["a"], d["e"]], [y, y], color=colr, lw=2.0, ls="--" if alt else "-")
            ax.text((d["a"] + d["e"]) / 2, y + 60, f"{r.mark} {r.phi}φ@{d['s'] if not top else r.remark.split(' c/c')[0].replace('@ ', '')}",
                    fontsize=6.5, color=colr, ha="center", va="bottom")
        else:
            alt = "0.30" in r.remark
            x = cx + off + (350 if alt else 0)
            ax.plot([x, x], [d["a"], d["e"]], color=colr, lw=2.0, ls="--" if alt else "-")
            ax.text(x + 60, (d["a"] + d["e"]) / 2, f"{r.mark} {r.phi}φ@{d['s'] if not top else r.remark.split(' c/c')[0].replace('@ ', '')}",
                    fontsize=6.5, color=colr, rotation=90, ha="left", va="center")
    ax.set_xlim(-600, W + 600)
    ax.set_ylim(-600, H + 600)
    ax.set_aspect("equal")
    ax.axis("off")
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    ax.legend(handles=[Line2D([], [], color=COL["bot"], lw=2, label="Bottom bars along X"),
                       Line2D([], [], color=COL["bot_x"], lw=2, label="Bottom bars along Y"),
                       Line2D([], [], color=COL["top"], lw=2, label="Top bars over continuous edges (0.15 l)"),
                       Line2D([], [], color=COL["top"], lw=2, ls="--", label="Alternate top bars (0.30 l)"),
                       Line2D([], [], color=COL["top_x"], lw=2, label="Top bars at outer edges"),
                       Patch(fc="none", ec=COL["corner"], hatch="++", label="Corner torsion mesh (top)")],
              loc="upper center", bbox_to_anchor=(0.5, -0.01), ncol=3, fontsize=7, frameon=False)
    ax.set_title(f"{sd['level']} slab — reinforcement plan (one typical bar shown per set)", fontsize=10,
                 loc="left")
    return _png(fig)


def column_elevation(ct: dict, b) -> bytes:
    """Elevation of one column type: footing, levels, bar lifts with laps, tie zones."""
    lv = [z * 1000 for z in ct["levels"]]
    zf = -b.footing_depth * 1000
    Df = ct["Df"]
    Dc = ct["Dc"]
    hx = 2.2                                        # horizontal exaggeration for readability
    W = Dc * hx
    fig, ax = plt.subplots(figsize=(5.2, 9))
    Bf = max(W * 2.6, 1600)
    ax.add_patch(Rectangle((-Bf / 2, zf), Bf, Df, fc=COL["col"], ec="k", lw=1))
    ax.text(Bf / 2 + 60, zf + Df / 2, "footing", va="center", fontsize=8, color="#455A64")
    ax.add_patch(Rectangle((-W / 2, zf + Df), W, lv[-1] - zf - Df, fc=COL["conc"], ec="k", lw=1, zorder=0.2))
    ax.axhline(0, color="#8D6E63", lw=1, ls="--")
    ax.text(-Bf / 2, 40, "GL", fontsize=8, color="#8D6E63")
    names = ["Plinth"] + [f"Floor {k}" for k in range(1, len(lv) - 1)] + ["Roof"]
    for z, nm in zip(lv, names):
        ax.add_patch(Rectangle((-W / 2 - 500, z - ct["beamD"]), W + 1000, ct["beamD"], fc="#CFD8DC",
                               ec="#90A4AE", lw=0.6, zorder=0.3))
        ax.text(W / 2 + 560, z, f"{nm}  +{z / 1000:.2f}", va="center", fontsize=8)
    # tie zones (ductile)
    tie = next(x for x in ct["bars"] if x.position.startswith("Ties"))
    if ct["ductile"]:
        import re as _re
        m = _re.search(r"lo = (\d+)", tie.remark)
        lo = float(m.group(1)) if m else 0
        ax.add_patch(Rectangle((-W / 2, zf + Df - 300), W, lo + 300, fc=COL["dense"], ec="none", alpha=0.8,
                               zorder=0.4))
        ax.add_patch(Rectangle((-W / 2, lv[0] - ct["beamD"] - lo), W, lo + ct["beamD"], fc=COL["dense"],
                               ec="none", alpha=0.8, zorder=0.4))
        for z0, z1 in zip(lv[:-1], lv[1:]):
            for a in (z0, z1 - ct["beamD"] - lo):
                ax.add_patch(Rectangle((-W / 2, a), W, lo, fc=COL["dense"], ec="none", alpha=0.8, zorder=0.4))
            ax.add_patch(Rectangle((-W / 2, z1 - ct["beamD"]), W, ct["beamD"], fc=COL["dense"], ec="none",
                                   alpha=0.8, zorder=0.4))
    # bars: two groups drawn at the two faces
    main = [x for x in ct["bars"] if x.position.startswith("Main")]
    groups = {}
    for x in main:
        groups.setdefault(x.remark + str(x.n_per) + ("g2" if x.mark > main[len(main) // 2 - 1].mark and ct["ductile"] else ""), []).append(x)
    xs = [-W / 2 + 40 * hx, W / 2 - 40 * hx]
    palette = [COL["bot"], COL["top"]]
    half = len(main) // 2 if ct["ductile"] else len(main)
    sets = [main[:half], main[half:]] if ct["ductile"] else [main, main]
    for k, (x0, bars) in enumerate(zip(xs, sets)):
        for i, bar in enumerate(bars):
            dx = (14 if i % 2 else 0) * (1 if k == 0 else -1)
            ax.plot([x0 + dx, x0 + dx], [bar.draw["z0"], bar.draw["z1"]], color=palette[k], lw=2.2,
                    solid_capstyle="butt")
            if bar.shape in ("L", "U"):
                if bar.draw["z0"] == ct["z_bot"]:
                    ax.plot([x0 + dx, x0 + dx + (1 if k == 0 else -1) * -ct["foot"] * hx * 0 - (ct["foot"] if k == 0 else -ct["foot"])],
                            [ct["z_bot"], ct["z_bot"]], color=palette[k], lw=2.2)
                if bar.draw["z1"] == ct["z_top"]:
                    ax.plot([x0 + dx, x0 + dx + (ct["head"] if k == 0 else -ct["head"])],
                            [ct["z_top"], ct["z_top"]], color=palette[k], lw=2.2)
            if k == 0:
                ax.text(x0 - 90, (bar.draw["z0"] + bar.draw["z1"]) / 2, f"{bar.mark}", ha="right", va="center",
                        fontsize=7, color=palette[k], fontweight="bold")
    ax.text(0, ct["z_top"] + 350, f"{ct['n']}-{ct['phi']}φ, ties {tie.phi}φ: {tie.remark}", ha="center",
            fontsize=7.5, wrap=True)
    ax.set_xlim(-Bf / 2 - 300, W / 2 + 2300)
    ax.set_ylim(zf - 300, lv[-1] + 800)
    ax.axis("off")
    ax.set_title(f"{ct['name']}\nelevation (width drawn ×{hx:.1f}); "
                 + ("laps staggered in the central half (IS 13920)" if ct["ductile"] else "laps just above floor level"),
                 fontsize=9, loc="left")
    return _png(fig)


def column_section(ct: dict) -> bytes:
    bc, Dc, cov, t, phi, n = ct["bc"], ct["Dc"], ct["cover"], ct["tphi"], ct["phi"], ct["n"]
    fig, ax = plt.subplots(figsize=(2.6, 2.6 * Dc / bc if Dc / bc < 2.6 else 6.5))
    ax.add_patch(Rectangle((0, 0), bc, Dc, fc=COL["conc"], ec="k", lw=1.2))
    ax.add_patch(Rectangle((cov + t / 2, cov + t / 2), bc - 2 * cov - t, Dc - 2 * cov - t, fc="none",
                           ec=COL["link"], lw=1.6))
    x0, x1 = cov + t + phi / 2, bc - cov - t - phi / 2
    per = (n - 4) // 2
    ys = [cov + t + phi / 2 + k * (Dc - 2 * (cov + t) - phi) / (per + 1) for k in range(per + 2)]
    for y in ys:
        for x in (x0, x1):
            ax.add_patch(Circle((x, y), phi / 2, fc=COL["top"], ec="k", lw=0.5))
    ct_bar = next((x for x in ct["bars"] if x.shape == "TIE"), None)
    if ct_bar:
        k = int(ct_bar.remark.split()[0])
        mids = ys[1:-1] if k == len(ys) - 2 else ys[1:-1][::2]
        for y in mids:
            ax.plot([x0 - phi / 2, x1 + phi / 2], [y, y], color=COL["top_x"], lw=1.4)
    ax.set_xlim(-20, bc + 20)
    ax.set_ylim(-20, Dc + 20)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title(f"{bc:.0f} × {Dc:.0f}: {n}-{phi}φ", fontsize=9)
    return _png(fig)


def layout_plan(b, res: dict, det: dict) -> bytes:
    """Column and footing layout: grids with dimensions, column types, footing outlines and marks."""
    Xg = [0.0]
    for s in b.x_spans:
        Xg.append(Xg[-1] + s)
    Yg = [0.0]
    for s in b.y_spans:
        Yg.append(Yg[-1] + s)
    W, H = Xg[-1], Yg[-1]
    fig, ax = plt.subplots(figsize=(11, 11 * (H + 3) / (W + 3)))
    col_type = {}
    for ct in det["columns"]["types"]:
        tag = ct["name"].split()[2]
        for n in ct["names"]:
            col_type[n] = tag
    ftg_type = {fid: t["tag"] for t in det["footings"].get("types", []) for fid in t["ids"]}
    palette = ["#1565C0", "#C62828", "#2E7D32", "#EF6C00", "#6A1B9A", "#00838F", "#AD1457", "#4E342E"]
    types = sorted(set(col_type.values()))
    for x in Xg:
        ax.plot([x, x], [-0.9, H + 0.9], color="#90A4AE", lw=0.7, ls="-.")
    for y in Yg:
        ax.plot([-0.9, W + 0.9], [y, y], color="#90A4AE", lw=0.7, ls="-.")
    for i, x in enumerate(Xg):
        ax.add_patch(Circle((x, H + 1.15), 0.22, fc="white", ec="k", lw=0.8))
        ax.text(x, H + 1.15, str(i + 1), ha="center", va="center", fontsize=9, fontweight="bold")
    for j, y in enumerate(Yg):
        ax.add_patch(Circle((-1.15, y), 0.22, fc="white", ec="k", lw=0.8))
        ax.text(-1.15, y, chr(65 + j), ha="center", va="center", fontsize=9, fontweight="bold")
    for i in range(len(b.x_spans)):
        ax.annotate("", (Xg[i], -1.0), (Xg[i + 1], -1.0), arrowprops=dict(arrowstyle="<->", lw=0.7))
        ax.text((Xg[i] + Xg[i + 1]) / 2, -1.08, f"{b.x_spans[i] * 1000:.0f}", ha="center", va="top", fontsize=8)
    for j in range(len(b.y_spans)):
        ax.annotate("", (W + 1.0, Yg[j]), (W + 1.0, Yg[j + 1]), arrowprops=dict(arrowstyle="<->", lw=0.7))
        ax.text(W + 1.08, (Yg[j] + Yg[j + 1]) / 2, f"{b.y_spans[j] * 1000:.0f}", ha="left", va="center",
                fontsize=8, rotation=90)
    for f in res["footings"]:
        poly = f.get("polygon")
        if not poly:
            continue
        xs, ys = zip(*(list(poly) + [poly[0]]))
        ax.plot(xs, ys, color="#8D6E63", lw=1.0, ls="--")
        tag = ftg_type.get(f["id"], f["id"])
        ax.text(min(xs) + 0.05, min(ys) + 0.05, tag, fontsize=7, color="#6D4C41", va="bottom")
        for st_ in f.get("straps") or []:
            (x0, y0), (x1, y1) = st_["from"], st_["to"]
            w = st_["b"] / 1000
            if abs(x1 - x0) >= abs(y1 - y0):
                ax.add_patch(Rectangle((min(x0, x1), y0 - w / 2), abs(x1 - x0), w, fc="#FFE0B2", ec="#EF6C00",
                                       lw=0.8, alpha=0.9, zorder=1.5))
            else:
                ax.add_patch(Rectangle((x0 - w / 2, min(y0, y1)), w, abs(y1 - y0), fc="#FFE0B2", ec="#EF6C00",
                                       lw=0.8, alpha=0.9, zorder=1.5))
            ax.text((x0 + x1) / 2, (y0 + y1) / 2 + 0.12, f"strap {st_['b']:.0f}×{st_['D']:.0f}", fontsize=6,
                    color="#E65100", ha="center", rotation=0 if abs(x1 - x0) >= abs(y1 - y0) else 90)
    for c in res["columns"]:
        cb, cD = (c.get("size") or (b.col_b, b.col_D))
        tag = col_type.get(c["column"], "?")
        colr = palette[types.index(tag) % len(palette)] if tag in types else "#9E9E9E"
        # col_D is along X (beam convention)
        ax.add_patch(Rectangle((c["x"] - cD / 2000, c["y"] - cb / 2000), cD / 1000, cb / 1000, fc=colr, ec="k", lw=0.6))
        ax.text(c["x"] + 0.18, c["y"] + 0.18, f"{c['column']}\n{tag}", fontsize=7, color=colr, fontweight="bold")
    ax.set_xlim(-1.6, W + 1.6)
    ax.set_ylim(-1.6, H + 1.6)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title("Column and footing layout (grid dimensions in mm, centre to centre; strap beams orange)",
                 fontsize=10, loc="left")
    return _png(fig)


def footing_detail(ft: dict, b, ct: dict | None = None) -> bytes:
    """Plan + section of a footing type (isolated), or plan of a combined / strap footing."""
    cf = b.clear_cover_footing
    if ft["kind"] == "isolated":
        L, B, D = ft["L"], ft["B"], ft["D"]
        bc, Dc = ft["col"]
        fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 4.6), gridspec_kw={"width_ratios": [1, 1.25]})
        # ---- plan
        a1.add_patch(Rectangle((-L / 2 - 100, -B / 2 - 100), L + 200, B + 200, fc="#EFEBE9", ec="#8D6E63",
                               lw=0.8, ls="--"))
        a1.add_patch(Rectangle((-L / 2, -B / 2), L, B, fc=COL["conc"], ec="k", lw=1.2))
        bars = ft["bars"]
        bl = next((x for x in bars if "along L" in x.position), None)
        bb = next((x for x in bars if "along B" in x.position), None)
        if bl:
            n = bl.n_per
            for k in range(n):
                y = -B / 2 + cf + (B - 2 * cf) * k / max(n - 1, 1)
                a1.plot([-L / 2 + cf, L / 2 - cf], [y, y], color=COL["bot"], lw=1.1)
        if bb:
            n = bb.n_per
            for k in range(n):
                x = -L / 2 + cf + (L - 2 * cf) * k / max(n - 1, 1)
                a1.plot([x, x], [-B / 2 + cf, B / 2 - cf], color=COL["bot_x"], lw=1.1)
        a1.add_patch(Rectangle((-Dc / 2, -bc / 2), Dc, bc, fc=COL["col"], ec="k", lw=1, zorder=3))
        a1.annotate("", (-L / 2, -B / 2 - 260), (L / 2, -B / 2 - 260), arrowprops=dict(arrowstyle="<->", lw=0.7))
        a1.text(0, -B / 2 - 300, f"L = {L:.0f}", ha="center", va="top", fontsize=8)
        a1.annotate("", (L / 2 + 260, -B / 2), (L / 2 + 260, B / 2), arrowprops=dict(arrowstyle="<->", lw=0.7))
        a1.text(L / 2 + 300, 0, f"B = {B:.0f}", ha="left", va="center", fontsize=8, rotation=90)
        if bl:
            a1.text(-L / 2, B / 2 + 140, f"{bl.mark}: {bl.n_per}-{bl.phi}φ along L (bottom)", color=COL["bot"], fontsize=7.5)
        if bb:
            a1.text(-L / 2, B / 2 + 300, f"{bb.mark}: {bb.n_per}-{bb.phi}φ along B (on top of {bl.mark if bl else ''})",
                    color=COL["bot_x"], fontsize=7.5)
        a1.set_xlim(-L / 2 - 400, L / 2 + 600)
        a1.set_ylim(-B / 2 - 500, B / 2 + 500)
        a1.set_aspect("equal")
        a1.axis("off")
        a1.set_title("Plan (PCC bed dashed, 100 mm wider all round)", fontsize=8.5)
        # ---- section along L
        zf = -b.footing_depth * 1000
        a2.add_patch(Rectangle((-L / 2 - 100, zf - 100), L + 200, 100, fc="#D7CCC8", ec="#8D6E63", lw=0.8))
        a2.text(L / 2 + 120, zf - 50, "PCC M10, 100", fontsize=7, va="center", color="#6D4C41")
        a2.add_patch(Rectangle((-L / 2, zf), L, D, fc=COL["conc"], ec="k", lw=1.2))
        top_col = b.plinth_height * 1000 + 300
        a2.add_patch(Rectangle((-Dc / 2, zf + D), Dc, top_col - zf - D, fc=COL["conc"], ec="k", lw=1.0))
        a2.axhline(0, color="#8D6E63", ls="--", lw=0.8)
        a2.text(-L / 2 - 80, 30, "GL ±0.00", fontsize=7, color="#6D4C41", ha="right")
        a2.text(-L / 2 - 80, zf, f"{zf / 1000:+.2f}", fontsize=7, ha="right", va="center")
        a2.text(-L / 2 - 80, zf + D, f"{(zf + D) / 1000:+.2f}", fontsize=7, ha="right", va="center")
        yb = zf + cf + (bl.phi if bl else 12) / 2
        if bl:
            xs_ = [-L / 2 + cf, L / 2 - cf]
            if bl.shape == "U":
                leg = bl.dims["B"]
                a2.plot([xs_[0], xs_[0], xs_[1], xs_[1]], [yb + leg, yb, yb, yb + leg], color=COL["bot"], lw=2)
            else:
                a2.plot(xs_, [yb, yb], color=COL["bot"], lw=2)
            n_b = bb.n_per if bb else 0
            for k in range(min(n_b, 14)):
                x = -L / 2 + cf + (L - 2 * cf) * k / max(n_b - 1, 1)
                a2.add_patch(Circle((x, yb + (bl.phi + bb.phi) / 2), bb.phi / 2 * 2.2, fc=COL["bot_x"], ec="none"))
        if ct:
            foot = ct["foot"]
            zb = zf + cf + 2 * 12 + 12
            for xc in (-Dc / 2 + ct["cover"] + 10, Dc / 2 - ct["cover"] - 10):
                sgn = -1 if xc < 0 else 1
                a2.plot([xc, xc], [zb, top_col], color=COL["top"], lw=2)
                a2.plot([xc, xc + sgn * foot], [zb, zb], color=COL["top"], lw=2)
            # ties inside the footing (at least 3) and above
            for z in np.linspace(zf + D - 75, zf + cf + 100, 3):
                a2.plot([-Dc / 2 + ct["cover"], Dc / 2 - ct["cover"]], [z, z], color=COL["link"], lw=1)
            a2.text(Dc / 2 + 60, top_col - 150, f"{ct['n']}-{ct['phi']}φ starters,\nL-leg {foot:.0f} on the mat",
                    fontsize=7, color=COL["top"])
        a2.annotate("", (L / 2 + 60, zf), (L / 2 + 60, zf + D), arrowprops=dict(arrowstyle="<->", lw=0.7))
        a2.text(L / 2 + 100, zf + D / 2, f"D = {D:.0f}", fontsize=8, va="center")
        a2.text(0, zf + cf / 2, f"cover {cf:.0f}", fontsize=6.5, ha="center", va="center", color="#616161")
        a2.set_xlim(-L / 2 - 500, L / 2 + 900)
        a2.set_ylim(zf - 300, top_col + 200)
        a2.set_aspect("equal")
        a2.axis("off")
        a2.set_title("Section along L (3 column ties inside the footing)", fontsize=8.5)
        fig.suptitle(f"{ft['name']} — {L:.0f} × {B:.0f} × {D:.0f} mm", fontsize=10, x=0.02, ha="left")
        return _png(fig)
    # ---- combined / strap: plan from polygon (left) and bar list (right)
    poly = ft["polygon"]
    xs = [p_[0] * 1000 for p_ in poly]
    ys = [p_[1] * 1000 for p_ in poly]
    fig, (ax, at) = plt.subplots(1, 2, figsize=(11, 4.6), gridspec_kw={"width_ratios": [1.2, 1]})
    ax.add_patch(plt.Polygon(list(zip(xs, ys)), fc=COL["conc"], ec="k", lw=1.2))
    # bar lines inside the footing outline (every second bar for clarity)
    x0b, x1b, y0b, y1b = min(xs) + cf, max(xs) - cf, min(ys) + cf, max(ys) - cf
    for z in ft["bars"]:
        if z.shape not in ("A", "U") or "Strap beam" in z.position:
            continue
        along_x = abs(z.dims["A"] - (x1b - x0b)) < abs(z.dims["A"] - (y1b - y0b))
        colr = COL["top"] if "Top" in z.position else (COL["bot"] if along_x else COL["bot_x"])
        n = z.n_per
        for k in range(0, n, 2):
            if along_x:
                y = y0b + (y1b - y0b) * k / max(n - 1, 1) + (45 if "Top" in z.position else 0)
                ax.plot([x0b, x1b], [y, y], color=colr, lw=0.9 if "Top" in z.position else 0.8,
                        ls="--" if "Top" in z.position else "-", zorder=2 if "Top" in z.position else 1)
            else:
                x = x0b + (x1b - x0b) * k / max(n - 1, 1)
                ax.plot([x, x], [y0b, y1b], color=colr, lw=0.8)
    pts = []
    for (cx_, cy_, sz) in ft.get("col_xy", []):
        cb_, cD_ = sz
        ax.add_patch(Rectangle((cx_ * 1000 - cD_ / 2, cy_ * 1000 - cb_ / 2), cD_, cb_, fc=COL["col"], ec="k",
                               lw=0.8, zorder=4))
        pts.append((cx_ * 1000, cy_ * 1000))
    for st_ in ft.get("straps", []):
        (x0, y0), (x1, y1) = st_["from"], st_["to"]
        x0, y0, x1, y1 = x0 * 1000, y0 * 1000, x1 * 1000, y1 * 1000
        pts += [(x0, y0), (x1, y1)]
        w = st_["b"]
        horiz = abs(x1 - x0) > abs(y1 - y0)
        if horiz:
            ax.add_patch(Rectangle((min(x0, x1), y0 - w / 2), abs(x1 - x0), w, fc="#FFE0B2", ec="#EF6C00", lw=1))
        else:
            ax.add_patch(Rectangle((x0 - w / 2, min(y0, y1)), w, abs(y1 - y0), fc="#FFE0B2", ec="#EF6C00", lw=1))
        ax.text((x0 + x1) / 2, (y0 + y1) / 2, f"strap {st_['dir']}", fontsize=7, ha="center", va="center",
                color="#E65100", rotation=0 if horiz else 90)
        for (px, py) in ((x0, y0), (x1, y1)):
            ax.add_patch(Rectangle((px - 115, py - 115), 230, 230, fc=COL["col"], ec="k", lw=0.8, zorder=3))
    allx = xs + [p_[0] for p_ in pts]
    ally = ys + [p_[1] for p_ in pts]
    ax.set_xlim(min(allx) - 500, max(allx) + 500)
    ax.set_ylim(min(ally) - 500, max(ally) + 500)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title("Plan: bottom bars solid (blue along X, green along Y), top bars red dashed; "
                 "every 2nd bar drawn", fontsize=8)
    at.axis("off")
    lines = [f"{ft['ftype']}, D = {ft['D']:.0f} mm, columns {', '.join(ft.get('columns', []))}", ""]
    lines += [f"{z.mark}: {z.n_per}-{z.phi}φ — {z.position}" + (f" ({z.remark})" if "@" in z.remark else "")
              for z in ft["bars"]]
    for st_ in ft.get("straps", []):
        lines.append(f"Strap {st_['dir']}: {st_['b']:.0f} × {st_['D']:.0f}, main {st_['bars']} at "
                     f"{st_.get('main_face', 'top')}, links {st_['stirrups']}; keep loose fill under the strap")
    import textwrap
    wrapped = []
    for ln in lines:
        wrapped += textwrap.wrap(ln, 62) or [""]
    at.text(0, 1, "\n".join(wrapped[:30]), fontsize=7.5, va="top", ha="left", transform=at.transAxes)
    fig.suptitle(f"{ft['name']}", fontsize=10, x=0.02, ha="left")
    return _png(fig)
