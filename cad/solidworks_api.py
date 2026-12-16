"""
SolidWorks automation via its COM API (win32com).

This module only works on Windows with SolidWorks installed and licensed.
On any other platform, or if SolidWorks is not registered, `is_available()`
returns False and the app should disable the "Send to SolidWorks" action
rather than crash.

Construction approach (see README for the full rationale):
- Nothing is merged. Skin, ribs, and spars stay separate solid bodies.
- The skin is one loft between a root 3D sketch and a tip 3D sketch. Each
  sketch is a closed spline through the section points at that station, so
  sweep, dihedral, and twist come from the 3D station coordinates. The skin
  gets a semi-transparent appearance while the design is being developed.
- Each rib is its own base extrude: an airfoil sketch on a datum plane at
  the rib station, extruded by rib_thickness. Ribs are never cut from the
  skin loft, so stringers and control surfaces can be added per rib later.
  Spar holes are obround slots in the rib sketch (see `_slot_points_mm`):
  a laser cuts with vertical walls, so the slot must contain the tilted
  spar footprint at every depth through the rib, not just at one face.
- Stringer pockets are cut into the finished rib bodies with loft cuts
  (expanded square-bar lofts, see the build order note in
  `build_wing_part`): the rib outline itself stays the clean original
  airfoil plus spar slots. Notching the outline spline instead ruined
  the airfoil shape and rounded the notches, so it was reverted.
- Stringers are straight square bars (square spars): line-rectangle
  profiles perpendicular to the bar axis, lofted root to tip.
- Each spar is ONE continuous straight cylinder: a loft between two
  circular profiles in planes perpendicular to the spar axis at the root
  and tip centers (`WingGeometry.spar_center_3d` at the ends). A real
  spar is a straight tube, so the rib slots are computed from this same
  straight axis (see `_spar_axis_point`), not from the curved
  mid-thickness path. An earlier station-by-station spar loft followed
  the curved path but was effectively segmented, which does not match
  a real straight spar.
- Materials: spars are Alumina, ribs are Pine (SolidWorks material
  library), skin is transparent-tinted (appearance only, no material yet).

All SolidWorks API lengths are in meters. The core geometry works in
millimeters, so every point is divided by 1000 on the way in.

Method signatures were verified against the SolidWorks 2025 type library
(sldworks.tlb) with pywin32 makepy:
- SketchManager.CreateSpline2(PointData, SimulateNaturalEnds). PointData
  must be sent as a VT_ARRAY|VT_R8 variant; a plain Python list fails
  silently and returns None through pywin32.
- Spar circles are splines through points on the true circle, because
  SketchManager.CreateCircle returns None inside a 3D sketch on SW 2025.
- Objects are wrapped with the early-bound generated module when available.
  Plain late-bound dispatch loses some ModelDoc2 members (for example
  FirstFeature) against the SolidWorks COM server.
- FeatureManager.InsertProtrusionBlend2(Closed, KeepTangency,
  ForceNonRational, TessToleranceFactor, StartMatchingType,
  EndMatchingType, StartTangentLength, EndTangentLength, StartTangentDir,
  EndTangentDir, IsThinBody, Thickness1, Thickness2, ThinType, Merge,
  UseFeatScope, UseAutoSelect, GuideCurveInfluence)  (18 arguments).
  Verified on SolidWorks 2025: both loft profiles must be selected with
  mark 1. The older recorded marks 0 then 1 fail silently (no feature).
"""
from __future__ import annotations

from pathlib import Path
import math
import time

import numpy as np

from core.geometry import WingGeometry
from core.naca import midline_at, surface_split
from core.structure import StructureLayout

try:
    import pythoncom
    import win32com.client as win32
    from win32com.client import gencache as _gencache
    _PYWIN32_AVAILABLE = True
except ImportError:
    pythoncom = None
    win32 = None
    _gencache = None
    _PYWIN32_AVAILABLE = False

try:
    import winreg
except ImportError:  # non-Windows platform
    winreg = None

SW_DEFAULT_TEMPLATE_PART = 8  # swUserPreferenceStringValue_e.swDefaultTemplatePart
SW_DOC_PART = 1               # swDocumentTypes_e.swDocPART
PROFILE_MAX_POINTS = 28       # spline points kept per airfoil profile sketch
SLOT_ARC_POINTS = 8           # spline points per semicircle end of a spar slot
RIB_BASE_PLANE = "Right Plane"  # XZ plane (y = 0) in the default template
SKIN_TRANSPARENCY = 0.6       # 0 = opaque, 1 = fully transparent
STRINGER_SKIN_OFFSET_MM = 0.0  # outer face tangent to the skin surface (no sinking)
RIB_MATERIAL = "Pine"
SPAR_MATERIAL = "Alumina"
_MATERIAL_DB_CANDIDATES = [
    r"C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\lang\english\sldmaterials\solidworks materials.sldmat",
]
_MM_PER_M = 1000.0
_SW_TYPELIB_GUID = "{83A33D31-27C5-11CE-BFD4-00400513BB57}"
_SW_GEN = None  # False = unavailable, None = not tried yet


def _prog_id_registered() -> bool:
    """True if the SldWorks.Application COM prog id exists in the registry.

    This checks registration only. It does not launch SolidWorks.
    """
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"SldWorks.Application\CLSID"):
            return True
    except OSError:
        return False


def is_available() -> bool:
    """True on Windows with pywin32 installed and SolidWorks registered.

    This does not guarantee a license is free or that SolidWorks is already
    running. Call connect (SolidWorksSession) and catch the error for that.
    """
    return _PYWIN32_AVAILABLE and _prog_id_registered()


class SolidWorksError(RuntimeError):
    pass


def _registered_sw_major() -> int:
    """Major version from the newest registered SldWorks.Application.NN prog id."""
    if winreg is None:
        return 33
    for major in (33, 34, 32, 35, 31, 30, 29):
        try:
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, f"SldWorks.Application.{major}"):
                return major
        except OSError:
            continue
    return 33


def _sw_gen_module():
    """Early-bound generated module for the installed SolidWorks, or None."""
    global _SW_GEN
    if _SW_GEN is not None:
        return _SW_GEN or None
    _SW_GEN = False
    if _gencache is None:
        return None
    try:
        _SW_GEN = _gencache.EnsureModule(
            _SW_TYPELIB_GUID, 0, _registered_sw_major(), 0
        )
    except Exception:
        return None
    return _SW_GEN


def _wrap(obj, class_name: str):
    """Wrap a raw COM object in its early-bound generated class, if possible."""
    if obj is None or not hasattr(obj, "_oleobj_"):
        return obj
    gen = _sw_gen_module()
    if gen is None:
        return obj
    cls = getattr(gen, class_name, None)
    if cls is None:
        return obj
    try:
        return cls(obj._oleobj_)
    except Exception:
        return obj


def _spline_variant(point_data_m):
    """PointData argument for CreateSpline2: a real safearray of doubles."""
    if win32 is None or pythoncom is None:
        return point_data_m
    return win32.VARIANT(pythoncom.VT_ARRAY | pythoncom.VT_R8, list(point_data_m))


# ---------- pure helpers (unit testable without SolidWorks) ----------

def _closed_loop_array(points_mm, max_points: int | None) -> np.ndarray:
    """Nx3 loop points with any duplicate closing point removed, optionally
    downsampled evenly, then with the first point repeated at the end."""
    arr = np.asarray(points_mm, dtype=float)
    if arr.ndim != 2 or arr.shape[1] != 3 or len(arr) < 4:
        raise ValueError("Expected an Nx3 array with at least 4 points.")

    if np.allclose(arr[0], arr[-1]):
        arr = arr[:-1]

    # Drop near-duplicate consecutive points: SolidWorks spline creation
    # can fail on segments shorter than about 0.05 mm (notch detour points
    # landing almost on sampled surface points).
    kept = [arr[0]]
    for point in arr[1:]:
        if np.linalg.norm(point - kept[-1]) >= 0.05:
            kept.append(point)
    if len(kept) >= 4:
        arr = np.array(kept)

    if max_points and len(arr) > max_points:
        idx = np.unique(np.linspace(0, len(arr) - 1, max_points).round().astype(int))
        arr = arr[idx]

    return np.vstack([arr, arr[:1]])


