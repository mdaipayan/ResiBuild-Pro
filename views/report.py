import html

import markdown_it
import streamlit as st

from core.estimate import boq
from ui.state import quantities, results

st.title("📄 Design report")
b = st.session_state.building
res = results()
q = quantities()
md = markdown_it.MarkdownIt()

parts = [f"# Structural design report — {html.escape(b.name)}",
         f"**Location:** {html.escape(b.location)} | **Type:** G+{b.n_storeys-1} | "
         f"**Grid:** X = {b.x_spans} m, Y = {b.y_spans} m | **Materials:** M{b.fck:.0f}, Fe{b.fy:.0f} | "
         f"**SBC:** {b.sbc:.0f} kN/m²",
         "Design to IS 456:2000 (limit state), loads to IS 875 Parts 1 & 2. Gravity loads only.",
         "## 1. Slabs"]
for lvl, panels in res["slabs"].items():
    for p in panels:
        parts += p["steps"]
parts.append("## 2. Beams")
for bm in res["beams"]:
    for sp in bm["spans"]:
        parts += sp["steps"]
parts.append("## 3. Columns")
for c in res["columns"]:
    parts += c["steps"]
parts.append("## 4. Footings")
for f in res["footings"]:
    parts += f["steps"]
if b.heavy_loads:
    from dataclasses import replace as _rep
    from core import heavyload as _H
    from ui.state import _run as _r
    _a = _H.assess(b, res, _r(_rep(b, heavy_loads=[]).to_json()))
    parts.append(f"## Pool / tank on slab — total {_a['W_total']:.0f} kN")
    for _w in _a["items"]:
        parts += _w["steps"]
    for _s in _a["slabs"]:
        parts.append(f"**Support slab {_s['panel']}**: required {_s['t_required'] or '> 400'} mm "
                     f"(given {_s['t_given']:.0f} mm) — {_s['status']}")
    for _sb in _a["secondary"][:1]:
        parts += _sb["steps"]
    parts += [f"- {_t}: {_x}" for _t, _x in _H.CHECKLIST]
from core.vastu import evaluate as _vastu_eval
_ev = _vastu_eval(b)
if any(_ev["settings"]["rooms"].values()):
    parts.append(f"## Vastu planning (traditional guidelines) — score {_ev['score_pct']:.0f} %")
    for f, rows in enumerate(_ev["floors"]):
        placed = [f"{r['panel']}: {r['room']} ({r['zone']}, {r['verdict']})" for r in rows if r["room"]]
        if placed:
            parts.append(("Ground floor" if f == 0 else f"Floor {f}") + " — " + "; ".join(placed))
    parts += [f"- {x}" for x in _ev["issues"]]
parts.append("## 5. Bill of quantities")
df = boq(q, {k: tuple(v) for k, v in st.session_state.rates.items()}, st.session_state.extras, fck=b.fck)
parts.append(df.to_markdown(index=False))
parts.append(f"**Total: ₹ {df['Amount (₹)'].sum():,.0f}** (rates illustrative — verify with current SOR)")
from core.engineer import name_tag as _nt
parts.append(f"---\n**Prepared by:** {_nt()}  \n*Prepared with ResiBuild. All results must be checked and signed by a "
             "qualified structural engineer.*")
body = "\n\n".join(parts)

page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{html.escape(b.name)} – design report</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;max-width:900px;margin:30px auto;line-height:1.5;color:#222}}
h1{{color:#0D47A1}}h2{{color:#1565C0;border-bottom:2px solid #90CAF9}}h3{{color:#37474F;margin-top:1.4em}}
table{{border-collapse:collapse}}td,th{{border:1px solid #ccc;padding:4px 8px}}th{{background:#E3F2FD}}
@media print{{h3{{page-break-after:avoid}}}}</style></head><body>{md.enable('table').render(body)}</body></html>"""

st.download_button("⬇️ Download report (HTML — open and print to PDF)", page, f"{b.name}_design_report.html",
                   "text/html", type="primary")
st.caption(f"{res['n_members']} members, {res['n_revise']} needing revision.")
with st.expander("Preview", expanded=True):
    st.markdown(body)
