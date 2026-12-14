"""
Design-check calculations: taper ratio and spar clearance. Kept separate
from geometry/structure so the GUI's "Calculations" tab has one place to
pull numbers from.
"""
from __future__ import annotations

from dataclasses import dataclass

from core.naca import thickness_at
from core.geometry import WingGeometry, WingParams
from core.structure import Spar


def taper_ratio(params: WingParams) -> float:
    """Tip chord / root chord. 1.0 = untapered (rectangular), 0 = pointed tip."""
    if params.root_chord == 0:
        return float("nan")
    return params.tip_chord / params.root_chord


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
