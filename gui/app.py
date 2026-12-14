"""
AutoWing interactive app.

Left panel: parameter form (root/tip airfoil, planform, structure).
Right side: a notebook with a live-preview tab (root vs tip airfoil /
planform / 3D wing) and a calculations tab (taper ratio, spar clearance).

Kept as a thin orchestration layer -- all the real logic lives in core/,
viz/, and cad/, so this file only wires widgets to those modules.
"""
from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk, messagebox

import matplotlib
matplotlib.use("TkAgg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

from core.geometry import WingGeometry, WingParams
from core.structure import StructureLayout, StructureParams
from core.calculations import taper_ratio, spar_clearance
from viz.plots import plot_root_tip_comparison, plot_planform, plot_wing_3d
from cad import solidworks_api
from gui.widgets import LabeledEntry, SparRow


class AutoWingApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("AutoWing — NACA Wing Structure Generator")
        self.geometry("1350x760")
        self.minsize(1100, 650)

        self.spar_rows: list[SparRow] = []

        self._build_layout()
        self._add_spar_row(root_pct=25, tip_pct=30)   # front spar, sweeps back
        self._add_spar_row(root_pct=60, tip_pct=60)   # rear spar, uniform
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
        calc_tab = ttk.Frame(right)
        right.add(preview_tab, text="Preview")
        right.add(calc_tab, text="Calculations")

        self._build_form(form)
        self._build_preview(preview_tab)
        self._build_calculations(calc_tab)

    def _build_form(self, parent):
        ttk.Label(parent, text="Airfoil", font=("", 11, "bold")).pack(anchor="w", pady=(0, 4))
        self.naca_root = LabeledEntry(parent, "Root NACA code", "4415", cast=str)
        self.naca_root.pack(anchor="w", pady=2)

        self.same_airfoil = tk.BooleanVar(value=False)
        ttk.Checkbutton(parent, text="Same airfoil at root and tip",
                         variable=self.same_airfoil,
                         command=self._on_same_airfoil_toggle).pack(anchor="w", pady=(2, 2))

        self.naca_tip = LabeledEntry(parent, "Tip NACA code", "2408", cast=str)
        self.naca_tip.pack(anchor="w", pady=2)

        ttk.Separator(parent).pack(fill="x", pady=8)
        ttk.Label(parent, text="Planform", font=("", 11, "bold")).pack(anchor="w", pady=(0, 4))
        self.root_chord = LabeledEntry(parent, "Root chord (mm)", 300)
        self.tip_chord = LabeledEntry(parent, "Tip chord (mm)", 150)
        self.span = LabeledEntry(parent, "Span (mm)", 1200)
        self.sweep = LabeledEntry(parent, "Sweep (deg)", 8)
        self.dihedral = LabeledEntry(parent, "Dihedral (deg)", 3)
        self.twist = LabeledEntry(parent, "Geometric twist (deg)", -3)
        for w in (self.root_chord, self.tip_chord, self.span, self.sweep,
                   self.dihedral, self.twist):
            w.pack(anchor="w", pady=2)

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

        self.sw_button = ttk.Button(parent, text="Send to SolidWorks →",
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
        self.fig = plt.Figure(figsize=(8, 6))
        self.ax_compare = self.fig.add_subplot(221)
        self.ax_planform = self.fig.add_subplot(223)
        self.ax_3d = self.fig.add_subplot(122, projection="3d")
        self.fig.tight_layout()

        self.canvas = FigureCanvasTkAgg(self.fig, master=parent)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

    def _build_calculations(self, parent):
        pad = ttk.Frame(parent, padding=16)
        pad.pack(fill="both", expand=True)

        ttk.Label(pad, text="Planform", font=("", 12, "bold")).pack(anchor="w")
        self.taper_var = tk.StringVar(value="—")
        ttk.Label(pad, textvariable=self.taper_var, font=("", 10)).pack(anchor="w", pady=(2, 12))

        ttk.Label(pad, text="Spar clearance", font=("", 12, "bold")).pack(anchor="w")
        ttk.Label(pad, text="Local airfoil thickness minus spar diameter, split per side.\n"
                            "Negative means the spar doesn't physically fit there.",
                  foreground="#555").pack(anchor="w", pady=(2, 8))

        columns = ("spar", "root_thick", "root_clear", "tip_thick", "tip_clear")
        self.calc_tree = ttk.Treeview(pad, columns=columns, show="headings", height=8)
        headings = {
            "spar": "Spar", "root_thick": "Root thickness (mm)",
            "root_clear": "Root clearance (mm)", "tip_thick": "Tip thickness (mm)",
            "tip_clear": "Tip clearance (mm)",
        }
        for col in columns:
            self.calc_tree.heading(col, text=headings[col])
            self.calc_tree.column(col, width=150, anchor="center")
        self.calc_tree.pack(fill="x")
        self.calc_tree.tag_configure("interference", foreground="#d1242f")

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
        self.naca_tip.entry.state(["disabled"] if same else ["!disabled"])
        if same:
            self.naca_tip.var.set(self.naca_root.var.get())

    # ---------- data flow ----------

    def _read_params(self) -> tuple[WingParams, StructureParams]:
        if self.same_airfoil.get():
            self.naca_tip.var.set(self.naca_root.var.get())
        wing = WingParams(
            naca_root=self.naca_root.get(),
            naca_tip=self.naca_tip.get(),
            root_chord=self.root_chord.get(),
            tip_chord=self.tip_chord.get(),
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

    def _refresh_preview(self):
        try:
            wing_params, struct_params = self._read_params()
            self._geometry = WingGeometry(wing_params)
            self._structure = StructureLayout(struct_params, self._geometry.p.semi_span())
        except Exception as exc:
            messagebox.showerror("Invalid input", str(exc))
            return

        plot_root_tip_comparison(self.ax_compare, self._geometry.root_airfoil,
                                  self._geometry.tip_airfoil)
        plot_planform(self.ax_planform, self._geometry, self._structure)
        plot_wing_3d(self.ax_3d, self._geometry, self._structure,
                     show_spars=self.show_spars_3d.get())
        self.fig.tight_layout()
        self.canvas.draw()

        self._refresh_calculations(wing_params)
        self.status_var.set("Preview updated.")

    def _refresh_calculations(self, wing_params: WingParams):
        ratio = taper_ratio(wing_params)
        self.taper_var.set(f"Taper ratio (tip/root chord): {ratio:.3f}")

        self.calc_tree.delete(*self.calc_tree.get_children())
        for i, row in enumerate(self.spar_rows):
            spar = row.to_spar()
            clearance = spar_clearance(self._geometry, spar)
            tags = ("interference",) if not clearance.fits else ()
            self.calc_tree.insert("", "end", tags=tags, values=(
                f"Spar {i + 1}",
                f"{clearance.root_thickness_mm:.2f}",
                f"{clearance.root_clearance_mm:.2f}",
                f"{clearance.tip_thickness_mm:.2f}",
                f"{clearance.tip_clearance_mm:.2f}",
            ))

    def _send_to_solidworks(self):
        if not hasattr(self, "_geometry"):
            self._refresh_preview()

        def worker():
            try:
                self.status_var.set("Connecting to SolidWorks...")
                session = solidworks_api.SolidWorksSession()
                solidworks_api.build_wing_part(
                    session, self._geometry, self._structure,
                    status_cb=lambda m: self.status_var.set(m),
                )
                self.status_var.set("Wing sent to SolidWorks.")
            except solidworks_api.SolidWorksError as exc:
                self.status_var.set("SolidWorks error (see popup).")
                messagebox.showerror("SolidWorks error", str(exc))

        threading.Thread(target=worker, daemon=True).start()


def main():
    app = AutoWingApp()
    app.mainloop()


if __name__ == "__main__":
    main()
