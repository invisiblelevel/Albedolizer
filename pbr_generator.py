"""
pbr_generator.py — генерация PBR-карт из Albedo.

Внутренняя обработка идёт полосами (bands) в 8/16-битных буферах:
пиковая память зависит от размера полосы, а не от размера текстуры,
поэтому 8K-текстуры больше не занимают 5-8 ГБ.

Наружу карты отдаются как uint8 (8 бит) или uint16 (16 бит).
Сохранение — через save_pbr_map (Unicode-safe, без лишних копий).
"""

import struct
import zlib
import math

import numpy as np
import cv2
from PIL import Image, ImageFilter

# Высота полосы обработки. 512 строк даёт хороший баланс
# между пиковой памятью и накладными расходами на halo.
BAND = 512


# ═══════════════════════════════════════════════════════════
#  ПРИВЕДЕНИЕ ТИПОВ
# ═══════════════════════════════════════════════════════════

def to_u8(arr) -> np.ndarray:
    """Любой массив (float 0-1 / uint8 / uint16) → uint8."""
    if arr.dtype == np.uint8:
        return arr
    if arr.dtype == np.uint16:
        return (arr >> 8).astype(np.uint8)
    f = np.asarray(arr, dtype=np.float32)
    return np.clip(f * 255.0 + 0.5, 0, 255).astype(np.uint8)


def to_u16(arr) -> np.ndarray:
    """Любой массив (float 0-1 / uint8 / uint16) → uint16."""
    if arr.dtype == np.uint16:
        return arr
    if arr.dtype == np.uint8:
        return (arr.astype(np.uint16) * 257)
    f = np.asarray(arr, dtype=np.float32)
    return np.clip(f * 65535.0 + 0.5, 0, 65535).astype(np.uint16)


def to_float(arr) -> np.ndarray:
    """Любой массив → float32 0..1 (для внешних потребителей)."""
    if arr.dtype == np.uint8:
        return arr.astype(np.float32) / 255.0
    if arr.dtype == np.uint16:
        return arr.astype(np.float32) / 65535.0
    return np.clip(np.asarray(arr, dtype=np.float32), 0.0, 1.0)


def _as_rgb_u8(pil) -> np.ndarray:
    """PIL / ndarray → uint8 (H, W, 3). Не делает лишних копий."""
    if isinstance(pil, np.ndarray):
        arr = to_u8(pil)
        if arr.ndim == 2:
            return np.stack([arr, arr, arr], axis=2)
        return np.ascontiguousarray(arr[:, :, :3])
    return np.asarray(pil.convert("RGB"), dtype=np.uint8)


def _bands(h, band=BAND):
    for y0 in range(0, h, band):
        yield y0, min(h, y0 + band)


# ═══════════════════════════════════════════════════════════
#  ПОЛОСОВЫЕ ПРИМИТИВЫ
# ═══════════════════════════════════════════════════════════

def _blur_u8(img, radius, band=BAND):
    """PIL-размытие uint8 с перекрытием полос (halo)."""
    if radius is None or radius <= 0:
        return img.copy()
    h = img.shape[0]
    halo = int(math.ceil(radius * 3)) + 3
    out = np.empty_like(img)
    for y0, y1 in _bands(h, band):
        t = max(0, y0 - halo)
        b = min(h, y1 + halo)
        part = Image.fromarray(img[t:b], "L").filter(
            ImageFilter.GaussianBlur(radius))
        out[y0:y1] = np.asarray(part)[y0 - t: y0 - t + (y1 - y0)]
    return out


def _blur_float_banded(f32, radius, band=BAND):
    """Копия старого _blur_float, но полосами: квантует в u8, как раньше."""
    if radius is None or radius <= 0:
        return f32.copy()
    u8 = (np.clip(f32, 0.0, 1.0) * 255.0).astype(np.uint8)
    blurred = _blur_u8(u8, radius, band)
    return blurred.astype(np.float32) / 255.0


def _height_u8_exact(height_arr, band=BAND):
    """height (uint8/uint16/float) → uint8 ровно как floor(h*255)."""
    a = np.asarray(height_arr)
    if a.dtype == np.uint8:
        return a
    out = np.empty(a.shape[:2], np.uint8)
    if a.dtype == np.uint16:
        for y0, y1 in _bands(a.shape[0], band):
            out[y0:y1] = (a[y0:y1].astype(np.uint32) * 255 // 65535
                          ).astype(np.uint8)
    else:
        for y0, y1 in _bands(a.shape[0], band):
            out[y0:y1] = (np.clip(a[y0:y1], 0.0, 1.0) * 255.0
                          ).astype(np.uint8)
    return out


