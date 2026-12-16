# Construction method

How the SolidWorks part is built. The short version is in the README;
this file keeps the detail.

## Ribs, skin and spars

- Ribs: each rib is its own base extrude. The airfoil sketch sits on a
  datum plane at the rib station and is extruded by the rib thickness.
  Ribs are not cut from a single skin loft. A loft-then-cut would make
  each rib depend on the whole skin surface, which gets in the way as
  soon as you want stringer pockets or a control-surface cutout in one
  specific rib. Individual extrudes keep each rib editable on its own
  in the feature tree. Material: pine.
- Skin: still a loft, root to tip in a single feature, for the outer
  aero surface only. Ribs sit inside it and the skin is not cut. The
  skin is semi-transparent while the design is being developed.
- Spars: one continuous straight cylinder per spar, lofted between two
  circular profiles in planes perpendicular to the spar axis at the
  root and tip centers. Material: alumina. Nothing is merged: skin,
  ribs, spars and stringers stay separate solid bodies.

How stringers are built is in the Status file (`docs/STATUS.md`).

## Spar hole shape

A round spar rarely passes through a rib's flat face perpendicular to
it. Sweep, taper and root/tip-varying spar position all tilt the spar
relative to the rib plane. Two candidate hole shapes:

1. Slot (obround) cut, implemented in the trial build. A laser or CNC
   cuts straight through with vertical walls and no chamfer, so a plain
   ellipse sized for one exact depth will bind against the rod at other
   depths. The fix is an obround slot: width = spar diameter plus a
   hole clearance (1 mm by default, settable in the Tolerances tab;
   keep it at 1 mm so spars slide in easily), elongated along the
   direction the spar axis drifts between the rib's front face and back
   face (length = offset between the axis points at those faces), capped
   with semicircles. The round rod's footprint then fits inside the cut
   at every depth through the material. The slot is part of the rib
   sketch, so the DXF profile and the 3D hole are the same shape. The
   spar is one continuous straight cylinder and the slots are centered
   on that same straight axis. Details in
   `docs/SOLIDWORKS_TRIAL_NOTES.md`.
2. Boolean or extrude cut from the real 3D spar solid. Build the actual
   tilted spar as a swept cylinder in the model, then use it directly
   as the cutting tool against each rib body (combine/subtract).
   SolidWorks computes the exact resulting cut. The tradeoff is slanted
   hole walls that a laser cannot cut, so it does not give a flat DXF
   hole shape the way the slot does.

The slot is the current default. It gets confirmed or replaced by a
physical fit test with a cut rib and a real spar sample.

Rib DXF exports, whichever method wins, must come from face export
(right-click flat face, Export to DXF/DWG), never from a drawing view
with hidden lines on. A drawing view overlays the far face's hole as
hidden-line geometry, which reads as a second, offset loop bleeding
through the first.
