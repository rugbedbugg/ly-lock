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
    return np.clip(x, _ZERO, _ONE)


def _clamp01_in(x):
    np.maximum(x, _ZERO, out=x)
    np.minimum(x, _ONE, out=x)
    return x


def smooth(a, b, x):
    u = np.subtract(x, np.float32(a))
    u *= np.float32(1.0 / (b - a))
    np.maximum(u, _ZERO, out=u)
    np.minimum(u, _ONE, out=u)
    t = _THREE - _TWO * u
    u *= u
    u *= t
    return u


def _hash_u32_inplace(n):
    tmp = np.right_shift(n, _U32_13)
    n ^= tmp
    n *= _U32_D
    np.right_shift(n, _U32_16, out=tmp)
    n ^= tmp
    return n


def hash2(x, y, seed=0):
    """Reproducible integer lattice hash, vectorized across the screen."""
    seed_off = np.uint32((seed * _U32_C) & 0xFFFFFFFF)
    n = np.asarray(x, dtype=np.int32).astype(np.uint32)
    n *= _U32_A
    n += np.asarray(y, dtype=np.int32).astype(np.uint32) * _U32_B
    n += seed_off
    _hash_u32_inplace(n)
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
    _hash_u32_inplace(n)
    h = n.astype(np.float32) * _INV_U32
    a = h[0] + (h[1] - h[0]) * u
    b = h[2] + (h[3] - h[2]) * u
    return a + (b - a) * v


def _precompute_axis_x(x, seed):
    """Precompute time-invariant horizontal lattice hashes and cubic weight."""
    fi = np.floor(x)
    u = (x - fi).astype(np.float32)
    u *= u * (_THREE - _TWO * u)
    ix = fi.astype(np.int32).astype(np.uint32) * _U32_A + np.uint32((seed * _U32_C) & 0xFFFFFFFF)
    return ix, ix + _U32_A, u


def _precompute_axis_y(y):
    """Precompute time-invariant vertical lattice hashes and cubic weight."""
    fj = np.floor(y)
    v = (y - fj).astype(np.float32)
    v *= v * (_THREE - _TWO * v)
    jy = fj.astype(np.int32).astype(np.uint32) * _U32_B
    return jy, jy + _U32_B, v


