import tkinter as tk

import matplotlib.pyplot as plt
import pytest

from core.calculations import ClearanceStatus
from gui.app import AutoWingApp


@pytest.fixture(scope="module")
def window():
    try:
        app = AutoWingApp()
    except tk.TclError as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"Tk is not usable in this environment: {exc}")
    app.update_idletasks()
    yield app
    app.destroy()
    plt.close("all")


def _reset_to_defaults(app):
    app.taper_mode.set(False)
    app._on_taper_toggle()
    app.root_chord.var.set("300")
    app.tip_chord.var.set("150")
    app.span.var.set("1200")
    app.sweep.var.set("8")
    app.dihedral.var.set("3")
    app.twist.var.set("-3")
    app.naca_root.var.set("4415")
    app.naca_tip.var.set("2415")
    app.same_airfoil.set(False)
    app.naca_tip.set_enabled(True)
    app.rib_count.var.set("8")
    app.rib_thickness.var.set("3")
    app.warn_clearance.set(True)
    app.clearance_threshold.var.set("5")
    app.hole_clearance.var.set("1")
    app.nose_root_thickness.var.set("3")
    app.nose_root_length.var.set("8")
    app.nose_tip_thickness.var.set("3")
    app.nose_tip_length.var.set("4")
    app.show_stringers.set(True)
    app.stringer_side_tolerance.var.set("1")
    app.stringer_lower_tolerance.var.set("1")
    app.nose_stringer.set(True)
    app._reset_stringers_to_defaults()

    for row in list(app.spar_rows):
        row.destroy()
    app.spar_rows.clear()
    app._add_spar_row(root_pct=25, tip_pct=30, diameter=6)
    app._add_spar_row(root_pct=60, tip_pct=60, diameter=6)
    app._refresh_preview()
    app._reset_3d_view()


@pytest.fixture(autouse=True)
def clean_window(window):
    _reset_to_defaults(window)
    yield
    _reset_to_defaults(window)


def _tab_labels(app):
    return [app.notebook.tab(tab, "text") for tab in app.notebook.tabs()]


def _row_tags(app):
    return [app.tol_tree.item(item, "tags") for item in app.tol_tree.get_children()]


def _set_uniform_small_spars(app, diameter="14"):
    # Alternate chord positions so the spars themselves do not overlap;
    # these helpers exercise skin clearance only.
    for idx, row in enumerate(app.spar_rows):
        pct = "25" if idx % 2 == 0 else "60"
        row.root_pct.var.set(pct)
        row.tip_pct.var.set(pct)
        row.uniform_var.set(True)
        row.diameter.var.set(diameter)


def test_tabs_include_stringers(window):
    assert _tab_labels(window) == ["Preview", "Stringers", "Tolerances", "Summary"]


def test_tolerance_warning_defaults(window):
    assert window.warn_clearance.get() is True
    assert float(window.clearance_threshold.var.get()) == pytest.approx(5.0)
    assert float(window.hole_clearance.var.get()) == pytest.approx(1.0)


def test_default_example_has_no_tolerance_warnings(window):
    status, message = window._tolerance_summary()
    assert status is ClearanceStatus.OK
    assert message.startswith("OK")


def test_stringer_defaults(window):
    show, side_tol, lower_tol, stringers = window._read_stringer_settings()

    assert show is True
    assert side_tol == pytest.approx(1.0)
    assert lower_tol == pytest.approx(1.0)
    assert window.nose_root_thickness.get() == pytest.approx(3.0)
    assert window.nose_root_length.get() == pytest.approx(8.0)
    assert window.nose_tip_thickness.get() == pytest.approx(3.0)
    assert window.nose_tip_length.get() == pytest.approx(4.0)
    assert stringers[0]["nose"] is True  # dead-center nose stringer first
    assert stringers[0]["thickness_root"] == pytest.approx(3.0)
    assert stringers[0]["length_tip"] == pytest.approx(4.0)
    assert [
        (s["frac"], s["upper"], s["lower"], s["edge"]) for s in stringers[1:]
    ] == [
        (pytest.approx(0.20), True, False, False),  # 20% upper
        (pytest.approx(0.25), False, True, False),  # 25% lower
        (pytest.approx(0.50), True, True, False),   # 50% upper and lower
        (pytest.approx(0.80), False, True, False),  # 80% lower (side to be decided)
    ]
    # Every regular stringer carries its own root/tip sizes.
    for spec in stringers[1:]:
        assert spec["thickness_root"] == pytest.approx(3.0)
        assert spec["length_root"] == pytest.approx(8.0)
        assert spec["thickness_tip"] == pytest.approx(3.0)
        assert spec["length_tip"] == pytest.approx(4.0)


