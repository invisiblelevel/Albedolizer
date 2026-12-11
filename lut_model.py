"""
lut_model.py — обёртка над LUTwithBGrid ONNX для Albedolizer.

Сессия создаётся один раз на процесс, с отключённой ареной памяти.
Большие изображения ужимаются до MAX_PIXELS: модель предсказывает
глобальную цветовую коррекцию, поэтому L-канал всё равно возвращается
апскейлом, а вот тензор на 32 Мпикс съедал больше гигабайта.
"""
import os
import numpy as np
import onnxruntime as ort
from PIL import Image

# Сколько пикселей максимум подаём в модель.
MAX_PIXELS = 8_000_000


def _session_options():
    so = ort.SessionOptions()
    so.enable_cpu_mem_arena = False   # не держим арену на сотни МБ
    so.enable_mem_pattern = False
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return so


class LUTwithBGridModel:
    """LUTwithBGrid ONNX inference для PBR-текстур."""

    _instance = None
    _session = None

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def load(self, onnx_path):
        """Загружает ONNX-модель (один раз)."""
        if self._session is not None:
            return True
        if not os.path.exists(onnx_path):
            return False
        try:
            self._session = ort.InferenceSession(
                onnx_path,
                sess_options=_session_options(),
                providers=['CPUExecutionProvider'],
            )
            return True
        except Exception as e:
            print(f"Warning: LUT ONNX load error: {e}")
            self._session = None
            return False

    def is_loaded(self):
        return self._session is not None

    def release(self):
        """Освобождает сессию (память возвращается ОС)."""
        self._session = None

    def correct(self, pil, max_pixels=MAX_PIXELS):
        """
        AI-коррекция через LUTwithBGrid.
        Яркость (L) берётся из модели, цвет (A/B) — из оригинала.
        """
        if self._session is None:
            return None
        try:
            import cv2
            orig_w, orig_h = pil.size
            pil_rgb = pil.convert("RGB")
            total_px = orig_w * orig_h

            if total_px <= max_pixels:
                small = pil_rgb
                new_w, new_h = orig_w, orig_h
            else:
                scale = (max_pixels / total_px) ** 0.5
                new_w = max(64, int(orig_w * scale))
                new_h = max(64, int(orig_h * scale))
                small = pil_rgb.resize((new_w, new_h), Image.LANCZOS)

            arr = np.asarray(small, dtype=np.float32) / 255.0
            arr = np.transpose(arr, (2, 0, 1))[None, ...]
            result = self._session.run(None, {"input": arr})[0]
            del arr

            result = np.transpose(result[0], (1, 2, 0))
            # ВАЖНО: модель отдаёт float 0..1, а не 0..255.
            # Без умножения на 255 весь кадр превращался в чёрный.
            result_u8 = (np.clip(result, 0.0, 1.0) * 255.0 + 0.5).astype(np.uint8)
            del result

            # L-канал модели
            out_lab = cv2.cvtColor(result_u8, cv2.COLOR_RGB2LAB)
            if (new_w, new_h) != (orig_w, orig_h):
                L = cv2.resize(np.ascontiguousarray(out_lab[:, :, 0]),
                               (orig_w, orig_h),
                               interpolation=cv2.INTER_CUBIC)
            else:
                L = np.ascontiguousarray(out_lab[:, :, 0])
            del out_lab, result_u8

            # A/B — из оригинала
            orig_lab = cv2.cvtColor(np.asarray(pil_rgb), cv2.COLOR_RGB2LAB)
            orig_lab[:, :, 0] = L
            final = cv2.cvtColor(orig_lab, cv2.COLOR_LAB2RGB)
            return Image.fromarray(final, mode="RGB")

        except Exception as e:
            print(f"Warning: LUT correct error: {e}")
            return None