def _lum_u8(rgb, band=BAND):
    """Rec.709 яркость в uint8 (truncation — как в старом float-пайплайне)."""
    h, w = rgb.shape[:2]
    out = np.empty((h, w), np.uint8)
    for y0, y1 in _bands(h, band):
        f = rgb[y0:y1].astype(np.float32)
        lum = 0.2126 * f[:, :, 0] + 0.7152 * f[:, :, 1] + 0.0722 * f[:, :, 2]
        out[y0:y1] = np.clip(lum, 0, 255).astype(np.uint8)
    return out


def _lum_float_banded(rgb, band=BAND):
    """Rec.709 яркость как float32 0..1 (полный массив)."""
    h, w = rgb.shape[:2]
    out = np.empty((h, w), np.float32)
    for y0, y1 in _bands(h, band):
        f = rgb[y0:y1].astype(np.float32) * (1.0 / 255.0)
        out[y0:y1] = (0.2126 * f[:, :, 0] + 0.7152 * f[:, :, 1]
                      + 0.0722 * f[:, :, 2])
    return out


# ═══════════════════════════════════════════════════════════
#  HEIGHT
# ═══════════════════════════════════════════════════════════

def generate_height(albedo_pil, blur=2.0, contrast=1.0, invert=False,
                    dtype=np.uint8, band=BAND):
    """Карта высот из яркости. Возвращает 2D массив dtype (uint8/uint16)."""
    rgb = _as_rgb_u8(albedo_pil)
    lum = _lum_u8(rgb, band)
    work = _blur_u8(lum, blur, band) if blur and blur > 0 else lum

    if contrast == 1.0 and not invert:
        return to_dtype(work, dtype)

    mean = float(work.mean())
    out = np.empty(work.shape, dtype)
    if dtype == np.uint16:
        for y0, y1 in _bands(work.shape[0], band):
            v = mean + (work[y0:y1].astype(np.float32) - mean) * contrast
            np.clip(v, 0, 255, out=v)
            if invert:
                v = 255.0 - v
            out[y0:y1] = (v * 257.0 + 0.5).astype(np.uint16)
    else:
        for y0, y1 in _bands(work.shape[0], band):
            v = mean + (work[y0:y1].astype(np.float32) - mean) * contrast
            np.clip(v, 0, 255, out=v)
            if invert:
                v = 255.0 - v
            out[y0:y1] = (v + 0.5).astype(np.uint8)
    return out


# ═══════════════════════════════════════════════════════════
#  NORMAL
# ═══════════════════════════════════════════════════════════

def generate_normal(height_arr, strength=1.0, smooth=1.5, clamp=3.0,
                    high_pass_radius=40, threshold=0.05,
                    dtype=np.uint8, band=BAND):
    """Normal map из height. height_arr — 2D float/uint8/uint16."""
    H, W = np.asarray(height_arr).shape[:2]
    maxval = 65535.0 if dtype == np.uint16 else 255.0

    # Цепочка размытий — в uint8 (как в старом _blur_float), но без
    # материализации двух float32-копий всего кадра.
    h8 = _height_u8_exact(height_arr, band)
    work = _blur_u8(h8, smooth, band) if smooth and smooth > 0 else h8

    if high_pass_radius and high_pass_radius > 0:
        blurred = _blur_u8(work, high_pass_radius, band)
        gmin, gmax = np.inf, -np.inf
        for y0, y1 in _bands(H, band):
            d = (work[y0:y1].astype(np.int16)
                 - blurred[y0:y1].astype(np.int16))
            gmin = min(gmin, float(d.min()))
            gmax = max(gmax, float(d.max()))
        rng = (gmax - gmin) if (gmax - gmin) > 1e-8 else 1.0
    else:
        blurred, gmin, rng = None, 0.0, 1.0

    out = np.empty((H, W, 3), dtype)
    koef = strength * 8.0
    tv = threshold * 8.0

    for y0, y1 in _bands(H, band):
        t = max(0, y0 - 1)
        b = min(H, y1 + 1)
        if blurred is None:
            nb = work[t:b].astype(np.float32) * (1.0 / 255.0)
        else:
            nb = (work[t:b].astype(np.float32)
                  - blurred[t:b].astype(np.float32) - gmin) / rng
        if t == y0:
            nb = np.vstack([nb[:1], nb])
        if b == y1:
            nb = np.vstack([nb, nb[-1:]])
        bp = np.pad(nb, ((0, 0), (1, 1)), mode="edge")

        a = bp[0:-2, 0:-2]
        bb = bp[0:-2, 1:-1]
        c = bp[0:-2, 2:]
        d = bp[1:-1, 0:-2]
        f = bp[1:-1, 2:]
        g = bp[2:, 0:-2]
        hh = bp[2:, 1:-1]
        i = bp[2:, 2:]

        dx = (c + 2 * f + i) - (a + 2 * d + g)
        dy = (g + 2 * hh + i) - (a + 2 * bb + c)
        dx *= koef
        dy *= -koef

        if threshold > 0:
            dx = np.sign(dx) * np.maximum(0.0, np.abs(dx) - tv)
            dy = np.sign(dy) * np.maximum(0.0, np.abs(dy) - tv)
        np.clip(dx, -clamp, clamp, out=dx)
        np.clip(dy, -clamp, clamp, out=dy)

        ln = np.sqrt(dx * dx + dy * dy + 1.0)
        np.maximum(ln, 1e-8, out=ln)
        dx /= ln
        dy /= ln
        dz = 1.0 / ln

        half = maxval * 0.5
        out[y0:y1, :, 0] = (dx * half + half).astype(dtype)
        out[y0:y1, :, 1] = (dy * half + half).astype(dtype)
        out[y0:y1, :, 2] = (dz * half + half).astype(dtype)
    return out


