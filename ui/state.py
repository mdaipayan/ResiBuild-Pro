"""Shared session state, cached computations and small drawing helpers."""
from __future__ import annotations

import json
from datetime import date

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core.estimate import DEFAULT_RATES, MATERIAL_NORMS, take_off
from core.model import Building
from core.pipeline import run_all

COLORS = {"col": "#D32F2F", "beam": "#1565C0", "slab": "#BBDEFB", "ok": "#2E7D32",
          "bad": "#C62828", "warn": "#EF6C00", "steel": "#455A64"}


def _upgrade(b):
    """A Building kept in the session from before an app update can miss new fields (or be an
    instance of the old class). Rebuild it from its own data so new fields take their defaults."""
    fields = Building.__dataclass_fields__
    if type(b) is Building and all(hasattr(b, f) for f in fields):
        return b
    try:
        data = {f: getattr(b, f) for f in getattr(b, "__dataclass_fields__", {}) if hasattr(b, f)}
        return Building(**{k: v for k, v in data.items() if k in fields})
    except Exception:
        return Building()


def init_state():
    ss = st.session_state
    if "building" not in ss:
        ss.building = Building()
    else:
        ss.building = _upgrade(ss.building)
    ss.setdefault("learn", True)
    ss.setdefault("rates", {k: list(v) for k, v in DEFAULT_RATES.items()})
    ss.setdefault("extras", {"Electrical works": 8.0, "Plumbing & sanitary": 7.0, "Contingencies": 3.0})
    ss.setdefault("stair_m3", 1.6)
    ss.setdefault("start_date", date.today())
    ss.setdefault("productivity", {})
    ss.setdefault("site_log", pd.DataFrame(columns=["Date", "Activity", "Labour (nos)", "Work done",
                                                     "Weather", "Remarks"]))
    ss.setdefault("receipts", pd.DataFrame(columns=["Date", "Material", "Quantity", "Supplier", "Bill no."]))
    ss.setdefault("payments", pd.DataFrame(columns=["Date", "Paid to", "Purpose", "Amount (₹)"]))


@st.cache_data(show_spinner="Running analysis and design…")
def _run(building_json: str):
    return run_all(Building.from_json(building_json))


# ---------------------------------------------------------------- values that survive page changes
# Streamlit removes a widget's state when the user opens another page. kv() gives the widget its last value
# (from a shadow store) and keep() saves it after each run, so inputs are still there on return.
def kv(key, default):
    shadow = st.session_state.setdefault("_keep", {})
    return st.session_state[key] if key in st.session_state else shadow.get(key, default)


def keep(key, value):
    st.session_state.setdefault("_keep", {})[key] = value
    return value


class SavedFile:
    """Stand-in for an UploadedFile kept in session state."""
    def __init__(self, d):
        self.name, self.file_id, self._data = d["name"], d["id"], d["data"]

    def getvalue(self):
        return self._data


def remembered_upload(slot: str, up):
    """Return the new upload, or the one saved earlier in this session (None if neither)."""
    store = st.session_state.setdefault("_uploads", {})
    if up is not None:
        store[slot] = {"name": up.name, "id": up.file_id, "data": up.getvalue()}
        return up
    return SavedFile(store[slot]) if slot in store else None


def forget_upload(slot: str):
    st.session_state.setdefault("_uploads", {}).pop(slot, None)


def results():
    return _run(st.session_state.building.to_json())


def bbs():
    """Detailed bar bending schedule for the current building (fast, ~ms)."""
    from core.detailing import building_bbs
    from core.framedesign import ductile_on
    b = st.session_state.building
    return building_bbs(b, results(), ductile_on(b))


def quantities():
    b = st.session_state.building
    steel = None
    if st.session_state.get("steel_from_bbs", True):
        from core.detailing import steel_by_member
        try:
            steel = steel_by_member(bbs())
        except Exception:          # never let detailing break the estimate
            steel = None
    return take_off(b, results(), staircase_m3_per_storey=st.session_state.stair_m3, steel_bbs=steel)


def learn_steps(steps, title="Show step-by-step calculation"):
    """Show the calculation steps (teaching view)."""
    if st.session_state.get("learn", True):
        with st.expander(title, expanded=False):
            for s in steps:
                st.markdown(s)


def status_badge(status: str) -> str:
    return {"OK": "🟢 OK", "REVISE": "🔴 REVISE", "CHECK": "🟠 CHECK"}.get(status, status)


# ---------------------------------------------------------------- project file
def export_project() -> str:
    ss = st.session_state
    data = {
        "building": json.loads(ss.building.to_json()),
        "rates": ss.rates, "extras": ss.extras, "stair_m3": ss.stair_m3,
        "start_date": str(ss.start_date), "productivity": ss.productivity,
        "site_log": ss.site_log.astype(str).to_dict("records"),
        "receipts": ss.receipts.astype(str).to_dict("records"),
        "payments": ss.payments.astype(str).to_dict("records"),
        "billing": ss.get("billing"),
    }
    return json.dumps(data, indent=2, ensure_ascii=False)


