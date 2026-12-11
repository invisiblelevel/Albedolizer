# -*- mode: python ; coding: utf-8 -*-
"""
albedolizer_cli.spec — PyInstaller spec для CLI-версии Albedolizer.
Собирает headless-бинарник без Flet/moderngl/glfw/imgui/transformers/torch.
"""

import os
from PyInstaller.utils.hooks import collect_dynamic_libs

block_cipher = None

# ═══════════════════════════════════════════════════════════
#  ИСКЛЮЧАЕМ ВСЁ, ЧТО CLI НЕ ИСПОЛЬЗУЕТ
# ═══════════════════════════════════════════════════════════
EXCLUDES = [
    # GUI / Flet
    "flet",
    "flet_core",
    "flet_desktop",
    "flet_runtime",
    "moderngl",
    "glfw",
    "imgui",
    "imgui_bundle",
    "viewer",
    "main",

    # GUI-фреймворки
    "tkinter",
    "matplotlib",
    "PyQt5",
    "PyQt6",
    "PySide2",
    "PySide6",
    "wx",

    # Jupyter / IPython
    "IPython",
    "jupyter",
    "notebook",
    "nbformat",
    "nbconvert",
    "ipykernel",
    "ipywidgets",

    # Тяжёлое ML — CLI не использует CLIP
    "transformers",
    "tokenizers",
    "sentencepiece",
    "torch",
    "torchvision",
    "torchaudio",
    "tensorflow",
    "tensorboard",
    "keras",
    "clip_model",

    # Научные пакеты — не нужны
    "scipy",
    "pandas",
    "sklearn",
    "scikit-learn",
    "sympy",
    "numba",

    # HuggingFace-инфраструктура — тянется только через transformers
    "huggingface_hub",
    "safetensors",
    "accelerate",
    "datasets",

    # Разное
    "test",
    "unittest",
    "pydoc",
    "doctest",
    "pdb",
    "pytest",
]

# ═══════════════════════════════════════════════════════════
#  СКРЫТЫЕ ИМПОРТЫ — ЧТО РЕАЛЬНО НУЖНО CLI
# ═══════════════════════════════════════════════════════════
HIDDEN_IMPORTS = [
    "onnxruntime",
    "onnxruntime.capi",
    "onnxruntime.capi._pybind_state",
    "onnxruntime.capi.onnxruntime_pybind11_state",
    "cv2",
    "PIL",
    "PIL.Image",
    "PIL.ImageFilter",
    "numpy",
]

# ═══════════════════════════════════════════════════════════
#  BINARIES — DLL'ки onnxruntime и cv2
# ═══════════════════════════════════════════════════════════
binaries = []
try:
    binaries += collect_dynamic_libs("onnxruntime")
except Exception:
    pass
try:
    binaries += collect_dynamic_libs("cv2")
except Exception:
    pass

# ═══════════════════════════════════════════════════════════
#  DATAS — модели кладём рядом с exe вручную после сборки
#  (см. команды copy в инструкции)
# ═══════════════════════════════════════════════════════════
datas = []


a = Analysis(
    ["albedolizer_cli.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=HIDDEN_IMPORTS,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="albedolizer_cli",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                 # UPX ЛОМАЕТ onnxruntime — не включать
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,              # CLI нужна консоль для stdout/stderr
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)