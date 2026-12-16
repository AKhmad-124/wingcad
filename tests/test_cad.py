import numpy as np
import pytest

from core.geometry import WingGeometry, WingParams
from cad.solidworks_api import (
    SolidWorksError,
    _circle_points_mm,
    _cylinder_circle_points_mm,
    _extrude_sketch,
    _nose_profile_points,
    _stringer_dims_at,
    _stringer_profile_points,
    _loft_profiles,
    _make_circle_sketch,
    _make_line_profile_sketch,
    _make_rib_sketch,
    _make_spline_sketch,
    _newest_feature_name,
    _rib_outline_points,
    _sketch_spline_data_m,
    _slot_points_mm,
    _spar_axis_point,
    _spar_slot_radius,
    _spline_point_data_m,
    _stringer_bars,
    is_available,
)


# ---------- pure point helpers ----------

def test_spline_data_converts_mm_to_m_and_closes_loop():
    square_mm = [[0, 0, 0], [1000, 0, 0], [1000, 1000, 0], [0, 1000, 0]]
    data = _spline_point_data_m(square_mm)

    assert len(data) == 15  # 4 corners + repeated first point, times 3
    assert data[:3] == [0.0, 0.0, 0.0]
    assert data[3:6] == [1.0, 0.0, 0.0]
    assert data[-3:] == data[:3]


def test_spline_data_drops_duplicated_closing_point():
    loop_mm = [[0, 0, 0], [10, 0, 0], [10, 10, 0], [0, 10, 0], [0, 0, 0]]
    data = _spline_point_data_m(loop_mm)
    assert len(data) == 15


def test_spline_data_downsamples_long_profiles():
    n = 200
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    pts = np.column_stack([np.cos(t) * 100, np.sin(t) * 100, np.zeros(n)])
    data = _spline_point_data_m(pts, max_points=20)
    assert len(data) == (20 + 1) * 3


def test_spline_data_rejects_bad_shapes():
    with pytest.raises(ValueError):
        _spline_point_data_m([[0, 0], [1, 1], [2, 2], [3, 3]])
    with pytest.raises(ValueError):
        _spline_point_data_m([[0, 0, 0], [1, 0, 0]])


def test_circle_points_lie_on_circle_at_center_span():
    center = np.array([100.0, 200.0, 30.0])
    points = _circle_points_mm(center, radius_mm=3.0, n_points=24)

    assert points.shape == (24, 3)
    assert np.allclose(points[:, 1], 200.0)
    assert np.allclose(np.linalg.norm(points - center, axis=1), 3.0)


def test_circle_points_reject_non_positive_radius():
    with pytest.raises(ValueError):
        _circle_points_mm([0, 0, 0], 0.0)


def _distance_to_segment_xz(point_xz, a_xz, b_xz):
    a = np.asarray(a_xz, dtype=float)
    b = np.asarray(b_xz, dtype=float)
    p = np.asarray(point_xz, dtype=float)
    ab = b - a
    t = np.clip(np.dot(p - a, ab) / np.dot(ab, ab), 0.0, 1.0)
    return float(np.linalg.norm(p - (a + t * ab)))


def test_slot_points_form_capsule_around_drift_segment():
    front = np.array([100.0, 7.0, 10.0])
    back = np.array([103.0, 10.0, 14.0])
    points = _slot_points_mm(front, back, radius_mm=3.0, arc_points=8)

    assert np.allclose(points[:, 1], front[1])
    for point in points:
        dist = _distance_to_segment_xz(point[[0, 2]], front[[0, 2]], back[[0, 2]])
        assert dist == pytest.approx(3.0, abs=1e-9)


def test_slot_points_cover_both_end_caps():
    front = np.array([100.0, 0.0, 10.0])
    back = np.array([100.0, 3.0, 10.0])
    points = _slot_points_mm(front, back, radius_mm=3.0)
    xs = points[:, 0]

    # Capsule around a segment along x reaches one radius past each center.
    assert xs.min() == pytest.approx(100.0 - 3.0)
    assert xs.max() == pytest.approx(100.0 + 3.0)


