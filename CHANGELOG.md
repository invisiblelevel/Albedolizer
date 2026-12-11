# Changelog

## [1.7.9-beta] — 2026-12-11

Большой технический релиз: память, скорость, локали, титлбар и уборка репозитория.
Версия 1.7.8 была промежуточной сборкой без отдельного списка изменений.

### Память — главное

Обработка PBR больше не держит в памяти по несколько float32-копий кадра.
Всё считается полосами (bands) в 8/16-битных буферах. Замеры пикового
рабочего набора процесса (один поток, как в приложении):

| Сценарий | Было | Стало |
|---|---|---|
| PBR 4K (все карты) | 2 120 МБ | ~570 МБ |
| PBR 8K (все карты) | 8 361 МБ | ~1 900 МБ |
| Soap removal 8K | 6 127 МБ | ~1 230 МБ |
| Seamless 4K | 2 311 МБ / 193 с | ~0.15 с на плитке, 1.8 с на 4K |
| Seamless 8K | (минуты, ОГБ) | 8.6 с / ~1 390 МБ |
| Превью тайлинга 8K | +2 400 МБ | не строит полный кадр |
| 16-bit RGB PNG | +1 200 МБ | потоковая запись без копий |

- **`pbr_generator.py` переписан** — полосовая обработка (`BAND = 512` с halo),
  карты возвращаются как `uint8`/`uint16` вместо `float32`, `np.mgrid`
  полного разрешения больше не используется.
- **`remove_soap_adaptive`** — полосы + медиана по выборке вместо полной
  карты std на 268 МБ.
- **`make_seamless`** — корень тормозов: `cv2.GaussianBlur` с sigma≈600
  строил ядро ~3600 px. Теперь hi-pass считается на уменьшенной копии,
  веса — сепарабельные (u⊗v), зеркало — через `np.ix_`. 4K: 193 с → ~2 с.
- **`realism.py`** — полосовая обработка, без float32-копий RGB/HSV.
- **`lut_model.py`** — сессия ONNX без арены памяти, вход модели ограничен
  8 Мпикс (было 32 Мпикс): яркостный канал всё равно возвращается апскейлом.
- **`clip_model.py`** — сессии без арены, появился `release()`.
- **`core/image_ops.analyze_image`** — больше не кладёт карту яркости
  (до 268 МБ на 8K) в `stats`; heatmap считает её локально.
- **`make_tiled`** — сначала ужимает исходник, потом тайлит (было 1.8 ГБ
  на превью 1800 px с 8K-текстуры).
- **Сохранение PNG** — 16-битные RGB/RGBA пишутся потоково (zlib по строкам),
  без `cv2.cvtColor` на весь кадр; Unicode-пути работают для всех карт.

### Исправленные баги

- **Чёрный вьюпорт после AI-коррекции (LUTwithBGrid).** В `lut_model.py`
  потерялось умножение на 255: модель отдаёт float 0..1, а результат сразу
  приводился к uint8 — весь кадр схлопывался в чёрный (mean 1.3 вместо 91).
- **Вкладка Realism падала.** В полосовом high-pass к 3-канальному кадру
  добавился лишний `[..., None]` — `+=` не сходился по shape.
- **Кнопка закрытия окна не работала.** `Window.close()` во Flet 1.0 — корутина,
  вызывалась без `await` (`RuntimeWarning: coroutine 'Window.close' was never
  awaited`), поэтому крестик ничего не делал.
- **Свернуть / развернуть не применялись** — поля `minimized`/`maximized`
  менялись без `window.update()` и не доходили до клиента.
- **`viewer.exe` падал на консоли** — `print("⚠ ...")` в cp1251-консоли кидал
  `UnicodeEncodeError`; плюс сборка вьюера молча собиралась без moderngl.
- **`make_seamless`/`remove_soap`** проверены смоук-тестом на всех режимах
  (hipass on/off, strength), регрессий нет.
- **Зона загрузки в PBR не работала вообще** — поверх неё лежал всегда-видимый
  контейнер навигации по батчу (пустой, но перекрывающий всю область превью).
  Теперь он появляется только при наличии батч-результатов, а сама зона лежит
  прямо в `Stack`; клик открывает диалог выбора Albedo.

- **`generate_height` терял 16 бит** — при `uint16` значения не масштабировались
  (0..255 вместо 0..65535), из-за чего normal/ao/edge считались почти от чёрного.
- **`generate_normal`** — имена `h` (высота) и `h` (размер) конфликтовали.
- **`remove_soap_adaptive` возвращал тот же объект `pil`** — алиасинг,
  из-за которого в батче можно было получить «пустую» картинку.
- **`engine_export.save_engine_map`** писал 16-битные карты через
  `cv2.imwrite` — падало на китайских именах файлов. Теперь общий Unicode-safe путь.
