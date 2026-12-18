"""Unit tests for PNG encoding, frame comparison, and scroll-capture orchestration."""

from __future__ import annotations

import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scroller import CaptureConfig, ScrollCapturer, compute_frame_diff_ratio
from win32_capture import Rect, encode_bgra_to_png


def make_solid_bgra(width: int, height: int, b: int, g: int, r: int, a: int = 255) -> bytes:
    pixel = bytes((b, g, r, a))
    return pixel * (width * height)


def make_striped_bgra(width: int, height: int, seed: int) -> bytes:
    """Create a deterministic BGRA frame whose rows shift by `seed`."""
    rows = bytearray()
    for y in range(height):
        val = (y + seed * 17) % 256
        row = bytes((val, (val * 2) % 256, (val * 3) % 256, 255)) * width
        rows.extend(row)
    return bytes(rows)


def parse_png_chunks(png_bytes: bytes):
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    pos = 8
    chunks = []
    while pos < len(png_bytes):
        length = struct.unpack(">I", png_bytes[pos : pos + 4])[0]
        ctype = png_bytes[pos + 4 : pos + 8]
        data = png_bytes[pos + 8 : pos + 8 + length]
        crc = struct.unpack(">I", png_bytes[pos + 8 + length : pos + 12 + length])[0]
        expected_crc = (zlib.crc32(ctype) ^ 0)
        expected_crc = zlib.crc32(data, expected_crc) & 0xFFFFFFFF
        assert crc == expected_crc, f"CRC mismatch in chunk {ctype!r}"
        chunks.append((ctype, data))
        pos += 12 + length
    return chunks


class TestPngEncoding(unittest.TestCase):
    def test_encode_valid_png_roundtrip(self) -> None:
        w, h = 4, 3
        # Top-left pixel BGRA = (10, 20, 30, 255) -> RGB (30, 20, 10)
        bgra = make_solid_bgra(w, h, b=10, g=20, r=30)
        png = encode_bgra_to_png(bgra, w, h)

        chunks = parse_png_chunks(png)
        types = [c[0] for c in chunks]
        self.assertEqual(types, [b"IHDR", b"IDAT", b"IEND"])

        ihdr_w, ihdr_h, depth, color_type, *_ = struct.unpack(">IIBBBBB", chunks[0][1])
        self.assertEqual((ihdr_w, ihdr_h, depth, color_type), (w, h, 8, 2))

        raw = zlib.decompress(chunks[1][1])
        stride = w * 3
        self.assertEqual(len(raw), h * (stride + 1))
        # First row filter byte is 0, followed by RGB = (30, 20, 10)
        self.assertEqual(raw[0], 0)
        self.assertEqual(tuple(raw[1:4]), (30, 20, 10))


class TestFrameDiff(unittest.TestCase):
    def test_identical_frames_zero_diff(self) -> None:
        f = make_striped_bgra(160, 120, 1)
        self.assertEqual(compute_frame_diff_ratio(f, f), 0.0)

    def test_different_frames_high_diff(self) -> None:
        f1 = make_striped_bgra(160, 120, 1)
        f2 = make_striped_bgra(160, 120, 5)
        self.assertGreater(compute_frame_diff_ratio(f1, f2), 0.5)


class TestScrollCapturer(unittest.TestCase):
    def test_scrolls_top_to_bottom_and_saves_in_order(self) -> None:
        # Simulated scrollable notebook with 4 pages (0..3), starting at page 2
        pages = [make_striped_bgra(64, 64, i) for i in range(4)]
        state = {"page": 2, "scroll_calls": []}

        def fake_capture(_rect: Rect):
            idx = state["page"]
            return pages[idx], 64, 64

        def fake_scroll_wheel(notches: int, _x=None, _y=None) -> None:
            state["scroll_calls"].append(notches)
            if notches > 0:
                state["page"] = max(0, state["page"] - 1)
            elif notches < 0:
                state["page"] = min(len(pages) - 1, state["page"] + 1)

        with tempfile.TemporaryDirectory() as tmp:
            cfg = CaptureConfig(
                output_dir=Path(tmp),
                mode="region",
                region=Rect(0, 0, 64, 64),
                prefix="nb",
                create_subfolder=False,
                scroll_method="wheel",
                wheel_notches=5,
                scroll_delay=0.0,
                countdown_seconds=0,
                max_shots=20,
                scroll_to_top=True,
                auto_stop=True,
            )

            capturer = ScrollCapturer(
                config=cfg,
                capture_fn=fake_capture,
                scroll_wheel_fn=fake_scroll_wheel,
                send_key_fn=lambda _vk: None,
                set_cursor_fn=lambda _x, _y: None,
                focus_fn=lambda _hwnd: True,
                screen_rect_fn=lambda: Rect(0, 0, 64, 64),
                escape_fn=lambda: False,
                sleep_fn=lambda _s: None,
            )
            result = capturer.run()

            self.assertEqual(result.stopped_reason, "reached_bottom")
            self.assertEqual(
                [p.name for p in result.saved_files],
                ["nb_001.png", "nb_002.png", "nb_003.png", "nb_004.png"],
            )
            for p in result.saved_files:
                self.assertTrue(p.exists())
                parse_png_chunks(p.read_bytes())

    def test_pagedown_and_max_shots_cap(self) -> None:
        state = {"page": 0, "keys": []}

        def fake_capture(_rect: Rect):
            return make_striped_bgra(64, 64, state["page"]), 64, 64

        def fake_send_key(vk: int) -> None:
            state["keys"].append(vk)
            state["page"] += 1

        with tempfile.TemporaryDirectory() as tmp:
            cfg = CaptureConfig(
                output_dir=Path(tmp),
                mode="fullscreen",
                prefix="shot",
                create_subfolder=True,
                scroll_method="pagedown",
                scroll_delay=0.0,
                countdown_seconds=0,
                max_shots=3,
                scroll_to_top=False,
                auto_stop=True,
            )
            capturer = ScrollCapturer(
                config=cfg,
                capture_fn=fake_capture,
                send_key_fn=fake_send_key,
                set_cursor_fn=lambda _x, _y: None,
                screen_rect_fn=lambda: Rect(0, 0, 64, 64),
                escape_fn=lambda: False,
                sleep_fn=lambda _s: None,
            )
            result = capturer.run()
            self.assertEqual(result.stopped_reason, "max_shots_reached")
            self.assertEqual(len(result.saved_files), 3)
            self.assertTrue(result.output_folder.name.startswith("shot_"))


if __name__ == "__main__":
    unittest.main()
