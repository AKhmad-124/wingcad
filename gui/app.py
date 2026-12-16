"""
AutoWing interactive app.

Left panel: parameter form (root/tip airfoil, planform, structure).
Right side: a notebook with live previews, tolerance checks, and a wing
summary.

Kept as a thin orchestration layer -- all the real logic lives in core/,
viz/, and cad/, so this file only wires widgets to those modules.
"""
from __future__ import annotations

import math
import threading
import tkinter as tk
from tkinter import ttk, messagebox

import matplotlib
matplotlib.use("TkAgg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

from core.geometry import WingGeometry, WingParams
from core.structure import StructureLayout, StructureParams
from core.calculations import (
    ClearanceStatus,
    aspect_ratio,
    full_span,
    mean_chord,
    resolve_chords,
    spar_clearance,
    spar_pair_clearances,
    stringer_tolerance_check,
    taper_ratio,
    wing_area,
)
from viz.plots import (
    plot_root_tip_comparison,
    plot_planform,
    plot_spar_section,
    plot_wing_3d,
)
from cad import solidworks_api
from gui.widgets import LabeledEntry, SparRow, StringerRow


class AutoWingApp(tk.Tk):
    DEFAULT_3D_ELEV = 30.0
    DEFAULT_3D_AZIM = -60.0

    def __init__(self):
        super().__init__()
        self.title("AutoWing - NACA Wing Structure Generator")
        self.geometry("1350x760")
        self.minsize(1100, 650)

        self.spar_rows: list[SparRow] = []
        self.stringer_rows: list[StringerRow] = []
        self._syncing_taper = False
        self._warn_enabled = True
        self._threshold = 5.0
        self._hole_clearance = 1.0
        self._show_stringers = True
        self._stringer_side_tolerance = 1.0
        self._stringer_lower_tolerance = 1.0
        self._stringers = []

        self._build_layout()
        self._add_spar_row(root_pct=25, tip_pct=30)   # front spar, sweeps back
        self._add_spar_row(root_pct=60, tip_pct=60)   # rear spar, uniform
        self._reset_stringers_to_defaults()
        self._refresh_preview()

    # ---------- layout ----------

    def _build_layout(self):
        root = ttk.Frame(self, padding=10)
        root.pack(fill="both", expand=True)

        form_container = ttk.Frame(root)
        form_container.pack(side="left", fill="y", padx=(0, 12))

        canvas = tk.Canvas(form_container, width=310, highlightthickness=0)
        scrollbar = ttk.Scrollbar(form_container, orient="vertical", command=canvas.yview)
        form = ttk.Frame(canvas)
        form.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=form, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="y")
        scrollbar.pack(side="left", fill="y")

        right = ttk.Notebook(root)
        right.pack(side="left", fill="both", expand=True)
        self.notebook = right

        preview_tab = ttk.Frame(right)
        stringer_tab = ttk.Frame(right)
        tolerance_tab = ttk.Frame(right)
        summary_tab = ttk.Frame(right)
        right.add(preview_tab, text="Preview")
        right.add(stringer_tab, text="Stringers")
        right.add(tolerance_tab, text="Tolerances")
        right.add(summary_tab, text="Summary")

        self._build_form(form)
        self._build_preview(preview_tab)
        self._build_stringers(stringer_tab)
        self._build_tolerances(tolerance_tab)
        self._build_summary(summary_tab)

    def _build_form(self, parent):
        self.airfoil_section = ttk.Frame(parent)
        self.airfoil_section.pack(fill="x", pady=(0, 2))
        ttk.Label(self.airfoil_section, text="Airfoil", font=("", 11, "bold")).pack(anchor="w", pady=(0, 4))
        self.naca_root = LabeledEntry(self.airfoil_section, "Root NACA code", "4415", cast=str)
        self.naca_root.pack(anchor="w", pady=2)

        self.same_airfoil = tk.BooleanVar(value=False)
        ttk.Checkbutton(self.airfoil_section, text="Same airfoil at root and tip",
                         variable=self.same_airfoil,
                         command=self._on_same_airfoil_toggle).pack(anchor="w", pady=(2, 2))

        self.naca_tip = LabeledEntry(self.airfoil_section, "Tip NACA code", "2415", cast=str)
        self.naca_tip.pack(anchor="w", pady=2)

        self._planform_separator = ttk.Separator(parent)
        self._planform_separator.pack(fill="x", pady=8)
        ttk.Label(parent, text="Planform", font=("", 11, "bold")).pack(anchor="w", pady=(0, 4))
        self.root_chord = LabeledEntry(parent, "Root chord (mm)", 300)
        self.root_chord.pack(anchor="w", pady=2)

        self.taper_mode = tk.BooleanVar(value=False)
        ttk.Checkbutton(parent, text="Specify taper ratio (tip chord follows)",
                         variable=self.taper_mode,
                         command=self._on_taper_toggle).pack(anchor="w", pady=(2, 2))

        self.taper_ratio = LabeledEntry(parent, "Taper ratio (tip/root)", 0.5)
        self.taper_ratio.pack(anchor="w", pady=2)

        self.tip_chord = LabeledEntry(parent, "Tip chord (mm)", 150)
        self.tip_chord.pack(anchor="w", pady=2)

        self.span = LabeledEntry(parent, "Span (mm)", 1200)
        self.sweep = LabeledEntry(parent, "Sweep (deg)", 8)
        self.dihedral = LabeledEntry(parent, "Dihedral (deg)", 3)
        self.twist = LabeledEntry(parent, "Geometric twist (deg)", -3)
        for w in (self.span, self.sweep, self.dihedral, self.twist):
            w.pack(anchor="w", pady=2)

        self.root_chord.var.trace_add("write", self._on_chord_input_changed)
        self.taper_ratio.var.trace_add("write", self._on_chord_input_changed)
        self.tip_chord.var.trace_add("write", self._on_chord_input_changed)
        self.taper_ratio.set_enabled(False)
        self._sync_taper_ratio_from_tip()

        ttk.Separator(parent).pack(fill="x", pady=8)
        ttk.Label(parent, text="Ribs", font=("", 11, "bold")).pack(anchor="w", pady=(0, 4))
        self.rib_count = LabeledEntry(parent, "Rib count", 8, cast=int)
        self.rib_count.pack(anchor="w", pady=2)
        self.rib_thickness = LabeledEntry(parent, "Rib thickness (mm)", 3)
        self.rib_thickness.pack(anchor="w", pady=2)

        ttk.Separator(parent).pack(fill="x", pady=8)
        ttk.Label(parent, text="Spars (circular)", font=("", 11, "bold")).pack(anchor="w", pady=(0, 4))
        self.spar_container = ttk.Frame(parent)
        self.spar_container.pack(fill="x", pady=2)
        ttk.Button(parent, text="+ Add spar", command=lambda: self._add_spar_row()).pack(
            anchor="w", pady=(2, 0))

        self.show_spars_3d = tk.BooleanVar(value=True)
        ttk.Checkbutton(parent, text="Show spars in 3D preview",
                         variable=self.show_spars_3d,
                         command=self._refresh_preview).pack(anchor="w", pady=(8, 0))

        ttk.Separator(parent).pack(fill="x", pady=8)
        ttk.Button(parent, text="Update preview", command=self._refresh_preview).pack(
            fill="x", pady=(4, 2))

        self.sw_button = ttk.Button(parent, text="Send to SolidWorks",
                                     command=self._send_to_solidworks)
        self.sw_button.pack(fill="x", pady=2)
        if not solidworks_api.is_available():
            self.sw_button.state(["disabled"])
            ttk.Label(parent, text="(SolidWorks automation needs the\n"
                                    "Windows build with SolidWorks installed)",
                      foreground="#888", font=("", 8)).pack(anchor="w", pady=(2, 0))

        self.status_var = tk.StringVar(value="Ready.")
        ttk.Label(parent, textvariable=self.status_var, wraplength=280,
                  foreground="#555").pack(anchor="w", pady=(10, 10))

    def _build_preview(self, parent):
        controls = ttk.Frame(parent)
        controls.pack(fill="x", padx=8, pady=(6, 0))
        ttk.Button(controls, text="Reset 3D view",
                   command=self._reset_3d_view).pack(side="left")

        self.fig = plt.Figure(figsize=(8, 6))
        self.ax_compare = self.fig.add_subplot(221)
        self.ax_planform = self.fig.add_subplot(223)
        self.ax_3d = self.fig.add_subplot(122, projection="3d")
        self.fig.tight_layout(rect=(0.0, 0.0, 0.96, 1.0))

        self.canvas = FigureCanvasTkAgg(self.fig, master=parent)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self._reset_3d_view()

    def _build_tolerances(self, parent):
        pad = ttk.Frame(parent, padding=16)
        pad.pack(fill="both", expand=True)

        ttk.Label(pad, text="Spar clearance", font=("", 12, "bold")).pack(anchor="w")
        ttk.Label(
            pad,
            text=("Clearance = (local airfoil thickness - spar diameter) / 2. "
                  "Positive means the spar fits inside the skin.\n"
                  "Warning (yellow text): the spar fits, but one or more clearances "
                  "are below the minimum tolerance.\n"
                  "Error (red text): the spar is larger than the local airfoil and "
                  "intersects the skin."),
            foreground="#555",
            justify="left",
            wraplength=850,
        ).pack(anchor="w", pady=(2, 6))

        ttk.Label(
            pad,
            text=("Akhmad's note: 5 mm is the practical minimum clearance. "
                  "From experience, anything above this is easy to fit and assemble."),
            foreground="#1a7f37",
            justify="left",
            wraplength=850,
            font=("", 9, "italic"),
        ).pack(anchor="w", pady=(0, 8))

        controls = ttk.Frame(pad)
        controls.pack(fill="x", pady=(0, 8))
        self.warn_clearance = tk.BooleanVar(value=True)
        ttk.Checkbutton(controls, text="Warn on small clearance",
                         variable=self.warn_clearance,
                         command=self._refresh_preview).pack(side="left")
        self.clearance_threshold = LabeledEntry(
            controls, "Warning below (mm)", 5.0, width=8, label_width=18
        )
        self.clearance_threshold.pack(side="left", padx=(16, 6))
        self.clearance_threshold.entry.bind("<Return>", lambda _e: self._refresh_preview())
        ttk.Button(controls, text="Apply", command=self._refresh_preview).pack(side="left")

        hole_controls = ttk.Frame(pad)
        hole_controls.pack(fill="x", pady=(0, 8))
        self.hole_clearance = LabeledEntry(
            hole_controls, "Spar hole clearance added (mm)", 1.0, width=8, label_width=30
        )
        self.hole_clearance.pack(side="left")
        self.hole_clearance.entry.bind("<Return>", lambda _e: self._refresh_preview())
        ttk.Label(
            hole_controls,
            text="Keep at 1 mm so the spars slide in easily.",
            foreground="#1a7f37",
            font=("", 9, "italic"),
        ).pack(side="left", padx=(12, 0))

        self.tol_status_var = tk.StringVar(value="")
        ttk.Label(pad, textvariable=self.tol_status_var, foreground="#555").pack(
            anchor="w", pady=(0, 6))

        self.tol_fig = plt.Figure(figsize=(8, 2.6))
        self.ax_tol_root = self.tol_fig.add_subplot(121)
        self.ax_tol_tip = self.tol_fig.add_subplot(122)
        self.tol_canvas = FigureCanvasTkAgg(self.tol_fig, master=pad)
        self.tol_canvas.get_tk_widget().pack(fill="x", pady=(0, 8))

        columns = (
            "spar", "root_thick", "root_clear", "tip_thick", "tip_clear",
            "spar_gap", "status",
        )
        self.tol_tree = ttk.Treeview(pad, columns=columns, show="headings", height=7)
        headings = {
            "spar": "Spar",
            "root_thick": "Root thickness (mm)",
            "root_clear": "Root clearance (mm)",
            "tip_thick": "Tip thickness (mm)",
            "tip_clear": "Tip clearance (mm)",
            "spar_gap": "Min spar gap (mm)",
            "status": "Status",
        }
        for col in columns:
            self.tol_tree.heading(col, text=headings[col])
            self.tol_tree.column(col, width=118, anchor="center")
        self.tol_tree.tag_configure("warning", foreground="#b58100")
        self.tol_tree.tag_configure("error", foreground="#d1242f")
        self.tol_tree.pack(fill="both", expand=True)
        # The figure is created with a fixed size, but the canvas widget
        # resizes with the window. Bind <Configure> so the figure follows
        # the widget pixel size; otherwise the drawing stays slightly
        # smaller than the widget after a window resize.
        self._bind_tol_resize()

    def _bind_tol_resize(self):
        widget = self.tol_canvas.get_tk_widget()

        def on_resize(event):
            # Delegate to the canvas resize, which updates both the figure
            # size and the Tk photo size. Setting the figure size alone
            # (the old handler) left the photo sized for the old widget,
            # so the right-hand subplot was clipped outside the canvas
            # after a window resize (tip section missing bug).
            if event.width < 50 or event.height < 50:
                return
            self.tol_canvas.resize(event)
            self.tol_fig.tight_layout()
            self.tol_canvas.draw_idle()

        widget.bind("<Configure>", on_resize)

    def _build_summary(self, parent):
        pad = ttk.Frame(parent, padding=16)
        pad.pack(fill="both", expand=True)

        ttk.Label(pad, text="Wing summary", font=("", 12, "bold")).pack(anchor="w")
        self.summary_status_var = tk.StringVar(value="OK")
        self.summary_status_label = ttk.Label(
            pad, textvariable=self.summary_status_var, font=("", 10, "bold")
        )
        self.summary_status_label.pack(anchor="w", pady=(2, 8))

        columns = ("parameter", "value")
        self.summary_tree = ttk.Treeview(pad, columns=columns, show="headings", height=18)
        self.summary_tree.heading("parameter", text="Parameter")
        self.summary_tree.heading("value", text="Value")
        self.summary_tree.column("parameter", width=230, anchor="w")
        self.summary_tree.column("value", width=460, anchor="w")
        self.summary_tree.pack(fill="both", expand=True)

    def _build_stringers(self, parent):
        pad = ttk.Frame(parent, padding=16)
        pad.pack(fill="both", expand=True)

        header = ttk.Frame(pad)
        header.pack(fill="x", pady=(0, 6))
        text_frame = ttk.Frame(header)
        text_frame.pack(side="left", fill="y", padx=(0, 16))
        ttk.Label(text_frame, text="Stringers", font=("", 12, "bold")).pack(anchor="w")
        ttk.Label(
            text_frame,
            text=("Longitudinal wood strips that hold the skin between the ribs.\n"
                  "Flat (default): the long side lies on the skin for a bigger glue "
                  "area, thickness into the wing.\n"
                  "Nose: the 3 mm side lies on the skin and the long side points "
                  "into the wing, because the nose is sharp."),
            foreground="#555",
            justify="left",
            wraplength=440,
        ).pack(anchor="w", pady=(2, 6))

        ttk.Label(
            text_frame,
            text=("Every stringer has its own root and tip sizes (for example "
                  "8 mm long at the root and 4 mm at the tip). The nose "
                  "stringer has its own settings too."),
            foreground="#555",
            justify="left",
            wraplength=440,
        ).pack(anchor="w", pady=(0, 2))

        diag_frame = ttk.Frame(header)
        diag_frame.pack(side="left", fill="both", expand=True)
        ttk.Label(diag_frame, text="Tolerance expansion", font=("", 11, "bold")).pack(anchor="w", pady=(0, 2))
        self.diag_fig = plt.Figure(figsize=(6, 1.6))
        self.ax_diag = self.diag_fig.add_subplot(111)
        self.diag_canvas = FigureCanvasTkAgg(self.diag_fig, master=diag_frame)
        # Fixed figure height: the diagram must not expand and squeeze the
        # properties below it when the window is resized.
        self.diag_canvas.get_tk_widget().pack(fill="x")

        ttk.Separator(pad).pack(fill="x", pady=4)
        left = ttk.Frame(pad)
        left.pack(fill="x")

        show_controls = ttk.Frame(left)
        show_controls.pack(fill="x", pady=(2, 6))
        self.show_stringers = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            show_controls, text="Show stringers", variable=self.show_stringers,
            command=self._refresh_preview,
        ).pack(side="left")
        self.stringer_side_tolerance = LabeledEntry(
            show_controls, "Side tolerance (mm)", 1.0, width=8, label_width=20
        )
        self.stringer_side_tolerance.pack(side="left", padx=(16, 0))
        self.stringer_side_tolerance.entry.bind("<Return>", lambda _e: self._refresh_preview())
        self.stringer_side_tolerance.entry.bind("<FocusOut>", lambda _e: self._refresh_preview())
        self.stringer_lower_tolerance = LabeledEntry(
            show_controls, "Lower tolerance (mm)", 1.0, width=8, label_width=21
        )
        self.stringer_lower_tolerance.pack(side="left", padx=(16, 0))
        self.stringer_lower_tolerance.entry.bind("<Return>", lambda _e: self._refresh_preview())
        self.stringer_lower_tolerance.entry.bind("<FocusOut>", lambda _e: self._refresh_preview())

        nose_frame = ttk.Frame(left, relief="groove", borderwidth=1, padding=6)
        nose_frame.pack(fill="x", pady=(0, 8))
        self.nose_stringer = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            nose_frame,
            text="Nose stringer (dead center on the nose, 3 mm side on skin)",
            variable=self.nose_stringer,
            command=self._refresh_preview,
        ).pack(anchor="w")
        nose_dims = ttk.Frame(nose_frame)
        nose_dims.pack(anchor="w", pady=(4, 0))
        self.nose_root_thickness = LabeledEntry(nose_dims, "Root T", 3.0, width=5, label_width=7)
        self.nose_root_thickness.pack(side="left")
        self.nose_root_length = LabeledEntry(nose_dims, "Root L", 8.0, width=5, label_width=7)
        self.nose_root_length.pack(side="left", padx=(8, 0))
        self.nose_tip_thickness = LabeledEntry(nose_dims, "Tip T", 3.0, width=5, label_width=7)
        self.nose_tip_thickness.pack(side="left", padx=(8, 0))
        self.nose_tip_length = LabeledEntry(nose_dims, "Tip L", 4.0, width=5, label_width=7)
        self.nose_tip_length.pack(side="left", padx=(8, 0))
        for entry in (
            self.nose_root_thickness, self.nose_root_length,
            self.nose_tip_thickness, self.nose_tip_length,
        ):
            entry.entry.bind("<Return>", lambda _e: self._refresh_preview())

        ttk.Separator(left).pack(fill="x", pady=4)
        ttk.Label(left, text="Stringer positions", font=("", 11, "bold")).pack(anchor="w", pady=(0, 4))
        scroll_frame = ttk.Frame(left)
        scroll_frame.pack(fill="x", pady=2)
        rows_canvas = tk.Canvas(scroll_frame, height=120, highlightthickness=0)
        rows_scrollbar = ttk.Scrollbar(
            scroll_frame, orient="vertical", command=rows_canvas.yview
        )
        self.stringer_container = ttk.Frame(rows_canvas)
        self.stringer_container.bind(
            "<Configure>",
            lambda e: rows_canvas.configure(scrollregion=rows_canvas.bbox("all")),
        )
        container_window = rows_canvas.create_window(
            (0, 0), window=self.stringer_container, anchor="nw"
        )

        def _stretch_rows(event):
            # Keep each stringer row the full width of the properties area
            # instead of leaving it at its minimum requested width.
            if event.width > 1:
                rows_canvas.itemconfigure(container_window, width=event.width)

        rows_canvas.bind("<Configure>", _stretch_rows)
        rows_canvas.configure(yscrollcommand=rows_scrollbar.set)
        rows_canvas.pack(side="left", fill="both", expand=True)
        rows_scrollbar.pack(side="right", fill="y")
        ttk.Button(
            left, text="+ Add stringer", command=lambda: self._add_stringer_row()
        ).pack(anchor="w", pady=(4, 0))

        ttk.Label(
            left,
            text="The 80% stringer side is still to be decided.",
            foreground="#1a7f37",
            font=("", 9, "italic"),
        ).pack(anchor="w", pady=(6, 0))

        ttk.Separator(pad).pack(fill="x", pady=6)
        ttk.Label(pad, text="Sections with stringers", font=("", 11, "bold")).pack(anchor="w", pady=(0, 2))
        self.str_fig = plt.Figure(figsize=(8, 1.55))
        self.ax_str_root = self.str_fig.add_subplot(121)
        self.ax_str_tip = self.str_fig.add_subplot(122)
        self.str_canvas = FigureCanvasTkAgg(self.str_fig, master=pad)
        # Fixed figure height for the same reason as the diagram above:
        # the drawing area must not take height away from the properties.
        self.str_canvas.get_tk_widget().pack(fill="x")

    # ---------- stringer rows ----------

    def _add_stringer_row(self, position_pct=50, upper=True, lower=False, edge_to_skin=False):
        row = StringerRow(
            self.stringer_container, on_remove=self._remove_stringer_row,
            position_pct=position_pct, upper=upper, lower=lower,
            edge_to_skin=edge_to_skin,
        )
        row.pack(fill="x", pady=2)
        self.stringer_rows.append(row)

    def _remove_stringer_row(self, row: StringerRow):
        if len(self.stringer_rows) <= 1:
            messagebox.showinfo("AutoWing", "At least one stringer is required.")
            return
        self.stringer_rows.remove(row)
        row.destroy()
        self._refresh_preview()

    def _reset_stringers_to_defaults(self):
        for row in list(self.stringer_rows):
            row.destroy()
        self.stringer_rows.clear()
        self._add_stringer_row(position_pct=20, upper=True, lower=False)
        self._add_stringer_row(position_pct=25, upper=False, lower=True)
        self._add_stringer_row(position_pct=50, upper=True, lower=True)
        self._add_stringer_row(position_pct=80, upper=False, lower=True)

    def _validate_stringer_dims(self, values, label_prefix="Stringer"):
        labels = ("root thickness", "root length", "tip thickness", "tip length")
        for label, value in zip(labels, values):
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{label_prefix} {label} must be a finite number above zero.")

    def _read_stringer_settings(self):
        side_tolerance = self.stringer_side_tolerance.get()
        lower_tolerance = self.stringer_lower_tolerance.get()
        if not math.isfinite(side_tolerance) or side_tolerance < 0:
            raise ValueError("Stringer side tolerance must be a finite number >= 0.")
        if not math.isfinite(lower_tolerance) or lower_tolerance < 0:
            raise ValueError("Stringer lower tolerance must be a finite number >= 0.")
        stringers = []
        if self.nose_stringer.get():
            nose_dims = (
                self.nose_root_thickness.get(),
                self.nose_root_length.get(),
                self.nose_tip_thickness.get(),
                self.nose_tip_length.get(),
            )
            self._validate_stringer_dims(nose_dims, "Nose stringer")
            stringers.append({
                "frac": 0.0, "upper": True, "lower": True,
                "edge": True, "nose": True,
                "thickness_root": nose_dims[0], "length_root": nose_dims[1],
                "thickness_tip": nose_dims[2], "length_tip": nose_dims[3],
            })
        for row in self.stringer_rows:
            spec = row.to_stringer()
            frac = spec["frac"]
            if not math.isfinite(frac) or not 0.0 <= frac <= 1.0:
                raise ValueError("Stringer position must be between 0 and 100 % chord.")
            if not (spec["upper"] or spec["lower"]):
                raise ValueError("Each stringer needs Upper, Lower, or both selected.")
            self._validate_stringer_dims((
                spec["thickness_root"], spec["length_root"],
                spec["thickness_tip"], spec["length_tip"],
            ))
            stringers.append(spec)
        return self.show_stringers.get(), side_tolerance, lower_tolerance, stringers

    def _stringer_drawings(self):
        if not self._show_stringers:
            return None
        return [dict(spec) for spec in self._stringers]

    def _draw_stringer_sections(self):
        if not hasattr(self, "str_fig") or not hasattr(self, "_geometry"):
            return
        semi = self._geometry.p.semi_span()
        plot_spar_section(
            self.ax_str_root, self._geometry, self._structure, 0.0,
            title=f"Root section ({self._geometry.p.naca_root})",
            stringers=self._stringer_drawings(),
        )
        plot_spar_section(
            self.ax_str_tip, self._geometry, self._structure, semi,
            title=f"Tip section ({self._geometry.p.naca_tip})",
            stringers=self._stringer_drawings(),
        )
        self.str_fig.tight_layout()
        self.str_canvas.draw_idle()

    def _draw_tolerance_diagram(self):
        """Schematic in the Stringers tab: tolerance adds half each side
        and the full amount downward, nothing upward (flush with skin)."""
        if not hasattr(self, "diag_fig"):
            return
        ax = self.ax_diag
        ax.clear()
        ax.axis("off")
        side = float(self._stringer_side_tolerance)
        lower = float(self._stringer_lower_tolerance)
        # Schematic units: bar 40 wide x 18 deep, tolerances exaggerated x3.
        half_w, depth = 20.0, 18.0
        side_px = side * 3.0
        lower_px = lower * 3.0
        # Skin surface line.
        ax.plot([-38, 38], [0, 0], color="#1f6feb", linewidth=2.5)
        # Below the line at the far left so it cannot collide with the
        # centered "up" label when the diagram is short and wide.
        ax.text(-56, -1.5, "skin surface", fontsize=9, color="#1f6feb", va="top")
        # Expanded (tolerance) rectangle, dashed, top flush with skin.
        expanded = [
            (-half_w - side_px, 0.0), (half_w + side_px, 0.0),
            (half_w + side_px, -(depth + lower_px)),
            (-half_w - side_px, -(depth + lower_px)),
            (-half_w - side_px, 0.0),
        ]
        ex = [p[0] for p in expanded]
        ez = [p[1] for p in expanded]
        ax.plot(ex, ez, color="#d1242f", linewidth=1.6, linestyle="--")
        # Actual stringer rectangle, solid.
        bar = [
            (-half_w, 0.0), (half_w, 0.0), (half_w, -depth), (-half_w, -depth),
            (-half_w, 0.0),
        ]
        bx = [p[0] for p in bar]
        bz = [p[1] for p in bar]
        ax.fill(bx, bz, color="#8a5a2b", alpha=0.35)
        ax.plot(bx, bz, color="#8a5a2b", linewidth=2.0)
        # Side arrows (half tolerance each side).
        for x_edge, x_out, align in (
            (-half_w, -half_w - side_px, "right"),
            (half_w, half_w + side_px, "left"),
        ):
            ax.annotate(
                "", xy=(x_out, -depth / 2), xytext=(x_edge, -depth / 2),
                arrowprops=dict(arrowstyle="<->", color="#d1242f", lw=1.4),
            )
        ax.text(0, -(depth + lower_px) - 5, f"side tol {side:.1f} mm (half each side)",
                ha="center", va="top", fontsize=9, color="#d1242f")
        # Lower arrow (full tolerance down).
        ax.annotate(
            "", xy=(half_w + side_px + 4, -(depth + lower_px)),
            xytext=(half_w + side_px + 4, -depth),
            arrowprops=dict(arrowstyle="<->", color="#d1242f", lw=1.4),
        )
        ax.text(half_w + side_px + 6, -(depth + lower_px / 2),
                f"lower +{lower:.1f} mm", fontsize=9,
                color="#d1242f", va="center")
        ax.text(0, 8, "up: +0 (flush with skin)", ha="center", fontsize=9,
                color="#1a7f37")
        ax.set_xlim(-58, 86)
        ax.set_ylim(-38, 14)
        ax.set_aspect("equal")
        self.diag_fig.tight_layout()
        self.diag_canvas.draw_idle()

    # ---------- spar rows ----------

    def _add_spar_row(self, root_pct=25, tip_pct=25, diameter=6.0):
        row = SparRow(self.spar_container, on_remove=self._remove_spar_row,
                       root_pct=root_pct, tip_pct=tip_pct, diameter=diameter)
        row.pack(fill="x", pady=2)
        self.spar_rows.append(row)

    def _remove_spar_row(self, row: SparRow):
        if len(self.spar_rows) <= 1:
            messagebox.showinfo("AutoWing", "At least one spar is required.")
            return
        self.spar_rows.remove(row)
        row.destroy()
        self._refresh_preview()

    def _on_same_airfoil_toggle(self):
        same = self.same_airfoil.get()
        self.naca_tip.set_enabled(not same)
        if same:
            self.naca_tip.var.set(self.naca_root.var.get())

    # ---------- taper mode ----------

    def _on_chord_input_changed(self, *_):
        if self._syncing_taper:
            return
        if self.taper_mode.get():
            self._sync_taper_fields()
        else:
            self._sync_taper_ratio_from_tip()

    def _on_taper_toggle(self):
        self._syncing_taper = True
        try:
            if self.taper_mode.get():
                self.tip_chord.set_enabled(False)
                self.taper_ratio.set_enabled(True)
            else:
                self.tip_chord.set_enabled(True)
                self.taper_ratio.set_enabled(False)
        finally:
            self._syncing_taper = False

        if self.taper_mode.get():
            self._sync_taper_fields()
        else:
            self._sync_taper_ratio_from_tip()

    def _sync_taper_fields(self):
        if not self.taper_mode.get() or self._syncing_taper:
            return
        self._syncing_taper = True
        try:
            root = self.root_chord.get()
            ratio = self.taper_ratio.get()
            self.tip_chord.var.set(f"{root * ratio:.6g}")
        except (ValueError, tk.TclError):
            pass
        finally:
            self._syncing_taper = False

    def _sync_taper_ratio_from_tip(self):
        if self.taper_mode.get() or self._syncing_taper:
            return
        self._syncing_taper = True
        try:
            root = self.root_chord.get()
            tip = self.tip_chord.get()
            if root > 0:
                self.taper_ratio.var.set(f"{tip / root:.6g}")
        except (ValueError, tk.TclError):
            pass
        finally:
            self._syncing_taper = False

    # ---------- data flow ----------

    def _read_params(self) -> tuple[WingParams, StructureParams]:
        if self.same_airfoil.get():
            self.naca_tip.var.set(self.naca_root.var.get())

        if self.taper_mode.get():
            root_chord, tip_chord = resolve_chords(
                self.root_chord.get(), self.tip_chord.get(), True, self.taper_ratio.get()
            )
        else:
            root_chord, tip_chord = resolve_chords(
                self.root_chord.get(), self.tip_chord.get(), False, 0.0
            )

        wing = WingParams(
            naca_root=self.naca_root.get(),
            naca_tip=self.naca_tip.get(),
            root_chord=root_chord,
            tip_chord=tip_chord,
            span=self.span.get(),
            sweep_deg=self.sweep.get(),
            dihedral_deg=self.dihedral.get(),
            twist_deg=self.twist.get(),
        )
        structure = StructureParams(
            spars=[row.to_spar() for row in self.spar_rows],
            rib_count=self.rib_count.get(),
            rib_thickness=self.rib_thickness.get(),
        )
        return wing, structure

    def _read_tolerance_settings(self):
        threshold = self.clearance_threshold.get()
        if not math.isfinite(threshold) or threshold < 0:
            raise ValueError("Warning threshold must be a finite number >= 0.")
        hole_clearance = self.hole_clearance.get()
        if not math.isfinite(hole_clearance) or hole_clearance < 0:
            raise ValueError("Spar hole clearance must be a finite number >= 0.")
        return self.warn_clearance.get(), threshold, hole_clearance

    def _refresh_preview(self):
        try:
            wing_params, struct_params = self._read_params()
            self._warn_enabled, self._threshold, self._hole_clearance = (
                self._read_tolerance_settings()
            )
            (
                self._show_stringers,
                self._stringer_side_tolerance,
                self._stringer_lower_tolerance,
                self._stringers,
            ) = self._read_stringer_settings()
            self._geometry = WingGeometry(wing_params)
            self._structure = StructureLayout(struct_params, self._geometry.p.semi_span())
        except Exception as exc:
            messagebox.showerror("Invalid input", str(exc))
            return

        plot_root_tip_comparison(self.ax_compare, self._geometry.root_airfoil,
                                  self._geometry.tip_airfoil)
        plot_planform(
            self.ax_planform, self._geometry, self._structure,
            stringers=self._stringer_drawings(),
        )
        plot_wing_3d(self.ax_3d, self._geometry, self._structure,
                     show_spars=self.show_spars_3d.get())
        self.fig.tight_layout(rect=(0.0, 0.0, 0.96, 1.0))
        self.canvas.draw()

        self._refresh_tolerances()
        self._draw_stringer_sections()
        self._draw_tolerance_diagram()
        self._refresh_summary()
        self.status_var.set("Preview updated.")

    def _clearance_rows(self):
        if not hasattr(self, "_geometry"):
            return []
        rows = []
        for i, row in enumerate(self.spar_rows):
            spar = row.to_spar()
            clearance = spar_clearance(self._geometry, spar)
            status = clearance.status(self._threshold, self._warn_enabled)
            rows.append((i, spar, clearance, status))
        return rows

    def _spar_pair_rows(self):
        if not hasattr(self, "_geometry"):
            return []
        return spar_pair_clearances(
            self._geometry, [row.to_spar() for row in self.spar_rows]
        )

    def _stringer_check(self):
        if not hasattr(self, "_geometry"):
            return [], []
        return stringer_tolerance_check(
            self._geometry,
            self._stringers,
            [row.to_spar() for row in self.spar_rows],
            self._stringer_side_tolerance,
            self._stringer_lower_tolerance,
        )

    def _stringer_issues(self):
        return self._stringer_check()[1]

    def _refresh_tolerances(self):
        self.tol_tree.delete(*self.tol_tree.get_children())
        pair_rows = self._spar_pair_rows()
        min_gap = {}
        pair_status = {}
        rank = {ClearanceStatus.OK: 0, ClearanceStatus.WARNING: 1, ClearanceStatus.ERROR: 2}
        for pair in pair_rows:
            status = pair.status(self._threshold, self._warn_enabled)
            for idx in (pair.first_index, pair.second_index):
                if idx not in min_gap or pair.gap_mm < min_gap[idx]:
                    min_gap[idx] = pair.gap_mm
                if rank[status] > rank.get(pair_status.get(idx, ClearanceStatus.OK), 0):
                    pair_status[idx] = status

        stringer_rows, stringer_issues = self._stringer_check()
        stringer_spar_errors = {
            issue.spar_index for issue in stringer_issues
            if issue.kind == "spar_intersection" and issue.spar_index is not None
        }

        warn_count = 0
        error_count = 0
        for i, _spar, clearance, skin_status in self._clearance_rows():
            status = skin_status
            neighbour = pair_status.get(i, ClearanceStatus.OK)
            if rank[neighbour] > rank[status]:
                status = neighbour
            if i in stringer_spar_errors:
                status = ClearanceStatus.ERROR
            tags = ()
            if status is ClearanceStatus.ERROR:
                tags = ("error",)
                error_count += 1
            elif status is ClearanceStatus.WARNING:
                tags = ("warning",)
                warn_count += 1
            gap_text = f"{min_gap[i]:.2f}" if i in min_gap else "-"
            self.tol_tree.insert("", "end", tags=tags, values=(
                f"Spar {i + 1}",
                f"{clearance.root_thickness_mm:.2f}",
                f"{clearance.root_clearance_mm:.2f}",
                f"{clearance.tip_thickness_mm:.2f}",
                f"{clearance.tip_clearance_mm:.2f}",
                gap_text,
                status.value.upper(),
            ))

        def _fmt(value):
            return "-" if value is None else f"{value:.2f}"

        for srow in stringer_rows:
            if srow.side == "nose":
                label = "Nose stringer"
            else:
                side_label = "U" if srow.side == "upper" else "L"
                label = f"Str {srow.frac * 100:.0f}% {side_label}"
            tags = ("error",) if srow.status is ClearanceStatus.ERROR else ()
            self.tol_tree.insert("", "end", tags=tags, values=(
                label,
                _fmt(srow.root_thickness_mm),
                _fmt(srow.root_remaining_mm),
                _fmt(srow.tip_thickness_mm),
                _fmt(srow.tip_remaining_mm),
                _fmt(srow.min_spar_gap_mm),
                srow.status.value.upper(),
            ))

        if pair_rows:
            worst = min(pair_rows, key=lambda p: p.gap_mm)
            pair_text = (
                f"Spar-spar min gap {worst.gap_mm:.2f} mm "
                f"(Spar {worst.first_index + 1}-{worst.second_index + 1})"
            )
            if worst.intersects:
                pair_text = (
                    f"Spar-spar OVERLAP (Spar {worst.first_index + 1}-"
                    f"Spar {worst.second_index + 1}) {worst.gap_mm:.2f} mm"
                )
        else:
            pair_text = "Spar-spar n/a"
        if stringer_issues:
            stringer_text = f"Stringer errors: {len(stringer_issues)} ({stringer_issues[0].message})"
        else:
            stringer_text = "Stringer checks OK"
        self.tol_status_var.set(
            f"{len(self.spar_rows)} spar(s): {warn_count} warning(s), "
            f"{error_count} error(s), minimum {self._threshold:.1f} mm | "
            f"{pair_text} | {stringer_text}"
        )
        self._draw_tolerance_sections()

    def _draw_tolerance_sections(self):
        if not hasattr(self, "_geometry") or not hasattr(self, "_structure"):
            return
        semi = self._geometry.p.semi_span()
        plot_spar_section(
            self.ax_tol_root, self._geometry, self._structure, 0.0,
            title=f"Root section ({self._geometry.p.naca_root})",
            stringers=self._stringer_drawings(),
        )
        plot_spar_section(
            self.ax_tol_tip, self._geometry, self._structure, semi,
            title=f"Tip section ({self._geometry.p.naca_tip})",
            stringers=self._stringer_drawings(),
        )
        self.tol_fig.tight_layout()
        self.tol_canvas.draw_idle()

    def _tolerance_summary(self):
        pair_rows = self._spar_pair_rows()
        pair_errors = [
            p for p in pair_rows
            if p.status(self._threshold, self._warn_enabled) is ClearanceStatus.ERROR
        ]
        if pair_errors:
            p = pair_errors[0]
            return (
                ClearanceStatus.ERROR,
                f"ERROR - Spar {p.first_index + 1} intersects Spar {p.second_index + 1}",
            )
        stringer_issues = self._stringer_issues()
        if stringer_issues:
            return ClearanceStatus.ERROR, f"ERROR - {stringer_issues[0].message}"
        rows = self._clearance_rows()
        errors = [i for i, _s, _c, status in rows if status is ClearanceStatus.ERROR]
        warnings = [i for i, _s, _c, status in rows if status is ClearanceStatus.WARNING]
        if errors:
            return ClearanceStatus.ERROR, f"ERROR - Spar {errors[0] + 1} intersects the skin"
        if warnings:
            return (
                ClearanceStatus.WARNING,
                f"WARNING - {len(warnings)} spar(s) below the "
                f"{self._threshold:.1f} mm minimum clearance",
            )
        pair_warnings = [
            p for p in pair_rows
            if p.status(self._threshold, self._warn_enabled) is ClearanceStatus.WARNING
        ]
        if pair_warnings:
            p = pair_warnings[0]
            return (
                ClearanceStatus.WARNING,
                f"WARNING - Spar {p.first_index + 1} and Spar {p.second_index + 1} "
                f"are only {p.gap_mm:.1f} mm apart",
            )
        return ClearanceStatus.OK, "OK - all clearances pass"

    def _summary_rows(self):
        if not hasattr(self, "_geometry") or not hasattr(self, "_structure"):
            return []
        params = self._geometry.p
        structure = self._structure
        _status, message = self._tolerance_summary()
        pair_rows = self._spar_pair_rows()
        if pair_rows:
            worst_pair = min(pair_rows, key=lambda p: p.gap_mm)
            spar_gap_text = (
                f"{worst_pair.gap_mm:.2f} mm "
                f"(Spar {worst_pair.first_index + 1} to Spar {worst_pair.second_index + 1})"
            )
            if worst_pair.intersects:
                spar_gap_text += " OVERLAP"
        else:
            spar_gap_text = "n/a (fewer than 2 spars)"
        return [
            ("Span", f"{full_span(params):.1f} mm"),
            ("Semi-span", f"{params.semi_span():.1f} mm"),
            ("Root chord", f"{params.root_chord:.1f} mm"),
            ("Tip chord", f"{params.tip_chord:.1f} mm"),
            ("Taper ratio", f"{taper_ratio(params):.3f}"),
            ("Wing area", f"{wing_area(params) / 1e6:.4f} m^2"),
            ("Aspect ratio", f"{aspect_ratio(params):.2f}"),
            ("Mean chord", f"{mean_chord(params):.1f} mm"),
            ("Sweep", f"{params.sweep_deg:.1f} deg"),
            ("Dihedral", f"{params.dihedral_deg:.1f} deg"),
            ("Twist", f"{params.twist_deg:.1f} deg"),
            ("Root airfoil", params.naca_root),
            ("Tip airfoil", params.naca_tip),
            ("Ribs", f"{max(2, structure.p.rib_count)}"),
            ("Rib spacing", f"{structure.rib_spacing():.1f} mm"),
            ("Rib thickness", f"{structure.p.rib_thickness:.1f} mm"),
            ("Spars", f"{len(structure.p.spars)}"),
            ("Stringers", f"{len(self._stringers)} (per-stringer sizes), "
                          f"side tol {self._stringer_side_tolerance:.1f} mm, "
                          f"lower tol {self._stringer_lower_tolerance:.1f} mm, "
                          f"{'shown' if self._show_stringers else 'hidden'}"),
            ("Spar hole clearance", f"{self._hole_clearance:.1f} mm added to spar diameter"),
            ("Minimum spar gap", spar_gap_text),
            ("Stringer checks", "OK" if not self._stringer_issues()
             else f"{len(self._stringer_issues())} error(s)"),
            ("Tolerance status", message),
        ]

    def _refresh_summary(self):
        self.summary_tree.delete(*self.summary_tree.get_children())
        for label, value in self._summary_rows():
            self.summary_tree.insert("", "end", values=(label, value))

        status, message = self._tolerance_summary()
        self.summary_status_var.set(message)
        color = {
            ClearanceStatus.OK: "#1a7f37",
            ClearanceStatus.WARNING: "#bf8700",
            ClearanceStatus.ERROR: "#d1242f",
        }[status]
        self.summary_status_label.configure(foreground=color)

    # ---------- 3D view ----------

    def _reset_3d_view(self):
        """Return the 3D preview to its original isometric orientation."""
        self.ax_3d.view_init(elev=self.DEFAULT_3D_ELEV, azim=self.DEFAULT_3D_AZIM)
        if hasattr(self, "canvas"):
            self.canvas.draw_idle()

    # ---------- SolidWorks ----------

    def _send_to_solidworks(self):
        if not hasattr(self, "_geometry"):
            self._refresh_preview()

        import queue
        try:
            import pythoncom
        except ImportError:
            pythoncom = None

        status_queue = queue.Queue()

        def queue_status(msg):
            status_queue.put(msg)

        def pump():
            try:
                while True:
                    msg = status_queue.get_nowait()
                    if msg is None:
                        break
                    self.status_var.set(msg)
            except queue.Empty:
                pass
            self.after(0, pump)

        def worker():
            if pythoncom is not None:
                try:
                    pythoncom.CoInitialize()
                except Exception:
                    pass
            try:
                session = solidworks_api.SolidWorksSession()
                solidworks_api.build_wing_part(
                    session, self._geometry, self._structure,
                    status_cb=queue_status,
                    spar_hole_clearance_mm=self._hole_clearance,
                    stringers=self._stringer_drawings(),
                    stringer_side_tolerance_mm=self._stringer_side_tolerance,
                    stringer_lower_tolerance_mm=self._stringer_lower_tolerance,
                )
                queue_status("Wing sent to SolidWorks.")
            except Exception as exc:
                queue_status(f"SolidWorks error: {exc}")
                messagebox.showerror("SolidWorks error", str(exc))
            finally:
                if pythoncom is not None:
                    try:
                        pythoncom.CoUninitialize()
                    except Exception:
                        pass

        threading.Thread(target=worker, daemon=True).start()
        self.after(0, pump)


def main():
    app = AutoWingApp()
    app.mainloop()


if __name__ == "__main__":
    main()
