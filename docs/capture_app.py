"""
Capture the Preview, Stringers, and Tolerances tabs for the README.

Run from the project root on a Windows desktop session:

    python docs/capture_app.py
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import Path
import sys
import time

# Keep Tk and the screen grab in the same (physical) pixel coordinates on
# high-DPI displays.
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except (AttributeError, OSError):
    pass

from PIL import ImageGrab

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gui.app import AutoWingApp

OUT_DIR = ROOT / "docs" / "preview"


def _window_handle(app: AutoWingApp) -> int:
    parent = ctypes.windll.user32.GetParent(app.winfo_id())
    return parent or app.winfo_id()


def capture(app: AutoWingApp, name: str):
    app.update_idletasks()
    app.update()
    time.sleep(0.6)

    rect = wintypes.RECT()
    hwnd = _window_handle(app)
    ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))

    image = ImageGrab.grab(
        bbox=(rect.left, rect.top, rect.right, rect.bottom),
        all_screens=True,
    )
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / name
    image.save(path)
    print(f"wrote {path} ({image.width}x{image.height})")


def main():
    app = AutoWingApp()
    app.geometry("1350x760+40+40")
    app.attributes("-topmost", True)
    app.lift()
    app.focus_force()
    app.update()

    app.notebook.select(0)
    capture(app, "app-preview.png")

    app.notebook.select(1)  # Stringers tab
    capture(app, "app-stringers.png")

    app.notebook.select(2)  # Tolerances tab (Stringers is now tab 1)
    capture(app, "app-tolerances.png")

    app.destroy()


if __name__ == "__main__":
    main()
