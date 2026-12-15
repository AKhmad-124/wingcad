import math

import numpy as np
import pytest
from matplotlib.figure import Figure

from core.calculations import (
    ClearanceStatus,
    SparClearance,
    aspect_ratio,
    clearance_status,
    mean_chord,
    resolve_chords,
    spar_pair_clearances,
    stringer_tolerance_issues,
    taper_ratio,
    wing_area,
)
from core.geometry import WingGeometry, WingParams
from core.naca import blend_airfoils, generate, midline_at, surface_split
from core.structure import Spar, StructureLayout, StructureParams
from viz.plots import (
    Z_THICKNESS_SCALE,
    nose_stringer_rectangle_3d,
    plot_spar_section,
    plot_wing_3d,
    stringer_rectangle_3d,
)


# ---------- mid-thickness and spar centering ----------


@pytest.mark.parametrize("code", ["0012", "2412", "4415", "23012"])
@pytest.mark.parametrize("x_frac", [0.10, 0.25, 0.45, 0.70])
def test_midline_is_between_upper_and_lower_surfaces(code, x_frac):
    airfoil = generate(code)
    (ux, uy), (lx, ly) = surface_split(airfoil)

    upper = np.interp(x_frac, ux, uy)
    lower = np.interp(x_frac, lx, ly)

    assert midline_at(airfoil, x_frac) == pytest.approx((upper + lower) / 2.0)


def test_midline_of_symmetric_airfoil_is_zero():
    airfoil = generate("0012")
    for x_frac in (0.1, 0.25, 0.5, 0.75):
        assert midline_at(airfoil, x_frac) == pytest.approx(0.0, abs=1e-12)


@pytest.mark.parametrize("frac", [0.0, 0.25, 0.5, 1.0])
def test_midline_of_blended_section(frac):
    root = generate("4415")
    tip = generate("2408")
    blended = blend_airfoils(root, tip, frac)
    (ux, uy), (lx, ly) = surface_split(blended)

    for x_frac in (0.15, 0.3, 0.6):
        upper = np.interp(x_frac, ux, uy)
        lower = np.interp(x_frac, lx, ly)
        assert midline_at(blended, x_frac) == pytest.approx((upper + lower) / 2.0)


@pytest.mark.parametrize("code", ["0012", "2412", "4415", "23012"])
@pytest.mark.parametrize("x_frac", [0.12, 0.25, 0.45, 0.70])
def test_spar_center_is_mid_thickness_at_root(code, x_frac):
    params = WingParams(
        naca_root=code,
        naca_tip=code,
        root_chord=300.0,
        tip_chord=300.0,
        span=1000.0,
        sweep_deg=0.0,
        dihedral_deg=0.0,
        twist_deg=0.0,
    )
    geometry = WingGeometry(params)
    center = geometry.spar_center_3d(x_frac, 0.0)

    (ux, uy), (lx, ly) = surface_split(geometry.root_airfoil)
    upper = np.interp(x_frac, ux, uy)
    lower = np.interp(x_frac, lx, ly)

    assert center[0] == pytest.approx(x_frac * 300.0)
    assert center[1] == pytest.approx(0.0)
    assert center[2] == pytest.approx((upper + lower) / 2.0 * 300.0)


@pytest.mark.parametrize("root_code,tip_code", [("4415", "2408"), ("0012", "0012")])
@pytest.mark.parametrize("x_frac", [0.2, 0.35, 0.55])
def test_spar_center_uses_blended_tip_section(root_code, tip_code, x_frac):
    params = WingParams(
        naca_root=root_code,
        naca_tip=tip_code,
        root_chord=300.0,
        tip_chord=150.0,
        span=1000.0,
        sweep_deg=0.0,
        dihedral_deg=0.0,
        twist_deg=0.0,
    )
    geometry = WingGeometry(params)
    y = geometry.p.semi_span()
    center = geometry.spar_center_3d(x_frac, y)

    section = geometry.station_at(y).airfoil
    (ux, uy), (lx, ly) = surface_split(section)
    x_abs = x_frac * 150.0
    upper = np.interp(x_abs, ux, uy)
    lower = np.interp(x_abs, lx, ly)

    assert center[0] == pytest.approx(x_abs)
    assert center[1] == pytest.approx(y)
    assert center[2] == pytest.approx((upper + lower) / 2.0)