def gaussian(x, width):
    z = np.divide(x, width)
    z *= z
    z *= np.float32(-0.5)
    np.exp(z, out=z)
    return z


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
        self.sky = self.y < self.horizon
        sea_rows = np.flatnonzero(~self.sky[:, 0])
        self.sea_row = int(sea_rows[0]) if sea_rows.size else height
        self.sh = height - self.sea_row
        sr = self.sea_row

        self.grain_full = hash2(xx, yy, seed + 3)
        self.grain2_full = hash2(xx, yy, seed + 19)

        # Sky precomputation (rows 0..sr)
        shore_x_full = ((xx + 0.5) * 0.5 / height * (550.0 / 276.0)).astype(np.float32)
        sky_y = self.y[:sr]
        sky_sx = shore_x_full[:sr]
        sky_grain = self.grain_full[:sr]
        sky_grain2 = self.grain2_full[:sr]
        headland_slope = _ONE - _clamp01(sky_sx / np.float32(0.28))
        headland = (sky_sx < np.float32(0.28)) & (sky_y > self.horizon - np.float32(0.020) * headland_slope)
        self.star = (sky_grain > np.float32(0.957)) & ~headland
        lamp = headland & (sky_grain2 > np.float32(0.82))
        self.star_grain2 = sky_grain2[self.star]
        self.star_phase = self.star_grain2 * np.float32(31.0)
        self.star_base = np.float32(0.20) + np.float32(0.48) * self.star_grain2
        self.star_chars = np.where(
            self.star_grain2 > np.float32(0.82),
            CH_STAR,
            np.where(self.star_grain2 > np.float32(0.55), CH_PLUS, CH_DOT),
        ).astype(np.int32)
        self.sky_chars_base = np.full((sr, width), CH_SPACE, dtype=np.int32)
        self.sky_chars_base[self.star] = self.star_chars
        self.sky_chars_base[lamp] = CH_STAR
        self.sky_col_base = np.full((sr, width), 4 * 16, dtype=np.int16)
        self.sky_col_base[lamp] = 5 * 16 + round(0.75 * 15.0)
        self.sky_bg_rows = SKY_BASE + np.clip(
            np.rint(sky_y / self.horizon * np.float32(11.0)), 0, 11
        ).astype(np.int16)
        self.sky_bg_rows[headland] = 0

        # Sea + shore region (rows sr..height)
        self.sea_xx = xx[sr:]
        self.sea_yy = yy[sr:]
        self.x1 = self.x[sr : sr + 1, :]  # (1, w)
        self.x_sea = self.x[sr:]
        self.v1 = _clamp01((self.y[sr:, :1] - self.horizon) / np.float32(1.0 - 0.085))  # (sh, 1)
        self.v = np.broadcast_to(self.v1, (self.sh, width)).copy()
        self.d1 = self.v1 + np.float32(0.075)  # (sh, 1)
        self.inv_d1 = _ONE / self.d1
        self.world_x = (self.x1 - np.float32(0.12)) * self.inv_d1
        self.wz1 = np.float32((cliff / 22.0) ** 0.4) * self.inv_d1  # (sh, 1)
        self.surface_x1 = shore_x_full[sr : sr + 1, :]  # (1, w)
        self.grain = self.grain_full[sr:]
        self.grain2 = self.grain2_full[sr:]

        v = self.v
        v1 = self.v1
        shore_x = shore_x_full[sr:]
        shore_1d = curve(
            v1[:, 0],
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
        )[:, None]
        shore_1d = shore_1d + (
            np.float32(0.009) * np.sin(np.float32(43.0) * v1 + np.float32(1.4))
            + np.float32(0.005) * np.sin(np.float32(71.0) * v1 + np.float32(0.8))
            + np.float32(0.007) * (noise(v1 * np.float32(21.0), np.float32(4.2), seed + 8) - _HALF)
        )
        self.shore_dist = shore_x - shore_1d
        self.swash_scale = (np.float32(0.007) + np.float32(0.037) * v1) * np.float32((22.0 / cliff) ** 0.4)
        self.shallow_width = np.float32(0.14) + np.float32(0.40) * v1
        distance = np.maximum(self.shore_dist, _ZERO)
        self.shallow = np.exp(-distance / self.shallow_width)
        self.phase_gradient1 = np.float32(height / (0.5 * (550.0 / 276.0) * width)) / (
            self.d1 * np.float32(0.63)
        )
        bend_field = (
            np.float32(0.065) * np.sin(np.float32(10.8) * v1 + np.float32(1.5) * distance + np.float32(0.8))
            + np.float32(0.026) * np.sin(np.float32(24.2) * v1 - np.float32(2.0) * distance + np.float32(2.1))
            + np.float32(0.009) * np.sin(np.float32(43.0) * v1 + np.float32(3.0) * distance + np.float32(0.2))
        )
        crest_warp = bend_field * (-np.expm1(-distance / np.float32(0.40)))
        shore_bend1 = (
            np.float32(0.065) * np.sin(np.float32(10.8) * v1 + np.float32(0.8))
            + np.float32(0.026) * np.sin(np.float32(24.2) * v1 + np.float32(2.1))
            + np.float32(0.009) * np.sin(np.float32(43.0) * v1 + np.float32(0.2))
        )
        shore_gradient1 = self.phase_gradient1 * (np.float32(1.65) + shore_bend1 / np.float32(0.40))
        self.arrival_offset1 = (
            np.float32(-0.80) + np.float32(0.19) * v1 + np.float32(0.045) * np.sin(v1 * np.float32(15.0))
        )
        travel = (
            distance
            + np.float32(0.65) * self.shallow_width * (-np.expm1(-distance / self.shallow_width))
            + crest_warp
        )
        self.phase_travel = self.phase_gradient1 * travel
        self.land = self.shore_dist < _ZERO
        self.not_land = ~self.land
        self.sediment = noise(shore_x * np.float32(41.0), v * np.float32(37.0), seed + 80)
        self.sand_streak = noise(shore_x * np.float32(145.0), v * np.float32(12.0), seed + 81)

        a = swell / 1.1
        self.a = np.float32(a)
        self.a_glow = np.float32(min(float(a), 1.7))
        self.a_iso = np.float32(min(float(a), 1.4))
        self.bore = self.shallow ** np.float32(1.5)
        self.wave_height = _ONE - np.float32(0.72) * self.bore
        self.inv_crest_width = _ONE / (
            np.float32(0.025 + 0.020 * min(a, 2.0)) * (_ONE + np.float32(1.15) * self.bore)
        )
        self.inv_roller_width = _ONE / (np.float32(0.075) + np.float32(0.09) * self.bore)
        self.inv_glow_width = _ONE / (np.float32(0.13) + np.float32(0.07) * self.bore)
        self.roller_scale = _ONE - np.float32(0.42) * self.bore
        self.glow_scale = _ONE - np.float32(0.55) * self.bore
        self.bore_active = np.float32(0.24) * self.bore * (_ONE - np.float32(0.60) * self.bore) * self.a
        self.inv_trail_tau = np.float32(-self.period) / (np.float32(1.05) + np.float32(0.65) * self.bore)
        self.active_v1 = (np.float32(0.38) + np.float32(0.62) * smooth(0.015, 0.19, v1)) * self.a
        self.bore_period = period / 0.76
        grad_safe = np.maximum(shore_gradient1, np.float32(1e-5))
        incoming_speed = np.float32(1.0 / self.bore_period) / grad_safe
        launch_raw = np.minimum(incoming_speed / self.swash_scale, np.float32(2.8))
        launch1 = np.maximum(launch_raw * np.float32(math.sqrt(a)), _ZERO)  # (sh, 1)

        self.mist1 = np.exp(-v1 * np.float32(11.0)) * np.float32(0.06) + np.float32(0.026 + 0.07 * moon)
        self.handoff = _ONE - np.exp(-distance / (np.float32(0.008) + np.float32(0.016) * v1))
        self.wake_handoff = np.where(self.land, _ZERO, self.handoff)
        self.base_damp = np.float32(0.50) * np.exp(
            -np.maximum(-self.shore_dist, _ZERO) / (np.float32(0.012) + np.float32(0.035) * v1)
        )
        self.rock = np.float32(0.58) * self.sediment + np.float32(0.42) * self.sand_streak
        self.ambient_exp1 = np.float32(0.14) + np.float32(0.17) * np.exp(-v1 * np.float32(9.0))
        self.distant_v1 = np.float32(0.75) + np.float32(0.25) * (_ONE - v1)
        self.bend_static1 = np.float32(0.025) * np.sin(v1 * np.float32(23.0) - np.float32(0.4)) * smooth(
            0.12, 0.65, v1
        )
        self.v1_108 = v1 * np.float32(10.8)
        self.ripple_base = self.wz1 * np.float32(49.0) + self.x1 * np.float32(17.0)
        self.streak_base = self.wz1 * np.float32(56.0) + self.surface_x1 * np.float32(5.0)
        self.grain_bright = np.float32(0.78) + np.float32(0.55) * self.grain
        self.flash_grain2 = np.float32(0.45) + np.float32(0.65) * self.grain2
        self.iso_static = self.not_land & (self.grain2 > np.float32(0.988)) & (v > np.float32(0.18))
        self.grain_lt_74 = self.grain < np.float32(0.74)
        self.grain_lt_60 = self.grain < np.float32(0.60)
        self.grain_lt_43 = self.grain < np.float32(0.43)
        self.grain_lt_86 = self.grain < np.float32(0.86)
        self.wet_base_static = (
            np.float32(0.16) + np.float32(0.23) * self.rock + np.float32(0.22) * (self.grain2**3)
        )
        self.sand_tone_static = np.float32(0.72) + np.float32(0.38) * (self.rock - _HALF)
        self.hash_cache = None

        # Precompute static dry-land characters and intensities.
        dry_base = np.float32(0.11) + np.float32(0.25) * self.rock + np.float32(0.26) * (self.grain2**3)
        dry_int = dry_base * (np.float32(0.90) + np.float32(0.10) * v1)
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

        # Precompute time-invariant swash quantities and active coastal band.
        duration = np.float32(0.82 * self.bore_period)
        acc1 = _TWO * launch1 / duration
        inland = -self.shore_dist / self.swash_scale
        reach1 = launch1 * duration / np.float32(4.0)
        safe_acc1 = np.maximum(acc1, np.float32(1e-8))
        active1 = launch1 > np.float32(1e-5)
        self.sw_u1 = launch1
        self.sw_duration = duration
        self.sw_acc1 = acc1
        self.sw_tail = np.float32(0.16 * self.bore_period)
        self.sw_active1 = active1

        # Cells outside this coastal band have zero cover, wet, film, front, and drained.
        max_neg = launch1 * self.sw_tail
        sw_mask = (inland >= -(max_neg + np.float32(3.5))) & (inland <= reach1 + np.float32(3.5))
        self.sw_rows, self.sw_cols = np.nonzero(sw_mask)
        self.sw_inland = inland[self.sw_rows, self.sw_cols]
        sw_u = launch1[self.sw_rows, 0]
        sw_acc = acc1[self.sw_rows, 0]
        sw_safe_acc = safe_acc1[self.sw_rows, 0]
        sw_reach = reach1[self.sw_rows, 0]
        sw_g2 = self.grain2[self.sw_rows, self.sw_cols]
        root = np.sqrt(np.maximum(sw_u * sw_u - _TWO * sw_acc * np.maximum(self.sw_inland, _ZERO), _ZERO))
        self.sw_inland_fade = smooth(-1.0, -0.08, self.sw_inland)
        self.sw_edge_width = np.float32(0.20) + np.float32(0.06) * sw_g2
        self.sw_inv_2edge = _ONE / (_TWO * self.sw_edge_width)
        self.sw_retreat = (sw_u + root) / sw_safe_acc
        self.sw_reached = (self.sw_inland >= _ZERO) & (self.sw_inland <= sw_reach) & active1[self.sw_rows, 0]
        self.sw_feather = smooth(-0.20, 0.25, sw_reach - self.sw_inland)
        self.sw_reached_feather = self.sw_reached.astype(np.float32) * self.sw_feather
        self.sw_front_sigma = np.float32(0.28) + np.float32(0.10) * sw_g2
        self.sw_drain_scale = np.float32(0.30) + np.float32(0.70) * sw_g2
        self.front_band = gaussian(self.shore_dist, np.float32(0.009) + np.float32(0.013) * v1)

        # Precompute time-invariant noise axes for all 6 per-frame noise fields.
        self._nx_group = _precompute_axis_x(self.world_x * np.float32(2.1) + _ONE, seed + 7)
        self._nx_patch = _precompute_axis_x(self.world_x * np.float32(5.0), seed + 31)
        self._nx_flecks = _precompute_axis_x(self.world_x * np.float32(12.5), seed + 47)
        self._ny_ripple = _precompute_axis_y(self.wz1 * np.float32(9.5))
        self._ny_streak = _precompute_axis_y(self.wz1 * np.float32(12.0))
        self._ny_shade = _precompute_axis_y(self.wz1 * np.float32(5.0))
        self._wz_group = self.wz1 * np.float32(2.7)
        self._wz_patch = self.wz1 * np.float32(4.5)
        self._wz_flecks = self.wz1 * np.float32(9.2)
        self._x_ripple = self.x1 * np.float32(35.0)
        self._x_streak = self.surface_x1 * np.float32(8.0)
        self._x_shade = self.surface_x1 * np.float32(4.0)
        self._seed_ripple = np.uint32(((seed + 5) * _U32_C) & 0xFFFFFFFF)
        self._seed_streak = np.uint32(((seed + 91) * _U32_C) & 0xFFFFFFFF)
        self._seed_shade = np.uint32(((seed + 92) * _U32_C) & 0xFFFFFFFF)

        # Scratch buffers reused every frame to eliminate allocation churn.
        shape = (self.sh, width)
        self._nu = np.empty(shape, dtype=np.uint32)
        self._nt = np.empty(shape, dtype=np.uint32)
        self._nf0 = np.empty(shape, dtype=np.float32)
        self._nf1 = np.empty(shape, dtype=np.float32)
        self._nf2 = np.empty(shape, dtype=np.float32)
        self._sw_cover = np.zeros(shape, dtype=np.float32)
        self._sw_wet = np.zeros(shape, dtype=np.float32)
        self._sw_film = np.zeros(shape, dtype=np.float32)
        self._sw_front = np.zeros(shape, dtype=np.float32)
        self._sw_drained = np.zeros(shape, dtype=np.float32)
        self._chars_out = np.empty((height, width), dtype=np.int32)
        self._colors_out = np.empty((height, width), dtype=np.int16)
        self._bg_out = np.empty((height, width), dtype=np.int16)
        self._mat = np.empty(shape, dtype=np.int16)
        self._halo = np.empty(shape, dtype=np.float32)
        self._soft_halo = np.empty(shape, dtype=np.float32)
        self._chars_out[:sr] = self.sky_chars_base
        self._colors_out[:sr] = self.sky_col_base
        self._bg_out[:sr] = self.sky_bg_rows

    def _hash_corner(self, ix, jy, out_f):
        n, tmp = self._nu, self._nt
        np.add(ix, jy, out=n)
        np.right_shift(n, _U32_13, out=tmp)
        n ^= tmp
        n *= _U32_D
        np.right_shift(n, _U32_16, out=tmp)
        n ^= tmp
        np.multiply(n, _INV_U32, out=out_f, casting="unsafe")
        return out_f

    def _noise_const_x(self, nx, y1):
        ix, ix1, u = nx
        fj = np.floor(y1)
        v = (y1 - fj).astype(np.float32)
        v *= v * (_THREE - _TWO * v)
        jy = fj.astype(np.int32).astype(np.uint32) * _U32_B
        jy1 = jy + _U32_B
        f0, f1, f2 = self._nf0, self._nf1, self._nf2
        self._hash_corner(ix, jy, f0)
        self._hash_corner(ix1, jy, f1)
        f1 -= f0
        f1 *= u
        f0 += f1
        self._hash_corner(ix, jy1, f2)
        self._hash_corner(ix1, jy1, f1)
        f1 -= f2
        f1 *= u
        f2 += f1
        f2 -= f0
        f2 *= v
        return f0 + f2

    def _noise_const_y(self, x1, ny, seed_off):
        jy, jy1, v = ny
        fi = np.floor(x1)
        u = (x1 - fi).astype(np.float32)
        u *= u * (_THREE - _TWO * u)
        ix = fi.astype(np.int32).astype(np.uint32) * _U32_A + seed_off
        ix1 = ix + _U32_A
        f0, f1, f2 = self._nf0, self._nf1, self._nf2
        self._hash_corner(ix, jy, f0)
        self._hash_corner(ix1, jy, f1)
        f1 -= f0
        f1 *= u
        f0 += f1
        self._hash_corner(ix, jy1, f2)
        self._hash_corner(ix1, jy1, f1)
        f1 -= f2
        f1 *= u
        f2 += f1
        f2 -= f0
        f2 *= v
        return f0 + f2

    def _twinkle_hashes(self, it):
        if self.hash_cache is not None and self.hash_cache[0] == it:
            return self.hash_cache[1], self.hash_cache[2]
        r0 = hash2(self.sea_xx, self.sea_yy, self.seed + 101 + it)
        r1 = hash2(self.sea_xx, self.sea_yy, self.seed + 102 + it)
        self.hash_cache = (it, r0, r1)
        return r0, r1

    def _swash_step(self, age1):
        # Row-level quantities on 1D (sh, 1) first, then scatter onto coastal band.
        u1, duration, acc1, tail = self.sw_u1, self.sw_duration, self.sw_acc1, self.sw_tail
        run1 = u1 * age1 - _HALF * acc1 * (age1 * age1)
        returning1 = smooth(0.47, 0.57, age1 / duration)
        after1 = np.maximum(age1 - duration, _ZERO)
        run1 = np.where(age1 <= duration, run1, -u1 * tail * (_ONE - np.exp(-after1 / tail)))
        envelope1 = (_ONE - smooth(float(duration), self.bore_period, age1)) * self.sw_active1
        speed1 = np.abs(u1 - acc1 * np.minimum(age1, duration))
        front_row = (
            (np.float32(0.62) + np.float32(0.38) * _clamp01_in(speed1 * np.float32(1.0 / 1.6)))
            * envelope1
            * smooth(-0.10, 0.14, age1 * np.float32(1.0 / self.bore_period))
            * (_ONE - np.float32(0.16) * returning1)
        )
        run_pos1 = np.float32(0.055) * np.maximum(run1, _ZERO)
        drain_row = returning1 * envelope1

        rows, cols = self.sw_rows, self.sw_cols
        run = run1[rows, 0]
        age = age1[rows, 0]
        env = envelope1[rows, 0]
        diff = run - self.sw_inland
        u_cov = _clamp01_in((diff + self.sw_edge_width) * self.sw_inv_2edge)
        cover = (u_cov * u_cov * (_THREE - _TWO * u_cov)) * env * self.sw_inland_fade
        film = cover * (np.float32(0.30) + np.float32(0.70) * smooth(0.0, 0.85, diff))
        front = gaussian(-diff, self.sw_front_sigma + run_pos1[rows, 0]) * front_row[rows, 0]
        drainage = (
            gaussian(np.float32(0.65) - diff, np.float32(0.52)) * drain_row[rows, 0] * self.sw_drain_scale
        )
        elapsed = np.where(
            age >= self.sw_retreat,
            age - self.sw_retreat,
            age + np.float32(self.bore_period) - self.sw_retreat,
        )
        el_pos = np.maximum(elapsed, _ZERO)
        rf = self.sw_reached_feather
        moisture = np.exp(el_pos * np.float32(-1.0 / 9.0)) * rf
        wet = np.maximum(moisture, cover)
        drained = np.maximum(
            np.exp(el_pos * np.float32(-1.0 / 1.8)) * rf * (_ONE - cover),
            np.float32(0.65) * drainage,
        )

        self._sw_cover[rows, cols] = cover
        self._sw_wet[rows, cols] = wet
        self._sw_film[rows, cols] = film
        self._sw_front[rows, cols] = front
        self._sw_drained[rows, cols] = drained
        return Swash(self._sw_cover, self._sw_wet, self._sw_film, self._sw_front, self._sw_drained)

    def frame(self, t):
        sr = self.sea_row
        a = self.a
        tf = np.float32(t)
        cycle = t / self.period

        group_n = self._noise_const_x(self._nx_group, self._wz_group - np.float32(0.22) * tf)
        patch = self._noise_const_x(self._nx_patch, self._wz_patch - np.float32(0.34) * tf)
        flecks = self._noise_const_x(self._nx_flecks, self._wz_flecks - np.float32(0.42) * tf)
        ripple_n = self._noise_const_y(
            self._x_ripple + np.float32(0.26) * tf, self._ny_ripple, self._seed_ripple
        )
        streak_noise = self._noise_const_y(
            self._x_streak + np.float32(0.11) * tf, self._ny_streak, self._seed_streak
        )
        long_shade = self._noise_const_y(
            self._x_shade - np.float32(0.09) * tf, self._ny_shade, self._seed_shade
        )

        bend1 = (
            np.float32(0.048) * np.sin(self.v1_108 + np.float32(0.55 + 0.25 * math.sin(cycle * TAU)))
            + self.bend_static1
        )
        shore_phase1 = np.float32(cycle * 0.76) + self.arrival_offset1
        phase = shore_phase1 + self.phase_travel
        delta = (phase + _HALF) % _ONE - _HALF

        group = np.float32(0.58) + np.float32(0.42) * group_n
        z = delta * self.inv_crest_width
        z *= z
        z *= np.float32(-0.5)
        np.exp(z, out=z)
        z *= group
        z *= self.wave_height
        crest = z

        z = (delta - np.float32(0.045)) * self.inv_roller_width
        z *= z
        z *= np.float32(-0.5)
        np.exp(z, out=z)
        z *= group
        z *= self.roller_scale
        roller = z

        trail_exp = np.maximum(delta, _ZERO) * self.inv_trail_tau
        np.exp(trail_exp, out=trail_exp)
        trail = smooth(0.0, 0.045, delta)
        trail *= trail_exp
        trail *= _ONE - smooth(0.35, 0.50, delta)

        foam = np.float32(0.54) * roller + np.float32(0.29) * trail
        foam *= np.float32(0.30) + np.float32(0.95) * patch
        foam *= _HALF + np.float32(0.65) * flecks
        foam *= a
        _clamp01_in(foam)

        ripple = np.sin(self.ripple_base + np.float32(1.5) * tf + np.float32(5.0) * ripple_n)
        np.maximum(ripple, _ZERO, out=ripple)
        ripple *= ripple
        ripple *= ripple
        ripple *= ripple

        swellshade = _HALF + _HALF * np.cos(np.float32(TAU) * (phase - np.float32(0.22))) * self.wave_height
        background = (
            self.mist1
            + np.float32(0.064) * swellshade
            + np.float32(0.055) * ripple_n
            + np.float32(0.11) * ripple * (np.float32(0.25) + np.float32(0.75) * ripple_n)
        )

        active = (np.float32(0.88) * crest + np.float32(0.36) * roller + np.float32(0.13) * trail) * (
            np.float32(0.35) + np.float32(0.9) * patch
        )
        active *= self.active_v1
        z = (delta - np.float32(0.07)) * np.float32(1.0 / 0.14)
        z *= z
        z *= np.float32(-0.5)
        np.exp(z, out=z)
        z *= self.bore_active
        z *= patch
        active += z

        bore_age1 = (shore_phase1 % _ONE) * np.float32(self.bore_period)
        sw = self._swash_step(bore_age1)

        distant = _ONE - np.float32(0.76) * smooth(
            1.05, 1.65, (self.x1 - np.float32(0.085) - bend1) * self.inv_d1
        )
        active *= distant
        _clamp01_in(active)

        z = (delta - np.float32(0.025)) * self.inv_glow_width
        z *= z
        z *= np.float32(-0.5)
        np.exp(z, out=z)
        z *= group
        z *= self.glow_scale
        glow = (np.float32(0.30) * z + np.float32(0.14) * trail * patch) * self.a_glow
        glow *= distant

        tick = t * 5.5
        it = int(tick)
        f = np.float32(tick - it)
        r0, r1 = self._twinkle_hashes(it)
        p = np.float32(0.035) + active * np.float32(0.48)
        np.minimum(p, np.float32(0.65), out=p)
        thr = _ONE - p
        flash = ((r0 > thr) * (_ONE - f) + (r1 > thr) * f) * active
        flash *= self.flash_grain2

        arrival1 = gaussian(np.minimum(bore_age1, np.float32(self.bore_period) - bore_age1), np.float32(0.48))
        handoff = self.handoff
        moving_front = np.maximum(sw.front, np.float32(0.36) * arrival1 * self.front_band)
        swash_light = (
            (np.float32(0.86) * moving_front + np.float32(0.24) * sw.film + np.float32(0.22) * sw.drained)
            * (np.float32(0.72) + np.float32(0.40) * patch)
            * a
        )
        _clamp01_in(swash_light)

        light = active * np.float32(0.34) + glow * np.float32(0.55) + flash * np.float32(0.96)
        _clamp01_in(light)
        light *= handoff
        np.maximum(light, swash_light, out=light)
        land = self.land
        land_cap = (
            sw.front[land] * np.float32(0.9)
            + sw.cover[land] * _HALF
            + sw.drained[land] * np.float32(0.20)
        )
        light[land] = np.minimum(light[land], land_cap)

        damp = np.maximum(sw.wet, self.base_damp)
        wet = land & (damp > np.float32(0.15))
        if wet.any():
            wet_src = (
                np.float32(0.55) * glow[wet]
                + np.float32(0.45) * light[wet]
                + np.float32(0.12) * foam[wet]
            )
            wet_reflect = _clamp01_in(np.float32(0.12) + np.float32(0.62) * wet_src * damp[wet])
            wet_noise = noise(
                self.x_sea[wet] * np.float32(52.0) + np.float32(1.4),
                self.v[wet] * np.float32(29.0) - np.float32(0.25) * tf,
                self.seed + 63,
            )
            wet_tex = np.float32(0.35) + np.float32(0.65) * wet_noise
        else:
            wet_reflect = np.empty(0, dtype=np.float32)
            wet_tex = np.empty(0, dtype=np.float32)

        s = np.cos(self.streak_base + np.float32(2.6) * streak_noise + np.float32(0.85) * tf)
        np.maximum(s, _ZERO, out=s)
        s2 = s * s
        s4 = s2 * s2
        s8 = s4 * s4
        streak = (s8 * s4 * s2) * smooth(0.27, 0.76, streak_noise)
        trough = smooth(0.1, 0.85, swellshade)
        specular = streak * (np.float32(0.27) + np.float32(0.73) * trough) * self.distant_v1

        wake = (
            (np.float32(0.42) * roller + np.float32(0.52) * trail)
            * patch
            * (np.float32(0.4) + np.float32(0.6) * flecks)
            * distant
            * a
        )
        _clamp01_in(wake)
        wake *= self.wake_handoff
        emission = _clamp01_in(light * np.float32(1.15) + wake * np.float32(0.65))

        isolated = self.iso_static & (r0 > np.float32(0.76))
        isolated_strength = None
        if isolated.any():
            iso_val = (
                (np.float32(0.18) + np.float32(0.45) * r0[isolated])
                * (np.float32(0.45) + np.float32(0.55) * patch[isolated])
                * self.a_iso
            )
            emission[isolated] = np.maximum(emission[isolated], iso_val)
            isolated_strength = iso_val

        chars = self._chars_out[sr:]
        chars.fill(CH_SPACE)
        mat = self._mat
        mat.fill(0)
        intensity = _clamp01_in(
            (background * np.float32(0.85) + np.float32(0.09) * long_shade + np.float32(0.56) * specular)
            * self.grain_bright
        )
        chars[self.grain_lt_74] = CH_DOT
        chars[self.grain_lt_60 & (ripple > np.float32(0.28))] = CH_DASH
        chars[self.grain_lt_43 & (ripple > np.float32(0.65))] = CH_TILDE

        streak_mask = (specular > np.float32(0.075)) & self.grain_lt_86
        chars[streak_mask] = np.where(specular[streak_mask] > np.float32(0.35), CH_EQ, CH_DASH)
        mat[streak_mask] = 1

        foam_thresh = np.float32(0.15) + foam * np.float32(1.8)
        np.minimum(foam_thresh, np.float32(0.94), out=foam_thresh)
        foam_mask = (foam > np.float32(0.09)) & (self.grain < foam_thresh)
        mat[foam_mask] = 1
        intensity[foam_mask] = np.maximum(
            intensity[foam_mask], _clamp01_in(foam[foam_mask] * np.float32(0.88) + np.float32(0.09))
        )
        chars[foam_mask] = np.where(self.grain2[foam_mask] > np.float32(0.65), CH_TILDE, CH_DASH)

        lit_thresh = np.float32(0.36) + emission * np.float32(1.5)
        np.minimum(lit_thresh, np.float32(0.98), out=lit_thresh)
        lit = (emission > np.float32(0.055)) & (self.grain < lit_thresh)
        mat[lit] = 2
        intensity[lit] = _clamp01_in(np.float32(0.055) + emission[lit] * np.float32(0.95))
        lit_idx = (emission[lit] * np.float32(8.0) + self.grain2[lit] * np.float32(4.0)).astype(np.int32)
        np.maximum(lit_idx, 0, out=lit_idx)
        np.minimum(lit_idx, len(LIT_GLYPHS) - 1, out=lit_idx)
        chars[lit] = LIT_GLYPHS[lit_idx]

        spark = (flash > np.float32(0.20)) & lit
        if spark.any():
            chars[spark] = np.where(
                self.grain2[spark] > np.float32(0.83),
                CH_STAR,
                np.where(self.grain2[spark] > np.float32(0.48), CH_ZERO, CH_LOWER_O),
            )
            intensity[spark] = _clamp01_in(np.float32(0.54) + flash[spark] * np.float32(0.60))
        if isolated_strength is not None:
            iso_ys, iso_xs = np.nonzero(isolated)
            keep = (isolated_strength > np.float32(0.22)) & lit[iso_ys, iso_xs]
            if keep.any():
                ky, kx = iso_ys[keep], iso_xs[keep]
                kv = np.maximum(flash[ky, kx], isolated_strength[keep])
                g2 = self.grain2[ky, kx]
                chars[ky, kx] = np.where(
                    g2 > np.float32(0.83), CH_STAR, np.where(g2 > np.float32(0.48), CH_ZERO, CH_LOWER_O)
                )
                intensity[ky, kx] = _clamp01_in(np.float32(0.54) + kv * np.float32(0.60))

        # Preserve water values only on shore_lit cells before overwriting land.
        shore_lit = land & lit & (light > np.float32(0.075))
        sl_chars = chars[shore_lit].copy()
        sl_mat = mat[shore_lit].copy()
        sl_int = intensity[shore_lit].copy()

        dry_land = land & ~wet
        mat[dry_land] = 3
        intensity[dry_land] = self.dry_intensity[dry_land]
        chars[dry_land] = self.dry_chars[dry_land]

        if wet.any():
            mat[wet] = 6
            wet_base = self.wet_base_static[wet] * (_ONE - np.float32(0.26) * damp[wet])
            intensity[wet] = _clamp01_in(wet_base + np.float32(0.28) * wet_reflect * wet_tex)
            wet_grain = self.grain[wet]
            wet_chars = np.full(wet_grain.shape, CH_SPACE, dtype=np.int32)
            wet_chars[wet_grain < (np.float32(0.59) + np.float32(0.12) * wet_reflect)] = CH_DOT
            wet_chars[wet_grain < (np.float32(0.27) + np.float32(0.18) * wet_reflect)] = CH_COLON
            wet_chars[wet_grain < (np.float32(0.06) + np.float32(0.16) * wet_reflect)] = CH_SEMI
            chars[wet] = wet_chars

        sheet = land & (sw.cover > np.float32(0.04))
        film_glint = sheet & (self.grain < np.float32(0.30) + np.float32(0.52) * sw.cover)
        if film_glint.any():
            mat[film_glint] = 7
            intensity[film_glint] = (
                np.float32(0.12)
                + np.float32(0.22) * ripple[film_glint]
                + np.float32(0.28) * sw.film[film_glint]
            )
            chars[film_glint] = np.where(ripple[film_glint] > np.float32(0.34), CH_DASH, CH_DOT)

        if shore_lit.any():
            chars[shore_lit] = sl_chars
            mat[shore_lit] = sl_mat
            intensity[shore_lit] = sl_int
            shore_spark = shore_lit & (light > np.float32(0.30)) & (r0 > np.float32(0.80))
            if shore_spark.any():
                chars[shore_spark] = np.where(
                    self.grain2[shore_spark] > np.float32(0.68), CH_LOWER_O, CH_PLUS
                )
                intensity[shore_spark] = _clamp01_in(np.float32(0.25) + np.float32(0.65) * light[shore_spark])

        # Update twinkling stars in sky rows.
        star_int = self.star_base + np.float32(0.14) * np.sin(np.float32(1.5) * tf + self.star_phase)
        star_lvl = np.rint(star_int * np.float32(15.0))
        np.maximum(star_lvl, _ZERO, out=star_lvl)
        np.minimum(star_lvl, np.float32(15.0), out=star_lvl)
        self._colors_out[:sr][self.star] = 4 * 16 + star_lvl.astype(np.int16)
        intensity *= np.float32(15.0)
        np.rint(intensity, out=intensity)
        np.maximum(intensity, _ZERO, out=intensity)
        np.minimum(intensity, np.float32(15.0), out=intensity)
        self._colors_out[sr:] = mat * 16 + intensity.astype(np.int16)

        halo = self._halo
        np.copyto(halo, emission)
        halo[:, 1:] += np.float32(0.48) * emission[:, :-1]
        halo[:, :-1] += np.float32(0.48) * emission[:, 1:]
        halo[1:, :] += np.float32(0.28) * emission[:-1, :]
        halo[:-1, :] += np.float32(0.28) * emission[1:, :]
        halo *= np.float32(1.0 / 2.52)

        soft_halo = self._soft_halo
        np.copyto(soft_halo, halo)
        if self.w > 2:
            soft_halo[:, 2:] += np.float32(0.40) * halo[:, :-2]
            soft_halo[:, :-2] += np.float32(0.40) * halo[:, 2:]
        soft_halo *= np.float32(1.0 / 1.8)

        ambient = _clamp01_in(
            self.ambient_exp1
            + np.float32(0.36) * long_shade
            + np.float32(0.23) * trough
            + np.float32(0.46) * specular
        )
        glow_mix = (
            np.float32(0.60) * halo
            + np.float32(0.26) * soft_halo
            + np.float32(0.23) * glow * handoff
            + np.float32(0.18) * wake
        )
        glow_mix *= np.float32(23.0)
        np.rint(glow_mix, out=glow_mix)
        np.maximum(glow_mix, _ZERO, out=glow_mix)
        np.minimum(glow_mix, np.float32(23.0), out=glow_mix)
        glow_level = glow_mix.astype(np.int16)
        ambient *= np.float32(9.0)
        np.rint(ambient, out=ambient)
        np.maximum(ambient, _ZERO, out=ambient)
        np.minimum(ambient, np.float32(9.0), out=ambient)
        ripple_level = ambient.astype(np.int16)

        bg = self._bg_out[sr:]
        water_bg = WATER_BASE + glow_level * 10 + ripple_level
        np.copyto(bg, water_bg)
        sand_tone = _clamp01_in(self.sand_tone_static[land] - _HALF * damp[land])
        bg[land] = SAND_BASE + np.rint(sand_tone * np.float32(23.0)).astype(np.int16)
        film_pixels = sheet & (self.grain < sw.cover)
        bg[film_pixels] = water_bg[film_pixels]
        shore_bg = shore_lit & (light > np.float32(0.25))
        bg[shore_bg] = water_bg[shore_bg]
        return self._chars_out, self._colors_out, self._bg_out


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
        if dt >= self.frame_interval * 0.75:
            self.t += dt
            self.previous = now
            return True
        return False

    def draw(self, buf):
        ch, col_idx, bg_idx = self.ocean.frame(self.t)
        buf.ch[:, :] = ch
        buf.fg[:, :] = FG_LUT[col_idx]
        buf.bg[:, :] = BG_LUT[bg_idx]
