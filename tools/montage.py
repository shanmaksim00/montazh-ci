#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
montage.py — личный ИИ-монтажёр из курса «ИИ-монтаж за 1 час».

Сырое видео  ->  резка пауз (auto-editor)
             ->  (опц.) вырезание дублей-оговорок
             ->  субтитры по словам (faster-whisper)
             ->  вертикальный рендер 9:16 с «караоке»-субтитрами (ffmpeg)

Запуск:
    python montage.py мой_ролик.mp4
    python montage.py мой_ролик.mp4 --model medium --zoom 0.1 -o готово.mp4
    python montage.py мой_ролик.mp4 --preset bold-yellow          # пресет меняет только оформление субтитров
    python montage.py мой_ролик.mp4 --aspect auto               # сохранить формат исходника (например, горизонталь)

По умолчанию вертикально 1080×1920, `--aspect auto` сохраняет формат исходника. --preset меняет только оформление
субтитров, формат — никогда.
    python montage.py --help

Если что-то пошло не так, скрипт пишет по-русски, что случилось и что делать. Подробности для поддержки: флаг --debug.

Всё работает локально и бесплатно. Нужны: Python 3.10+, ffmpeg, auto-editor, faster-whisper.
"""
from __future__ import annotations

import argparse
import configparser
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import time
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
import subtitle_styles

HERE = Path(__file__).resolve().parent
KNOWN_MODELS = ["tiny", "tiny.en", "base", "base.en", "small", "small.en", "medium", "medium.en",
                "large-v1", "large-v2", "large-v3", "large", "turbo", "large-v3-turbo",
                "distil-small.en", "distil-medium.en", "distil-large-v2", "distil-large-v3"]


# ---------------------------------------------------------------- утилиты
def log(msg: str) -> None:
    print(msg, flush=True)


def step(n: int, total: int, title: str) -> None:
    log(f"\n[{n}/{total}] {title}")


def run(cmd: list[str], quiet: bool = True, what: str | None = None) -> subprocess.CompletedProcess:
    """Запускает внешнюю программу. При ошибке — понятное объяснение и ненулевой код выхода."""
    label = what or Path(cmd[0]).stem
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        friendly.tool_missing(Path(cmd[0]).name)
    except PermissionError:
        friendly.die(f"Нет прав запустить «{label}».", f"Проверь права: chmod +x {cmd[0]}", 2)
    if p.returncode != 0:
        err = (p.stderr or "") + "\n" + (p.stdout or "")
        if friendly.DEBUG:
            log("Команда: " + " ".join(f'"{c}"' if " " in c else c for c in cmd))
        friendly.ffmpeg_failed(err, None, f"Программа «{label}» завершилась с ошибкой")
    return p


def find_tool(name: str) -> str:
    """Ищем программу: сначала рядом с python (виртуальное окружение), потом в PATH."""
    cand = Path(sys.executable).parent / (name + (".exe" if os.name == "nt" else ""))
    if cand.exists():
        return str(cand)
    found = shutil.which(name)
    if not found:
        friendly.tool_missing(name)
    return found


def probe(path: Path) -> dict:
    ffprobe = find_tool("ffprobe")
    try:
        p = subprocess.run([ffprobe, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        friendly.tool_missing("ffprobe")
    if p.returncode != 0:
        friendly.explain_ffmpeg(p.stderr)
        friendly.unsupported_video(path, p.stderr)
    try:
        data = json.loads(p.stdout)
    except ValueError:
        friendly.unsupported_video(path)
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video" and s.get("width")), None)
    a = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    if v is None:
        friendly.die(f"В файле {path.name} нет видео — только звук или картинки.",
                     "Нужен ролик с картинкой и звуком (mp4, mov, mkv). Для набора картинок есть stills_to_video.sh.", 2)
    if a is None:
        friendly.die(f"В файле {path.name} нет звука — монтировать по речи не из чего.",
                     "Проверь, что на съёмке был включён микрофон. Если звук лежит отдельным файлом, склей так:\n"
                     "   ffmpeg -i видео.mp4 -i звук.wav -c:v copy -c:a aac -shortest со_звуком.mp4", 2)
    w, h = int(v["width"]), int(v["height"])
    # учитываем поворот (видео с iPhone иногда лежит «боком» в метаданных)
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(sd["rotation"])
    if "tags" in v and "rotate" in v["tags"]:
        rot = int(v["tags"]["rotate"])
    if abs(rot) in (90, 270):
        w, h = h, w
    try:
        dur = float(data["format"]["duration"])
    except (KeyError, ValueError, TypeError):
        try:
            dur = float(v.get("duration") or a.get("duration"))
        except (ValueError, TypeError):
            friendly.unsupported_video(path)
    return {"w": w, "h": h, "dur": dur}


def target_size(w: int, h: int, aspect: str = "auto") -> tuple[int, int]:
    """Размер результата. auto (только если попросили --aspect auto) = формат исходника: горизонтальное остаётся горизонтальным и
    приводится к высоте 1080 (16:9 -> 1920x1080, пропорции сохраняются; маленький исходник увеличивается),
    вертикальное -> 1080x1920, квадрат -> 1080x1080.
    '9:16' и '16:9' — принудительно, только если пользователь так попросил."""
    if aspect == "9:16":
        return 1080, 1920
    if aspect == "16:9":
        return 1920, 1080

    def ev(x: float) -> int:
        return max(2, int(round(x / 2)) * 2)

    r = w / h
    if abs(r - 1) < 0.03:
        return 1080, 1080
    if r > 1:
        return ev(1080 * r), 1080
    return 1080, 1920


def load_config(path: Path | None) -> configparser.ConfigParser:
    cp = configparser.ConfigParser(inline_comment_prefixes=("#", ";"))
    defaults = HERE / "config.ini"
    try:
        cp.read(defaults, encoding="utf-8")
        if path and path.exists() and path.resolve() != defaults.resolve():
            cp.read(path, encoding="utf-8")
    except configparser.Error as e:
        friendly.die(f"Не получилось прочитать настройки (config.ini): {str(e).splitlines()[0][:150]}",
                     "Открой файл настроек и проверь: названия разделов в [квадратных скобках], строки вида «параметр = значение». "
                     "Свой файл можно сделать заново из tools/config.ini.", 2)
    except UnicodeDecodeError:
        friendly.die("Файл настроек сохранён не в UTF-8.", "Пересохрани config.ini в кодировке UTF-8 (в блокноте: «Сохранить как» → UTF-8).", 2)
    return cp


_ae_smooth_cache: dict[str, bool] = {}


def ae_supports_smooth(ae: str) -> bool:
    """Есть ли у этого auto-editor флаг --smooth (в старых версиях, например 29.3.1 на Intel-маках, его нет). Результат кешируется."""
    if ae not in _ae_smooth_cache:
        try:
            p = subprocess.run([ae, "--help"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            _ae_smooth_cache[ae] = "--smooth" in ((p.stdout or "") + (p.stderr or ""))
        except Exception:
            _ae_smooth_cache[ae] = True      # не смогли проверить — ведём себя как раньше
    return _ae_smooth_cache[ae]


def _add_seconds(token: str, add: float) -> str:
    t = token.strip()
    m = re.fullmatch(r"([0-9]*\.?[0-9]+)\s*([a-zA-Z]*)", t)
    if not m:
        return t
    num, unit = float(m.group(1)), m.group(2)
    if unit.lower() == "ms":
        num += add * 1000
    elif unit.lower() in ("", "s", "sec"):
        num += add
    else:
        return t                              # кадры и прочие единицы не трогаем
    txt = ("%.3f" % num).rstrip("0").rstrip(".")
    return txt + unit


def add_margin(margin: str, add: float = 0.1) -> str:
    """Прибавляет add секунд к margin: одно значение «0.2s» или пара «0.1s,0.2s» (к обеим сторонам)."""
    return ",".join(_add_seconds(x, add) for x in margin.split(","))


def locate_tool(name: str) -> str | None:
    """Как find_tool, но если программы нет — вернёт None (без ошибки)."""
    cand = Path(sys.executable).parent / (name + (".exe" if os.name == "nt" else ""))
    if cand.exists():
        return str(cand)
    return shutil.which(name)


CUTTER = "auto"          # --cutter / MONTAGE_CUTTER: auto | auto-editor | ffmpeg
FALLBACK_NOTE = "auto-editor недоступен/старый — режу паузы встроенным резчиком ffmpeg"


def to_seconds(token: str, default: float) -> float:
    """«0.15s», «150ms», «0.15» -> секунды."""
    m = re.fullmatch(r"\s*([0-9]*\.?[0-9]+)\s*([a-zA-Z]*)\s*", token or "")
    if not m:
        return default
    v, unit = float(m.group(1)), m.group(2).lower()
    return v / 1000 if unit == "ms" else v


def margin_pair(margin: str) -> tuple[float, float]:
    """margin из config.ini: «0.2s» (обе стороны) или «0.15s,0.2s» (до, после) -> (до, после) в секундах."""
    parts = [p for p in margin.split(",") if p.strip()]
    if not parts:
        return 0.15, 0.2
    a = to_seconds(parts[0], 0.15)
    b = to_seconds(parts[1], a) if len(parts) > 1 else a
    return a, b


def run_capture(cmd: list[str]) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except (FileNotFoundError, PermissionError, OSError) as e:
        return 127, str(e)
    return p.returncode, (p.stderr or "") + "\n" + (p.stdout or "")


def keep_and_concat(src: Path, dst: Path, keep: list[tuple[float, float]]) -> tuple[int, str]:
    """Оставляет куски keep и склеивает их (видео и звук синхронно, trim + concat)."""
    parts = [f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[v{i}];"
             f"[0:a]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS[a{i}]" for i, (a, b) in enumerate(keep)]
    graph = ";".join(parts) + ";" + "".join(f"[v{i}][a{i}]" for i in range(len(keep))) + f"concat=n={len(keep)}:v=1:a=1[v][a]"
    script = dst.parent / (dst.stem + "_filter.txt")
    script.write_text(graph, encoding="utf-8")
    ff = find_tool("ffmpeg")
    return run_capture([ff, "-hide_banner", "-v", "error", "-i", str(src), "-filter_complex", graph,   # не -filter_complex_script: его убрали в ffmpeg 9
                        "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-y", str(dst)])


def ffmpeg_cut_silence(src: Path, dst: Path, cfg: configparser.ConfigParser, why: str) -> None:
    """Резчик пауз на ffmpeg silencedetect — запасной, если auto-editor нет или он не справился."""
    log(f"   {FALLBACK_NOTE} ({why})")
    ff = find_tool("ffmpeg")
    thr = cfg.get("silence", "threshold", fallback="-30dB").strip()
    if not thr.lower().endswith("db"):
        thr += "dB"
    mb, ma = margin_pair(add_margin(cfg.get("silence", "margin", fallback="0.15s,0.2s"), 0.1))   # +0,1 с, как без --smooth
    smooth = cfg.get("silence", "smooth", fallback="0.2s,0.1s")
    min_gap = max(0.3, to_seconds(smooth.split(",")[0], 0.3))      # пауза короче этого не режется
    rc, err = run_capture([ff, "-hide_banner", "-nostats", "-i", str(src), "-vn", "-af",
                           f"silencedetect=noise={thr}:d={min_gap:.3f}", "-f", "null", "-"])
    if rc != 0:
        friendly.ffmpeg_failed(err, None, "ffmpeg не смог найти паузы в звуке")
    dur = probe(src)["dur"]
    starts = [float(x) for x in re.findall(r"silence_start:\s*(-?[\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*(-?[\d.]+)", err)]
    sil = []
    for i, st in enumerate(starts):
        en = ends[i] if i < len(ends) else dur
        sil.append((max(0.0, st), min(dur, en)))
    # интервалы речи = всё, что не тишина; «воздух»: +ma после речи и +mb перед следующей
    speech, t = [], 0.0
    for st, en in sil:
        if st > t:
            speech.append((t, st))
        t = max(t, en)
    if t < dur:
        speech.append((t, dur))
    keep: list[list[float]] = []
    for a, b in speech:
        a2, b2 = max(0.0, a - mb), min(dur, b + ma)
        if keep and a2 <= keep[-1][1] + 0.02:
            keep[-1][1] = max(keep[-1][1], b2)
        else:
            keep.append([a2, b2])
    keep = [(a, b) for a, b in keep if b - a > 0.1]
    if not keep:
        friendly.die("Во всём ролике нет звука громче порога тишины — резать паузы не по чему.",
                     "Проверь, что на съёмке был включён микрофон. Если звук просто тихий: в config.ini (блок [silence]) поставь threshold = -45dB. "
                     "Или собери без резки пауз: --no-silence", 3)
    rc, err = keep_and_concat(src, dst, keep)
    if rc != 0 or not dst.exists():
        friendly.ffmpeg_failed(err, dst, "ffmpeg не смог вырезать паузы")
    log(f"   встроенный резчик: кусков речи {len(keep)}, порог {thr}, пауза от {min_gap:.2f} с")


def ffmpeg_cut_ranges(src: Path, dst: Path, ranges: list[tuple[float, float]]) -> None:
    """Вырезание дублей встроенным резчиком (если auto-editor нет или он упал)."""
    dur = probe(src)["dur"]
    cuts = sorted((max(0.0, a), min(dur, b)) for a, b in ranges)
    keep, t = [], 0.0
    for a, b in cuts:
        if a > t:
            keep.append((t, a))
        t = max(t, b)
    if t < dur:
        keep.append((t, dur))
    keep = [(a, b) for a, b in keep if b - a > 0.05]
    if not keep:
        friendly.die("После вырезания дублей ничего не осталось.", "Запусти с --no-retakes.", 3)
    rc, err = keep_and_concat(src, dst, keep)
    if rc != 0 or not dst.exists():
        friendly.ffmpeg_failed(err, dst, "ffmpeg не смог вырезать дубли")


# ---------------------------------------------------------------- 1. паузы
def cut_silence(src: Path, dst: Path, cfg: configparser.ConfigParser) -> None:
    thr = cfg.get("silence", "threshold", fallback="-30dB")
    margin = cfg.get("silence", "margin", fallback="0.15s,0.2s")
    smooth = cfg.get("silence", "smooth", fallback="0.2s,0.1s")
    if CUTTER == "ffmpeg":
        ffmpeg_cut_silence(src, dst, cfg, "включён принудительно: --cutter ffmpeg")
        return
    ae = locate_tool("auto-editor")
    if not ae:
        if CUTTER == "auto-editor":
            friendly.tool_missing("auto-editor")
        ffmpeg_cut_silence(src, dst, cfg, "auto-editor не найден")
        return
    cmd = [
        ae, str(src),
        "--edit", f"audio:threshold={thr}",
    ]
    if ae_supports_smooth(ae):
        cmd += ["--margin", margin, "--smooth", smooth]
    else:
        margin = add_margin(margin, 0.1)      # без --smooth склейки чуть грубее: добавляем «воздуха» по 0,1 с
        cmd += ["--margin", margin]
    cmd += [
        "--progress", "none",
        "--no-open",
        "-o", str(dst),
    ]
    rc, err = run_capture(cmd)
    if rc == 0 and dst.exists():
        return
    if friendly.DEBUG:
        log("auto-editor: код " + str(rc) + "\n" + err[-1500:])
    low = err.lower()
    if "timeline is empty" in low:
        friendly.explain_ffmpeg(err)          # звук тише порога — это не поломка auto-editor, фоллбек не поможет
    if dst.exists():
        dst.unlink()
    ffmpeg_cut_silence(src, dst, cfg, "auto-editor завершился с ошибкой" + (", неизвестный флаг" if "unknown option" in low or "unrecognized" in low else ""))


# ---------------------------------------------------------------- 2. речь -> слова
def transcribe(media: Path, cfg: configparser.ConfigParser, model_name: str, lang: str):
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        friendly.whisper_missing()
    except Exception as e:  # например, несовместимая версия av
        friendly.die(f"faster-whisper установлен, но не запускается ({type(e).__name__}: {str(e)[:100]}).",
                     friendly.py312_or(f"Чаще всего лечится так: {friendly.pip_cmd(chr(34) + 'av>=14,<16' + chr(34))}") + f"\n   Проверка окружения: {friendly.py()} check_setup.py", 2)
    device = cfg.get("whisper", "device", fallback="auto")
    compute = cfg.get("whisper", "compute_type", fallback="int8")
    prompt = cfg.get("whisper", "prompt", fallback="").strip() or None
    beam = cfg.getint("whisper", "beam_size", fallback=5)
    log(f"   модель «{model_name}» ({compute}); первый запуск скачает модель — это нормально")
    _hint = friendly.apple_silicon_slow_hint(model_name)
    if _hint:
        log(_hint)
    try:
        model = WhisperModel(model_name, device=device, compute_type=compute)
        segments, info = model.transcribe(
            str(media),
            language=None if lang == "auto" else lang,
            word_timestamps=True,
            vad_filter=True,
            beam_size=beam,
            initial_prompt=prompt,
            condition_on_previous_text=False,
        )
        segs = []
        for s in segments:
            words = [
                {"w": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3)}
                for w in (s.words or [])
                if w.word.strip()
            ]
            if words:
                segs.append({"text": s.text.strip(), "s": round(s.start, 3), "e": round(s.end, 3), "words": words})
    except friendly.UserError:
        raise
    except Exception as e:  # noqa: BLE001
        friendly.explain_whisper(e, model_name, lang)
    return segs


# ---------------------------------------------------------------- 3. дубли (оговорки)
def _norm(t: str) -> str:
    return re.sub(r"[^\w\s]", "", t.lower()).strip()


def find_retakes(segs: list[dict], threshold: float, min_words: int) -> list[tuple[float, float]]:
    """
    Дубль = подряд идущие фразы, которые почти совпадают по тексту.
    Человек сказал, запнулся, сказал заново — оставляем ПОСЛЕДНИЙ дубль, ранние режем.
    """
    cuts: list[tuple[float, float]] = []
    for i in range(len(segs) - 1):
        a, b = segs[i], segs[i + 1]
        ta, tb = _norm(a["text"]), _norm(b["text"])
        if len(ta.split()) < min_words or len(tb.split()) < min_words:
            continue
        ratio = difflib.SequenceMatcher(None, ta, tb).ratio()
        if ratio >= threshold:
            cuts.append((a["s"], b["s"]))  # от начала первого дубля до начала второго
    return cuts


def cut_ranges(src: Path, dst: Path, ranges: list[tuple[float, float]]) -> None:
    ae = locate_tool("auto-editor") or "auto-editor"
    args: list[str] = []
    for s, e in ranges:
        args += [f"{s:.3f}s,{e:.3f}s"]
    if CUTTER == "ffmpeg" or not locate_tool("auto-editor"):
        ffmpeg_cut_ranges(src, dst, ranges)
        return
    cmd = [ae, str(src), "--cut-out", *args, "--progress", "none", "--no-open", "-o", str(dst)]
    rc, err = run_capture(cmd)
    if rc != 0 or not dst.exists():
        if dst.exists():
            dst.unlink()
        log("   auto-editor не смог вырезать дубли — вырезаю встроенным резчиком ffmpeg")
        ffmpeg_cut_ranges(src, dst, ranges)


# ---------------------------------------------------------------- 4. субтитры ASS
def ass_time(t: float) -> str:
    t = max(t, 0.0)
    cs = int(round(t * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def bgr(hex_rgb: str) -> str:
    """'#FFD400' -> '&H0000D4FF&' (ASS хранит цвет в порядке BGR)."""
    h = hex_rgb.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H00{b}{g}{r}&".upper()


def build_ass(segs: list[dict], out: Path, cfg: configparser.ConfigParser, W: int, H: int, font_override: str | None) -> int:
    sec = "subtitles"
    font = font_override or cfg.get(sec, "font", fallback="Arial")
    size = cfg.getint(sec, "font_size", fallback=78)
    words_per = cfg.getint(sec, "words_per_chunk", fallback=3)
    max_chars = cfg.getint(sec, "max_chars", fallback=22)
    margin_v = cfg.getint(sec, "margin_bottom", fallback=520)
    c_main = bgr(cfg.get(sec, "color", fallback="#FFFFFF"))
    c_hi = bgr(cfg.get(sec, "highlight", fallback="#FFD400"))
    c_out = bgr(cfg.get(sec, "outline_color", fallback="#000000"))
    outline = cfg.getint(sec, "outline", fallback=7)
    upper = cfg.getboolean(sec, "uppercase", fallback=True)
    pop = cfg.getboolean(sec, "pop", fallback=True)

    # значения в config.ini заданы для 1080x1920; для другого формата пересчитываем от размера кадра
    portrait = H > W
    k = (W / 1080) if portrait else (H / 1080)
    size = int(round(size * k))
    outline = max(1, int(round(outline * k)))
    ml = int(round(60 * k))
    if portrait:
        margin_v = int(round(margin_v * H / 1920))
    else:
        margin_v = int(round(H * 0.12))        # над нижней панелью плеера
        max_chars = int(max_chars * 1.5)

    header = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {W}\nPlayResY: {H}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Main,{font},{size},{c_main},{c_main},{c_out},&H64000000&,-1,0,0,0,100,100,0,0,1,{outline},2,2,{ml},{ml},{margin_v},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    # режем слова на «пачки» по 2-4 слова, не длиннее max_chars
    chunks: list[list[dict]] = []
    for seg in segs:
        cur: list[dict] = []
        for w in seg["words"]:
            cand = cur + [w]
            too_long = len(" ".join(x["w"] for x in cand)) > max_chars
            if cur and (len(cand) > words_per or too_long):
                chunks.append(cur)
                cur = [w]
            else:
                cur = cand
            if re.search(r"[.!?…]$", w["w"]) and cur:
                chunks.append(cur)
                cur = []
        if cur:
            chunks.append(cur)

    lines = []
    n = 0
    for ci, ch in enumerate(chunks):
        nxt_start = chunks[ci + 1][0]["s"] if ci + 1 < len(chunks) else None
        for wi, w in enumerate(ch):
            start = w["s"]
            if wi + 1 < len(ch):
                end = ch[wi + 1]["s"]
            else:
                end = w["e"] + 0.15
                if nxt_start is not None:
                    end = min(end, nxt_start)
            end = max(end, start + 0.05)
            parts = []
            for j, x in enumerate(ch):
                t = x["w"].upper() if upper else x["w"]
                t = t.replace("{", "(").replace("}", ")")
                if j == wi:
                    tag = r"{\c" + c_hi + (r"\fscx115\fscy115" if pop else "") + "}"
                    parts.append(tag + t + r"{\c" + c_main + r"\fscx100\fscy100}")
                else:
                    parts.append(t)
            text = " ".join(parts)
            lines.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Main,,0,0,0,,{text}")
            n += 1
    out.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
    return n


def write_srt(segs: list[dict], out: Path) -> None:
    def t(x: float) -> str:
        ms = int(round(x * 1000))
        h, ms = divmod(ms, 3600000)
        m, ms = divmod(ms, 60000)
        s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    rows = []
    for i, s in enumerate(segs, 1):
        rows.append(f"{i}\n{t(s['s'])} --> {t(s['e'])}\n{s['text']}\n")
    out.write_text("\n".join(rows), encoding="utf-8")


# ---------------------------------------------------------------- 5. рендер 9:16
def zoom_expr(segs: list[dict], amount: float, max_n: int = 60) -> str:
    """Каждая вторая фраза — лёгкий «наезд» (punch-in). Удобно для ритма."""
    spans = [(s["s"], s["e"]) for i, s in enumerate(segs) if i % 2 == 1][:max_n]
    if not spans or amount <= 0:
        return "1"
    parts = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in spans)
    return f"(1+{amount}*gt({parts},0))"


def esc_filter_path(p: Path) -> str:
    """Путь внутри фильтра ffmpeg: слеши вперёд, двоеточие и скобки экранируем."""
    s = str(p).replace("\\", "/")
    s = s.replace(":", r"\:").replace("'", r"\'").replace("[", r"\[").replace("]", r"\]").replace(",", r"\,")
    return s


def render(cut: Path, ass: Path | None, out: Path, info: dict, segs: list[dict], cfg: configparser.ConfigParser,
           zoom: float, layout: str, fonts_dir: Path | None, aspect: str = "auto") -> None:
    ff = find_tool("ffmpeg")
    OW, OH = target_size(info["w"], info["h"], aspect)
    crf = cfg.getint("render", "crf", fallback=20)
    preset = cfg.get("render", "preset", fallback="medium")
    fps = cfg.getint("render", "fps", fallback=30)
    lufs = cfg.get("render", "loudness", fallback="-14")
    abit = cfg.get("render", "audio_bitrate", fallback="192k")
    w, h = info["w"], info["h"]
    landscape = w > h and OH > OW      # горизонтальный исходник в вертикальном результате 9:16 (так по умолчанию)

    z = zoom_expr(segs, zoom) if zoom > 0 else "1"
    chain = []
    if layout == "auto":
        layout = "crop" if landscape else "fit"
    if layout == "blur":
        # размытый фон + само видео по центру (если не хочешь терять края кадра)
        chain.append(
            f"[0:v]split=2[bg][fg];"
            f"[bg]scale={OW}:{OH}:force_original_aspect_ratio=increase,crop={OW}:{OH},boxblur=30:5[b];"
            f"[fg]scale={OW}:-2[f];[b][f]overlay=(W-w)/2:(H-h)/2[v0]"
        )
        base = "[v0]"
    elif layout == "crop":
        # режем центр кадра под 9:16 и (опционально) делаем наезд
        chain.append(
            f"[0:v]scale=w='trunc({OW}*{z}/2)*2':h='trunc({OH}*{z}/2)*2':"
            f"force_original_aspect_ratio=increase:eval=frame,crop={OW}:{OH}[v0]"
        )
        base = "[v0]"
    else:  # fit: уже вертикальное видео
        chain.append(
            f"[0:v]scale=w='trunc({OW}*{z}/2)*2':h='trunc({OH}*{z}/2)*2':"
            f"force_original_aspect_ratio=increase:eval=frame,crop={OW}:{OH}[v0]"
        )
        base = "[v0]"

    vf = chain[0] + f";{base}fps={fps},format=yuv420p"
    if ass is not None:
        sub = f"subtitles='{esc_filter_path(ass)}'"
        if fonts_dir:
            sub += f":fontsdir='{esc_filter_path(fonts_dir)}'"
        vf += "," + sub
    vf += "[vout]"

    cmd = [
        ff, "-y", "-hide_banner", "-loglevel", "error", "-stats",
        "-i", str(cut),
        "-filter_complex", vf,
        "-map", "[vout]", "-map", "0:a:0",
        "-af", f"loudnorm=I={lufs}:TP=-1.5:LRA=11",
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-profile:v", "high", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", abit, "-ar", "44100",
        "-movflags", "+faststart",
        str(out),
    ]
    try:
        p = subprocess.run(cmd, text=True, capture_output=True, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        friendly.tool_missing("ffmpeg")
    if p.returncode != 0:
        friendly.ffmpeg_failed(p.stderr or "", out, "ffmpeg упал при рендере")


# ---------------------------------------------------------------- main
def make_parser() -> argparse.ArgumentParser:
    ap = friendly.RuParser(prog="montage.py",
                           description="ИИ-монтажёр: паузы -> дубли -> субтитры -> рендер. По умолчанию вертикально 1080×1920, --aspect auto сохраняет формат исходника")
    ap.add_argument("video", help="сырое видео (mp4/mov/mkv)")
    ap.add_argument("-o", "--output", help="куда сохранить (по умолчанию <имя>_reel.mp4 рядом с исходником)")
    ap.add_argument("-c", "--config", help="свой config.ini (по умолчанию tools/config.ini)")
    ap.add_argument("--model", help="модель whisper: tiny / base / small / medium / large-v3")
    ap.add_argument("--lang", help="язык речи: ru, en, ... или auto")
    ap.add_argument("--zoom", type=float, help="сила наезда, 0 = выкл, 0.08–0.12 = норм")
    ap.add_argument("--layout", choices=["auto", "crop", "blur", "fit"], help="как вписать горизонтальное видео в вертикальный кадр 9:16 (по умолчанию; не влияет при --aspect auto)")
    ap.add_argument("--aspect", choices=["auto", "9:16", "16:9"],
                    help="формат результата: по умолчанию вертикально 1080×1920, --aspect auto сохраняет формат исходника "
                         "(горизонтальное -> 1920x1080, вертикальное -> 1080x1920); 9:16 — вертикально; 16:9 — горизонтально. --preset формат не меняет")
    ap.add_argument("--preset", choices=list(subtitle_styles.PRESETS),
                    help="оформление субтитров (только шрифт, цвет, плашки; формат кадра не меняет): " + "; ".join(f"{k} — {v['about']}" for k, v in subtitle_styles.PRESETS.items()).replace("%", "%%"))
    ap.add_argument("--seed", type=int, help="вариации оформления для --preset: тот же seed = то же оформление, другой — другой акцент и ритм фраз")
    ap.add_argument("--font", help="имя шрифта субтитров (переопределяет config; с --preset не используется)")
    ap.add_argument("--fonts-dir", help="папка со своими шрифтами (.ttf/.otf)")
    ap.add_argument("--no-silence", action="store_true", help="не резать паузы")
    ap.add_argument("--no-retakes", action="store_true", help="не вырезать повторные дубли")
    ap.add_argument("--no-subs", action="store_true", help="без субтитров")
    ap.add_argument("--reuse", action="store_true", help="взять готовый work/words.json (после ручной правки текста)")
    ap.add_argument("--clean", action="store_true", help="удалить рабочую папку после рендера")
    ap.add_argument("--cutter", choices=["auto", "auto-editor", "ffmpeg"],
                    help="чем резать паузы: auto (по умолчанию) — auto-editor, а если его нет или он упал — встроенный резчик ffmpeg; "
                         "ffmpeg — сразу встроенный резчик; auto-editor — только auto-editor. То же через переменную MONTAGE_CUTTER")
    ap.add_argument("--debug", action="store_true", help="показывать технические подробности ошибок (для поддержки)")
    return ap


def main() -> None:
    ap = make_parser()
    args = ap.parse_args()
    friendly.DEBUG = friendly.DEBUG or args.debug
    global CUTTER
    CUTTER = (args.cutter or os.environ.get("MONTAGE_CUTTER", "auto")).strip().lower()
    if CUTTER not in ("auto", "auto-editor", "ffmpeg"):
        friendly.die(f"Не знаю такой резчик: «{CUTTER}».", "Допустимо: --cutter auto, --cutter auto-editor или --cutter ffmpeg", 2)

    src = Path(args.video).expanduser().resolve()
    friendly.file_checks(src, "видео")
    if args.config:
        cpath = Path(args.config).expanduser()
        friendly.file_checks(cpath, "файл настроек")
    cfg = load_config(Path(args.config).expanduser() if args.config else None)

    model = args.model or cfg.get("whisper", "model", fallback="small")
    lang = args.lang or cfg.get("whisper", "language", fallback="ru")
    if model not in KNOWN_MODELS and not Path(model).expanduser().is_dir():
        friendly.die(f"Нет такой модели whisper: «{model}».", "Допустимо: tiny, base, small, medium, large-v3. Пример: --model small", 2)
    zoom = args.zoom if args.zoom is not None else cfg.getfloat("render", "zoom", fallback=0.08)
    if not 0 <= zoom <= 0.5:
        friendly.die(f"Наезд --zoom {zoom} вне разумных пределов.", "Пиши от 0 (выключить) до 0.3. Обычно 0.08–0.12.", 2)
    layout = args.layout or cfg.get("render", "layout", fallback="auto")
    aspect = args.aspect or "9:16"   # по умолчанию вертикально 1080×1920; пресет меняет только оформление субтитров, формат — никогда
    if args.preset and args.no_subs:
        friendly.die("--preset задаёт оформление субтитров, а --no-subs их выключает.", "Оставь что-то одно: убери --no-subs или --preset.", 2)
    if args.preset and args.font:
        log("⚠️  --font не используется вместе с --preset: у пресетов свой шрифт (Inter Black).")
    if args.seed is not None and not args.preset:
        log("⚠️  --seed влияет только вместе с --preset, без него он ничего не меняет.")

    out = Path(args.output).expanduser().resolve() if args.output else src.with_name(src.stem + "_reel.mp4")
    if not out.parent.exists():
        friendly.die(f"Нет папки для результата: {out.parent}",
                     f"Создай её (mkdir \"{out.parent}\") или укажи другую: -o ~/Desktop/готово.mp4", 2)
    if out.suffix.lower() not in (".mp4", ".mov", ".mkv", ".m4v"):
        friendly.die(f"Результат нужно сохранять как .mp4 (или .mov/.mkv), а не «{out.suffix or 'без расширения'}».",
                     f"Пример: -o \"{out.with_suffix('.mp4').name}\"", 2)
    if out == src:
        friendly.die("Результат совпал бы с исходником — он бы затёрся.", "Укажи другое имя: -o готово.mp4", 2)
    work = src.with_name(src.stem + "_work")
    try:
        work.mkdir(exist_ok=True)
    except OSError as e:
        friendly.die(f"Не получилось создать рабочую папку {work}: {e.strerror or e}", "Положи ролик в папку, куда можно писать (например, на Рабочий стол).", 2)
    fonts_dir = None
    if args.fonts_dir:
        fonts_dir = Path(args.fonts_dir).expanduser().resolve()
        if not fonts_dir.is_dir():
            friendly.die(f"Нет папки со шрифтами: {fonts_dir}", "Проверь путь. Положи .ttf/.otf в эту папку или убери параметр --fonts-dir.", 2)
    else:
        cfg_fd = cfg.get("subtitles", "fonts_dir", fallback="").strip()
        if cfg_fd:
            fonts_dir = (HERE / cfg_fd).resolve()
            if not fonts_dir.is_dir():
                friendly.die(f"В config.ini указана папка шрифтов, которой нет: {fonts_dir}", "Исправь строку fonts_dir в [subtitles] или оставь её пустой.", 2)
    if args.preset:
        font_file = HERE / "fonts" / subtitle_styles.FONT_FILE
        if not font_file.exists():
            friendly.die(f"Нет файла шрифта {font_file.name} — он нужен пресетам субтитров.",
                         f"Верни папку tools/fonts из архива курса (там {subtitle_styles.FONT_FILE} и лицензия). "
                         "Или собери без пресета: убери --preset.", 2)
        fonts_dir = HERE / "fonts"

    t0 = time.time()
    total = 5
    info = probe(src)
    log(f"Исходник: {src.name} — {info['w']}x{info['h']}, {info['dur']:.1f} с")
    friendly.check_disk(work, int(src.stat().st_size * 3.2) + 300_000_000, "обработки этого ролика")

    # 1. паузы
    step(1, total, "Режу паузы (auto-editor)")
    cut1 = work / "01_cut.mp4"
    cut2 = work / "02_noretakes.mp4"
    reuse = args.reuse and (work / "words.json").exists() and cut1.exists()
    if args.reuse and not reuse:
        log("   --reuse: прошлого запуска нет (нет words.json), делаю всё заново")
    if reuse:
        log("   пропускаю: беру результат прошлого запуска (--reuse)")
    elif args.no_silence:
        shutil.copy(src, cut1)
    else:
        cut_silence(src, cut1, cfg)
        if cut2.exists():
            cut2.unlink()  # старый вариант без дублей больше не актуален
    if not cut1.exists():
        friendly.die("auto-editor отработал, но результата нет.", "Запусти ещё раз с --debug. Можно обойти резку пауз: --no-silence", 5)
    d1 = probe(cut1)["dur"]
    if d1 < 0.5:
        friendly.die(f"После резки пауз в ролике почти ничего не осталось ({d1:.1f} с): звук тише порога тишины.",
                     "Подними чувствительность: в config.ini поставь threshold = -40dB (в блоке [silence]) или собери без резки пауз: --no-silence", 3)
    if not reuse:
        log(f"   было {info['dur']:.1f} с -> стало {d1:.1f} с (убрано {info['dur'] - d1:.1f} с тишины)")

    # 2. слова
    words_json = work / "words.json"
    step(2, total, "Расшифровываю речь по словам (faster-whisper)")
    if reuse:
        try:
            segs = json.loads(words_json.read_text(encoding="utf-8"))
        except ValueError as e:
            friendly.die(f"Файл {words_json.name} испорчен после ручной правки ({str(e)[:80]}).",
                         f"Исправь JSON или удали {words_json.name} и запусти без --reuse.", 2)
        log("   беру готовый words.json")
    else:
        segs = transcribe(cut1, cfg, model, lang)
        words_json.write_text(json.dumps(segs, ensure_ascii=False, indent=1), encoding="utf-8")
    n_words = sum(len(s["words"]) for s in segs)
    log(f"   фраз: {len(segs)}, слов: {n_words}")
    if n_words == 0 and not args.no_subs:
        friendly.die("В ролике не нашлось речи — подписывать нечего.",
                     "Проверь, что голос слышно и язык указан верно (--lang auto или --lang en). "
                     "Если речи и правда нет, собери без субтитров: --no-subs", 3)

    # 3. дубли
    step(3, total, "Ищу повторные дубли")
    final_src = cut2 if (reuse and cut2.exists()) else cut1
    if args.no_retakes or reuse or not cfg.getboolean("retakes", "enabled", fallback=True):
        log("   пропускаю")
    else:
        thr = cfg.getfloat("retakes", "similarity", fallback=0.8)
        minw = cfg.getint("retakes", "min_words", fallback=3)
        rng = find_retakes(segs, thr, minw)
        if rng:
            cut_ranges(cut1, cut2, rng)
            for s, e in rng:
                log(f"   вырезан ранний дубль {s:.1f}–{e:.1f} с")
            final_src = cut2
            segs = transcribe(cut2, cfg, model, lang)
            words_json.write_text(json.dumps(segs, ensure_ascii=False, indent=1), encoding="utf-8")
        else:
            log("   дублей не нашёл")

    # 4. субтитры
    fin = probe(final_src)
    OW, OH = target_size(fin["w"], fin["h"], aspect)
    step(4, total, "Собираю субтитры по словам")
    ass = None
    if not args.no_subs and segs:
        ass = work / "subs.ass"
        if args.preset:
            try:
                rep = subtitle_styles.build_preset_ass(segs, ass, OW, OH, args.preset, args.seed)
            except ValueError:
                friendly.die("В расшифровке нет слов — пресет субтитров не из чего собрать.", "Проверь words.json или собери без субтитров: --no-subs", 3)
            if rep.get("below_floor"):
                log(f"   ⚠ кегль {rep['size']} px меньше {rep['floor']} px: строка в 32 знака иначе не влезает в безопасную ширину (держу один кегль на весь ролик)")
            log(f"   пресет {rep['preset']}: кегль {rep['size']} px (минимум {rep['floor']}), акцент #{rep['accent']}, фраз {rep['chunks']}"
                + (f", seed {rep['seed']}" if rep['seed'] is not None else ""))
            n = rep["chunks"]
        else:
            n = build_ass(segs, ass, cfg, OW, OH, args.font)
        write_srt(segs, out.with_suffix(".srt"))
        log(f"   {n} кадров текста -> {ass.name}; обычные субтитры -> {out.with_suffix('.srt').name}")
    else:
        log("   без субтитров")

    # 5. рендер
    step(5, total, f"Рендерю {OW}x{OH} (формат: {aspect})")
    render(final_src, ass, out, fin, segs, cfg, zoom, layout, fonts_dir, aspect)
    dur = probe(out)
    log(f"\n✅ Готово: {out}")
    log(f"   {dur['w']}x{dur['h']}, {dur['dur']:.1f} с (исходник был {info['dur']:.1f} с). Потрачено {time.time() - t0:.0f} с.")
    if args.clean:
        shutil.rmtree(work, ignore_errors=True)
    else:
        log(f"   Рабочие файлы: {work.name}/ (words.json можно править и запускать с --reuse; удалить — флаг --clean)")


if __name__ == "__main__":
    friendly.run_main(main)