@pytest.mark.parametrize("diameter", [4.0, 6.0, 9.5])
@pytest.mark.parametrize("n", [8, 24, 64])
def test_spar_ring_is_round_and_centered(diameter, n):
    geometry = WingGeometry(WingParams())
    center = geometry.spar_center_3d(0.25, 250.0)
    ring = geometry.spar_circle_3d(0.25, 250.0, diameter, n)

    # The ring repeats its first point at 2*pi to close the loop, so drop the
    # duplicate before averaging.
    assert np.allclose(ring[:-1].mean(axis=0), center, atol=1e-9)
    radii = np.linalg.norm(ring - center, axis=1)
    assert np.allclose(radii, diameter / 2.0, atol=1e-9)


@pytest.mark.parametrize("twist", [-5.0, 0.0, 4.0])
@pytest.mark.parametrize("sweep", [0.0, 8.0])
@pytest.mark.parametrize("dihedral", [0.0, 3.0])
@pytest.mark.parametrize("span_frac", [0.0, 0.4, 1.0])
def test_spar_ring_stays_centered_under_twist_sweep_and_dihedral(
    twist, sweep, dihedral, span_frac
):
    params = WingParams(
        twist_deg=twist,
        sweep_deg=sweep,
        dihedral_deg=dihedral,
        span=1000.0,
    )
    geometry = WingGeometry(params)
    y = geometry.p.semi_span() * span_frac
    center = geometry.spar_center_3d(0.3, y)
    ring = geometry.spar_circle_3d(0.3, y, 6.0, 16)

    assert np.allclose(ring[:-1].mean(axis=0), center, atol=1e-9)
    radii = np.linalg.norm(ring - center, axis=1)
    assert np.allclose(radii, 3.0, atol=1e-9)


# ---------- taper / chord resolution ----------


@pytest.mark.parametrize(
    "root_chord,tip_chord,use_taper,ratio,expected",
    [
        (300.0, 150.0, False, 0.5, (300.0, 150.0)),
        (300.0, 999.0, True, 0.5, (300.0, 150.0)),
        (300.0, 999.0, True, 0.4, (300.0, 120.0)),
        (200.0, 100.0, False, 0.9, (200.0, 100.0)),
        (100.0, 50.0, True, 1.0, (100.0, 100.0)),
        (100.0, 50.0, True, 1.5, (100.0, 150.0)),
        (250.0, 125.0, False, 0.1, (250.0, 125.0)),
        (120.0, 30.0, True, 0.25, (120.0, 30.0)),
    ],
)
def test_resolve_chords(root_chord, tip_chord, use_taper, ratio, expected):
    assert resolve_chords(root_chord, tip_chord, use_taper, ratio) == pytest.approx(
        expected
    )


@pytest.mark.parametrize(
    "root_chord,tip_chord,use_taper,ratio",
    [
        (0.0, 100.0, False, 0.5),
        (-10.0, 100.0, False, 0.5),
        (100.0, 0.0, False, 0.5),
        (100.0, -1.0, False, 0.5),
        (100.0, 50.0, True, 0.0),
        (100.0, 50.0, True, -0.2),
        (0.0, 50.0, True, 0.5),
    ],
)
def test_resolve_chords_rejects_invalid_inputs(root_chord, tip_chord, use_taper, ratio):
    with pytest.raises(ValueError):
        resolve_chords(root_chord, tip_chord, use_taper, ratio)


@pytest.mark.parametrize(
    "root_chord,tip_chord,expected",
    [(300.0, 150.0, 0.5), (200.0, 200.0, 1.0), (100.0, 25.0, 0.25)],
)
def test_taper_ratio(root_chord, tip_chord, expected):
    params = WingParams(root_chord=root_chord, tip_chord=tip_chord)
    assert taper_ratio(params) == pytest.approx(expected)


# ---------- clearance classification ----------


@pytest.mark.parametrize(
    "clearance,threshold,warn_enabled,expected",
    [
        (-5.0, 8.0, True, ClearanceStatus.ERROR),
        (-0.01, 8.0, False, ClearanceStatus.ERROR),
        (0.0, 8.0, True, ClearanceStatus.ERROR),
        (0.0, 8.0, False, ClearanceStatus.ERROR),
        (0.5, 8.0, True, ClearanceStatus.WARNING),
        (7.99, 8.0, True, ClearanceStatus.WARNING),
        (8.0, 8.0, True, ClearanceStatus.OK),
        (8.01, 8.0, True, ClearanceStatus.OK),
        (0.5, 8.0, False, ClearanceStatus.OK),
        (7.99, 8.0, False, ClearanceStatus.OK),
        (0.5, 0.1, True, ClearanceStatus.OK),
        (0.5, 0.0, True, ClearanceStatus.OK),
        (12.0, 8.0, True, ClearanceStatus.OK),
    ],
)
def test_clearance_status(clearance, threshold, warn_enabled, expected):
    assert clearance_status(clearance, threshold, warn_enabled) is expected