def test_show_stringers_toggle_hides_tolerance_rectangles(window):
    shown_lines = len(window.ax_tol_root.lines)
    window.show_stringers.set(False)
    window._refresh_preview()

    assert len(window.ax_tol_root.lines) < shown_lines
    assert window._stringer_drawings() is None


def test_airfoil_options_stay_visible_on_stringers_tab(window):
    try:
        window.notebook.select(1)  # Stringers tab
        window.update()
        assert window.airfoil_section.winfo_ismapped()
    finally:
        window.notebook.select(0)
        window.update()


def test_stringers_tab_drawing_shows_stringers(window):
    shown_lines = len(window.ax_str_root.lines)
    assert shown_lines > len(window.ax_tol_root.lines) - 7  # stringer rects add lines

    window.show_stringers.set(False)
    window._refresh_preview()
    assert len(window.ax_str_root.lines) < shown_lines


def test_stringer_intersecting_spar_is_tolerance_error(window):
    row = window.stringer_rows[0]
    row.position_pct.var.set("25")
    row.edge_var.set(True)
    row.root_length.var.set("21")
    row.tip_length.var.set("21")
    window._refresh_preview()

    assert "error" in _row_tags(window)[0]
    rows = dict(window._summary_rows())
    assert rows["Tolerance status"].startswith("ERROR")
    assert "intersects Spar 1" in rows["Tolerance status"]
    assert rows["Stringer checks"] != "OK"


def test_tolerances_tab_draws_root_and_tip_sections(window):
    expected_lines = 1 + 2 * len(window.spar_rows)
    assert len(window.ax_tol_root.lines) >= expected_lines
    assert len(window.ax_tol_tip.lines) >= expected_lines


def test_tolerance_sections_stay_inside_canvas_after_resize(window):
    window.notebook.select(2)  # Tolerances tab (Stringers is now tab 1)
    try:
        window.geometry("1700x950")
        window.update_idletasks()
        window.update()
        window._refresh_preview()
        window.update_idletasks()

        for ax in (window.ax_tol_root, window.ax_tol_tip):
            pos = ax.get_position()
            assert pos.x0 >= 0.0
            assert pos.x1 <= 1.0
            assert pos.width > 0.25

        canvas_w = window.tol_canvas.get_tk_widget().winfo_width()
        photo_w = window.tol_canvas._tkphoto.width()
        assert photo_w <= canvas_w + 2
    finally:
        window.geometry("1350x760")
        window.notebook.select(0)
        window.update_idletasks()


def test_tolerance_tags_color_text_without_row_background(window):
    for tag in ("warning", "error"):
        options = window.tol_tree.tag_configure(tag)
        assert not options.get("background")
        assert options.get("foreground")


def test_taper_mode_computes_tip_chord_and_disables_tip_entry(window):
    window.taper_mode.set(True)
    window._on_taper_toggle()
    window.root_chord.var.set("400")
    window.taper_ratio.var.set("0.4")
    window._sync_taper_fields()

    assert window.tip_chord.entry.instate(["disabled"])
    wing, _ = window._read_params()
    assert wing.root_chord == pytest.approx(400.0)
    assert wing.tip_chord == pytest.approx(160.0)


def test_turning_taper_mode_off_reenables_tip_entry(window):
    window.taper_mode.set(True)
    window._on_taper_toggle()
    window.taper_mode.set(False)
    window._on_taper_toggle()

    assert not window.tip_chord.entry.instate(["disabled"])


def test_taper_fields_stay_in_sync_when_root_changes(window):
    window.taper_mode.set(True)
    window._on_taper_toggle()
    window.taper_ratio.var.set("0.25")
    window.root_chord.var.set("200")
    window._sync_taper_fields()

    assert float(window.tip_chord.var.get()) == pytest.approx(50.0)


def test_clearance_table_marks_warning_below_threshold(window):
    _set_uniform_small_spars(window, diameter="14")
    window._refresh_preview()

    tags = _row_tags(window)[:len(window.spar_rows)]
    assert len(tags) == len(window.spar_rows)
    assert all("warning" in row for row in tags)
    assert all("error" not in row for row in tags)


