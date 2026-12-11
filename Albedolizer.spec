# -*- mode: python ; coding: utf-8 -*-
"""
Albedolizer.spec — PyInstaller onefile-сборка GUI-приложения.

Собирает dist/Albedolizer.exe. Модели, viewer.exe, шрифт и прочие ассеты
рядом с exe раскладывает build_release.ps1 (они не вшиваются в exe).
"""

import os
import re

# Версия берётся из config.py, чтобы не расходилась со сборкой
_cfg_path = os.path.join(SPECPATH, "config.py")
_cfg_src = open(_cfg_path, encoding="utf-8").read()
APP_VERSION = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', _cfg_src).group(1)
_ver = APP_VERSION.split(".")
VERSION_TUPLE = (int(_ver[0]), int(_ver[1]), int(_ver[2]), 0)

_version_file = os.path.join(SPECPATH, "version_info.txt")
_version_arg = _version_file if os.path.exists(_version_file) else None

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('NotoSansSC-VariableFont_wght.ttf', '.'),
    ],
    hiddenimports=[
        'onnxruntime',
        'lut_model',
        'clip_model',
        'clip_tokenizer',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # ML-фреймворки (не нужны, у нас onnxruntime)
        'torch', 'torchvision', 'torchaudio',
        'tensorflow', 'keras',
        'sklearn', 'scipy', 'pandas', 'matplotlib',
        # Токенайзер CLIP теперь свой — transformers не нужен
        'transformers', 'tokenizers', 'sentencepiece',
        'huggingface_hub', 'safetensors',
        # Jupyter / IPython
        'IPython', 'jupyter', 'notebook',
        # GUI-тулкиты
        'tkinter', 'PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'wx',
        # Тесты и доки
        'test', 'unittest', 'pydoc', 'doctest',
    ],
    noarchive=False,
    optimize=0,
)

# === Режем CUDA/TensorRT/ffmpeg ===
_exclude_bins = [
    "onnxruntime_providers_cuda",
    "onnxruntime_providers_tensorrt",
    "onnxruntime_providers_shared",
    "nvinfer",
    "nvonnxparser",
    "cublas",
    "cudnn",
    "cudart",
    "opencv_videoio_ffmpeg",
]
a.binaries = [x for x in a.binaries if not any(p in x[0].lower() for p in _exclude_bins)]
a.datas = [x for x in a.datas if not any(p in x[0].lower() for p in _exclude_bins)]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='Albedolizer',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['icon.ico'],
    version=_version_arg,
)
