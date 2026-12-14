import numpy as np
import pytest

from cad.solidworks_api import (
    SolidWorksError,
    _circle_points_mm,
    _loft_profiles,
    _make_circle_sketch,
    _make_spline_sketch,
    _newest_feature_name,
    _spline_point_data_m,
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

    def Insert3DSketch(self, update):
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


class _FakeModel:
    def __init__(self, loft_result=object(), select_ok=True):
        self.features = [("Origin", "OriginFeature")]
        self.sketch_count = 0
        self.SketchManager = _FakeSketchManager(self)
        self.Extension = _FakeExtension(self)
        self.FeatureManager = _FakeFeatureManager(self)
        self.selections = []
        self.loft_calls = []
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


def test_loft_raises_when_feature_creation_fails():
    model = _FakeModel(loft_result=None)
    with pytest.raises(SolidWorksError):
        _loft_profiles(model, "3D Sketch1", "3D Sketch2")


def test_loft_raises_when_selection_fails():
    model = _FakeModel(select_ok=False)
    with pytest.raises(SolidWorksError):
        _loft_profiles(model, "3D Sketch1", "3D Sketch2")
    assert model.loft_calls == []
