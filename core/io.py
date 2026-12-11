"""
core/io.py — сохранение/загрузка изображений, конвертация, форматирование.
Не знает про Flet. Работает с PIL, numpy, cv2.
"""
import io
import base64
import os
import numpy as np
import cv2
from PIL import Image
from pbr_generator import to_preview_pil, save_pbr_map, to_u8


# ═══════════════════════════════════════════════════════════
# СОХРАНЕНИЕ PNG (Unicode-safe, без лишних копий)
# ═══════════════════════════════════════════════════════════
def save_16bit_or_8bit(pil_img, path, bit_depth: int = 16):
    """
    Сохраняет PIL/ndarray в PNG с выбранной битностью. bit_depth: 8 или 16.
    Unicode-пути и 16-битный RGB поддерживаются потоковым писателем
    (раньше здесь были копии на 400+ МБ и падение на китайских именах).
    """
    arr = np.asarray(pil_img)
    if arr.ndim == 3 and arr.shape[2] == 4:
        arr = arr[:, :, :3]
    save_pbr_map(arr, path, bit_depth)


# ═══════════════════════════════════════════════════════════
# ПРЕВЬЮ → BASE64
# ═══════════════════════════════════════════════════════════
def pil_to_b64(data, max_size: int = 900) -> str:
    """PIL или numpy (u8/u16/float) → base64 PNG (для ft.Image src)."""
    p = data if isinstance(data, Image.Image) else to_preview_pil(data)
    p = p.copy()
    if p.mode not in ("RGB", "L"):
        p = p.convert("RGB")
    if p.width > max_size or p.height > max_size:
        p.thumbnail((max_size, max_size), Image.LANCZOS)
    buf = io.BytesIO()
    p.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


# ═══════════════════════════════════════════════════════════
# РАЗМЕР
# ═══════════════════════════════════════════════════════════
def fmt_size(b: int) -> str:
    """Байты → человекочитаемо: 1.2 KB / 3.4 MB / 1.5 GB."""
    if b < 1024:
        return f"{b} B"
    if b < 1024 * 1024:
        return f"{b / 1024:.1f} KB"
    if b < 1024 * 1024 * 1024:
        return f"{b / 1024 / 1024:.2f} MB"
    return f"{b / 1024 / 1024 / 1024:.2f} GB"


# ═══════════════════════════════════════════════════════════
# ЯРКОСТЬ
# ═══════════════════════════════════════════════════════════
def get_luminance(pil) -> np.ndarray:
    """PIL → массив яркости (Rec. 709), float32 0..255."""
    arr = np.asarray(pil.convert("RGB"), dtype=np.float32) if isinstance(
        pil, Image.Image) else to_u8(pil).astype(np.float32)
    return 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]


# ═══════════════════════════════════════════════════════════
# БЕЗОПАСНОЕ ОТКРЫТИЕ
# ═══════════════════════════════════════════════════════════
def safe_open_rgb(path: str) -> Image.Image:
    """Открывает картинку и конвертит в RGB. Бросает OSError с понятным текстом."""
    try:
        img = Image.open(path)
        img.load()
        return img.convert("RGB")
    except OSError as ex:
        raise OSError(
            f"Не удалось открыть файл: {path}\n"
            f"Причина: {ex}\n"
            f"Проверь: длину пути (>260 символов?), права доступа, "
            f"свободное место на диске, целостность файла."
        ) from ex


def safe_open_gray(path: str) -> Image.Image:
    """Открывает картинку в grayscale."""
    try:
        img = Image.open(path)
        img.load()
        return img.convert("L")
    except OSError as ex:
        raise OSError(
            f"Не удалось открыть файл: {path}\n"
            f"Причина: {ex}\n"
            f"Проверь: длину пути (>260 символов?), права доступа, "
            f"свободное место на диске, целостность файла."
        ) from ex