- **`engine_export.pack_*`** теперь понимают `uint8`/`uint16`, а не только float.
- **CLIP-токенайзер без `transformers`** — `transformers` не был в
  `requirements.txt`, автоопределение материала падало с ImportError.
  Написан свой BPE-токенайзер (`clip_tokenizer.py`): id совпадают с
  HuggingFace `CLIPTokenizer` на всех 267 промптах классификатора.
- **`save_16bit_or_8bit`** больше не делает лишних копий и не ломается на Unicode.
- **Батч-обработка** — реже `gc.collect()` в горячем цикле (он держит GIL).
- **`settings.DEFAULT_SETTINGS["lang"] = "ru"`** — автоопределение языка
  системы не срабатывало на первом запуске. Теперь пусто → определяется.
- **Версии в About** берутся из `config.py`, а не хардкодятся.
- **`asyncio.get_event_loop()`** заменён на `get_running_loop()`.

### Интерфейс

- **Зона загрузки прямо во вьюпорте** (Single и PBR): иконка,
  «Нажми, чтобы загрузить текстуру» и список форматов; клик открывает
  выбор файла (в simple-режиме сразу запускает автокоррекцию).
  Раньше было неочевидно, что текстура грузится кнопкой «Автокоррекция».
- **Кнопка «Открыть» убрана из тулбара** — её заменили зона загрузки,
  Ctrl+O и клик по плашке с именем файла.
- **«Автокоррекция» активна сразу после загрузки текстуры** — раньше она
  горела серой, пока проверка не покажет FAIL.
- **Перетаскивание файлов (drag&drop) на Flet 1.0.3 невозможно:** в API
  нет ни `on_drop`, ни `DropTarget`, окно принадлежит отдельному
  Flutter-клиенту. Поэтому сделана кликабельная зона загрузки.

- **Своя полоса заголовка** вместо стандартной Windows: в цветах темы,
  перетаскивание, двойной клик — развернуть, кнопки «свернуть / развернуть / закрыть»
  с подсветкой при наведении.
- **Кэш вкладок** — переключение по рельсу больше не пересобирает сотни
  контролов; общие прогресс-бары создаются один раз и перекрашиваются при смене темы.
- **Размер окна запоминается** между запусками (был в настройках, но не применялся).
- **Локализация** — 30+ захардкоженных русских строк (логи, диалоги, прогресс)
  переведены на ключи; ключи синхронизированы между RU/EN/ZH (311 ключей в каждом).
- **Тултип темы** переведён (был "Toggle theme" на всех языках).

### Сборка релиза

- **`build_release.ps1`** — одна команда: venv, зависимости, чистка кэша,
  PyInstaller (exe + viewer + CLI), раскладка моделей и вызов Inno Setup.
  Раньше шаги сборки жили только в голове: `build/` не чистился, и в релиз
  попадали старые `.pyc` — отсюда «собралась старая версия со старым интерфейсом».
- **`version_info.txt`** генерируется из `config.py` — версия больше не
  дублируется в двух файлах. У exe есть Windows-ресурс версии (ProductVersion 1.7.9).
- **`Albedolizer.spec`** — версия тянется из `config.py`, из hiddenimports убраны
  `tokenizers`/`transformers` (свой токенайзер), exe стал 157 МБ вместо 209 МБ.
- **`viewer.spec`** — убраны жёстко прописанные абсолютные пути к DLL glfw
  (на другой машине сборка падала), DLL собираются `collect_dynamic_libs`;
  добавлена проверка, что moderngl/imgui реально собраны, иначе сборка падает.
- **`albedolizer_cli.spec`** — совместим с PyInstaller 6 (убраны `cipher`,
  `win_no_prefer_redirects`, `win_private_assemblies`).
- **`installer.iss`** — `x64compatible` вместо устаревшего `x64`, версия 1.7.9.
- **`build_cli/`** добавлен в `.gitignore`.

### Репозиторий

- **`.gitignore`** — `__pycache__`, `build/`, `dist/`, `dist_cli/`, `installer_output/`,
  `*.onnx`, `*.pth`, `*.bak`, `imgui.ini`, IDE-мусор. Модели не попадают в git.
- **Удалён мусор**: `.bak`-копии (5 файлов), тестовые картинки `metal_test.png`,
  `test_texture.png`, `real_metal.png`, `FiveK_sRGB.pth`, пустые `*_check.txt`,
  `imgui.ini`, `check_types.py`.

---

## [1.7.7-beta] — 2026-10-01

Bug fixes and viewer improvements.

