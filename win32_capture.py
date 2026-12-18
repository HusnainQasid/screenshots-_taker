"""Win32 screen capture, window management, input simulation, and PNG encoding.

Uses only Python standard library (`ctypes`, `struct`, `zlib`) so the app runs
with zero third-party dependencies on Windows.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import struct
import time
import zlib
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple


# --- DPI Awareness -----------------------------------------------------------

def enable_dpi_awareness() -> None:
    """Make the current process DPI-aware so coordinates match physical pixels."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


# --- Win32 Constants & Structures -------------------------------------------

SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
DIB_RGB_COLORS = 0

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000
WHEEL_DELTA = 120

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_EXTENDEDKEY = 0x0001
VK_PRIOR = 0x21   # Page Up
VK_NEXT = 0x22    # Page Down
VK_ESCAPE = 0x1B

SM_CXSCREEN = 0
SM_CYSCREEN = 1
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

SW_RESTORE = 9


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", BITMAPINFOHEADER),
        ("bmiColors", wintypes.DWORD * 3),
    ]


ULONG_PTR = ctypes.POINTER(wintypes.ULONG)


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("_union",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("_union", _INPUT_UNION),
    ]


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    @property
    def center(self) -> Tuple[int, int]:
        return (self.left + self.width // 2, self.top + self.height // 2)


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    rect: Rect


# --- Screen Capture & PNG Encoding ------------------------------------------

def get_primary_screen_rect() -> Rect:
    user32 = ctypes.windll.user32
    w = user32.GetSystemMetrics(SM_CXSCREEN)
    h = user32.GetSystemMetrics(SM_CYSCREEN)
    return Rect(0, 0, w, h)


def get_virtual_screen_rect() -> Rect:
    user32 = ctypes.windll.user32
    x = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    y = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    w = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    h = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    return Rect(x, y, x + w, y + h)


def capture_rect_bgra(rect: Rect) -> Tuple[bytes, int, int]:
    """Capture a screen rectangle and return (bgra_bytes, width, height)."""
    width = rect.width
    height = rect.height
    if width <= 0 or height <= 0:
        raise ValueError(f"Capture rectangle must have positive size, got {rect}")

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    hdc_screen = user32.GetDC(0)
    if not hdc_screen:
        raise RuntimeError("GetDC(0) failed")

    hdc_mem = None
    hbmp = None
    old_obj = None
    try:
        hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        if not hdc_mem:
            raise RuntimeError("CreateCompatibleDC failed")

        hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, width, height)
        if not hbmp:
            raise RuntimeError("CreateCompatibleBitmap failed")

        old_obj = gdi32.SelectObject(hdc_mem, hbmp)
        ok = gdi32.BitBlt(
            hdc_mem,
            0,
            0,
            width,
            height,
            hdc_screen,
            rect.left,
            rect.top,
            SRCCOPY | CAPTUREBLT,
        )
        if not ok:
            raise RuntimeError("BitBlt failed")

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height  # negative = top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB

        buf_size = width * height * 4
        buf = (ctypes.c_ubyte * buf_size)()
        lines = gdi32.GetDIBits(
            hdc_mem,
            hbmp,
            0,
            height,
            buf,
            ctypes.byref(bmi),
            DIB_RGB_COLORS,
        )
        if lines != height:
            raise RuntimeError(f"GetDIBits returned {lines} lines, expected {height}")

        return bytes(buf), width, height
    finally:
        if hdc_mem and old_obj:
            gdi32.SelectObject(hdc_mem, old_obj)
        if hbmp:
            gdi32.DeleteObject(hbmp)
        if hdc_mem:
            gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(0, hdc_screen)


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type)
    crc = zlib.crc32(data, crc) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def encode_bgra_to_png(bgra: bytes, width: int, height: int, compress_level: int = 6) -> bytes:
    """Encode top-down 32-bit BGRA bytes into a 24-bit RGB PNG file."""
    expected = width * height * 4
    if len(bgra) != expected:
        raise ValueError(f"Expected {expected} bytes for {width}x{height}, got {len(bgra)}")

    rgb = bytearray(width * height * 3)
    rgb[0::3] = bgra[2::4]
    rgb[1::3] = bgra[1::4]
    rgb[2::3] = bgra[0::4]

    stride = width * 3
    raw = bytearray((stride + 1) * height)
    mv_rgb = memoryview(rgb)
    mv_raw = memoryview(raw)
    for y in range(height):
        dst = y * (stride + 1)
        mv_raw[dst] = 0  # filter type 0 (None)
        mv_raw[dst + 1 : dst + 1 + stride] = mv_rgb[y * stride : (y + 1) * stride]

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(raw, compress_level)

    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


# --- Window Enumeration & Focusing ------------------------------------------

def list_visible_windows() -> List[WindowInfo]:
    """Return visible top-level windows with non-empty titles and positive bounds."""
    user32 = ctypes.windll.user32
    windows: List[WindowInfo] = []

    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        if user32.IsIconic(hwnd):
            return True

        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True

        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title:
            return True

        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True

        w = rect.right - rect.left
        h = rect.bottom - rect.top
        if w < 100 or h < 100:
            return True

        windows.append(
            WindowInfo(
                hwnd=hwnd,
                title=title,
                rect=Rect(rect.left, rect.top, rect.right, rect.bottom),
            )
        )
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return windows


def get_window_rect(hwnd: int) -> Optional[Rect]:
    user32 = ctypes.windll.user32
    if not user32.IsWindow(hwnd):
        return None
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return Rect(rect.left, rect.top, rect.right, rect.bottom)


def focus_window(hwnd: int) -> bool:
    """Restore (if minimized) and bring a window to the foreground."""
    user32 = ctypes.windll.user32
    if not user32.IsWindow(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    return bool(user32.SetForegroundWindow(hwnd))


# --- Input Simulation -------------------------------------------------------

def set_cursor_pos(x: int, y: int) -> None:
    ctypes.windll.user32.SetCursorPos(int(x), int(y))


def scroll_mouse_wheel(notches: int, x: Optional[int] = None, y: Optional[int] = None) -> None:
    """Scroll vertically by `notches` (negative = down, positive = up)."""
    if x is not None and y is not None:
        set_cursor_pos(x, y)
        time.sleep(0.02)

    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.mi = MOUSEINPUT(
        dx=0,
        dy=0,
        mouseData=ctypes.c_uint32(notches * WHEEL_DELTA).value,
        dwFlags=MOUSEEVENTF_WHEEL,
        time=0,
        dwExtraInfo=0,
    )
    ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def send_key(vk_code: int, extended: bool = True) -> None:
    """Press and release a virtual key."""
    flags_down = KEYEVENTF_EXTENDEDKEY if extended else 0
    flags_up = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if extended else 0)

    inputs = (INPUT * 2)()
    inputs[0].type = INPUT_KEYBOARD
    inputs[0].ki = KEYBDINPUT(wVk=vk_code, wScan=0, dwFlags=flags_down, time=0, dwExtraInfo=0)
    inputs[1].type = INPUT_KEYBOARD
    inputs[1].ki = KEYBDINPUT(wVk=vk_code, wScan=0, dwFlags=flags_up, time=0, dwExtraInfo=0)
    ctypes.windll.user32.SendInput(2, inputs, ctypes.sizeof(INPUT))


def is_escape_pressed() -> bool:
    """Return True if the Escape key is currently held down."""
    state = ctypes.windll.user32.GetAsyncKeyState(VK_ESCAPE)
    return bool(state & 0x8000)
