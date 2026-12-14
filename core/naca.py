"""
NACA 4-digit and 5-digit airfoil coordinate generation.

Pure math, no plotting or CAD dependencies here, so this module can be
reused/tested in isolation.
"""
from __future__ import annotations

from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True)
class AirfoilPoints:
    """Ordered closed-loop airfoil coordinates, trailing edge -> upper surface
    -> leading edge -> lower surface -> trailing edge. Unit chord (0..1)."""
    x: np.ndarray
    y: np.ndarray
    name: str

    def scaled(self, chord: float) -> "AirfoilPoints":
        return AirfoilPoints(self.x * chord, self.y * chord, self.name)

    def as_xy(self) -> np.ndarray:
        """Nx2 array of (x, y) points, z=0 implied, ready for a SolidWorks sketch."""
        return np.column_stack([self.x, self.y])


def _cosine_spacing(n: int) -> np.ndarray:
    """Cosine-spaced stations 0..1, clustered near LE and TE for a smooth curve."""
    beta = np.linspace(0.0, np.pi, n)
    return (1.0 - np.cos(beta)) / 2.0


def _thickness_dist(x: np.ndarray, t: float, closed_te: bool = True) -> np.ndarray:
    a4 = -0.1036 if closed_te else -0.1015
    return 5 * t * (
        0.2969 * np.sqrt(x)
        - 0.1260 * x
        - 0.3516 * x ** 2
        + 0.2843 * x ** 3
        + a4 * x ** 4
    )


def naca4(code: str, n_points: int = 160, closed_te: bool = True) -> AirfoilPoints:
    """Generate a 4-digit NACA airfoil, e.g. '2412'.

    code: 4 digit string MPTT
      M  = max camber (% chord)
      P  = position of max camber (tenths of chord)
      TT = max thickness (% chord)
    """
    code = code.strip()
    if len(code) != 4 or not code.isdigit():
        raise ValueError(f"NACA 4-digit code must be 4 digits, got '{code}'")

    m = int(code[0]) / 100.0
    p = int(code[1]) / 10.0
    t = int(code[2:4]) / 100.0

    x = _cosine_spacing(n_points)
    yt = _thickness_dist(x, t, closed_te)

    yc = np.zeros_like(x)
    dyc_dx = np.zeros_like(x)

    if m > 0 and p > 0:
        fwd = x < p
        yc[fwd] = (m / p ** 2) * (2 * p * x[fwd] - x[fwd] ** 2)
        dyc_dx[fwd] = (2 * m / p ** 2) * (p - x[fwd])

        aft = ~fwd
        yc[aft] = (m / (1 - p) ** 2) * ((1 - 2 * p) + 2 * p * x[aft] - x[aft] ** 2)
        dyc_dx[aft] = (2 * m / (1 - p) ** 2) * (p - x[aft])

    theta = np.arctan(dyc_dx)

    xu = x - yt * np.sin(theta)
    yu = yc + yt * np.cos(theta)
    xl = x + yt * np.sin(theta)
    yl = yc - yt * np.cos(theta)

    # Assemble closed loop: TE -> upper (LE-ward) -> LE -> lower (TE-ward) -> TE
    x_out = np.concatenate([xu[::-1], xl[1:]])
    y_out = np.concatenate([yu[::-1], yl[1:]])

    return AirfoilPoints(x_out, y_out, name=f"NACA{code}")


_NACA5_P_TO_M = {  # standard 5-digit camber-line constants, position code -> (m, k1)
    1: (0.0580, 361.4),
    2: (0.1260, 51.64),
    3: (0.2025, 15.957),
    4: (0.2900, 6.643),
    5: (0.3910, 3.230),
}