### Fixed
- **Chinese filenames broke Normal map save** — `cv2.imwrite` doesn't handle Unicode paths on Windows. Replaced with `cv2.imencode` + `open(..., 'wb')` in `save_16bit_or_8bit` and `save_pbr_map`.
- **Viewer: cylinder and plane were transparent** — added `gl_FrontFacing` for two-sided normals, disabled `CULL_FACE`. Sphere no longer "floats" when rotating.
- **Viewer: lighting was too harsh** — reduced `KEY_COLOR` from 2.5 to 1.6, ambient from 0.4/0.7 to 0.22/0.45, rim light softened. Default exposure 0.75.

### Added
- **HiDPI / 4K UI auto-scaling** — reads system DPI via Windows API, sets `page.window.scale` accordingly. `SetProcessDpiAwareness` is called before `ft.run()`.
- **Viewer: Normal map support** — TBN matrix, two-sided normals.
- **Viewer: AO support** — ambient occlusion multiplied into IBL ambient term.
- **Viewer: Height map support** — simple parallax offset with adjustable slider (0.0–3.0).
- **Viewer: Chinese UI** — `zh` in `VIEWER_STRINGS`, Microsoft YaHei font.

### Changed
- `viewer.py` — `--normal`, `--ao`, `--height` CLI flags.
- `ui/tab_pbr.py::pbr_open_viewer` — passes normal / ao / height paths to viewer.

## [1.7.6-beta] — 2026-09-28

Chinese localization + critical batch fix + memory optimization.

### Added
- **Chinese localization (Simplified, 中文)** — full UI translated: buttons, tabs, header, dialogs, log messages, welcome text
- **Segmented language switcher** in header — `RU | EN | 中文` chips, active one highlighted with accent
- **Auto-detect system language** on first launch — Windows API `GetUserDefaultUILanguage()` maps to `ru` / `zh` / `en`
- **Fallback to English** if saved language is unknown or invalid — `t()` helper now validates `lang` against `T` dict
- **Chinese manual** — `manual.html` now has three languages (RU / EN / 中文) with segmented switcher
- **NotoSansSC font** (`NotoSansSC-VariableFont_wght.ttf`) bundled for correct CJK rendering. `get_font_path()` searches exe dir, `_MEIPASS`, cwd, and `dist/`.
- **`get_font_path()` in `translations.py`** — returns path to NotoSansSC if present, else `None`
- **`DEFAULT_LANG = "en"`** in `config.py`
- **`_detect_system_lang()` in `core/state.py`** — returns `ru` / `zh` / `en` based on Windows UI language (was `ru` / `en` only)
- **Batch flags** in `core/state.py`: `batch_running`, `compress_batch_running`, `pbr_batch_running`

### Fixed
- **Critical: double-click on Batch / PBR Batch / Compress Batch** spawned parallel runs and corrupted output files. Now every batch method checks its `*_running` flag at entry, sets it to `True`, and resets in `finally`.
- **Memory leak in batch processing** — `asyncio.gather(*[process_one(fp) for fp in files])` created one coroutine per file. Replaced with worker pool + `asyncio.Queue`: only N coroutines alive at once.
- **Memory leak in batch processing** — added explicit `del img`, `del result`, `del ai_res` + `gc.collect()` inside `finally` block of `process_one`
- **Memory leak** — `LUTwithBGridModel` was recreated and re-loaded on every file. Now a singleton with `_LUT_MODEL` / `_LUT_MODEL_PATH` module globals.
- **Log panel memory** — `log()` no longer rebuilds the whole ListView via `refresh_log()`. Now appends one `ft.Text` and pops the oldest when over `LOG_MAX_LINES` (200).
- **Thread pool explosion** — default `ThreadPoolExecutor` used up to 36 threads (`min(32, cpu+4)`). Now capped at 4 via `loop.set_default_executor()`.
- **cv2 thread explosion** — `cv2.setNumThreads(os.cpu_count() or 4)` → `cv2.setNumThreads(1)`. Reduces per-thread buffer allocations.
- **`ai_correct` stdout buffering** — `capture_output=True` buffered entire stdout/stderr in RAM. Now redirected to a file in the tmpdir.

### Changed
- **`config.py` cleaned up** — dead `"emoji"` field removed from all 50 entries in `TEXTURE_PROFILES` and all 7 entries in `PROFILE_CATEGORIES`. Field was never read by UI (Lucide icons used instead).
- **All 50 presets + 7 categories** now have `"zh"` translations
- **`AI_MODELS`** — added `"zh"` entries
- **`README.md`** — added System Requirements section (16 GB min, 32 GB rec), updated for v1.7.6
- **`manual.html`** — version bump, added `中文` container, added `Noto Sans SC` to font stack
- **System requirements** — documented 16 GB minimum, 32 GB recommended. 8 GB noted as not recommended.
- **Version bumped** to `1.7.6-beta` across all files

