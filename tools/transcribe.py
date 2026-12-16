#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Мини-версия для урока 3: только расшифровка. Печатает слова с таймкодами и сохраняет .srt и .txt.
    python transcribe.py ролик.mp4
    python transcribe.py ролик.mp4 --model medium --lang ru
"""
import sys
from pathlib import Path

# Консоль Windows по умолчанию не в UTF-8 (cp866/cp1252) — эмодзи и «❌» роняли скрипт с UnicodeEncodeError.
import sys
if sys.platform == "win32":
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

import friendly

friendly.install_hook()       # понятные ошибки вместо traceback (подробности: --debug)

try:
    from faster_whisper import WhisperModel
except ImportError:
    friendly.whisper_missing()

ap = friendly.RuParser(prog="transcribe.py")
ap.add_argument("media", help="видео или аудио")
ap.add_argument("--model", default="small", help="tiny / base / small / medium / large-v3")
ap.add_argument("--lang", default="ru", help="ru, en, ... или auto")
ap.add_argument("--debug", action="store_true", help="показывать технические подробности ошибок")
a = ap.parse_args()
friendly.DEBUG = friendly.DEBUG or a.debug
friendly.file_checks(Path(a.media).expanduser(), "видео или аудио")


def srt_time(x):
    ms = int(round(x * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


base = Path(a.media).expanduser().with_suffix("")
srt, txt = [], []
_hint = friendly.apple_silicon_slow_hint(a.model)
if _hint:
    print(_hint.strip(), file=sys.stderr)
try:
    model = WhisperModel(a.model, device="auto", compute_type="int8")
    segments, info = model.transcribe(str(Path(a.media).expanduser()), language=None if a.lang == "auto" else a.lang,
                                      word_timestamps=True, vad_filter=True)
    for i, seg in enumerate(segments, 1):
        print(f"[{seg.start:6.2f} -> {seg.end:6.2f}] {seg.text.strip()}")
        for w in seg.words or []:
            print(f"      {w.start:6.2f}  {w.word.strip()}")
        srt.append(f"{i}\n{srt_time(seg.start)} --> {srt_time(seg.end)}\n{seg.text.strip()}\n")
        txt.append(seg.text.strip())
except friendly.UserError:
    raise
except Exception as e:  # noqa: BLE001
    friendly.explain_whisper(e, a.model, a.lang)
if not txt:
    friendly.die("В файле не нашлось речи — расшифровывать нечего.",
                 "Проверь, что голос слышно и язык указан верно (--lang auto или --lang en).", 3)
try:
    Path(str(base) + ".srt").write_text("\n".join(srt), encoding="utf-8")
    Path(str(base) + ".txt").write_text("\n".join(txt), encoding="utf-8")
except OSError as e:
    if e.errno == 28:
        friendly.die("Закончилось место на диске, результат не сохранился.", "Освободи место и запусти ещё раз.", 4)
    friendly.die(f"Не получилось сохранить результат рядом с файлом: {e.strerror or e}", "Положи файл в папку, куда можно писать (например, на Рабочий стол).", 2)
print("\nСохранено:", str(base) + ".srt", "и", str(base) + ".txt")
