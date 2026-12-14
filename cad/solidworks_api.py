"""
SolidWorks automation via its COM API (win32com).

This module only works on Windows with SolidWorks installed and licensed.
On any other platform, or if SolidWorks is not registered, `is_available()`
returns False and the app should disable the "Send to SolidWorks" action
rather than crash.

Construction approach (see README for the full rationale):
- The skin is one loft between a root 3D sketch and a tip 3D sketch. Each
  sketch is a closed spline through the section points at that station, so
  sweep, dihedral, and twist come from the 3D station coordinates.
- Each rib is its own small loft between two nearby station sketches, so it
  stays an independent body that can be edited or suppressed on its own.
- Each spar is a loft between two circles at the root and tip spar centers.
  The centers come from `WingGeometry.spar_center_3d`, so the spar sits on
  the local mid-thickness line, centered in the airfoil.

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
import time

import numpy as np

from core.geometry import WingGeometry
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
PROFILE_MAX_POINTS = 64       # spline points kept per airfoil profile sketch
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

def _spline_point_data_m(points_mm, max_points: int = PROFILE_MAX_POINTS) -> list[float]:
    """Flatten Nx3 points in mm into the meters array CreateSpline2 expects.

    The profile is treated as a closed loop: a duplicated closing point is
    dropped and the first point is repeated at the end, so the spline comes
    back to its start. Long profiles are downsampled evenly.
    """
    arr = np.asarray(points_mm, dtype=float)
    if arr.ndim != 2 or arr.shape[1] != 3 or len(arr) < 4:
        raise ValueError("Expected an Nx3 array with at least 4 points.")

    if np.allclose(arr[0], arr[-1]):
        arr = arr[:-1]

    if max_points and len(arr) > max_points:
        idx = np.unique(np.linspace(0, len(arr) - 1, max_points).round().astype(int))
        arr = arr[idx]

    closed = np.vstack([arr, arr[:1]])
    return (closed / _MM_PER_M).ravel().tolist()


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


def _make_spline_sketch(model, points_mm, max_points: int = PROFILE_MAX_POINTS) -> str:
    """Create a closed 3D spline sketch through points_mm. Returns its name."""
    before = _feature_map(model)
    sketch_mgr = _wrap(model.SketchManager, "ISketchManager")
    # SolidWorks reopens the selected sketch on Insert3DSketch, so clear the
    # selection first or the new profile lands in the previous sketch.
    model.ClearSelection2(True)
    sketch_mgr.Insert3DSketch(True)
    try:
        segment = sketch_mgr.CreateSpline2(
            _spline_variant(_spline_point_data_m(points_mm, max_points)), False
        )
    finally:
        sketch_mgr.Insert3DSketch(True)
    if segment is None:
        raise SolidWorksError("CreateSpline2 returned None while building a profile sketch.")
    name = _await_new_sketch(model, before)
    if name is None:
        raise SolidWorksError("New profile sketch did not appear in the feature tree.")
    return name


def _make_circle_sketch(model, center_mm, radius_mm: float) -> str:
    """Create a 3D sketch holding one spar circle. Returns the sketch name."""
    return _make_spline_sketch(model, _circle_points_mm(center_mm, radius_mm))


def _loft_profiles(model, first_sketch: str, second_sketch: str, merge: bool = True):
    """Loft a solid between two sketches selected by name."""
    model.ClearSelection2(True)
    extension = _wrap(model.Extension, "IModelDocExtension")
    # Both profiles take mark 1 on SolidWorks 2025 (verified live). The
    # 0-then-1 marks seen in older macro recordings return no feature.
    ok_first = extension.SelectByID2(
        first_sketch, "SKETCH", 0, 0, 0, False, 1, None, 0
    )
    ok_second = extension.SelectByID2(
        second_sketch, "SKETCH", 0, 0, 0, True, 1, None, 0
    )
    if not (ok_first and ok_second):
        raise SolidWorksError(
            f"Could not select loft profiles {first_sketch!r} and "
            f"{second_sketch!r} (results: {ok_first}, {ok_second})."
        )
    feature_mgr = _wrap(model.FeatureManager, "IFeatureManager")
    # UseFeatScope stays False: with True and an empty body selection the
    # result stays a separate body even when Merge is on (verified on 2025).
    feat = feature_mgr.InsertProtrusionBlend2(
        False, False, False, 1.0, 0, 0, 1.0, 1.0,
        False, False, False, 0.0, 0.0, 0,
        merge, False, False, 0,
    )
    model.ClearSelection2(True)
    if feat is None:
        raise SolidWorksError(
            f"Loft between {first_sketch!r} and {second_sketch!r} failed."
        )
    return feat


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


def build_wing_part(session: SolidWorksSession, geometry: WingGeometry,
                    structure: StructureLayout, status_cb=None):
    """Build the wing in SolidWorks: skin loft, rib lofts, spar lofts.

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

    report("Building the skin loft (root and tip sections)...")
    root_sketch = _make_spline_sketch(model, geometry.station_at(0.0).points_3d)
    tip_sketch = _make_spline_sketch(model, geometry.station_at(semi).points_3d)
    _loft_profiles(model, root_sketch, tip_sketch, merge=True)
    report("Skin loft done.")

    report("Building ribs...")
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
        first = _make_spline_sketch(model, geometry.station_at(y0).points_3d)
        second = _make_spline_sketch(model, geometry.station_at(y1).points_3d)
        _loft_profiles(model, first, second, merge=True)
        report(f"  rib {i + 1}/{len(rib_ys)} done")

    report("Building spars...")
    for i, spar in enumerate(structure.p.spars):
        frac_root = structure.spar_fraction_at(spar, 0.0)
        frac_tip = structure.spar_fraction_at(spar, semi)
        root_center = geometry.spar_center_3d(frac_root, 0.0)
        tip_center = geometry.spar_center_3d(frac_tip, semi)
        radius = float(spar.diameter) / 2.0
        first = _make_circle_sketch(model, root_center, radius)
        second = _make_circle_sketch(model, tip_center, radius)
        _loft_profiles(model, first, second, merge=True)
        report(f"  spar {i + 1}/{len(structure.p.spars)} done")

    try:
        model.ForceRebuild3(False)
    except Exception:
        pass
    report("Done.")
    return model