### Internal
- **`ui/header.py`** — `Header.__init__` now accepts optional `on_set_lang(code)` callback; `_build_lang_switch()` builds the segmented control
- **`main.py`** — added `LANG_CYCLE = ["ru", "en", "zh"]`, `on_set_lang(code)`, updated `on_toggle_lang()` to cycle
- **`main.py`** — `on_keyboard` handler guards against unknown language codes
- **`ui/tab_batch.py`** — `process_one` refactored with explicit `img = None` / `result = None` / `ai_res = None` initialization before `try`, `finally` block does cleanup
- **`ui/helpers.py`** — `_make_log_text()` helper extracted, `log()` and `refresh_log()` rewritten
- **`translations.py`** — `T["zh"]` dict added with ~150 keys, `get_font_path()` function added
- **`manual.html`** — added third `<div id="content-zh">`, `setLang()` supports `zh`, auto-detect includes `zh`


## [1.7.5-beta] — 2026-09-26

### Added
- **New UI with Lucide SVG icons** — all system emoji on buttons, tabs, rail, header, and dialogs replaced with thin-line Lucide SVG icons (1.75px stroke). Icons are inlined as base64 in `ui/icons.py`, no external files needed.
- **Unified `make_toggle` helper** in `ui/theme.py` — single factory for all "selected / not selected" elements. Active state is always accent background + white content, fixing the "blue on blue" bug where icons and text disappeared on active chips.
- **`Btn` class** in `ui/theme.py` — `ft.Container` subclass with `.set_disabled()` and `.set_label()` methods, for changing button state without rebuilding.
- **`core/` package** — `state.py` (state dict + settings), `io.py` (file save/load helpers), `image_ops.py` (image processing wrappers).
- **`ui/` package** — `icons.py`, `theme.py`, `helpers.py`, `header.py`, `rail.py`, `log_panel.py`, `dialogs.py`, `tab_single.py`, `tab_pbr.py`, `tab_export.py`, `tab_realism.py`, `tab_batch.py`, `tab_compress.py`.
- **`ui/tab_*.py`** — one module per tab, replacing the monolithic `main.py`.
- **`ui/dialogs.py`** — Info, Welcome, Compress-done, Fallback dialogs extracted from `main.py`.
- **CLI seamless flags** — `--seamless`, `--seamless-hipass`, `--seamless-no-hipass`.
- **CLI OSError handling** — clear hint message for long paths (>260 chars), permission errors, disk issues.

### Changed
- **`main.py` split into `core/` and `ui/` packages** — was ~5000 lines, now ~500. All UI logic lives in `ui/tab_*.py`, all pure logic in `core/`.
- **All toolbar buttons re-render from state on every action** — no more stale disabled states. Buttons are rebuilt via `on_rebuild()` after each action that changes `S`, so `disabled` is always derived from the current state.
- **Preview persists across rebuilds** — `S["preview_image_src"]`, `S["pbr_result"]`, `S["realism_result"]`, `S["compress_corrected"]` hold the current preview so it survives tab rebuilds (theme switch, language switch, category change, auto-detect, etc.).
- **Preset buttons are text-only** — no icons on preset chips, cleaner and more compact. Category buttons keep Lucide icons.
- **`index.html` (GitHub Pages)** — Lucide SVG sprite inline, all emoji removed from UI elements, version bumped to 1.7.5.
- **`manual.html`** — all emoji removed from UI elements, version bumped to 1.7.5, added Lucide to credits.
- **`README.md`** — version bumped to 1.7.5, emoji removed from headings and feature lists.
- **`requirements.txt`** — `flet>=0.25.0` → `flet>=1.0.0`.

### Fixed
- **LUTwithBGrid on 8K textures** — `max_pixels` raised from 16M to 32M in `lut_model.py`. No more downscale on large textures.
- **Unity URP pack** — AO is now correctly placed in G channel. Format is `R=Metallic, G=AO, B=0, A=Smoothness`. Previously G channel was empty.
- **Toggle elements "blue on blue"** — active chips had accent background AND accent-colored icons/text, so content disappeared. Now active = accent background + white content, `ink=False` on active.
- **Buttons visually gray but clickable** — `ft.Container` doesn't have a built-in `disabled` property in Flet 1.0, so `.disabled = False` on a container had no visual effect. Fixed by re-rendering buttons from state via `on_rebuild()` after each action.
- **Preview lost on rebuild** — after auto-detect, category change, theme switch, or language switch, the preview image disappeared because `rebuild_ui()` recreated the `ft.Image` with empty `src`. Fixed by storing preview `src` in state and restoring it in `build()`.

### Removed
- **Emoji from all UI strings** in `translations.py`. Log messages keep emoji as color markers (standard practice), but buttons, tabs, headers, dialog titles are now text-only.