def test_slot_points_zero_drift_is_a_circle():
    center = np.array([50.0, 20.0, 5.0])
    points = _slot_points_mm(center, center, radius_mm=2.5)

    assert np.allclose(np.linalg.norm(points[:, [0, 2]] - center[[0, 2]], axis=1), 2.5)


def test_slot_points_reject_non_positive_radius():
    with pytest.raises(ValueError):
        _slot_points_mm([0, 0, 0], [0, 3, 0], 0.0)


def test_spar_axis_point_interpolates_by_span():
    root = np.array([0.0, 0.0, 0.0])
    tip = np.array([100.0, 600.0, 50.0])

    assert _spar_axis_point(root, tip, 0.0) == pytest.approx(root)
    assert _spar_axis_point(root, tip, 600.0) == pytest.approx(tip)
    assert _spar_axis_point(root, tip, 300.0) == pytest.approx([50.0, 300.0, 25.0])


def test_cylinder_circle_points_are_perpendicular_to_axis():
    center = np.array([10.0, 20.0, 30.0])
    axis = np.array([30.0, 600.0, 18.0])
    points = _cylinder_circle_points_mm(center, axis, radius_mm=3.0, n_points=24)

    assert points.shape == (24, 3)
    offsets = points - center
    assert np.allclose(np.linalg.norm(offsets, axis=1), 3.0)
    assert np.allclose(offsets @ (axis / np.linalg.norm(axis)), 0.0, atol=1e-9)


def test_spar_slot_radius_adds_half_clearance_each_side():
    assert _spar_slot_radius(6.0, 1.0) == pytest.approx(3.5)
    assert _spar_slot_radius(6.0, 0.0) == pytest.approx(3.0)
    assert _spar_slot_radius(6.0) == pytest.approx(3.5)  # default clearance 1 mm


def test_spar_slot_radius_rejects_bad_inputs():
    with pytest.raises(ValueError):
        _spar_slot_radius(6.0, -0.5)
    with pytest.raises(ValueError):
        _spar_slot_radius(0.0, 1.0)
    with pytest.raises(ValueError):
        _spar_slot_radius(6.0, float("nan"))


def test_sketch_spline_data_maps_to_datum_local_axes():
    square_mm = [[100, 0, 10], [200, 0, 20], [200, 0, 30], [100, 0, 30]]
    data = _sketch_spline_data_m(square_mm, None)

    # Local datum axes: u = -x, v = z, third coordinate 0, all in meters,
    # with the first point repeated to close the loop.
    assert data[:9] == pytest.approx([-0.1, 0.01, 0.0, -0.2, 0.02, 0.0, -0.2, 0.03, 0.0])
    assert data[-3:] == data[:3]


def test_newest_feature_name_prefers_sketch():
    before = {"Origin": "OriginFeature"}
    after = {"Origin": "OriginFeature", "Boss-Extrude1": "Boss", "3D Sketch1": "3DSketch"}
    assert _newest_feature_name(before, after) == "3D Sketch1"
    assert _newest_feature_name(after, after) is None


def test_is_available_returns_bool():
    assert isinstance(is_available(), bool)


# ---------- fake COM objects ----------

class _FakeFeature:
    def __init__(self, name, type_name, nxt=None):
        self.Name = name
        self._type_name = type_name
        self._next = nxt

    def GetTypeName2(self):
        return self._type_name

    def GetNextFeature(self):
        return self._next