def test_spar_gap_column_shows_positive_gap_for_default_example(window):
    values = [
        window.tol_tree.item(item, "values")
        for item in window.tol_tree.get_children()[:len(window.spar_rows)]
    ]

    gaps = [float(row[5]) for row in values]
    assert len(gaps) == len(window.spar_rows)
    assert all(gap > 0 for gap in gaps)
    assert gaps[0] == pytest.approx(gaps[1])
    assert "Spar-spar" in window.tol_status_var.get()


def test_spar_on_spar_overlap_is_error(window):
    for row in window.spar_rows:
        row.root_pct.var.set("25")
        row.tip_pct.var.set("25")
        row.uniform_var.set(True)
        row.diameter.var.set("10")
    window._refresh_preview()

    tags = _row_tags(window)[:len(window.spar_rows)]
    assert all("error" in row for row in tags)

    rows = dict(window._summary_rows())
    assert rows["Minimum spar gap"].startswith("-10.00 mm")
    assert rows["Tolerance status"] == "ERROR - Spar 1 intersects Spar 2"


def test_lower_tolerance_changes_stringer_calculations(window):
    window.stringer_lower_tolerance.var.set("20")
    window._refresh_preview()

    labels = [
        window.tol_tree.item(item, "values")[0]
        for item in window.tol_tree.get_children()
    ]
    assert any(label.startswith("Str") for label in labels)
    assert any(label == "Nose stringer" for label in labels)

    erring_str_rows = [
        item for item in window.tol_tree.get_children()
        if window.tol_tree.item(item, "values")[0].startswith(("Str", "Nose"))
        and "error" in window.tol_tree.item(item, "tags")
    ]
    assert erring_str_rows

    rows = dict(window._summary_rows())
    assert rows["Tolerance status"].startswith("ERROR")
    assert rows["Stringer checks"] != "OK"


def test_clearance_table_marks_error_for_total_intersection(window):
    window.spar_rows[0].diameter.var.set("1000")
    window._refresh_preview()

    tags = _row_tags(window)
    assert "error" in tags[0]


def test_warning_toggle_off_keeps_errors_but_hides_warnings(window):
    _set_uniform_small_spars(window, diameter="10")
    window.warn_clearance.set(False)
    window._refresh_preview()
    assert all("warning" not in row for row in _row_tags(window))

    window.spar_rows[0].diameter.var.set("1000")
    window._refresh_preview()
    assert "error" in _row_tags(window)[0]


def test_clearance_threshold_is_used(window):
    _set_uniform_small_spars(window, diameter="1")

    window.clearance_threshold.var.set("100")
    window._refresh_preview()
    assert all("warning" in row for row in _row_tags(window)[:len(window.spar_rows)])

    window.clearance_threshold.var.set("0")
    window._refresh_preview()
    assert all("warning" not in row for row in _row_tags(window)[:len(window.spar_rows)])


def test_summary_has_important_wing_data(window):
    rows = dict(window._summary_rows())

    assert rows["Span"] == "1200.0 mm"
    assert rows["Root chord"] == "300.0 mm"
    assert rows["Tip chord"] == "150.0 mm"
    assert rows["Taper ratio"] == "0.500"
    assert rows["Sweep"] == "8.0 deg"
    assert rows["Dihedral"] == "3.0 deg"
    assert rows["Ribs"] == "8"
    assert rows["Spars"] == "2"
    assert rows["Stringers"].startswith("5")
    assert "Wing area" in rows
    assert "Aspect ratio" in rows
    assert "Mean chord" in rows
    assert rows["Spar hole clearance"].startswith("1.0 mm")
    assert "Tolerance status" in rows


def test_summary_reports_error_when_spar_does_not_fit(window):
    window.spar_rows[0].diameter.var.set("1000")
    window._refresh_preview()

    rows = dict(window._summary_rows())
    assert rows["Tolerance status"].startswith("ERROR")


def test_summary_reports_ok_when_warnings_disabled_and_clearances_positive(window):
    _set_uniform_small_spars(window, diameter="1")
    window.warn_clearance.set(False)
    window._refresh_preview()

    rows = dict(window._summary_rows())
    assert rows["Tolerance status"].startswith("OK")


def test_reset_3d_view_restores_default_isometric_view(window):
    window.ax_3d.view_init(elev=10, azim=20)
    window._reset_3d_view()

    assert window.ax_3d.elev == pytest.approx(window.DEFAULT_3D_ELEV)
    assert window.ax_3d.azim == pytest.approx(window.DEFAULT_3D_AZIM)
