"""
Render the preview images used in the README.

Run from the project root (the folder containing core/, viz/, gui/):

    python docs/generate_previews.py
"""
from pathlib import Path
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.geometry import WingGeometry, WingParams
from core.structure import Spar, StructureLayout, StructureParams
from viz.plots import plot_planform, plot_root_tip_comparison, plot_wing_3d

OUT_DIR = Path(__file__).resolve().parent / "preview"

WING = WingParams(
    naca_root="4415",
    naca_tip="2408",
    root_chord=300.0,
    tip_chord=150.0,
    span=1200.0,
    sweep_deg=8.0,
    dihedral_deg=3.0,
    twist_deg=-3.0,
)
STRUCTURE = StructureParams(
    spars=[Spar(0.25, 0.30, 6.0), Spar(0.60, 0.60, 6.0)],
    rib_count=8,
    rib_thickness=3.0,
)

SPAR_COLORS = ["#d1242f", "#8250df", "#1a7f37", "#bf8700"]


def build_scene() -> tuple[WingGeometry, StructureLayout]:
    geometry = WingGeometry(WING)
    layout = StructureLayout(STRUCTURE, geometry.p.semi_span())
    return geometry, layout


def save(fig, name: str):
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / name
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"wrote {path}")


def make_combined(geometry, layout):
    fig = plt.figure(figsize=(11, 7))
    ax_compare = fig.add_subplot(221)
    ax_planform = fig.add_subplot(223)
    ax_3d = fig.add_subplot(122, projection="3d")

    plot_root_tip_comparison(ax_compare, geometry.root_airfoil, geometry.tip_airfoil)
    plot_planform(ax_planform, geometry, layout)
    plot_wing_3d(ax_3d, geometry, layout)
    ax_3d.view_init(elev=30, azim=-60)
    fig.tight_layout()
    save(fig, "preview.png")


def make_airfoils(geometry):
    fig, ax = plt.subplots(figsize=(7, 3.6))
    plot_root_tip_comparison(ax, geometry.root_airfoil, geometry.tip_airfoil)
    fig.tight_layout()
    save(fig, "airfoils.png")


def _draw_section(ax, geometry, layout, y: float, title: str):
    station = geometry.station_at(y)
    pts = station.points_3d

    ax.plot(pts[:, 0], pts[:, 2], color="#1f6feb", linewidth=1.5)
    ax.fill(pts[:, 0], pts[:, 2], color="#1f6feb", alpha=0.10)

    for i, spar in enumerate(layout.p.spars):
        color = SPAR_COLORS[i % len(SPAR_COLORS)]
        frac = layout.spar_fraction_at(spar, y)
        ring = geometry.spar_circle_3d(frac, y, spar.diameter)
        ax.plot(ring[:, 0], ring[:, 2], color=color, linewidth=1.4)
        ax.fill(ring[:, 0], ring[:, 2], color=color, alpha=0.2)
        center = geometry.spar_center_3d(frac, y)
        ax.plot(center[0], center[2], marker="+", color=color, markersize=7)

    ax.set_aspect("equal")
    ax.set_xlabel("chord (mm)")
    ax.set_ylabel("z (mm)")
    ax.set_title(title, fontsize=10)
    ax.grid(True, alpha=0.2)


def make_section(geometry, layout):
    fig, axes = plt.subplots(2, 1, figsize=(8, 4.6))
    _draw_section(axes[0], geometry, layout, 0.0, "Root section (NACA 4415)")
    _draw_section(axes[1], geometry, layout, geometry.p.semi_span(),
                  "Tip section (NACA 2408)")
    fig.tight_layout()
    save(fig, "section.png")


def make_planform(geometry, layout):
    fig, ax = plt.subplots(figsize=(7, 4.4))
    plot_planform(ax, geometry, layout)
    fig.tight_layout()
    save(fig, "planform.png")


def make_wing_3d(geometry, layout):
    fig = plt.figure(figsize=(7, 5))
    ax = fig.add_subplot(111, projection="3d")
    plot_wing_3d(ax, geometry, layout)
    ax.view_init(elev=30, azim=-60)
    fig.tight_layout()
    save(fig, "wing_3d.png")


def main():
    geometry, layout = build_scene()
    make_combined(geometry, layout)
    make_airfoils(geometry)
    make_section(geometry, layout)
    make_planform(geometry, layout)
    make_wing_3d(geometry, layout)


if __name__ == "__main__":
    main()
