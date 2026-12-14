"""
Preview plots shown in the app before anything is sent to SolidWorks.
Each function draws onto a supplied matplotlib Axes so the GUI can embed
these directly in a Tkinter canvas (see gui/app.py).
"""
from __future__ import annotations

import numpy as np
from mpl_toolkits.mplot3d import Axes3D  # noqa: F401 (registers 3d projection)

from core.naca import AirfoilPoints
from core.geometry import WingGeometry
from core.structure import StructureLayout

SPAR_COLORS = ["#d1242f", "#8250df", "#1a7f37", "#bf8700"]

# The 3D preview is very flat (span >> thickness). Fixing the vertical box
# aspect to a multiple of the wing thickness keeps the view readable and
# stable when sweep/dihedral move the section up and down.
Z_THICKNESS_SCALE = 5.0


def _wing_thickness_mm(geometry: WingGeometry) -> float:
    """Largest root/tip section thickness in millimetres."""
    p = geometry.p
    root_t = float(geometry.root_airfoil.y.max() - geometry.root_airfoil.y.min()) * p.root_chord
    tip_t = float(geometry.tip_airfoil.y.max() - geometry.tip_airfoil.y.min()) * p.tip_chord
    return max(root_t, tip_t, 1.0)


def plot_airfoil(ax, airfoil: AirfoilPoints):
    """Single airfoil section, unit chord."""
    ax.clear()
    ax.plot(airfoil.x, airfoil.y, color="#1f6feb", linewidth=1.6)
    ax.fill(airfoil.x, airfoil.y, color="#1f6feb", alpha=0.12)
    ax.axhline(0, color="#888", linewidth=0.5, linestyle="--")
    ax.set_title(airfoil.name, fontsize=10)
    ax.set_aspect("equal")
    ax.set_xlim(-0.05, 1.05)
    margin = 0.15
    ax.set_ylim(-margin, margin)
    ax.set_xlabel("x/c")
    ax.set_ylabel("y/c")


def plot_root_tip_comparison(ax, root: AirfoilPoints, tip: AirfoilPoints):
    """Overlay root and tip airfoil sections (unit chord) so shape/aerodynamic
    twist differences between them are visible at a glance."""
    ax.clear()
    ax.plot(root.x, root.y, color="#1f6feb", linewidth=1.6, label=f"Root: {root.name}")
    ax.plot(tip.x, tip.y, color="#d1242f", linewidth=1.6, linestyle="--", label=f"Tip: {tip.name}")
    ax.axhline(0, color="#888", linewidth=0.5, linestyle=":")
    ax.set_aspect("equal")
    ax.set_xlim(-0.05, 1.05)
    y_extent = max(float(root.y.max()), float(tip.y.max()),
                    -float(root.y.min()), -float(tip.y.min()))
    margin = max(y_extent * 1.25, 0.05)
    ax.set_ylim(-margin, margin)
    ax.set_xlabel("x/c")
    ax.set_ylabel("y/c")
    ax.legend(fontsize=8, loc="upper right")
    ax.set_title("Root vs tip airfoil (aerodynamic twist)", fontsize=10)


def plot_planform(ax, geometry: WingGeometry, structure: StructureLayout | None = None):
    ax.clear()
    xs, ys = geometry.planform_outline()
    ax.plot(ys, xs, color="#1f6feb", linewidth=1.6)
    ax.fill(ys, xs, color="#1f6feb", alpha=0.08)

    if structure is not None:
        p = geometry.p
        rib_ys = structure.rib_positions()

        for y in rib_ys:
            frac = y / p.semi_span() if p.semi_span() > 0 else 0
            chord = p.root_chord + (p.tip_chord - p.root_chord) * frac
            sweep_offset = y * np.tan(np.radians(p.sweep_deg))
            ax.plot([y, y], [sweep_offset, sweep_offset + chord],
                    color="#888", linewidth=0.8)

        for i, spar in enumerate(structure.p.spars):
            color = SPAR_COLORS[i % len(SPAR_COLORS)]
            ys_line, xs_line = [], []
            for y in np.linspace(0, p.semi_span(), 40):
                frac = y / p.semi_span() if p.semi_span() > 0 else 0
                chord = p.root_chord + (p.tip_chord - p.root_chord) * frac
                sweep_offset = y * np.tan(np.radians(p.sweep_deg))
                chordwise = spar.fraction_at(y / p.semi_span() if p.semi_span() > 0 else 0)
                ys_line.append(y)
                xs_line.append(sweep_offset + chordwise * chord)
            ax.plot(ys_line, xs_line, color=color, linewidth=1.4)

            # spar footprint marked as a vertical tick (length = diameter) at each rib
            for y in rib_ys:
                frac = y / p.semi_span() if p.semi_span() > 0 else 0
                chord = p.root_chord + (p.tip_chord - p.root_chord) * frac
                sweep_offset = y * np.tan(np.radians(p.sweep_deg))
                chordwise = spar.fraction_at(frac)
                cx = sweep_offset + chordwise * chord
                r = spar.diameter / 2
                ax.plot([y, y], [cx - r, cx + r], color=color, linewidth=1.6)

    ax.set_aspect("equal")
    ax.invert_yaxis()
    ax.set_xlabel("span (mm)")
    ax.set_ylabel("chord (mm)")
    ax.set_title("Planform (grey = ribs, colored = spars)", fontsize=10)


