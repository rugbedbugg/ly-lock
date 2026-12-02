"""Procedural bioluminescent ocean (ported from Ascii/plankton.py)."""

import math
import time
from dataclasses import dataclass

import numpy as np

from ..console import pack_rgb
from . import Animation

TAU = 2.0 * math.pi

CH_SPACE = 0x20
CH_DOT = ord(".")
CH_DASH = ord("-")
CH_TILDE = ord("~")
CH_EQ = ord("=")
CH_STAR = ord("*")
CH_ZERO = ord("0")
CH_LOWER_O = ord("o")
CH_PLUS = ord("+")
CH_COLON = ord(":")
CH_SEMI = ord(";")

LIT_GLYPHS = np.array([ord(c) for c in ".:;--+oo0*o"], dtype=np.int32)

# Dark navy water, muted steel-blue foam, cyan emission, warm cliff and stars.
RAMPS = np.array(
    [
        [(9, 12, 24), (49, 64, 96), (111, 142, 181)],  # 0 water
        [(11, 17, 31), (51, 85, 123), (157, 189, 217)],  # 1 foam
        [(9, 24, 43), (27, 148, 192), (155, 250, 255)],  # 2 plankton emission
        [(24, 22, 27), (92, 80, 78), (159, 139, 127)],  # 3 dry cliff / sand
        [(7, 8, 16), (80, 91, 116), (226, 236, 255)],  # 4 stars / sky
        [(16, 12, 8), (125, 84, 28), (255, 211, 119)],  # 5 warm lights
        [(18, 16, 22), (69, 58, 60), (127, 112, 110)],  # 6 wet reflective sand
        [(12, 13, 15), (50, 79, 89), (121, 187, 198)],  # 7 thin reflective water film
    ],
    dtype=float,
)


def _build_fg_lut():
    vals = np.linspace(0.0, 1.0, 16)
    out = []
    for lo, mid, hi in RAMPS:
        for v in vals:
            rgb = lo + (mid - lo) * (v / 0.60) if v <= 0.60 else mid + (hi - mid) * ((v - 0.60) / 0.40)
            out.append(pack_rgb(int(rgb[0]), int(rgb[1]), int(rgb[2])))
    return np.array(out, dtype=np.uint32)


def _build_bg_lut():
    bg_rgb = [
        (5, 7, 12),
        (6, 10, 17),
        (7, 15, 23),
        (7, 20, 31),
        (7, 28, 42),
        (7, 38, 55),
        (9, 49, 68),
        (11, 62, 82),
        (25, 22, 25),
        (7, 8, 15),
        (21, 18, 22),
        (24, 21, 25),
        (22, 19, 23),
        (19, 17, 21),
        (19, 19, 24),
        (17, 23, 30),
        (13, 29, 40),
        (29, 25, 26),
        (27, 23, 25),
        (24, 21, 24),
    ]
    for e in range(24):
        q = e / 23.0
        for r in range(10):
            z = r / 9.0
            bg_rgb.append(
                tuple(round(c) for c in (8 + 7 * z + 16 * q, 10 + 8 * z + 88 * q, 20 + 12 * z + 110 * q))
            )
    for k in range(24):
        q = k / 23.0
        bg_rgb.append(tuple(round(c) for c in (15 + 15 * q, 13 + 14 * q, 18 + 15 * q)))
    for k in range(12):
        q = k / 11.0
        bg_rgb.append(tuple(round(c) for c in (11 + 7 * q, 10 + 7 * q, 19 + 11 * q)))
    return np.array([pack_rgb(r, g, b) for r, g, b in bg_rgb], dtype=np.uint32)


FG_LUT = _build_fg_lut()
BG_LUT = _build_bg_lut()
WATER_BASE = 20
SAND_BASE = WATER_BASE + 240
SKY_BASE = SAND_BASE + 24


_U32_A = np.uint32(374761393)
_U32_B = np.uint32(668265263)
_U32_C = 1442695041
_U32_D = np.uint32(1274126177)
_U32_13 = np.uint32(13)
_U32_16 = np.uint32(16)
_INV_U32 = np.float32(1.0 / 4294967295.0)
_ZERO = np.float32(0.0)
_ONE = np.float32(1.0)
_TWO = np.float32(2.0)
_THREE = np.float32(3.0)
_HALF = np.float32(0.5)


def _clamp01(x):
    return np.minimum(_ONE, np.maximum(_ZERO, x))


