"""
Preview plots shown in the app before anything is sent to SolidWorks.
Each function draws onto a supplied matplotlib Axes so the GUI can embed
these directly in a Tkinter canvas (see gui/app.py).
"""
from __future__ import annotations

import numpy as np
from mpl_toolkits.mplot3d import Axes3D  # noqa: F401 (registers 3d projection)

from core.naca import AirfoilPoints, midline_at, surface_split
from core.geometry import WingGeometry
from core.structure import StructureLayout

SPAR_COLORS = ["#d1242f", "#8250df", "#1a7f37", "#bf8700"]
STRINGER_COLOR = "#8a5a2b"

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


def _surface_point_and_tangent(section: AirfoilPoints, frac: float, side: str):
    """(point, tangent) on the upper or lower surface at a chord fraction.

    Points are in the section's own scaled millimetre coordinates, with
    the tangent normalized in the (x, z) plane.
    """
    (ux, uy), (lx, ly) = surface_split(section)
    xs, zs = (ux, uy) if side == "upper" else (lx, ly)
    chord = float(xs.max())
    if chord <= 0:
        raise ValueError("Section chord must be greater than zero.")
    frac = min(max(float(frac), 0.0), 1.0)
    x = frac * chord
    eps = 0.01 * chord
    x1 = max(0.0, x - eps)
    x2 = min(chord, x + eps)
    p1 = np.array([x1, float(np.interp(x1, xs, zs))])
    p2 = np.array([x2, float(np.interp(x2, xs, zs))])
    point = np.array([x, float(np.interp(x, xs, zs))])
    tangent = p2 - p1
    norm = float(np.linalg.norm(tangent))
    if norm == 0:
        tangent = np.array([1.0, 0.0])
    else:
        tangent = tangent / norm
    return point, tangent


def stringer_rectangle_3d(geometry: WingGeometry, y: float, frac: float, side: str,
                          width_mm: float, depth_mm: float):
    """Closed Nx3 rectangle for one stringer at one spanwise station.

    The rectangle lies on the chosen surface at chord fraction `frac`:
    `width_mm` runs along the surface tangent and `depth_mm` runs into
    the wing along the inward surface normal. Flat default orientation
    is width = long side (8 mm) and depth = thin side (3 mm). The nose
    orientation swaps them (width 3 mm, depth 8 mm).
    """
    width = float(width_mm)
    depth = float(depth_mm)
    if not (np.isfinite(width) and width > 0 and np.isfinite(depth) and depth > 0):
        raise ValueError("Stringer width and depth must be finite numbers above zero.")
    if side not in ("upper", "lower"):
        raise ValueError("Stringer side must be 'upper' or 'lower'.")

    station = geometry.station_at(y)
    point, tangent = _surface_point_and_tangent(station.airfoil, frac, side)
    # Inward normal in the (x, z) plane: upper surfaces point down into
    # the wing, lower surfaces point up into the wing.
    if side == "upper":
        inward = np.array([tangent[1], -tangent[0]])
    else:
        inward = np.array([-tangent[1], tangent[0]])

    corners_local = [
        point - (width / 2.0) * tangent,
        point + (width / 2.0) * tangent,
        point + (width / 2.0) * tangent + depth * inward,
        point - (width / 2.0) * tangent + depth * inward,
    ]
    points = []
    for x_local, z_local in corners_local:
        x3, z3 = geometry._transform_local(
            float(x_local), float(z_local), station.chord, station.twist_deg, y
        )
        points.append([float(x3), float(y), float(z3)])
    points.append(points[0])
    return np.array(points)


def nose_stringer_rectangle_3d(geometry: WingGeometry, y: float,
                               thickness_mm: float, length_mm: float):
    """Closed Nx3 rectangle for the nose stringer at one station.

    One piece dead center on the leading edge: `thickness_mm` across the
    nose (the 3 mm side on the skin) and `length_mm` into the wing along
    the chord from the leading edge point.
    """
    thickness = float(thickness_mm)
    length = float(length_mm)
    if not (np.isfinite(thickness) and thickness > 0 and np.isfinite(length) and length > 0):
        raise ValueError("Nose stringer thickness and length must be above zero.")
    station = geometry.station_at(y)
    section = station.airfoil
    (ux, _uy), (lx, _ly) = surface_split(section)
    x_le = float(min(ux.min(), lx.min()))
    z_mid = float(midline_at(section, x_le))
    half = thickness / 2.0
    corners_local = [
        (x_le, z_mid - half),
        (x_le + length, z_mid - half),
        (x_le + length, z_mid + half),
        (x_le, z_mid + half),
    ]
    points = []
    for x_local, z_local in corners_local:
        x3, z3 = geometry._transform_local(
            float(x_local), float(z_local), station.chord, station.twist_deg, y
        )
        points.append([float(x3), float(y), float(z3)])
    points.append(points[0])
    return np.array(points)


