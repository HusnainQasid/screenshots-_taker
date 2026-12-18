"""Fullscreen translucent drag-to-select region overlay using Tkinter."""

from __future__ import annotations

import tkinter as tk
from typing import Optional

from win32_capture import Rect, get_virtual_screen_rect


def select_screen_region(parent: tk.Misc) -> Optional[Rect]:
    """Show a translucent overlay so the user can drag-select a screen rectangle.

    Returns the selected `Rect` in screen coordinates, or None if cancelled.
    """
    vrect = get_virtual_screen_rect()
    selected: dict[str, Optional[Rect]] = {"rect": None}

    overlay = tk.Toplevel(parent)
    overlay.overrideredirect(True)
    overlay.attributes("-topmost", True)
    overlay.attributes("-alpha", 0.30)
    overlay.configure(bg="#0f172a", cursor="crosshair")
    overlay.geometry(f"{vrect.width}x{vrect.height}+{vrect.left}+{vrect.top}")

    canvas = tk.Canvas(overlay, bg="#0f172a", highlightthickness=0, cursor="crosshair")
    canvas.pack(fill=tk.BOTH, expand=True)

    hint_id = canvas.create_text(
        vrect.width // 2,
        48,
        text="Drag to select your Jupyter Notebook area  •  Press ESC to cancel",
        fill="#f8fafc",
        font=("Segoe UI", 14, "bold"),
    )

    state = {"start_x": 0, "start_y": 0, "box_id": None, "label_id": None}

    def on_press(event: tk.Event) -> None:
        state["start_x"] = event.x
        state["start_y"] = event.y
        if state["box_id"] is not None:
            canvas.delete(state["box_id"])
        if state["label_id"] is not None:
            canvas.delete(state["label_id"])
        state["box_id"] = canvas.create_rectangle(
            event.x, event.y, event.x, event.y, outline="#38bdf8", width=3, fill="#38bdf8", stipple="gray25"
        )
        state["label_id"] = canvas.create_text(
            event.x, max(20, event.y - 16), text="", fill="#ffffff", font=("Segoe UI", 10, "bold"), anchor="sw"
        )

    def on_drag(event: tk.Event) -> None:
        if state["box_id"] is None:
            return
        x0, y0 = state["start_x"], state["start_y"]
        x1, y1 = event.x, event.y
        canvas.coords(state["box_id"], x0, y0, x1, y1)
        w = abs(x1 - x0)
        h = abs(y1 - y0)
        canvas.coords(state["label_id"], min(x0, x1), max(20, min(y0, y1) - 8))
        canvas.itemconfigure(state["label_id"], text=f"{w} × {h} px")

    def on_release(event: tk.Event) -> None:
        x0, y0 = state["start_x"], state["start_y"]
        x1, y1 = event.x, event.y
        left = vrect.left + min(x0, x1)
        top = vrect.top + min(y0, y1)
        right = vrect.left + max(x0, x1)
        bottom = vrect.top + max(y0, y1)
        if (right - left) >= 20 and (bottom - top) >= 20:
            selected["rect"] = Rect(left, top, right, bottom)
        overlay.destroy()

    def on_cancel(_event: tk.Event) -> None:
        selected["rect"] = None
        overlay.destroy()

    canvas.bind("<ButtonPress-1>", on_press)
    canvas.bind("<B1-Motion>", on_drag)
    canvas.bind("<ButtonRelease-1>", on_release)
    overlay.bind("<Escape>", on_cancel)
    overlay.bind("<ButtonPress-3>", on_cancel)

    overlay.focus_force()
    overlay.grab_set()
    parent.wait_window(overlay)
    return selected["rect"]
