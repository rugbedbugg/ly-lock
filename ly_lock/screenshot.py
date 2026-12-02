"""Headless single-frame PNG renderer used by --screenshot and tools/screenshots.py."""

import os
import random
import tempfile
import time
import types
import zlib

import numpy as np

from . import __version__, animations
from .buffer import Buffer, str_width
from .config import LANG_DEFAULTS, load_lang
from .console import ColorModel, Font, find_font, read_palette
from .render import Renderer
from .sessions import Session
from .ui import Password, Screen

DEFAULT_STEPS = {
    "matrix": 2500,
    "doom": 120,
    "colormix": 400,
    "gameoflife": 300,
    "dur_file": 1,
    "none": 0,
}

DEFAULT_SEEKS = {
    "plankton": 4.5,
    "tokyo": 22.0,
}


def state_for(config, lang=None, user="user", message="ly-lock"):
    """Build a standalone Screen state suitable for headless rendering."""
    lang = dict(LANG_DEFAULTS if lang is None else lang)
    labels = max(
        str_width(lang[k]) for k in ("login", "password", "wayland", "x11", "shell", "xinitrc", "custom")
    )
    box_w = 2 * config.margin_box_h + config.input_len + 1 + labels
    password = Password(box_w - 2 * config.margin_box_h - labels - 1, config.asterisk)
    for ch in "hunter2":
        password.write(ch)
    return types.SimpleNamespace(
        config=config,
        lang=lang,
        user=user,
        session=Session("Hyprland", lang["wayland"]),
        version=__version__,
        tty="1",
        labels_max_length=labels,
        password=password,
        insert_mode=True,
        messages=[(message, config.fg, config.bg)],
        bind_labels=[],
        info_labels=[],
        battery=None,
        animating=config.animation != "none",
        lock_keys=lambda: (False, False),
    )


def write_png(path, pixels):
    """Write a (h, w) uint32 0xFFRRGGBB array atomically as an RGB PNG."""
    h, w = pixels.shape
    rgb = np.empty((h, w, 3), dtype=np.uint8)
    rgb[..., 0] = (pixels >> 16) & 0xFF
    rgb[..., 1] = (pixels >> 8) & 0xFF
    rgb[..., 2] = pixels & 0xFF
    raw = b"".join(b"\x00" + row.tobytes() for row in rgb)

    def chunk(kind, data):
        body = kind + data
        return len(data).to_bytes(4, "big") + body + zlib.crc32(body).to_bytes(4, "big")

    header = w.to_bytes(4, "big") + h.to_bytes(4, "big") + bytes([8, 2, 0, 0, 0])
    out_dir = os.path.dirname(os.path.abspath(path))
    os.makedirs(out_dir, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=out_dir, prefix=".ly-lock-", suffix=".png", delete=False) as f:
            tmp_path = f.name
            f.write(b"\x89PNG\r\n\x1a\n")
            f.write(chunk(b"IHDR", header))
            f.write(chunk(b"IDAT", zlib.compress(raw, 9)))
            f.write(chunk(b"IEND", b""))
        os.replace(tmp_path, path)
    finally:
        if tmp_path is not None and os.path.exists(tmp_path):
            os.unlink(tmp_path)


def render_screenshot(
    config,
    out_path,
    width=1920,
    height=1080,
    bare=False,
    center=True,
    seed=7,
    font_path=None,
    now=None,
    log=print,
):
    """Render one frame headlessly with the CPU renderer and save it to out_path."""
    font = Font(find_font(font_path))
    palette = read_palette()
    colors = ColorModel(config.full_color, config.true_color)
    cols, rows = width // font.width, height // font.height
    if cols < 2 or rows < 4:
        raise ValueError(
            f"screenshot size {width}x{height} is too small for font {font.width}x{font.height}"
        )
    buf = Buffer(cols, rows, colors)
    anim = animations.create(
        config, cols, rows, random.Random(seed), np.random.default_rng(seed), colors, log
    )
    if anim is not None:
        if config.animation in DEFAULT_SEEKS and hasattr(anim, "seek"):
            at = getattr(config, f"{config.animation}_at", 0.0)
            anim.seek(at if at > 0 else DEFAULT_SEEKS[config.animation])
        else:
            for _ in range(DEFAULT_STEPS.get(config.animation, 1)):
                anim.step()
    buf.clear()
    if anim is not None:
        anim.paint(buf)
    cursor = None
    if not bare:
        now = time.time() if now is None else now
        cursor = Screen(state_for(config, load_lang(config))).draw(buf, now=now)
    pixels = np.full((height, width), 0xFF000000, dtype=np.uint32)
    Renderer(font, palette, center).render(buf, pixels, cursor)
    write_png(out_path, pixels)
