"""
realism.py — процедурный фильтр фотореализма (без ML).
Компоненты: grain (зерно), high-pass detail, HSV-вариация, виньетка.

Обработка идёт полосами: 8K-текстура больше не требует гигабайт
под float32-копии RGB и HSV.
"""

import math

import numpy as np
import cv2
from PIL import Image

BAND = 512


def _bands(h, band=BAND):
    for y0 in range(0, h, band):
        yield y0, min(h, y0 + band)


def _grain_noise(rows, w, sigma=1.0, band_halo=0):
    """Нормальный шум + размытие, нормированный по std. -1..1 float32."""
    n = np.random.randn(rows, w).astype(np.float32)
    if sigma > 0:
        n = cv2.GaussianBlur(n, (0, 0), sigmaX=sigma)
    std = float(np.std(n))
    if std > 1e-6:
        n /= std
    return np.clip(n / 3.0, -1.0, 1.0).astype(np.float32)


def _vignette_band(y0, y1, h, w, strength):
    """Виньетка для полосы строк [y0:y1]."""
    cy, cx = h / 2.0, w / 2.0
    yy = np.arange(y0, y1, dtype=np.float32) - cy
    xx = np.arange(w, dtype=np.float32) - cx
    r = np.sqrt(yy[:, None] ** 2 + xx[None, :] ** 2)
    r /= max(math.hypot(cy, cx), 1e-6)
    return (1.0 - r * strength).astype(np.float32)


def add_realism(pil, grain=0.15, highpass=0.30, variation=0.20, seed=None):
    """
    Процедурный фильтр фотореализма.

    grain:     0..1 — сила зерна (микро-шум)
    highpass:  0..1 — сила high-pass overlay (детализация)
    variation: 0..1 — неравномерность цвета/яркости + виньетка
    """
    if seed is not None:
        np.random.seed(seed)

    rgb = np.asarray(pil.convert("RGB"), dtype=np.uint8)
    h, w = rgb.shape[:2]
    short = min(h, w)

    sigma_fine = 0.8
    sigma_coarse = max(1.5, short / 800.0)
    sigma_hp = max(1.5, short / 512.0)
    sigma_big = max(8.0, short / 32.0)

    halo = int(math.ceil(max(sigma_coarse, sigma_hp, sigma_big) * 3)) + 2

    out = np.empty_like(rgb)

    for y0, y1 in _bands(h):
        t = max(0, y0 - halo)
        b = min(h, y1 + halo)
        rows = b - t

        f = rgb[t:b].astype(np.float32) * (1.0 / 255.0)

        # ─── 1. Grain ───
        if grain > 0:
            fine = _grain_noise(rows, w, sigma=sigma_fine)
            coarse = _grain_noise(rows, w, sigma=sigma_coarse)
            noise = fine * 0.7 + coarse * 0.3
            f += noise[..., None] * grain * 0.10
            del fine, coarse, noise

        # ─── 2. High-pass overlay ───
        if highpass > 0:
            u8 = np.clip(f * 255.0 + 0.5, 0, 255).astype(np.uint8)
            blur = cv2.GaussianBlur(u8, (0, 0), sigmaX=sigma_hp)
            hp = u8.astype(np.float32) - blur.astype(np.float32)
            f += hp[..., None] / 255.0 * highpass * 0.6
            del u8, blur, hp

        # ─── 3. HSV-вариация ───
        if variation > 0:
            big = _grain_noise(rows, w, sigma=sigma_big)
            small = _grain_noise(rows, w, sigma=2.0)
            v_map = big * 0.75 + small * 0.25
            del big, small

            u8 = np.clip(f * 255.0 + 0.5, 0, 255).astype(np.uint8)
            hsv = cv2.cvtColor(u8, cv2.COLOR_RGB2HSV).astype(np.float32)

            hsv[..., 0] += v_map * variation * 5.0
            np.mod(hsv[..., 0], 180.0, out=hsv[..., 0])
            hsv[..., 1] *= (1.0 + v_map * variation * 0.18)
            hsv[..., 2] *= (1.0 + v_map * variation * 0.12)

            np.clip(hsv[..., 0], 0, 179, out=hsv[..., 0])
            np.clip(hsv[..., 1], 0, 255, out=hsv[..., 1])
            np.clip(hsv[..., 2], 0, 255, out=hsv[..., 2])

            f = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB) \
                .astype(np.float32) * (1.0 / 255.0)
            del hsv, u8, v_map

        # ─── 4. Виньетка ───
        if variation > 0:
            vig = _vignette_band(t, b, h, w, variation * 0.20)
            f *= vig[..., None]
            del vig

        np.clip(f, 0.0, 1.0, out=f)
        o = slice(y0 - t, y0 - t + (y1 - y0))
        out[y0:y1] = (f[o] * 255.0 + 0.5).astype(np.uint8)

    return Image.fromarray(out, mode="RGB")
