"""
Design-check calculations: planform data, chord resolution, and spar
clearance. Kept separate from geometry/structure so the GUI's tolerance and
summary tabs have one place to pull numbers from.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math

from core.naca import thickness_at, midline_at, surface_split
from core.geometry import WingGeometry, WingParams
from core.structure import Spar


class ClearanceStatus(str, Enum):
    """Result of checking one clearance value against the tolerance rules."""

    OK = "ok"
    WARNING = "warning"
    ERROR = "error"


def resolve_chords(
    root_chord: float,
    tip_chord: float,
    use_taper: bool,
    taper_value: float,
) -> tuple[float, float]:
    """Return the effective (root, tip) chords.

    In taper mode the tip chord is ``root_chord * taper_value`` and the
    supplied tip chord is ignored. In direct mode the supplied tip chord is
    used unchanged.
    """
    root_chord = float(root_chord)
    tip_chord = float(tip_chord)

    if not math.isfinite(root_chord) or root_chord <= 0:
        raise ValueError("Root chord must be a finite number greater than zero.")

    if use_taper:
        taper_value = float(taper_value)
        if not math.isfinite(taper_value) or taper_value <= 0:
            raise ValueError("Taper ratio must be a finite number greater than zero.")
        tip_chord = root_chord * taper_value

    if not math.isfinite(tip_chord) or tip_chord <= 0:
        raise ValueError("Tip chord must be a finite number greater than zero.")

    return root_chord, tip_chord


def taper_ratio(params: WingParams) -> float:
    """Tip chord / root chord. 1.0 = untapered (rectangular), 0 = pointed tip."""
    if params.root_chord == 0:
        return float("nan")
    return params.tip_chord / params.root_chord


def full_span(params: WingParams) -> float:
    """Full tip-to-tip span.

    In symmetric mode ``params.span`` is the semi-span, so the full span is
    twice that value.
    """
    return params.span * 2.0 if params.symmetric else params.span


def wing_area(params: WingParams) -> float:
    """Planform area of the trapezoidal wing (mm^2)."""
    span = full_span(params)
    if not math.isfinite(span) or span <= 0:
        raise ValueError("Span must be a finite number greater than zero.")
    if params.root_chord <= 0 or params.tip_chord <= 0:
        raise ValueError("Root and tip chords must be greater than zero.")
    return 0.5 * (params.root_chord + params.tip_chord) * span


def aspect_ratio(params: WingParams) -> float:
    """Full span squared / planform area."""
    return full_span(params) ** 2 / wing_area(params)


def mean_chord(params: WingParams) -> float:
    """Planform area / full span (mm)."""
    return wing_area(params) / full_span(params)


@dataclass
class SparClearance:
    root_thickness_mm: float
    root_clearance_mm: float   # local airfoil thickness minus spar diameter at the root
    tip_thickness_mm: float
    tip_clearance_mm: float    # same, at the tip

    @property
    def fits(self) -> bool:
        """False if the spar is physically too big for the airfoil at either end."""
        return self.root_clearance_mm > 0 and self.tip_clearance_mm > 0

    def status(
        self,
        threshold_mm: float = 5.0,
        warn_enabled: bool = True,
    ) -> ClearanceStatus:
        """Worst status across the root and tip clearances."""
        return clearance_status(
            min(self.root_clearance_mm, self.tip_clearance_mm),
            threshold_mm,
            warn_enabled,
        )


def clearance_status(
    clearance_mm: float,
    threshold_mm: float = 5.0,
    warn_enabled: bool = True,
) -> ClearanceStatus:
    """Classify one per-side clearance value.

    - negative, zero, or NaN: ERROR (the spar intersects the skin)
    - positive but below the threshold while warnings are enabled: WARNING
    - otherwise: OK
    """
    clearance_mm = float(clearance_mm)
    threshold_mm = float(threshold_mm)

    if not math.isfinite(threshold_mm) or threshold_mm < 0:
        raise ValueError("Clearance threshold must be a finite number >= 0.")

    if math.isnan(clearance_mm) or clearance_mm <= 0:
        return ClearanceStatus.ERROR
    if warn_enabled and clearance_mm < threshold_mm:
        return ClearanceStatus.WARNING
    return ClearanceStatus.OK


@dataclass
class SparPairClearance:
    first_index: int
    second_index: int
    axis_distance_mm: float  # closest distance between the two spar axes
    gap_mm: float            # axis distance minus the two spar radii

    @property
    def intersects(self) -> bool:
        """True when the two spar cylinders overlap or just touch."""
        return self.gap_mm <= 0

    def status(
        self,
        threshold_mm: float = 5.0,
        warn_enabled: bool = True,
    ) -> ClearanceStatus:
        return clearance_status(self.gap_mm, threshold_mm, warn_enabled)


def _vector_subtract(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _vector_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _segment_segment_distance(p1, q1, p2, q2) -> float:
    """Closest distance between segments p1-q1 and p2-q2 (3D points)."""
    d1 = _vector_subtract(q1, p1)
    d2 = _vector_subtract(q2, p2)
    r = _vector_subtract(p1, p2)
    a = _vector_dot(d1, d1)
    e = _vector_dot(d2, d2)
    f = _vector_dot(d2, r)

    if a <= 0.0 and e <= 0.0:
        return math.sqrt(_vector_dot(r, r))
    if a <= 0.0:
        s = 0.0
        t = max(0.0, min(1.0, f / e)) if e > 0 else 0.0
    else:
        c = _vector_dot(d1, r)
        if e <= 0.0:
            t = 0.0
            s = max(0.0, min(1.0, -c / a))
        else:
            b = _vector_dot(d1, d2)
            denom = a * e - b * b
            s = max(0.0, min(1.0, (b * f - c * e) / denom)) if denom > 0 else 0.0
            t = (b * s + f) / e
            if t < 0.0:
                t = 0.0
                s = max(0.0, min(1.0, -c / a))
            elif t > 1.0:
                t = 1.0
                s = max(0.0, min(1.0, (b - c) / a))

    c1 = (p1[0] + d1[0] * s, p1[1] + d1[1] * s, p1[2] + d1[2] * s)
    c2 = (p2[0] + d2[0] * t, p2[1] + d2[1] * t, p2[2] + d2[2] * t)
    diff = _vector_subtract(c1, c2)
    return math.sqrt(_vector_dot(diff, diff))


def spar_pair_clearances(geometry: WingGeometry, spars) -> list[SparPairClearance]:
    """Gap between every pair of spars along the wing.

    Each spar is a straight cylinder between its root and tip centers, so
    the check is the closest distance between the two axes minus the sum
    of the radii. Negative means the spars intersect each other.
    """
    semi = geometry.p.semi_span()
    axes = []
    for spar in spars:
        root = tuple(float(v) for v in geometry.spar_center_3d(spar.root_frac, 0.0))
        tip = tuple(float(v) for v in geometry.spar_center_3d(spar.tip_frac, semi))
        axes.append((root, tip))

    pairs = []
    for i in range(len(spars)):
        for j in range(i + 1, len(spars)):
            distance = _segment_segment_distance(
                axes[i][0], axes[i][1], axes[j][0], axes[j][1]
            )
            radii = (float(spars[i].diameter) + float(spars[j].diameter)) / 2.0
            pairs.append(SparPairClearance(
                first_index=i,
                second_index=j,
                axis_distance_mm=distance,
                gap_mm=distance - radii,
            ))
    return pairs


def spar_clearance(geometry: WingGeometry, spar: Spar) -> SparClearance:
    """Material left around a spar at the root and tip: local airfoil
    thickness at the spar's chordwise position, minus the spar diameter,
    split evenly per side. E.g. diameter 5mm in an 8mm-thick section ->
    (8-5)/2 = 1.5mm clearance on each side (skin to spar surface).
    """
    root_thickness_mm = thickness_at(geometry.root_airfoil, spar.root_frac) * geometry.p.root_chord
    tip_thickness_mm = thickness_at(geometry.tip_airfoil, spar.tip_frac) * geometry.p.tip_chord
    return SparClearance(
        root_thickness_mm=root_thickness_mm,
        root_clearance_mm=(root_thickness_mm - spar.diameter) / 2.0,
        tip_thickness_mm=tip_thickness_mm,
        tip_clearance_mm=(tip_thickness_mm - spar.diameter) / 2.0,
    )


@dataclass
class StringerIssue:
    kind: str  # "poke_through", "spar_intersection", or "stringer_intersection"
    message: str
    spar_index: int | None = None


def _normalize_stringer(spec):
    """(frac, upper, lower, edge_to_skin, nose) from a dict or tuple spec."""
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


def _stringer_surface_frame(section_scaled, frac, side):
    (ux, uy), (lx, ly) = surface_split(section_scaled)
    xs, zs = (ux, uy) if side == "upper" else (lx, ly)
    chord = float(xs.max())
    x = min(max(float(frac), 0.0), 1.0) * chord
    eps = 0.01 * chord
    x1 = max(0.0, x - eps)
    x2 = min(chord, x + eps)
    p1 = (x1, float(_interp_z(xs, zs, x1)))
    p2 = (x2, float(_interp_z(xs, zs, x2)))
    point = (x, float(_interp_z(xs, zs, x)))
    tx, tz = p2[0] - p1[0], p2[1] - p1[1]
    norm = math.hypot(tx, tz)
    tangent = (tx / norm, tz / norm) if norm > 0 else (1.0, 0.0)
    return point, tangent


def _interp_z(xs, zs, x):
    # Local interp to avoid importing numpy behaviour differences here.
    if x <= xs[0]:
        return zs[0]
    if x >= xs[-1]:
        return zs[-1]
    for i in range(1, len(xs)):
        if xs[i] >= x:
            span = xs[i] - xs[i - 1]
            if span <= 0:
                return zs[i]
            t = (x - xs[i - 1]) / span
            return zs[i - 1] + t * (zs[i] - zs[i - 1])
    return zs[-1]


def _stringer_rectangle_local(section_scaled, frac, side, width_mm, depth_mm):
    point, tangent = _stringer_surface_frame(section_scaled, frac, side)
    if side == "upper":
        inward = (tangent[1], -tangent[0])
    else:
        inward = (-tangent[1], tangent[0])
    corners = []
    for along, into in ((-0.5, 0.0), (0.5, 0.0), (0.5, 1.0), (-0.5, 1.0)):
        corners.append((
            point[0] + along * width_mm * tangent[0] + into * depth_mm * inward[0],
            point[1] + along * width_mm * tangent[1] + into * depth_mm * inward[1],
        ))
    return corners


def _nose_rectangle_local(section_scaled, thickness_mm, length_mm):
    xs_min = 0.0
    # Leading edge x is the minimum section x (0 in scaled coordinates).
    (ux, uy), (lx, ly) = surface_split(section_scaled)
    xs_min = float(min(ux.min(), lx.min()))
    z_mid = float(midline_at(section_scaled, xs_min))
    half = float(thickness_mm) / 2.0
    return [
        (xs_min, z_mid - half),
        (xs_min + float(length_mm), z_mid - half),
        (xs_min + float(length_mm), z_mid + half),
        (xs_min, z_mid + half),
    ]


def _point_in_convex_polygon(point, polygon):
    signs = []
    for i in range(len(polygon)):
        x1, z1 = polygon[i]
        x2, z2 = polygon[(i + 1) % len(polygon)]
        cross = (x2 - x1) * (point[1] - z1) - (z2 - z1) * (point[0] - x1)
        signs.append(cross)
    return all(s >= -1e-9 for s in signs) or all(s <= 1e-9 for s in signs)


def _point_segment_distance(point, a, b):
    ax, az = a
    bx, bz = b
    px, pz = point
    dx, dz = bx - ax, bz - az
    length_sq = dx * dx + dz * dz
    if length_sq <= 0:
        return math.hypot(px - ax, pz - az)
    t = max(0.0, min(1.0, ((px - ax) * dx + (pz - az) * dz) / length_sq))
    return math.hypot(px - (ax + t * dx), pz - (az + t * dz))


def _point_polygon_distance(point, polygon):
    if _point_in_convex_polygon(point, polygon):
        return 0.0
    return min(
        _point_segment_distance(point, polygon[i], polygon[(i + 1) % len(polygon)])
        for i in range(len(polygon))
    )


def _segments_intersect(a, b, c, d):
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    def on_segment(p, q, r):
        return (
            min(p[0], r[0]) - 1e-9 <= q[0] <= max(p[0], r[0]) + 1e-9
            and min(p[1], r[1]) - 1e-9 <= q[1] <= max(p[1], r[1]) + 1e-9
        )

    o1, o2 = orient(a, b, c), orient(a, b, d)
    o3, o4 = orient(c, d, a), orient(c, d, b)
    if (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0):
        return True
    return (
        (abs(o1) < 1e-9 and on_segment(a, c, b))
        or (abs(o2) < 1e-9 and on_segment(a, d, b))
        or (abs(o3) < 1e-9 and on_segment(c, a, d))
        or (abs(o4) < 1e-9 and on_segment(c, b, d))
    )


def _polygons_intersect(first, second):
    for i in range(len(first)):
        a, b = first[i], first[(i + 1) % len(first)]
        for j in range(len(second)):
            c, d = second[j], second[(j + 1) % len(second)]
            if _segments_intersect(a, b, c, d):
                return True
    return _point_in_convex_polygon(first[0], second) or _point_in_convex_polygon(second[0], first)


@dataclass
class StringerToleranceRow:
    frac: float
    side: str  # "upper", "lower", or "nose"
    root_thickness_mm: float | None
    root_remaining_mm: float | None
    tip_thickness_mm: float | None
    tip_remaining_mm: float | None
    min_spar_gap_mm: float | None = None
    status: ClearanceStatus = ClearanceStatus.OK


def _stringer_dims(spec, section_name: str):
    """(thickness, length) for one stringer spec at the root or tip.

    Every stringer carries its own root and tip sizes (a real stringer
    tapers). Legacy specs with a single thickness/length use those at
    both ends. Tuple specs without dimensions use the defaults
    3 x 8 mm at the root and 3 x 4 mm at the tip.
    """
    if isinstance(spec, dict):
        if f"thickness_{section_name}" in spec:
            thickness = float(spec[f"thickness_{section_name}"])
            length = float(spec[f"length_{section_name}"])
        elif "thickness" in spec:
            thickness = float(spec["thickness"])
            length = float(spec["length"])
        else:
            thickness, length = (3.0, 8.0) if section_name == "root" else (3.0, 4.0)
    else:
        thickness, length = (3.0, 8.0) if section_name == "root" else (3.0, 4.0)
    if not (math.isfinite(thickness) and thickness > 0):
        raise ValueError(f"Stringer {section_name} thickness must be above zero.")
    if not (math.isfinite(length) and length > 0):
        raise ValueError(f"Stringer {section_name} length must be above zero.")
    return thickness, length


def stringer_tolerance_check(geometry: WingGeometry, stringers, spars,
                             side_tolerance_mm: float = 1.0,
                             lower_tolerance_mm: float = 1.0):
    """Per-stringer tolerance rows plus the error list, at root and tip.

    Checks: stringer depth against local airfoil thickness
    (poke-through), stringer rectangles against spar circles, and
    stringer rectangles against each other. Each stringer uses its own
    root/tip thickness and length. Flat orientation is width = length
    along the skin and depth = thickness into the wing; nose orientation
    swaps them. The special nose stringer is one rectangle dead center
    on the leading edge and has no thickness-remaining value.
    """
    # Tolerances expand the checked rectangle: side tolerance adds half
    # to each side of the width, lower tolerance adds the full amount to
    # the depth downward, and nothing upward (face stays tangent).
    side_tolerance_mm = float(side_tolerance_mm)
    lower_tolerance_mm = float(lower_tolerance_mm)
    if not (math.isfinite(side_tolerance_mm) and side_tolerance_mm >= 0):
        raise ValueError("Stringer side tolerance must be a finite number >= 0.")
    if not (math.isfinite(lower_tolerance_mm) and lower_tolerance_mm >= 0):
        raise ValueError("Stringer lower tolerance must be a finite number >= 0.")

    sections = [
        ("root", geometry.root_airfoil, geometry.p.root_chord),
        ("tip", geometry.tip_airfoil, geometry.p.tip_chord),
    ]
    issues: list[StringerIssue] = []
    rows: list[StringerToleranceRow] = []
    row_by_key = {}

    for spec_idx, spec in enumerate(stringers):
        frac, upper, lower, edge, nose = _normalize_stringer(spec)
        sides = ["nose"] if nose else (
            (["upper"] if upper else []) + (["lower"] if lower else [])
        )
        for side in sides:
            key = (spec_idx, side)
            if nose:
                row = StringerToleranceRow(
                    frac=0.0, side="nose",
                    root_thickness_mm=None, root_remaining_mm=None,
                    tip_thickness_mm=None, tip_remaining_mm=None,
                )
            else:
                values = {}
                for section_name, unit_section, chord in sections:
                    section_thickness, section_length = _stringer_dims(spec, section_name)
                    depth = (section_length if edge else section_thickness) + lower_tolerance_mm
                    local_thickness = thickness_at(unit_section, frac) * chord
                    remaining = local_thickness - depth
                    values[section_name] = (local_thickness, remaining)
                    if remaining <= 0:
                        issues.append(StringerIssue(
                            "poke_through",
                            f"Stringer at {frac * 100:.0f}% {side} pokes through the {section_name} skin "
                            f"(depth {depth:.1f} mm > thickness {local_thickness:.1f} mm)",
                        ))
                row = StringerToleranceRow(
                    frac=frac, side=side,
                    root_thickness_mm=values["root"][0],
                    root_remaining_mm=values["root"][1],
                    tip_thickness_mm=values["tip"][0],
                    tip_remaining_mm=values["tip"][1],
                    status=(
                        ClearanceStatus.ERROR
                        if values["root"][1] <= 0 or values["tip"][1] <= 0
                        else ClearanceStatus.OK
                    ),
                )
            row_by_key[key] = row
            rows.append(row)

    # Rectangle intersections per section.
    for section_name, unit_section, chord in sections:
        scaled = unit_section.scaled(chord)
        rectangles = []  # (label, corners, row key)
        for spec_idx, spec in enumerate(stringers):
            frac, upper, lower, edge, nose = _normalize_stringer(spec)
            section_thickness, section_length = _stringer_dims(spec, section_name)
            width = (section_thickness if edge else section_length) + side_tolerance_mm
            depth = (section_length if edge else section_thickness) + lower_tolerance_mm
            if nose:
                rectangles.append((
                    "nose stringer",
                    _nose_rectangle_local(
                        scaled,
                        section_thickness + side_tolerance_mm,
                        section_length + lower_tolerance_mm,
                    ),
                    (spec_idx, "nose"),
                ))
                continue
            for side, enabled in (("upper", upper), ("lower", lower)):
                if enabled:
                    rectangles.append((
                        f"stringer at {frac * 100:.0f}% {side}",
                        _stringer_rectangle_local(scaled, frac, side, width, depth),
                        (spec_idx, side),
                    ))

        for label, corners, key in rectangles:
            row = row_by_key[key]
            for i, spar in enumerate(spars):
                spar_frac = spar.root_frac if section_name == "root" else spar.tip_frac
                sx = spar_frac * chord
                sz = float(midline_at(scaled, sx))
                gap = _point_polygon_distance((sx, sz), corners) - float(spar.diameter) / 2.0
                if row.min_spar_gap_mm is None or gap < row.min_spar_gap_mm:
                    row.min_spar_gap_mm = gap
                if gap < 0:
                    issues.append(StringerIssue(
                        "spar_intersection",
                        f"{label.capitalize()} intersects Spar {i + 1} at the {section_name}",
                        spar_index=i,
                    ))
                    row.status = ClearanceStatus.ERROR

        for i in range(len(rectangles)):
            for j in range(i + 1, len(rectangles)):
                if _polygons_intersect(rectangles[i][1], rectangles[j][1]):
                    issues.append(StringerIssue(
                        "stringer_intersection",
                        f"{rectangles[i][0].capitalize()} intersects "
                        f"{rectangles[j][0]} at the {section_name}",
                    ))
                    row_by_key[rectangles[i][2]].status = ClearanceStatus.ERROR
                    row_by_key[rectangles[j][2]].status = ClearanceStatus.ERROR

    return rows, issues


def stringer_tolerance_issues(geometry: WingGeometry, stringers, spars,
                              side_tolerance_mm: float = 1.0,
                              lower_tolerance_mm: float = 1.0) -> list[StringerIssue]:
    """Error list only; see `stringer_tolerance_check` for table rows."""
    return stringer_tolerance_check(
        geometry, stringers, spars, side_tolerance_mm, lower_tolerance_mm
    )[1]
