"""
Design-check calculations: planform data, chord resolution, and spar
clearance. Kept separate from geometry/structure so the GUI's tolerance and
summary tabs have one place to pull numbers from.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math

from core.naca import thickness_at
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
