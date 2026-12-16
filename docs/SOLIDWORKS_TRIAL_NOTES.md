# SolidWorks Trial Notes

Hard-won findings from building the AutoWing wing live in SolidWorks 2025.
Read this before touching `cad/solidworks_api.py` again. It records what was
tried, what failed silently, and what actually works, so nobody has to
rediscover it.

## Environment

- SolidWorks 2025 SP3, revision string `33.3.0` (type library major 33).
- Default part template:
  `C:\ProgramData\SolidWorks\SOLIDWORKS 2025\templates\part.prtdot`
  (also returned by `GetUserPreferenceStringValue(8)`).
- Material database:
  `C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\lang\english\sldmaterials\solidworks materials.sldmat`
  contains materials named `Pine` (matid 73) and `Alumina` (matid 181).
- Python 3.13 with pywin32. The trial runner is `cad/trial_solidworks.py`.
  It saves `AutoWing_trial.SLDPRT` and `AutoWing_trial.STEP` to
  `C:\Users\AKhmad\AppData\Local\Temp\opencode\` and leaves the document
  open in SolidWorks.

## Construction used by the trial build

Nothing is merged. The part holds 11 separate solid bodies:

- Skin: one loft (`Loft1`) between root and tip 3D sketches, semi-transparent.
- Ribs: 8 base extrudes (`Boss-Extrude1` to `Boss-Extrude8`), material Pine.
  Each rib sketch is the airfoil outline plus obround spar slots.
- Spars: 2 lofts (`Loft2`, `Loft3`), material Alumina, each one continuous
  straight cylinder (2 profiles perpendicular to the spar axis).

## COM binding: use early-bound wrappers

Plain late-bound `Dispatch("SldWorks.Application")` loses members against
this COM server (`FirstFeature` raises "Member not found", `GetTitle` is a
property not a method, and several calls silently return None).

What works:

- Generate the module once with makepy from `sldworks.tlb`, or let
  `gencache.EnsureModule("{83A33D31-27C5-11CE-BFD4-00400513BB57}", 0, 33, 0)`
  do it. Major version comes from the registered
  `SldWorks.Application.NN` prog id.
- `EnsureDispatch` fails here ("This COM object can not automate the
  makepy process"). Do not use it.
- Wrap every returned object in its generated class (`ISldWorks`,
  `IModelDoc2`, `ISketchManager`, `IFeatureManager`, `IFeature`,
  `IModelDocExtension`, `IPartDoc`, `IBody2`) via `cls(obj._oleobj_)`.
  Fake objects in unit tests have no `_oleobj_` and pass through unwrapped.
- `GetTitle` and `FeatureByName` are not reliable on the wrapped
  `IModelDoc2` class. Iterate features with `FirstFeature`/`GetNextFeature`
  (wrapped as `IFeature`) to find features by name instead.

## Sketches

- `CreateSpline2` needs a real safearray variant:
  `VARIANT(VT_ARRAY | VT_R8, [...])`. A plain Python list fails silently
  and returns None. This applies to 2D and 3D sketches.
- Always clear the selection (`ClearSelection2(True)`) before
  `Insert3DSketch`. Otherwise SolidWorks reopens the previously selected
  sketch and the new profile lands inside it. Symptom: the second sketch
  never appears in the feature tree.
- Sketch names here are `3DSketch1`, `3DSketch2`, ... with no space.
  Older recordings show `3D Sketch1`. Trust the feature tree, not memory.
- A freshly exited sketch occasionally appears in the feature tree one
  operation late. Detection code rebuilds and retries a few times
  (`_await_new_sketch`, also used for datum planes and bodies).
- Extrude does not work from 3D sketches (returns no feature). Ribs must
  be 2D sketches on datum planes. Loft does work from 3D sketches.
- `CreateCircle` and `CreateCircleByRadius` return None inside 3D
  sketches. Spar profiles are splines through points on the true circle.
- Spline point order matters. A capsule perimeter generated in the wrong
  rotational direction crosses itself (bowtie) and `CreateSpline2`
  returns None. Generate cap points as one continuous perimeter walk
  (see `_slot_points_mm`).

## Datum plane mapping for ribs (this template)

Verified by extruding an asymmetric rectangle and reading the bounding box:

- `Right Plane` is the XZ plane at y=0. This is the rib base plane.
- Sketch local axes on a Right-Plane datum: `u = -global x`, `v = global z`.
- A distance offset from Right Plane moves along **positive global Y**.
- Extrude from such a sketch goes along **positive global Y**.
- `Top Plane` here is the XY plane (normal Z, u = +Y, v = -X) and
  `Front Plane` is YZ (normal X, u = +Y, v = +Z). Do not assume the usual
  naming. Always probe with a bounding box before trusting a plane.

Rib sketches therefore draw section point `(x, y, z)` at local `(-x, z)`.
See `_sketch_spline_data_m`.

## Loft and extrude calls

- `FeatureManager.InsertProtrusionBlend2` takes 18 arguments. The working
  call used here is:
  `(False, False, False, 1.0, 0, 0, 1.0, 1.0, False, False, False,
  0.0, 0.0, 0, Merge, False, False, 0)`.
- **Selection marks for loft profiles are 1 and 1** (and 1 for every
  additional profile). The 0-then-1 marks in older macro recordings fail
  silently: selection reports success, the call returns None, no feature.
- `FeatureManager.FeatureExtrusion2` takes 23 arguments. The working call
  used here is:
  `(True, False, False, 0, 0, DepthMeters, 0.0, False, False, False,
  False, 0.0, 0.0, False, False, False, False, Merge, UseFeatScope,
  True, 0, 0.0, False)`.
- Merge behaviour (checked with a body-count probe):
  `Merge=True` with `UseFeatScope=True` and an empty selection keeps
  separate bodies. `Merge=True` with `UseFeatScope=False` fuses into one
  body. The current design merges nothing (`Merge=False` everywhere), so
  this only matters if merging is ever reintroduced.
- Multi-profile lofts (more than 2 sketches) work with the same call,
  selecting every profile with mark 1.

## Spar path and the slot interference bug (fixed)

First slotted build showed the spars intersecting the ribs. Two causes,
both fixed:

1. **Centerline mismatch (the big one).** The spar loft had only root and
   tip profiles, so its centerline is the straight interpolation between
   end centers. The slots were computed from `spar_center_3d`, the true
   path through twisted, tapered sections. Measured deviation between
   the two paths on the default example (4415/2415, 300/150, sweep 8,
   twist -3): up to **1.97 mm** for the front spar and **1.34 mm** for
   the rear spar at mid-span ribs. With a zero-clearance slot that is a
   guaranteed interference sliver on one side of the slot.
   Fix: loft each spar through circle profiles at every rib station, so
   at the ribs the spar center is exactly the slot center by construction.
2. **Zero clearance.** Slot width equaled spar diameter exactly, so the
   spar touched the slot walls everywhere by construction, and spline
   approximation made it worse. Fix: slot width = spar diameter plus a
   clearance (default **1 mm**, GUI option in the Tolerances tab, note
   says keep it at 1 mm so spars slide in easily). That is 0.5 mm radial
   clearance. Numeric check over all ribs: minimum radial clearance
   0.494 mm.

### Correction: the spar itself must be one straight cylinder

The first fix for the bug above lofted the spar through a profile at
every rib station. That kills the interference, but the spar surface is
then piecewise between stations, which is not how a real spar exists.
A real spar is one continuous straight tube. Current design:

- Spar: two circular profiles in planes **perpendicular to the spar
  axis** at the root and tip centers, lofted into one true cylinder
  (`_cylinder_circle_points_mm`). Congruent circles with the same basis
  orientation loft into a genuine circular cylinder.
- Slots: computed from the same straight axis (`_spar_axis_point` lerp
  between root and tip centers), not from the curved mid-thickness path.
  A cylinder section through a rib plane is an ellipse (semi-major
  `r / cos(theta)`, theta = axis tilt from span, about 5.7 degrees for
  the front spar on the default example, so 3.015 mm vs radius 3 mm).
  The capsule slot around the axis segment contains that ellipse with
  margin: numeric minimum radial clearance **0.485 mm** over all ribs
  at 1 mm hole clearance.
- Lesson: when the spar model changes, recompute the slot centers from
  the spar model actually built. Slots and spar must share one axis
  definition (`spar_axes` in `build_wing_part`).
- GUI verification (2026-12-14): the AutoWing GUI "Send to SolidWorks"
  path built the same wing end to end (worker thread with COM init and
  queued status). All 16 rib-spar pairs again report no interference.
  One lag to expect: immediately after the GUI thread reports success,
  `GetBodies2` can list only some bodies until the next rebuild finishes.
  `ForceRebuild3(False)` then shows all 11 bodies with feature error 0.
  Do not treat a short body list right after a GUI send as a failed build
  without rebuilding and rechecking.

Slot geometry: the slot is a capsule around the segment from
`spar_center_3d` at the rib front face to the same at the back face,
radius `(spar_diameter + clearance) / 2`. A tilted spar needs this shape
because a laser cuts vertical walls; a plain ellipse is only correct at
one depth and binds at others. See `_slot_points_mm` and
`_spar_slot_radius`.

Verification: `IModeler.CheckInterferenceBetweenTwoBodies(rib, spar, False)`
returns a tuple whose first element is the interference flag. On the
fixed build all 16 rib-spar pairs return False. The IModeler comes from
`ISldWorks.GetModeler()`.

## Materials and transparency

- Named materials per body: `IBody2.SetMaterialProperty("Default", db, name)`
  returns 1 (no error) **only if the body is selected first**
  (`body.Select2(False, None)`). Without selection the call still returns
  1 but nothing sticks. This is the nastiest silent failure found.
- Read materials back with `GetMaterialPropertyName("Default")`, which
  returns `(name, database)`. `GetMaterialUserName` stays empty for
  library materials and misled us during debugging.
- Skin transparency: `IFeature.SetMaterialPropertyValues2(values, 2, "")`
  on the skin loft feature (2 = all configurations). Values are
  `[R, G, B, Ambient, Diffuse, Specular, Shininess, Transparency, Emission]`;
  transparency is index 7. Readback confirmed 0.6.
- STEP export: `model.SaveAs3(path, 0, 2)` with a `.STEP` name works.
  `Extension.SaveAs` with by-reference variants fails in pywin32 here
  ("int() argument must be a string... not VARIANT"). Note `SaveAs3`
  option 2 behaves like copy: the document path stays empty afterwards.

## Session hygiene

- Never exit the user's SolidWorks application. Leave the trial document
  open on success; it is the deliverable.
- Close scratch/probe documents in a `finally` block by title
  (`app.CloseDoc(title)` with the typed `GetTitle()`). Failed trial runs
  that raise mid-build will leave a partial document behind; check
  `GetDocuments()` afterwards and close only your own untitled leftovers.
  Documents open before a trial belong to the user. Do not touch them.
- The SolidWorks process may restart between sessions (new PID). Always
  re-list documents instead of assuming titles.

## Failed tries worth remembering

- Late-bound dispatch for everything: `FirstFeature` member-not-found,
  spline lists returning None, `GetTitle` property confusion.
- `gencache.EnsureDispatch`: fails on this COM object. Use `EnsureModule`
  plus manual wrapping.
- Extrude from 3D sketches: no feature, no error message.
- Loft marks 0/1 and every parameter permutation around them: all silent
  None. The marks were the bug, not the parameters.
- Merge with feature scope on and no selection: separate bodies despite
  `Merge=True`.
- Slot spline with bowtie point order: `CreateSpline2` returns None.
- Material assignment without selecting the body: returns success,
  applies nothing.
- Reading material with `GetMaterialUserName`: empty even when a library
  material is correctly assigned.

## GUI bug: tip section missing after resize (fixed)

Symptom: on the Tolerances tab after resizing the window, only the root
section was visible and the tip section was clipped off the right edge
(only its tick labels peeking in). Cause: the custom tolerance-figure
resize handler called `fig.set_size_inches(...)` but never resized the
Tk photo backing the canvas. The figure bitmap stayed sized for the old
widget while the figure layout assumed the new size, so the right
subplot fell outside the visible canvas. Fix: delegate to
`tol_canvas.resize(event)`, which updates figure size and photo size
together, then `tight_layout`. Guard tiny events (hidden tab reports
1x1). Regression test:
`test_tolerance_sections_stay_inside_canvas_after_resize` in
`tests/test_gui.py`. Lesson: never resize a TkAgg figure by hand; always
go through the canvas resize method.

## Timed full builds (2026-12-14)

Three full builds through `build_wing_part` in one SolidWorks session,
timed with `perf_counter` around the build call (save time measured to
file write completion). All feature error codes were 0 after rebuild.

| Run | Inputs | Build | With save | Bodies |
|---|---|---|---|---|
| run1_default_2spar | 4415/2415, 300/150, span 1200, sweep 8, dihedral 3, twist -3, 8 ribs x 3 mm, spars 25/30% and 60% dia 6 | 263.8 s | 273.3 s | 11 |
| run2_rectangular_2spar | 0012/2412, 250/250, span 1000, sweep 0, dihedral 0, twist 0, 6 ribs x 2.5 mm, spars 30% dia 8 and 65% dia 5 | 182.2 s | 190.7 s | 9 |
| run3_tapered_3spar | 4412/2408, 320/160, span 1500, sweep 10, dihedral 4, twist -4, 9 ribs x 3 mm, spars 20/25% dia 5, 45% dia 6, 60% dia 5 | 345.3 s | 357.4 s | 13 |

Files are in `autowing_timed_runs` under the temp opencode folder
(`run1_default_2spar`, `run2_rectangular_2spar`, `run3_tapered_3spar`,
each `.SLDPRT` and `.STEP`). The timed runner itself was a throwaway
script outside the repo; recreate it from this table if needed.
Finished runs 1 and 2 were closed after saving; run 3 was left open.
On run 3, SolidWorks itself reports zero rib-spar interference pairs
and zero spar-spar interference pairs.

Timing lesson: build time scales mostly with feature count (ribs plus
datum/sketch creation). Expect roughly 20 to 30 seconds per rib plus
spar/skin features on this machine. Do not judge a hang from a slow
first minute; watch the per-feature status reports instead.

## Spar-to-spar check in the GUI

The Tolerances tab now also checks spars against each other
in Python (no SolidWorks needed):
`core.calculations.spar_pair_clearances` computes the closest distance
between the two straight spar axes minus the sum of radii. Negative
means overlap. The table gained a "Min spar gap (mm)" column, the
status line names the closest pair, the Summary gained a
"Minimum spar gap" row, and a spar overlap forces an ERROR status
("Spar A intersects Spar B") even when skin clearances pass. The same
5 mm threshold and warning toggle classify small positive gaps as
warnings.

## Optimization: 345 s down to 39 s (2026-12-14)

The first timed builds took 182 to 345 seconds. Profiling the smallest
case showed the geometry calls were never the problem:

- Feature-tree snapshots (`_feature_map` before/after every sketch,
  datum plane, and body) took **170 s of a 224 s build**. Each scan
  walks the whole tree with COM calls and appears to force update work.
- `ForceRebuild3` after every datum plane cost seconds each, growing
  with the tree: quadratic behaviour.
- Body scans before/after every feature for material assignment added
  more seconds, and sketch exits used `UpdateEditRebuild=True`, paying
  a rebuild per sketch.

Fixes, in impact order:

1. **Name tracker instead of snapshots.** Fresh-document names are
   sequential (`SketchN`, `3DSketchN`, `PlaneN`), so `_NameTracker`
   predicts them and each prediction is verified with one cheap
   selection call. Snapshot detection remains only as fallback.
2. **No forced rebuilds during the build.** Datum creation no longer
   rebuilds; sketch entry/exit uses `UpdateEditRebuild=False`; one
   final `ForceRebuild3` at the end (about 6 s on the small case,
   included below).
3. **Batched materials.** Body names come from the returned feature
   (`feature.Name`), assignments are collected and applied with one
   `GetBodies2` scan at the end instead of a scan per body.
4. **UI suppression.** `CommandInProgress=True` on the application and
   `EnableFeatureTree`/`EnableFeatureTreeWindow=False` on the feature
   manager during the build, restored afterwards (and in a `finally`
   for the application flag).

Optimized results, same three inputs, same session method:

| Run | Build | With save | Bodies |
|---|---|---|---|
| run1_default_2spar | 21.3 s | 31.6 s | 11 |
| run2_rectangular_2spar | 17.6 s | 26.6 s | 9 |
| run3_tapered_3spar | 27.2 s | 39.1 s | 13 |

All feature errors 0, materials read back correct (Pine ribs, Alumina
spars, skin transparency 0.6), and run 3 again shows zero rib-spar and
zero spar-spar interference pairs in SolidWorks itself. The remaining
time is mostly the final forced rebuild plus STEP write (about 10 s)
and the per-feature COM calls themselves (about 1 s per rib all-in).
Further speed would need fewer, larger features, not faster calls.

## Stringers GUI (2026-12-15, branch gui_stringer)

- Wood sheet is 3 mm thick (same laser-cut sheet as the ribs). A stringer
  cross-section is a rectangle: thickness by a user length.
- Every stringer has its own settings (no shared global size): per-stringer
  root and tip thickness and length, defaults root 3 x 8 mm and tip
  3 x 4 mm (thickness x length), because a real stringer tapers.
  Drawings and checks select or interpolate per section accordingly.
- Default orientation: the long side lies on the skin (more glue area),
  thickness into the wing. Exception at the sharp nose: the 3 mm side lies on
  the skin and the long side points into the wing.
- The nose stringer is special: one piece dead center on the nose with its
  own checkbox and its own root/tip thickness and length settings, unlike
  the regular rows.
- Tab order is Preview, Stringers, Tolerances, Summary. Everything
  stringer-related lives in the Stringers tab (rolled back: no left-panel
  swap; Airfoil options stay visible on every tab).
- Default regular rows: 20% upper, 25% lower, 50% upper+lower, 80% lower
  only (side still to be decided by the user). Each row edits position %
  chord, upper and lower sides, nose orientation, and its own root/tip
  sizes, and can be added or removed. Rows live in a scrollable list so
  many stringers fit above the drawing.
- Drawings: rectangles in the Tolerances root/tip sections and in the
  Stringers tab section drawing (`viz.plots.stringer_rectangle_3d` and
  `nose_stringer_rectangle_3d`, width along the surface tangent, depth
  along the inward normal), plus dashed lines in the planform. Hidden
  when Show stringers is off.
- Tolerance checks (`core.calculations.stringer_tolerance_check`):
  poke-through when stringer depth exceeds local airfoil thickness at
  root or tip, stringer rectangles intersecting spar circles, and
  stringer rectangles intersecting each other. Any issue is an ERROR in
  the tolerance summary; spar intersections also mark that spar row.
  Per-stringer rows appear in the Tolerances table itself (thickness and
  remaining material at root and tip, minimum spar gap, status), not
  just in the status line.

## Stringers in SolidWorks (2026-12-15)

`build_wing_part(..., stringers=[...])` now builds each stringer side as
one straight square bar, exactly like a square-section spar: two
rectangular profiles perpendicular to the bar axis at the root and tip
centers, lofted into a single prismatic body. Profiles are drawn with
four `CreateLine` segments, not splines. The first version used spline
profiles through rectangle points and came out as a curvy bulged shape;
that was unacceptable and has been replaced. The outer face sits
0.6 mm below the skin surface so the straight bar can never poke
through between the ends.

Ribs get matching notches: the rib outline detours into a rectangular
notch wherever a stringer crosses it (notch sized from the bar section
at both rib faces, expanded by the stringer clearance option, default
1 mm, in the Stringers tab). Without the notches the stringer bodies
simply intersected the rib slabs and could not be assembled. Verify by
SolidWorks interference check: rib-stringer pairs must be zero.
The GUI passes its stringer specs (including nose) when Show stringers
is on, plus the stringer clearance value.

Material speed tradeoff, measured: assigning a named material per body
costs about 1.1 s per body on a 19-body document (21 s batch measured,
with selection, without selection, with feature tree off, and with
CommandInProgress on; the cost is a per-feature recompute inside
SolidWorks). Part-level material assignment is one fast call (0.13 s)
but does not propagate to per-body readback. Current build therefore
sets the part material to Pine once and assigns Alumina per spar body
only. Wood bodies carry no per-body material override. If per-body
named materials on every wood body are ever required again, expect
roughly +1 s per body on top of geometry time.

Timed runs with 8 stringer bodies (nose plus regulars, per-stringer
sizes) on the default wing, square-bar version: builds measured
22.9 s, 25.6 s, 30.6 s, 33.4 s, and 33.7 s across repetitions on this
long-running SolidWorks session (CSV `total_s` includes post-build
checks, `build_s` is the build call only), 19 bodies total, all feature
errors 0, spar materials Alumina, and zero interference pairs of every
kind in SolidWorks (rib-spar, rib-stringer, spar-spar, stringer-stringer,
and stringer-spar). An earlier spline-profile version took 42.9 s build
because per-body named materials on all 19 bodies cost about 20 s;
see the material tradeoff above. Timing rows are appended by
`cad/timed_runs.py` to `docs/timing_results.csv` for later graphs.

Final stringer construction (supersedes the notch paragraph above):
ribs keep the clean original outline (airfoil spline plus spar slots),
and stringer pockets are cut through the finished rib bodies with
expanded square-bar loft cuts built while only ribs exist (skin is
built last, so the unscoped cut cannot touch it). Stringer outer faces
are tangent to the skin surface (zero sinking offset; the earlier
0.6 mm sink risked skin fit problems). Tolerances are split in the GUI:
side tolerance (added half each side of the width) and lower tolerance
(added full downward, nothing upward), both default 1 mm, and the
tolerance calculations use the expanded rectangles so changing them
changes the numbers and table rows. Cut bars extend 5 mm past both
ends and sit 1 mm proud of the surface so end ribs pocket cleanly
without fragments. Builds are watched live in a locked isometric view
(window visible): the build re-applies the isometric named view with a
forced redraw between phases (ribs, pockets, spars, stringers, skin)
while the fast-suppressed phases run in between, and a mid-build
screenshot verified the Isometric label with the wing visibly in
progress. An earlier watched run measured 36.7 s build versus 30.6 s
best with the window hidden; the verified mid-build run measured
16.6 s build (fresh session, same watched behavior).

Sub-30 s floor, measured: the loft-cut architecture needs 46 sketches
and 27 features (ribs, cuts, spars, bars, skin) plus template load
(2.5 s) and the material tail (about 2.5 s). At the measured
0.35 to 0.45 s per sketch/feature operation on this machine that is
about 33 s typical, 30.6 s best. Alternatives tested and rejected with
probes: scoped cut lofts fail in every selection-mark combination;
contour-selected shared profile sketches (one sketch holding both the
exact and expanded rectangles) are accepted by selection but the loft
still returns no feature on SW 2025; extrude-from-3D-sketch fails;
offset extrudes work (start type 3) and removed the datum planes.
Relaxing the loft-cut requirement (notches in the rib sketch, previous
approach) measured 25.6 s. Within the loft-cut architecture plus
named spar materials, reliably beating 30 s on the long-running
session above was not achievable in repeated measurement, although
one fresh-session run measured 16.6 s, so session state matters more
than the architecture floor alone.

Two bugs found by measuring the first square-bar build (body bounding
boxes): (1) line profiles were drawn in millimetres instead of metres,
making stringer bodies about 600 m long, invisible to the interference
check because they sat far away from the wing; always convert at the
SketchManager boundary and sanity-check body boxes after a build.
(2) The nose notch was bridged by the outline spline at the leading
edge, so the nose bar interfered with every rib. Fixed by removing
surface points inside the notch depth from both walks and joining the
walks with the nose detour.

## Remaining work

- Physical fit test: cut one rib with the 1 mm slot and slide a real spar
  sample through it. This decides slot vs boolean-cut for good.
- GUI "Send to SolidWorks" end-to-end test on SW 2025.
- Rib DXF export from flat faces only (right-click face -> Export to
  DXF/DWG). Never from a drawing view with hidden lines: front and back
  slot loops offset from each other and read as a ghost loop.