@pytest.mark.parametrize("threshold", [-1.0, -0.001])
def test_clearance_status_rejects_negative_threshold(threshold):
    with pytest.raises(ValueError):
        clearance_status(5.0, threshold, True)


def test_clearance_status_rejects_non_finite_clearance():
    assert clearance_status(float("nan"), 8.0, True) is ClearanceStatus.ERROR
    assert clearance_status(float("inf"), 8.0, True) is ClearanceStatus.OK


@pytest.mark.parametrize(
    "root_clear,tip_clear,threshold,warn,expected",
    [
        (10.0, 5.0, 8.0, True, ClearanceStatus.WARNING),
        (5.0, 10.0, 8.0, True, ClearanceStatus.WARNING),
        (10.0, 8.0, 8.0, True, ClearanceStatus.OK),
        (10.0, -1.0, 8.0, True, ClearanceStatus.ERROR),
        (-1.0, 10.0, 8.0, False, ClearanceStatus.ERROR),
        (10.0, 5.0, 8.0, False, ClearanceStatus.OK),
    ],
)
def test_spar_clearance_status_uses_worst_end(
    root_clear, tip_clear, threshold, warn, expected
):
    clearance = SparClearance(
        root_thickness_mm=20.0,
        root_clearance_mm=root_clear,
        tip_thickness_mm=20.0,
        tip_clearance_mm=tip_clear,
    )
    assert clearance.status(threshold, warn) is expected


# ---------- spar to spar clearance ----------


def _flat_geometry(root_chord=300.0, tip_chord=150.0, span=1200.0):
    return WingGeometry(WingParams(
        naca_root="0012",
        naca_tip="0012",
        root_chord=root_chord,
        tip_chord=tip_chord,
        span=span,
        sweep_deg=0.0,
        dihedral_deg=0.0,
        twist_deg=0.0,
    ))


def test_spar_pair_clearance_separated_spars():
    geometry = _flat_geometry()
    pairs = spar_pair_clearances(geometry, [Spar(0.25, 0.25, 6.0), Spar(0.60, 0.60, 6.0)])

    assert len(pairs) == 1
    # Closest approach is just before the tip (about 52.4 mm axis distance,
    # near the 52.5 mm tip-to-tip chordwise separation).
    assert pairs[0].axis_distance_mm == pytest.approx(52.4, abs=0.15)
    assert pairs[0].gap_mm == pytest.approx(46.4, abs=0.15)
    assert not pairs[0].intersects
    assert pairs[0].status() is ClearanceStatus.OK


def test_spar_pair_clearance_identical_spars_overlap():
    geometry = _flat_geometry()
    pairs = spar_pair_clearances(geometry, [Spar(0.25, 0.25, 6.0), Spar(0.25, 0.25, 6.0)])

    assert pairs[0].axis_distance_mm == pytest.approx(0.0)
    assert pairs[0].gap_mm == pytest.approx(-6.0)
    assert pairs[0].intersects
    assert pairs[0].status() is ClearanceStatus.ERROR
    # Errors stay errors even when warnings are switched off.
    assert pairs[0].status(warn_enabled=False) is ClearanceStatus.ERROR


def test_spar_pair_clearance_crossing_spars_intersect():
    geometry = _flat_geometry(root_chord=300.0, tip_chord=300.0, span=1000.0)
    pairs = spar_pair_clearances(geometry, [Spar(0.20, 0.80, 6.0), Spar(0.80, 0.20, 6.0)])

    assert pairs[0].gap_mm == pytest.approx(-6.0)
    assert pairs[0].intersects


