"""
albedolizer_cli.py — headless-энтрипоинт Albedolizer для внешних интеграций
(Blender-плагин, Unreal, скрипты, CI).

НЕ импортит Flet, viewer, main. Работает только с ядром:
pbr_generator, image_processor, engine_export, config, settings.

Использование:
    albedolizer_cli.exe --input albedo.png --output out/ --preset metal
    albedolizer_cli.exe --input albedo.png --output out/ --maps height,normal,ao,rough,metal
    albedolizer_cli.exe --input albedo.png --output out/ --correct ai --pbr
    albedolizer_cli.exe --input albedo.png --output out/ --json-report report.json

Коды возврата:
    0 — успех
    1 — ошибка выполнения
    2 — неверные аргументы

Прогресс пишется в stdout как "PROGRESS:NN" (0-100), кроме режима --silent.
"""

import argparse
import json
import os
import sys
import time
import traceback

import numpy as np
from PIL import Image

# ═══ Фикс кодировки stdout/stderr для Windows CMD ═══
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ═══ Ядро Albedolizer (без UI) ═══
from config import (
    TEXTURE_PROFILES, PBR_PRESETS, AI_MODELS, DEFAULT_AI_MODEL,
    LUTWITHBGRID_MODEL_NAME,
)
from pbr_generator import generate_all_pbr, save_pbr_map, to_preview_pil
from image_processor import fallback_correct, ai_correct, lut_correct
from engine_export import pack_for_engine, save_engine_map


# ═══════════════════════════════════════════════════════════
#  ВЕРСИЯ CLI
# ═══════════════════════════════════════════════════════════
CLI_VERSION = "1.0.0"

# Все возможные карты, которые умеет generate_all_pbr
ALL_MAPS = ("height", "normal", "ao", "roughness", "metallic", "edge", "orm")

# Дефолтная битность по картам (как в main.py)
DEFAULT_BIT_DEPTH = {
    "albedo": 8, "height": 16, "normal": 16, "ao": 8,
    "roughness": 8, "metallic": 8, "edge": 8, "orm": 8,
}


# ═══════════════════════════════════════════════════════════
#  ЛОГИ / ПРОГРЕСС
# ═══════════════════════════════════════════════════════════
class Logger:
    def __init__(self, silent=False, json_mode=False):
        self.silent = silent
        self.json_mode = json_mode
        self.lines = []

    def log(self, msg):
        self.lines.append(str(msg))
        if not self.silent and not self.json_mode:
            print(msg, flush=True)

    def progress(self, pct, stage=""):
        pct = max(0, min(100, int(pct)))
        if not self.silent and not self.json_mode:
            # Спец-формат, который парсит Blender-плагин
            print(f"PROGRESS:{pct}:{stage}", flush=True)


