"""Tkinter GUI for Jupyter Scroll Screenshot."""

from __future__ import annotations

import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Dict, List, Optional

from region_selector import select_screen_region
from scroller import CaptureConfig, CaptureMode, CaptureResult, ScrollCapturer, ScrollMethod
from win32_capture import Rect, WindowInfo, enable_dpi_awareness, list_visible_windows


def default_output_dir() -> Path:
    pictures = Path.home() / "Pictures"
    if pictures.exists():
        return pictures / "JupyterScreenshots"
    return Path.home() / "JupyterScreenshots"


class ScrollScreenshotApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Jupyter Scroll Screenshot")
        self.root.geometry("620x610")
        self.root.minsize(580, 580)
        self.root.configure(bg="#f8fafc")

        self._windows: List[WindowInfo] = []
        self._window_map: Dict[str, WindowInfo] = {}
        self._selected_region: Optional[Rect] = None
        self._capturer: Optional[ScrollCapturer] = None
        self._worker: Optional[threading.Thread] = None
        self._last_output_folder: Optional[Path] = None

        self._init_vars()
        self._build_styles()
        self._build_ui()
        self._refresh_windows()

    def _init_vars(self) -> None:
        self.var_output_dir = tk.StringVar(value=str(default_output_dir()))
        self.var_prefix = tk.StringVar(value="jupyter")
        self.var_subfolder = tk.BooleanVar(value=True)

        self.var_mode = tk.StringVar(value="fullscreen")
        self.var_window = tk.StringVar(value="")
        self.var_region_label = tk.StringVar(value="No region selected yet")

        self.var_scroll_method = tk.StringVar(value="wheel")
        self.var_notches = tk.IntVar(value=5)
        self.var_delay = tk.DoubleVar(value=0.55)
        self.var_countdown = tk.IntVar(value=3)
        self.var_max_shots = tk.IntVar(value=100)
        self.var_scroll_top = tk.BooleanVar(value=True)
        self.var_auto_stop = tk.BooleanVar(value=True)
        self.var_minimize_on_start = tk.BooleanVar(value=True)

        self.var_status = tk.StringVar(
            value="Ready. Open your Jupyter notebook, then click Start Capture."
        )
        self.var_count = tk.StringVar(value="Saved: 0 screenshots")

    def _build_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass

        style.configure("App.TFrame", background="#f8fafc")
        style.configure("Card.TLabelframe", background="#ffffff")
        style.configure("Card.TLabelframe.Label", font=("Segoe UI", 10, "bold"), foreground="#0f172a")
        style.configure("TLabel", background="#ffffff", foreground="#1e293b", font=("Segoe UI", 9))
        style.configure("Header.TLabel", background="#f8fafc", foreground="#0f172a", font=("Segoe UI", 15, "bold"))
        style.configure("Sub.TLabel", background="#f8fafc", foreground="#475569", font=("Segoe UI", 9))
        style.configure("Status.TLabel", background="#f8fafc", foreground="#0f172a", font=("Segoe UI", 9, "bold"))
        style.configure("TCheckbutton", background="#ffffff", font=("Segoe UI", 9))
        style.configure("TRadiobutton", background="#ffffff", font=("Segoe UI", 9))

    def _build_ui(self) -> None:
        container = ttk.Frame(self.root, style="App.TFrame", padding=16)
        container.pack(fill=tk.BOTH, expand=True)

        ttk.Label(container, text="Jupyter Scroll Screenshot", style="Header.TLabel").pack(anchor="w")
        ttk.Label(
            container,
            text="Automatically scrolls your Jupyter notebook from top to bottom and saves ordered PNGs.",
            style="Sub.TLabel",
        ).pack(anchor="w", pady=(2, 12))

        # --- Output Folder Card ---
        out_frame = ttk.LabelFrame(container, text="1. Save Location & Naming", style="Card.TLabelframe", padding=12)
        out_frame.pack(fill=tk.X, pady=(0, 10))
        out_frame.columnconfigure(1, weight=1)

        ttk.Label(out_frame, text="Folder:").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=3)
        ttk.Entry(out_frame, textvariable=self.var_output_dir).grid(row=0, column=1, sticky="ew", pady=3)
        ttk.Button(out_frame, text="Browse...", command=self._choose_folder).grid(row=0, column=2, padx=(8, 0), pady=3)

        ttk.Label(out_frame, text="Filename prefix:").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=(6, 2))
        row1 = ttk.Frame(out_frame)
        row1.grid(row=1, column=1, columnspan=2, sticky="ew", pady=(6, 2))
        ttk.Entry(row1, textvariable=self.var_prefix, width=18).pack(side=tk.LEFT)
        ttk.Label(row1, text="  ->  e.g. jupyter_001.png, jupyter_002.png", foreground="#64748b").pack(side=tk.LEFT)

        ttk.Checkbutton(
            out_frame,
            text="Create a new timestamped subfolder for each capture run",
            variable=self.var_subfolder,
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(6, 0))

        # --- Target Card ---
        target_frame = ttk.LabelFrame(container, text="2. What to Capture", style="Card.TLabelframe", padding=12)
        target_frame.pack(fill=tk.X, pady=(0, 10))
        target_frame.columnconfigure(1, weight=1)

        modes = ttk.Frame(target_frame)
        modes.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        ttk.Radiobutton(
            modes, text="Full Screen", variable=self.var_mode, value="fullscreen", command=self._update_mode_widgets
        ).pack(side=tk.LEFT, padx=(0, 16))
        ttk.Radiobutton(
            modes, text="Select Region", variable=self.var_mode, value="region", command=self._update_mode_widgets
        ).pack(side=tk.LEFT, padx=(0, 16))
        ttk.Radiobutton(
            modes, text="Target Window", variable=self.var_mode, value="window", command=self._update_mode_widgets
        ).pack(side=tk.LEFT)

        self.btn_select_region = ttk.Button(target_frame, text="Select Area...", command=self._pick_region)
        self.btn_select_region.grid(row=1, column=0, sticky="w", padx=(0, 8), pady=3)
        self.lbl_region = ttk.Label(target_frame, textvariable=self.var_region_label, foreground="#475569")
        self.lbl_region.grid(row=1, column=1, columnspan=2, sticky="w", pady=3)

        ttk.Label(target_frame, text="Window:").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=3)
        self.cmb_window = ttk.Combobox(target_frame, textvariable=self.var_window, state="readonly")
        self.cmb_window.grid(row=2, column=1, sticky="ew", pady=3)
        self.btn_refresh_win = ttk.Button(target_frame, text="Refresh", command=self._refresh_windows)
        self.btn_refresh_win.grid(row=2, column=2, padx=(8, 0), pady=3)

        # --- Scroll Settings Card ---
        scroll_frame = ttk.LabelFrame(container, text="3. Scroll & Timing Settings", style="Card.TLabelframe", padding=12)
        scroll_frame.pack(fill=tk.X, pady=(0, 12))

        grid = ttk.Frame(scroll_frame)
        grid.pack(fill=tk.X)

        ttk.Label(grid, text="Scroll method:").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=4)
        method_box = ttk.Frame(grid)
        method_box.grid(row=0, column=1, columnspan=3, sticky="w", pady=4)
        ttk.Radiobutton(method_box, text="Mouse Wheel (Best for Jupyter)", variable=self.var_scroll_method, value="wheel").pack(side=tk.LEFT, padx=(0, 12))
        ttk.Radiobutton(method_box, text="Page Down key", variable=self.var_scroll_method, value="pagedown").pack(side=tk.LEFT)

        ttk.Label(grid, text="Wheel notches/step:").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Spinbox(grid, from_=1, to=20, textvariable=self.var_notches, width=8).grid(row=1, column=1, sticky="w", pady=4)

        ttk.Label(grid, text="Delay after scroll (s):").grid(row=1, column=2, sticky="w", padx=(18, 8), pady=4)
        ttk.Spinbox(grid, from_=0.1, to=5.0, increment=0.1, textvariable=self.var_delay, width=8).grid(row=1, column=3, sticky="w", pady=4)

        ttk.Label(grid, text="Start countdown (s):").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=4)
        ttk.Spinbox(grid, from_=0, to=15, textvariable=self.var_countdown, width=8).grid(row=2, column=1, sticky="w", pady=4)

        ttk.Label(grid, text="Max screenshots:").grid(row=2, column=2, sticky="w", padx=(18, 8), pady=4)
        ttk.Spinbox(grid, from_=1, to=1000, textvariable=self.var_max_shots, width=8).grid(row=2, column=3, sticky="w", pady=4)

        checks = ttk.Frame(scroll_frame)
        checks.pack(fill=tk.X, pady=(6, 0))
        ttk.Checkbutton(
            checks,
            text="Scroll to top before capturing",
            variable=self.var_scroll_top,
        ).pack(anchor="w")
        ttk.Checkbutton(
            checks,
            text="Auto-stop when bottom of page is reached",
            variable=self.var_auto_stop,
        ).pack(anchor="w")
        ttk.Checkbutton(
            checks,
            text="Minimize this window while capturing",
            variable=self.var_minimize_on_start,
        ).pack(anchor="w")

        # --- Actions & Status ---
        actions = ttk.Frame(container, style="App.TFrame")
        actions.pack(fill=tk.X, pady=(0, 8))

        self.btn_start = tk.Button(
            actions,
            text="Start Capture",
            command=self._start_capture,
            bg="#0284c7",
            fg="#ffffff",
            activebackground="#0369a1",
            activeforeground="#ffffff",
            font=("Segoe UI", 10, "bold"),
            relief=tk.FLAT,
            padx=18,
            pady=8,
            cursor="hand2",
        )
        self.btn_start.pack(side=tk.LEFT)

        self.btn_stop = tk.Button(
            actions,
            text="Stop (ESC)",
            command=self._stop_capture,
            bg="#dc2626",
            fg="#ffffff",
            activebackground="#b91c1c",
            activeforeground="#ffffff",
            font=("Segoe UI", 10, "bold"),
            relief=tk.FLAT,
            padx=14,
            pady=8,
            state=tk.DISABLED,
        )
        self.btn_stop.pack(side=tk.LEFT, padx=(10, 0))

        self.btn_open_folder = ttk.Button(
            actions,
            text="Open Output Folder",
            command=self._open_output_folder,
        )
        self.btn_open_folder.pack(side=tk.RIGHT)

        status_box = ttk.Frame(container, style="App.TFrame")
        status_box.pack(fill=tk.X, pady=(4, 0))
        ttk.Label(status_box, textvariable=self.var_status, style="Status.TLabel", wraplength=570).pack(anchor="w")
        ttk.Label(status_box, textvariable=self.var_count, style="Sub.TLabel").pack(anchor="w", pady=(2, 0))

        self._update_mode_widgets()

    def _update_mode_widgets(self) -> None:
        mode = self.var_mode.get()
        self.btn_select_region.configure(state=tk.NORMAL if mode == "region" else tk.DISABLED)
        self.cmb_window.configure(state="readonly" if mode == "window" else tk.DISABLED)
        self.btn_refresh_win.configure(state=tk.NORMAL if mode == "window" else tk.DISABLED)

    def _choose_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.var_output_dir.get() or str(Path.home()))
        if chosen:
            self.var_output_dir.set(chosen)

    def _refresh_windows(self) -> None:
        self._windows = [
            w for w in list_visible_windows() if "Jupyter Scroll Screenshot" not in w.title
        ]
        self._window_map.clear()
        labels: List[str] = []
        preferred_idx = 0
        keywords = ("jupyter", "notebook", "jupyterlab", "chrome", "edge", "firefox", "code")

        for idx, win in enumerate(self._windows):
            label = f"{win.title}  ({win.rect.width}x{win.rect.height})"
            # Disambiguate duplicate titles
            if label in self._window_map:
                label = f"{win.title} [{win.hwnd}]"
            self._window_map[label] = win
            labels.append(label)

        for idx, label in enumerate(labels):
            lower = label.lower()
            if any(k in lower for k in keywords):
                preferred_idx = idx
                break

        self.cmb_window["values"] = labels
        if labels:
            self.var_window.set(labels[preferred_idx])
        else:
            self.var_window.set("")

    def _pick_region(self) -> None:
        self.root.iconify()
        self.root.update()
        rect = select_screen_region(self.root)
        self.root.deiconify()
        self.root.lift()
        if rect is not None:
            self._selected_region = rect
            self.var_region_label.set(
                f"Selected: {rect.width}x{rect.height} at ({rect.left}, {rect.top})"
            )

    def _build_config(self) -> Optional[CaptureConfig]:
        out_str = self.var_output_dir.get().strip()
        if not out_str:
            messagebox.showwarning("Missing Folder", "Please select an output folder.")
            return None

        mode: CaptureMode = self.var_mode.get()  # type: ignore[assignment]
        region = None
        hwnd = None

        if mode == "region":
            if self._selected_region is None:
                messagebox.showwarning("No Region Selected", "Click 'Select Area...' first to pick a region.")
                return None
            region = self._selected_region
        elif mode == "window":
            selected_label = self.var_window.get()
            win = self._window_map.get(selected_label)
            if win is None:
                messagebox.showwarning("No Window Selected", "Please select a target window from the list.")
                return None
            hwnd = win.hwnd

        scroll_method: ScrollMethod = self.var_scroll_method.get()  # type: ignore[assignment]

        return CaptureConfig(
            output_dir=Path(out_str),
            mode=mode,
            region=region,
            window_hwnd=hwnd,
            prefix=self.var_prefix.get() or "jupyter",
            create_subfolder=bool(self.var_subfolder.get()),
            scroll_method=scroll_method,
            wheel_notches=max(1, int(self.var_notches.get())),
            scroll_delay=max(0.1, float(self.var_delay.get())),
            countdown_seconds=max(0, int(self.var_countdown.get())),
            max_shots=max(1, int(self.var_max_shots.get())),
            scroll_to_top=bool(self.var_scroll_top.get()),
            auto_stop=bool(self.var_auto_stop.get()),
        )

    def _start_capture(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        config = self._build_config()
        if config is None:
            return

        self._set_running_ui(True)
        self.var_count.set("Saved: 0 screenshots")

        if self.var_minimize_on_start.get():
            self.root.iconify()

        self._capturer = ScrollCapturer(
            config=config,
            on_status=lambda msg: self.root.after(0, lambda m=msg: self.var_status.set(m)),
            on_shot=lambda idx, _path: self.root.after(
                0, lambda n=idx: self.var_count.set(f"Saved: {n} screenshot{'s' if n != 1 else ''}")
            ),
        )

        def worker() -> None:
            try:
                result = self._capturer.run()  # type: ignore[union-attr]
                self.root.after(0, lambda r=result: self._on_capture_finished(r, None))
            except Exception as exc:
                self.root.after(0, lambda e=exc: self._on_capture_finished(None, e))

        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()

    def _stop_capture(self) -> None:
        if self._capturer is not None:
            self._capturer.request_stop()
            self.var_status.set("Stopping...")

    def _set_running_ui(self, running: bool) -> None:
        self.btn_start.configure(state=tk.DISABLED if running else tk.NORMAL)
        self.btn_stop.configure(state=tk.NORMAL if running else tk.DISABLED)

    def _on_capture_finished(self, result: Optional[CaptureResult], error: Optional[Exception]) -> None:
        self._set_running_ui(False)
        if self.var_minimize_on_start.get():
            self.root.deiconify()
            self.root.lift()

        if error is not None:
            self.var_status.set(f"Error: {error}")
            messagebox.showerror("Capture Failed", str(error))
            return

        assert result is not None
        self._last_output_folder = result.output_folder
        count = len(result.saved_files)
        self.var_count.set(f"Saved: {count} screenshot{'s' if count != 1 else ''} in {result.output_folder}")
        if result.stopped_reason == "cancelled":
            self.var_status.set(f"Stopped by user. Saved {count} screenshots.")
        elif result.stopped_reason == "reached_bottom":
            self.var_status.set(f"Finished! Reached bottom and saved {count} ordered screenshots.")
        elif result.stopped_reason == "max_shots_reached":
            self.var_status.set(f"Reached max shots limit ({count} saved).")
        else:
            self.var_status.set(f"Finished! Saved {count} screenshots.")

    def _open_output_folder(self) -> None:
        target = self._last_output_folder or Path(self.var_output_dir.get().strip() or ".")
        target.mkdir(parents=True, exist_ok=True)
        os.startfile(str(target))  # type: ignore[attr-defined]


def launch_gui() -> None:
    enable_dpi_awareness()
    root = tk.Tk()
    ScrollScreenshotApp(root)
    root.mainloop()
