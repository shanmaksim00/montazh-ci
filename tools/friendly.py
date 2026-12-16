# -*- coding: utf-8 -*-
"""
friendly.py — понятные сообщения об ошибках для всех скриптов монтажёра.

Правило: что случилось + что делать (точная команда) + ненулевой код выхода, без «простыней» traceback.
Хочешь увидеть подробности (для поддержки) — добавь к любой команде флаг --debug.

Коды выхода: 2 — не так запущено / нет программы / не тот файл, 3 — в видео нет речи,
             4 — закончилось место на диске, 5 — ffmpeg упал, 1 — неожиданная ошибка, 130 — остановлено (Ctrl+C).
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import traceback
from pathlib import Path

# Консоль Windows по умолчанию не в UTF-8 (cp866/cp1252) — эмодзи и «❌» роняли скрипт с UnicodeEncodeError.
import sys
if sys.platform == "win32":
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

DEBUG = "--debug" in sys.argv[1:]

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts", ".m2ts", ".mpg", ".mpeg", ".wmv", ".flv", ".3gp"}


class UserError(Exception):
    """Ожидаемая проблема: понятно что случилось и как лечить."""

    def __init__(self, what: str, fix: str = "", code: int = 2):
        super().__init__(what)
        self.what, self.fix, self.code = what, fix, code


def die(what: str, fix: str = "", code: int = 2):
    raise UserError(what, fix, code)


def os_kind() -> str:
    if sys.platform == "darwin":
        return "mac"
    if sys.platform.startswith("win"):
        return "win"
    return "linux"


def esc_filter_path(p) -> str:
    """Путь к файлу как значение опции фильтра ffmpeg (subtitles=filename=..., fontsdir=...) — БЕЗ внешних кавычек.

    Строка фильтра разбирается дважды: сначала как граф (спецсимволы \\ ' [ ] , ;), потом как опции фильтра
    (спецсимволы \\ : '). Внутри одинарных кавычек \\' не работает как экранирование апострофа, поэтому
    кавычки не ставим и экранируем оба уровня по очереди, от внутреннего к внешнему. Проверено на ffmpeg 9.1:
    пробелы, двоеточие, запятая, апостроф, [ ], ;, кириллица. На Windows обратные слеши заменяются на прямые,
    а двоеточие диска C: экранируется.
    """
    bs = chr(92)
    s = str(p).replace(bs, "/")
    for chars in (bs + ":'", bs + "'[],;"):   # уровень опций, затем уровень графа
        s = "".join((bs + c) if c in chars else c for c in s)
    return s


def py() -> str:
    return "python" if os_kind() == "win" else "python3"


def pip_cmd(pkg: str) -> str:
    return f"{Path(sys.executable).name} -m pip install {pkg}"


PY312_HINT = "монтажёр работает на Python 3.12. Поставь его: brew install python@3.12, потом создай окружение через него"


def on_py312() -> bool:
    return sys.version_info[:2] == (3, 12)


def py312_or(ok_text: str) -> str:
    """На Python 3.12 — обычная подсказка про pip. На любой другой версии (например, 3.15, где нет нужных колёс и версий)
    pip-команда ведёт в тупик, поэтому отправляем ставить Python 3.12."""
    return ok_text if on_py312() else PY312_HINT


INSTALL_FFMPEG = {
    "mac": "brew install ffmpeg",
    "win": "winget install Gyan.FFmpeg   (потом закрой и снова открой терминал)",
    "linux": "sudo apt install ffmpeg",
}


def ffmpeg_missing(name: str = "ffmpeg"):
    die(f"Не нашёл программу «{name}»" + (" (она ставится вместе с ffmpeg)" if name == "ffprobe" else "") + " — без неё видео не обработать.",
        f"Поставь: {INSTALL_FFMPEG[os_kind()]}\n   Потом проверь всё сразу: {py()} check_setup.py", 2)


def tool_missing(name: str):
    if name in ("ffmpeg", "ffprobe"):
        ffmpeg_missing(name)
    if name == "auto-editor":
        die("Не нашёл auto-editor — им монтажёр режет паузы.",
            py312_or(f"Поставь: {pip_cmd('auto-editor==31.12.0')}") + "\n   Если ставил в виртуальное окружение — запускай через run.sh (Mac) / run.bat (Windows)", 2)
    die(f"Не нашёл программу «{name}».", f"Запусти {py()} check_setup.py — он подскажет, что поставить.", 2)


def whisper_missing():
    die("Не стоит faster-whisper — им монтажёр расшифровывает речь.",
        py312_or(f"Поставь: {pip_cmd('faster-whisper==1.2.1')}   (и если жалуется на metadata_errors: {pip_cmd(chr(34) + 'av>=14,<16' + chr(34))})"), 2)


def file_checks(path: Path, what: str = "видео") -> None:
    """Файл есть, это файл, читается."""
    if not path.exists():
        near = ""
        try:
            sib = [p.name for p in path.parent.iterdir() if p.suffix.lower() in VIDEO_EXT][:5]
            if sib:
                near = "\n   В этой папке есть: " + ", ".join(sib)
        except Exception:
            pass
        die(f"Не нашёл {what}: {path}",
            "Проверь путь и имя. Путь с пробелами бери в кавычки, а проще — перетащи файл в терминал мышкой." + near, 2)
    if path.is_dir():
        die(f"Это папка, а нужен файл ({what}): {path}", "Укажи сам файл, например: " + str(path / "ролик.mp4"), 2)
    if not os.access(path, os.R_OK):
        die(f"Нет доступа на чтение: {path}", "Проверь права на файл (на Mac: Системные настройки → Конфиденциальность → Доступ к файлам и папкам).", 2)


def unsupported_video(path: Path, detail: str = ""):
    ext = path.suffix.lower()
    note = "" if ext in VIDEO_EXT else f" Расширение «{ext or 'нет'}» не похоже на видео."
    die(f"Не получилось прочитать {path.name} как видео.{note} Файл может быть повреждён или не дозагружен.",
        "Открой его в плеере. Если играет — пересохрани: ffmpeg -i \"" + path.name + "\" -c:v libx264 -c:a aac fixed.mp4\n"
        "   и запусти монтажёра на fixed.mp4. Подходят: mp4, mov, m4v, mkv, webm, avi.", 2)


def check_disk(where: Path, need_bytes: int, what: str = "работы") -> None:
    try:
        probe_dir = where if where.exists() else where.parent
        free = shutil.disk_usage(probe_dir).free
    except Exception:
        return
    if free < need_bytes:
        gb = lambda b: f"{b / 1e9:.1f}".replace(".", ",")
        die(f"Мало места на диске для {what}: свободно {gb(free)} ГБ, нужно хотя бы {gb(need_bytes)} ГБ.",
            "Освободи место (корзина, «Загрузки») или удали старые папки *_work рядом с роликами: "
            f"{'rmdir /s /q' if os_kind() == 'win' else 'rm -rf'} <имя>_work   (или запускай с флагом --clean).", 4)


def explain_ffmpeg(stderr: str, out_path: Path | None = None):
    """Сопоставляет текст ошибки ffmpeg/auto-editor с понятным объяснением. Если не узнали — вернёт None."""
    t = stderr or ""
    low = t.lower()
    if "timeline is empty" in low:
        die("Во всём ролике нет звука громче порога тишины — резать паузы не по чему.",
            "Проверь, что на съёмке был включён микрофон. Если звук просто тихий: в config.ini (блок [silence]) поставь threshold = -45dB. "
            "Или собери без резки пауз: --no-silence", 3)
    if "unknown option: --smooth" in low or "unrecognized arguments: --smooth" in low:
        die("Твоя версия auto-editor не знает флаг --smooth.",
            "Обнови монтажёр до свежей версии из архива курса — она сама не передаёт --smooth, если его нет.\n"
            "   На Intel-маках ставится старая версия автоматики резки (auto-editor 29.3.1): склейки чуть грубее. Лечится увеличением margin: в config.ini (блок [silence]) поставь margin = 0.25s,0.3s вместо 0.15s,0.2s.", 2)
    if "no space left" in low or "disk quota" in low or "не хватает места" in low:
        die("Закончилось место на диске во время рендера.",
            "Освободи место и запусти ещё раз. Рабочие папки *_work можно удалить: rm -rf <имя>_work (Windows: rmdir /s /q <имя>_work)", 4)
    if "no such filter: 'subtitles'" in low or "no such filter: 'ass'" in low or "no such filter: \"subtitles\"" in low:
        die("Твой ffmpeg собран без libass — он не умеет вшивать субтитры.",
            "Mac: brew reinstall ffmpeg   |   Windows: возьми сборку «full» (gyan.dev) или winget install Gyan.FFmpeg   |   Linux: sudo apt install ffmpeg\n"
            "   Проверка: ffmpeg -filters | grep subtitles.  Без субтитров можно собрать так: --no-subs", 5)
    if "unknown encoder 'libx264'" in low:
        die("В твоём ffmpeg нет кодека libx264, видео не собрать.",
            "Mac: brew reinstall ffmpeg   |   Windows: winget install Gyan.FFmpeg   |   Linux: sudo apt install ffmpeg", 5)
    if "moov atom not found" in low or "invalid data found when processing input" in low or "could not find codec parameters" in low:
        die("Файл повреждён или это не видео (ffmpeg не смог его прочитать).",
            "Проверь, что файл целиком скопировался/скачался и открывается в плеере. Если съёмка оборвалась — пересними или пересохрани файл.", 2)
    if "permission denied" in low or "operation not permitted" in low:
        tgt = f" ({out_path})" if out_path else ""
        die(f"Нет прав записать результат{tgt}.",
            "Сохрани в другую папку: добавь -o ~/Desktop/готово.mp4   (Windows: -o %USERPROFILE%\\Desktop\\готово.mp4)", 2)
    if "does not contain any stream" in low or "stream map" in low and "matches no streams" in low:
        die("В файле нет нужной дорожки (видео или звука).", "Проверь файл в плеере: нужен ролик со звуком и картинкой.", 2)
    if "fontconfig" in low and "cannot load default config" in low:
        die("ffmpeg не нашёл настройки шрифтов (fontconfig).", "Укажи папку со шрифтами: --fonts-dir tools/fonts   (по умолчанию шрифт Inter Black лежит там).", 5)
    return None


def ffmpeg_failed(stderr: str, out_path: Path | None = None, title: str = "ffmpeg завершился с ошибкой"):
    explain_ffmpeg(stderr, out_path)
    tail = "\n".join((stderr or "").strip().splitlines()[-6:])
    die(f"{title}.",
        "Скопируй последние строки и пришли в поддержку (или запусти ещё раз с --debug):\n   " + tail.replace("\n", "\n   "), 5)




def apple_silicon_slow_hint(model_name: str = "small") -> str:
    """Подсказка для Apple Silicon, если расшифровка идёт медленно. Пустая строка на других компьютерах.

    Почему не «--device mps»: монтажёр расшифровывает через faster-whisper (CTranslate2), а он на Mac считает
    только на процессоре — устройства mps у него нет (device=mps падает: «This CTranslate2 package was not
    compiled with MPS support»). Параметра --device у montage.py и transcribe.py тоже нет.
    Ускорить можно моделью поменьше (--model base / tiny) — compute_type и так int8.
    """
    import platform
    if not (sys.platform == "darwin" and platform.machine() == "arm64"):
        return ""
    if model_name in ("tiny", "tiny.en", "base", "base.en"):
        return ""
    return ("   если расшифровка на Apple Silicon идёт медленно: она считается на процессоре "
            "(видеочип Mac тут не используется) — возьми модель поменьше: --model base")


def explain_whisper(e: BaseException, model_name: str = "small", lang: str = "ru"):
    """Превращает ошибку faster-whisper в понятное сообщение (всегда бросает UserError)."""
    msg = str(e)
    low = msg.lower()
    if "metadata_errors" in low:
        die("Не сочетаются версии библиотек: слишком новый PyAV (av) для faster-whisper.",
            py312_or(f"Лечится одной командой: {pip_cmd(chr(34) + 'av>=14,<16' + chr(34))}") + f"\n   Потом проверь: {py()} check_setup.py", 2)
    if isinstance(e, MemoryError) or "out of memory" in low:
        die("Не хватило памяти для модели распознавания.", f"Возьми модель полегче: --model base (сейчас {model_name}) или --model tiny.", 2)
    if getattr(e, "errno", None) == 28 or "no space left" in low:
        die("Закончилось место на диске при скачивании или работе модели.", "Освободи место (модель small ≈ 500 МБ) и запусти ещё раз.", 4)
    if any(k in low for k in ("connect", "huggingface", "offline", "timed out", "resolve", "max retries", "couldn't find", "cannot find the requested files", "localentrynotfound")):
        die(f"Не скачалась модель распознавания «{model_name}»: при первом запуске нужен интернет.",
            "Проверь интернет или VPN и запусти ту же команду ещё раз. Модель полегче скачается быстрее: --model base", 2)
    if "invalid model size" in low or "expected one of" in low:
        die(f"Нет такой модели: «{model_name}».", "Допустимо: tiny, base, small, medium, large-v3. Пример: --model small", 2)
    if "language" in low and ("not" in low or "invalid" in low or "unsupported" in low):
        die(f"Не знаю язык «{lang}».", "Пиши код языка: ru, en, de, es ... или auto (определить самому). Пример: --lang ru", 2)
    if "does not contain any stream" in low or "no audio" in low or "no such stream" in low:
        die("В файле нет звука, расшифровывать нечего.", "Проверь, что на съёмке был включён микрофон, и что файл открывается в плеере.", 2)
    if "invalid data" in low or "moov atom" in low or "avformat" in low or "invalidargument" in low:
        die("Не получилось прочитать файл как видео или аудио (повреждён или неподдерживаемый формат).",
            "Пересохрани: ffmpeg -i исходный_файл -c:v libx264 -c:a aac fixed.mp4 — и запусти на fixed.mp4.", 2)
    die(f"Расшифровка речи не получилась ({type(e).__name__}: {msg[:140]}).",
        "Попробуй модель попроще: --model base. Не помогло — запусти с --debug и пришли вывод в поддержку.", 1)


# ---------------------------------------------------------------- флаги
class RuParser(argparse.ArgumentParser):
    """argparse с русскими сообщениями. Код выхода 2."""

    def error(self, message: str):  # type: ignore[override]
        msg = message
        fix = f"Посмотри все параметры: {py()} {self.prog} --help"
        m = re.match(r"unrecognized arguments: (.*)", message)
        if m:
            msg = f"Не знаю такой параметр: {m.group(1)}"
            fix = (f"Проверь написание (двойное тире, без пробелов внутри) и посмотри список: {py()} {self.prog} --help")
        m = re.match(r"argument (.*?): invalid choice: '?(.*?)'? \(choose from (.*)\)", message)
        if m:
            msg = f"У параметра {m.group(1).split('/')[-1]} нет значения «{m.group(2)}»"
            fix = f"Допустимо: {m.group(3).replace(chr(39), '')}"
        m = re.match(r"argument (.*?): expected one argument", message)
        if m:
            msg = f"После {m.group(1).split('/')[-1]} нужно написать значение"
            fix = f"Пример: {m.group(1).split('/')[-1]} значение   (текст с пробелами — в кавычках)"
        m = re.match(r"argument (.*?): invalid (int|float) value: '?(.*?)'?$", message)
        if m:
            msg = f"У параметра {m.group(1).split('/')[-1]} должно быть число, а написано «{m.group(3)}»"
            fix = "Пиши число цифрами, дробное — через точку: 0.08"
        if "the following arguments are required" in message:
            msg = "Не указан файл: " + message.split(":", 1)[1].strip()
            fix = f"Пример: {py()} {self.prog} мой_ролик.mp4"
        raise UserError(msg, fix, 2)


# ---------------------------------------------------------------- запуск
def report(e: UserError) -> None:
    print("\n❌ " + e.what, file=sys.stderr)
    if e.fix:
        print("   Что делать: " + e.fix, file=sys.stderr)
    if not DEBUG:
        print("   (подробности для поддержки: добавь --debug)", file=sys.stderr)
    sys.stderr.flush()


def unexpected(e: BaseException) -> None:
    print(f"\n❌ Неожиданная ошибка: {type(e).__name__}: {str(e)[:200]}", file=sys.stderr)
    print("   Что делать: запусти ту же команду ещё раз с флагом --debug и пришли вывод в поддержку.", file=sys.stderr)
    print(f"   Для проверки окружения: {py()} check_setup.py", file=sys.stderr)
    sys.stderr.flush()


def handle(e: BaseException) -> int:
    if isinstance(e, UserError):
        report(e)
        if DEBUG:
            traceback.print_exception(type(e), e, e.__traceback__)
        return e.code
    if isinstance(e, KeyboardInterrupt):
        print("\nОстановлено (Ctrl+C). Рабочие файлы остались в папке *_work.", file=sys.stderr)
        return 130
    if isinstance(e, BrokenPipeError):
        return 0
    if isinstance(e, OSError) and getattr(e, "errno", None) == 28:
        report(UserError("Закончилось место на диске.", "Освободи место и запусти ещё раз.", 4))
        return 4
    if isinstance(e, PermissionError):
        report(UserError(f"Нет прав на файл или папку: {getattr(e, 'filename', '')}",
                         "Проверь права или сохрани результат в другую папку (-o путь/готово.mp4).", 2))
        return 2
    if DEBUG:
        traceback.print_exception(type(e), e, e.__traceback__)
    else:
        unexpected(e)
    return 1


def run_main(fn) -> None:
    """Обёртка: main() без traceback для пользователя."""
    try:
        fn()
    except SystemExit:
        raise
    except BaseException as e:  # noqa: BLE001
        code = handle(e)
        sys.stdout.flush()
        sys.exit(code)


def install_hook() -> None:
    """Для скриптов без main(): необработанная ошибка печатается по-человечески."""
    def hook(tp, val, tb):
        code = handle(val)
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)
    sys.excepthook = hook
