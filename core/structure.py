"""
Internal wing structure: circular spars and ribs.

A spar's chordwise position can vary linearly from root to tip (e.g. front
spar at 25% chord at the root sweeping back to 30% at the tip) or stay
uniform (root fraction == tip fraction). All spars are circular tube spars,
each with its own diameter.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import numpy as np


@dataclass
class Spar:
    root_frac: float = 0.25   # chordwise position at root, 0=LE, 1=TE
    tip_frac: float = 0.25    # chordwise position at tip; equal to root_frac = uniform spar
    diameter: float = 6.0     # mm, circular cross-section

    def is_uniform(self) -> bool:
        return self.root_frac == self.tip_frac

    def fraction_at(self, span_fraction: float) -> float:
        """Chordwise fraction at a given normalized span position (0=root, 1=tip)."""
        span_fraction = min(max(span_fraction, 0.0), 1.0)
        return self.root_frac + (self.tip_frac - self.root_frac) * span_fraction


@dataclass
class StructureParams:
    spars: list[Spar] = field(default_factory=lambda: [
        Spar(0.25, 0.25, 6.0),
        Spar(0.60, 0.60, 6.0),
    ])
    rib_count: int = 8              # number of ribs including root and tip;
                                     # also drives how many cross-sections the
                                     # 3D preview draws (each rib = one sketch)
    rib_thickness: float = 3.0      # mm


class StructureLayout:
    def __init__(self, params: StructureParams, semi_span: float):
        self.p = params
        self.semi_span = semi_span

    def rib_positions(self) -> np.ndarray:
        """Spanwise (y) positions of ribs, evenly spaced including root & tip."""
        n = max(2, self.p.rib_count)
        return np.linspace(0.0, self.semi_span, n)

    def rib_spacing(self) -> float:
        """Distance between adjacent ribs."""
        n = max(2, self.p.rib_count)
        return self.semi_span / (n - 1)

    def spar_fraction_at(self, spar: Spar, y: float) -> float:
        """Chordwise fraction (0..1) of a spar at absolute spanwise position y."""
        span_fraction = y / self.semi_span if self.semi_span > 0 else 0.0
        f = spar.fraction_at(span_fraction)
        if not (0.0 <= f <= 1.0):
            raise ValueError(
                f"Spar position {f:.3f} falls outside the chord (0..1) at y={y:.1f}"
            )
        return f
