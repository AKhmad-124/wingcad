import numpy as np
import pytest

from core.naca import naca4, naca5, generate, blend_airfoils
from core.geometry import WingGeometry, WingParams
from core.structure import StructureLayout, StructureParams, Spar


def test_naca4_closed_at_te():
    a = naca4("2412")
    assert a.x[0] == pytest.approx(1.0, abs=1e-6)
    assert a.x[-1] == pytest.approx(1.0, abs=1e-6)


def test_naca4_symmetric_zero_camber():
    a = naca4("0012")
    assert a.y.max() == pytest.approx(-a.y.min(), abs=1e-3)


def test_naca4_rejects_bad_code():
    with pytest.raises(ValueError):
        naca4("241")
    with pytest.raises(ValueError):
        naca4("24ab")


def test_naca5_runs():
    a = naca5("23012")
    assert len(a.x) > 0
    assert a.name == "NACA23012"


def test_naca5_rejects_reflexed():
    with pytest.raises(ValueError):
        naca5("23112")


def test_generate_dispatch():
    assert generate("2412").name == "NACA2412"
    assert generate("23012").name == "NACA23012"
    with pytest.raises(ValueError):
        generate("123")


def test_blend_airfoils_endpoints():
    root = generate("4415")
    tip = generate("2408")
    blended_root = blend_airfoils(root, tip, 0.0)
    blended_tip = blend_airfoils(root, tip, 1.0)
    assert np.allclose(blended_root.y, root.y)
    assert np.allclose(blended_tip.y, tip.y)


def test_blend_airfoils_midpoint():
    root = generate("0012")
    tip = generate("0008")
    mid = blend_airfoils(root, tip, 0.5)
    assert mid.y.max() == pytest.approx((root.y.max() + tip.y.max()) / 2, abs=1e-3)


def test_blend_requires_matching_point_count():
    root = generate("2412", n_points=100)
    tip = generate("2408", n_points=200)
    with pytest.raises(ValueError):
        blend_airfoils(root, tip, 0.5)


def test_wing_geometry_station_interpolation():
    params = WingParams(root_chord=300, tip_chord=150, span=1000)
    geom = WingGeometry(params)
    root_station = geom.station_at(0.0)
    tip_station = geom.station_at(geom.p.semi_span())
    assert root_station.chord == pytest.approx(300)
    assert tip_station.chord == pytest.approx(150)


def test_wing_geometry_aero_twist_changes_shape():
    params = WingParams(naca_root="4415", naca_tip="2408", root_chord=300, tip_chord=300, span=1000)
    geom = WingGeometry(params)
    root_section = geom.station_at(0.0).airfoil
    tip_section = geom.station_at(geom.p.semi_span()).airfoil
    assert not np.allclose(root_section.y, tip_section.y)


def test_wing_geometry_symmetric_span():
    params = WingParams(span=1000, symmetric=False)
    geom = WingGeometry(params)
    assert geom.p.semi_span() == pytest.approx(500)


def test_spar_uniform_vs_varying():
    uniform = Spar(0.25, 0.25, 6.0)
    varying = Spar(0.25, 0.30, 6.0)
    assert uniform.is_uniform()
    assert not varying.is_uniform()
    assert uniform.fraction_at(1.0) == pytest.approx(0.25)
    assert varying.fraction_at(1.0) == pytest.approx(0.30)
    assert varying.fraction_at(0.5) == pytest.approx(0.275)


def test_structure_layout_rib_positions():
    params = WingParams(span=1000)
    geom = WingGeometry(params)
    struct = StructureLayout(StructureParams(rib_count=5), geom.p.semi_span())
    ribs = struct.rib_positions()
    assert len(ribs) == 5
    assert ribs[0] == pytest.approx(0.0)
    assert ribs[-1] == pytest.approx(geom.p.semi_span())


def test_structure_spar_fraction_at_rejects_out_of_bounds():
    struct = StructureLayout(StructureParams(spars=[Spar(1.5, 1.5, 6.0)]), 500)
    with pytest.raises(ValueError):
        struct.spar_fraction_at(struct.p.spars[0], 250)


def test_geometry_spar_circle_shape():
    params = WingParams(root_chord=300, tip_chord=150, span=1000)
    geom = WingGeometry(params)
    ring = geom.spar_circle_3d(0.25, 200, diameter=6.0, n=16)
    assert ring.shape == (16, 3)