def _normalize_stringer_draw(spec):
    """Dict or tuple stringer spec to (frac, upper, lower, edge, nose)."""
    if isinstance(spec, dict):
        return (
            float(spec.get("frac", 0.0)),
            bool(spec.get("upper", True)),
            bool(spec.get("lower", False)),
            bool(spec.get("edge", False)),
            bool(spec.get("nose", False)),
        )
    frac, upper, lower, edge = spec[:4]
    return float(frac), bool(upper), bool(lower), bool(edge), False


def _stringer_dims_at(spec, y: float, geometry: WingGeometry):
    """(thickness, length) for a stringer spec at span position y.

    Specs with root/tip options interpolate linearly between root and
    tip values along the span (a tapered stringer: for example 8 mm at
    the root and 4 mm at the tip). Legacy tuple specs are constant.
    """
    if isinstance(spec, dict) and "thickness_root" in spec:
        semi = geometry.p.semi_span()
        span_frac = 0.0 if semi <= 0 else min(max(y / semi, 0.0), 1.0)
        thickness = spec["thickness_root"] + span_frac * (
            spec["thickness_tip"] - spec["thickness_root"]
        )
        length = spec["length_root"] + span_frac * (
            spec["length_tip"] - spec["length_root"]
        )
        return float(thickness), float(length)
    if isinstance(spec, dict):
        return float(spec["thickness"]), float(spec["length"])
    return float(spec[4]), float(spec[5])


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


def plot_planform(ax, geometry: WingGeometry, structure: StructureLayout | None = None,
                  stringers=None):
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

        if stringers:
            drawn_fracs = set()
            for spec in stringers:
                frac = _normalize_stringer_draw(spec)[0]
                if frac in drawn_fracs:
                    continue
                drawn_fracs.add(frac)
                ys_line, xs_line = [], []
                for y in np.linspace(0, p.semi_span(), 40):
                    span_frac = y / p.semi_span() if p.semi_span() > 0 else 0
                    chord = p.root_chord + (p.tip_chord - p.root_chord) * span_frac
                    sweep_offset = y * np.tan(np.radians(p.sweep_deg))
                    ys_line.append(y)
                    xs_line.append(sweep_offset + frac * chord)
                ax.plot(ys_line, xs_line, color=STRINGER_COLOR, linewidth=1.1,
                        linestyle="--", alpha=0.85)

    ax.set_aspect("equal")
    ax.invert_yaxis()
    ax.set_xlabel("span (mm)")
    ax.set_ylabel("chord (mm)")
    ax.set_title("Planform (grey = ribs, colored = spars, brown dashed = stringers)", fontsize=10)


def plot_spar_section(ax, geometry: WingGeometry, structure: StructureLayout,
                      y: float, title: str | None = None, stringers=None):
    """One spanwise section with each spar drawn at its real diameter and
    centered on the local mid-thickness line. Optional stringers (tuples of
    chord fraction, upper, lower, edge-to-skin, thickness mm, length mm)
    are drawn as rectangles on the chosen surfaces."""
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

    if stringers:
        for spec in stringers:
            frac, upper, lower, edge, nose = _normalize_stringer_draw(spec)
            thickness, length = _stringer_dims_at(spec, y, geometry)
            if nose:
                rect = nose_stringer_rectangle_3d(geometry, y, thickness, length)
                ax.plot(rect[:, 0], rect[:, 2], color=STRINGER_COLOR, linewidth=1.4)
                ax.fill(rect[:, 0], rect[:, 2], color=STRINGER_COLOR, alpha=0.35)
                continue
            width = thickness if edge else length
            depth = length if edge else thickness
            for side, enabled in (("upper", upper), ("lower", lower)):
                if not enabled:
                    continue
                rect = stringer_rectangle_3d(geometry, y, frac, side, width, depth)
                ax.plot(rect[:, 0], rect[:, 2], color=STRINGER_COLOR, linewidth=1.4)
                ax.fill(rect[:, 0], rect[:, 2], color=STRINGER_COLOR, alpha=0.35)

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