## [1.7.4-beta] — 2026-09-24

Advanced Roughness + Color-Based Metallic + dynamic right panel.

### Added
- **Advanced Roughness** — 4-signal extractor: luminance + local variance + edge density + saturation variance
  - Slider `Rough detail` (0.0–1.0): 0 = old luminance-only, 1 = full multi-feature
  - Much better roughness on textured surfaces (stone, wood, rust)
- **Color-Based Metallic** — user-guided metallic mask by color
  - **Pick on Albede** button — opens preview, click on metal part
  - **Negative pick** — click on non-metal to exclude similar colors
  - **5×5 averaging** — reduces noise and specular highlights in pick
  - **Tolerance presets:** 🌿 Tight (0.10) / ⚖ Medium (0.20) / 🔥 Loose (0.40)
  - Manual tuning sliders below presets
  - **LAB color distance** for better separation
  - Mask diagnostics in log: `X.X% белых` + warnings if mask empty or too wide
  - Auto-recalculation when PBR is generated (no separate button needed)
- **Dynamic right panel in PBR** — panel content changes based on selected map:
  - `Albedo` → presets
  - `Height` → height blur
  - `Normal` → strength, smoothing, threshold, high-pass
  - `AO` → AO radius, intensity
  - `Rough` → roughness mode, custom map, base, variation, detail
  - `Metal` → metallic mode, custom map, auto pick, presets, sliders
  - `Edge` → info message
  - `ORM` → info message
- **Per-map PNG bit depth** — each PBR map saves in its own 8/16 bit setting
  - Normal and Height default to 16-bit, Albedo/Metallic/Roughness to 8-bit
  - Saved in `config.json` as `pbr_bit_depth_per_map`
- **PBR values persistence** — slider values stored in `S["pbr_values"]` and saved to `config.json`
  - Fixed KeyError `'height_blur'` after dynamic panel introduction

### Fixed
- **Metallic pick was returning black mask** — was comparing float32 (0–1) LAB with uint8 (0–255) LAB. Now both in 0–255.
- **PBR panel overcrowded** — dynamic rebuild on map switch instead of static list of all sliders
- **`[DEBUG]` prints** removed from `pbr_generator.py` and `main.py`
- **`pbr_do_generate` KeyError** — now reads values from `S["pbr_values"]` instead of `S["pbr_sliders"]`

### Changed
- **Tolerance slider** now shows current value
- **`Generate Mask` button removed** — mask recalculated automatically on Generate

### Internal
- New keys in `translations.py`: `pbr_metal_presets_title`, `pbr_metal_preset_tight/medium/loose`, `pbr_metal_manual_title`, `pbr_metal_auto_footer`, `pbr_edge_info`, `pbr_orm_info`
- `pbr_generator.py` — `generate_roughness_advanced()` added, `extract_metallic_by_color()` added
- `main.py` — `build_pbr_params_panel()` — dynamic panel builder


---


## [1.7.3-beta] — 2026-09-23

Custom maps, GIMP seamless, hotkeys, settings persistence, welcome dialog.

### Added
- **Custom Metallic / Roughness maps** — load your own grayscale PNG, tool uses it instead of procedural / black / white
  - Auto-resize with confirmation dialog if size doesn't match albedo
  - Auto-regenerate PBR after loading custom map
  - Sliders `Rough base` / `Rough var` hidden when Custom Roughness selected
- **GIMP-style Make Seamless** — exact port of `tile-seamless.c` (Tim Rowley, 1997) via diagonal weight function
  - Optional Hi-pass pre-filter to even out brightness between edges (checkbox in Single panel)
- **Realism presets** — Soft / Medium / Hard buttons (one click = 3 sliders set)
- **Simple mode Compress tab** — two big buttons: single file / folder, auto-save to `_compressed`
- **Compress done dialog** — shows original → new size, % saved, button `Open folder`
- **Preview toggle** — button in Single toolbar to flip original/result
- **Global hotkeys** — `Ctrl+O` Open, `Ctrl+S` Save, `Ctrl+R` Reset, `Ctrl+Z` Undo (reset), `Space` toggle preview, `Enter` context action
- **Settings persistence** — Realism params, batch threads, export options, seamless hipass, pbr metallic/roughness, tiling, current map saved to `config.json`
- **Welcome dialog** on first launch — explains Simple / Advanced modes, quick start, opens manual, switch to Advanced
- **CLIP auto-detect in Simple mode** — detects material on texture load, picks best preset automatically
- **File info bar** — shows filename, resolution, mode, size under toolbar in Single
- **Batch PBR warning** — logs warning when Custom Metallic/Roughness applied to whole folder

