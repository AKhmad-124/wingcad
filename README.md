# AutoWing

Interactive NACA wing-structure generator: Python (with a live matplotlib
preview) driving SolidWorks to build the 3D solid, ribs, and spars.

## Preview

![AutoWing app - Preview tab](docs/preview/app-preview.png)

The Preview tab shows the root/tip airfoil comparison, the planform with ribs
and spar paths, and the 3D wing. The 3D view keeps a fixed 5x thickness scale
on the vertical axis so dihedral does not flatten the drawing.

![AutoWing app - Tolerances tab](docs/preview/app-tolerances.png)

The Tolerances tab draws the root and tip sections with each spar centered on
the mid-thickness line, followed by the clearance table. Warning and error
states color the table text only, not the row.

Screenshots are captured from the running app with:

```
python docs/capture_app.py
```

## Tolerance checks

Clearance is the material left on each side of a circular spar:

```
clearance = (local airfoil thickness - spar diameter) / 2
```

- **OK**: clearance is at or above the minimum tolerance.
- **Warning** (yellow text): the spar fits, but one or more clearances are
  below the minimum tolerance.
- **Error** (red text): clearance is zero or negative, so the spar intersects
  the skin. Errors always show.
- The warning toggle only hides yellow warnings; errors are always listed.

Default example (root chord 300 mm, tip chord 150 mm, threshold 5 mm):

| Spar | Root thickness | Root clearance | Tip thickness | Tip clearance | Status |
|---|---|---|---|---|---|
| Spar 1 (25% / 30%) | 44.67 mm | 19.33 mm | 22.51 mm | 8.25 mm | OK |
| Spar 2 (60% / 60%) | 34.13 mm | 14.07 mm | 17.05 mm | 5.53 mm | OK |

**Akhmad's note:** 5 mm is the practical minimum clearance. From experience,
anything above this is easy to fit and assemble.

## Status

- Done: NACA 4 & 5 digit airfoil generation (`core/naca.py`): unit tested
- Done: Root/tip airfoil blending for aerodynamic twist (`blend_airfoils`):
  different NACA codes at root and tip interpolate shape across the span
- Done: Wing planform geometry: span, taper, sweep, dihedral, geometric twist (`core/geometry.py`)
- Done: Circular spars: uniform (fixed % chord) or root/tip-varying (e.g. front
  spar 25% at root sweeping to 30% at tip), each with its own diameter (`core/structure.py`)
- Done: Rib count drives both the rib layout *and* how many cross-section
  sketches the 3D preview draws (matches how the SolidWorks part will
  actually be built: one loft, one sketch per rib)
- Done: Live preview plots: root-vs-tip airfoil comparison, planform w/ ribs +
  spar circles, 3D wing with a spar visibility toggle (`viz/plots.py`)
- Done: Spars are centered on the local mid-thickness line, not the straight
  chord line, so they sit centered in cambered sections
- Done: Interactive Tkinter app: root/tip airfoil fields, dynamic add/remove
  spar rows (each with a Uniform checkbox), rib controls, live preview (`gui/app.py`)
- Done: Taper-ratio mode: enter the root chord and tip/root ratio, and the tip
  chord fills in automatically (the tip field fades while taper mode is on)
- Done: Tolerances tab: root/tip section drawings with centered spars,
  per-spar thickness and clearance, a minimum clearance of 5 mm with an
  on/off warning toggle, and red errors for spars that intersect the skin
- Done: Summary tab: span, area, aspect ratio, mean chord, planform angles,
  rib spacing, spar count, and an overall tolerance status
- Done: 3D preview uses a fixed 5x thickness vertical scale and a reset button
  restores the original isometric view
- Done (trial branch `solidworks_trial`): SolidWorks automation
  (`cad/solidworks_api.py`) builds the wing in SolidWorks 2025: skin loft
  between root and tip 3D sketches, one loft slab per rib, and one lofted
  spar per spar, all fused into a single solid. Verified live with
  `python cad/trial_solidworks.py` (revision 33.3.0, one solid body,
  bounding box 300 x 600 x 58 mm for the default example). Spar holes in
  the ribs are the remaining CAD step (see below)
- Planned: `.exe` packaging via PyInstaller: the script is ready (`build_exe.bat`),
  needs to be run on a Windows machine with SolidWorks + pywin32 installed

## Project layout

```
wingcad/
  core/
    naca.py        NACA 4/5-digit coordinate generator (no plotting/CAD deps)
    geometry.py     Spanwise wing stations: chord, twist, sweep, dihedral
    structure.py    Rib and spar layout
    calculations.py Clearance checks, chord resolution, wing metrics
  viz/
    plots.py        matplotlib preview drawing functions
  cad/
    solidworks_api.py  SolidWorks COM automation (Windows + SolidWorks only)
    trial_solidworks.py  builds the default wing in SolidWorks and saves it
  gui/
    app.py          Tkinter app: parameter form + Preview/Tolerances/Summary tabs
  docs/
    capture_app.py    captures the README screenshots from the running app
    preview/          committed app screenshots
  tests/
    test_core.py      pytest unit tests for the original math
    test_features.py  clearance, taper, and summary math tests
    test_gui.py       headless Tk tests for the tab/field behavior
    test_cad.py       CAD helper tests with fake COM objects (no SolidWorks needed)
  main.py            entry point
  requirements.txt
  build_exe.bat      PyInstaller packaging script (run on Windows)
```