def smooth(a, b, x):
    inv = np.float32(1.0 / (b - a))
    u = _clamp01((x - np.float32(a)) * inv)
    return u * u * (_THREE - _TWO * u)


def hash2(x, y, seed=0):
    """Reproducible integer lattice hash, vectorized across the screen."""
    seed_off = np.uint32((seed * _U32_C) & 0xFFFFFFFF)
    n = np.asarray(x, dtype=np.int32).astype(np.uint32) * _U32_A
    n += np.asarray(y, dtype=np.int32).astype(np.uint32) * _U32_B
    n += seed_off
    n = (n ^ (n >> _U32_13)) * _U32_D
    n ^= n >> _U32_16
    return n.astype(np.float32) * _INV_U32


def noise(x, y, seed=0):
    """Bilinear value noise with cubic interpolation."""
    fi, fj = np.floor(x), np.floor(y)
    u = (x - fi).astype(np.float32)
    v = (y - fj).astype(np.float32)
    u = u * u * (_THREE - _TWO * u)
    v = v * v * (_THREE - _TWO * v)
    ix = fi.astype(np.int32).astype(np.uint32) * _U32_A + np.uint32((seed * _U32_C) & 0xFFFFFFFF)
    jy = fj.astype(np.int32).astype(np.uint32) * _U32_B
    n = np.empty((4, *ix.shape), dtype=np.uint32)
    n[0] = ix + jy
    n[1] = ix + _U32_A + jy
    jy1 = jy + _U32_B
    n[2] = ix + jy1
    n[3] = ix + _U32_A + jy1
    n = (n ^ (n >> _U32_13)) * _U32_D
    n ^= n >> _U32_16
    h = n.astype(np.float32) * _INV_U32
    a = h[0] + (h[1] - h[0]) * u
    b = h[2] + (h[3] - h[2]) * u
    return a + (b - a) * v


def gaussian(x, width):
    z = x / width
    return np.exp(np.float32(-0.5) * z * z)


def curve(v, points):
    xs, ys = np.asarray(points, dtype=np.float64).T
    slopes = np.gradient(ys, xs)
    idx = np.clip(np.searchsorted(xs, v.astype(np.float64), side="right") - 1, 0, len(xs) - 2)
    h = xs[idx + 1] - xs[idx]
    u = np.clip((v.astype(np.float64) - xs[idx]) / h, 0.0, 1.0)
    out = (
        (2.0 * u**3 - 3.0 * u**2 + 1.0) * ys[idx]
        + (u**3 - 2.0 * u**2 + u) * h * slopes[idx]
        + (-2.0 * u**3 + 3.0 * u**2) * ys[idx + 1]
        + (u**3 - u**2) * h * slopes[idx + 1]
    )
    return out.astype(np.float32)


@dataclass
class Swash:
    cover: np.ndarray
    wet: np.ndarray
    film: np.ndarray
    front: np.ndarray
    drained: np.ndarray