def test_spar_pair_clearance_three_spars_and_single_spar():
    geometry = _flat_geometry()
    spars = [Spar(0.20, 0.20, 5.0), Spar(0.45, 0.45, 6.0), Spar(0.70, 0.70, 5.0)]

    pairs = spar_pair_clearances(geometry, spars)
    assert [(p.first_index, p.second_index) for p in pairs] == [(0, 1), (0, 2), (1, 2)]
    assert all(not p.intersects for p in pairs)
    assert spar_pair_clearances(geometry, spars[:1]) == []


# ---------- planform summary math ----------


@pytest.mark.parametrize(
    "root,tip,span,symmetric,area,ar,mean",
    [
        (300.0, 150.0, 1200.0, False, 270000.0, 1200.0**2 / 270000.0, 225.0),
        (300.0, 150.0, 600.0, True, 270000.0, 1200.0**2 / 270000.0, 225.0),
        (200.0, 200.0, 1000.0, False, 200000.0, 5.0, 200.0),
        (100.0, 50.0, 1000.0, True, 150000.0, 2000.0**2 / 150000.0, 75.0),
        (250.0, 100.0, 800.0, False, 140000.0, 800.0**2 / 140000.0, 175.0),
        (250.0, 100.0, 400.0, True, 140000.0, 800.0**2 / 140000.0, 175.0),
    ],
)
def test_wing_summary_math(root, tip, span, symmetric, area, ar, mean):
    params = WingParams(
        root_chord=root, tip_chord=tip, span=span, symmetric=symmetric
    )
    assert wing_area(params) == pytest.approx(area)
    assert aspect_ratio(params) == pytest.approx(ar)
    assert mean_chord(params) == pytest.approx(mean)


@pytest.mark.parametrize(
    "rib_count,semi_span,expected",
    [(2, 500.0, 500.0), (5, 500.0, 125.0), (8, 600.0, 600.0 / 7.0), (1, 500.0, 500.0)],
)
def test_rib_spacing(rib_count, semi_span, expected):
    structure = StructureLayout(StructureParams(rib_count=rib_count), semi_span)
    assert structure.rib_spacing() == pytest.approx(expected)


# ---------- preview plot configuration ----------


@pytest.mark.parametrize("dihedral", [0.0, 3.0, 8.0])
def test_3d_preview_vertical_aspect_stays_at_five_times_thickness(dihedral):
    params = WingParams(dihedral_deg=dihedral)
    geometry = WingGeometry(params)
    layout = StructureLayout(StructureParams(), geometry.p.semi_span())

    fig = Figure()
    ax = fig.add_subplot(111, projection="3d")
    plot_wing_3d(ax, geometry, layout)

    root_t = float(geometry.root_airfoil.y.max() - geometry.root_airfoil.y.min())
    tip_t = float(geometry.tip_airfoil.y.max() - geometry.tip_airfoil.y.min())
    thickness = max(root_t * params.root_chord, tip_t * params.tip_chord)
    expected = thickness * Z_THICKNESS_SCALE

    # get_box_aspect() returns a normalized triple; compare the z/chord ratio.
    aspect = ax.get_box_aspect()
    assert aspect[2] / aspect[1] == pytest.approx(expected / params.root_chord)


def test_spar_section_plot_draws_airfoil_and_each_spar():
    geometry = WingGeometry(WingParams())
    layout = StructureLayout(StructureParams(), geometry.p.semi_span())

    fig = Figure()
    ax = fig.add_subplot(111)
    plot_spar_section(ax, geometry, layout, 0.0, title="Root section")

    assert ax.get_title() == "Root section"
    assert len(ax.lines) == 1 + 2 * len(layout.p.spars)


# ---------- stringer rectangles (GUI preview geometry) ----------


def _rectangle_area_xz(points):
    x = points[:, 0]
    z = points[:, 2]
    return abs(float(np.sum(x[:-1] * z[1:] - x[1:] * z[:-1])) / 2.0)


def test_stringer_rectangle_flat_orientation_on_upper_surface():
    geometry = _flat_geometry()
    rect = stringer_rectangle_3d(geometry, 0.0, 0.50, "upper", width_mm=8.0, depth_mm=3.0)

    assert rect.shape == (5, 3)
    assert np.allclose(rect[0], rect[-1])
    assert _rectangle_area_xz(rect) == pytest.approx(24.0, abs=0.5)
    xs = rect[:, 0]
    zs = rect[:, 2]
    assert (xs.max() - xs.min()) > (zs.max() - zs.min())


