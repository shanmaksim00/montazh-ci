#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Накладывает вставки (мемы, ИИ-клипы, картинки) на готовый вертикальный рилс. Урок 6.

    python inserts.py reel.mp4 inserts.json -o reel_with_inserts.mp4

inserts.json — список вставок:
[
  {"file": "meme1.mp4",  "start": 3.0, "end": 5.0, "mode": "full"},
  {"file": "screen.png", "start": 8.5, "end": 11.0, "mode": "pip", "y": 380},
  {"file": "logo.png",   "start": 0.0, "end": 30.0, "mode": "corner"}
]
mode:  full   — на весь экран (вставка закрывает говорящего)
       pip    — по центру, ширина 900 px, по вертикали на y (по умолчанию 300)
       corner — маленький значок справа сверху (ширина 220 px)
Необязательные поля: "width" (ширина pip, по умолчанию 900), "audio": true (взять звук вставки — он будет тише голоса минимум на 18 дБ).
Остальные поля (id, note) игнорируются. По умолчанию звук вставок не используется — остаётся твой голос.
План можно сделать автоматически: python make_inserts.py reel_work/words.json --video reel.mp4
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import friendly

friendly.install_hook()       # понятные ошибки вместо traceback (подробности: --debug)

IMG = {".png", ".jpg", ".jpeg", ".webp"}

def mean_volume(path, seconds=None, skip_video=False):
    """Средняя громкость дорожки в дБ (ffmpeg volumedetect) или None."""
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path)]
    if seconds:
        cmd += ["-t", f"{seconds:.2f}"]
    cmd += ["-vn", "-af", "volumedetect", "-f", "null", "-"]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    import re as _re
    m = _re.search(r"mean_volume:\s*(-?[\d.]+|-inf)\s*dB", r.stderr)
    try:
        return float(m.group(1)) if m else None
    except ValueError:
        return None


def has_audio(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return bool(r.stdout.strip())


ap = friendly.RuParser(prog="inserts.py")
ap.add_argument("video", help="готовый вертикальный ролик")
ap.add_argument("plan", help="inserts.json (его можно сделать командой make_inserts.py)")
ap.add_argument("-o", "--output")
ap.add_argument("--debug", action="store_true", help="показывать технические подробности ошибок")
a = ap.parse_args()
friendly.DEBUG = friendly.DEBUG or a.debug

if not shutil.which("ffmpeg"):
    friendly.tool_missing("ffmpeg")
friendly.file_checks(Path(a.video).expanduser(), "видео")
friendly.file_checks(Path(a.plan).expanduser(), "план вставок (inserts.json)")
video = Path(a.video).expanduser().resolve()
try:
    plan = json.loads(Path(a.plan).expanduser().read_text(encoding="utf-8"))
except ValueError as e:
    friendly.die(f"inserts.json не читается как JSON: {str(e)[:100]}.",
                 "Скорее всего, после ручной правки потерялась запятая или скобка. Проверь файл на jsonlint.com или создай план заново: python make_inserts.py", 2)
if not isinstance(plan, list):
    friendly.die("inserts.json должен быть списком вставок: [ {...}, {...} ].", "Образец — в начале файла inserts.py.", 2)
if not plan:
    print("В плане нет вставок — накладывать нечего, ролик не меняю.")
    sys.exit(0)
out = Path(a.output).resolve() if a.output else video.with_name(video.stem + "_ins.mp4")
base_dir = Path(a.plan).resolve().parent

cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(video)]
fc = []
last = "[0:v]"
aud = []
voice_mean = None
for i, it in enumerate(plan, 1):
    if not isinstance(it, dict) or not all(k in it for k in ("file", "start", "end")):
        friendly.die(f"Вставка №{i} в плане написана не по образцу: нужны поля file, start, end.", "Исправь или удали эту строку в inserts.json.", 2)
    f = Path(it["file"])
    if not f.is_absolute():
        f = base_dir / f
    if not f.exists():
        friendly.die(f"Нет файла вставки: {f}", "Положи файл рядом с inserts.json (или впиши полный путь) либо удали эту строку из плана.", 2)
    try:
        s, e = float(it["start"]), float(it["end"])
    except (TypeError, ValueError):
        friendly.die(f"У вставки {f.name} время начала или конца — не число.", "Пиши секунды числом: \"start\": 3.0, \"end\": 4.2", 2)
    if e <= s:
        friendly.die(f"У вставки {f.name} конец раньше начала.", "Проверь start и end в inserts.json: конец должен быть больше начала.", 2)
    mode = it.get("mode", "pip")
    if f.suffix.lower() in IMG:
        cmd += ["-loop", "1", "-t", f"{e - s:.3f}", "-i", str(f)]
    else:
        cmd += ["-t", f"{e - s:.3f}", "-i", str(f)]
    if mode == "full":
        sc = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"
        pos = "0:0"
    elif mode == "corner":
        sc = "scale=220:-2"
        pos = "W-w-50:90"
    else:
        try:
            pw = max(100, min(1080, int(it.get('width', 900))))
        except (TypeError, ValueError):
            pw = 900
        sc = f"scale={pw}:-2"
        pos = f"(W-w)/2:{int(it.get('y', 300))}"
    fc.append(f"[{i}:v]{sc},format=yuva420p,setpts=PTS-STARTPTS+{s:.3f}/TB[i{i}]")
    fc.append(f"{last}[i{i}]overlay={pos}:enable='between(t,{s:.3f},{e:.3f})':eof_action=pass[v{i}]")
    last = f"[v{i}]"
    if it.get("audio") is True and f.suffix.lower() not in IMG and has_audio(f):
        if voice_mean is None:
            voice_mean = mean_volume(video, 120)
            voice_mean = -23.0 if voice_mean is None else voice_mean
        mm = mean_volume(f, e - s)
        gain = -18.0 if mm is None else min(0.0, voice_mean - 18.0 - mm)
        ms = int(s * 1000)
        fc.append(f"[{i}:a]volume={gain:.1f}dB,adelay={ms}|{ms}[a{i}]")
        aud.append(f"[a{i}]")
if aud:
    fc.append("[0:a:0]" + "".join(aud) + f"amix=inputs={len(aud) + 1}:duration=first:dropout_transition=0:normalize=0[aout]")
    amap, acodec = "[aout]", ["-c:a", "aac", "-b:a", "192k"]
else:
    amap, acodec = "0:a:0", ["-c:a", "copy"]
cmd += ["-filter_complex", ";".join(fc), "-map", last, "-map", amap, "-c:v", "libx264", "-crf", "20",
        "-preset", "medium", "-pix_fmt", "yuv420p"] + acodec + ["-movflags", "+faststart", str(out)]
p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
if p.returncode != 0:
    friendly.ffmpeg_failed(p.stderr, out, "ffmpeg не смог наложить вставки")
print("✅ Готово:", out)
