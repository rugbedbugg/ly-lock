"""Render the README screenshots without a display.

usage: python tools/screenshots.py OUT_DIR [DUR_FILE]

Draws one 1920x1080 frame per background with ly-lock's own CPU renderer,
which produces the same pixels as the GPU one. Each animation runs for a
fixed number of steps or time from a fixed seed, so the images only change
when the drawing code does. DUR_FILE is a .dur movie for the dur_file shot,
such as res/example.dur from ly's source.
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ly_lock.config import Config
from ly_lock.screenshot import render_screenshot

WIDTH, HEIGHT = 1920, 1080
# A fixed moment, so the clocks read the same on every run.
NOW = time.mktime((2026, 10, 21, 21, 40, 0, 0, 0, -1))

SHOTS = [
    ("matrix", {"animation": "matrix"}),
    ("doom", {"animation": "doom"}),
    ("colormix", {"animation": "colormix"}),
    ("gameoflife", {"animation": "gameoflife"}),
    ("dur_file", {"animation": "dur_file"}),
    ("none", {"animation": "none", "bigclock": "en"}),
    ("plankton", {"animation": "plankton"}),
    ("tokyo", {"animation": "tokyo"}),
]


def main():
    out = Path(sys.argv[1])
    dur = sys.argv[2] if len(sys.argv) > 2 else None
    out.mkdir(parents=True, exist_ok=True)
    for name, extra in SHOTS:
        if name == "dur_file" and dur is None:
            print("skipping dur_file: no DUR_FILE given")
            continue
        values = {"clock": "%a %d %b  %H:%M", **extra}
        if dur:
            values["dur_file_path"] = dur
        config = Config(values)
        render_screenshot(
            config,
            str(out / f"{name}.png"),
            width=WIDTH,
            height=HEIGHT,
            font_path="default8x16",
            now=NOW,
        )
        print(f"wrote {out / name}.png")


if __name__ == "__main__":
    main()