Each layer only depends on the one below it (`gui` → `viz`/`cad` → `core`),
so `core/` and `viz/` can be developed and tested on any machine (Linux/Mac
included), and only `cad/` needs an actual Windows + SolidWorks environment.

## Running it

```
pip install -r requirements.txt
python main.py
```

On non-Windows machines, or without SolidWorks installed, the app still
runs fully. The "Send to SolidWorks" button is just disabled, so you can
develop/tune the geometry and preview anywhere.

## Running tests

```
pip install pytest
pytest tests/ -v
```

The suite currently has 187 tests: 171 core/viz/CAD helpers and 16 GUI.

Coverage highlights:

- Airfoil codes 0012, 0008, 2412, 2408, 2415, 4412, 4415, and 23012
- Chords 25-400 mm; spans 400-1200 mm, with full span up to 2000 mm in the
  symmetric cases
- Taper ratios 0.25-1.5, sweep 0-8 deg, dihedral 0-8 deg, twist -5 to +4 deg
- Spar diameters 4-9.5 mm in geometry tests, plus 1-1000 mm validation cases
- Clearance thresholds 0-100 mm, rib counts 1-8, and the invalid-input paths
- CAD wiring (spline point data, loft selection, sketch creation) tested
  headlessly with fake COM objects; the live SolidWorks 2025 trial build in
  `cad/trial_solidworks.py` covers the real COM calls

## Building the .exe

On a Windows machine with SolidWorks + pywin32 set up:

```
build_exe.bat
```

Output: `dist\AutoWing.exe`, a standalone executable with no Python install
required for the end user.

## Next steps to finish the SolidWorks layer

1. Decide the spar hole method below and cut the spar holes through the
   ribs. The trial build fuses the spar solids through the ribs, so it
   proves the geometry and the API path but is not yet manufacturable.
2. Test the GUI "Send to SolidWorks" button end to end on SolidWorks 2025.
3. Add rib DXF export from the flat rib faces (never from a drawing view
   with hidden lines; see the note at the end of this section).

### Construction method (decided)

- **Ribs**: each rib is its own slab feature (airfoil sketches at the rib
  faces, `rib_thickness` apart; the trial build implements this as a thin
  loft between the two station sketches), not cut from a single skin loft.
  A loft-then-cut makes each rib geometrically dependent on the whole
  skin surface, which is a pain the moment you want to add stringer
  notches or a control-surface cutout to one specific rib. Individual
  features keep each rib editable on its own in the feature tree.
- **Skin**: still a loft (root -> tip, single feature), purely for the
  outer aero surface. Ribs sit inside it; the skin doesn't get cut.
- **Spars**: pass through holes cut in each rib, real 3D cylinder swept
  along the spar's actual 3D line -- see below for the hole shape.

### Open problem: spar hole shape (not yet decided)

A round spar rarely passes through a rib's flat face perpendicular to it
(sweep, taper, and root/tip-varying spar position all tilt the spar
relative to the rib plane). Two candidate solutions, both valid, choice
still open pending seeing it cut in real material:

1. **Slot / obround cut**: since a laser/CNC cuts straight through with
   vertical walls (no chamfer), a plain ellipse sized for one exact depth
   will bind against the rod at other depths. The fix is an obround slot
   -- width = spar diameter, elongated along the direction the spar's
   centerline drifts between the rib's front face and back face (length
   = offset between `spar_center(y_front)` and `spar_center(y_back)`),
   capped with semicircles. This guarantees the round rod's footprint
   fits inside the cut at every depth through the material.
2. **Boolean/extrude-cut from the real 3D spar solid**: build the actual
   tilted spar as a swept cylinder in the model, then use it directly as
   the cutting tool against each rib body (combine/subtract), rather than
   pre-computing a 2D hole shape in Python at all. SolidWorks computes
   the exact resulting cut automatically; the tradeoff is this only
   exists inside the SolidWorks model, so it doesn't give a ready-made
   DXF hole shape the way the slot approach does.

Decision deferred until we're testing against real SolidWorks output --
practical fit matters more here than which is "more correct" on paper.
Rib DXF exports, whichever method wins, must come from face export
(right-click flat face -> Export to DXF/DWG), never from a drawing view
with hidden lines on -- a drawing view overlays the far face's hole as
hidden-line geometry, which reads as a second, offset loop bleeding
through the first.