def plot_spar_section(ax, geometry: WingGeometry, structure: StructureLayout,
                      y: float, title: str | None = None):
    """One spanwise section with each spar drawn at its real diameter and
    centered on the local mid-thickness line."""
    ax.clear()
    station = geometry.station_at(y)
    pts = station.points_3d

    ax.plot(pts[:, 0], pts[:, 2], color="#1f6feb", linewidth=1.5)
    ax.fill(pts[:, 0], pts[:, 2], color="#1f6feb", alpha=0.10)

    for i, spar in enumerate(structure.p.spars):
        color = SPAR_COLORS[i % len(SPAR_COLORS)]
        frac = structure.spar_fraction_at(spar, y)
        ring = geometry.spar_circle_3d(frac, y, spar.diameter)
        ax.plot(ring[:, 0], ring[:, 2], color=color, linewidth=1.3)
        ax.fill(ring[:, 0], ring[:, 2], color=color, alpha=0.2)
        center = geometry.spar_center_3d(frac, y)
        ax.plot(center[0], center[2], marker="+", color=color, markersize=6)

    ax.set_aspect("equal")
    ax.set_xlabel("chord (mm)")
    ax.set_ylabel("z (mm)")
    ax.set_title(title or f"Section at {y:.0f} mm", fontsize=10)
    ax.grid(True, alpha=0.2)


def plot_wing_3d(ax, geometry: WingGeometry, structure: StructureLayout, show_spars: bool = True):
    """Draw one cross-section sketch per rib (rib_count controls this, since
    each rib is one sketch profile in the actual SolidWorks loft/rib set)."""
    ax.clear()
    rib_ys = structure.rib_positions()
    stations = geometry.stations_at(rib_ys)

    for st in stations:
        pts = st.points_3d
        ax.plot(pts[:, 1], pts[:, 0], pts[:, 2], color="#1f6feb", linewidth=1.0)

    n = len(stations[0].points_3d)
    for i in range(0, n, max(1, n // 24)):
        xs = [st.points_3d[i, 1] for st in stations]
        ys = [st.points_3d[i, 0] for st in stations]
        zs = [st.points_3d[i, 2] for st in stations]
        ax.plot(xs, ys, zs, color="#888", linewidth=0.4)

    if show_spars:
        for i, spar in enumerate(structure.p.spars):
            color = SPAR_COLORS[i % len(SPAR_COLORS)]
            fracs = [structure.spar_fraction_at(spar, y) for y in rib_ys]
            rings = [geometry.spar_circle_3d(f, y, spar.diameter)
                     for f, y in zip(fracs, rib_ys)]
            for ring in rings:
                ax.plot(ring[:, 1], ring[:, 0], ring[:, 2], color=color, linewidth=1.0)

            centers = np.array([geometry.spar_center_3d(f, y)
                                 for f, y in zip(fracs, rib_ys)])
            ax.plot(centers[:, 1], centers[:, 0], centers[:, 2], color=color, linewidth=1.6)

    ax.set_xlabel("span")
    ax.set_ylabel("chord")
    ax.set_zlabel("z")
    ax.set_title("3D wing preview (one section per rib)", fontsize=10)
    try:
        thickness = _wing_thickness_mm(geometry)
        ax.set_box_aspect((geometry.p.semi_span(), geometry.p.root_chord,
                           thickness * Z_THICKNESS_SCALE))
    except AttributeError:
        pass  # older matplotlib without set_box_aspect
