"""Procedural Tokyo bay twilight scene (ported from Ascii/tokyo.py)."""

import math
import time
from dataclasses import dataclass

import numpy as np

from ..console import DIRECT_RGB, pack_rgb
from . import Animation

BG = (3, 4, 10)
BG_F32 = np.array(BG, dtype=np.float32)
BG_PACKED = pack_rgb(*BG)

CH_SPACE = 0x20
CH_DOT = ord(".")
CH_DASH = ord("-")
CH_TILDE = ord("~")
CH_EQ = ord("=")
CH_PLUS = ord("+")
CH_STAR = ord("*")
CH_BAR = ord("|")
CH_SLASH = ord("/")
CH_BSLASH = ord("\\")
CH_UNDER = ord("_")
CH_AMP = ord("&")
CH_LBRACK = ord("[")
CH_RBRACK = ord("]")
CH_LPAREN = ord("(")
CH_RPAREN = ord(")")
CH_HASH = ord("#")
CH_COLON = ord(":")
CH_BIG_X = ord("X")
CH_SMALL_X = ord("x")
CH_ZERO_O = ord("o")


def _f32(val):
    return np.float32(val)


def _smooth(x):
    if np.isscalar(x):
        x = max(0.0, min(1.0, float(x)))
        return x * x * (3.0 - 2.0 * x)
    xc = np.clip(x, _f32(0.0), _f32(1.0))
    return xc * xc * (_f32(3.0) - _f32(2.0) * xc)


def _mix(a, b, t):
    return np.asarray(a, dtype=np.float32) * _f32(1.0 - t) + np.asarray(b, dtype=np.float32) * _f32(t)


@dataclass
class _Window:
    y: int
    x: int
    glyph: int
    color: tuple[float, float, float]
    start: float
    phase: float


