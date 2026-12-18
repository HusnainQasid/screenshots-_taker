"""Entry point for Jupyter Scroll Screenshot (GUI and optional CLI)."""

from __future__ import annotations

import argparse
from pathlib import Path

from app import default_output_dir, launch_gui
from scroller import CaptureConfig, ScrollCapturer
from win32_capture import enable_dpi_awareness


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scroll from top to bottom and save ordered screenshots of your screen."
    )
    parser.add_argument(
        "--cli",
        action="store_true",
        help="Run directly from the command line without opening the GUI.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=default_output_dir(),
        help="Folder where screenshots will be saved.",
    )
    parser.add_argument(
        "--prefix",
        default="jupyter",
        help="Filename prefix for ordered screenshots (default: jupyter).",
    )
    parser.add_argument(
        "--no-subfolder",
        action="store_true",
        help="Save directly into --output instead of creating a timestamped subfolder.",
    )
    parser.add_argument(
        "--method",
        choices=["wheel", "pagedown"],
        default="wheel",
        help="Scroll method: 'wheel' (mouse wheel) or 'pagedown'.",
    )
    parser.add_argument(
        "--notches",
        type=int,
        default=5,
        help="Mouse wheel notches per scroll step (default: 5).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.55,
        help="Seconds to wait after each scroll before taking the screenshot (default: 0.55).",
    )
    parser.add_argument(
        "--countdown",
        type=int,
        default=3,
        help="Countdown seconds before capture starts (default: 3).",
    )
    parser.add_argument(
        "--max-shots",
        type=int,
        default=100,
        help="Maximum number of screenshots to capture (default: 100).",
    )
    parser.add_argument(
        "--no-scroll-top",
        action="store_true",
        help="Start from the current scroll position instead of scrolling to top first.",
    )
    parser.add_argument(
        "--no-auto-stop",
        action="store_true",
        help="Do not auto-stop when the bottom of the page is reached.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not args.cli:
        launch_gui()
        return

    enable_dpi_awareness()
    config = CaptureConfig(
        output_dir=args.output,
        mode="fullscreen",
        prefix=args.prefix,
        create_subfolder=not args.no_subfolder,
        scroll_method=args.method,
        wheel_notches=args.notches,
        scroll_delay=args.delay,
        countdown_seconds=args.countdown,
        max_shots=args.max_shots,
        scroll_to_top=not args.no_scroll_top,
        auto_stop=not args.no_auto_stop,
    )
    capturer = ScrollCapturer(config=config, on_status=print)
    result = capturer.run()
    print(
        f"Finished ({result.stopped_reason}): saved {len(result.saved_files)} files to {result.output_folder}"
    )


if __name__ == "__main__":
    main()
