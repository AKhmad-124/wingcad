"""
Timed full SolidWorks builds with CSV timing log.

Run from the project root on a Windows machine with SolidWorks installed:

    python cad/timed_runs.py [case]

Cases:
  stringers8  default wing, 2 spars, nose plus 7 regular stringer bodies
  rectangular rectangular wing, 2 spars, no stringers (comparison)
  tapered3    tapered wing, 3 spars, no stringers (comparison)
  all         every case in order

Each run appends one row to docs/timing_results.csv (created with a
header on first use) for later graphs and tables. Builds are timed
around build_wing_part only; save time is measured separately.
Finished documents are closed after saving except the last case in
the invocation, which is left open for inspection.
"""
from __future__ import annotations

import csv
import datetime
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.geometry import WingGeometry, WingParams
from core.structure import Spar, StructureLayout, StructureParams
from cad.solidworks_api import SolidWorksSession, _wrap, build_wing_part
from cad.trial_solidworks import _save_step

REPO_ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = REPO_ROOT / "docs" / "timing_results.csv"
OUT_DIR = Path(r"C:\Users\AKhmad\AppData\Local\Temp\opencode\autowing_timed_runs")
CSV_FIELDS = [
    "timestamp", "case", "spars", "stringer_bodies", "ribs",
    "build_s", "save_s", "total_s", "bodies", "feature_errors",
    "interference_pairs", "notes",
]


def _spec(frac, upper, lower, edge=False, nose=False, rt=3.0, rl=8.0, tt=3.0, tl=4.0):
    return {
        "frac": frac, "upper": upper, "lower": lower, "edge": edge, "nose": nose,
        "thickness_root": rt, "length_root": rl,
        "thickness_tip": tt, "length_tip": tl,
    }


def _stringer_specs():
    return [
        _spec(0.0, True, True, edge=True, nose=True),
        _spec(0.15, True, True),
        _spec(0.30, True, False, rl=6.0, tl=3.0),
        _spec(0.45, False, True, rl=10.0, tl=5.0),
        _spec(0.55, True, False),
        _spec(0.70, False, True, rl=7.0),
        _spec(0.85, True, False, rl=6.0, tl=3.0),
    ]


CASES = {
    "stringers8": (
        WingParams(naca_root="4415", naca_tip="2415", root_chord=300.0, tip_chord=150.0,
                   span=1200.0, sweep_deg=8.0, dihedral_deg=3.0, twist_deg=-3.0),
        StructureParams(spars=[Spar(0.25, 0.30, 6.0), Spar(0.60, 0.60, 6.0)],
                        rib_count=8, rib_thickness=3.0),
        _stringer_specs(),
    ),
    "rectangular": (
        WingParams(naca_root="0012", naca_tip="2412", root_chord=250.0, tip_chord=250.0,
                   span=1000.0, sweep_deg=0.0, dihedral_deg=0.0, twist_deg=0.0),
        StructureParams(spars=[Spar(0.30, 0.30, 8.0), Spar(0.65, 0.65, 5.0)],
                        rib_count=6, rib_thickness=2.5),
        [],
    ),
    "tapered3": (
        WingParams(naca_root="4412", naca_tip="2408", root_chord=320.0, tip_chord=160.0,
                   span=1500.0, sweep_deg=10.0, dihedral_deg=4.0, twist_deg=-4.0),
        StructureParams(spars=[Spar(0.20, 0.25, 5.0), Spar(0.45, 0.45, 6.0), Spar(0.60, 0.60, 5.0)],
                        rib_count=9, rib_thickness=3.0),
        [],
    ),
}


def _feature_errors(model):
    errors = []
    feat = _wrap(model.FirstFeature(), "IFeature")
    while feat is not None:
        if feat.GetTypeName2() in ("Blend", "ICE"):
            code = feat.GetErrorCode()
            if code:
                errors.append(feat.Name)
        feat = _wrap(feat.GetNextFeature(), "IFeature")
    return errors


