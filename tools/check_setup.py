#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Проверка: всё ли стоит для ИИ-монтажёра. Запусти: python check_setup.py

Пункты: Python (нужен ровно 3.12), ffmpeg, libass, ffprobe, auto-editor, faster-whisper, PyAV.
auto-editor — жёлтое предупреждение, а не ошибка: без него монтажёр режет паузы сам (встроенный резчик ffmpeg).
"""
import platform
import shutil
import subprocess
import sys
from pathlib import Path

try:
    import friendly
    friendly.install_hook()
except ImportError:
    pass

# Консоль Windows по умолчанию не в UTF-8 (cp866/cp1252) — эмодзи и «❌» роняли скрипт с UnicodeEncodeError.
import sys
if sys.platform == "win32":
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

ok_all = True
warned = False
IS_WIN = sys.platform == "win32"
IS_INTEL_MAC = sys.platform == "darwin" and platform.machine() == "x86_64"
PY_HINT = ("поставь 3.12: Mac — brew install python@3.12, Windows — winget install Python.Python.3.12; "
           "потом запусти установщик ещё раз (install_mac.sh / install_windows.ps1)")


def check(name, ok, hint=""):
    global ok_all
    print(("✅ " if ok else "❌ ") + name + ("" if ok else "\n     -> " + hint))
    ok_all = ok_all and ok


def warn(name, hint=""):
    global warned
    warned = True
    print("⚠️  " + name + ("\n     -> " + hint if hint else ""))


def tool(name):
    exe = name + (".exe" if IS_WIN else "")
    cand = Path(sys.executable).parent / exe
    return str(cand) if cand.exists() else shutil.which(name)


def version(cmd):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        return (p.stdout or p.stderr).strip().splitlines()[0]
    except Exception:
        return ""


plat = "Windows" if IS_WIN else ("macOS Apple Silicon" if sys.platform == "darwin" and platform.machine() == "arm64"
                                 else ("macOS Intel" if IS_INTEL_MAC else sys.platform))
print(f"Платформа: {plat} ({platform.machine()})")
if IS_WIN:
    print(f"Папка Python: {sys.executable}")

v = sys.version_info
if v[:2] == (3, 12):
    check(f"Python {sys.version.split()[0]} (нужен 3.12)", True)
elif v[:2] > (3, 12):
    check(f"Python {sys.version.split()[0]} — слишком новый, нужен 3.12", False, PY_HINT)
else:
    check(f"Python {sys.version.split()[0]} — нужен 3.12", False, PY_HINT)

ff = tool("ffmpeg")
check("ffmpeg: " + (version([ff, "-version"])[:40] if ff else "нет"), bool(ff),
      "Mac: brew install ffmpeg | Windows: winget install Gyan.FFmpeg (и перезапусти терминал)")
if ff:
    out = subprocess.run([ff, "-hide_banner", "-filters"], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    if IS_WIN:
        libass_hint = ("Windows: winget ставит Gyan.FFmpeg (сборка full, в ней есть libass). Выполни: winget install -e --id Gyan.FFmpeg --force, "
                       "потом закрой и открой терминал. Если ffmpeg взят из другого места — замени его сборкой с gyan.dev")
    elif sys.platform == "darwin":
        libass_hint = ("Mac: обычный brew ffmpeg собран без libass. Запусти установщик ещё раз: bash install_mac.sh — он сам положит ffmpeg с libass "
                       "в окружение курса (~/montazhnik/.venv/bin). И запускай проверку из окружения: python check_setup.py после source .venv/bin/activate")
    else:
        libass_hint = "Поставь ffmpeg с libass (Linux: sudo apt install ffmpeg)"
    check("ffmpeg умеет вшивать субтитры (libass): " + ff, " subtitles " in out, libass_hint)

check("ffprobe", bool(tool("ffprobe")), "ставится вместе с ffmpeg")

ae = tool("auto-editor")
if ae:
    aev = version([ae, "--version"])
    check("auto-editor: " + (aev or "есть"), True)
    if IS_INTEL_MAC and aev.startswith("29"):
        print("     На Intel-маке это старая версия: склейки чуть грубее. Если на стыках режутся слова — "
              "увеличь margin в config.ini [silence]: margin = 0.25s,0.3s.")
else:
    warn("auto-editor: нет — монтажёр будет резать паузы сам, медленнее",
         "Это не ошибка, монтаж работает. Чтобы вернуть auto-editor: pip install -r requirements.txt")

try:
    import faster_whisper
    check("faster-whisper " + faster_whisper.__version__, True)
except Exception as e:
    check("faster-whisper", False, "pip install faster-whisper==1.2.1  (" + str(e)[:60] + ")")

try:
    import av
    major = int(av.__version__.split(".")[0])
    check("PyAV " + av.__version__ + " (нужно 14–15)", 14 <= major < 16,
          'pip install "av>=14,<16"  — иначе whisper падает с ошибкой metadata_errors')
except Exception as e:
    check("PyAV", False, 'pip install "av>=14,<16"')

if not ok_all:
    print("\nИсправь красные пункты и запусти проверку ещё раз. Если что-то красное — пришли скриншот, не выдумывай.")
elif warned:
    print("\nВсё готово (жёлтый пункт не мешает монтажу). Поехали: python montage.py видео.mp4")
else:
    print("\nВсё готово. Поехали: python montage.py видео.mp4")
sys.exit(0 if ok_all else 1)
