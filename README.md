# AutoWing
AutoWing is a desktop app for designing the structure of a wooden wing. You enter NACA airfoil codes and dimensions (span, chords, sweep, dihedral, twist, ribs and spars), and it draws the wing live, checks the clearances for spars and stringers, and can build the part in SolidWorks 2025 with the skin, ribs, spars and stringers as separate solid bodies, nothing merged. Licensed under the Apache License, Version 2.0; see `LICENSE` and `NOTICE`.

## Preview
![SolidWorks 2025 build: tapered wing with transparent skin, pine ribs, and two alumina spars](docs/preview/solidworks-wing.png)

The wing built in SolidWorks 2025, isometric view with planes hidden: semi-transparent skin loft over pine rib extrudes, two continuous alumina spars through the slotted ribs. This image is exported from the SolidWorks graphics view, not a desktop capture.

![AutoWing app, Preview tab](docs/preview/app-preview.png)

The Preview tab shows the root/tip airfoil comparison, the planform with ribs and spar paths, and the 3D wing. The 3D view keeps a fixed 5x thickness scale on the vertical axis so dihedral does not flatten the drawing.

![AutoWing app, Stringers tab](docs/preview/app-stringers.png)

The Stringers tab holds everything stringer related: per-stringer root and tip sizes, the nose stringer settings, side and lower tolerances with an expansion diagram (half the side tolerance each side, full lower tolerance down, nothing upward), and the section drawing with stringers.

![AutoWing app, Tolerances tab](docs/preview/app-tolerances.png)

The Tolerances tab draws the root and tip sections with each spar centered on the mid-thickness line, followed by the clearance table. Warning and error states color the table text only, not the row. App screenshots are captured from the running app.

## Running it
```
pip install -r requirements.txt
python main.py
```

The app needs a desktop session to open its window. Without SolidWorks installed (or on Linux or Mac) the app still runs and previews normally; only the Send to SolidWorks button is disabled. The `cad/` folder is the only part that needs Windows and a SolidWorks installation.

### Running tests
```
pip install pytest
python -m pytest tests/ -q
```

The suite currently has 229 tests: 204 core/viz/CAD helpers and 25 GUI tests. What the tests cover is listed in `docs/STATUS.md`.

### Building the .exe
```
build_exe.bat
```

Run this on a Windows machine with SolidWorks and pywin32 installed. Output is `dist\AutoWing.exe`. The script is ready but the exe has not been packaged yet.

## Tolerance checks
Clearance is the material left on each side of a circular spar:

```
clearance = (local airfoil thickness - spar diameter) / 2
```

- OK means clearance is at or above the minimum tolerance.
- Warning (yellow text) means the spar fits, but one or more clearances are below the minimum.
- Error (red text) means clearance is zero or negative, so the spar intersects the skin.
- The warning toggle only hides yellow warnings. Errors always show.

Default example (root chord 300 mm, tip chord 150 mm, threshold 5 mm):

| Spar | Root thickness | Root clearance | Tip thickness | Tip clearance | Status |
|---|---|---|---|---|---|
| Spar 1 (25% / 30%) | 44.67 mm | 19.33 mm | 22.51 mm | 8.25 mm | OK |
| Spar 2 (60% / 60%) | 34.13 mm | 14.07 mm | 17.05 mm | 5.53 mm | OK |

Akhmad's note: 5 mm is the practical minimum clearance. From experience, anything above this is easy to fit and assemble.

## Project layout
```
core/     NACA airfoils, wing stations, spar/rib layout, clearance checks
viz/      matplotlib preview plots
cad/      SolidWorks COM automation (Windows and SolidWorks only)
gui/      Tkinter app and widgets
docs/     status, construction notes, trial notes, screenshots
tests/    pytest suite: core, features, GUI, CAD helpers
main.py   entry point
requirements.txt
build_exe.bat
```

Layers depend downwards only (gui, then viz and cad, then core), so `core/` and `viz/` can be developed and tested on any machine. Only `cad/` needs Windows with SolidWorks.