class Scene:
    """Widescreen layered ASCII skyline and bay reflection."""

    def __init__(self, w, h, seed=13, density=1.0, unicode_signs=False):
        self.w, self.h, self.seed = w, h, seed
        self.rng = r = np.random.default_rng(seed)
        self.density = density
        self.unicode_signs = unicode_signs
        self.shore = s = max(2, min(h - 2, round(h * 0.745)))
        self.Y, self.X = np.mgrid[:h, :w]
        self.u = (self.X / max(1, w - 1)).astype(np.float32)
        self.v = (self.Y / max(1, h - 1)).astype(np.float32)
        self.noise = r.random((h, w), dtype=np.float32)
        self.noise2 = r.random((h, w), dtype=np.float32)
        self.phase = r.uniform(0.0, 2.0 * math.pi, (h, w)).astype(np.float32)
        self.ch = np.full((h, w), CH_SPACE, dtype=np.int32)
        self.rgb = np.zeros((h, w, 3), dtype=np.float32)
        self.layer = np.zeros((h, w), dtype=bool)
        self.wash = np.zeros_like(self.rgb)
        self.windows = []
        self.signs = []
        self.beacons = []
        self.fx, self.tx, self.sx = 0.205, 0.43, 0.785
        self.stars = (r.random((h, w)) < 0.052 * density) & (self.Y < s * 0.79)
        self.star_strength = r.uniform(0.15, 1.0, (h, w)).astype(np.float32)
        self.fuji = self.mountain()

        self.city()
        self.static_ch = self.ch.copy()
        self.static_rgb = self.rgb.copy()
        self.static_mask = self.layer.copy()

        self.structures = []
        self.capture(self.tokyo_tower, name="tower")
        self.capture(self.skytree, name="sky")
        self.capture(self.bridge, name="bridge")

        # Pack dynamic point sprites into contiguous arrays for per-frame vector evaluation.
        self._pack_sprites()

        # Precompute static sky / fuji masks and reflection indexing.
        self.horizon = np.exp(-(((self.v[:s] - _f32(0.56)) / _f32(0.20)) ** 2)).astype(np.float32)
        self.glow = np.exp(
            -(((self.u[:s] - _f32(self.fx)) / _f32(0.17)) ** 2)
            - (((self.v[:s] - _f32(0.425)) / _f32(0.13)) ** 2)
        ).astype(np.float32)
        ridge, snow = self.fuji
        x_sky = self.X[:s].astype(np.float32)
        y_sky = self.Y[:s].astype(np.float32)
        dx = x_sky - _f32(self.fx * w)
        self.dx = dx
        self.fuji_m = m = y_sky >= ridge[None, :]
        self.fuji_rim = m & (y_sky < ridge[None, :] + _f32(1.1))
        self.fuji_rock = m & (self.noise[:s] < _f32(0.49))
        snowmask = m & (y_sky < snow[None, :])
        slope_den = _f32(1.0) + np.maximum(y_sky - ridge[None, :], _f32(0.0)) * _f32(0.19)
        ravine = np.abs(np.sin((dx / slope_den) * _f32(0.95))) < _f32(0.42)
        self.fuji_snow = snowmask & (ravine | (self.noise2[:s] < _f32(0.18)))
        self.fuji_g = np.where(
            np.abs(dx) < _f32(2.0), CH_BAR, np.where(dx < _f32(0.0), CH_SLASH, CH_BSLASH)
        ).astype(np.int32)
        self.fuji_snow_shade = _f32(0.55) + _f32(0.45) * self.noise2[:s][self.fuji_snow, None]

        water = max(1, h - s)
        self.water = water
        yy = np.arange(s, h, dtype=np.float32)[:, None]
        self.water_d = (yy - _f32(s) + _f32(0.5)) / _f32(water)
        sy = np.maximum(0, s - 2 - np.rint((np.arange(s, h) - s) * 1.75).astype(np.int32))
        self.water_sy = sy[:, None]
        self.water_sy_prev = np.maximum(0, self.water_sy - 1)
        self.water_has_prev = (self.water_sy > 0)[..., None]
        self.water_xs = np.arange(w, dtype=np.float32)[None, :]
        self.water_xs_int = np.arange(w, dtype=np.int32)[None, :]
        self.water_sin_xs = np.sin(self.water_xs * _f32(0.044)) * _f32(2.0)

        # Precompute bridge cable and road masks (bridge is the last captured structure).
        _, b_mask, b_chars, b_cols = self.structures[-1]
        self.bridge_mask = b_mask
        self.bridge_chars = b_chars
        self.bridge_cols = b_cols
        self.bridge_cable = b_mask & ((self.Y < self.deck) | (self.Y > self.deck + 1)) & (b_chars != CH_STAR)
        self.bridge_road = b_mask & (self.Y >= self.deck) & (self.Y <= self.deck + 1)
        self.bridge_above = b_mask & (self.Y < s)
        self.bridge_wet = b_mask & (self.Y >= s)

        # Packed 1D indices for fast per-frame updates.
        self.star_y, self.star_x = np.nonzero(self.stars[:s] & ~self.fuji_m)
        self.star_str = self.star_strength[self.star_y, self.star_x]
        self.star_ph = self.phase[self.star_y, self.star_x]

        self.struct_packed = []
        for name, smask, schars, scols in self.structures:
            if name == "bridge":
                continue
            sy_i, sx_i = np.nonzero(smask)
            x = round((self.tx if name == "tower" else self.sx) * w)
            mast_ys = ()
            if 0 <= x < w:
                ys = np.flatnonzero(smask[:, x])
                if len(ys):
                    mast_ys = (int(ys[0]), int(ys[min(len(ys) - 1, max(1, len(ys) // 5))]))
            self.struct_packed.append((name, sy_i, sx_i, schars[sy_i, sx_i], scols[sy_i, sx_i], x, mast_ys))

        self.br_ab_y, self.br_ab_x = np.nonzero(self.bridge_above)
        self.br_ab_ch = b_chars[self.br_ab_y, self.br_ab_x]
        self.br_ab_col = b_cols[self.br_ab_y, self.br_ab_x]
        self.br_ab_is_cable = self.bridge_cable[self.br_ab_y, self.br_ab_x]
        self.br_ab_is_road = self.bridge_road[self.br_ab_y, self.br_ab_x]
        self.br_ab_cable_u = self.u[self.br_ab_y[self.br_ab_is_cable], self.br_ab_x[self.br_ab_is_cable]]

        self.br_wet_y, self.br_wet_x = np.nonzero(self.bridge_wet)
        self.br_wet_ch = b_chars[self.br_wet_y, self.br_wet_x]
        self.br_wet_col = b_cols[self.br_wet_y, self.br_wet_x]
        self.br_wet_is_cable = self.bridge_cable[self.br_wet_y, self.br_wet_x]
        self.br_wet_is_road = self.bridge_road[self.br_wet_y, self.br_wet_x]
        self.br_wet_cable_u = self.u[self.br_wet_y[self.br_wet_is_cable], self.br_wet_x[self.br_wet_is_cable]]

        self._night_cache = None
        self._base_ch = np.empty((s, w), dtype=np.int32)
        self._base_rgb = np.empty((s, w, 3), dtype=np.float32)
        self._base_wash = np.empty((s, w, 3), dtype=np.float32)
        self._src_sky = np.empty((s, w, 3), dtype=np.float32)
        self._light = np.empty((h, w, 3), dtype=np.float32)
        self._bloom = np.empty((h, w, 3), dtype=np.float32)
        self._tmp_u8 = np.empty((h, w, 3), dtype=np.float32)

    def _pack_sprites(self):
        if self.windows:
            self.win_y = np.array([v.y for v in self.windows], dtype=np.int32)
            self.win_x = np.array([v.x for v in self.windows], dtype=np.int32)
            self.win_ch = np.array([v.glyph for v in self.windows], dtype=np.int32)
            self.win_rgb = np.array([v.color for v in self.windows], dtype=np.float32)
            self.win_start = np.array([v.start for v in self.windows], dtype=np.float32)
            self.win_phase = np.array([v.phase for v in self.windows], dtype=np.float32)
        else:
            self.win_x = np.empty(0, dtype=np.int32)

        if self.signs:
            self.sign_x = np.array([v[0] for v in self.signs], dtype=np.int32)
            self.sign_y = np.array([v[1] for v in self.signs], dtype=np.int32)
            self.sign_ch = np.array([v[2] for v in self.signs], dtype=np.int32)
            self.sign_rgb = np.array([v[3] for v in self.signs], dtype=np.float32)
            self.sign_onset = np.array([v[4] for v in self.signs], dtype=np.float32)
        else:
            self.sign_x = np.empty(0, dtype=np.int32)

        if self.beacons:
            self.beacon_x = np.array([v[0] for v in self.beacons], dtype=np.int32)
            self.beacon_y = np.array([v[1] for v in self.beacons], dtype=np.int32)
            self.beacon_phase = np.array([v[2] for v in self.beacons], dtype=np.float32)
        else:
            self.beacon_x = np.empty(0, dtype=np.int32)

    def put(self, x, y, g, c):
        ix, iy = round(x), round(y)
        if 0 <= ix < self.w and 0 <= iy < self.h:
            self.ch[iy, ix] = g if isinstance(g, int) else ord(g)
            self.rgb[iy, ix] = c
            self.layer[iy, ix] = True

    def line(self, x0, y0, x1, y1, c, g=None):
        dx, dy = x1 - x0, y1 - y0
        n = max(1, math.ceil(max(abs(dx), abs(dy))))
        if g is None:
            if abs(dy) < abs(dx) * 0.22:
                g = CH_DASH
            elif abs(dx) < abs(dy) * 0.5:
                g = CH_BAR
            elif dx * dy > 0:
                g = CH_BSLASH
            else:
                g = CH_SLASH
        for i in range(n + 1):
            self.put(x0 + dx * i / n, y0 + dy * i / n, g, c)

    def mountain(self):
        x = np.arange(self.w, dtype=np.float32)
        dx = np.abs(x - _f32(self.fx * self.w))
        s = _f32(self.shore)
        scale = _f32(max(2.0, self.h * 2.0 * 0.32))
        flat = _f32(max(1.0, self.h * 0.023))
        slope = _f32(1.0) - np.exp(-np.maximum(dx - flat, _f32(0.0)) / scale)
        ridge = s * _f32(0.575) + s * _f32(0.52) * slope
        snow = (
            s * _f32(0.575)
            + s * _f32(0.105)
            + s * _f32(0.033) * np.abs(np.sin((x - _f32(self.fx * self.w)) * _f32(0.43)))
            + _f32(0.21) * dx
        )
        return ridge, snow

    def city(self):
        w, s, r = self.w, self.shore, self.rng
        for depth in (0, 1):
            x = -2
            while x < w:
                scale = max(3.0, self.h * 2.0 / 90.0)
                bw = max(3, round(r.uniform(3.2, 7.0) * scale / 1.5 * (0.80 if depth == 0 else 1.0)))
                center = (x + bw / 2.0) / w
                cluster = (
                    0.23
                    + 0.70 * math.exp(-(((center - 0.60) / 0.13) ** 2))
                    + 0.62 * math.exp(-(((center - 0.90) / 0.105) ** 2))
                    + 0.34 * math.exp(-(((center - 0.025) / 0.05) ** 2))
                )
                if 0.10 < center < 0.39:
                    cluster *= 0.31
                h_scale = 0.72 if depth == 0 else 1.0
                ht = max(2, round(s * (0.05 + r.uniform(0.16, 0.49) * cluster) * h_scale))
                if depth and 0.52 < center < 0.70:
                    ht = max(ht, round(s * r.uniform(0.27, 0.42)))
                self.building(x, s - 4 - ht, bw, s - 4, depth)
                x += bw + int(r.integers(1, 3))
        x = 0
        while x < w:
            bw = int(r.integers(4, 10))
            ht = int(r.integers(2, max(3, round(s * 0.10))))
            self.building(x, s - 2 - ht, bw, s - 2, 2)
            x += bw + int(r.integers(1, 4))
        for a, b in ((0.08, 0.16), (0.30, 0.51), (0.69, 0.74), (0.94, 0.99)):
            for x in range(round(a * w), round(b * w)):
                if r.random() < 0.13:
                    continue
                y = s - 5 - round(r.uniform(0.0, max(1.0, s * 0.035)))
                self.put(x, y, CH_AMP, np.array((42, 91, 63)) * r.uniform(0.60, 1.15))
                if r.random() < 0.60:
                    self.put(x, y + 1, CH_AMP, np.array((33, 67, 51)) * r.uniform(0.55, 1.2))
                if r.random() < 0.27:
                    self.put(x, y + 2, CH_BAR, (35, 45, 38))
        for x in range(w):
            self.put(x, s - 1, CH_DASH if x % 3 else CH_EQ, (57, 49, 43))
            if x % max(5, w // 40) == 2:
                self.put(x, s - 2, CH_DOT, (147, 121, 83))

    def building(self, x, top, width, bottom, depth):
        r = self.rng
        top = max(1, top)
        left = max(0, x)
        right = min(self.w - 1, x + width - 1)
        if right - left < 2 or bottom <= top:
            return
        self.windows = [v for v in self.windows if not (left <= v.x <= right and top <= v.y <= bottom)]
        self.signs = [v for v in self.signs if not (left <= v[0] <= right and top <= v[1] <= bottom)]
        self.beacons = [v for v in self.beacons if not (left <= v[0] <= right and top <= v[1] <= bottom)]
        edge = np.array([(24, 29, 44), (48, 49, 64), (35, 39, 49)][depth], dtype=np.float32)
        face = (10, 13, 20)
        for y in range(top, bottom + 1):
            for xx in range(left, right + 1):
                self.put(xx, y, CH_SPACE, face)
        self.line(left, top, right, top, edge, CH_UNDER)
        self.line(left, top + 1, left, bottom, edge, CH_BAR)
        self.line(right, top + 1, right, bottom, edge, CH_BAR)
        style = int(r.integers(0, 5))
        ht = bottom - top
        if width >= 6 and ht > 5:
            if style in (1, 3):
                self.line(left + width // 2, top + 1, left + width // 2, bottom, edge * 0.65, CH_BAR)
            if style == 4:
                self.line(left + 1, top - 1, right - 1, top - 1, edge * 0.8, CH_UNDER)
            if ht > self.shore * 0.18 or r.random() < 0.28:
                xx = (left + right) // 2
                self.line(xx, top - 2, xx, top - 1, edge * 0.7, CH_BAR)
                if 0 <= xx < self.w and 0 <= top - 2 < self.h:
                    self.beacons.append((xx, top - 2, float(r.uniform(0.0, 6.0))))
        palettes = [(218, 191, 139), (156, 175, 194), (224, 213, 178), (126, 157, 173), (184, 143, 96)]
        base = np.array(palettes[int(r.integers(0, 5))], dtype=np.float32) * (
            0.59 if depth == 0 else 0.88 if depth == 1 else 0.65
        )
        for y in range(top + 2, bottom, 1 if style in (1, 2, 3) else 2):
            for xx in range(left + 1, right, 2 if style != 0 else 3):
                if r.random() > 0.87 * min(self.density, 1.12):
                    continue
                g = CH_EQ if style in (0, 4) else CH_COLON if style in (1, 3) else CH_DOT
                start = float(r.uniform(-4.0, 11.5) if r.random() < 0.85 else r.uniform(10.0, 15.0))
                scale = float(r.uniform(0.42, 1.05))
                c = (float(base[0] * scale), float(base[1] * scale), float(base[2] * scale))
                ph = float(r.uniform(0.0, 2.0 * math.pi))
                if 0 <= xx < self.w and 0 <= y < self.h:
                    self.windows.append(_Window(y, xx, g, c, start, ph))
                if style == 0 and xx + 1 < right and 0 <= xx + 1 < self.w and 0 <= y < self.h:
                    self.windows.append(_Window(y, xx + 1, CH_EQ, c, start, ph))
        if depth == 1 and ht >= 9 and width >= 4 and r.random() < 0.66:
            signs = [
                ("KARAOKE", "ｶﾗｵｹ", (206, 69, 164)),
                ("HOTERU", "ﾎﾃﾙ", (53, 181, 195)),
                ("RAMEN", "ﾗｰﾒﾝ", (199, 61, 74)),
                ("SAKE", "ｻｹ", (221, 175, 85)),
                ("INN", "ﾔﾄﾞ", (204, 186, 143)),
            ]
            a, b, c = signs[int(r.integers(0, len(signs)))]
            word = b if self.unicode_signs else a
            sx = left + 1
            sy = top + 2
            onset = float(r.uniform(4.3, 8.5))
            self.windows = [v for v in self.windows if not (v.x == sx and sy <= v.y < sy + len(word))]
            for j, ch in enumerate(word):
                if sy + j < bottom and 0 <= sx < self.w and 0 <= sy + j < self.h:
                    self.signs.append((sx, sy + j, ord(ch), c, onset))

    def capture(self, fn, name):
        self.ch[:] = CH_SPACE
        self.rgb[:] = 0.0
        self.layer[:] = False
        fn()
        self.structures.append((name, self.layer.copy(), self.ch.copy(), self.rgb.copy()))

    def tokyo_tower(self):
        cx = round(self.tx * self.w)
        a = round(self.h * 0.19)
        b = self.shore - 6
        length = max(3, b - a)
        half = max(2.0, self.h * 2.0 * 0.062)
        orange = np.array((255.0, 133.0, 48.0), dtype=np.float32)
        white = (245.0, 224.0, 188.0)
        for y in range(a, b + 1):
            z = (b - y) / length
            if z > 0.83:
                self.put(cx, y, CH_BAR if y > a else CH_DOT, orange * 0.75)
                continue
            if z > 0.78:
                hh = max(1, round(half * 0.15))
                deck = True
            elif z > 0.52:
                hh = max(1, round(half * 0.12))
                deck = False
            elif z > 0.46:
                hh = max(1, round(half * 0.28))
                deck = True
            else:
                hh = max(1, round(half * (0.30 + 0.70 * (1.0 - z / 0.46) ** 1.7)))
                deck = False
            if deck:
                for x in range(cx - hh, cx + hh + 1):
                    g = CH_LBRACK if x == cx - hh else CH_RBRACK if x == cx + hh else CH_HASH
                    self.put(x, y, g, white)
                continue
            arch = round(half * 0.69 * math.sqrt(max(0.0, 1.0 - (z / 0.17) ** 2))) if z < 0.17 else -1
            for x in range(cx - hh, cx + hh + 1):
                d = abs(x - cx)
                if d < arch:
                    continue
                if d == hh:
                    g = CH_BAR if z > 0.52 else CH_SLASH if x < cx else CH_BSLASH
                elif y % 3 == 0:
                    g = CH_EQ
                elif (x + y) % 2 == 0:
                    g = CH_BIG_X
                else:
                    g = CH_SMALL_X
                self.put(x, y, g, orange * (0.68 if g == CH_SMALL_X else 1.0 if d == hh else 0.87))
        self.put(cx, a, CH_DOT, (233.0, 55.0, 48.0))

    def skytree(self):
        cx = round(self.sx * self.w)
        a = max(1, round(self.h * 0.072))
        b = self.shore - 6
        length = max(3, b - a)
        half = max(2.0, self.h * 2.0 * 0.042)
        blue = np.array((103.0, 193.0, 240.0), dtype=np.float32)
        white = (202.0, 231.0, 250.0)
        for y in range(a, b + 1):
            z = (b - y) / length
            if z > 0.82:
                self.put(cx, y, CH_BAR if y > a else CH_DOT, blue * 0.88)
                continue
            deck = (0.74 < z < 0.79) or (0.56 < z < 0.60)
            hh = max(1, round(half * (0.20 + 0.80 * (1.0 - min(z, 0.60) / 0.60) ** 1.4)))
            if deck:
                hh = max(2, round(half * (0.42 if z > 0.7 else 0.76)))
            for x in range(cx - hh, cx + hh + 1):
                if deck:
                    g = CH_LPAREN if x == cx - hh else CH_RPAREN if x == cx + hh else CH_HASH
                    c = white
                elif x in (cx - hh, cx + hh):
                    g = CH_BAR if z > 0.55 else CH_SLASH if x < cx else CH_BSLASH
                    c = blue
                else:
                    g = CH_BIG_X if y % 2 else CH_BAR
                    c = blue * 0.82
                self.put(x, y, g, c)
        self.put(cx, a, CH_DOT, (235.0, 56.0, 64.0))

    def bridge(self):
        w, s = self.w, self.shore
        deck = s - 1
        lower = deck + 1
        top = deck - max(3, round(self.h * 0.125))
        p = [round(w * 0.255), round(w * 0.705)]
        col = np.array((192.0, 203.0, 218.0), dtype=np.float32)
        self.deck = deck
        for x in range(w):
            self.put(x, deck, CH_EQ if x % 5 else CH_DASH, (175.0, 126.0, 77.0))
            self.put(x, lower, CH_DASH if x % 4 else CH_EQ, (62.0, 72.0, 86.0))
            if x < p[0]:
                k = (p[0] - x) / max(1, p[0])
                yy = top + (deck - top) * k**1.1
            elif x > p[1]:
                k = (x - p[1]) / max(1, w - 1 - p[1])
                yy = top + (deck - top) * k**1.1
            else:
                k = (x - p[0]) / max(1, p[1] - p[0])
                yy = top + (deck - top) * 0.96 * 4.0 * k * (1.0 - k)
            y = round(yy)
            if x % max(4, w // 42) == 0:
                for sy in range(y + 1, deck):
                    self.put(x, sy, CH_BAR, col * 0.29)
            slope = CH_SLASH if x < p[0] or (p[0] + p[1]) / 2.0 < x < p[1] else CH_BSLASH
            g = CH_DASH if abs(x - (p[0] + p[1]) / 2.0) < w * 0.04 or y >= deck else slope
            if y < deck:
                self.put(x, y, g, col * 0.84)
            if y + 1 < deck and x % 3 != 0:
                self.put(x, y + 1, g, col * 0.44)
        for xx in p:
            for k in (-1, 1):
                self.line(xx + k, top, xx + k, s + max(1, round(self.h * 0.033)), col, CH_BAR)
            for y in range(top + 1, s + 2, 3):
                self.put(xx, y, CH_EQ, col * 0.55)
            self.line(
                xx - 1,
                s + max(1, round(self.h * 0.033)),
                xx + 1,
                s + max(1, round(self.h * 0.033)),
                col * 0.64,
                CH_HASH,
            )
        for x in range(2, w, max(6, w // 35)):
            self.put(x, deck, CH_STAR, (228.0, 211.0, 170.0))

    def _render_backdrop(self, dep, night):
        s, w = self.shore, self.w
        ch, rgb, wash = self._base_ch, self._base_rgb, self._base_wash
        sky = np.broadcast_to(_mix((28.0, 39.0, 88.0), (8.0, 10.0, 23.0), night), (s, w, 3)).copy()
        sky += self.horizon[..., None] * (
            np.array((145.0, 102.0, 77.0), dtype=np.float32) * _f32((1.0 - night) * 0.78)
        )
        sky += self.glow[..., None] * (
            np.array((153.0, 110.0, 58.0), dtype=np.float32) * _f32(1.0 - _smooth((dep + 0.6) / 4.1))
        )
        wash[:] = sky * _f32(0.22) + BG_F32 * _f32(0.60)
        sky *= _f32(0.80) + _f32(0.20) * self.noise2[:s, :, None]

        den = (_f32(0.31) + _f32(0.53) * self.horizon) * _f32(1.0 - night) + _f32(0.035 * night)
        n = self.noise[:s]
        vis = n < den
        v_sky = self.v[:s]
        ch[:] = np.where(
            vis,
            np.where(
                v_sky > _f32(0.51),
                np.where(n < den * _f32(0.25), CH_TILDE, CH_DASH),
                np.where(n < den * _f32(0.61), CH_DASH, CH_DOT),
            ),
            CH_SPACE,
        )
        rgb[:] = sky * (_f32(0.47) + _f32(0.45) * self.noise2[:s, :, None]) * _f32(1.0 - 0.44 * night)

        # Fuji
        m = self.fuji_m
        ch[m] = CH_SPACE
        rgb[m] = _f32(0.0)
        wash[m] = np.array((5.0, 6.0, 12.0), dtype=np.float32)
        ch[self.fuji_rock] = CH_DOT
        rgb[self.fuji_rock] = np.array((41.0, 43.0, 62.0), dtype=np.float32) * _f32(1.0 - 0.28 * night)
        ch[self.fuji_snow] = self.fuji_g[self.fuji_snow]
        rgb[self.fuji_snow] = (
            np.array((114.0, 114.0, 153.0), dtype=np.float32)
            * _f32(1.0 - 0.43 * night)
            * self.fuji_snow_shade
        )
        rim = self.fuji_rim
        ch[rim] = np.where(np.abs(self.dx[rim]) < _f32(max(1.0, self.h * 0.023)), CH_DASH, self.fuji_g[rim])
        rgb[rim] = _mix((155.0, 135.0, 122.0), (57.0, 59.0, 86.0), night)

    def _bridge_colors(self, cols, is_cable, is_road, cable_u, a_br, rainbow, t):
        br = cols * _f32(0.13 + 0.87 * a_br)
        if cable_u.size:
            phase = cable_u * _f32(4.4) + _f32(0.72 + t * 0.012)
            bcolors = np.stack(
                [
                    _f32(0.55) + _f32(0.45) * np.cos(phase),
                    _f32(0.55) + _f32(0.45) * np.cos(phase - _f32(2.094)),
                    _f32(0.55) + _f32(0.45) * np.cos(phase + _f32(2.094)),
                ],
                axis=-1,
            )
            br_c = br[is_cable]
            br[is_cable] = (
                br_c * _f32(1.0 - rainbow) + br_c * (_f32(0.38) + _f32(0.75) * bcolors) * _f32(rainbow)
            )
        if is_road.any():
            br[is_road] = cols[is_road] * _f32(0.50 + 0.50 * a_br)
        return br

    def frame(self, t):
        w, h, s = self.w, self.h, self.shore
        ch, rgb = self.ch, self.rgb

        dep = -0.6 + 8.1 * min(t, 20.0) / 20.0
        night = float(_smooth((dep + 0.1) / 5.8))
        sun = float(1.0 - _smooth((dep + 0.55) / 1.55))

        if self._night_cache != dep:
            self._render_backdrop(dep, night)
            self._night_cache = dep
        np.copyto(ch[:s], self._base_ch)
        np.copyto(rgb[:s], self._base_rgb)
        np.copyto(self.wash[:s], self._base_wash)

        if self.star_y.size:
            s_mask = self.star_str > _f32(0.90 - 0.85 * night)
            if s_mask.any():
                sy_s = self.star_y[s_mask]
                sx_s = self.star_x[s_mask]
                tw = (
                    (_f32(0.73) + _f32(0.27) * np.sin(_f32(2.3 * t) + self.star_ph[s_mask]))
                    * self.star_str[s_mask]
                    * _f32(0.14 + 0.86 * night)
                )
                ch[sy_s, sx_s] = np.where(tw > _f32(0.94), CH_PLUS, CH_DOT)
                rgb[sy_s, sx_s] = tw[:, None] * np.array((84.0, 100.0, 151.0), dtype=np.float32)

        if sun > 0.025:
            ridge = self.fuji[0]
            xx = min(w - 1, max(0, round(self.fx * w)))
            yy = round(float(ridge[xx])) - 1
            ray_col = np.array((240.0, 209.0, 151.0), dtype=np.float32)
            top_col = np.array((246.0, 218.0, 152.0), dtype=np.float32)
            for i in range(1, max(3, round(h * 0.045)) + 1):
                fade = _f32(sun * (1.0 - i / (h * 0.12)))
                self.put(xx, yy - i, CH_BAR, top_col * fade)
                self.put(xx - i, yy - i, CH_BSLASH, ray_col * fade)
                self.put(xx + i, yy - i, CH_SLASH, ray_col * fade)
            self.put(xx, yy, CH_STAR, np.array((255.0, 239.0, 190.0), dtype=np.float32) * _f32(sun))

        mask = self.static_mask
        ch[mask] = self.static_ch[mask]
        rgb[mask] = self.static_rgb[mask] * _f32(0.86 + 0.14 * night)
        self.wash[mask] = np.array((6.0, 8.0, 14.0), dtype=np.float32)

        tf = _f32(t)
        if self.win_x.size:
            on = _smooth((tf - self.win_start) / _f32(1.4))
            if t > 21.0:
                on = np.where(
                    np.sin(tf * _f32(0.053) + self.win_phase * _f32(7.0)) > _f32(0.985),
                    on * _f32(0.08),
                    on,
                )
            vis_w = on > _f32(0.035)
            if vis_w.any():
                wy, wx = self.win_y[vis_w], self.win_x[vis_w]
                ch[wy, wx] = self.win_ch[vis_w]
                rgb[wy, wx] = self.win_rgb[vis_w] * on[vis_w, None]

        if self.sign_x.size:
            power = _smooth((tf - self.sign_onset) / _f32(1.1)) * (
                _f32(0.91) + _f32(0.09) * np.sin(tf * _f32(1.4) + self.sign_onset)
            )
            vis_s = power > _f32(0.03)
            if vis_s.any():
                sx, sy = self.sign_x[vis_s], self.sign_y[vis_s]
                ch[sy, sx] = self.sign_ch[vis_s]
                rgb[sy, sx] = self.sign_rgb[vis_s] * power[vis_s, None]

        if self.beacon_x.size:
            pulse = _f32(0.07) + _f32(0.93) * (
                ((tf * _f32(0.7) + self.beacon_phase * _f32(0.1)) % _f32(1.0)) < _f32(0.12)
            )
            ch[self.beacon_y, self.beacon_x] = CH_DOT
            beacon_rgb = np.array((244.0, 48.0, 53.0), dtype=np.float32)
            rgb[self.beacon_y, self.beacon_x] = pulse[:, None] * beacon_rgb

        levels = {
            "bridge": float(_smooth((t - 4.0) / 1.6)),
            "tower": float(_smooth((t - 8.5) / 1.1)),
            "sky": float(_smooth((t - 12.0) / 1.1)),
        }
        rainbow = float(_smooth((t - 15.5) / 1.7))

        mast_light = _f32(0.16 + 0.84 * float(t % 1.6 < 0.24))
        mast_col = np.array((229.0, 47.0, 57.0), dtype=np.float32) * mast_light
        for name, sy_i, sx_i, schars, scols, x, mast_ys in self.struct_packed:
            a = levels[name]
            ch[sy_i, sx_i] = schars
            rgb[sy_i, sx_i] = scols * _f32(0.12 + 0.88 * a)
            for yy in mast_ys:
                ch[yy, x] = CH_DOT
                rgb[yy, x] = mast_col

        if 1.0 < t % 38.0 < 19.5:
            q = (t % 38.0 - 1.0) / 18.5
            xx = round((-0.04 + 1.08 * q) * w)
            yy = round((0.13 + 0.22 * q) * h)
            self.put(xx, yy, CH_STAR, (223.0, 224.0, 207.0))
            if (t * 1.1) % 1.0 < 0.14:
                self.put(xx - 1, yy, CH_DOT, (249.0, 40.0, 38.0))
            if (t * 0.8) % 1.0 < 0.06 or 0.12 < (t * 0.8) % 1.0 < 0.17:
                self.put(xx + 1, yy, CH_DOT, (205.0, 224.0, 249.0))

        # Bridge (above water)
        a_br = levels["bridge"]
        if self.br_ab_y.size:
            ch[self.br_ab_y, self.br_ab_x] = self.br_ab_ch
            rgb[self.br_ab_y, self.br_ab_x] = self._bridge_colors(
                self.br_ab_col, self.br_ab_is_cable, self.br_ab_is_road, self.br_ab_cable_u, a_br, rainbow, t
            )
        for j in range(11):
            xx = int((j * w / 11.0 + t * (2.4 if j % 2 else -1.8)) % w)
            t_col = (245.0, 225.0, 179.0) if j % 2 else (173.0, 55.0, 38.0)
            self.put(xx, self.deck, CH_STAR if j % 2 else CH_DOT, t_col)

        # Vectorized water reflections across rows s..h
        src = self._src_sky
        np.copyto(src, rgb[:s])
        src[ch[:s] == CH_SPACE] = _f32(0.0)
        sw = self.wash[:s]
        d = self.water_d
        wave = np.sin(self.water_xs * _f32(0.065) + _f32(6.0) * d - _f32(1.45 * t)) + _f32(0.65) * np.sin(
            self.water_xs * _f32(0.19) + _f32(20.0) * d + _f32(1.03 * t)
        )
        shift_x = np.rint(self.water_xs_int + wave * (_f32(0.75) + _f32(3.1) * d)).astype(np.int32)
        ix = np.clip(shift_x, 0, w - 1)
        c = src[self.water_sy, ix] * _f32(0.91)
        c = np.where(self.water_has_prev, np.maximum(c, src[self.water_sy_prev, ix] * _f32(0.48)), c)
        amb = sw[self.water_sy, ix] * _f32(1.23) + np.array((15.0, 17.0, 25.0), dtype=np.float32)
        c_orig = c.copy()
        c[:, 1:] = np.maximum(c[:, 1:], c_orig[:, :-1] * _f32(0.53))
        c[:, 0] = np.maximum(c[:, 0], c_orig[:, -1] * _f32(0.53))
        c_mid = c.copy()
        c[:, :-1] = np.maximum(c[:, :-1], c_mid[:, 1:] * _f32(0.48))
        c[:, -1] = np.maximum(c[:, -1], c_mid[:, 0] * _f32(0.48))
        crest = _f32(0.5) + _f32(0.5) * np.sin(
            self.water_xs * _f32(0.21) + _f32(33.0) * d - _f32(2.0 * t) + self.water_sin_xs
        )
        c *= ((_f32(0.90) - _f32(0.48) * d) * (_f32(0.51) + _f32(0.49) * crest))[..., None]
        c += amb * ((_f32(0.42) + _f32(0.62) * crest) * (_f32(1.0) - _f32(0.42) * d))[..., None]
        self.wash[s:h] = (
            amb * (_f32(0.20) * (_f32(1.0) - _f32(0.50) * d))[..., None] + BG_F32 * _f32(0.72)
        )
        lum = c.max(axis=2)
        visible = (self.noise[s:h] < (_f32(0.52) + _f32(0.45) * crest)) & (lum > _f32(4.0))
        ch[s:h] = np.where(
            visible,
            np.where(
                lum > _f32(38.0),
                np.where(crest > _f32(0.53), CH_EQ, CH_TILDE),
                np.where(lum > _f32(9.0), np.where(crest > _f32(0.50), CH_TILDE, CH_DASH), CH_DOT),
            ),
            CH_SPACE,
        )
        rgb[s:h] = c

        if self.br_wet_y.size:
            ch[self.br_wet_y, self.br_wet_x] = self.br_wet_ch
            rgb[self.br_wet_y, self.br_wet_x] = self._bridge_colors(
                self.br_wet_col,
                self.br_wet_is_cable,
                self.br_wet_is_road,
                self.br_wet_cable_u,
                a_br,
                rainbow,
                t,
            )

        # Yakatabune (lantern boat)
        xx = round((0.055 + (t * 0.0105) % 1.10) * w) - 3
        yy = min(h - 3, s + round(self.water * 0.58))
        size = max(5, round(h * 0.17))
        for k in range(size):
            flick = 0.8 + 0.2 * math.sin(7.3 * t + 2.1 * k)
            self.put(xx + k, yy - 1, CH_UNDER, (64.0, 40.0, 28.0))
            self.put(
                xx + k,
                yy,
                CH_ZERO_O if k % 2 else CH_STAR,
                np.array((255.0, 99.0, 37.0), dtype=np.float32) * _f32(flick * 0.86),
            )
            self.put(
                xx + k,
                yy + 1,
                CH_EQ if 0 < k < size - 1 else CH_BSLASH if k == 0 else CH_SLASH,
                (120.0, 64.0, 37.0),
            )
            for j in range(2, 5):
                self.put(
                    xx + k,
                    yy + j,
                    CH_BAR if j < 4 else CH_COLON,
                    np.array((204.0, 83.0, 34.0), dtype=np.float32) * _f32(0.43 / (j - 1) * flick),
                )
        wake_len = max(5, w // 18)
        wake_col = np.array((86.0, 97.0, 120.0), dtype=np.float32)
        for k in range(1, wake_len):
            if (k + int(t * 4.0)) % 3:
                self.put(
                    xx - k,
                    yy + 1 + k // 8,
                    CH_TILDE,
                    wake_col * _f32(0.45 * (1.0 - k / max(6, w // 18))),
                )

        # Distant commuter ferry
        xx = round((1.13 - (t * 0.022) % 1.24) * w)
        yy = min(h - 2, s + 2)
        size = max(5, round(h * 0.20))
        for k in range(size):
            self.put(xx + k, yy - 1, CH_UNDER if k not in (0, size - 1) else CH_SPACE, (75.0, 76.0, 79.0))
            self.put(
                xx + k,
                yy,
                CH_LBRACK if k == 0 else CH_RBRACK if k == size - 1 else CH_HASH if k % 4 else CH_BAR,
                (194.0, 186.0, 147.0),
            )
            self.put(xx + k, yy + 1, CH_DASH if k % 2 else CH_TILDE, (75.0, 79.0, 81.0))

        # Cell-scale bloom (in-place slices instead of 4x np.roll)
        light = self._light
        np.subtract(rgb, _f32(65.0), out=light)
        np.maximum(light, _f32(0.0), out=light)
        light[ch == CH_SPACE] = _f32(0.0)
        bloom = self._bloom
        np.multiply(light, _f32(0.065), out=bloom)
        k = _f32(0.034)
        bloom[1:] += light[:-1] * k
        bloom[0] += light[-1] * k
        bloom[:-1] += light[1:] * k
        bloom[-1] += light[0] * k
        bloom[:, 1:] += light[:, :-1] * k
        bloom[:, 0] += light[:, -1] * k
        bloom[:, :-1] += light[:, 1:] * k
        bloom[:, -1] += light[:, 0] * k
        self.wash += bloom
        np.clip(self.wash, _f32(0.0), _f32(70.0), out=self.wash)
        return ch, rgb, self.wash


class Tokyo(Animation):
    def __init__(self, config, width, height, rng, colors):
        super().__init__(config, width, height, rng, colors)
        seed = config.tokyo_seed if config.tokyo_seed is not None else int(rng.integers(0, 0x7FFFFFFF))
        self.fps = max(1, config.tokyo_fps)
        self.frame_interval = 1.0 / self.fps
        self.t = float(max(0.0, config.tokyo_at))
        self.previous = time.monotonic()
        self.use_wash = config.tokyo_wash
        self.scene = Scene(
            width,
            height,
            seed=seed,
            density=max(0.05, config.tokyo_density),
            unicode_signs=config.tokyo_unicode_signs,
        )

    @property
    def frame_delay(self):
        return 1000.0 / self.fps

    def seek(self, t):
        self.t = float(max(0.0, t))
        self.previous = time.monotonic()

    def advance(self):
        now = time.monotonic()
        dt = now - self.previous
        if dt >= self.frame_interval * 0.75:
            self.t += dt
            self.previous = now
            return True
        return False

    def draw(self, buf):
        ch, rgb, wash = self.scene.frame(self.t)
        buf.ch[:, :] = ch
        tmp = self.scene._tmp_u8
        np.rint(rgb, out=tmp)
        np.clip(tmp, _f32(0.0), _f32(255.0), out=tmp)
        fg_u8 = tmp.astype(np.uint8)
        fg = (
            np.uint32(DIRECT_RGB)
            | (fg_u8[..., 0].astype(np.uint32) << np.uint32(16))
            | (fg_u8[..., 1].astype(np.uint32) << np.uint32(8))
            | fg_u8[..., 2].astype(np.uint32)
        )
        fg[ch == CH_SPACE] = DIRECT_RGB
        buf.fg[:, :] = fg
        if self.use_wash:
            np.rint(wash, out=tmp)
            np.clip(tmp, _f32(0.0), _f32(255.0), out=tmp)
            bg_u8 = tmp.astype(np.uint8)
            buf.bg[:, :] = (
                np.uint32(DIRECT_RGB)
                | (bg_u8[..., 0].astype(np.uint32) << np.uint32(16))
                | (bg_u8[..., 1].astype(np.uint32) << np.uint32(8))
                | bg_u8[..., 2].astype(np.uint32)
            )
        else:
            buf.bg[:, :] = BG_PACKED