# ═══════════════════════════════════════════════════════════
#  AO
# ═══════════════════════════════════════════════════════════

def generate_ao(height_arr, radius=8, intensity=1.5, ao_range=50.0,
                dtype=np.uint8, band=BAND):
    """Ambient occlusion из height."""
    hsrc = np.asarray(height_arr)
    H, W = hsrc.shape[:2]
    h8 = _height_u8_exact(hsrc, band)
    blurred = _blur_u8(h8, radius, band)
    maxval = 65535.0 if dtype == np.uint16 else 255.0
    out = np.empty((H, W), dtype)

    for y0, y1 in _bands(H, band):
        hb = _band_float_255(hsrc[y0:y1])
        diff = np.maximum(blurred[y0:y1].astype(np.float32) - hb, 0.0) * intensity
        ao = 255.0 - np.clip(diff * 255.0 / ao_range, 0, 255)
        ao = ao / 255.0 * maxval
        out[y0:y1] = np.clip(ao + 0.5, 0, maxval).astype(dtype)
    return out


def _band_float_255(band):
    """Полоса height → float32 в шкале 0..255 (как старый float-пайплайн)."""
    if band.dtype == np.uint8:
        return band.astype(np.float32)
    if band.dtype == np.uint16:
        return band.astype(np.float32) * (255.0 / 65535.0)
    return np.clip(band, 0.0, 1.0) * 255.0


# ═══════════════════════════════════════════════════════════
#  ROUGHNESS
# ═══════════════════════════════════════════════════════════

def generate_roughness(albedo_pil, base=0.7, variation=0.3, blur=1.0,
                       dtype=np.uint8, band=BAND):
    """Простая roughness из яркости."""
    lum = _lum_float_banded(_as_rgb_u8(albedo_pil), band)
    out = np.empty(lum.shape, np.float32)
    maxval = 65535.0 if dtype == np.uint16 else 255.0
    for y0, y1 in _bands(lum.shape[0], band):
        r = base + (1.0 - lum[y0:y1] - 0.5) * variation
        np.clip(r, 0.0, 1.0, out=r)
        out[y0:y1] = r
    if blur and blur > 0:
        u8 = np.clip(out * 255.0 + 0.5, 0, 255).astype(np.uint8)
        u8 = _blur_u8(u8, blur, band)
        out = u8.astype(np.float32) / 255.0
    return np.clip(out * maxval + 0.5, 0, maxval).astype(dtype)