class _FakeSketchManager:
    def __init__(self, model):
        self.model = model
        self.in_sketch = False
        self.spline_calls = []
        self.circle_calls = []
        self.line_calls = []

    def Insert3DSketch(self, update):
        if not self.in_sketch:
            self._line_feature_added = False
        self.in_sketch = not self.in_sketch

    def InsertSketch(self, update):
        self.in_sketch = not self.in_sketch

    def _add_sketch_feature(self):
        self.model.sketch_count += 1
        name = f"3D Sketch{self.model.sketch_count}"
        self.model.features.append((name, "3DSketch"))
        return object()

    def CreateSpline2(self, point_data, simulate_natural_ends):
        values = point_data.value if hasattr(point_data, "value") else point_data
        self.spline_calls.append((list(values), simulate_natural_ends))
        return self._add_sketch_feature()

    def CreateCircle(self, *args):
        self.circle_calls.append(args)
        return self._add_sketch_feature()

    def CreateLine(self, *args):
        self.line_calls.append(args)
        if not getattr(self, "_line_feature_added", False):
            self._line_feature_added = True
            return self._add_sketch_feature()
        return object()


class _FakeExtension:
    def __init__(self, model):
        self.model = model

    def SelectByID2(self, name, type_, x, y, z, append, mark, callout, option):
        self.model.selections.append((name, type_, append, mark))
        return self.model.select_ok


class _FakeFeatureManager:
    def __init__(self, model):
        self.model = model

    def InsertProtrusionBlend2(self, *args):
        self.model.loft_calls.append(args)
        return self.model.loft_result

    def FeatureExtrusion2(self, *args):
        self.model.extrude_calls.append(args)
        return object()


class _FakeModel:
    def __init__(self, loft_result=object(), select_ok=True):
        self.features = [("Origin", "OriginFeature")]
        self.sketch_count = 0
        self.SketchManager = _FakeSketchManager(self)
        self.Extension = _FakeExtension(self)
        self.FeatureManager = _FakeFeatureManager(self)
        self.selections = []
        self.loft_calls = []
        self.extrude_calls = []
        self.loft_result = loft_result
        self.select_ok = select_ok
        self.cleared = 0

    def FirstFeature(self):
        head = None
        for name, type_name in reversed(self.features):
            head = _FakeFeature(name, type_name, head)
        return head

    def ClearSelection2(self, all_):
        self.cleared += 1


# ---------- sketch and loft wiring ----------

def test_make_spline_sketch_sends_meters_and_returns_name():
    model = _FakeModel()
    square_mm = [[0, 0, 0], [300, 0, 0], [300, 10, 40], [0, 10, 40]]

    name = _make_spline_sketch(model, square_mm)

    assert name == "3D Sketch1"
    data, natural_ends = model.SketchManager.spline_calls[0]
    assert natural_ends is False
    assert data[:3] == [0.0, 0.0, 0.0]
    assert data[3] == pytest.approx(0.3)
    assert data[-3:] == data[:3]


def test_make_circle_sketch_draws_spline_circle():
    model = _FakeModel()

    name = _make_circle_sketch(model, [75.0, 0.0, 10.0], radius_mm=3.0)

    assert name == "3D Sketch1"
    data, _natural = model.SketchManager.spline_calls[0]
    points = np.asarray(data).reshape(-1, 3)
    center_m = np.array([0.075, 0.0, 0.01])
    assert np.allclose(np.linalg.norm(points - center_m, axis=1), 0.003, atol=1e-9)


def test_loft_selects_profiles_with_marks_and_passes_18_args():
    model = _FakeModel()

    _loft_profiles(model, "3D Sketch1", "3D Sketch2", merge=True)

    assert model.selections[0] == ("3D Sketch1", "SKETCH", False, 1)
    assert model.selections[1] == ("3D Sketch2", "SKETCH", True, 1)
    args = model.loft_calls[0]
    assert len(args) == 18
    assert args[14] is True  # Merge


def test_loft_supports_many_profiles_all_marked_1():
    model = _FakeModel()

    _loft_profiles(model, "SketchA", "SketchB", "SketchC", merge=False)

    assert [s[2] for s in model.selections] == [False, True, True]
    assert [s[3] for s in model.selections] == [1, 1, 1]
    assert model.loft_calls[0][14] is False  # Merge stays off


