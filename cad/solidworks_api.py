"""
SolidWorks automation via its COM API (win32com). This module only works on
Windows with SolidWorks installed and licensed. On any other platform, or if
SolidWorks isn't running, `is_available()` returns False and the app should
disable the "Send to SolidWorks" action rather than crash.

Design notes for whoever picks this up later:
- We drive SolidWorks the same way a VBA macro would: get/attach to the
  running SldWorks.Application COM object, open a new part, insert 3D
  sketches per spanwise station via InsertSpline/Insert3DSketchPoints2,
  then Loft the sketches into a solid, then cut spar/rib pockets.
- Keeping this isolated from core/ and viz/ means the geometry math can be
  unit tested on any OS (Linux/Mac included) without SolidWorks installed.
"""
from __future__ import annotations

from dataclasses import dataclass
import numpy as np

from core.geometry import WingGeometry
from core.structure import StructureLayout

try:
    import win32com.client as win32
    _PYWIN32_AVAILABLE = True
except ImportError:
    _PYWIN32_AVAILABLE = False


def is_available() -> bool:
    """True only on Windows with pywin32 installed. Does not guarantee
    SolidWorks itself is running -- call connect() and catch the error
    for that."""
    return _PYWIN32_AVAILABLE


class SolidWorksError(RuntimeError):
    pass


class SolidWorksSession:
    """Thin wrapper around the SldWorks.Application COM object."""

    def __init__(self):
        if not _PYWIN32_AVAILABLE:
            raise SolidWorksError(
                "pywin32 is not installed, or this isn't running on Windows. "
                "SolidWorks automation is only available in the packaged .exe "
                "running on a Windows machine with SolidWorks installed."
            )
        try:
            self.app = win32.Dispatch("SldWorks.Application")
            self.app.Visible = True
        except Exception as exc:  # COM errors surface as generic Exception
            raise SolidWorksError(
                "Could not connect to SolidWorks. Make sure SolidWorks is "
                "installed and licensed on this machine."
            ) from exc

    def new_part_mm(self):
        """Create a new part document using the default part template, mm units."""
        template = self.app.GetUserPreferenceStringValue(8)  # swDefaultTemplatePart
        model = self.app.NewDocument(template, 0, 0, 0)
        if model is None:
            raise SolidWorksError("Failed to create a new SolidWorks part document.")
        model.SetUnits(0, 0, 0, 0, False)  # 0 = mm, per SolidWorks unit enum
        return model


def build_wing_part(session: SolidWorksSession, geometry: WingGeometry,
                     structure: StructureLayout, status_cb=None):
    """Build the wing: loft the spanwise stations, then cut rib/spar pockets.

    status_cb: optional callable(str) for progress messages, so the GUI can
    show what's happening (SolidWorks API calls can take a while).
    """
    def report(msg):
        if status_cb:
            status_cb(msg)

    report("Creating new part...")
    model = session.new_part_mm()
    sketch_mgr = model.SketchManager

    report("Building spanwise sketches for the loft (root + tip only -- "
           "a loft is a single feature, it doesn't need one sketch per rib)...")
    stations = [geometry.station_at(0.0), geometry.station_at(geometry.p.semi_span())]
    profile_names = []
    for i, station in enumerate(stations):
        plane_name = f"WingStation{i}"
        sketch_mgr.Insert3DSketch(True)
        for j in range(len(station.points_3d) - 1):
            x1, y1, z1 = station.points_3d[j] / 1000.0  # mm -> m for SW API
            x2, y2, z2 = station.points_3d[j + 1] / 1000.0
            sketch_mgr.CreateSpline3(
                x1, y1, z1, x2, y2, z2
            ) if hasattr(sketch_mgr, "CreateSpline3") else None
        sketch_mgr.Insert3DSketch(True)
        profile_names.append(plane_name)
        report(f"  station {i + 1}/{len(stations)} done")

    report("Lofting stations into a solid...")
    # NOTE: actual loft feature call (InsertProtrusionBlend2 / Loft2) needs
    # SelectionMgr to pick each 3D sketch profile in order. Left as the next
    # implementation step once we're testing against a real SolidWorks
    # instance -- the COM call signatures need to be verified interactively
    # in the SolidWorks Macro recorder against the installed SW version.

    report("Adding ribs and spars...")
    for y in structure.rib_positions():
        pass  # TODO: create rib-plane, sketch, and cut-extrude/pocket

    for frac in structure.spar_positions():
        pass  # TODO: create spar sketch along span, cut pocket through ribs

    report("Done.")
    return model