def import_project(text: str):
    ss = st.session_state
    data = json.loads(text)
    ss.building = Building.from_json(json.dumps(data["building"]))
    ss.rates = data.get("rates", ss.rates)
    ss.extras = data.get("extras", ss.extras)
    ss.stair_m3 = data.get("stair_m3", ss.stair_m3)
    if data.get("start_date"):
        ss.start_date = date.fromisoformat(data["start_date"])
    ss.productivity = data.get("productivity", {})
    if data.get("billing"):
        ss.billing = data["billing"]
        ss.pop("bill_items", None)
    for key in ("site_log", "receipts", "payments"):
        if data.get(key):
            df = pd.DataFrame(data[key])
            for c in df.columns:
                if c.startswith("Quantity") or c.startswith("Amount") or c.startswith("Labour"):
                    df[c] = pd.to_numeric(df[c], errors="coerce")
            ss[key] = df


# ---------------------------------------------------------------- drawings
def plan_figure(b: Building, color_cols=None, col_text=None, title="Structural plan"):
    """Plan view: grid, beams, columns (optionally coloured by a value), slab panel labels."""
    fig = go.Figure()
    xg, yg = b.x_grid, b.y_grid
    for i in range(len(b.x_spans)):
        for j in range(len(b.y_spans)):
            fig.add_shape(type="rect", x0=xg[i], x1=xg[i + 1], y0=yg[j], y1=yg[j + 1],
                          fillcolor=COLORS["slab"], line=dict(width=0), layer="below", opacity=0.6)
            fig.add_annotation(x=(xg[i] + xg[i + 1]) / 2, y=(yg[j] + yg[j + 1]) / 2,
                               text=f"S{i+1}{chr(65+j)}<br>{b.x_spans[i]:.2f}×{b.y_spans[j]:.2f}",
                               showarrow=False, font=dict(size=11, color="#0D47A1"))
    for y in yg:
        fig.add_trace(go.Scatter(x=[xg[0], xg[-1]], y=[y, y], mode="lines",
                                 line=dict(color=COLORS["beam"], width=6), hoverinfo="skip", showlegend=False))
    for x in xg:
        fig.add_trace(go.Scatter(x=[x, x], y=[yg[0], yg[-1]], mode="lines",
                                 line=dict(color=COLORS["beam"], width=6), hoverinfo="skip", showlegend=False))
    xs, ys, names = [], [], []
    for i, x in enumerate(xg):
        for j, y in enumerate(yg):
            xs.append(x)
            ys.append(y)
            names.append(f"{chr(65+j)}{i+1}")
    marker = dict(size=18, symbol="square", color=COLORS["col"], line=dict(color="black", width=1))
    if color_cols is not None:
        marker.update(color=color_cols, colorscale="Turbo", showscale=True, colorbar=dict(title="kN"))
    fig.add_trace(go.Scatter(x=xs, y=ys, mode="markers+text", marker=marker,
                             text=col_text or names, textposition="top right",
                             hovertext=names, showlegend=False))
    for i, x in enumerate(xg):
        fig.add_annotation(x=x, y=yg[-1] + 0.7, text=f"<b>{i+1}</b>", showarrow=False,
                           font=dict(size=14, color="white"), bgcolor="#37474F")
    for j, y in enumerate(yg):
        fig.add_annotation(x=xg[0] - 0.7, y=y, text=f"<b>{chr(65+j)}</b>", showarrow=False,
                           font=dict(size=14, color="white"), bgcolor="#37474F")
    add_property_lines(fig, b)
    fig.update_layout(title=title, height=480, margin=dict(l=20, r=20, t=50, b=20),
                      xaxis=dict(title="X (m)", scaleanchor="y", zeroline=False),
                      yaxis=dict(title="Y (m)", zeroline=False), plot_bgcolor="white")
    return fig


def add_property_lines(fig, b, pad=1.2):
    """Draw declared plot boundaries as dashed brown lines."""
    cx, cy = b.col_D / 2000 + b.boundary_gap, b.col_b / 2000 + b.boundary_gap
    x0, x1, y0, y1 = -cx, b.Lx + cx, -cy, b.Ly + cy
    segs = []
    if b.boundary_left:
        segs.append(((x0, y0 - pad), (x0, y1 + pad)))
    if b.boundary_right:
        segs.append(((x1, y0 - pad), (x1, y1 + pad)))
    if b.boundary_bottom:
        segs.append(((x0 - pad, y0), (x1 + pad, y0)))
    if b.boundary_top:
        segs.append(((x0 - pad, y1), (x1 + pad, y1)))
    for k, (p, q) in enumerate(segs):
        fig.add_trace(go.Scatter(x=[p[0], q[0]], y=[p[1], q[1]], mode="lines", name="Property line",
                                 line=dict(color="#6D4C41", width=3, dash="dash"), showlegend=k == 0))