def naca5(code: str, n_points: int = 160, closed_te: bool = True) -> AirfoilPoints:
    """Generate a standard (non-reflexed) 5-digit NACA airfoil, e.g. '23012'.

    code: 5 digit string LPQXX
      L  = design lift coefficient indicator (Cl = 0.15 * L)
      P  = position of max camber indicator (1..5, camber peak at 0.05*P chord)
      Q  = 0 for standard camber line (reflexed not supported here)
      XX = max thickness (% chord)
    """
    code = code.strip()
    if len(code) != 5 or not code.isdigit():
        raise ValueError(f"NACA 5-digit code must be 5 digits, got '{code}'")

    l = int(code[0])
    p = int(code[1])
    q = int(code[2])
    t = int(code[3:5]) / 100.0

    if q != 0:
        raise ValueError("Only standard (non-reflexed) 5-digit camber lines "
                          "are supported (3rd digit must be 0)")
    if p not in _NACA5_P_TO_M:
        raise ValueError("2nd digit of a 5-digit NACA code must be 1-5")

    m, k1 = _NACA5_P_TO_M[p]
    cl_design = 0.15 * l

    x = _cosine_spacing(n_points)
    yt = _thickness_dist(x, t, closed_te)

    yc = np.zeros_like(x)
    dyc_dx = np.zeros_like(x)

    fwd = x < m
    yc[fwd] = (k1 / 6.0) * (x[fwd] ** 3 - 3 * m * x[fwd] ** 2 + m ** 2 * (3 - m) * x[fwd])
    dyc_dx[fwd] = (k1 / 6.0) * (3 * x[fwd] ** 2 - 6 * m * x[fwd] + m ** 2 * (3 - m))

    aft = ~fwd
    yc[aft] = (k1 * m ** 3 / 6.0) * (1 - x[aft])
    dyc_dx[aft] = -(k1 * m ** 3 / 6.0)

    yc *= cl_design / 0.3
    dyc_dx *= cl_design / 0.3

    theta = np.arctan(dyc_dx)
    xu = x - yt * np.sin(theta)
    yu = yc + yt * np.cos(theta)
    xl = x + yt * np.sin(theta)
    yl = yc - yt * np.cos(theta)

    x_out = np.concatenate([xu[::-1], xl[1:]])
    y_out = np.concatenate([yu[::-1], yl[1:]])

    return AirfoilPoints(x_out, y_out, name=f"NACA{code}")


def generate(code: str, n_points: int = 160, closed_te: bool = True) -> AirfoilPoints:
    """Dispatch to naca4 or naca5 based on code length."""
    code = code.strip()
    if len(code) == 4:
        return naca4(code, n_points, closed_te)
    if len(code) == 5:
        return naca5(code, n_points, closed_te)
    raise ValueError("NACA code must be 4 or 5 digits")


def blend_airfoils(root: AirfoilPoints, tip: AirfoilPoints, frac: float) -> AirfoilPoints:
    """Linearly interpolate between a root and tip airfoil's unit-chord
    coordinates, point-for-point, to get the section shape at a spanwise
    location (frac=0 -> root shape, frac=1 -> tip shape). This is how a
    wing with different root/tip airfoils gets its "aerodynamic twist" --
    the sections themselves change shape along the span, not just angle.

    Requires root and tip to have been generated with the same n_points
    (guaranteed as long as the caller uses one n_points for both).
    """
    if len(root.x) != len(tip.x):
        raise ValueError(
            "Root and tip airfoils must have the same point count to blend "
            "(regenerate both with the same n_points)."
        )
    frac = min(max(frac, 0.0), 1.0)
    x = root.x + (tip.x - root.x) * frac
    y = root.y + (tip.y - root.y) * frac
    name = root.name if frac == 0 else (tip.name if frac == 1 else f"{root.name}->{tip.name} @{frac:.2f}")
    return AirfoilPoints(x, y, name)


def surface_split(airfoil: AirfoilPoints):
    """Split a closed-loop AirfoilPoints (as built by naca4/naca5/blend_airfoils)
    back into ascending-x upper and lower surfaces: (upper_x, upper_y), (lower_x, lower_y).
    Relies on the fixed construction order: TE -> upper (LE-ward) -> LE -> lower (TE-ward) -> TE.
    """
    n = (len(airfoil.x) + 1) // 2  # inverse of the 2n-1 point count used when assembling the loop
    upper_x = airfoil.x[:n][::-1]
    upper_y = airfoil.y[:n][::-1]
    lower_x = airfoil.x[n - 1:]
    lower_y = airfoil.y[n - 1:]
    return (upper_x, upper_y), (lower_x, lower_y)


def thickness_at(airfoil: AirfoilPoints, x_frac: float) -> float:
    """Local thickness (unit-chord) at a given chordwise fraction, found by
    interpolating the upper and lower surfaces separately and taking the
    difference. Works for any AirfoilPoints, including blended sections."""
    (ux, uy), (lx, ly) = surface_split(airfoil)
    yu = np.interp(x_frac, ux, uy)
    yl = np.interp(x_frac, lx, ly)
    return yu - yl


def midline_at(airfoil: AirfoilPoints, x) -> float:
    """Local mid-thickness ordinate at chordwise position x.

    x is in the airfoil's own coordinates: a fraction (0..1) for unit-chord
    points, or millimetres for a scaled section. This is halfway between the
    upper and lower surfaces, so it follows the camber line rather than the
    straight chord line. For a symmetric section it is zero.
    """
    (ux, uy), (lx, ly) = surface_split(airfoil)
    yu = np.interp(x, ux, uy)
    yl = np.interp(x, lx, ly)
    return (yu + yl) / 2.0