class Ocean:
    def __init__(self, width, height, seed=13, swell=1.1, period=7.0, cliff=22.0, moon=0.0):
        self.w, self.h = width, height
        self.seed = seed
        self.swell, self.period, self.cliff, self.moon = swell, period, cliff, moon
        yy, xx = np.indices((height, width))
        self.xx, self.yy = xx, yy
        self.x = ((xx + 0.5) / width).astype(np.float32)
        self.y = ((yy + 0.5) / height).astype(np.float32)
        self.horizon = np.float32(0.085)
        self.v = _clamp01((self.y - self.horizon) / np.float32(1.0 - 0.085))
        self.depth = self.v + np.float32(0.075)
        self.world_x = (self.x - np.float32(0.12)) / self.depth
        self.world_z = np.float32((cliff / 22.0) ** 0.4) / self.depth
        self.grain = hash2(xx, yy, seed + 3)
        self.grain2 = hash2(xx, yy, seed + 19)
        self.sky = self.y < self.horizon

        v = self.v
        shore_x = ((xx + 0.5) * 0.5 / height * (550.0 / 276.0)).astype(np.float32)
        self.shore = curve(
            v,
            [
                (0.0, 0.168),
                (0.075, 0.179),
                (0.145, 0.208),
                (0.220, 0.263),
                (0.292, 0.235),
                (0.385, 0.310),
                (0.435, 0.285),
                (0.495, 0.348),
                (0.580, 0.305),
                (0.625, 0.328),
                (0.710, 0.413),
                (0.770, 0.444),
                (0.845, 0.379),
                (0.910, 0.385),
                (1.0, 0.414),
            ],
        )
        self.shore += (
            np.float32(0.009) * np.sin(np.float32(43.0) * v + np.float32(1.4))
            + np.float32(0.005) * np.sin(np.float32(71.0) * v + np.float32(0.8))
            + np.float32(0.007) * (noise(v * np.float32(21.0), np.float32(4.2), seed + 8) - _HALF)
        )
        self.shore_dist = shore_x - self.shore
        self.swash_scale = (np.float32(0.007) + np.float32(0.037) * v) * np.float32((22.0 / cliff) ** 0.4)
        self.shallow_width = np.float32(0.14) + np.float32(0.40) * v
        distance = np.maximum(self.shore_dist, _ZERO)
        self.shallow = np.exp(-distance / self.shallow_width)
        self.phase_gradient = np.float32(height / (0.5 * (550.0 / 276.0) * width)) / (
            self.depth * np.float32(0.63)
        )
        bend_field = (
            np.float32(0.065) * np.sin(np.float32(10.8) * v + np.float32(1.5) * distance + np.float32(0.8))
            + np.float32(0.026) * np.sin(np.float32(24.2) * v - np.float32(2.0) * distance + np.float32(2.1))
            + np.float32(0.009) * np.sin(np.float32(43.0) * v + np.float32(3.0) * distance + np.float32(0.2))
        )
        self.crest_warp = bend_field * (-np.expm1(-distance / np.float32(0.40)))
        shore_bend = (
            np.float32(0.065) * np.sin(np.float32(10.8) * v + np.float32(0.8))
            + np.float32(0.026) * np.sin(np.float32(24.2) * v + np.float32(2.1))
            + np.float32(0.009) * np.sin(np.float32(43.0) * v + np.float32(0.2))
        )
        self.shore_gradient = self.phase_gradient * (np.float32(1.65) + shore_bend / np.float32(0.40))
        self.arrival_offset = (
            np.float32(-0.80) + np.float32(0.19) * v + np.float32(0.045) * np.sin(v * np.float32(15.0))
        )
        self.travel = (
            distance + np.float32(0.65) * self.shallow_width * (-np.expm1(-distance / self.shallow_width))
        )
        self.travel += self.crest_warp
        self.land = (~self.sky) & (self.shore_dist < _ZERO)
        self.star = self.sky & (self.grain > np.float32(0.957))
        headland_slope = _ONE - _clamp01(shore_x / np.float32(0.28))
        self.headland = (
            self.sky
            & (shore_x < np.float32(0.28))
            & (self.y > self.horizon - np.float32(0.020) * headland_slope)
        )
        self.star &= ~self.headland
        self.lamp = self.headland & (self.grain2 > np.float32(0.82))
        self.sediment = noise(shore_x * np.float32(41.0), v * np.float32(37.0), seed + 80)
        self.sand_streak = noise(shore_x * np.float32(145.0), v * np.float32(12.0), seed + 81)
        self.surface_x = shore_x

        a = swell / 1.1
        self.a = np.float32(a)
        self.bore = self.shallow ** np.float32(1.5)
        self.wave_height = _ONE - np.float32(0.72) * self.bore
        self.crest_width = np.float32(0.025 + 0.020 * min(a, 2.0)) * (_ONE + np.float32(1.15) * self.bore)
        self.roller_width = np.float32(0.075) + np.float32(0.09) * self.bore
        self.glow_width = np.float32(0.13) + np.float32(0.07) * self.bore
        self.active_v = (np.float32(0.38) + np.float32(0.62) * smooth(0.015, 0.19, v)) * self.a
        self.bore_period = period / 0.76
        grad_safe = np.maximum(self.shore_gradient, np.float32(1e-5))
        incoming_speed = np.float32(1.0 / self.bore_period) / grad_safe
        launch_raw = np.minimum(incoming_speed / self.swash_scale, np.float32(2.8))
        self.launch = launch_raw * np.float32(math.sqrt(a))
        self.mist = np.exp(-v * np.float32(11.0)) * np.float32(0.06)
        self.handoff = _ONE - np.exp(-distance / (np.float32(0.008) + np.float32(0.016) * v))
        self.base_damp = np.float32(0.50) * np.exp(
            -np.maximum(-self.shore_dist, _ZERO) / (np.float32(0.012) + np.float32(0.035) * v)
        )
        self.rock = np.float32(0.58) * self.sediment + np.float32(0.42) * self.sand_streak
        self.sky_bg = SKY_BASE + np.clip(
            np.rint(self.y / self.horizon * np.float32(11.0)), 0, 11
        ).astype(np.int16)
        self.star_chars = np.where(
            self.grain2[self.star] > np.float32(0.82),
            CH_STAR,
            np.where(self.grain2[self.star] > np.float32(0.55), CH_PLUS, CH_DOT),
        ).astype(np.int32)
        self.ambient_exp = np.float32(0.17) * np.exp(-v * np.float32(9.0))
        self.distant_v = np.float32(0.75) + np.float32(0.25) * (_ONE - v)
        self.hash_cache = None

        # Precompute static dry-land characters and intensities.
        dry_base = np.float32(0.11) + np.float32(0.25) * self.rock + np.float32(0.26) * (self.grain2**3)
        dry_int = dry_base * (np.float32(0.90) + np.float32(0.10) * v)
        dry_ch = np.where(
            self.grain < np.float32(0.43),
            CH_DOT,
            np.where(
                self.grain < np.float32(0.64),
                CH_COLON,
                np.where(self.grain < np.float32(0.70), CH_SEMI, CH_SPACE),
            ),
        )
        mineral = self.grain > np.float32(0.96)
        dry_ch[mineral] = CH_DOT
        dry_int[mineral] = np.float32(0.52) + np.float32(0.26) * self.grain2[mineral]
        self.dry_chars = dry_ch.astype(np.int32)
        self.dry_intensity = dry_int.astype(np.float32)

        # Precompute time-invariant swash quantities.
        u = np.maximum(self.launch, _ZERO)
        duration = np.float32(0.82 * self.bore_period)
        acc = _TWO * u / duration
        inland = -self.shore_dist / self.swash_scale
        reach = u * duration / np.float32(4.0)
        safe_acc = np.maximum(acc, np.float32(1e-8))
        root = np.sqrt(np.maximum(u * u - _TWO * acc * np.maximum(inland, _ZERO), _ZERO))
        self.sw_u = u
        self.sw_duration = duration
        self.sw_acc = acc
        self.sw_inland = inland
        self.sw_tail = np.float32(0.16 * self.bore_period)
        self.sw_active = u > np.float32(1e-5)
        self.sw_edge_width = np.float32(0.20) + np.float32(0.06) * self.grain2
        self.sw_inland_fade = smooth(-1.0, -0.08, inland)
        self.sw_retreat = (u + root) / safe_acc
        self.sw_reached = (inland >= _ZERO) & (inland <= reach) & self.sw_active
        self.sw_feather = smooth(-0.20, 0.25, reach - inland)
        self.sw_front_sigma = np.float32(0.28) + np.float32(0.10) * self.grain2
        self.sw_drain_scale = np.float32(0.30) + np.float32(0.70) * self.grain2
        self.front_band = gaussian(self.shore_dist, np.float32(0.009) + np.float32(0.013) * v)

    def _twinkle_hashes(self, it):
        if self.hash_cache is not None and self.hash_cache[0] == it:
            return self.hash_cache[1], self.hash_cache[2]
        r0 = hash2(self.xx, self.yy, self.seed + 101 + it)
        r1 = hash2(self.xx, self.yy, self.seed + 102 + it)
        self.hash_cache = (it, r0, r1)
        return r0, r1

    def _swash_step(self, age):
        u, duration, acc = self.sw_u, self.sw_duration, self.sw_acc
        inland, tail = self.sw_inland, self.sw_tail
        run = u * age - _HALF * acc * (age * age)
        returning = smooth(0.47, 0.57, age / duration)
        after = np.maximum(age - duration, _ZERO)
        run = np.where(age <= duration, run, -u * tail * (_ONE - np.exp(-after / tail)))
        envelope = (_ONE - smooth(float(duration), self.bore_period, age)) * self.sw_active
        diff = run - inland
        u_cov = _clamp01((diff + self.sw_edge_width) / (_TWO * self.sw_edge_width))
        cover = (u_cov * u_cov * (_THREE - _TWO * u_cov)) * envelope * self.sw_inland_fade
        film = cover * (np.float32(0.30) + np.float32(0.70) * smooth(0.0, 0.85, diff))
        speed = np.abs(u - acc * np.minimum(age, duration))
        front = gaussian(-diff, self.sw_front_sigma + np.float32(0.055) * np.maximum(run, _ZERO))
        front *= (np.float32(0.62) + np.float32(0.38) * _clamp01(speed / np.float32(1.6))) * envelope
        front *= smooth(-0.10, 0.14, age / np.float32(self.bore_period))
        front *= _ONE - np.float32(0.16) * returning
        drainage = (
            gaussian(np.float32(0.65) - diff, np.float32(0.52))
            * returning
            * envelope
            * self.sw_drain_scale
        )
        elapsed = np.where(
            age >= self.sw_retreat,
            age - self.sw_retreat,
            age + np.float32(self.bore_period) - self.sw_retreat,
        )
        el_pos = np.maximum(elapsed, _ZERO)
        moisture = np.exp(-el_pos / np.float32(9.0)) * self.sw_reached
        wet = np.maximum(moisture * self.sw_feather, cover)
        drained = np.exp(-el_pos / np.float32(1.8)) * self.sw_reached * (_ONE - cover) * self.sw_feather
        return Swash(cover, wet, film, front, np.maximum(drained, np.float32(0.65) * drainage))

    def frame(self, t):
        x, v, d = self.x, self.v, self.depth
        wx, wz, seed = self.world_x, self.world_z, self.seed
        a = self.a
        tf = np.float32(t)
        cycle = t / self.period

        group_n = noise(
            wx * np.float32(2.1) + _ONE, wz * np.float32(2.7) - np.float32(0.22) * tf, seed + 7
        )
        patch = noise(wx * np.float32(5.0), wz * np.float32(4.5) - np.float32(0.34) * tf, seed + 31)
        flecks = noise(wx * np.float32(12.5), wz * np.float32(9.2) - np.float32(0.42) * tf, seed + 47)
        ripple_n = noise(x * np.float32(35.0) + np.float32(0.26) * tf, wz * np.float32(9.5), seed + 5)
        streak_noise = noise(
            self.surface_x * np.float32(8.0) + np.float32(0.11) * tf, wz * np.float32(12.0), seed + 91
        )
        long_shade = noise(
            self.surface_x * np.float32(4.0) - np.float32(0.09) * tf, wz * np.float32(5.0), seed + 92
        )

        bend = (
            np.float32(0.048) * np.sin(v * np.float32(10.8) + np.float32(0.55 + 0.25 * math.sin(cycle * TAU)))
            + np.float32(0.025) * np.sin(v * np.float32(23.0) - np.float32(0.4)) * smooth(0.12, 0.65, v)
        )
        shore_phase = np.float32(cycle * 0.76) + self.arrival_offset
        phase = shore_phase + self.phase_gradient * self.travel
        bore = self.bore
        wave_height = self.wave_height
        delta = (phase + _HALF) % _ONE - _HALF

        group = np.float32(0.58) + np.float32(0.42) * group_n
        crest = gaussian(delta, self.crest_width) * group * wave_height
        roller = (
            gaussian(delta - np.float32(0.045), self.roller_width)
            * group
            * (_ONE - np.float32(0.42) * bore)
        )

        age = np.maximum(delta, _ZERO) * np.float32(self.period)
        trail = (
            smooth(0.0, 0.045, delta)
            * np.exp(-age / (np.float32(1.05) + np.float32(0.65) * bore))
            * (_ONE - smooth(0.35, 0.50, delta))
        )
        foam = _clamp01(
            (np.float32(0.54) * roller + np.float32(0.29) * trail)
            * (np.float32(0.30) + np.float32(0.95) * patch)
            * (_HALF + np.float32(0.65) * flecks)
            * a
        )

        ripple_arg = (
            self.world_z * np.float32(49.0)
            + x * np.float32(17.0)
            + np.float32(1.5) * tf
            + np.float32(5.0) * ripple_n
        )
        ripple = np.maximum(_ZERO, np.sin(ripple_arg)) ** 8
        swellshade = _HALF + _HALF * np.cos(np.float32(TAU) * (phase - np.float32(0.22))) * wave_height
        background = (
            np.float32(0.026 + 0.07 * self.moon)
            + np.float32(0.064) * swellshade
            + np.float32(0.055) * ripple_n
            + np.float32(0.11) * ripple * (np.float32(0.25) + np.float32(0.75) * ripple_n)
            + self.mist
        )

        active = (
            np.float32(0.88) * crest + np.float32(0.36) * roller + np.float32(0.13) * trail
        ) * (np.float32(0.35) + np.float32(0.9) * patch)
        active *= self.active_v
        active += (
            np.float32(0.24)
            * bore
            * (_ONE - np.float32(0.60) * bore)
            * gaussian(delta - np.float32(0.07), np.float32(0.14))
            * patch
            * a
        )

        bore_age = (shore_phase % _ONE) * np.float32(self.bore_period)
        sw = self._swash_step(bore_age)

        distant = _ONE - np.float32(0.76) * smooth(1.05, 1.65, (x - np.float32(0.085) - bend) / d)
        active = _clamp01(active * distant)
        glow_crest = (
            gaussian(delta - np.float32(0.025), self.glow_width)
            * group
            * (_ONE - np.float32(0.55) * bore)
        )
        glow = (np.float32(0.30) * glow_crest + np.float32(0.14) * trail * patch) * np.float32(
            min(float(a), 1.7)
        )
        glow *= distant

        tick = t * 5.5
        it = int(tick)
        f = np.float32(tick - it)
        r0, r1 = self._twinkle_hashes(it)
        p = np.minimum(np.float32(0.65), np.maximum(_ZERO, np.float32(0.035) + active * np.float32(0.48)))
        flash = ((r0 > (_ONE - p)) * (_ONE - f) + (r1 > (_ONE - p)) * f) * active
        flash *= np.float32(0.45) + np.float32(0.65) * self.grain2

        arrival = gaussian(np.minimum(bore_age, np.float32(self.bore_period) - bore_age), np.float32(0.48))
        handoff = self.handoff
        moving_front = np.maximum(sw.front, np.float32(0.36) * arrival * self.front_band)
        swash_light = _clamp01(
            (np.float32(0.86) * moving_front + np.float32(0.24) * sw.film + np.float32(0.22) * sw.drained)
            * (np.float32(0.72) + np.float32(0.40) * patch)
            * a
        )
        light = _clamp01(active * np.float32(0.34) + glow * np.float32(0.55) + flash * np.float32(0.96))
        light = np.maximum(light * handoff, swash_light)
        light = np.where(
            self.land,
            np.minimum(light, sw.front * np.float32(0.9) + sw.cover * _HALF + sw.drained * np.float32(0.20)),
            light,
        )

        damp = np.maximum(sw.wet, self.base_damp)
        wet = self.land & (damp > np.float32(0.15))
        reflect_src = np.float32(0.55) * glow + np.float32(0.45) * light + np.float32(0.12) * foam
        wet_reflect = _clamp01(np.float32(0.12) + np.float32(0.62) * reflect_src * damp)
        if wet.any():
            wet_noise = noise(
                x[wet] * np.float32(52.0) + np.float32(1.4),
                v[wet] * np.float32(29.0) - np.float32(0.25) * tf,
                seed + 63,
            )
            wet_tex = np.float32(0.35) + np.float32(0.65) * wet_noise
        else:
            wet_tex = np.empty(0, dtype=np.float32)

        streak_phase = (
            self.world_z * np.float32(56.0)
            + self.surface_x * np.float32(5.0)
            + np.float32(2.6) * streak_noise
            + np.float32(0.85) * tf
        )
        streak = (np.maximum(_ZERO, np.cos(streak_phase)) ** 14) * smooth(0.27, 0.76, streak_noise)
        trough = smooth(0.1, 0.85, swellshade)
        specular = streak * (np.float32(0.27) + np.float32(0.73) * trough) * self.distant_v

        wake = _clamp01(
            (np.float32(0.42) * roller + np.float32(0.52) * trail)
            * patch
            * (np.float32(0.4) + np.float32(0.6) * flecks)
            * distant
            * a
        )
        wake *= np.where(self.land, _ZERO, handoff)
        emission = _clamp01(light * np.float32(1.15) + wake * np.float32(0.65))

        isolated = (
            (~self.land)
            & (~self.sky)
            & (self.grain2 > np.float32(0.988))
            & (r0 > np.float32(0.76))
            & (v > np.float32(0.18))
        )
        isolated_strength = (
            (np.float32(0.18) + np.float32(0.45) * r0)
            * isolated
            * (np.float32(0.45) + np.float32(0.55) * patch)
            * np.float32(min(float(a), 1.4))
        )
        emission = np.maximum(emission, isolated_strength)

        chars = np.full((self.h, self.w), CH_SPACE, dtype=np.int32)
        mat = np.zeros((self.h, self.w), dtype=np.int16)
        intensity = _clamp01(
            (background * np.float32(0.85) + np.float32(0.09) * long_shade + np.float32(0.56) * specular)
            * (np.float32(0.78) + np.float32(0.55) * self.grain)
        )
        chars[self.grain < np.float32(0.74)] = CH_DOT
        chars[(self.grain < np.float32(0.60)) & (ripple > np.float32(0.28))] = CH_DASH
        chars[(self.grain < np.float32(0.43)) & (ripple > np.float32(0.65))] = CH_TILDE

        streak_mask = (specular > np.float32(0.075)) & (self.grain < np.float32(0.86))
        chars[streak_mask] = np.where(specular[streak_mask] > np.float32(0.35), CH_EQ, CH_DASH)
        mat[streak_mask] = 1

        foam_thresh = np.minimum(
            np.float32(0.94), np.maximum(_ZERO, np.float32(0.15) + foam * np.float32(1.8))
        )
        foam_mask = (foam > np.float32(0.09)) & (self.grain < foam_thresh)
        mat[foam_mask] = 1
        intensity[foam_mask] = np.maximum(
            intensity[foam_mask], _clamp01(foam[foam_mask] * np.float32(0.88) + np.float32(0.09))
        )
        chars[foam_mask] = np.where(self.grain2[foam_mask] > np.float32(0.65), CH_TILDE, CH_DASH)

        lit_thresh = np.minimum(
            np.float32(0.98), np.maximum(_ZERO, np.float32(0.36) + emission * np.float32(1.5))
        )
        lit = (emission > np.float32(0.055)) & (self.grain < lit_thresh)
        mat[lit] = 2
        intensity[lit] = _clamp01(np.float32(0.055) + emission[lit] * np.float32(0.95))
        lit_idx = np.clip(
            (emission[lit] * np.float32(8.0) + self.grain2[lit] * np.float32(4.0)).astype(np.int32),
            0,
            len(LIT_GLYPHS) - 1,
        )
        chars[lit] = LIT_GLYPHS[lit_idx]

        spark = ((flash > np.float32(0.20)) | (isolated_strength > np.float32(0.22))) & lit
        chars[spark] = np.where(
            self.grain2[spark] > np.float32(0.83),
            CH_STAR,
            np.where(self.grain2[spark] > np.float32(0.48), CH_ZERO, CH_LOWER_O),
        )
        intensity[spark] = _clamp01(
            np.float32(0.54) + np.maximum(flash[spark], isolated_strength[spark]) * np.float32(0.60)
        )

        water_chars, water_mat, water_intensity = chars.copy(), mat.copy(), intensity.copy()

        rock = self.rock
        land = self.land
        dry_land = land & ~wet
        mat[dry_land] = 3
        intensity[dry_land] = self.dry_intensity[dry_land]
        chars[dry_land] = self.dry_chars[dry_land]

        mat[wet] = 6
        wet_base = (
            np.float32(0.16) + np.float32(0.23) * rock[wet] + np.float32(0.22) * (self.grain2[wet] ** 3)
        ) * (_ONE - np.float32(0.26) * damp[wet])
        intensity[wet] = _clamp01(wet_base + np.float32(0.28) * wet_reflect[wet] * wet_tex)
        wet_grain = self.grain[wet]
        wet_spec = wet_reflect[wet]
        wet_chars = np.full(wet_grain.shape, CH_SPACE, dtype=np.int32)
        wet_chars[wet_grain < (np.float32(0.59) + np.float32(0.12) * wet_spec)] = CH_DOT
        wet_chars[wet_grain < (np.float32(0.27) + np.float32(0.18) * wet_spec)] = CH_COLON
        wet_chars[wet_grain < (np.float32(0.06) + np.float32(0.16) * wet_spec)] = CH_SEMI
        chars[wet] = wet_chars

        sheet = land & (sw.cover > np.float32(0.04))
        film_glint = sheet & (self.grain < np.float32(0.30) + np.float32(0.52) * sw.cover)
        mat[film_glint] = 7
        intensity[film_glint] = (
            np.float32(0.12) + np.float32(0.22) * ripple[film_glint] + np.float32(0.28) * sw.film[film_glint]
        )
        chars[film_glint] = np.where(ripple[film_glint] > np.float32(0.34), CH_DASH, CH_DOT)

        shore_lit = land & lit & (light > np.float32(0.075))
        chars[shore_lit] = water_chars[shore_lit]
        mat[shore_lit] = water_mat[shore_lit]
        intensity[shore_lit] = water_intensity[shore_lit]
        shore_spark = shore_lit & (light > np.float32(0.30)) & (r0 > np.float32(0.80))
        chars[shore_spark] = np.where(self.grain2[shore_spark] > np.float32(0.68), CH_LOWER_O, CH_PLUS)
        intensity[shore_spark] = _clamp01(np.float32(0.25) + np.float32(0.65) * light[shore_spark])

        chars[self.sky] = CH_SPACE
        mat[self.sky] = 4
        intensity[self.sky] = _ZERO
        stars = self.star
        intensity[stars] = (
            np.float32(0.20)
            + np.float32(0.48) * self.grain2[stars]
            + np.float32(0.14) * np.sin(np.float32(1.5) * tf + self.grain2[stars] * np.float32(31.0))
        )
        chars[stars] = self.star_chars
        mat[self.lamp] = 5
        chars[self.lamp] = CH_STAR
        intensity[self.lamp] = np.float32(0.75)

        colors = mat * 16 + np.clip(np.rint(intensity * np.float32(15.0)), 0, 15).astype(np.int16)

        halo = emission.copy()
        halo[:, 1:] += np.float32(0.48) * emission[:, :-1]
        halo[:, :-1] += np.float32(0.48) * emission[:, 1:]
        halo[1:, :] += np.float32(0.28) * emission[:-1, :]
        halo[:-1, :] += np.float32(0.28) * emission[1:, :]
        halo /= np.float32(2.52)

        soft_halo = halo.copy()
        if self.w > 2:
            soft_halo[:, 2:] += np.float32(0.40) * halo[:, :-2]
            soft_halo[:, :-2] += np.float32(0.40) * halo[:, 2:]
        soft_halo /= np.float32(1.8)

        ambient = _clamp01(
            np.float32(0.14)
            + np.float32(0.36) * long_shade
            + np.float32(0.23) * trough
            + np.float32(0.46) * specular
            + self.ambient_exp
        )
        glow_mix = (
            np.float32(0.60) * halo
            + np.float32(0.26) * soft_halo
            + np.float32(0.23) * glow * handoff
            + np.float32(0.18) * wake
        )
        glow_level = np.clip(np.rint(glow_mix * np.float32(23.0)), 0, 23).astype(np.int16)
        ripple_level = np.clip(np.rint(ambient * np.float32(9.0)), 0, 9).astype(np.int16)

        bg = WATER_BASE + glow_level * 10 + ripple_level
        sand_tone = _clamp01(
            np.float32(0.72) + np.float32(0.38) * (rock - _HALF) - _HALF * damp
        )
        bg[land] = SAND_BASE + np.rint(sand_tone[land] * np.float32(23.0)).astype(np.int16)
        film_pixels = sheet & (self.grain < sw.cover)
        bg[film_pixels] = WATER_BASE + glow_level[film_pixels] * 10 + ripple_level[film_pixels]
        shore_bg = shore_lit & (light > np.float32(0.25))
        bg[shore_bg] = WATER_BASE + glow_level[shore_bg] * 10 + ripple_level[shore_bg]
        bg[self.sky] = self.sky_bg[self.sky]
        bg[self.headland] = 0
        return chars, colors, bg


class Plankton(Animation):
    def __init__(self, config, width, height, rng, colors):
        super().__init__(config, width, height, rng, colors)
        seed = config.plankton_seed if config.plankton_seed is not None else int(rng.integers(0, 0x7FFFFFFF))
        self.fps = max(1, config.plankton_fps)
        self.frame_interval = 1.0 / self.fps
        self.t = float(max(0.0, config.plankton_at))
        self.previous = time.monotonic()
        self.ocean = Ocean(
            width,
            height,
            seed=seed,
            swell=max(0.0, config.plankton_swell),
            period=max(0.1, config.plankton_period),
            cliff=max(0.5, config.plankton_cliff),
            moon=float(np.clip(config.plankton_moon, 0.0, 1.0)),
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
        if dt >= self.frame_interval - 0.002:
            self.t += dt
            self.previous = now
            return True
        return False

    def draw(self, buf):
        ch, col_idx, bg_idx = self.ocean.frame(self.t)
        buf.ch[:, :] = ch
        buf.fg[:, :] = FG_LUT[col_idx]
        buf.bg[:, :] = BG_LUT[bg_idx]