### Changed
- **Compress** — now shows `12.4 MB → 8.1 MB (−4.3 MB, −34.7%)` after save (single and batch)
- **Realism preset log** now localized (RU / EN)
- **Welcome text** — mentions both Simple and Advanced modes explicitly

### Fixed
- **Preview toggle button** — was missing in Single toolbar, now works
- **Custom Metallic/Roughness** — preview updates immediately after load / regenerate
- **seamless_hipass checkbox** — state now persists across sessions
- **toggle_tiling** now saves state to config.json

### Internal
- `pbr_generator.make_seamless()` — replaced with GIMP `tile-seamless.c` port
- `settings.py` — expanded to save more fields
- `translations.py` — new keys: `preview_toggle_orig/result`, `seamless_hipass`, `welcome_*`, `realism_preset_log`, `compress_done_*`, `realism_preset_log`
- `main.py` — `on_keyboard` handler with global hotkeys
- Version bumped to 1.7.3-beta across all files


---


## [1.7.2-beta] — 2026-09-22

Viewer overhaul + 50 presets + QoL fixes.

### Added
- **3D viewer overhaul** — 4 shapes: Sphere / Cylinder / Cube / Plane, switchable on the fly via ImGui radio
- **Substance-style lighting** — key + fill + rim lights, proper volume on all shapes, no more flat look
- **ACES tone mapping** (Narkowicz approximation) instead of Reinhard — richer contrast, no washed-out result
- **Exposure slider** in the viewer panel (0.5–2.0), applied before tone mapping in linear space
- **Rim light** — separates the object silhouette from the background
- **Viewer control panel** — Shape / Lighting / Tiling sections in one window
- **3 new texture presets** (47 → 50):
  - **Stucco** (🏛) — Mineral
  - **Gemstone** (🔮) — Mineral
  - **Cardboard** (📦) — Synthetic

### Changed
- **PBR preview** now uses `InteractiveViewer` — zoomable with the mouse wheel (was static)
- **Log panel title** is now localized (RU: ЛОГ / EN: LOG) instead of hardcoded Russian
- **manual.html** — full Russian translation with in-page RU / EN switcher (remembers choice via localStorage)
- **Viewer default camera** — distance 1.5, FOV 40° (was 1.0 / 45°), fits all 4 shapes correctly
- Viewer tiling panel now wraps to two rows (4 + 4 buttons) so all values 1–16 fit in the panel width

### Fixed
- **Viewer volume on sphere** — was flat due to weak key light and dominant IBL; now has proper shading
- **Viewer exposure order** — was applied after gamma, now in linear space before ACES
- **GLSL indentation bug** in `viewer.py` (`def draw_panel()` glued to comment line)

### Internal
- `viewer.py` — added `create_cylinder()`, `create_cube()`, `create_plane()` geometry generators
- `viewer.py` — 4 VAOs held in memory, switched by `shape_idx` at render time
- `viewer.py` — `--shape` argparse argument added (sphere / cylinder / cube / plane)
- `config.py` — 3 new entries in `TEXTURE_PROFILES` and `PBR_PRESETS`, 2 updated categories in `PROFILE_CATEGORIES`
- `translations.py` — new key `log_title` (RU / EN)
- Version bumped to 1.7.2-beta across all files


---


## [1.7.1-beta] — 2026-09-21

Engine Export polish + viewer tiling + QoL fixes.

### Added
- **Engine Export tab** (`🎮 Engine` / `🎮 Движок`) — pack PBR maps for specific engines:
  - **Unity HDRP** — Mask Map: R=Metallic, G=AO, B=Detail Mask, A=Smoothness
  - **Unity URP** — MetallicSmoothness: R=Metallic, A=Smoothness, G/B=0
  - **Unreal** — ORM: R=AO, G=Roughness, B=Metallic
  - **Godot** — ORM: R=AO, G=Roughness, B=Metallic
- **Detail Mask** for Unity HDRP — white (1.0) / edge map / custom (load from disk)
- **Normal map format toggle** — OpenGL (Y+) or DirectX (Y-, green channel flipped)
- **Channel preview** in Engine tab — R / G / B / A / RGB / RGBA
- **3D viewer tiling panel** — in-window ImGui buttons for X/Y texture tiling
  - Tiling steps: 1×1, 2×2, 3×3, 4×4, 6×6, 8×8, 12×12, 16×16
  - `Reset 4x3` button
  - Panel follows app language (RU / EN)
- **Last opened folder memory** — all file pickers and save dialogs start from the last used folder, persists in `config.json`

### Changed
- **Wallet label** `TON` → `GRAM` (address unchanged)

