"""
Small reusable Tkinter widgets used by gui/app.py. Kept separate so the app
orchestration file doesn't get cluttered with widget plumbing.
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from core.structure import Spar


class LabeledEntry(ttk.Frame):
    """A label + entry pair with a typed getter."""

    def __init__(self, parent, label: str, default, cast=float, width=10, label_width=20, **kwargs):
        super().__init__(parent)
        self.cast = cast
        ttk.Label(self, text=label, width=label_width).pack(side="left")
        self.var = tk.StringVar(value=str(default))
        self.entry = ttk.Entry(self, textvariable=self.var, width=width, **kwargs)
        self.entry.pack(side="left")

    def get(self):
        return self.cast(self.var.get())

    def set_enabled(self, enabled: bool):
        self.entry.state(["!disabled"] if enabled else ["disabled"])


class SparRow(ttk.Frame):
    """One spar's editor row: root %, tip % (linked to a uniform checkbox),
    and diameter. When "uniform" is checked, the tip field is disabled and
    mirrors the root value -- e.g. a spar fixed at 25% chord along the whole
    span. Unchecked lets root/tip differ, e.g. front spar 25% at root
    sweeping back to 30% at the tip."""

    def __init__(self, parent, on_remove, root_pct=25, tip_pct=25, diameter=6.0):
        super().__init__(parent, relief="groove", borderwidth=1, padding=4)
        self._on_remove = on_remove

        top = ttk.Frame(self)
        top.pack(fill="x")
        self.uniform_var = tk.BooleanVar(value=(root_pct == tip_pct))
        ttk.Checkbutton(top, text="Uniform", variable=self.uniform_var,
                         command=self._on_uniform_toggle).pack(side="left")
        ttk.Button(top, text="X", width=2, command=self._remove).pack(side="right")

        self.root_pct = LabeledEntry(self, "Root chord %", root_pct, width=6, label_width=14)
        self.root_pct.pack(anchor="w", pady=1)
        self.tip_pct = LabeledEntry(self, "Tip chord %", tip_pct, width=6, label_width=14)
        self.tip_pct.pack(anchor="w", pady=1)
        self.diameter = LabeledEntry(self, "Diameter (mm)", diameter, width=6, label_width=14)
        self.diameter.pack(anchor="w", pady=1)

        self._on_uniform_toggle()

    def _on_uniform_toggle(self):
        uniform = self.uniform_var.get()
        self.tip_pct.set_enabled(not uniform)
        if uniform:
            self.tip_pct.var.set(self.root_pct.var.get())

    def _remove(self):
        self._on_remove(self)

    def to_spar(self) -> Spar:
        root_frac = self.root_pct.get() / 100.0
        tip_frac = (root_frac if self.uniform_var.get() else self.tip_pct.get() / 100.0)
        return Spar(root_frac=root_frac, tip_frac=tip_frac, diameter=self.diameter.get())


class StringerRow(ttk.Frame):
    """One stringer's editor row: chord position %, upper/lower side
    checkboxes, and orientation. Edge-to-skin (the nose case) puts the
    thin 3 mm side on the skin with the long side pointing into the wing;
    unchecked is the flat default with the long side flat on the skin."""

    def __init__(self, parent, on_remove, position_pct=50, upper=True, lower=False,
                 edge_to_skin=False, root_thickness=3.0, root_length=8.0,
                 tip_thickness=3.0, tip_length=4.0):
        super().__init__(parent, relief="groove", borderwidth=1, padding=4)
        self._on_remove = on_remove

        top = ttk.Frame(self)
        top.pack(fill="x")
        self.upper_var = tk.BooleanVar(value=upper)
        self.lower_var = tk.BooleanVar(value=lower)
        ttk.Checkbutton(top, text="Upper", variable=self.upper_var).pack(side="left")
        ttk.Checkbutton(top, text="Lower", variable=self.lower_var).pack(side="left")
        ttk.Button(top, text="X", width=2, command=self._remove).pack(side="right")

        self.edge_var = tk.BooleanVar(value=edge_to_skin)
        ttk.Checkbutton(
            top, text="3 mm side on skin (nose)", variable=self.edge_var
        ).pack(side="left", padx=(10, 0))

        self.position_pct = LabeledEntry(
            self, "Position (% chord)", position_pct, width=6, label_width=16
        )
        self.position_pct.pack(anchor="w", pady=1)

        dims = ttk.Frame(self)
        dims.pack(anchor="w", pady=1)
        self.root_thickness = LabeledEntry(dims, "Root T", root_thickness, width=5, label_width=7)
        self.root_thickness.pack(side="left")
        self.root_length = LabeledEntry(dims, "Root L", root_length, width=5, label_width=7)
        self.root_length.pack(side="left", padx=(8, 0))
        self.tip_thickness = LabeledEntry(dims, "Tip T", tip_thickness, width=5, label_width=7)
        self.tip_thickness.pack(side="left", padx=(8, 0))
        self.tip_length = LabeledEntry(dims, "Tip L", tip_length, width=5, label_width=7)
        self.tip_length.pack(side="left", padx=(8, 0))

    def _remove(self):
        self._on_remove(self)

    def to_stringer(self):
        """Return this stringer's spec dict (own root/tip sizes)."""
        return {
            "frac": self.position_pct.get() / 100.0,
            "upper": self.upper_var.get(),
            "lower": self.lower_var.get(),
            "edge": self.edge_var.get(),
            "nose": False,
            "thickness_root": self.root_thickness.get(),
            "length_root": self.root_length.get(),
            "thickness_tip": self.tip_thickness.get(),
            "length_tip": self.tip_length.get(),
        }