def _spline_point_data_m(points_mm, max_points: int = PROFILE_MAX_POINTS) -> list[float]:
    """Flatten Nx3 points in mm into the meters array CreateSpline2 expects
    for a 3D sketch. The profile is treated as a closed loop."""
    closed = _closed_loop_array(points_mm, max_points)
    return (closed / _MM_PER_M).ravel().tolist()


def _sketch_spline_data_m(points_mm, max_points: int | None = PROFILE_MAX_POINTS) -> list[float]:
    """Spline data for a 2D sketch on a datum plane parallel to XZ.

    Datum planes here are offset from the Right Plane, whose local axes map
    to global coordinates as u = -x and v = z (verified live on SW 2025),
    with the plane sitting at the station span offset. So a global point
    (x, y, z) is drawn at sketch coordinates (-x, z, 0), in meters.
    """
    closed = _closed_loop_array(points_mm, max_points)
    local = np.column_stack([-closed[:, 0], closed[:, 2], np.zeros(len(closed))])
    return (local / _MM_PER_M).ravel().tolist()


def _open_sketch_data_m(points_mm) -> list[float]:
    """Like `_sketch_spline_data_m` but for an open spline segment (no
    closing repeat), with near-duplicate consecutive points dropped."""
    arr = np.asarray(points_mm, dtype=float)
    if arr.ndim != 2 or arr.shape[1] != 3 or len(arr) < 2:
        raise ValueError("Expected an Nx3 array with at least 2 points.")
    kept = [arr[0]]
    for point in arr[1:]:
        if np.linalg.norm(point - kept[-1]) >= 0.05:
            kept.append(point)
    if len(kept) < 2:
        kept = [arr[0], arr[-1]]
    local = np.column_stack([-np.array(kept)[:, 0], np.array(kept)[:, 2],
                             np.zeros(len(kept))])
    return (local / _MM_PER_M).ravel().tolist()


def _line_segment_args_m(point_a_mm, point_b_mm):
    """CreateLine arguments (meters, datum-local) between two 3D points."""
    a = np.asarray(point_a_mm, dtype=float)
    b = np.asarray(point_b_mm, dtype=float)
    return (
        -a[0] / _MM_PER_M, a[2] / _MM_PER_M, 0.0,
        -b[0] / _MM_PER_M, b[2] / _MM_PER_M, 0.0,
    )


def _slot_points_mm(center_front_mm, center_back_mm, radius_mm: float,
                    arc_points: int = SLOT_ARC_POINTS):
    """Perimeter points of the obround spar slot through one rib, in mm.

    A tilted circular spar drifts between the rib front and back faces, and
    a laser cuts with vertical walls, so the hole must be a slot: width
    equal to the spar diameter, centered on the segment joining the spar
    center at the front face to the spar center at the back face, with
    semicircular ends. The returned points lie in the front face plane
    (constant y) and walk the capsule perimeter in order.
    """
    front = np.asarray(center_front_mm, dtype=float)
    back = np.asarray(center_back_mm, dtype=float)
    if front.shape != (3,) or back.shape != (3,):
        raise ValueError("Slot centers must be 3-vectors.")
    radius = float(radius_mm)
    if radius <= 0:
        raise ValueError("Slot radius must be greater than zero.")
    if arc_points < 3:
        raise ValueError("A slot arc needs at least 3 points.")

    p0 = front[[0, 2]]
    p1 = back[[0, 2]]
    drift = p1 - p0
    length = float(np.hypot(drift[0], drift[1]))

    if length < 1e-9:
        t = np.linspace(0.0, 2.0 * np.pi, 2 * arc_points, endpoint=False)
        xz = p0 + radius * np.column_stack([np.cos(t), np.sin(t)])
    else:
        # u points along the slot, n is its in-plane perpendicular.
        u = drift / length
        n = np.array([-u[1], u[0]])
        points_xz = []
        # Cap at the back center: from +n side, through +u, to -n side.
        for i in range(arc_points + 1):
            t = np.pi / 2 - i * np.pi / arc_points
            points_xz.append(p1 + radius * (np.cos(t) * u + np.sin(t) * n))
        # Cap at the front center: from -n side, through -u, to +n side.
        for i in range(1, arc_points + 1):
            t = -np.pi / 2 - i * np.pi / arc_points
            points_xz.append(p0 + radius * (np.cos(t) * u + np.sin(t) * n))
        xz = np.array(points_xz)

    return np.column_stack([xz[:, 0], np.full(len(xz), front[1]), xz[:, 1]])


def _spar_slot_radius(spar_diameter_mm: float, hole_clearance_mm: float = 1.0) -> float:
    """Slot radius for one spar hole: spar radius plus half the clearance.

    `hole_clearance_mm` is added to the spar DIAMETER (default 1 mm), so
    the slot runs with 0.5 mm of radial clearance around the spar. That
    margin absorbs spline approximation, laser kerf, and the small drift
    between the spar loft and the true center path inside one rib. A
    zero-clearance slot touches the spar everywhere by construction and
    shows up as interference slivers in SolidWorks.
    """
    diameter = float(spar_diameter_mm)
    clearance = float(hole_clearance_mm)
    if not math.isfinite(diameter) or diameter <= 0:
        raise ValueError("Spar diameter must be a finite number greater than zero.")
    if not math.isfinite(clearance) or clearance < 0:
        raise ValueError("Spar hole clearance must be a finite number >= 0.")
    return (diameter + clearance) / 2.0


def _circle_points_mm(center_mm, radius_mm: float, n_points: int = 24):
    """Points on a spar circle in the plane y = center span position.

    CreateCircle does not produce a usable profile inside a 3D sketch on
    SolidWorks 2025 (it returns None), so spar profiles are drawn as closed
    splines through points on the true circle instead.
    """
    center = np.asarray(center_mm, dtype=float)
    if center.shape != (3,):
        raise ValueError("Spar center must be a 3-vector.")
    radius = float(radius_mm)
    if radius <= 0:
        raise ValueError("Spar radius must be greater than zero.")
    if n_points < 8:
        raise ValueError("A spar circle needs at least 8 points.")
    t = np.linspace(0.0, 2.0 * np.pi, n_points, endpoint=False)
    points = np.column_stack([
        center[0] + radius * np.cos(t),
        np.full(n_points, center[1]),
        center[2] + radius * np.sin(t),
    ])
    return points


def _spar_axis_point(root_center_mm, tip_center_mm, y_mm: float):
    """Point on the straight spar axis at span position y (mm).

    The spar is one straight cylinder between its root and tip centers, so
    every rib slot is centered on this axis. Interpolating by the y
    coordinate keeps the point exactly on the root-to-tip line.
    """
    root = np.asarray(root_center_mm, dtype=float)
    tip = np.asarray(tip_center_mm, dtype=float)
    if root.shape != (3,) or tip.shape != (3,):
        raise ValueError("Spar axis centers must be 3-vectors.")
    span = tip[1] - root[1]
    if span == 0:
        raise ValueError("Spar axis is perpendicular to the span direction.")
    s = (float(y_mm) - root[1]) / span
    return root + s * (tip - root)