### Fixed
- **Realism tab Save button** — was not working, now saves correctly
- **Realism progress bar** — added, so 8K textures don't look frozen during processing
- **LUTwithBGrid blur on high-res textures** — the model was running at 512px internally, causing blur on 2K+ textures. Now processes up to **6 megapixels** before downscaling. Blur gone.
- **Viewer language** — now follows the app language (`--lang` argument from `main.py`)

### Internal
- New module `engine_export.py` — packers for Unity HDRP / URP / Unreal / Godot
- New spec `viewer.spec` — separate PyInstaller spec for the viewer with `imgui_bundle` included
- Viewer now depends on `imgui-bundle` for the in-window tiling controls


---


## [1.7.0-beta] — 2026-09-20

Major UI refactor + new Realism tab.

### Added
- **Realism tab** — procedural photorealism filter (grain + high-pass + HSV variation + vignette)
  - Three sliders: grain, detail, variation
  - Tileable noise — no visible seams on tiled textures
  - Zoom in preview (mouse wheel)
- **Batch threads slider** — control parallelism (1–8 tasks), previously hardcoded to 3
- **Compress bit depth selector** — 8-bit or 16-bit PNG output
- **NavigationRail** on the left (5 tabs: Single, Batch, PBR, Compress, Realism)
- **Per-tab right panels** — Single / Batch / PBR / Compress / Realism each have their own
- **BottomSheet log** — single shared log at the bottom, collapsible (35px collapsed / 130px expanded), shows last line when collapsed

### Changed
- Header simplified: mode / theme / language / info buttons are now 4 compact icons
- Log is now shared across all tabs (was 4 separate logs)
- Preview area in Single / Realism / PBR now uses `InteractiveViewer` with zoom support
- `refresh_log()` now writes to a single log column instead of 4

### Removed
- `tabs_row` + `views_stack` (replaced by NavigationRail + content holder)
- Per-tab log panels (`log_panel`, `log_panel_batch`, `log_panel_pbr`, `log_panel_compress`)
- Window transparency (already gone in 1.6.1)

### Optimized
- **exe slim:** ~140 MB → ~119 MB
  - Stripped CUDA / TensorRT / ffmpeg binaries
  - Excluded `torch`, `tensorflow`, `scipy`, `matplotlib`, `tkinter`, test packages
  - Disabled UPX (safer for onnxruntime DLLs)

### Fixed
- Realism filter precision loss — HSV conversion now clips channels to proper bounds (H: 0–179, S/V: 0–255) before `uint8` cast


---


## [1.6.1-beta] — 2026-09-19

### Added
- **Tiling** — new `🔲 Seamless` button (radial mask + scatter)
- **CLIP tokenizer** bundled locally — works offline on first launch

### Changed
- **Viewer** — lighting reworked (Cook-Torrance BRDF + IBL)
- **UI** — right panel widened to 320px, log panel moved under the preview
- **Math** button stretched to full width
- **Window** transparency removed (opacity fixed at 1.0)

### Fixed
- **Viewer** — UV seam on sphere (texture stretching + pole tearing)
- **lut_model** — LAB→RGB conversion (clip before astype)
- **FilePicker** — single instance across the entire app (fixes memory leaks)

### Performance
- **exe** slimmed — CUDA/TensorRT/ffmpeg binaries stripped (~268 MB → ~140 MB)
- **CLIP vision** quantized to INT8 — faster CPU inference

---


## [1.6.0-beta] — 2026-09-17

### ✨ Added
- **🤖 Material auto-detection** — CLIP-based classifier (OpenAI ViT-B/32, ONNX, 269 MB) with zero-shot classification. Automatically picks the best preset for your texture from 47 options.
- **New Fabric category** — 6 new presets: cotton, wool, silk, denim, carpet, velvet.
- **New presets in existing categories:** copper (Metal), clay + granite (Mineral), carbon (Synthetic).
- **Total presets: 47** (was 37) across 7 categories.
- **Viewer window now floats on top** — opens focused and stays above the main app.

### 🛠 Improved
- **Rewritten CLIP prompts** — unified PBR prefix (`"a close-up PBR albedo texture of X"`), 5-8 prompts per class for better accuracy.
- **All UI strings for auto-detection** moved to translations (RU + EN).
- Version bumped to 1.6.0-beta.

---


## [1.5.0-beta] — 2026-09-16

### ✨ Added
- **LUTwithBGrid AI model** — second AI correction method (ONNX, 1.9 MB). Based on LUTwithBGrid (ECCV 2024) — image-adaptive 3D LUT with bilateral grid. Runs on CPU via onnxruntime.
- **Three correction methods** — now choose between Autolevels, LUTwithBGrid, or Math via the new pyramid switch in the sidebar (works in both Simple and Advanced modes).
- **Hybrid LUTwithBGrid mode** — takes brightness from the model, keeps original color. Prevents color cast on PBR textures.