# ═══════════════════════════════════════════════════════════
#  ПУТИ К РЕСУРСАМ
# ═══════════════════════════════════════════════════════════
def _base_dir():
    """Папка с exe (frozen) или с этим скриптом."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def _resource(name):
    """Ищет ресурс сначала рядом с exe, потом в _MEIPASS, потом рядом со скриптом."""
    base = _base_dir()
    p = os.path.join(base, name)
    if os.path.exists(p):
        return p
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        p = os.path.join(meipass, name)
        if os.path.exists(p):
            return p
    return os.path.join(base, name)  # пусть будет — вернёт несуществующий, но с понятным путём


# ═══════════════════════════════════════════════════════════
#  AI-КОРРЕКЦИЯ (обёртка как в main.py, но без UI)
# ═══════════════════════════════════════════════════════════
def run_ai_correct(pil, model_key, logger):
    """
    Возвращает PIL или None.
    model_key: "autolevels" | "lutwithbgrid" | "none"
    """
    if model_key == "none":
        return pil

    if model_key == "lutwithbgrid":
        onnx_path = _resource(LUTWITHBGRID_MODEL_NAME)
        if not os.path.exists(onnx_path):
            logger.log(f"⚠ LUTwithBGrid ONNX не найден: {onnx_path}")
            return None
        result, ok, err = lut_correct(pil, onnx_path)
        if ok:
            logger.log("✅ AI: LUTwithBGrid")
            return result
        logger.log(f"⚠ LUTwithBGrid: {err}")
        return None

    # autolevels (default)
    exe_path = _resource("autolevels.exe")
    model_path = _resource("free_xcittiny_wa14.onnx")
    if not (os.path.exists(exe_path) and os.path.exists(model_path)):
        logger.log(f"⚠ Autolevels не найден: {exe_path} / {model_path}")
        return None
    result, ok, err = ai_correct(pil, exe_path, model_path)
    if ok:
        logger.log("✅ AI: Autolevels")
        return result
    logger.log(f"⚠ Autolevels: {err}")
    return None


# ═══════════════════════════════════════════════════════════
#  ПАРСИНГ АРГУМЕНТОВ
# ═══════════════════════════════════════════════════════════
def build_parser():
    p = argparse.ArgumentParser(
        prog="albedolizer_cli",
        description="Albedolizer headless CLI — генерация PBR-карт и AI-коррекция Albedo.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    p.add_argument("--input", "-i", required=True,
                   help="Путь к входной Albedo-текстуре (PNG/JPG/TIF/BMP).")
    p.add_argument("--output", "-o", required=True,
                   help="Папка для сохранения результата. Создаётся, если нет.")

    p.add_argument("--preset", "-p", default=None,
                   help=f"Пресет текстуры: {', '.join(sorted(PBR_PRESETS.keys()))}. "
                        f"По умолчанию — {DEFAULT_AI_MODEL}.")
    p.add_argument("--maps", default="height,normal,ao,roughness,metallic,edge,orm",
                   help="Список карт через запятую. Доступно: "
                        "height, normal, ao, roughness, metallic, edge, orm.")

    p.add_argument("--correct", choices=["none", "ai", "math"], default="none",
                   help="Коррекция Albedo перед генерацией PBR: "
                        "none — как есть, ai — AI-модель, math — fallback CLAHE. "
                        "По умолчанию none.")
    p.add_argument("--ai-model", choices=["autolevels", "lutwithbgrid"],
                   default="autolevels",
                   help="Какая AI-модель используется при --correct ai.")

    p.add_argument("--pbr", action="store_true",
                   help="Генерировать PBR-карты. Если не указано — только "
                        "коррекция Albedo и сохранение.")
    p.add_argument("--corrected-albedo", action="store_true",
                   help="Сохранить скорректированный Albedo как отдельный файл.")
    p.add_argument("--seamless", action="store_true",
                   help="Make Albedo seamless (tile) before PBR generation. "
                        "Uses GIMP tile-seamless algorithm.")
    p.add_argument("--seamless-hipass", action="store_true", default=True,
                   help="Enable hi-pass pre-filter for seamless (default: on).")
    p.add_argument("--seamless-no-hipass", action="store_true",
                   help="Disable hi-pass pre-filter for seamless.")

    # Параметры PBR (перебивают пресет)
    p.add_argument("--height-blur", type=float, default=None)
    p.add_argument("--normal-strength", type=float, default=None)
    p.add_argument("--normal-smooth", type=float, default=None)
    p.add_argument("--normal-high-pass", type=float, default=None)
    p.add_argument("--normal-threshold", type=float, default=None)
    p.add_argument("--ao-radius", type=int, default=None)
    p.add_argument("--ao-intensity", type=float, default=None)
    p.add_argument("--rough-base", type=float, default=None)
    p.add_argument("--rough-var", type=float, default=None)
    p.add_argument("--rough-detail", type=float, default=None)

    p.add_argument("--metallic", choices=["black", "white", "auto", "custom"],
                   default=None,
                   help="Режим Metallic. custom требует --metallic-map.")
    p.add_argument("--metallic-map", default=None,
                   help="Путь к своей Metallic-карте (grayscale).")
    p.add_argument("--metallic-color", default=None,
                   help="RGB через запятую, напр. '180,180,180'. Включает auto-режим "
                        "по цвету через extract_metallic_by_color.")
    p.add_argument("--metallic-tolerance", type=float, default=0.15)
    p.add_argument("--metallic-softness", type=float, default=0.05)
    p.add_argument("--metallic-negative", default=None,
                   help="RGB negative-цвета через запятую.")
    p.add_argument("--metallic-negative-tolerance", type=float, default=0.10)

    p.add_argument("--roughness", choices=["procedural", "custom"],
                   default=None)
    p.add_argument("--roughness-map", default=None,
                   help="Путь к своей Roughness-карте (grayscale).")

    # Битность
    p.add_argument("--bit-8", default="",
                   help="Карты через запятую, которые сохранять в 8-bit. "
                        "Остальные — 16-bit. По умолчанию — дефолт Albedolizer.")
    p.add_argument("--bit-16", default="",
                   help="Карты через запятую, которые сохранять в 16-bit.")

    # Engine-упаковка
    p.add_argument("--engine", choices=["", "unity_hdrp", "unity_urp", "unreal", "godot"],
                   default="", help="Упаковать PBR под движок.")
    p.add_argument("--normal-format", choices=["opengl", "directx"],
                   default="opengl")

    # Отчёт / логи
    p.add_argument("--json-report", default=None,
                   help="Путь для JSON-отчёта (создаётся всегда, если указан).")
    p.add_argument("--silent", action="store_true",
                   help="Ничего не писать в stdout, кроме JSON-отчёта.")
    p.add_argument("--json-stdout", action="store_true",
                   help="Писать JSON-отчёт в stdout (вместо логов).")

    p.add_argument("--version", action="version",
                   version=f"albedolizer_cli {CLI_VERSION}")

    return p


def parse_rgb(s):
    if not s:
        return None
    parts = [x.strip() for x in s.split(",")]
    if len(parts) != 3:
        raise ValueError(f"RGB должен быть из 3 чисел: '{s}'")
    return tuple(int(x) for x in parts)


def parse_maps(s):
    if not s:
        return []
    items = [x.strip().lower() for x in s.split(",") if x.strip()]
    bad = [x for x in items if x not in ALL_MAPS]
    if bad:
        raise ValueError(f"Неизвестные карты: {bad}. Доступно: {list(ALL_MAPS)}")
    return items


# ═══════════════════════════════════════════════════════════
#  ОСНОВНАЯ ЛОГИКА
# ═══════════════════════════════════════════════════════════
def run(args, logger):
    t_start = time.time()

    # ─── Валидация путей ───
    if not os.path.isfile(args.input):
        raise FileNotFoundError(f"Входной файл не найден: {args.input}")

    os.makedirs(args.output, exist_ok=True)

    maps_requested = parse_maps(args.maps)
    if not args.pbr:
        maps_requested = []

    # ─── Пресет ───
    preset_key = args.preset
    if preset_key and preset_key not in PBR_PRESETS:
        raise ValueError(
            f"Неизвестный пресет '{preset_key}'. "
            f"Доступно: {sorted(PBR_PRESETS.keys())}"
        )
    if preset_key is None:
        preset_key = "metal"
        logger.log(f"→ Пресет по умолчанию: {preset_key}")

    preset = PBR_PRESETS.get(preset_key, {})

    # ─── Загрузка входа ───
    logger.progress(2, "load")
    logger.log(f"📂 Вход: {args.input}")
    pil = Image.open(args.input).convert("RGB")
    w, h = pil.size
    logger.log(f"   Размер: {w}×{h}")

    # ─── Коррекция Albedo ───
    albedo = pil
    if args.correct == "ai":
        logger.progress(10, "ai")
        logger.log(f"🤖 AI-коррекция: {args.ai_model}")
        ai_result = run_ai_correct(pil, args.ai_model, logger)
        if ai_result is not None:
            albedo = ai_result
        else:
            logger.log("   → AI не сработал, применяю Math fallback")
            albedo = fallback_correct(pil, preset_key)
            # ─── Seamless ───
    if args.seamless:
        logger.progress(20, "seamless")
        logger.log("🔲 Применяю seamless...")
        try:
            from pbr_generator import make_seamless
            use_hipass = args.seamless_hipass and not args.seamless_no_hipass
            albedo = make_seamless(albedo, hipass=use_hipass)
            logger.log(f"   ✅ Seamless готов (hi-pass: {use_hipass})")
        except Exception as e:
            logger.log(f"   ⚠ Seamless failed: {e}")
    elif args.correct == "math":
        logger.progress(10, "math")
        logger.log("∑ Math-коррекция")
        albedo = fallback_correct(pil, preset_key)

    # ─── Сохранение скорректированного Albedo ───
    out_files = {}
    base_name = os.path.splitext(os.path.basename(args.input))[0]

    if args.corrected_albedo or not args.pbr:
        albedo_path = os.path.join(args.output, f"{base_name}_albedo.png")
        albedo.save(albedo_path, "PNG")
        out_files["albedo"] = albedo_path
        logger.log(f"💾 Albedo: {albedo_path}")

    if not args.pbr:
        logger.progress(100, "done")
        return {
            "ok": True,
            "input": os.path.abspath(args.input),
            "output_dir": os.path.abspath(args.output),
            "preset": preset_key,
            "maps": out_files,
            "elapsed_sec": round(time.time() - t_start, 3),
            "log": logger.lines,
        }

    # ─── Параметры PBR (аргументы > пресет > дефолт) ───
    def pick(arg_val, preset_key_name, default):
        if arg_val is not None:
            return arg_val
        if preset_key_name in preset:
            return preset[preset_key_name]
        return default

    height_blur       = pick(args.height_blur,       "height_blur",     2.0)
    normal_strength   = pick(args.normal_strength,   "strength",        1.5)
    normal_smooth     = pick(args.normal_smooth,     "smooth",          1.5)
    normal_high_pass  = pick(args.normal_high_pass,  "high_pass",       40.0)
    normal_threshold  = pick(args.normal_threshold,  "threshold",       0.05)
    ao_radius         = int(pick(args.ao_radius,     "ao_radius",       8))
    ao_intensity      = pick(args.ao_intensity,      "ao_intensity",    1.5)
    rough_base        = pick(args.rough_base,        "rough_base",      0.7)
    rough_var         = pick(args.rough_var,         "rough_var",       0.3)
    rough_detail      = pick(args.rough_detail,      "rough_detail",    1.0)

    # ─── Metallic mode ───
    metallic_mode = args.metallic or preset.get("metallic", "black")
    metallic_custom = None

    if metallic_mode == "auto" and args.metallic_color:
        # Цветовая маска через extract_metallic_by_color
        from pbr_generator import extract_metallic_by_color
        target_rgb = parse_rgb(args.metallic_color)
        neg_rgb = parse_rgb(args.metallic_negative)
        logger.log(f"🎨 Metallic auto по цвету RGB{target_rgb}"
                   + (f", negative RGB{neg_rgb}" if neg_rgb else ""))
        metallic_custom = extract_metallic_by_color(
            albedo, target_rgb,
            tolerance=args.metallic_tolerance,
            softness=args.metallic_softness,
            negative_rgb=neg_rgb,
            negative_tolerance=args.metallic_negative_tolerance,
        )
        white_pct = float((metallic_custom > 0.5).mean() * 100)
        logger.log(f"   Маска: {white_pct:.1f}% белых")

    elif metallic_mode == "custom":
        if not args.metallic_map or not os.path.isfile(args.metallic_map):
            raise FileNotFoundError(
                f"--metallic custom требует --metallic-map (файл не найден: {args.metallic_map})"
            )
        import cv2
        arr = np.array(Image.open(args.metallic_map).convert("L")).astype(np.float32) / 255.0
        if arr.shape[:2] != (h, w):
            arr = cv2.resize(arr, (w, h), interpolation=cv2.INTER_LANCZOS4)
        metallic_custom = arr
        logger.log(f"📂 Metallic map: {args.metallic_map} → resize {w}×{h}")

    # ─── Roughness mode ───
    roughness_mode = args.roughness or ("procedural")
    roughness_custom = None
    if roughness_mode == "custom":
        if not args.roughness_map or not os.path.isfile(args.roughness_map):
            raise FileNotFoundError(
                f"--roughness custom требует --roughness-map (файл не найден: {args.roughness_map})"
            )
        import cv2
        arr = np.array(Image.open(args.roughness_map).convert("L")).astype(np.float32) / 255.0
        if arr.shape[:2] != (h, w):
            arr = cv2.resize(arr, (w, h), interpolation=cv2.INTER_LANCZOS4)
        roughness_custom = arr
        logger.log(f"📂 Roughness map: {args.roughness_map} → resize {w}×{h}")

    # ─── Генерация PBR ───
    logger.progress(25, "pbr")
    logger.log("🎨 Генерация PBR-карт...")
    result = generate_all_pbr(
        albedo,
        height_blur=height_blur,
        normal_strength=normal_strength,
        normal_smooth=normal_smooth,
        normal_clamp=3.0,
        normal_high_pass=normal_high_pass,
        normal_threshold=normal_threshold,
        ao_radius=ao_radius,
        ao_intensity=ao_intensity,
        rough_base=rough_base,
        rough_variation=rough_var,
        rough_detail=rough_detail,
        metallic_mode=metallic_mode,
        metallic_custom=metallic_custom,
        roughness_mode=roughness_mode,
        roughness_custom=roughness_custom,
    )

    # ─── Битность ───
    bit_per_map = dict(DEFAULT_BIT_DEPTH)
    if args.bit_8:
        for k in args.bit_8.split(","):
            k = k.strip().lower()
            if k:
                bit_per_map[k] = 8
    if args.bit_16:
        for k in args.bit_16.split(","):
            k = k.strip().lower()
            if k:
                bit_per_map[k] = 16

    # ─── Сохранение карт ───
    total = len(maps_requested)
    for i, key in enumerate(maps_requested, 1):
        if key not in result:
            logger.log(f"   ⚠ Карта '{key}' отсутствует в результате — пропуск")
            continue
        arr = result[key]
        bd = bit_per_map.get(key, 8)
        path = os.path.join(args.output, f"{base_name}_{key}.png")
        save_pbr_map(arr, path, bd)
        out_files[key] = path
        logger.log(f"   💾 {key} ({bd}-bit): {path}")
        logger.progress(25 + int(50 * i / max(total, 1)), f"save_{key}")

    # ─── Engine-упаковка ───
    if args.engine:
        logger.progress(80, "engine")
        logger.log(f"🎮 Упаковка под {args.engine} / {args.normal_format}")
        packed = pack_for_engine(result, args.engine, args.normal_format)
        if "packed" in packed:
            eng_suffix = f"_{args.engine}_{'dx' if args.normal_format == 'directx' else 'gl'}"
            packed_name = {
                "unity_hdrp": f"{base_name}{eng_suffix}_MaskMap.png",
                "unity_urp":  f"{base_name}{eng_suffix}_MetallicSmoothness.png",
                "unreal":     f"{base_name}{eng_suffix}_ORM.png",
                "godot":      f"{base_name}{eng_suffix}_ORM.png",
            }.get(args.engine, f"{base_name}{eng_suffix}_packed.png")
            packed_path = os.path.join(args.output, packed_name)
            save_engine_map(packed["packed"], packed_path, 8)
            out_files["packed"] = packed_path
            logger.log(f"   💾 packed: {packed_path}")
        if "normal" in packed:
            npath = os.path.join(args.output, f"{base_name}_normal_packed.png")
            save_engine_map(packed["normal"], npath, bit_per_map.get("normal", 16))
            out_files["normal_packed"] = npath
            logger.log(f"   💾 normal (flipped): {npath}")

    logger.progress(100, "done")

    return {
        "ok": True,
        "input": os.path.abspath(args.input),
        "output_dir": os.path.abspath(args.output),
        "preset": preset_key,
        "maps": out_files,
        "params": {
            "height_blur": height_blur,
            "normal_strength": normal_strength,
            "normal_smooth": normal_smooth,
            "normal_high_pass": normal_high_pass,
            "normal_threshold": normal_threshold,
            "ao_radius": ao_radius,
            "ao_intensity": ao_intensity,
            "rough_base": rough_base,
            "rough_var": rough_var,
            "rough_detail": rough_detail,
            "metallic_mode": metallic_mode,
            "roughness_mode": roughness_mode,
        },
        "elapsed_sec": round(time.time() - t_start, 3),
        "log": logger.lines,
    }


# ═══════════════════════════════════════════════════════════
#  MAIN
# ═══════════════════════════════════════════════════════════
def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    logger = Logger(
        silent=args.silent,
        json_mode=args.json_stdout,
    )

    report = None
    exit_code = 0

    try:
        report = run(args, logger)
    except FileNotFoundError as e:
        report = {"ok": False, "error": "file_not_found", "message": str(e)}
        logger.log(f"❌ {e}")
        exit_code = 1
    except ValueError as e:
        report = {"ok": False, "error": "bad_args", "message": str(e)}
        logger.log(f"❌ {e}")
        exit_code = 2
    except OSError as e:
        # Длинные пути Windows, отсутствие прав, нет места на диске
        report = {
            "ok": False,
            "error": "os_error",
            "message": f"{type(e).__name__}: {e}",
            "hint": "Check path length (max 260 chars on Windows without long path support), "
                    "disk space, and file permissions.",
        }
        logger.log(f"❌ OS error: {e}")
        if not args.silent and not args.json_stdout:
            traceback.print_exc()
        exit_code = 1
    except Exception as e:
        report = {
            "ok": False,
            "error": "runtime",
            "message": f"{type(e).__name__}: {e}",
            "traceback": traceback.format_exc(),
        }
        logger.log(f"❌ {type(e).__name__}: {e}")
        if not args.silent and not args.json_stdout:
            traceback.print_exc()
        exit_code = 1
        logger.log(f"❌ {type(e).__name__}: {e}")
        if not args.silent and not args.json_stdout:
            traceback.print_exc()
        exit_code = 1

    # ─── JSON-отчёт ───
    report["cli_version"] = CLI_VERSION
    report["args"] = vars(args)

    if args.json_report:
        try:
            with open(args.json_report, "w", encoding="utf-8") as f:
                json.dump(report, f, ensure_ascii=False, indent=2)
        except Exception as e:
            if not args.silent:
                print(f"⚠ Не удалось записать отчёт: {e}", file=sys.stderr)

    if args.json_stdout:
        print(json.dumps(report, ensure_ascii=False))

    return exit_code


if __name__ == "__main__":
    sys.exit(main())