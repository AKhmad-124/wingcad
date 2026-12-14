# AutoWing

Interactive NACA wing-structure generator: Python (with a live matplotlib
preview) driving SolidWorks to build the 3D solid, ribs, and spars.

## Status

- Done: NACA 4 & 5 digit airfoil generation (`core/naca.py`) — unit tested
- Done: Root/tip airfoil blending for aerodynamic twist (`blend_airfoils`) —
  different NACA codes at root and tip interpolate shape across the span
- Done: Wing planform geometry: span, taper, sweep, dihedral, geometric twist (`core/geometry.py`)
- Done: Circular spars: uniform (fixed % chord) or root/tip-varying (e.g. front
  spar 25% at root sweeping to 30% at tip), each with its own diameter (`core/structure.py`)
- Done: Rib count drives both the rib layout *and* how many cross-section
  sketches the 3D preview draws (matches how the SolidWorks part will
  actually be built: one loft, one sketch per rib)
- Done: Live preview plots: root-vs-tip airfoil comparison, planform w/ ribs +
  spar circles, 3D wing with a spar visibility toggle (`viz/plots.py`)
- Done: Interactive Tkinter app: root/tip airfoil fields, dynamic add/remove
  spar rows (each with a Uniform checkbox), rib controls, live preview (`gui/app.py`)
- In progress: SolidWorks automation (`cad/solidworks_api.py`) — connection + 3D sketch
  scaffolding is in place; the actual **Loft** (root+tip sections only — a
  loft is one feature) and rib/spar **cut-extrude** feature calls are
  stubbed with TODOs — those COM call signatures need to be confirmed
  against your installed SolidWorks version using the Macro Recorder
  (Tools > Macro > Record) before they're wired in for real
- Planned: `.exe` packaging via PyInstaller — script is ready (`build_exe.bat`),
  needs to be run on a Windows machine with SolidWorks + pywin32 installed

## Project layout

```
wingcad/
  core/
    naca.py        NACA 4/5-digit coordinate generator (no plotting/CAD deps)
    geometry.py     Spanwise wing stations: chord, twist, sweep, dihedral
    structure.py    Rib and spar layout
  viz/
    plots.py        matplotlib preview drawing functions
  cad/
    solidworks_api.py  SolidWorks COM automation (Windows + SolidWorks only)
  gui/
    app.py          Tkinter app: parameter form + live preview + "Send to SolidWorks"
  tests/
    test_core.py     pytest unit tests for the math (run on any OS)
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
runs fully — the "Send to SolidWorks" button is just disabled, so you can
develop/tune the geometry and preview anywhere.

## Running tests

```
pip install pytest
pytest tests/ -v
```

## Building the .exe

On a Windows machine with SolidWorks + pywin32 set up:

```
build_exe.bat
```

Output: `dist\AutoWing.exe` — a standalone executable, no Python install
required for the end user.

## Next steps to finish the SolidWorks layer

1. Open SolidWorks, `Tools > Macro > Record`, manually build one wing
   station's 3D sketch + a two-section loft + one rib cut, stop recording,
   and read the generated VBA — that gives the exact method names/argument
   order for your SolidWorks version.
2. Port those calls into `build_wing_part()` in `cad/solidworks_api.py`,
   replacing the `# TODO` blocks.
3. Re-run with a real SolidWorks instance and iterate.

### Construction method (decided)

- **Ribs**: each rib is its own base-extrude (sketch airfoil at that
  station -> extrude by `rib_thickness`), not cut from a single loft.
  A loft-then-cut makes each rib geometrically dependent on the whole
  skin surface, which is a pain the moment you want to add stringer
  notches or a control-surface cutout to one specific rib. Individual
  extrudes = each rib is a standalone body you can sketch on / cut /
  pattern / suppress independently.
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