### 🛠 Improved
- `smart_correct_ai()` now selects the model based on user choice (saved in config.json)
- Version bumped to 1.5.0-beta

---


## [1.4.0-beta] — 2026-09-15

### ✨ Added
- **Built-in 3D viewer** (`viewer.exe`) — real-time PBR preview via OpenGL (Moderngl + GLFW). Rotate with LMB, zoom with wheel, HDRI lighting with blurred reflections
- **Built-in HTML manual** — full user guide with screenshots and annotations, RU/EN switch, opens via **Info → 📖 Manual** button
- **Inno Setup installer** — single `Albedolizer_Setup_v1.4.0-beta.exe` for clean installation to Program Files
- **9 annotated screenshots** in the manual (Simple, Type, PBR, Viewer, Advanced, Batch, Info, Compress, Adv toggle)
- Smart file lookup: exe first checks inside itself (`_MEIPASS`), then falls back to its own folder

### 🛠 Improved
- `open_manual()` now uses the shared `_base_dir` with proper fallback
- Version bumped to 1.4.0-beta across UI, About dialog, and installer


---


## [1.3.3-beta] — 2026-09-15

### ✨ Added
- **Simple / Advanced modes** — Simple mode hides all advanced tools and gives you one-click workflow (Open → AI correct → Saturation boost). Switch via header button.
- **Saturation boost** — slider (0.8–1.5) + button to fix washed-out colors after AI correction. Works in HSV, preserves hue and brightness.

### 🛠 Improved
- Info dialog text now scrollable — long help text no longer overflows
- Internal PBR pipeline runs in float32 for higher precision
- Extracted `ao_range` from hardcoded value into a parameter
- Removed dead `mode` field from theme dicts

---


## [1.3.2-beta] — 2026-09-15

### ✨ Added
- **16-bit PNG output** — Height and Normal maps can now be saved in 16-bit for pro pipelines
- **16 / 8-bit toggle** in the PBR parameters panel
- **Tiling checker** — 3×3 preview button to spot seams on tileable textures

### 🛠 Improved
- Internal PBR pipeline now runs in float32 for higher precision
- `ao_range` parameter extracted from hardcoded magic number (was 50)
- Removed dead `mode` field from theme dicts

---


## [1.3.1-beta] — 2026-09-14

### ✨ Added
- **Light theme** — switch between dark and light theme with the ☀ / 🌙 button in the header
- **Theme toggle** in the header, next to the language switcher

### 🐛 Fixed
- Progress bar now shows during single compression and save in the Compress tab

### 🛠 Improved
- Fixed typo in the "Scales" preset (`strongth` → `strength`)
- Minor code cleanup

---


## [1.3.0-beta] — 2026-09-13

### ✨ Added
- **Preset categories** — 32 texture presets organized into 6 categories (Metal, Nature, Mineral, Synthetic, Special, Fauna)
- **New presets:** oxidized metal, patina, brass, aluminum, grass, bark, asphalt, marble, sand, plastic, rubber, glass, ceramic, painted metal, water, mud, snow, ice, leather, fur, skin, scales
- **Soap removal tool** — adaptive unsharp mask that fixes blurry patches after AI correction or upscaling
- **PBR batch browser** — flip through batch-processed textures with ◀ ▶ arrows in the preview
- **Auto system language detection** — starts in Russian on Russian Windows, English for everyone else
- **AI / Math correction mode switch** — choose between neural network and CLAHE-based correction

### 🐛 Fixed
- Fallback dialog now properly translated (was showing Russian on English UI)
- Removed duplicate fallback dialog
- Fixed «🎯 Preset:» label translation in PBR tab
- Fixed log panels disappearing on some tabs
- Fixed double log output in batch processing

### ⚠️ Known issues (beta)
- GPU acceleration not yet available (CPU only, ~30s per 8K texture)
- Some presets may require manual slider tuning for best results
- Batch processing on very large folders (>100 files) can be slow

---


## [1.2.1] — 2026-09-13

### ✨ Added
- Correction mode switch (AI / Math)
- Auto system language detection
- Concrete preset

### 🐛 Fixed
- Fallback dialog translation
- Duplicate dialog
- Preset label translation

---


## [1.2.0] — 2026-09-13

### ✨ Added
- New tab structure (Single, Batch, PBR, Compress)
- Edge map generation
- Independent log panel per tab
- Info dialog close button
- Progress bars for PBR save and batch

### 🐛 Fixed
- Console window popup during AI correction
- Duplicate log panels

---


## [1.1.0] — 2026-09-12

### ✨ Added
- PBR map generation (7 maps)
- Batch processing
- Compression
- RU / EN interface
- Preset system

### 🎉 Initial release
