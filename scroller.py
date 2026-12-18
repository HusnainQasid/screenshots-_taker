"""Scroll-and-capture session engine with ordered saving and bottom detection."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Literal, Optional, Tuple

from win32_capture import (
    Rect,
    VK_NEXT,
    VK_PRIOR,
    capture_rect_bgra,
    encode_bgra_to_png,
    focus_window,
    get_primary_screen_rect,
    get_window_rect,
    is_escape_pressed,
    scroll_mouse_wheel,
    send_key,
    set_cursor_pos,
)

ScrollMethod = Literal["wheel", "pagedown"]
CaptureMode = Literal["fullscreen", "region", "window"]


@dataclass
class CaptureConfig:
    output_dir: Path
    mode: CaptureMode = "fullscreen"
    region: Optional[Rect] = None
    window_hwnd: Optional[int] = None
    prefix: str = "shot"
    create_subfolder: bool = True
    scroll_method: ScrollMethod = "wheel"
    wheel_notches: int = 5
    scroll_delay: float = 0.55
    countdown_seconds: int = 3
    max_shots: int = 100
    scroll_to_top: bool = True
    auto_stop: bool = True
    diff_threshold: float = 0.0015  # 0.15% sampled channel change tolerance


@dataclass
class CaptureResult:
    output_folder: Path
    saved_files: List[Path] = field(default_factory=list)
    stopped_reason: str = "completed"


def compute_frame_diff_ratio(prev_bgra: bytes, curr_bgra: bytes, sample_step: int = 128) -> float:
    """Estimate fraction of sampled bytes that differ meaningfully between two frames.

    Ignores tiny 1-2 LSB compression/antialiasing jitter and small areas like a
    blinking cursor when `diff_threshold` is around 0.0015.
    """
    if len(prev_bgra) != len(curr_bgra) or not prev_bgra:
        return 1.0

    prev_view = memoryview(prev_bgra)[::sample_step]
    curr_view = memoryview(curr_bgra)[::sample_step]
    total = len(prev_view)
    if total == 0:
        return 1.0

    if prev_view == curr_view:
        return 0.0

    changed = sum(1 for a, b in zip(prev_view, curr_view) if abs(a - b) > 4)
    return changed / total


class ScrollCapturer:
    """Coordinates countdown, optional scroll-to-top, scrolling, and ordered PNG saving."""

    def __init__(
        self,
        config: CaptureConfig,
        on_status: Optional[Callable[[str], None]] = None,
        on_shot: Optional[Callable[[int, Path], None]] = None,
        capture_fn: Callable[[Rect], Tuple[bytes, int, int]] = capture_rect_bgra,
        encode_fn: Callable[[bytes, int, int], bytes] = encode_bgra_to_png,
        scroll_wheel_fn: Callable[[int, Optional[int], Optional[int]], None] = scroll_mouse_wheel,
        send_key_fn: Callable[[int], None] = send_key,
        set_cursor_fn: Callable[[int, int], None] = set_cursor_pos,
        focus_fn: Callable[[int], bool] = focus_window,
        window_rect_fn: Callable[[int], Optional[Rect]] = get_window_rect,
        screen_rect_fn: Callable[[], Rect] = get_primary_screen_rect,
        escape_fn: Callable[[], bool] = is_escape_pressed,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self.on_status = on_status or (lambda _msg: None)
        self.on_shot = on_shot or (lambda _idx, _path: None)
        self._capture = capture_fn
        self._encode = encode_fn
        self._scroll_wheel = scroll_wheel_fn
        self._send_key = send_key_fn
        self._set_cursor = set_cursor_fn
        self._focus = focus_fn
        self._window_rect = window_rect_fn
        self._screen_rect = screen_rect_fn
        self._escape_pressed = escape_fn
        self._sleep = sleep_fn
        self._stop_event = threading.Event()

    def request_stop(self) -> None:
        self._stop_event.set()

    def _should_stop(self) -> bool:
        return self._stop_event.is_set() or self._escape_pressed()

    def _interruptible_sleep(self, seconds: float) -> bool:
        """Sleep in short slices so ESC/Stop cancels immediately. Returns False if stopped."""
        end = time.monotonic() + max(0.0, seconds)
        while time.monotonic() < end:
            if self._should_stop():
                return False
            self._sleep(min(0.05, max(0.0, end - time.monotonic())))
        return not self._should_stop()

    def _resolve_target_rect(self) -> Rect:
        if self.config.mode == "region" and self.config.region is not None:
            return self.config.region
        if self.config.mode == "window" and self.config.window_hwnd is not None:
            rect = self._window_rect(self.config.window_hwnd)
            if rect is not None and rect.width > 0 and rect.height > 0:
                return rect
            raise RuntimeError("Selected target window is no longer available.")
        return self._screen_rect()

    def _prepare_output_folder(self) -> Path:
        base = Path(self.config.output_dir)
        if self.config.create_subfolder:
            stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            prefix = self._safe_prefix()
            folder = base / f"{prefix}_{stamp}"
        else:
            folder = base
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _safe_prefix(self) -> str:
        raw = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in self.config.prefix.strip())
        return raw or "shot"

    def _scroll_step(self, direction: Literal["up", "down"], rect: Rect, wheel_override: Optional[int] = None) -> None:
        cx, cy = rect.center
        if self.config.scroll_method == "pagedown":
            self._set_cursor(cx, cy)
            self._send_key(VK_PRIOR if direction == "up" else VK_NEXT)
        else:
            notches = wheel_override if wheel_override is not None else max(1, int(self.config.wheel_notches))
            delta = notches if direction == "up" else -notches
            self._scroll_wheel(delta, cx, cy)

    def _scroll_to_top(self, rect: Rect) -> bool:
        """Scroll upwards until two consecutive frames match or cap is hit."""
        self.on_status("Scrolling to top...")
        step_pause = 0.12 if self.config.scroll_method == "wheel" else 0.15
        prev_bgra, _, _ = self._capture(rect)
        unchanged = 0

        for _ in range(60):
            if self._should_stop():
                return False
            self._scroll_step("up", rect, wheel_override=12)
            if not self._interruptible_sleep(step_pause):
                return False
            curr_bgra, _, _ = self._capture(rect)
            diff = compute_frame_diff_ratio(prev_bgra, curr_bgra)
            if diff <= self.config.diff_threshold:
                unchanged += 1
                if unchanged >= 2:
                    break
            else:
                unchanged = 0
            prev_bgra = curr_bgra

        return self._interruptible_sleep(0.3)

    def run(self) -> CaptureResult:
        folder = self._prepare_output_folder()
        result = CaptureResult(output_folder=folder)

        # Countdown so the user can focus their Jupyter notebook window
        for sec in range(max(0, int(self.config.countdown_seconds)), 0, -1):
            if self._should_stop():
                result.stopped_reason = "cancelled"
                return result
            self.on_status(f"Starting in {sec}s... Focus your Jupyter window (ESC to cancel)")
            if not self._interruptible_sleep(1.0):
                result.stopped_reason = "cancelled"
                return result

        if self.config.mode == "window" and self.config.window_hwnd is not None:
            self.on_status("Focusing target window...")
            self._focus(self.config.window_hwnd)
            if not self._interruptible_sleep(0.35):
                result.stopped_reason = "cancelled"
                return result

        rect = self._resolve_target_rect()

        if self.config.scroll_to_top:
            if not self._scroll_to_top(rect):
                result.stopped_reason = "cancelled"
                return result

        prefix = self._safe_prefix()
        digits = max(3, len(str(self.config.max_shots)))
        prev_bgra: Optional[bytes] = None
        unchanged_streak = 0
        shot_num = 0

        for step in range(max(1, int(self.config.max_shots))):
            if self._should_stop():
                result.stopped_reason = "cancelled"
                return result

            rect = self._resolve_target_rect()
            bgra, w, h = self._capture(rect)

            if prev_bgra is not None and self.config.auto_stop:
                diff = compute_frame_diff_ratio(prev_bgra, bgra)
                if diff <= self.config.diff_threshold:
                    unchanged_streak += 1
                    if unchanged_streak >= 2:
                        result.stopped_reason = "reached_bottom"
                        self.on_status(f"Reached bottom! Saved {shot_num} screenshots.")
                        return result
                    # Scroll once more without saving duplicate frame
                    self._scroll_step("down", rect)
                    if not self._interruptible_sleep(self.config.scroll_delay):
                        result.stopped_reason = "cancelled"
                        return result
                    continue
                unchanged_streak = 0

            shot_num += 1
            filename = f"{prefix}_{shot_num:0{digits}d}.png"
            out_path = folder / filename
            png_bytes = self._encode(bgra, w, h)
            with open(out_path, "wb") as f:
                f.write(png_bytes)

            result.saved_files.append(out_path)
            prev_bgra = bgra
            self.on_shot(shot_num, out_path)
            self.on_status(f"Captured {shot_num} -> {filename} (ESC to stop)")

            if step + 1 >= self.config.max_shots:
                result.stopped_reason = "max_shots_reached"
                break

            self._scroll_step("down", rect)
            if not self._interruptible_sleep(self.config.scroll_delay):
                result.stopped_reason = "cancelled"
                return result

        self.on_status(f"Done! Saved {shot_num} screenshots to {folder}")
        return result
