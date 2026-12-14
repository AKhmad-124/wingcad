"""
Wing planform geometry: given root and tip airfoils, chord, span, sweep,
twist and dihedral, compute the 3D coordinates of any spanwise station's
airfoil section (blending root->tip shape for aerodynamic twist) as well
as any other point fixed to the local chord line (e.g. a spar center).
"""
from __future__ import annotations

from dataclasses import dataclass
import numpy as np

from core.naca import AirfoilPoints, generate, blend_airfoils


@dataclass
class WingParams:
    naca_root: str = "2412"
    naca_tip: str = "2412"         # different from naca_root => aerodynamic twist (shape blend)
    root_chord: float = 300.0      # mm
    tip_chord: float = 150.0       # mm
    span: float = 1200.0           # mm, full span (semi-span if symmetric=True)
    sweep_deg: float = 5.0         # leading-edge sweep
    dihedral_deg: float = 2.0
    twist_deg: float = -2.0        # geometric washout at tip, negative = nose down
    n_points: int = 160
    symmetric: bool = False        # if True, span value is semi-span, mirrored about root

    def semi_span(self) -> float:
        return self.span if self.symmetric else self.span / 2.0


@dataclass
class Station:
    """A single spanwise airfoil section, positioned in 3D wing coordinates."""
    y: float                 # spanwise position (mm) from root
    chord: float
    twist_deg: float
    airfoil: AirfoilPoints    # unit-chord blended section (pre transform)
    points_3d: np.ndarray     # Nx3, transformed into wing-fixed coords (x=chord, y=span, z=up)


class WingGeometry:
    def __init__(self, params: WingParams):
        self.p = params
        self.root_airfoil = generate(params.naca_root, params.n_points)
        self.tip_airfoil = generate(params.naca_tip, params.n_points)

    # ---------- local chord-line transform, shared by airfoil points and spar centers ----------

    def _transform_local(self, x_local, z_local, chord: float, twist_deg: float, y: float):
        """Rotate a point (given in the section's own unit-chord-scaled local
        frame, LE at x=0) about the quarter-chord by twist_deg, then apply
        this station's sweep/dihedral offset. Works for scalars or numpy
        arrays of x_local/z_local."""
        pivot = 0.25 * chord
        xt = x_local - pivot
        zt = z_local
        th = np.radians(twist_deg)
        xr = xt * np.cos(th) - zt * np.sin(th) + pivot
        zr = xt * np.sin(th) + zt * np.cos(th)

        sweep_offset = y * np.tan(np.radians(self.p.sweep_deg))
        dihedral_offset = y * np.tan(np.radians(self.p.dihedral_deg))
        return xr + sweep_offset, zr + dihedral_offset

    # ---------- station queries ----------

    def station_at(self, y: float) -> Station:
        """Compute the blended, transformed airfoil section at absolute
        spanwise position y (0 = root)."""
        p = self.p
        semi = p.semi_span()
        frac = y / semi if semi > 0 else 0.0
        chord = p.root_chord + (p.tip_chord - p.root_chord) * frac
        twist = p.twist_deg * frac

        section = blend_airfoils(self.root_airfoil, self.tip_airfoil, frac).scaled(chord)
        xy = section.as_xy()

        x3, z3 = self._transform_local(xy[:, 0], xy[:, 1], chord, twist, y)
        y3 = np.full_like(x3, y)
        points_3d = np.column_stack([x3, y3, z3])

        return Station(y=y, chord=chord, twist_deg=twist, airfoil=section, points_3d=points_3d)

    def stations_at(self, y_values) -> list[Station]:
        return [self.station_at(y) for y in y_values]

    def point_on_chordline_3d(self, chord_fraction: float, y: float) -> np.ndarray:
        """3D location of a point sitting on the (untwisted-plane) chord line
        at the given chordwise fraction and spanwise position -- used to
        place circular spar centers without needing the full airfoil camber."""
        p = self.p
        semi = p.semi_span()
        frac = y / semi if semi > 0 else 0.0
        chord = p.root_chord + (p.tip_chord - p.root_chord) * frac
        twist = p.twist_deg * frac
        x3, z3 = self._transform_local(chord_fraction * chord, 0.0, chord, twist, y)
        return np.array([x3, y, z3])

    def spar_circle_3d(self, chord_fraction: float, y: float, diameter: float,
                        n: int = 24) -> np.ndarray:
        """Nx3 ring of points approximating a spar's circular cross-section,
        centered on the chord line at (chord_fraction, y), rotated with the
        local twist/sweep/dihedral like everything else at that station."""
        p = self.p
        semi = p.semi_span()
        frac = y / semi if semi > 0 else 0.0
        chord = p.root_chord + (p.tip_chord - p.root_chord) * frac
        twist = p.twist_deg * frac
        r = diameter / 2.0
        t = np.linspace(0, 2 * np.pi, n)
        x_local = chord_fraction * chord + r * np.cos(t)
        z_local = r * np.sin(t)
        x3, z3 = self._transform_local(x_local, z_local, chord, twist, y)
        y3 = np.full_like(x3, y)
        return np.column_stack([x3, y3, z3])

    def planform_outline(self) -> tuple[np.ndarray, np.ndarray]:
        """Top-down (x=chordwise, y=spanwise) outline of the wing planform,
        useful for a quick 2D preview plot."""
        p = self.p
        le_root, te_root = 0.0, p.root_chord
        sweep_tip = p.semi_span() * np.tan(np.radians(p.sweep_deg))
        le_tip = sweep_tip
        te_tip = sweep_tip + p.tip_chord

        xs = [le_root, le_tip, te_tip, te_root, le_root]
        ys = [0, p.semi_span(), p.semi_span(), 0, 0]
        return np.array(xs), np.array(ys)