## Status
- NACA 4 and 5 digit airfoils, with root/tip blending for twist, planform geometry (span, taper including taper-ratio mode, sweep, dihedral, twist) and circular spars, uniform or varying root to tip, centered on the mid-thickness line.
- Preview, Stringers, Tolerances and Summary tabs with live drawings and clearance checks for spars (including spar-to-spar gaps) and stringers (poke-through and intersections).
- A SolidWorks 2025 build with nothing merged: skin loft, pine ribs with obround spar slots, continuous alumina spars and square-bar stringers seated in loft-cut rib pockets, watched live in a locked isometric view. Construction detail is in `docs/CONSTRUCTION.md`.

The full done list, test coverage and branch state are in `docs/STATUS.md`. In short: `solidworks_trial` is merged into `main`, `gui_stringer` is not merged into `main`, and current work is on `stringer_cad`.

![Timed repetitions of the default wing with 8 stringers](docs/preview/timing-stringers8.png)

Build times for the default wing with 8 stringers, 16 runs on the test machine: mean 31.7 s, median 33.0 s, fastest 16.6 s, slowest 40.0 s, with 4 runs under 30 s and all 16 under 45 s. The raw data is in `docs/timing_results.csv`. Machine specs, the first version builds (182 to 345 s) and the 91.6% optimisation are in `docs/STATUS.md`.

![First three timed builds, first version vs optimised version](docs/preview/timing-early-builds.png)

The first three builds on the same machine: first version (old algorithm) mean 263.8 s, optimised version mean 22.0 s, which is 91.6% less time. Per-run numbers are in `docs/STATUS.md`.

## Next steps
1. Add rib DXF export from the flat rib faces (never from a drawing view with hidden lines; see `docs/CONSTRUCTION.md`).
2. Holding jig
3. Tolerance outline

## Future work
- Profiles and default wings
- Project files for loading and saving
- User diagnostics (resolution, GPU, CPU, runtime, SolidWorks version, other software and hardware)
- User benchmarks
- User problems and surveys
- LinkedIn post
- Rectangular spars and circle spar hole
- Maybe ailerons
- Individual rib location
- sup final length
- Rib intersection in GUI
- Airfoils other than NACA
- Skin as a real skin, not a filled loft
- Weight of materials for calculations
- DXF-ready file

## Help me test it
I am collecting hardware info, benchmark results, bug reports and feature requests through a Google Form: https://docs.google.com/forms/d/e/1FAIpQLScJSi7iifHGC1MLp9N3VQ4Hkc1qHAZyd3jIYw6c_zF2w7Z_zg/viewform

An in-app "Wanna help??" button is planned. It will run 5 test runs and prepare the report for you. For now, please run the commands below by hand and paste the output into the form, in this order: operating system, CPU, RAM, GPU and driver, screen resolution, Python version, then `pip freeze` output. Skip anything that does not apply to you.

### Windows (PowerShell)
```
(Get-CimInstance Win32_OperatingSystem).Caption
(Get-CimInstance Win32_Processor).Name
[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)
Get-CimInstance Win32_VideoController | Format-List Name, DriverVersion, CurrentHorizontalResolution, CurrentVerticalResolution
python --version
python -m pip freeze
```

### Linux
```
cat /etc/os-release | head -1; lscpu | grep "Model name"
free -h | head -2; lspci -k | grep -A2 -i vga
xrandr --current | grep -m1 '\*'
python3 --version; python3 -m pip freeze
```

### Mac
```
sw_vers; sysctl -n machdep.cpu.brand_string
sysctl -n hw.memsize
system_profiler SPDisplaysDataType | grep -E 'Chipset|Resolution|VRAM|Metal'
python3 --version; python3 -m pip freeze
```

On the Mac, `hw.memsize` is in bytes. To find your SolidWorks version, open SolidWorks and use the Help menu, then About SOLIDWORKS. It shows the year and service pack (this machine runs SolidWorks 2025 SP3, revision 33.3.0).

## Thank you

Thank you to everyone who downloads AutoWing, tries it on their own machine, and sends back hardware info, benchmark results, bug reports and feature ideas. Every reply helps make the next version better, and I really appreciate the time it takes to run the tests and write it all up.

## Star this repo

If AutoWing is useful to you, please star it on GitHub: https://github.com/AKhmad-124/wingcad