def _cylinder_circle_points_mm(center_mm, axis_dir_mm, radius_mm: float, n_points: int = 24):
    """Points on a circle of `radius_mm` around `center_mm`, in the plane
    perpendicular to `axis_dir_mm`. Lofting two of these (same axis, same
    basis orientation) gives a true circular cylinder, not an oblique one.
    """
    center = np.asarray(center_mm, dtype=float)
    axis = np.asarray(axis_dir_mm, dtype=float)
    if center.shape != (3,) or axis.shape != (3,):
        raise ValueError("Cylinder center and axis must be 3-vectors.")
    radius = float(radius_mm)
    if radius <= 0:
        raise ValueError("Cylinder radius must be greater than zero.")
    axis_norm = float(np.linalg.norm(axis))
    if axis_norm == 0:
        raise ValueError("Cylinder axis must be non-zero.")
    if n_points < 8:
        raise ValueError("A cylinder profile needs at least 8 points.")
    a = axis / axis_norm
    helper = np.array([1.0, 0.0, 0.0]) if abs(a[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    e1 = np.cross(a, helper)
    e1 = e1 / np.linalg.norm(e1)
    e2 = np.cross(a, e1)
    t = np.linspace(0.0, 2.0 * np.pi, n_points, endpoint=False)
    return center + radius * (np.cos(t)[:, None] * e1 + np.sin(t)[:, None] * e2)


def _newest_feature_name(before: dict, after: dict):
    """Name of the feature added between two _feature_map snapshots."""
    new = [name for name in after if name not in before]
    if not new:
        return None
    sketches = [n for n in new if "Sketch" in after[n] or "Sketch" in n]
    return (sketches or new)[-1]


# ---------- COM helpers ----------

def _feature_map(model) -> dict:
    """Ordered {feature name: type name} map of the feature tree."""
    result = {}
    feat = _wrap(model.FirstFeature(), "IFeature")
    while feat is not None:
        name = getattr(feat, "Name", None)
        if name:
            try:
                type_name = feat.GetTypeName2()
            except Exception:
                type_name = ""
            result[str(name)] = str(type_name or "")
        feat = _wrap(feat.GetNextFeature(), "IFeature")
    return result


def _await_new_sketch(model, before: dict):
    """Name of the sketch just created, tolerating tree update lag.

    A freshly exited 3D sketch occasionally appears in the feature tree one
    operation late. Force a rebuild and re-check a few times before giving
    up, so detection does not depend on that timing.
    """
    name = _newest_feature_name(before, _feature_map(model))
    attempts = 0
    while name is None and attempts < 5:
        attempts += 1
        try:
            model.ForceRebuild3(False)
        except Exception:
            pass
        time.sleep(0.2)
        name = _newest_feature_name(before, _feature_map(model))
    return name


class _NameTracker:
    """Predicts SolidWorks feature names for a fresh part without snapshots.

    Profiling showed feature-tree scans (`_feature_map`) dominated build
    time (about 170 s of one 224 s build). In a fresh document SolidWorks
    names sketches and datum planes sequentially (Sketch1..., 3DSketch1...,
    Plane1...), so the build can track counts itself and verify each
    predicted name with one cheap selection call. The snapshot path stays
    as fallback when no tracker is supplied (unit tests, ad hoc calls).
    """

    def __init__(self):
        self.sketch_2d = 0
        self.sketch_3d = 0
        self.datum_plane = 0

    def next_2d_sketch(self) -> str:
        self.sketch_2d += 1
        return f"Sketch{self.sketch_2d}"

    def next_3d_sketch(self) -> str:
        self.sketch_3d += 1
        return f"3DSketch{self.sketch_3d}"

    def next_datum_plane(self) -> str:
        self.datum_plane += 1
        return f"Plane{self.datum_plane}"


def _verify_name_selectable(model, name: str, select_type: str = "SKETCH") -> bool:
    extension = _wrap(model.Extension, "IModelDocExtension")
    try:
        ok = extension.SelectByID2(name, select_type, 0, 0, 0, False, 0, None, 0)
    except Exception:
        return False
    model.ClearSelection2(True)
    return bool(ok)


def _latest_feature_of_type(model, type_name: str):
    features = _feature_map(model)
    for name, actual in reversed(list(features.items())):
        if actual == type_name:
            return name
    return None


def _make_spline_sketch(model, points_mm, max_points: int = PROFILE_MAX_POINTS,
                        tracker: _NameTracker | None = None) -> str:
    """Create a closed 3D spline sketch through points_mm. Returns its name."""
    predicted = tracker.next_3d_sketch() if tracker is not None else None
    before = None if tracker is not None else _feature_map(model)
    sketch_mgr = _wrap(model.SketchManager, "ISketchManager")
    # SolidWorks reopens the selected sketch on Insert3DSketch, so clear the
    # selection first or the new profile lands in the previous sketch.
    # UpdateEditRebuild stays False: rebuilding on every sketch exit was a
    # major cost, features rebuild the sketches they consume anyway.
    model.ClearSelection2(True)
    sketch_mgr.Insert3DSketch(False)
    try:
        segment = sketch_mgr.CreateSpline2(
            _spline_variant(_spline_point_data_m(points_mm, max_points)), False
        )
    finally:
        sketch_mgr.Insert3DSketch(False)
    if segment is None:
        raise SolidWorksError("CreateSpline2 returned None while building a profile sketch.")
    if tracker is not None:
        return predicted
    name = _await_new_sketch(model, before)
    if name is None:
        raise SolidWorksError("New profile sketch did not appear in the feature tree.")
    return name


def _make_circle_sketch(model, center_mm, radius_mm: float) -> str:
    """Create a 3D sketch holding one spar circle. Returns the sketch name."""
    return _make_spline_sketch(model, _circle_points_mm(center_mm, radius_mm))


def _stringer_dims_at(spec, y: float, semi_span: float):
    """(thickness, length) for a stringer spec at span position y.

    Specs with root/tip sizes interpolate linearly along the span (a
    tapered stringer). Constant specs use their single size everywhere.
    """
    if isinstance(spec, dict) and "thickness_root" in spec:
        span_frac = 0.0 if semi_span <= 0 else min(max(y / semi_span, 0.0), 1.0)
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


def _rectangle_perimeter_points(corners):
    """Corners plus edge midpoints: a spline through these stays rectangular."""
    points = []
    for i in range(len(corners)):
        a = np.asarray(corners[i], dtype=float)
        b = np.asarray(corners[(i + 1) % len(corners)], dtype=float)
        points.append(a)
        points.append((a + b) / 2.0)
    return np.array(points)


def _transform_section_points(geometry, station, y, corners_local):
    points = []
    for x_local, z_local in corners_local:
        x3, z3 = geometry._transform_local(
            float(x_local), float(z_local), station.chord, station.twist_deg, y
        )
        points.append([float(x3), float(y), float(z3)])
    return _rectangle_perimeter_points(points)


def _stringer_profile_points(geometry, y, frac, side, width_mm, depth_mm):
    """3D rectangle profile for one stringer side at one station.

    The outer face sits STRINGER_SKIN_OFFSET_MM below the skin surface so
    loft interpolation between stations can never poke through the skin.
    """
    station = geometry.station_at(y)
    section = station.airfoil
    (ux, uy), (lx, ly) = surface_split(section)
    xs, zs = (ux, uy) if side == "upper" else (lx, ly)
    chord = float(xs.max())
    x = min(max(float(frac), 0.0), 1.0) * chord
    eps = 0.01 * chord
    x1, x2 = max(0.0, x - eps), min(chord, x + eps)
    p1 = np.array([x1, float(np.interp(x1, xs, zs))])
    p2 = np.array([x2, float(np.interp(x2, xs, zs))])
    point = np.array([x, float(np.interp(x, xs, zs))])
    tangent = p2 - p1
    norm = float(np.linalg.norm(tangent))
    tangent = tangent / norm if norm > 0 else np.array([1.0, 0.0])
    inward = np.array([tangent[1], -tangent[0]]) if side == "upper" else np.array([-tangent[1], tangent[0]])
    base = point + inward * STRINGER_SKIN_OFFSET_MM
    width = float(width_mm)
    depth = float(depth_mm)
    corners = [
        base - (width / 2.0) * tangent,
        base + (width / 2.0) * tangent,
        base + (width / 2.0) * tangent + depth * inward,
        base - (width / 2.0) * tangent + depth * inward,
    ]
    return _transform_section_points(geometry, station, y, corners)


def _nose_profile_points(geometry, y, thickness_mm, length_mm):
    """3D rectangle profile for the nose stringer at one station."""
    station = geometry.station_at(y)
    section = station.airfoil
    (ux, _uy), (lx, _ly) = surface_split(section)
    x_le = float(min(ux.min(), lx.min())) + STRINGER_SKIN_OFFSET_MM
    z_mid = float(midline_at(section, x_le))
    half = float(thickness_mm) / 2.0
    length = float(length_mm)
    corners = [
        (x_le, z_mid - half),
        (x_le + length, z_mid - half),
        (x_le + length, z_mid + half),
        (x_le, z_mid + half),
    ]
    return _transform_section_points(geometry, station, y, corners)


def _make_line_profile_sketch(model, corners_3d, tracker: _NameTracker | None = None) -> str:
    """Create a 3D sketch holding a closed 4-line rectangle profile.

    Rectangle profiles must stay sharp rectangles. Drawing them as a
    spline through the corners rounds and bulges the sides, which is
    what made the first stringer build look curvy and weird.
    """
    corners = [tuple(float(v) for v in corner) for corner in corners_3d]
    if len(corners) != 4:
        raise ValueError("A rectangle profile needs exactly 4 corners.")
    predicted = tracker.next_3d_sketch() if tracker is not None else None
    before = None if tracker is not None else _feature_map(model)
    sketch_mgr = _wrap(model.SketchManager, "ISketchManager")
    model.ClearSelection2(True)
    sketch_mgr.Insert3DSketch(False)
    try:
        for i in range(4):
            a = corners[i]
            b = corners[(i + 1) % 4]
            segment = sketch_mgr.CreateLine(
                a[0] / _MM_PER_M, a[1] / _MM_PER_M, a[2] / _MM_PER_M,
                b[0] / _MM_PER_M, b[1] / _MM_PER_M, b[2] / _MM_PER_M,
            )
            if segment is None:
                raise SolidWorksError("CreateLine returned None for a rectangle profile.")
    finally:
        sketch_mgr.Insert3DSketch(False)
    if tracker is not None:
        return predicted
    name = _await_new_sketch(model, before)
    if name is None:
        raise SolidWorksError("New rectangle profile sketch did not appear in the feature tree.")
    return name


def _surface_frame_at(geometry, y, frac, side):
    """(station, surface point, tangent, inward normal) in local section coords."""
    station = geometry.station_at(y)
    section = station.airfoil
    (ux, uy), (lx, ly) = surface_split(section)
    xs, zs = (ux, uy) if side == "upper" else (lx, ly)
    chord = float(xs.max())
    x = min(max(float(frac), 0.0), 1.0) * chord
    eps = 0.01 * chord
    x1, x2 = max(0.0, x - eps), min(chord, x + eps)
    p1 = np.array([x1, float(np.interp(x1, xs, zs))])
    p2 = np.array([x2, float(np.interp(x2, xs, zs))])
    point = np.array([x, float(np.interp(x, xs, zs))])
    tangent = p2 - p1
    norm = float(np.linalg.norm(tangent))
    tangent = tangent / norm if norm > 0 else np.array([1.0, 0.0])
    inward = np.array([tangent[1], -tangent[0]]) if side == "upper" else np.array([-tangent[1], tangent[0]])
    return station, point, tangent, inward


def _direction_3d_from_local(geometry, station, y, local_dx, local_dz):
    """3D direction of a local section vector at station y (no translation)."""
    x0, z0 = geometry._transform_local(0.0, 0.0, station.chord, station.twist_deg, y)
    x1, z1 = geometry._transform_local(
        float(local_dx), float(local_dz), station.chord, station.twist_deg, y
    )
    direction = np.array([float(x1 - x0), 0.0, float(z1 - z0)], dtype=float)
    norm = float(np.linalg.norm(direction))
    return direction / norm if norm > 0 else direction


def _bar_corners(center, axis_unit, width_hint_3d, width_mm, depth_mm):
    """Rectangle corners around center, sides perpendicular to the axis."""
    width_dir = np.asarray(width_hint_3d, dtype=float)
    width_dir = width_dir - axis_unit * float(np.dot(width_dir, axis_unit))
    norm = float(np.linalg.norm(width_dir))
    if norm == 0:
        raise ValueError("Width direction is parallel to the bar axis.")
    width_dir = width_dir / norm
    depth_dir = np.cross(axis_unit, width_dir)
    corners = []
    for width_sign, depth_sign in ((1, 1), (1, -1), (-1, -1), (-1, 1)):
        corners.append(
            np.asarray(center, dtype=float)
            + width_sign * (float(width_mm) / 2.0) * width_dir
            + depth_sign * (float(depth_mm) / 2.0) * depth_dir
        )
    return np.array(corners)


def _stringer_bars(geometry, stringers, width_expand_mm: float = 0.0,
                   depth_expand_mm: float = 0.0,
                   skin_offset_mm: float = STRINGER_SKIN_OFFSET_MM,
                   extend_mm: float = 0.0):
    """Straight square-bar data for every stringer side.

    A stringer is treated exactly like a square-section spar: one
    straight axis from its root center to its tip center, with
    rectangular profiles perpendicular to that axis at both ends.
    Centers sit STRINGER_SKIN_OFFSET_MM below the skin surface so the
    straight bar can never poke through between the ends.
    """
    semi = geometry.p.semi_span()
    bars = []
    for spec in stringers or []:
        if isinstance(spec, dict):
            frac = float(spec.get("frac", 0.0))
            upper = bool(spec.get("upper", True))
            lower = bool(spec.get("lower", False))
            edge = bool(spec.get("edge", False))
            nose = bool(spec.get("nose", False))
        else:
            frac, upper, lower, edge = spec[:4]
            nose = False

        root_thickness, root_length = _stringer_dims_at(spec, 0.0, semi)
        tip_thickness, tip_length = _stringer_dims_at(spec, semi, semi)
        sides = ["nose"] if nose else (
            (["upper"] if upper else []) + (["lower"] if lower else [])
        )
        for side in sides:
            if nose:
                width_root = root_thickness + width_expand_mm
                depth_root = root_length + depth_expand_mm
                width_tip = tip_thickness + width_expand_mm
                depth_tip = tip_length + depth_expand_mm
                centers = []
                hints = []
                for y in (0.0, semi):
                    station = geometry.station_at(y)
                    section = station.airfoil
                    (ux, _uy), (lx, _ly) = surface_split(section)
                    x_le = float(min(ux.min(), lx.min()))
                    depth_here = depth_root if y == 0.0 else depth_tip
                    center_x = x_le + skin_offset_mm + depth_here / 2.0
                    z_mid = float(midline_at(section, center_x))
                    local_center = (center_x, z_mid)
                    x3, z3 = geometry._transform_local(
                        local_center[0], local_center[1], station.chord, station.twist_deg, y
                    )
                    centers.append(np.array([float(x3), float(y), float(z3)]))
                    hints.append(_direction_3d_from_local(geometry, station, y, 0.0, 1.0))
            else:
                width_root = (root_thickness if edge else root_length) + width_expand_mm
                depth_root = (root_length if edge else root_thickness) + depth_expand_mm
                width_tip = (tip_thickness if edge else tip_length) + width_expand_mm
                depth_tip = (tip_length if edge else tip_thickness) + depth_expand_mm
                centers = []
                hints = []
                for y, depth in ((0.0, depth_root), (semi, depth_tip)):
                    station, point, tangent, inward = _surface_frame_at(geometry, y, frac, side)
                    local_center = point + inward * (depth / 2.0 + skin_offset_mm)
                    x3, z3 = geometry._transform_local(
                        float(local_center[0]), float(local_center[1]),
                        station.chord, station.twist_deg, y,
                    )
                    centers.append(np.array([float(x3), float(y), float(z3)]))
                    hints.append(_direction_3d_from_local(
                        geometry, station, y, float(tangent[0]), float(tangent[1])
                    ))

            axis = centers[1] - centers[0]
            axis_norm = float(np.linalg.norm(axis))
            if axis_norm == 0:
                raise ValueError("Stringer axis has zero length.")
            axis_unit = axis / axis_norm
            if extend_mm:
                # Cut tools extend past both ends so end-profile plane
                # differences can never leave slivers at the end ribs.
                centers[0] = centers[0] - axis_unit * float(extend_mm)
                centers[1] = centers[1] + axis_unit * float(extend_mm)
            bars.append({
                "side": side,
                "frac": frac,
                "nose": nose,
                "root_center": centers[0],
                "tip_center": centers[1],
                "root_corners": _bar_corners(centers[0], axis_unit, hints[0], width_root, depth_root),
                "tip_corners": _bar_corners(centers[1], axis_unit, hints[0], width_tip, depth_tip),
            })
    return bars


def _bar_section_polygon(bar, y):
    """Bar cross-section corners (3D) where the bar pierces plane y=const."""
    points = []
    for root_corner, tip_corner in zip(bar["root_corners"], bar["tip_corners"]):
        span = float(tip_corner[1] - root_corner[1])
        s = 0.0 if span == 0 else (float(y) - float(root_corner[1])) / span
        points.append(root_corner + s * (tip_corner - root_corner))
    return points


def _local_from_3d(geometry, y, point_3d):
    """Inverse of the station transform: 3D point to local section (x, z)."""
    p = geometry.p
    semi = p.semi_span()
    station = geometry.station_at(y)
    chord = station.chord
    pivot = 0.25 * chord
    sweep_offset = y * math.tan(math.radians(p.sweep_deg))
    dihedral_offset = y * math.tan(math.radians(p.dihedral_deg))
    th = math.radians(station.twist_deg)
    xr = float(point_3d[0]) - sweep_offset - pivot
    zr = float(point_3d[2]) - dihedral_offset
    xt = xr * math.cos(th) + zr * math.sin(th)
    zt = -xr * math.sin(th) + zr * math.cos(th)
    return (xt + pivot, zt)


def _rib_outline_segments(geometry, y0, y1, bars, clearance_mm):
    """Rib outline as ordered sketch segments with rectangular notches.

    Returns [("spline", points), ("lines", points), ...] in 3D walk
    order: upper surface trailing edge to leading edge, nose notch,
    lower surface back to the trailing edge. Spline segments follow the
    airfoil surface; notch detours are straight line segments between
    exact rectangle corners, so the notches stay rectangular in the
    rib sketch and in any DXF exported from the rib face. Passing every
    outline point through one spline instead rounded the notch corners.
    """
    station = geometry.station_at(y0)
    section = station.airfoil
    chord = station.chord
    (ux, uy), (lx, ly) = surface_split(section)

    def surface_point(side, frac):
        xs, zs = (ux, uy) if side == "upper" else (lx, ly)
        x = min(max(float(frac), 0.0), 1.0) * chord
        return np.array([x, float(np.interp(x, xs, zs))])

    def frame(side, frac):
        _st, point, tangent, inward = _surface_frame_at(geometry, y0, frac, side)
        return point, tangent, inward

    # Notch rectangles in each side's surface frame: t along the surface
    # tangent from the stringer center point, n into the wing.
    notches = {"upper": [], "lower": []}
    nose_notch = None
    for bar in bars:
        local_points = []
        for face_y in (y0, y1):
            for corner in _bar_section_polygon(bar, face_y):
                local_points.append(_local_from_3d(geometry, y0, corner))
        if bar["nose"]:
            xs_local = [p[0] for p in local_points]
            zs_local = [p[1] for p in local_points]
            nose_notch = (
                min(xs_local) - float(clearance_mm) / 2.0,
                max(xs_local) + float(clearance_mm) / 2.0,
                (min(zs_local) + max(zs_local)) / 2.0,
                (max(zs_local) - min(zs_local) + float(clearance_mm)) / 2.0,
            )
            continue
        side = bar["side"]
        psurf, tangent, inward = frame(side, bar["frac"])
        ts = [float(np.dot(np.array(p) - psurf, tangent)) for p in local_points]
        ns = [float(np.dot(np.array(p) - psurf, inward)) for p in local_points]
        notches[side].append((
            psurf, tangent, inward,
            min(ts) - float(clearance_mm) / 2.0,
            max(ts) + float(clearance_mm) / 2.0,
            max(ns) + float(clearance_mm) / 2.0,
        ))

    def detour(notch, descending):
        """Rectangle corners in walk order, with small epsilon points near
        the deep corners so the outline spline turns sharply there."""
        psurf, tangent, inward, tmin, tmax, nmax = notch
        def pt(t, n):
            return psurf + t * tangent + n * inward
        eps = 0.4
        if descending:
            return [
                pt(tmax, 0.0), pt(tmax, eps), pt(tmax, nmax),
                pt(tmin, nmax), pt(tmin, eps), pt(tmin, 0.0),
            ]
        return [
            pt(tmin, 0.0), pt(tmin, eps), pt(tmin, nmax),
            pt(tmax, nmax), pt(tmax, eps), pt(tmax, 0.0),
        ]

    sampled = np.linspace(0.0, 1.0, 33)

    def walk_segments(points, side_notches, descending):
        """Ordered spline/line segments along one surface in walk direction.

        Sampled points inside a notch range are skipped (keeping them
        made the outline self-cross). The spline run ends at the detour
        entry point, the detour is straight lines, and the next spline
        run starts at the detour exit point.
        """
        segments = []
        run = []
        inserted = set()
        for point in points:
            for idx, notch in enumerate(side_notches):
                if idx in inserted:
                    continue
                psurf, tangent, _inward, tmin, tmax, _nmax = notch
                t_here = float(np.dot(point - psurf, tangent))
                crossed = t_here < tmax if descending else t_here > tmin
                if crossed:
                    corners = detour(notch, descending=descending)
                    entry = corners[0]
                    if run and not np.allclose(run[-1], entry):
                        run.append(entry)
                    if run:
                        segments.append(("spline", list(run)))
                        run = [corners[-1]]
                    segments.append(("lines", corners))
                    inserted.add(idx)
            inside = False
            for notch in side_notches:
                psurf, tangent, _inward, tmin, tmax, _nmax = notch
                t_here = float(np.dot(point - psurf, tangent))
                if tmin < t_here < tmax:
                    inside = True
                    break
            if not inside:
                run.append(point)
        if run:
            segments.append(("spline", run))
        for idx, notch in enumerate(side_notches):
            if idx not in inserted:
                segments.append(("lines", detour(notch, descending=descending)))
        return segments

    segments_local = []

    # Nose notch depth: surface points with x below this are removed so
    # the spline cannot bridge across the notch mouth at the leading
    # edge (that bridging left rib material in the nose stringer's path).
    nose_x_end = nose_notch[1] if nose_notch is not None else None

    def nose_filtered(points):
        if nose_x_end is None:
            return points
        return [p for p in points if p[0] >= nose_x_end - 1e-9]

    # Upper surface, trailing edge back to leading edge.
    # Descending walk meets larger surface x first.
    upper_notches = sorted(notches["upper"], key=lambda nt: nt[0][0], reverse=True)
    upper_points = nose_filtered([surface_point("upper", f) for f in sampled[::-1]])
    upper_segments = walk_segments(upper_points, upper_notches, True)
    segments_local.extend(upper_segments)

    # Lower surface, leading edge to trailing edge.
    lower_notches = sorted(notches["lower"], key=lambda nt: nt[0][0])
    lower_points = nose_filtered([surface_point("lower", f) for f in sampled])
    lower_segments = walk_segments(lower_points, lower_notches, False)

    # Nose notch across the leading edge, joining the filtered walks.
    if nose_notch is not None and upper_segments and lower_segments:
        _x_min, x_end, z_mid, half_width = nose_notch
        segments_local.append(("lines", [
            upper_segments[-1][1][-1],
            np.array([x_end, z_mid + half_width]),
            np.array([x_end, z_mid - half_width]),
            lower_segments[0][1][0],
        ]))
    segments_local.extend(lower_segments)

    segments = []
    for kind, local_points in segments_local:
        points = []
        for x_local, z_local in local_points:
            x3, z3 = geometry._transform_local(
                float(x_local), float(z_local), chord, station.twist_deg, y0
            )
            points.append([float(x3), float(y0), float(z3)])
        segments.append((kind, np.array(points)))
    return segments


def _rib_outline_points(geometry, y0, y1, bars, clearance_mm):
    """Flattened rib outline points (see `_rib_outline_segments`)."""
    points = []
    for _kind, segment_points in _rib_outline_segments(geometry, y0, y1, bars, clearance_mm):
        for point in segment_points:
            if not points or not np.allclose(points[-1], point):
                points.append(point)
    return np.array(points)


def _datum_plane_at(model, offset_mm: float, tracker: _NameTracker | None = None) -> str:
    """Name of a datum plane parallel to the Right Plane at this span offset.

    Offset 0 reuses the Right Plane itself. Positive offsets move along
    positive global Y (verified live on SW 2025).
    """
    if abs(float(offset_mm)) < 1e-9:
        return RIB_BASE_PLANE
    predicted = tracker.next_datum_plane() if tracker is not None else None
    before = None if tracker is not None else _feature_map(model)
    extension = _wrap(model.Extension, "IModelDocExtension")
    feature_mgr = _wrap(model.FeatureManager, "IFeatureManager")
    model.ClearSelection2(True)
    ok = extension.SelectByID2(RIB_BASE_PLANE, "PLANE", 0, 0, 0, False, 0, None, 0)
    if not ok:
        raise SolidWorksError(f"Could not select base plane {RIB_BASE_PLANE!r}.")
    feat = feature_mgr.InsertRefPlane(8, float(offset_mm) / _MM_PER_M, 0, 0.0, 0, 0.0)
    model.ClearSelection2(True)
    if feat is None:
        raise SolidWorksError(f"InsertRefPlane failed for offset {offset_mm} mm.")
    if tracker is not None:
        return predicted
    try:
        model.ForceRebuild3(False)
    except Exception:
        pass
    name = _await_new_sketch(model, before)
    if name is None:
        raise SolidWorksError(f"Datum plane at offset {offset_mm} mm never appeared.")
    return name


def _make_rib_sketch(model, plane_name: str, section_points_mm,
                     slot_point_sets=(), max_points: int = PROFILE_MAX_POINTS,
                     tracker: _NameTracker | None = None, outline_segments=None) -> str:
    """2D rib sketch on a datum plane: airfoil outline plus spar slot loops.

    Without outline segments the outline is one closed spline. With
    segments (see `_rib_outline_segments`) surface runs are open splines
    and stringer notches are straight line segments, so the notches stay
    rectangular. Each slot is one closed spline inside the outline, so
    the extrude that follows gets the spar holes for free, exactly as a
    laser profile would cut them.
    """
    predicted = tracker.next_2d_sketch() if tracker is not None else None
    before = None if tracker is not None else _feature_map(model)
    sketch_mgr = _wrap(model.SketchManager, "ISketchManager")
    extension = _wrap(model.Extension, "IModelDocExtension")
    ok = extension.SelectByID2(plane_name, "PLANE", 0, 0, 0, False, 0, None, 0)
    if not ok:
        raise SolidWorksError(f"Could not select rib datum plane {plane_name!r}.")
    sketch_mgr.InsertSketch(False)
    try:
        if outline_segments:
            segment = True
            for kind, points in outline_segments:
                if kind == "spline":
                    if len(points) < 2:
                        continue
                    segment = sketch_mgr.CreateSpline2(
                        _spline_variant(_open_sketch_data_m(points)), False
                    )
                else:
                    for i in range(len(points) - 1):
                        segment = sketch_mgr.CreateLine(
                            *_line_segment_args_m(points[i], points[i + 1])
                        )
                        if segment is None:
                            break
                if segment is None:
                    raise SolidWorksError("Sketch entity creation returned None for the rib outline.")
        else:
            segment = sketch_mgr.CreateSpline2(
                _spline_variant(_sketch_spline_data_m(section_points_mm, max_points)), False
            )
            if segment is None:
                raise SolidWorksError("CreateSpline2 returned None for the rib outline.")
        for slot_points in slot_point_sets:
            segment = sketch_mgr.CreateSpline2(
                _spline_variant(_sketch_spline_data_m(slot_points, None)), False
            )
            if segment is None:
                raise SolidWorksError("CreateSpline2 returned None for a spar slot.")
    finally:
        sketch_mgr.InsertSketch(False)
    if tracker is not None:
        return predicted
    name = _await_new_sketch(model, before)
    if name is None:
        raise SolidWorksError("New rib sketch did not appear in the feature tree.")
    return name


def _extrude_sketch(model, sketch_name: str, depth_mm: float, start_offset_mm: float = 0.0):
    """Base-extrude a sketch along its plane normal. Returns the feature.

    A nonzero start offset uses swStartOffset (=3): the extrusion starts
    that far from the sketch plane, which lets every rib sketch live on
    the Right Plane instead of needing its own datum plane per rib.
    """
    depth = float(depth_mm)
    if depth <= 0:
        raise ValueError("Extrude depth must be greater than zero.")
    extension = _wrap(model.Extension, "IModelDocExtension")
    feature_mgr = _wrap(model.FeatureManager, "IFeatureManager")
    model.ClearSelection2(True)
    ok = extension.SelectByID2(sketch_name, "SKETCH", 0, 0, 0, False, 0, None, 0)
    if not ok:
        raise SolidWorksError(f"Could not select sketch {sketch_name!r} for extrusion.")
    start_offset = float(start_offset_mm)
    start_condition = 3 if start_offset else 0  # swStartOffset / swStartSketchPlane
    feat = feature_mgr.FeatureExtrusion2(
        True, False, False, 0, 0, depth / _MM_PER_M, 0.0,
        False, False, False, False, 0.0, 0.0,
        False, False, False, False, False, False, True,
        start_condition, start_offset / _MM_PER_M, False,
    )
    if feat is None:
        raise SolidWorksError(f"Extrusion of sketch {sketch_name!r} failed.")
    return feat


def _loft_profiles(model, *sketch_names: str, merge: bool = False):
    """Loft a solid through two or more sketches selected by name, in order."""
    if len(sketch_names) < 2:
        raise ValueError("A loft needs at least two profile sketches.")
    model.ClearSelection2(True)
    extension = _wrap(model.Extension, "IModelDocExtension")
    # Every profile takes mark 1 on SolidWorks 2025 (verified live). The
    # 0-then-1 marks seen in older macro recordings return no feature.
    results = []
    for i, name in enumerate(sketch_names):
        results.append(extension.SelectByID2(
            name, "SKETCH", 0, 0, 0, i > 0, 1, None, 0
        ))
    if not all(results):
        raise SolidWorksError(
            f"Could not select loft profiles {sketch_names!r} (results: {results})."
        )
    feature_mgr = _wrap(model.FeatureManager, "IFeatureManager")
    # UseFeatScope stays False: with True and an empty body selection the
    # result stays a separate body even when Merge is on (verified on 2025).
    feat = feature_mgr.InsertProtrusionBlend2(
        False, False, False, 1.0, 0, 0, 1.0, 1.0,
        False, False, False, 0.0, 0.0, 0,
        merge, False, False, 0,
    )
    if feat is None:
        raise SolidWorksError(f"Loft through profiles {sketch_names!r} failed.")
    return feat


def _cut_loft_profiles(model, *sketch_names: str):
    """Loft CUT through two or more sketches, removing material they pass through.

    Uses IFeatureManager.InsertCutBlend (12 arguments). Scoped cuts
    (UseFeatScope with selected bodies) failed in every tested mark
    combination on SW 2025, so the build order does the scoping instead:
    stringer cuts run while only ribs exist, before the skin is built.
    """
    if len(sketch_names) < 2:
        raise ValueError("A cut loft needs at least two profile sketches.")
    model.ClearSelection2(True)
    extension = _wrap(model.Extension, "IModelDocExtension")
    results = []
    for i, name in enumerate(sketch_names):
        results.append(extension.SelectByID2(
            name, "SKETCH", 0, 0, 0, i > 0, 1, None, 0
        ))
    if not all(results):
        raise SolidWorksError(
            f"Could not select cut loft profiles {sketch_names!r} (results: {results})."
        )
    feature_mgr = _wrap(model.FeatureManager, "IFeatureManager")
    feat = feature_mgr.InsertCutBlend(
        False, False, False, 1.0, 0, 0, False, 0.0, 0.0, 0, False, False,
    )
    if feat is None:
        raise SolidWorksError(f"Cut loft through profiles {sketch_names!r} failed.")
    return feat


def _body_names(model) -> list:
    """Names of the solid bodies currently in the part, in body order."""
    part = _wrap(model, "IPartDoc")
    names = []
    try:
        bodies = part.GetBodies2(0, False)
    except Exception:
        return names
    for raw in bodies or []:
        body = _wrap(raw, "IBody2")
        name = getattr(body, "Name", None)
        if name:
            names.append(str(name))
    return names


def _await_new_body(model, before_names: list):
    """Name of the body added since `before_names`, tolerating rebuild lag."""
    for _ in range(6):
        new = [n for n in _body_names(model) if n not in before_names]
        if new:
            return new[-1]
        try:
            model.ForceRebuild3(False)
        except Exception:
            pass
        time.sleep(0.2)
    return None


def _material_database() -> str:
    for candidate in _MATERIAL_DB_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return _MATERIAL_DB_CANDIDATES[0]


def _set_body_material(model, body_name: str, material_name: str) -> bool:
    """Assign a named library material to one body. True on success."""
    part = _wrap(model, "IPartDoc")
    try:
        bodies = part.GetBodies2(0, False)
    except Exception:
        return False
    for raw in bodies or []:
        body = _wrap(raw, "IBody2")
        if str(getattr(body, "Name", "")) == body_name:
            try:
                # The body must be selected first or the assignment silently
                # does not stick on SW 2025, even though it returns 1.
                body.Select2(False, None)
                result = body.SetMaterialProperty(
                    "Default", _material_database(), material_name
                )
            except Exception:
                return False
            finally:
                model.ClearSelection2(True)
            return result == 1 or result is True
    return False


def _feature_name(feature):
    """Name of a feature object, which is also its body name in this build."""
    try:
        name = _wrap(feature, "IFeature").Name
    except Exception:
        return None
    return str(name) if name else None


def _apply_body_materials(model, assignments) -> list:
    """Assign materials to many bodies with one body scan.

    `assignments` is a list of (body_name, material_name). Returns the list
    of body names whose assignment failed. Batching matters: scanning all
    bodies per assignment was a measurable part of build time.
    """
    failures = []
    if not assignments:
        return failures
    part = _wrap(model, "IPartDoc")
    try:
        bodies = part.GetBodies2(0, False)
    except Exception:
        return [name for name, _material in assignments]
    by_name = {}
    for raw in bodies or []:
        body = _wrap(raw, "IBody2")
        name = getattr(body, "Name", None)
        if name:
            by_name[str(name)] = body

    database = _material_database()
    for body_name, material_name in assignments:
        body = by_name.get(body_name)
        if body is None:
            failures.append(body_name)
            continue
        try:
            # Selection first, same silent-failure trap as _set_body_material.
            body.Select2(False, None)
            result = body.SetMaterialProperty("Default", database, material_name)
            if not (result == 1 or result is True):
                failures.append(body_name)
        except Exception:
            failures.append(body_name)
        finally:
            model.ClearSelection2(True)
    return failures


def _set_feature_transparency(feature, transparency: float = SKIN_TRANSPARENCY):
    """Tint a feature semi-transparent. Values are [R, G, B, Ambient,
    Diffuse, Specular, Shininess, Transparency, Emission]."""
    feat = _wrap(feature, "IFeature")
    values = [0.55, 0.65, 0.85, 0.5, 0.7, 0.4, 0.3, float(transparency), 0.0]
    feat.SetMaterialPropertyValues2(_spline_variant(values), 2, "")  # 2 = all configurations


class SolidWorksSession:
    """Thin wrapper around the SldWorks.Application COM object."""

    def __init__(self, visible: bool = True):
        if not _PYWIN32_AVAILABLE:
            raise SolidWorksError(
                "pywin32 is not installed, or this is not running on Windows. "
                "SolidWorks automation needs a Windows machine with "
                "SolidWorks installed."
            )
        if not _prog_id_registered():
            raise SolidWorksError(
                "SolidWorks.Application is not registered on this machine. "
                "Make sure SolidWorks is installed."
            )
        try:
            self.app = _wrap(win32.Dispatch("SldWorks.Application"), "ISldWorks")
            self.app.Visible = visible
        except Exception as exc:  # COM errors surface as generic Exception
            raise SolidWorksError(
                "Could not connect to SolidWorks. Make sure SolidWorks is "
                "installed and licensed on this machine."
            ) from exc

    def version(self) -> str:
        """SolidWorks revision string, for example '33.0.1' for SW 2025."""
        try:
            return str(self.app.RevisionNumber())
        except Exception:
            return ""

    def _default_template(self) -> str:
        template = ""
        try:
            template = str(self.app.GetUserPreferenceStringValue(SW_DEFAULT_TEMPLATE_PART) or "")
        except Exception:
            template = ""
        if template and Path(template).exists():
            return template

        candidates = [
            r"C:\ProgramData\SOLIDWORKS\SOLIDWORKS 2025\templates\Part.prtdot",
            r"C:\ProgramData\SolidWorks\SOLIDWORKS 2025\templates\Part.prtdot",
            r"C:\ProgramData\SOLIDWORKS\SOLIDWORKS 2024\templates\Part.prtdot",
            r"C:\ProgramData\SolidWorks\SOLIDWORKS 2024\templates\Part.prtdot",
        ]
        for candidate in candidates:
            if Path(candidate).exists():
                return candidate
        return template

    def new_part_mm(self):
        """Create a new part document using the default part template."""
        template = self._default_template()
        model = _wrap(self.app.NewDocument(template, 0, 0, 0), "IModelDoc2")
        if model is None:
            raise SolidWorksError(
                f"Failed to create a new SolidWorks part document (template: {template!r})."
            )
        try:
            model.SetUnits(0, 0, 0, 0, False)  # UType 0 = millimeters, display only
        except Exception:
            pass  # the API works in meters either way; display units are cosmetic
        return model


def _refresh_isometric_view(session: SolidWorksSession, model):
    """Re-apply the locked isometric view and redraw between build phases.

    CommandInProgress is lifted for the redraw so the user actually
    watches features appear from one consistent isometric angle, then
    restored so the next phase stays fast.
    """
    app = session.app
    try:
        app.CommandInProgress = False
    except Exception:
        pass
    try:
        model.ShowNamedView2("", 7)  # swIsometricView
        model.ViewZoomtofit2()
        model.GraphicsRedraw2()
    except Exception:
        pass
    try:
        app.CommandInProgress = True
    except Exception:
        pass


def build_wing_part(session: SolidWorksSession, geometry: WingGeometry,
                    structure: StructureLayout, status_cb=None,
                    spar_hole_clearance_mm: float = 1.0, stringers=None,
                    stringer_side_tolerance_mm: float = 1.0,
                    stringer_lower_tolerance_mm: float = 1.0):
    """Build the wing with redraws suppressed, then restore the UI.

    Profiling showed feature-tree snapshots and repeated forced rebuilds
    dominated build time (minutes), not the geometry calls. The inner
    build therefore uses a name tracker instead of feature scans, defers
    material assignment to one batch, and runs under CommandInProgress
    plus a disabled feature tree, restored in the finally block.
    """
    app = session.app
    try:
        app.CommandInProgress = True
    except Exception:
        pass
    try:
        return _build_wing_part_inner(
            session, geometry, structure,
            status_cb=status_cb,
            spar_hole_clearance_mm=spar_hole_clearance_mm,
            stringers=stringers,
            stringer_side_tolerance_mm=stringer_side_tolerance_mm,
            stringer_lower_tolerance_mm=stringer_lower_tolerance_mm,
        )
    finally:
        try:
            app.CommandInProgress = False
        except Exception:
            pass


def _build_wing_part_inner(session: SolidWorksSession, geometry: WingGeometry,
                    structure: StructureLayout, status_cb=None,
                    spar_hole_clearance_mm: float = 1.0, stringers=None,
                    stringer_side_tolerance_mm: float = 1.0,
                    stringer_lower_tolerance_mm: float = 1.0):
    """Build the wing in SolidWorks: skin loft, rib base extrudes, spar lofts.

    Nothing is merged: the skin, every rib, and every spar stay their own
    solid bodies in the part.

    spar_hole_clearance_mm is added to each spar diameter to size the
    obround slots in the ribs (default 1 mm, so 0.5 mm radial clearance).
    Keep it at 1 mm so real spars slide through the slots easily.


    status_cb: optional callable(str) for progress messages, so the GUI can
    show what is happening (SolidWorks API calls can take a while).

    Returns the ModelDoc2 object. Any SolidWorks-side failure raises
    SolidWorksError with the feature that failed.
    """
    def report(msg):
        if status_cb:
            status_cb(msg)

    report("Creating new part...")
    model = session.new_part_mm()
    semi = geometry.p.semi_span()
    if semi <= 0:
        raise SolidWorksError("Semi-span must be greater than zero.")

    # Lock the view to isometric so the user watches the wing build from
    # one consistent angle (standard view id 7, verified live).
    _refresh_isometric_view(session, model)

    tracker = _NameTracker()
    material_assignments = []
    feature_mgr = _wrap(model.FeatureManager, "IFeatureManager")
    try:
        feature_mgr.EnableFeatureTree = False
        feature_mgr.EnableFeatureTreeWindow = False
    except Exception:
        pass

    # Build order matters: ribs first, then stringer pocket cuts (only
    # ribs exist yet, so the unscoped cut lofts can only cut ribs), then
    # spars and stringer bars, and the skin loft last so it is never cut.

    # One straight axis per spar, root center to tip center. Both the spar
    # cylinder and every rib slot are built from this same axis, so they
    # agree by construction.
    spar_axes = []
    for spar in structure.p.spars:
        root_center = geometry.spar_center_3d(structure.spar_fraction_at(spar, 0.0), 0.0)
        tip_center = geometry.spar_center_3d(structure.spar_fraction_at(spar, semi), semi)
        spar_axes.append((root_center, tip_center))

    for label, value in (
        ("side tolerance", stringer_side_tolerance_mm),
        ("lower tolerance", stringer_lower_tolerance_mm),
    ):
        if not (math.isfinite(value) and value >= 0):
            raise ValueError(f"Stringer {label} must be a finite number >= 0.")
    stringer_bars = _stringer_bars(geometry, stringers) if stringers else []
    # Pocket bars: width expanded by the side tolerance (half each side
    # via the shared center), depth expanded by the full lower tolerance,
    # outer face flush with the skin surface (nothing added upward).
    cut_bars = (
        _stringer_bars(
            geometry, stringers,
            width_expand_mm=stringer_side_tolerance_mm,
            depth_expand_mm=stringer_lower_tolerance_mm + 1.0,
            skin_offset_mm=-1.0,
            extend_mm=5.0,
        )
        if stringers else []
    )

    report("Building ribs (base extrudes with spar slots)...")
    thickness = float(structure.p.rib_thickness)
    rib_ys = [float(y) for y in structure.rib_positions()]
    for i, y in enumerate(rib_ys):
        if thickness <= 0:
            break
        y0 = y if y < semi else semi - thickness
        y1 = min(y0 + thickness, semi)
        y0 = max(0.0, min(y0, y1))
        if y1 - y0 < 0.05:
            continue

        slots = []
        for spar, (axis_root, axis_tip) in zip(structure.p.spars, spar_axes):
            center_front = _spar_axis_point(axis_root, axis_tip, y0)
            center_back = _spar_axis_point(axis_root, axis_tip, y1)
            slots.append(_slot_points_mm(
                center_front, center_back,
                _spar_slot_radius(spar.diameter, spar_hole_clearance_mm),
            ))

        # Original clean rib profile: airfoil outline plus spar slots only.
        # Stringer pockets are cut afterwards with loft cuts (see below).
        # Every rib sketch lives on the Right Plane; the extrude start
        # offset places the slab at this rib's span position, so no datum
        # planes are needed.
        sketch_name = _make_rib_sketch(
            model, RIB_BASE_PLANE, geometry.station_at(y0).points_3d, slots,
            tracker=tracker,
        )
        rib_feature = _extrude_sketch(model, sketch_name, y1 - y0, start_offset_mm=y0)
        body_name = _feature_name(rib_feature)
        if body_name is not None:
            material_assignments.append((body_name, RIB_MATERIAL))
        report(f"  rib {i + 1}/{len(rib_ys)} done")

    _refresh_isometric_view(session, model)

    if cut_bars:
        report("Cutting stringer pockets through ribs (loft cuts)...")
        for cut_count, bar in enumerate(cut_bars, start=1):
            first = _make_line_profile_sketch(model, bar["root_corners"], tracker=tracker)
            second = _make_line_profile_sketch(model, bar["tip_corners"], tracker=tracker)
            _cut_loft_profiles(model, first, second)
            report(f"  stringer pocket {cut_count} cut ({bar['side']})")

    _refresh_isometric_view(session, model)

    report("Building spars (one continuous cylinder per spar)...")
    for i, (spar, (axis_root, axis_tip)) in enumerate(zip(structure.p.spars, spar_axes)):
        radius = float(spar.diameter) / 2.0
        axis = np.asarray(axis_tip, dtype=float) - np.asarray(axis_root, dtype=float)
        # Two circular profiles in planes perpendicular to the axis. Lofting
        # congruent circles along a straight line gives one true cylinder:
        # continuous, straight, and exactly the part a real spar tube is.
        first = _make_spline_sketch(
            model, _cylinder_circle_points_mm(axis_root, axis, radius), tracker=tracker
        )
        second = _make_spline_sketch(
            model, _cylinder_circle_points_mm(axis_tip, axis, radius), tracker=tracker
        )
        spar_feature = _loft_profiles(model, first, second, merge=False)
        body_name = _feature_name(spar_feature)
        if body_name is not None:
            material_assignments.append((body_name, SPAR_MATERIAL))
        report(f"  spar {i + 1}/{len(structure.p.spars)} done")

    _refresh_isometric_view(session, model)

    if stringer_bars:
        report("Building stringers (square bars)...")
        # Same trick as the spars: two rectangular profiles perpendicular
        # to the bar axis lofted into one straight square bar. Line
        # segments keep the section a true rectangle; the earlier spline
        # profiles bulged into a curvy shape.
        for stringer_count, bar in enumerate(stringer_bars, start=1):
            first = _make_line_profile_sketch(model, bar["root_corners"], tracker=tracker)
            second = _make_line_profile_sketch(model, bar["tip_corners"], tracker=tracker)
            stringer_feature = _loft_profiles(model, first, second, merge=False)
            body_name = _feature_name(stringer_feature)
            if body_name is not None:
                material_assignments.append((body_name, RIB_MATERIAL))
            report(f"  stringer {stringer_count} done ({bar['side']})")

    _refresh_isometric_view(session, model)

    report("Building the skin loft (root and tip sections)...")
    root_sketch = _make_spline_sketch(
        model, geometry.station_at(0.0).points_3d, tracker=tracker
    )
    tip_sketch = _make_spline_sketch(
        model, geometry.station_at(semi).points_3d, tracker=tracker
    )
    skin_feature = _loft_profiles(model, root_sketch, tip_sketch, merge=False)
    try:
        _set_feature_transparency(skin_feature)
    except Exception as exc:
        report(f"  warning: could not set skin transparency ({exc})")
    report("Skin loft done.")

    # Materials, speed edition: assigning a named material per body costs
    # about a second per body on a large document (measured 21 s for 19
    # bodies) because each assignment recomputes that feature. With many
    # stringers that alone breaks the time budget. So the wood material is
    # set once at part level, and only the spars (the different material)
    # are assigned per body.
    try:
        _wrap(model, "IPartDoc").SetMaterialPropertyName2(
            "Default", _material_database(), RIB_MATERIAL
        )
    except Exception as exc:
        report(f"  warning: could not set part material {RIB_MATERIAL} ({exc})")
    spar_assignments = [a for a in material_assignments if a[1] == SPAR_MATERIAL]
    for body_name in _apply_body_materials(model, spar_assignments):
        report(f"  warning: could not set material on body {body_name}")

    # No final rebuild: every feature already rebuilt as it was created,
    # and an extra full rebuild measured seconds for no geometry change.
    _refresh_isometric_view(session, model)
    try:
        feature_mgr.EnableFeatureTree = True
        feature_mgr.EnableFeatureTreeWindow = True
    except Exception:
        pass
    report("Done.")
    return model