def test_loft_raises_when_feature_creation_fails():
    model = _FakeModel(loft_result=None)
    with pytest.raises(SolidWorksError):
        _loft_profiles(model, "3D Sketch1", "3D Sketch2")


def test_loft_raises_when_selection_fails():
    model = _FakeModel(select_ok=False)
    with pytest.raises(SolidWorksError):
        _loft_profiles(model, "3D Sketch1", "3D Sketch2")
    assert model.loft_calls == []


def test_make_rib_sketch_draws_outline_and_slots_on_plane():
    model = _FakeModel()
    section_mm = [[0.0, 300.0, 0.0], [300.0, 300.0, 5.0],
                  [300.0, 300.0, 15.0], [0.0, 300.0, 20.0]]
    slot_mm = _slot_points_mm([75.0, 300.0, 10.0], [76.0, 303.0, 11.0], 3.0)

    name = _make_rib_sketch(model, "Plane1", section_mm, [slot_mm])

    assert name in dict(model.features)
    assert model.selections[0] == ("Plane1", "PLANE", False, 0)
    assert len(model.SketchManager.spline_calls) == 2
    outer_data, _natural = model.SketchManager.spline_calls[0]
    # First section point (0, 300, 0) maps to local (0, 0).
    assert outer_data[:3] == pytest.approx([0.0, 0.0, 0.0])


def test_extrude_sketch_passes_depth_meters_and_no_merge():
    model = _FakeModel()

    _extrude_sketch(model, "Sketch1", depth_mm=3.0, start_offset_mm=250.0)

    args = model.extrude_calls[0]
    assert len(args) == 23
    assert args[5] == pytest.approx(0.003)  # D1 depth in meters
    assert args[17] is False  # Merge stays off: separate bodies
    assert args[20] == 3  # swStartOffset
    assert args[21] == pytest.approx(0.25)  # start offset in meters


# ---------- stringer profile geometry ----------


def _flat_wing():
    return WingGeometry(WingParams(
        naca_root="0012", naca_tip="0012", root_chord=300.0, tip_chord=150.0,
        span=1200.0, sweep_deg=0.0, dihedral_deg=0.0, twist_deg=0.0,
    ))


def _area_xz(points):
    x, z = points[:, 0], points[:, 2]
    return abs(float(np.sum(x[:-1] * z[1:] - x[1:] * z[:-1])) / 2.0)


def test_stringer_profile_points_form_rectangle_below_surface():
    geometry = _flat_wing()
    points = _stringer_profile_points(geometry, 0.0, 0.50, "upper", 8.0, 3.0)

    assert points.shape == (8, 3)
    assert _area_xz(np.vstack([points, points[:1]])) == pytest.approx(24.0, abs=1.0)


def test_nose_profile_points_sit_on_leading_edge():
    geometry = _flat_wing()
    points = _nose_profile_points(geometry, 0.0, 3.0, 8.0)

    assert points.shape == (8, 3)
    assert _area_xz(np.vstack([points, points[:1]])) == pytest.approx(24.0, abs=1.0)
    assert points[:, 0].min() == pytest.approx(0.0, abs=0.5)


def test_stringer_bars_expand_width_and_depth_for_cut_tools():
    geometry = _flat_wing()
    bars = _stringer_bars(
        geometry,
        [{
            "frac": 0.50, "upper": True, "lower": False, "edge": False, "nose": False,
            "thickness_root": 3.0, "length_root": 8.0,
            "thickness_tip": 3.0, "length_tip": 4.0,
        }],
        width_expand_mm=1.0, depth_expand_mm=1.6, skin_offset_mm=0.0,
    )

    corners = bars[0]["root_corners"]
    edge_lengths = sorted(
        float(np.linalg.norm(corners[(i + 1) % 4] - corners[i])) for i in range(4)
    )
    # Flat bar is 8 wide x 3 deep; expanded cut profile is 9 x 4.6.
    assert edge_lengths[0] == pytest.approx(4.6)
    assert edge_lengths[-1] == pytest.approx(9.0)


