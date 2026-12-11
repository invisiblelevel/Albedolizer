"""
engine_export.py — упаковка PBR-карт под конкретные движки.

Вход: numpy uint8 / uint16 (2D grayscale или 3D RGB). Float 0..1 тоже
понимается — приводится к 8 битам на входе.
Выход: numpy того же типа + сохранение в PNG 8/16-bit (Unicode-safe).
"""

import os
import numpy as np
import cv2
from PIL import Image

from pbr_generator import to_u8, to_u16, to_dtype, save_pbr_map


# ═══════════════════════════════════════════════════════════
#  УПАКОВЩИКИ
# ═══════════════════════════════════════════════════════════

def _common_dtype(*arrays):
    for a in arrays:
        if a is not None and np.asarray(a).dtype == np.uint16:
            return np.uint16
    return np.uint8


def _maxv(dtype):
    return 65535 if dtype == np.uint16 else 255


def pack_hdrp_mask_map(ao, roughness, metallic, detail=None):
    """
    Unity HDRP Mask Map:
      R = Metallic
      G = Ambient Occlusion
      B = Detail Mask
      A = Smoothness (= 1 - Roughness)
    """
    dtype = _common_dtype(ao, roughness, metallic, detail)
    h, w = ao.shape[:2]
    mv = _maxv(dtype)
    out = np.zeros((h, w, 4), dtype=dtype)
    out[..., 0] = to_dtype(metallic, dtype)
    out[..., 1] = to_dtype(ao, dtype)
    out[..., 2] = mv if detail is None else to_dtype(detail, dtype)
    out[..., 3] = mv - to_dtype(roughness, dtype)
    return out


def pack_urp_metallic_smoothness(metallic, roughness, ao=None):
    """
    Unity URP MetallicGlossMap:
      R = Metallic, G = AO, B = 0, A = Smoothness (= 1 - Roughness)
    """
    dtype = _common_dtype(metallic, roughness, ao)
    h, w = metallic.shape[:2]
    mv = _maxv(dtype)
    out = np.zeros((h, w, 4), dtype=dtype)
    out[..., 0] = to_dtype(metallic, dtype)
    if ao is not None:
        out[..., 1] = to_dtype(ao, dtype)
    out[..., 3] = mv - to_dtype(roughness, dtype)
    return out


def pack_unreal_orm(ao, roughness, metallic):
    """
    Unreal / Godot ORM:
      R = AO, G = Roughness, B = Metallic, A = 1.0
    """
    dtype = _common_dtype(ao, roughness, metallic)
    h, w = ao.shape[:2]
    mv = _maxv(dtype)
    out = np.full((h, w, 4), mv, dtype=dtype)
    out[..., 0] = to_dtype(ao, dtype)
    out[..., 1] = to_dtype(roughness, dtype)
    out[..., 2] = to_dtype(metallic, dtype)
    return out


# ═══════════════════════════════════════════════════════════
#  NORMAL MAP FLIP
# ═══════════════════════════════════════════════════════════

def flip_normal_dx(normal_rgb):
    """DirectX Normal Map: инверсия зелёного канала (Y-)."""
    a = np.asarray(normal_rgb)
    out = a.copy()
    mv = _maxv(a.dtype)
    out[..., 1] = mv - out[..., 1]
    return out


# ═══════════════════════════════════════════════════════════
#  ЗАГРУЗКА / ПОДГОТОВКА
# ═══════════════════════════════════════════════════════════

def load_pbr_folder(folder):
    """
    Загружает PBR-карты из папки. Ищет файлы вида *_<map>.png.
    Возвращает dict {map_name: np.ndarray uint8}.
    Ключи: albedo, height, normal, ao, roughness, metallic, edge, orm.
    """
    result = {}
    if not folder or not os.path.isdir(folder):
        return result

    exts = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")
    known = ("albedo", "height", "normal", "ao", "roughness",
             "metallic", "edge", "orm")

    try:
        files = os.listdir(folder)
    except OSError as e:
        print(f"⚠ load_pbr_folder: {folder}: {e}")
        return result

    for key in known:
        for fn in files:
            lower = fn.lower()
            if not lower.endswith(exts):
                continue
            stem = os.path.splitext(fn)[0].lower()
            if stem.endswith("_" + key) or stem == key:
                path = os.path.join(folder, fn)
                try:
                    img = Image.open(path).convert("RGB")
                    arr = np.array(img)
                    if key in ("height", "ao", "roughness", "metallic", "edge"):
                        # grayscale-карты: если все каналы одинаковые — берём R
                        if (np.abs(arr[..., 0].astype(np.int16)
                                   - arr[..., 1].astype(np.int16)).max() <= 3 and
                                np.abs(arr[..., 1].astype(np.int16)
                                       - arr[..., 2].astype(np.int16)).max() <= 3):
                            arr = arr[..., 0]
                    result[key] = arr
                except Exception as e:
                    print(f"⚠ load_pbr_folder: {path}: {e}")
                break
    return result


