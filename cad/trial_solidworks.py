"""
SolidWorks integration trial: build the default AutoWing wing in SolidWorks.

Run from the project root on a Windows machine with SolidWorks installed:

    python cad/trial_solidworks.py [output_dir]

Defaults to the GUI example (NACA 4415 root / 2415 tip, 300/150 chords,
1200 span, 8 deg sweep, 3 deg dihedral, -3 deg twist, two 6 mm spars,
8 ribs of 3 mm). Saves AutoWing_trial.SLDPRT and AutoWing_trial.STEP to the
output directory and leaves the document open in SolidWorks for inspection.
This script never closes the SolidWorks application.
"""
from __future__ import annotations

from pathlib import Path
import sys
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.geometry import WingGeometry, WingParams
from core.structure import Spar, StructureLayout, StructureParams
from cad.solidworks_api import (
    SolidWorksError,
    SolidWorksSession,
    _feature_map,
    _wrap,
    build_wing_part,
)

DEFAULT_OUT_DIR = Path(r"C:\Users\AKhmad\AppData\Local\Temp\opencode")


def _save_step(model, path: Path) -> bool:
    # SaveAs3 with a .STEP name exports STEP on SolidWorks 2025. The
    # Extension.SaveAs route needs by-reference variants that pywin32
    # marshals unreliably here, so it stays as the fallback only.
    try:
        model.SaveAs3(str(path), 0, 2)
        if path.exists():
            return True
    except Exception as exc:
        print(f"STEP SaveAs3 failed ({exc}); falling back to Extension.SaveAs.")
    try:
        import pythoncom
        import win32com.client

        errors = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
        warnings = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
        ok = model.Extension.SaveAs(str(path), 0, 0, None, errors, warnings)
        print(f"STEP SaveAs result: ok={ok} errors={errors.value} warnings={warnings.value}")
    except Exception as exc:
        print(f"STEP Extension.SaveAs failed: {exc}")
    return path.exists()


def main() -> int:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    params = WingParams(
        naca_root="4415",
        naca_tip="2415",
        root_chord=300.0,
        tip_chord=150.0,
        span=1200.0,
        sweep_deg=8.0,
        dihedral_deg=3.0,
        twist_deg=-3.0,
    )
    geometry = WingGeometry(params)
    structure = StructureLayout(
        StructureParams(
            spars=[Spar(0.25, 0.30, 6.0), Spar(0.60, 0.60, 6.0)],
            rib_count=8,
            rib_thickness=3.0,
        ),
        geometry.p.semi_span(),
    )

    def report(msg):
        print(msg, flush=True)

    print("Connecting to SolidWorks...", flush=True)
    session = SolidWorksSession()
    print(f"SolidWorks revision: {session.version()}", flush=True)

    model = build_wing_part(session, geometry, structure, status_cb=report)

    try:
        model.ForceRebuild3(False)
    except Exception as exc:
        print(f"ForceRebuild3 warning: {exc}")

    print("Feature tree:")
    for name, type_name in _feature_map(model).items():
        print(f"  {name} [{type_name}]")

    part = _wrap(model, "IPartDoc")
    try:
        bodies = part.GetBodies2(0, False)
        print(f"Solid bodies: {len(bodies) if bodies else 0}")
    except Exception as exc:
        print(f"GetBodies2 failed: {exc}")

    try:
        box = part.GetPartBox(True)
        box_mm = [round(float(v) * 1000.0, 2) for v in box]
        print(f"Part bounding box (mm): min={box_mm[:3]} max={box_mm[3:]}")
    except Exception as exc:
        print(f"GetPartBox failed: {exc}")

    part_path = out_dir / "AutoWing_trial.SLDPRT"
    model.SaveAs3(str(part_path), 0, 2)
    print(f"Saved part: {part_path} exists={part_path.exists()}")

    step_path = out_dir / "AutoWing_trial.STEP"
    if _save_step(model, step_path):
        print(f"Saved STEP: {step_path}")
    else:
        print(f"STEP export did not produce a file at {step_path}")

    print("Trial build finished. The part is left open in SolidWorks.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SolidWorksError as exc:
        print(f"SolidWorksError: {exc}", flush=True)
        traceback.print_exc()
        raise SystemExit(1)