def test_refresh_isometric_view_locks_view_and_restores_suppression():
    from cad.solidworks_api import _refresh_isometric_view

    calls = []

    class FakeApp:
        CommandInProgress = True

    class FakeModel:
        def ShowNamedView2(self, name, view_id):
            calls.append(("view", name, view_id))

        def ViewZoomtofit2(self):
            calls.append(("zoom",))

        def GraphicsRedraw2(self):
            calls.append(("redraw",))

    class FakeSession:
        app = FakeApp()

    _refresh_isometric_view(FakeSession(), FakeModel())

    assert calls == [("view", "", 7), ("zoom",), ("redraw",)]
    assert FakeSession.app.CommandInProgress is True


def test_stringer_dims_interpolate_root_to_tip():
    spec = {
        "thickness_root": 3.0, "length_root": 8.0,
        "thickness_tip": 3.0, "length_tip": 4.0,
    }

    assert _stringer_dims_at(spec, 0.0, 600.0) == pytest.approx((3.0, 8.0))
    assert _stringer_dims_at(spec, 600.0, 600.0) == pytest.approx((3.0, 4.0))
    assert _stringer_dims_at(spec, 300.0, 600.0)[1] == pytest.approx(6.0)


def test_stringer_bar_corners_are_perpendicular_rectangle():
    geometry = _flat_wing()
    bars = _stringer_bars(geometry, [{
        "frac": 0.50, "upper": True, "lower": False, "edge": False, "nose": False,
        "thickness_root": 3.0, "length_root": 8.0,
        "thickness_tip": 3.0, "length_tip": 4.0,
    }])

    assert len(bars) == 1
    bar = bars[0]
    axis = bar["tip_center"] - bar["root_center"]
    axis_unit = axis / np.linalg.norm(axis)
    for corners, width, depth in (
        (bar["root_corners"], 8.0, 3.0),
        (bar["tip_corners"], 4.0, 3.0),
    ):
        center = corners.mean(axis=0)
        offsets = corners - center
        assert np.allclose(np.linalg.norm(offsets, axis=1),
                           np.hypot(width / 2.0, depth / 2.0))
        assert np.allclose(offsets @ axis_unit, 0.0, atol=1e-9)


def test_rib_outline_has_stringer_notch():
    geometry = _flat_wing()
    bars = _stringer_bars(geometry, [{
        "frac": 0.50, "upper": True, "lower": False, "edge": False, "nose": False,
        "thickness_root": 3.0, "length_root": 8.0,
        "thickness_tip": 3.0, "length_tip": 4.0,
    }])

    outline = _rib_outline_points(geometry, 0.0, 3.0, bars, clearance_mm=1.0)

    near_mid = outline[(outline[:, 0] > 140.0) & (outline[:, 0] < 160.0)]
    # Upper surface at 50% on the flat 300 mm section is near z=+18; the
    # notch detour dips well below it toward the spar centerline.
    assert len(near_mid) > 0
    assert near_mid[:, 2].min() < 14.0


def test_make_line_profile_sketch_draws_four_lines():
    model = _FakeModel()
    corners = [(0.0, 0.0, 0.0), (8.0, 0.0, 0.0), (8.0, 0.0, 3.0), (0.0, 0.0, 3.0)]

    name = _make_line_profile_sketch(model, corners)

    assert name == "3D Sketch1"
    assert len(model.SketchManager.line_calls) == 4
    # Corners are given in mm; CreateLine must receive meters.
    assert model.SketchManager.line_calls[0] == pytest.approx(
        (0.0, 0.0, 0.0, 0.008, 0.0, 0.0)
    )
