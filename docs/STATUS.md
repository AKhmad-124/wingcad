# Status

What is done, in the order it was built. The README has the short
version. Construction detail is in `docs/CONSTRUCTION.md`, and the
SolidWorks API findings are in `docs/SOLIDWORKS_TRIAL_NOTES.md`.

## Done

- NACA 4 and 5 digit airfoil generation in `core/naca.py`, unit tested.
- Root and tip airfoil blending (`blend_airfoils`): different NACA
  codes at root and tip interpolate shape across the span.
- Wing planform geometry in `core/geometry.py`: span, taper, sweep,
  dihedral and geometric twist.
- Circular spars in `core/structure.py`: uniform (fixed % chord) or
  root/tip-varying (for example front spar 25% at root sweeping to 30%
  at tip), each with its own diameter.
- Rib count drives the rib layout and the number of cross-section
  sketches in the 3D preview. In the SolidWorks build each rib is one
  base extrude (see `docs/CONSTRUCTION.md`).
- Live preview plots in `viz/plots.py`: root vs tip airfoil comparison,
  planform with ribs and spar paths, and a 3D wing with a spar
  visibility toggle.
- Spars are centered on the local mid-thickness line, not the straight
  chord line, so they sit centered in cambered sections.
- Tkinter app (`gui/app.py`): root/tip airfoil fields, dynamic spar
  rows that can be added and removed (each with a Uniform checkbox),
  rib controls and a live preview.
- Taper-ratio mode: enter the root chord and the tip/root ratio and
  the tip chord fills in automatically (the tip field is disabled
  while taper mode is on).
- Tolerances tab: root/tip section drawings with centered spars,
  per-spar thickness and clearance, a 5 mm minimum clearance with an
  on/off warning toggle (warnings only, errors always show), red
  errors for spars that intersect the skin, and a spar-to-spar check
  (minimum gap column, overlap is an error).
- Summary tab: span, area, aspect ratio, mean chord, planform angles,
  rib spacing, spar count and an overall tolerance status.
- Stringers tab (before Tolerances): its own section drawing, a special
  nose stringer dead center on the nose with its own settings,
  per-stringer chord position, upper/lower sides and individual
  root/tip thickness and length (defaults root 3 x 8 mm, tip 3 x 4 mm),
  plus a show/hide checkbox. Side and lower tolerances (both default
  1 mm) expand the cut pocket only: half the side tolerance on each
  side, full lower tolerance downward, nothing upward. Stringers draw
  as rectangles in the section views and as dashed lines in the
  planform, appear as rows in the tolerance table, and the checks cover
  stringer poke-through and stringer/spar intersections. The
  SolidWorks build also creates the stringers as separate unmerged
  square bars (like square spars), outer face tangent to the skin,
  seated in pockets cut through the plain rib bodies with expanded
  loft cuts. Materials: part-level Pine for the wood bodies, Alumina
  per spar. A default wing with 8 stringers built in 16.6 to 40.0 s
  across repetitions with zero interference (see Timing below and the
  timing floor discussion in `docs/SOLIDWORKS_TRIAL_NOTES.md`).
- 3D preview uses a fixed 5x thickness vertical scale, and a reset
  button restores the original isometric view.
- Builds run watched in a locked isometric view: the view is
  re-applied with a forced redraw between build phases, verified by a
  mid-build screenshot.
- SolidWorks automation (`cad/solidworks_api.py`) builds the wing in
  SolidWorks 2025 with nothing merged: a semi-transparent skin loft
  between root and tip 3D sketches, one base-extruded pine rib per
  station with obround spar slots in the rib sketch (spar diameter
  plus 1 mm clearance by default, settable in the Tolerances tab), and
  one continuous-cylinder alumina spar per spar. The default wing
  without stringers is 11 separate solid bodies with zero rib-spar
  interference. Verified live with `python cad/trial_solidworks.py`
  (SolidWorks revision 33.3.0, bounding box 300 x 600 x 58 mm for the
  default example, materials and interference read back from the saved
  part).

Planned: `.exe` packaging with PyInstaller. The script is ready
(`build_exe.bat`) and needs a run on a Windows machine with SolidWorks
and pywin32 installed.

## Branches

Checked with `git branch --merged main` on 16 December 2026:

- `main` is at `3ca1d5b`.
- `solidworks_trial` is merged into `main`. Both branches point at the
  same commit, `3ca1d5b`.
- `gui_stringer` is not merged into `main`. Its tip (`8bd185f`) is an
  ancestor of the current branch `stringer_cad`, so the stringer work
  lives on `stringer_cad` today. `stringer_cad` is not merged into
  `main` either.
- `experimental` is a separate branch (`8c04871`) and is not merged
  into `main`.

## Tests

229 tests pass (`python -m pytest tests/ -q`, run 16 December 2026):
204 core/viz/CAD helpers and 25 GUI.

Coverage highlights:

- Airfoil codes 0012, 0008, 2412, 2408, 2415, 4412, 4415 and 23012
- Chords 25-400 mm; spans 400-1200 mm, with full span up to 2000 mm in
  the symmetric cases
- Taper ratios 0.25-1.5, sweep 0-8 deg, dihedral 0-8 deg, twist -5 to
  +4 deg
- Spar diameters 4-9.5 mm in geometry tests, plus 1-1000 mm validation
  cases
- Clearance thresholds 0-100 mm, rib counts 1-8 and the invalid-input
  paths
- CAD wiring (spline point data, loft selection, sketch creation)
  tested headlessly with fake COM objects; the live SolidWorks 2025
  trial build in `cad/trial_solidworks.py` covers the real COM calls

## Timing graphs

All timings below were measured on the test machine (Akhmad's PC,
checked 16 December 2026):

- OS: Windows 11 Pro, version 10.0.26200
- CPU: Intel Core i7-9850H @ 2.60 GHz
- RAM: 31.3 GB (32 GB installed)
- GPU: NVIDIA Quadro RTX 3000, driver 32.0.15.9595, and Intel UHD
  Graphics 630, driver 31.0.101.2140. Screen resolution 1920 x 1080.
- Python 3.13.7
- SolidWorks 2025 SP3, revision 33.3.0

![First three timed full builds, first version vs optimised version](preview/timing-early-builds.png)

The first three full builds ran on the first version of the build code
(the old algorithm, 14 December 2026) and took 263.8 s, 182.2 s and
345.3 s, a mean of 263.8 s. After the optimisation work (no mid-build
feature-tree snapshots, batched material assignment, UI suppression
during the build) the same inputs on the same machine took 21.3 s,
17.6 s and 27.2 s, a mean of 22.0 s. That is 91.9%, 90.3% and 92.1%
less time per run, and 91.6% less on the mean. Tables and method are
in `docs/SOLIDWORKS_TRIAL_NOTES.md`.

![Timed repetitions of the default wing with 8 stringers](preview/timing-stringers8.png)

Sixteen timed repetitions of the default wing with 8 stringers, from
`docs/timing_results.csv`. Build times: mean 31.7 s, median 33.0 s,
fastest 16.6 s, slowest 40.0 s. Four of the 16 runs were under 30 s
(green bars) and all 16 were under 45 s. The spread is mostly session
state, which the trial notes discuss.