def _to_2d(arr):
    """3D (H,W,3) → 2D (R-канал)."""
    if arr is None:
        return None
    a = np.asarray(arr)
    if a.ndim == 2:
        return a
    return a[..., 0]


def _ensure_2d(arr, shape):
    """Приводит arr к 2D (H,W) нужного размера, сохраняя тип."""
    if arr is None:
        return None
    a = _to_2d(arr)
    if a.dtype not in (np.uint8, np.uint16):
        a = to_u8(a)
    if a.shape[:2] != shape:
        a = cv2.resize(a, (shape[1], shape[0]), interpolation=cv2.INTER_LINEAR)
    return a


# ═══════════════════════════════════════════════════════════
#  ГЛАВНАЯ ФУНКЦИЯ
# ═══════════════════════════════════════════════════════════

def pack_for_engine(pbr_maps, engine, normal_format="opengl",
                    detail_mask=None):
    """
    Упаковывает PBR-карты под выбранный движок.

    pbr_maps: dict {albedo, height, normal, ao, roughness, metallic, edge, orm}
              значения — np.ndarray uint8 / uint16 / float 0-1.
    engine: "unity_hdrp" | "unity_urp" | "unreal" | "godot"
    normal_format: "opengl" | "directx"
    detail_mask: np.ndarray — для HDRP.
    Возвращает dict {"normal": ..., "packed": ...}.
    """
    normal = pbr_maps.get("normal")
    if normal is None:
        return {}

    normal = np.asarray(normal)
    if normal.dtype not in (np.uint8, np.uint16):
        normal = to_u8(normal)

    base_shape = normal.shape[:2]
    dtype = normal.dtype

    ao = _ensure_2d(pbr_maps.get("ao"), base_shape)
    rough = _ensure_2d(pbr_maps.get("roughness"), base_shape)
    metal = _ensure_2d(pbr_maps.get("metallic"), base_shape)
    edge = _ensure_2d(pbr_maps.get("edge"), base_shape)

    mv = _maxv(dtype)
    if ao is None:
        ao = np.full(base_shape, mv, dtype)
    if rough is None:
        rough = np.full(base_shape, mv // 2, dtype)
    if metal is None:
        metal = np.zeros(base_shape, dtype)

    normal_out = normal.copy()
    if normal_format == "directx":
        normal_out = flip_normal_dx(normal_out)

    out = {"normal": normal_out}

    if engine == "unity_hdrp":
        if detail_mask is None:
            detail = edge
        else:
            detail = _ensure_2d(detail_mask, base_shape)
        out["packed"] = pack_hdrp_mask_map(ao, rough, metal, detail)

    elif engine == "unity_urp":
        out["packed"] = pack_urp_metallic_smoothness(metal, rough, ao)

    elif engine in ("unreal", "godot"):
        out["packed"] = pack_unreal_orm(ao, rough, metal)

    else:
        raise ValueError(f"Unknown engine: {engine}")

    return out


# ═══════════════════════════════════════════════════════════
#  СОХРАНЕНИЕ
# ═══════════════════════════════════════════════════════════

def save_engine_map(arr, path, bit_depth=8):
    """
    Сохраняет карту (2D L / 3D RGB / 4D RGBA) в PNG.
    bit_depth: 8 или 16. Unicode-safe, без копий «изображение×2».
    """
    a = np.asarray(arr)
    if a.dtype not in (np.uint8, np.uint16):
        a = to_u8(a) if bit_depth == 8 else to_u16(a)
    save_pbr_map(a, path, bit_depth)


def engine_folder_suffix(engine, normal_format):
    """Возвращает суффикс папки вывода: _unity_hdrp_gl, _unreal_dx и т.п."""
    n = "dx" if normal_format == "directx" else "gl"
    return f"_{engine}_{n}"