def generate_roughness_advanced(albedo_pil, base=0.7, variation=0.3,
                                detail=1.0, blur=1.0,
                                dtype=np.uint8, band=BAND):
    """Multi-feature roughness: luminance + variance + edges + saturation."""
    rgb = _as_rgb_u8(albedo_pil)
    h, w = rgb.shape[:2]
    maxval = 65535.0 if dtype == np.uint16 else 255.0
    k = max(5, int(min(h, w) * 0.02) | 1)

    def _lum_band(band_rgb):
        f = band_rgb.astype(np.float32) * (1.0 / 255.0)
        return 0.2126 * f[:, :, 0] + 0.7152 * f[:, :, 1] + 0.0722 * f[:, :, 2]

    hal = k // 2

    # detail=0 → старое поведение
    if detail <= 0.01:
        out = np.empty((h, w), np.float32)
        for y0, y1 in _bands(h, band):
            out[y0:y1] = base + ((1.0 - _lum_band(rgb[y0:y1])) - 0.5) * variation
        np.clip(out, 0.0, 1.0, out=out)
        if blur and blur > 0:
            u8 = np.clip(out * 255.0 + 0.5, 0, 255).astype(np.uint8)
            out = (_blur_u8(u8, blur, band).astype(np.float32) / 255.0)
        return np.clip(out * maxval + 0.5, 0, maxval).astype(dtype)

    # ─── проход 1: глобальные максимумы сигналов ───
    vmax = emax = smax = 1e-8
    for y0, y1 in _bands(h, band):
        t = max(0, y0 - hal)
        b = min(h, y1 + hal)
        sl = _lum_band(rgb[t:b])
        mean = cv2.blur(sl, (k, k))
        sq = cv2.blur(sl * sl, (k, k))
        var = np.maximum(sq - mean * mean, 0)
        vmax = max(vmax, float(var.max()))

        gx = cv2.Sobel(sl, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(sl, cv2.CV_32F, 0, 1, ksize=3)
        ed = cv2.blur(np.sqrt(gx * gx + gy * gy), (k, k))
        emax = max(emax, float(ed.max()))

        hsv = cv2.cvtColor(rgb[t:b], cv2.COLOR_RGB2HSV)
        sat = hsv[:, :, 1].astype(np.float32)
        sm = cv2.blur(sat, (k, k))
        ssq = cv2.blur(sat * sat, (k, k))
        svar = np.maximum(ssq - sm * sm, 0)
        smax = max(smax, float(svar.max()))

    # ─── проход 2: combined (uint16 — вдвое дешевле float32) ───
    combined = np.empty((h, w), np.uint16)
    cmin, cmax = np.inf, -np.inf
    w_lum = 1.0 - detail * 0.60
    w_var = detail * 0.30
    w_edge = detail * 0.20
    w_sat = detail * 0.10

    for y0, y1 in _bands(h, band):
        t = max(0, y0 - hal)
        b = min(h, y1 + hal)
        sl = _lum_band(rgb[t:b])
        o = slice(y0 - t, y0 - t + (y1 - y0))

        mean = cv2.blur(sl, (k, k))
        sq = cv2.blur(sl * sl, (k, k))
        var = np.maximum(sq - mean * mean, 0)
        gx = cv2.Sobel(sl, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(sl, cv2.CV_32F, 0, 1, ksize=3)
        ed = cv2.blur(np.sqrt(gx * gx + gy * gy), (k, k))
        sat = cv2.cvtColor(rgb[t:b], cv2.COLOR_RGB2HSV)[:, :, 1].astype(np.float32)
        sm = cv2.blur(sat, (k, k))
        ssq = cv2.blur(sat * sat, (k, k))
        svar = np.maximum(ssq - sm * sm, 0)

        comb = (w_lum * (1.0 - sl) + w_var * (var / vmax)
                + w_edge * (ed / emax) + w_sat * (svar / smax))
        cmin = min(cmin, float(comb[o].min()))
        cmax = max(cmax, float(comb[o].max()))
        combined[y0:y1] = np.clip(comb[o] * 65535.0 + 0.5, 0,
                                  65535).astype(np.uint16)

    rng = (cmax - cmin) if (cmax - cmin) > 1e-8 else 1.0
    out = np.empty((h, w), np.uint8)
    for y0, y1 in _bands(h, band):
        c = (combined[y0:y1].astype(np.float32) / 65535.0 - cmin) / rng
        r = np.clip(base + (c - 0.5) * variation, 0.0, 1.0)
        out[y0:y1] = (r * 255.0 + 0.5).astype(np.uint8)
    del combined

    if blur and blur > 0:
        out = _blur_u8(out, blur, band)
    return np.clip(out.astype(np.float32) * (maxval / 255.0) + 0.5,
                   0, maxval).astype(dtype)


# ═══════════════════════════════════════════════════════════
#  METALLIC
# ═══════════════════════════════════════════════════════════

def generate_metallic(albedo_pil, mode="black", dtype=np.uint8):
    """Metalness: black / white / auto."""
    rgb = _as_rgb_u8(albedo_pil)
    h, w = rgb.shape[:2]
    maxval = 65535.0 if dtype == np.uint16 else 255.0

    if mode == "white":
        return np.full((h, w), maxval, dtype=dtype)
    if mode == "auto":
        out = np.empty((h, w), dtype)
        for y0, y1 in _bands(h, BAND):
            band = rgb[y0:y1]
            r = band[:, :, 0].astype(np.int16)
            g = band[:, :, 1].astype(np.int16)
            b = band[:, :, 2].astype(np.int16)
            avg = (r + g + b) / 3.0
            diff = np.abs(r - g) + np.abs(g - b) + np.abs(r - b)
            mask = ((avg > 140) & (diff < 30))
            out[y0:y1] = (mask.astype(dtype) * maxval)
        return out
    return np.zeros((h, w), dtype=dtype)


def extract_metallic_by_color(albedo_pil, target_rgb, tolerance=0.15,
                              softness=0.05, negative_rgb=None,
                              negative_tolerance=0.10, dtype=np.uint8):
    """Metallic-маска по цветовой близости в LAB (полосами)."""
    rgb = _as_rgb_u8(albedo_pil)
    h, w = rgb.shape[:2]

    def _to_lab(px):
        t = np.uint8([[[int(px[0]), int(px[1]), int(px[2])]]])
        return cv2.cvtColor(t, cv2.COLOR_RGB2LAB)[0, 0].astype(np.float32)

    target_lab = _to_lab(target_rgb)
    neg_lab = _to_lab(negative_rgb) if negative_rgb is not None else None
    tol = max(tolerance, 0.01)
    neg_tol = max(negative_tolerance, 0.01)

    out = np.empty((h, w), np.float32)
    for y0, y1 in _bands(h, BAND):
        lab = cv2.cvtColor(rgb[y0:y1], cv2.COLOR_RGB2LAB).astype(np.float32)
        diff = lab - target_lab
        dist = np.sqrt(np.sum(diff * diff, axis=2))
        mask = np.clip(1.0 - np.clip(dist / 200.0, 0.0, 1.0) / tol, 0.0, 1.0)
        if neg_lab is not None:
            nd = lab - neg_lab
            ndist = np.sqrt(np.sum(nd * nd, axis=2))
            neg = np.clip(1.0 - np.clip(ndist / 200.0, 0.0, 1.0) / neg_tol,
                          0.0, 1.0)
            mask *= (1.0 - neg)
        out[y0:y1] = mask

    if softness and softness > 0:
        sigma = max(1.0, softness * 30.0)
        out = _blur_float_gauss(out, sigma)

    maxval = 65535.0 if dtype == np.uint16 else 255.0
    return np.clip(out * maxval + 0.5, 0, maxval).astype(dtype)


def _blur_float_gauss(f32, sigma, band=BAND):
    """Гаусс float32 полосами (cv2, без квантования)."""
    out = np.empty_like(f32)
    halo = int(math.ceil(sigma * 3)) + 2
    h = f32.shape[0]
    for y0, y1 in _bands(h, band):
        t = max(0, y0 - halo)
        b = min(h, y1 + halo)
        bl = cv2.GaussianBlur(f32[t:b], (0, 0), sigmaX=sigma)
        out[y0:y1] = bl[y0 - t: y0 - t + (y1 - y0)]
    return out


# ═══════════════════════════════════════════════════════════
#  EDGE
# ═══════════════════════════════════════════════════════════

def generate_edge(height_arr, blur=1.0, strength=1.0,
                  dtype=np.uint8, band=BAND):
    """Карта граней (Sobel) из height."""
    hgt = _height_u8_exact(height_arr, band)
    h, w = hgt.shape
    work = _blur_u8(hgt, blur, band) if blur and blur > 0 else hgt

    mag = np.empty((h, w), np.float32)
    mx = 1e-8
    for y0, y1 in _bands(h, band):
        t = max(0, y0 - 1)
        b = min(h, y1 + 1)
        nb = work[t:b].astype(np.float32) * (1.0 / 255.0)
        if t == y0:
            nb = np.vstack([nb[:1], nb])
        if b == y1:
            nb = np.vstack([nb, nb[-1:]])
        bp = np.pad(nb, ((0, 0), (1, 1)), mode="edge")
        gx = (bp[0:-2, 2:] + 2 * bp[1:-1, 2:] + bp[2:, 2:]) - \
             (bp[0:-2, 0:-2] + 2 * bp[1:-1, 0:-2] + bp[2:, 0:-2])
        gy = (bp[2:, 0:-2] + 2 * bp[2:, 1:-1] + bp[2:, 2:]) - \
             (bp[0:-2, 0:-2] + 2 * bp[0:-2, 1:-1] + bp[0:-2, 2:])
        m = np.sqrt(gx * gx + gy * gy) * strength
        mag[y0:y1] = m
        mx = max(mx, float(m.max()))

    maxval = 65535.0 if dtype == np.uint16 else 255.0
    out = np.empty((h, w), dtype)
    for y0, y1 in _bands(h, band):
        v = np.clip(mag[y0:y1] / mx, 0, 1) * maxval
        out[y0:y1] = (v + 0.5).astype(dtype)
    return out


# ═══════════════════════════════════════════════════════════
#  ORM
# ═══════════════════════════════════════════════════════════

def pack_orm(ao_arr, rough_arr, metal_arr):
    """Собирает ORM. dtype — максимальный из входных (u16, если хоть один u16)."""
    dtype = np.uint16 if any(a.dtype == np.uint16
                             for a in (ao_arr, rough_arr, metal_arr)) \
        else np.uint8
    h, w = ao_arr.shape[:2]
    out = np.empty((h, w, 3), dtype)
    out[:, :, 0] = to_dtype(ao_arr, dtype)
    out[:, :, 1] = to_dtype(rough_arr, dtype)
    out[:, :, 2] = to_dtype(metal_arr, dtype)
    return out


def to_dtype(arr, dtype):
    """Меняет битность без потери смысла значений."""
    if arr.dtype == dtype:
        return arr
    if dtype == np.uint8:
        return to_u8(arr)
    return to_u16(arr)


# ═══════════════════════════════════════════════════════════
#  ПРЕВЬЮ И СОХРАНЕНИЕ
# ═══════════════════════════════════════════════════════════

def to_preview_pil(arr):
    """uint8 / uint16 / float 0-1 → PIL (L или RGB) для превью."""
    if isinstance(arr, Image.Image):
        return arr
    a = np.asarray(arr)
    if a.ndim == 2:
        return Image.fromarray(to_u8(a), mode="L")
    return Image.fromarray(to_u8(a[:, :, :3]), mode="RGB")


# ── потоковый PNG-писатель: без теневых копий на 400 МБ ──────
def _png_chunk(fh, tag: bytes, data: bytes):
    fh.write(struct.pack(">I", len(data)))
    fh.write(tag)
    fh.write(data)
    fh.write(struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def write_png_16bit(path, arr):
    """
    Пишет 16-битный PNG (L / RGB / RGBA) потоково, с компрессией по строкам.
    Работает с Unicode-путями и не требует копии всего изображения.
    """
    a = np.ascontiguousarray(arr, dtype=np.uint16)
    h, w = a.shape[:2]
    ch = 1 if a.ndim == 2 else a.shape[2]
    color_type = {1: 0, 3: 2, 4: 6}[ch]
    stride = w * ch

    comp = zlib.compressobj(6)
    buf = bytearray()
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n")
        ihdr = struct.pack(">IIBBBBB", w, h, 16, color_type, 0, 0, 0)
        _png_chunk(fh, b"IHDR", ihdr)

        for y in range(h):
            # PNG хранит 16-битные семплы big-endian
            row16 = a[y].astype(">u2").tobytes()
            buf += comp.compress(b"\x00" + row16)
            if len(buf) >= 1 << 20:
                _png_chunk(fh, b"IDAT", bytes(buf))
                buf.clear()
        buf += comp.flush()
        if buf:
            _png_chunk(fh, b"IDAT", bytes(buf))
        _png_chunk(fh, b"IEND", b"")


def write_png_8bit(path, arr):
    """8-битный PNG через PIL: быстрый и Unicode-safe."""
    a = np.ascontiguousarray(arr, dtype=np.uint8)
    if a.ndim == 2:
        Image.fromarray(a, mode="L").save(path)
    elif a.shape[2] == 3:
        Image.fromarray(a, mode="RGB").save(path)
    else:
        Image.fromarray(a, mode="RGBA").save(path)


def save_pbr_map(arr, path, bit_depth=8):
    """
    Сохраняет карту (uint8/uint16/float 0-1) в PNG нужной битности.
    Работает с Unicode-путями, без копирования «изображение + его копия».
    """
    a = np.asarray(arr)
    if a.dtype not in (np.uint8, np.uint16):
        a = to_u8(a) if bit_depth == 8 else to_u16(a)

    if bit_depth == 16:
        if a.dtype != np.uint16:
            a = to_u16(a)
        write_png_16bit(str(path), a)
    else:
        if a.dtype != np.uint8:
            a = to_u8(a)
        write_png_8bit(str(path), a)


# ═══════════════════════════════════════════════════════════
#  ГЛАВНАЯ ФУНКЦИЯ
# ═══════════════════════════════════════════════════════════

def generate_all_pbr(albedo_pil,
                     height_blur=2.0,
                     height_contrast=1.0,
                     normal_strength=1.5,
                     normal_smooth=1.5,
                     normal_clamp=3.0,
                     normal_high_pass=40,
                     normal_threshold=0.05,
                     ao_radius=8,
                     ao_intensity=1.5,
                     ao_range=50.0,
                     rough_base=0.7,
                     rough_variation=0.3,
                     rough_detail=1.0,
                     metallic_mode="black",
                     metallic_custom=None,
                     roughness_mode="procedural",
                     roughness_custom=None,
                     edge_blur=1.0,
                     edge_strength=1.0,
                     bit_depth_per_map=None):
    """
    Возвращает dict {height, normal, ao, roughness, metallic, orm, edge}.
    Каждая карта — uint8 или uint16, в зависимости от bit_depth_per_map.
    """
    bd = bit_depth_per_map or {}

    def dt(key, default=8):
        return np.uint16 if bd.get(key, default) == 16 else np.uint8

    height = generate_height(albedo_pil, blur=height_blur,
                             contrast=height_contrast,
                             dtype=dt("height", 16))
    normal = generate_normal(
        height,
        strength=normal_strength,
        smooth=normal_smooth,
        clamp=normal_clamp,
        high_pass_radius=normal_high_pass,
        threshold=normal_threshold,
        dtype=dt("normal", 16),
    )
    ao = generate_ao(height, radius=ao_radius, intensity=ao_intensity,
                     ao_range=ao_range, dtype=dt("ao"))

    if roughness_mode == "custom" and roughness_custom is not None:
        roughness = _fit_map(roughness_custom, albedo_pil, dt("roughness"))
    else:
        roughness = generate_roughness_advanced(
            albedo_pil, base=rough_base, variation=rough_variation,
            detail=rough_detail, dtype=dt("roughness"))

    if metallic_mode in ("custom", "auto") and metallic_custom is not None:
        metallic = _fit_map(metallic_custom, albedo_pil, dt("metallic"))
    else:
        metallic = generate_metallic(albedo_pil, mode=metallic_mode,
                                     dtype=dt("metallic"))

    edge = generate_edge(height, blur=edge_blur, strength=edge_strength,
                         dtype=dt("edge"))
    orm = pack_orm(ao, roughness, metallic)

    return {
        "height": height,
        "normal": normal,
        "ao": ao,
        "roughness": roughness,
        "metallic": metallic,
        "orm": orm,
        "edge": edge,
    }


def _fit_map(arr, albedo_pil, dtype):
    """Ресайз пользовательской карты под albedo + приведение битности."""
    h, w = albedo_pil.size[1], albedo_pil.size[0]
    a = np.asarray(arr)
    if a.shape[:2] != (h, w):
        a = cv2.resize(a, (w, h), interpolation=cv2.INTER_LINEAR)
    return to_dtype(a, dtype)


# ═══════════════════════════════════════════════════════════
#  ПОСТ-ОБРАБОТКА
# ═══════════════════════════════════════════════════════════

def remove_soap_adaptive(pil, strength=1.0, window=15, threshold=25.0,
                         original=None):
    """Убирает «мыло»: адаптивный unsharp + bilateral + soft-clip (полосами)."""
    if strength <= 0:
        return pil

    rgb = _as_rgb_u8(pil)
    h, w = rgb.shape[:2]
    k = window if window % 2 == 1 else window + 1

    # ─── проход 1: карта «мыльности» по выборке (медиана std) ───
    std_sample = []
    for y0, y1 in _bands(h, BAND):
        lab = cv2.cvtColor(rgb[y0:y1], cv2.COLOR_RGB2LAB)
        L = lab[:, :, 0].astype(np.float32)
        mean = cv2.blur(L, (k, k))
        sq = cv2.blur(L * L, (k, k))
        std = np.sqrt(np.maximum(sq - mean * mean, 0))
        std_sample.append(std[::8, ::8].ravel())
    med = float(np.median(np.concatenate(std_sample))) + 1e-6
    del std_sample

    sig = window / 3.0
    # halo должен покрывать самый широкий фильтр: blur(k), sigma=6 и sigma=sig
    halo = max(k // 2 + 1, int(math.ceil(6.0 * 3)) + 2,
               int(math.ceil(sig * 3)) + 2)

    # ─── проход 2: обработка полосами ───
    out = np.empty_like(rgb)
    clip_val = 14.0
    boost = strength * 3.0

    for y0, y1 in _bands(h, BAND):
        t = max(0, y0 - halo)
        b = min(h, y1 + halo)
        lab_full = cv2.cvtColor(rgb[t:b], cv2.COLOR_RGB2LAB)
        Lf = lab_full[:, :, 0].astype(np.float32)

        mean = cv2.blur(Lf, (k, k))
        sq = cv2.blur(Lf * Lf, (k, k))
        std = np.sqrt(np.maximum(sq - mean * mean, 0))
        ratio = std / med
        deficit = np.clip((1.2 - ratio) / 0.6, 0, 1)
        deficit = cv2.GaussianBlur(deficit, (0, 0), sigmaX=sig)
        deficit = np.where(deficit < 0.20, 0.0, deficit)

        hp2 = Lf - cv2.GaussianBlur(Lf, (0, 0), sigmaX=2.5)
        hp3 = Lf - cv2.GaussianBlur(Lf, (0, 0), sigmaX=6.0)
        L_sharp = Lf + (hp2 * 0.7 + hp3 * 0.4) * boost * deficit

        L_u8 = np.clip(L_sharp, 0, 255).astype(np.uint8)
        L_clean = cv2.bilateralFilter(L_u8, d=5, sigmaColor=18,
                                      sigmaSpace=7).astype(np.float32)
        local_mean = cv2.GaussianBlur(L_clean, (0, 0), sigmaX=3.0)
        excess = L_clean - local_mean
        L_clipped = local_mean + clip_val * np.tanh(excess / clip_val)

        L_final = Lf * (1.0 - deficit) + L_clipped * deficit
        np.clip(L_final, 0, 255, out=L_final)

        lab_full[:, :, 0] = np.clip(L_final, 0, 255).astype(np.uint8)
        band_rgb = cv2.cvtColor(lab_full, cv2.COLOR_LAB2RGB)
        o = slice(y0 - t, y0 - t + (y1 - y0))
        out[y0:y1] = band_rgb[o]

    return Image.fromarray(out, mode="RGB")


def boost_saturation(pil, strength=1.15):
    """Поднимает насыщенность в HSV (полосами, без float32-копий)."""
    if abs(strength - 1.0) < 1e-3:
        return pil
    rgb = _as_rgb_u8(pil)
    h, w = rgb.shape[:2]
    out = np.empty_like(rgb)
    for y0, y1 in _bands(h, BAND):
        hsv = cv2.cvtColor(rgb[y0:y1], cv2.COLOR_RGB2HSV)
        s = hsv[:, :, 1].astype(np.float32) * strength
        hsv[:, :, 1] = np.clip(s, 0, 255).astype(np.uint8)
        out[y0:y1] = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)
    return Image.fromarray(out, mode="RGB")


def make_seamless(pil, hipass=True, hipass_blur=0.15, strength=1.0):
    """
    Порт GIMP tile-seamless: сепарабельные веса + зеркало через np.ix_.
    Раньше строил np.mgrid полного разрешения и 2 индекса int64 — 2.3 ГБ и 193 с
    на 4K. Теперь это доли секунды и сотни мегабайт на 8K.
    """
    rgb = _as_rgb_u8(pil)
    h, w = rgb.shape[:2]

    # ─── hi-pass pre-filter (полосами, без float32-копии кадра) ───
    if hipass:
        blur_r = max(3.0, min(w, h) * hipass_blur)
        blurred = _blur_rgb_u8(rgb, blur_r)
        mean_color = (rgb.reshape(-1, 3).mean(axis=0, dtype=np.float64)
                      .astype(np.float32) / 255.0)
        fu8 = np.empty_like(rgb)
        for y0, y1 in _bands(h, BAND):
            bf = rgb[y0:y1].astype(np.float32) * (1.0 / 255.0)
            hp = bf - blurred[y0:y1].astype(np.float32) * (1.0 / 255.0) + 0.5
            res = np.where(hp < 0.5, 2.0 * hp * mean_color,
                           1.0 - 2.0 * (1.0 - hp) * (1.0 - mean_color))
            np.clip(res, 0.0, 1.0, out=res)
            fu8[y0:y1] = (res * 255.0 + 0.5).astype(np.uint8)
        del blurred
    else:
        fu8 = np.ascontiguousarray(rgb)

    # ─── 1D-оси (без mgrid полного разрешения) ───
    xx = np.arange(w, dtype=np.float32)
    yy = np.arange(h, dtype=np.float32)
    a = (np.abs(xx - w) - 1.0) / max(w - 1, 1)
    b = (np.abs(yy - h) - 1.0) / max(h - 1, 1)

    # зеркало: x -> w - x (clip), y -> h - y (clip)
    x_mirror = np.clip((w - xx).astype(np.int64), 0, w - 1)
    y_mirror = np.clip((h - yy).astype(np.int64), 0, h - 1)

    # u = a/(1-a), v = b/(1-b)  →  weight = 1 / (1 + u*v), сепарабельно
    eps = 1e-8
    u = a / np.maximum(1.0 - a, eps)
    v = b / np.maximum(1.0 - b, eps)

    out = np.empty((h, w, 3), np.uint8)
    for y0, y1 in _bands(h, BAND):
        vb = v[y0:y1][:, None]
        weight = 1.0 / (1.0 + vb * u[None, :])
        np.clip(weight, 0.0, 1.0, out=weight)

        # особые случаи GIMP на диагоналях
        a_row = a[None, :]
        b_row = b[y0:y1][:, None]
        special1 = (a_row < 1e-8) & (b_row > 0.99999999)
        special2 = (a_row > 0.99999999) & (b_row < 1e-8)
        weight[special1] = 1.0
        weight[special2] = 0.0

        if strength != 1.0:
            np.power(weight, strength, out=weight)
            np.clip(weight, 0.0, 1.0, out=weight)

        src = fu8[y0:y1].astype(np.float32) * (1.0 / 255.0)
        mirrored = fu8[np.ix_(y_mirror[y0:y1], x_mirror)] \
            .astype(np.float32) * (1.0 / 255.0)
        res = weight[..., None] * src + (1.0 - weight[..., None]) * mirrored
        np.clip(res, 0.0, 1.0, out=res)
        out[y0:y1] = (res * 255.0 + 0.5).astype(np.uint8)
    return Image.fromarray(out, mode="RGB")


def _blur_rgb_u8(rgb, radius):
    """
    Очень большое гауссово размытие RGB: считаем на уменьшенной копии.

    cv2.GaussianBlur с sigma=600 строит ядро ~3600 px и работает минутами —
    поэтому blur для hi-pass (низкочастотная составляющая) считается
    на уменьшенной копии и растягивается обратно.
    """
    h, w = rgb.shape[:2]
    step = max(2, int(radius / 8))
    sw = max(8, w // step)
    sh = max(8, h // step)
    small = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), sigmaX=max(0.8, radius / step))
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR)


# ═══════════════════════════════════════════════════════════
#  СОВМЕСТИМОСТЬ (старые имена)
# ═══════════════════════════════════════════════════════════

def _to_luminance(pil):
    """PIL → float32 2D 0..1 (совместимость)."""
    return _lum_float_banded(_as_rgb_u8(pil))


def _pil_to_float(pil):
    """PIL → float32 0..1 (совместимость)."""
    return _as_rgb_u8(pil).astype(np.float32) / 255.0
