# -*- mode: python ; coding: utf-8 -*-
"""
viewer.spec — PyInstaller-сборка 3D-вьюера (moderngl + glfw + imgui).

DLL'ки glfw собираются автоматически (раньше здесь были жёстко прописаны
абсолютные пути к site-packages конкретной машины — на другой машине
сборка падала).
"""

from PyInstaller.utils.hooks import collect_dynamic_libs

_extra_binaries = []
for _pkg in ("glfw",):
    try:
        _extra_binaries += collect_dynamic_libs(_pkg)
    except Exception:
        pass

a = Analysis(
    ['viewer.py'],
    pathex=[],
    binaries=_extra_binaries,
    datas=[],
    hiddenimports=[
        'imgui_bundle',
        'imgui_bundle.imgui',
        'imgui_bundle.hello_imgui',
        'moderngl',
        'glfw',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'torch', 'torchvision', 'torchaudio',
        'tensorflow', 'keras',
        'sklearn', 'scipy', 'pandas', 'matplotlib',
        'IPython', 'jupyter', 'notebook',
        'tkinter', 'PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'wx',
        'test', 'unittest', 'pydoc', 'doctest',
        'onnxruntime',
        'PIL.ImageQt',
        'flet',
    ],
    noarchive=False,
    optimize=0,
)

# Страховка: без moderngl/imgui билд молча собирается и падает у пользователя.
_collected = {str(entry[0]) for entry in a.pure}
for _mod in ("moderngl", "glfw", "imgui_bundle"):
    if _mod not in _collected:
        raise SystemExit(
            f"viewer.spec: модуль '{_mod}' не найден в venv сборки. "
            f"Установи moderngl, glfw и imgui-bundle и пересобери.")
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='viewer',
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
)