def _interference_pairs(session, model, spar_count):
    """Count interfering pairs among rib, spar, and stringer bodies."""
    part = _wrap(model, "IPartDoc")
    bodies = [_wrap(b, "IBody2") for b in part.GetBodies2(0, False) or []]
    by_name = {b.Name: b for b in bodies}
    ribs = [b for n, b in by_name.items() if n.startswith("Boss-Extrude")]
    loft_names = sorted(
        (n for n in by_name if n.startswith("Loft")),
        key=lambda n: int(n[4:]),
    )
    # Build order: spars are the first loft bodies, stringers follow,
    # and the skin loft is always last.
    spars = [by_name[n] for n in loft_names[:spar_count]]
    stringers = [by_name[n] for n in loft_names[spar_count:-1]] if loft_names else []
    modeler = _wrap(session.app.GetModeler(), "IModeler")

    def interferes(a, b):
        result = modeler.CheckInterferenceBetweenTwoBodies(a, b, False)
        return bool(result[0] if isinstance(result, tuple) else result)

    hits = 0
    for rib in ribs:
        for other in spars + stringers:
            if interferes(rib, other):
                hits += 1
    for group in (spars, stringers):
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                if interferes(group[i], group[j]):
                    hits += 1
    for stringer in stringers:
        for spar in spars:
            if interferes(stringer, spar):
                hits += 1
    return hits, len(stringers)


def _append_csv(row):
    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_header = not CSV_PATH.exists()
    with CSV_PATH.open("a", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        if write_header:
            writer.writeheader()
        writer.writerow(row)


def run_case(session, label, params, struct_params, stringers, close_after):
    geometry = WingGeometry(params)
    structure = StructureLayout(struct_params, geometry.p.semi_span())
    print(f"\n=== {label} ===", flush=True)
    t0 = time.perf_counter()
    model = build_wing_part(
        session, geometry, structure,
        status_cb=lambda msg: print(f"  [{time.perf_counter()-t0:6.1f}s] {msg}", flush=True),
        spar_hole_clearance_mm=1.0,
        stringers=stringers if stringers else None,
        stringer_side_tolerance_mm=1.0,
        stringer_lower_tolerance_mm=1.0,
    )
    build_s = time.perf_counter() - t0

    part = _wrap(model, "IPartDoc")
    bodies = part.GetBodies2(0, False)
    body_count = len(bodies) if bodies else 0
    errors = _feature_errors(model)

    t_save0 = time.perf_counter()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    part_path = OUT_DIR / f"{label}.SLDPRT"
    step_path = OUT_DIR / f"{label}.STEP"
    model.SaveAs3(str(part_path), 0, 2)
    _save_step(model, step_path)
    save_s = time.perf_counter() - t_save0
    total_s = time.perf_counter() - t0

    hits, stringer_bodies = _interference_pairs(session, model, len(struct_params.spars))
    print(
        f"{label}: build={build_s:.1f}s save={save_s:.1f}s total={total_s:.1f}s "
        f"bodies={body_count} errors={errors} interference_pairs={hits}",
        flush=True,
    )

    _append_csv({
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
        "case": label,
        "spars": len(struct_params.spars),
        "stringer_bodies": stringer_bodies,
        "ribs": struct_params.rib_count,
        "build_s": f"{build_s:.1f}",
        "save_s": f"{save_s:.1f}",
        "total_s": f"{total_s:.1f}",
        "bodies": body_count,
        "feature_errors": ";".join(errors),
        "interference_pairs": hits,
        "notes": "square-bar stringers with rib notches" if stringer_bodies else "no stringers",
    })

    title = model.GetTitle()
    if close_after:
        session.app.CloseDoc(title)
        print(f"closed {title} after saving", flush=True)
    else:
        print(f"leaving {title} open", flush=True)
    return build_s, total_s


def main() -> int:
    choice = sys.argv[1] if len(sys.argv) > 1 else "stringers8"
    labels = list(CASES) if choice == "all" else [choice]
    for label in labels:
        if label not in CASES:
            print(f"unknown case {label!r}; choices: {sorted(CASES)} plus all")
            return 2

    session = SolidWorksSession()
    print(f"SolidWorks revision: {session.version()}", flush=True)
    for idx, label in enumerate(labels):
        params, struct_params, stringers = CASES[label]
        run_case(session, label, params, struct_params, stringers,
                 close_after=idx < len(labels) - 1)
    print(f"timing log: {CSV_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