def test_stringer_rectangle_nose_orientation_swaps_width_and_depth():
    geometry = _flat_geometry()
    rect = stringer_rectangle_3d(geometry, 0.0, 0.50, "upper", width_mm=3.0, depth_mm=8.0)

    assert _rectangle_area_xz(rect) == pytest.approx(24.0, abs=0.5)
    xs = rect[:, 0]
    zs = rect[:, 2]
    assert (zs.max() - zs.min()) > (xs.max() - xs.min())


def test_stringer_rectangle_lower_side_extends_upward():
    geometry = _flat_geometry()
    rect = stringer_rectangle_3d(geometry, 0.0, 0.50, "lower", width_mm=8.0, depth_mm=3.0)

    # Lower surface point sits below the chord line for the symmetric
    # section test helper at mid chord the surface is at negative z, and
    # the rectangle extends upward into the wing from there.
    assert rect[:, 2].max() > rect[:, 2].min()


def test_stringer_rectangle_rejects_bad_inputs():
    geometry = _flat_geometry()
    with pytest.raises(ValueError):
        stringer_rectangle_3d(geometry, 0.0, 0.5, "middle", 8.0, 3.0)
    with pytest.raises(ValueError):
        stringer_rectangle_3d(geometry, 0.0, 0.5, "upper", 0.0, 3.0)


def test_nose_stringer_rectangle_sits_dead_center_on_nose():
    geometry = _flat_geometry()
    rect = nose_stringer_rectangle_3d(geometry, 0.0, thickness_mm=3.0, length_mm=8.0)

    assert rect.shape == (5, 3)
    assert _rectangle_area_xz(rect) == pytest.approx(24.0, abs=0.5)
    # Into the wing along the chord from the leading edge, 3 mm across.
    assert rect[:, 0].min() == pytest.approx(0.0, abs=0.5)
    assert rect[:, 0].max() == pytest.approx(8.0, abs=0.5)
    assert rect[:, 2].max() - rect[:, 2].min() == pytest.approx(3.0, abs=0.5)


# ---------- stringer tolerance checks ----------


def _stringer_issues_for(specs, spars, root_t=3.0, root_l=8.0, tip_t=3.0, tip_l=4.0):
    geometry = _flat_geometry()
    with_dims = []
    for spec in specs:
        if isinstance(spec, dict):
            item = dict(spec)
        else:
            frac, upper, lower, edge = spec[:4]
            item = {"frac": frac, "upper": upper, "lower": lower, "edge": edge, "nose": False}
        item.setdefault("thickness_root", root_t)
        item.setdefault("length_root", root_l)
        item.setdefault("thickness_tip", tip_t)
        item.setdefault("length_tip", tip_l)
        with_dims.append(item)
    return stringer_tolerance_issues(geometry, with_dims, spars)


def test_stringer_tolerance_defaults_have_no_issues():
    specs = [
        {"frac": 0.0, "upper": True, "lower": True, "edge": True, "nose": True},
        (0.20, True, False, False),
        (0.25, False, True, False),
        (0.50, True, True, False),
        (0.80, False, True, False),
    ]
    spars = [Spar(0.25, 0.25, 6.0), Spar(0.60, 0.60, 6.0)]

    assert _stringer_issues_for(specs, spars) == []


def test_stringer_tolerance_poke_through_at_tip():
    # 95% chord on the 150 mm tip section is only about 1 mm thick, so a
    # flat 3 mm deep stringer pokes through the opposite skin there.
    issues = _stringer_issues_for([(0.95, True, False, False)], [Spar(0.25, 0.25, 6.0)])

    assert [i.kind for i in issues] == ["poke_through"]
    assert "tip" in issues[0].message


def test_stringer_tolerance_intersects_spar():
    # Edge-oriented stringer at the spar position with 30 mm depth reaches
    # from the upper surface down through the spar center.
    issues = _stringer_issues_for(
        [(0.25, True, False, True)], [Spar(0.25, 0.25, 6.0)],
        root_t=3.0, root_l=30.0, tip_t=3.0, tip_l=30.0,
    )

    assert any(i.kind == "spar_intersection" and i.spar_index == 0 for i in issues)


def test_stringer_tolerance_stringers_intersect_each_other():
    issues = _stringer_issues_for(
        [(0.50, True, True, True)], [Spar(0.25, 0.25, 6.0)],
        root_t=3.0, root_l=30.0, tip_t=3.0, tip_l=30.0,
    )

    assert any(i.kind == "stringer_intersection" for i in issues)
