#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_inserts.py — сам предлагает вставки (стоп-кадры и мемы из твоей папки) и пишет план для inserts.py. Урок 6.

    python make_inserts.py reel_work/words.json --video reel.mp4
    python inserts.py reel.mp4 inserts.json -o reel_ins.mp4

Что делает (этап 1, без интернета и без скачивания чего-либо):
  1. СТОП-КАДР из самого ролика — когда в речи цифра, сумма или название (Osmo Pocket 3, 49 990 рублей).
  2. МЕМ из твоей папки memes/ — когда слово в речи совпало со словарём (цена, ошибка, быстро…) и у мема
     совпали минимум ДВА тега из memes/memes.json. Файл, которого нет в манифесте, не используется.

Правила: до 3 вставок на ролик, между началами не меньше 6 с, не раньше 1.5 с от начала и не позже, чем за 2 с до конца;
вставка 0.6–1.2 с (стоп-кадр ровно 1.0 с), мем длиннее — режется; один мем не повторяется; мем без звука
(--meme-audio включает звук, тише голоса на 18 дБ); вставка начинается сразу ПОСЛЕ ключевого слова, а не поверх него;
правый нижний угол (кнопки площадок) пуст.

На выходе: inserts.json (можно удалить любую строку) и inserts_report.txt — почему поставлена каждая вставка и почему не поставлены остальные.
Один и тот же ролик + один и тот же --seed = один и тот же результат.

memes/memes.json:
  [ {"file": "wow.mp4", "tags": ["удивление", "шок"], "license": "own", "source": "", "duration": 1.2} ]
  license: cc0 | own | link (link — укажи ссылку в source).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import subprocess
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

# ------------------------------------------------------------------ правила (из спеки)
MAX_INSERTS = 3
MIN_STEP = 6.0          # с, между началами
MIN_START = 1.5         # не раньше, с
MIN_TAIL = 2.0          # не позже, чем за N с до конца
FREEZE_DUR = 1.0        # full — только 1.0 с
MEME_DURS = (0.8, 1.0, 1.2)
MEME_MIN, MEME_MAX = 0.6, 1.2
PIP_Y = 160             # pip сверху: ниже верхней зоны интерфейса, подальше от субтитров
PIP_W_MAX, PIP_H_MAX = 900, 520
CORNER_X, CORNER_Y = 929, 960   # правый нижний угол на 1080x1920 (x>=929 и y>=960) — всегда пуст
LICENSES = ("cc0", "own", "link")
AFTER_WORD = 0.10       # вставка стартует через 0.1 с после конца ключевого слова

# Словарь «слово в речи → тема». Дополняй своими словами: достаточно начала слова (основа).
CATS = {
    "деньги": ["деньг", "цен", "дорог", "дешев", "бесплатн", "платн", "руб", "доллар", "евро", "стоим", "стоит", "стоят",
               "заработ", "бюджет", "подписк", "скидк", "выгод", "куплю", "купил", "покуп", "заплат", "оплат"],
    "ошибка": ["ошибк", "ошибс", "ошибл", "косяк", "баг", "глюч", "сломал", "сломан", "провал", "проблем", "вылет", "завис", "лагает"],
    "успех": ["получилось", "успех", "побед", "круто", "крутой", "огонь", "шикарн", "отличн", "супер", "лучш", "идеальн", "работает"],
    "время": ["быстр", "долго", "минут", "секунд", "мгновен", "скорост", "ожидан"],
    "удивление": ["внезапн", "неожиданн", "оказал", "шок", "невероятн", "представ", "вдруг", "офигет", "удивит", "сенсаци"],
    "сомнение": ["сомнева", "сомнит", "вряд", "подозр", "серьезн", "неужел", "разве"],
    "сложность": ["сложн", "трудн", "тяжел", "непонят", "запута", "мучи", "заморач"],
    "простота": ["прост", "легк", "лайфхак", "секрет", "хитрост", "фишк"],
    "вопрос": ["почему", "зачем", "вопрос", "загадк"],
    "опасность": ["опасн", "страшн", "риск", "угроз", "взлом", "обман", "мошенн"],
}
UNIT_STEMS = ("тысяч", "миллион", "миллиард", "процент", "рубл", "доллар", "евро", "руб", "тыс")
MONEY_UNITS = ("рубл", "доллар", "евро", "руб", "%", "₽", "$", "€", "процент")


def norm(s: str) -> str:
    return re.sub(r"[^\w%₽$€]+", "", s.lower().replace("ё", "е"), flags=re.U)


def same_stem(a: str, b: str) -> bool:
    a, b = norm(a), norm(b)
    if min(len(a), len(b)) < 3:
        return a == b
    k = 0
    while k < min(len(a), len(b)) and a[k] == b[k]:
        k += 1
    return k >= max(3, min(len(a), len(b)) - 2)


def cats_of(word: str) -> list[str]:
    w = norm(word)
    return [c for c, stems in CATS.items() if any(w.startswith(s) for s in stems)]


def tag_cats(tag: str) -> list[str]:
    t = norm(tag)
    return [c for c, stems in CATS.items() if any(t.startswith(s) or (len(t) >= 3 and s.startswith(t)) for s in stems)]


# ------------------------------------------------------------------ ffprobe
def probe(path: Path) -> dict:
    exe = shutil.which("ffprobe")
    if not exe:
        friendly.tool_missing("ffprobe")
    p = subprocess.run([exe, "-v", "error", "-show_entries", "stream=codec_type,width,height,duration:format=duration",
                        "-of", "json", str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    info = {"w": 0, "h": 0, "dur": 0.0, "audio": False, "ok": p.returncode == 0}
    try:
        j = json.loads(p.stdout or "{}")
    except ValueError:
        return info | {"ok": False}
    for s in j.get("streams", []):
        if s.get("codec_type") == "video" and not info["w"]:
            info["w"], info["h"] = int(s.get("width") or 0), int(s.get("height") or 0)
            try:
                info["dur"] = float(s.get("duration"))
            except (TypeError, ValueError):
                pass
        if s.get("codec_type") == "audio":
            info["audio"] = True
    try:
        info["dur"] = float(j.get("format", {}).get("duration") or info["dur"])
    except (TypeError, ValueError):
        pass
    return info


# ------------------------------------------------------------------ входные данные
def load_words(arg: str):
    p = Path(arg).expanduser()
    if p.is_dir():
        p = p / "words.json"
    friendly.file_checks(p, "расшифровку words.json (её делает montage.py в папке <ролик>_work)")
    try:
        segs = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        friendly.die(f"{p.name} не читается как JSON: {str(e)[:100]}.",
                     "Если правил файл руками — проверь запятые и скобки. Или пересобери: python montage.py ролик.mp4", 2)
    if not isinstance(segs, list) or not segs or not all(isinstance(s, dict) and "words" in s for s in segs):
        friendly.die(f"В {p.name} нет слов с временем (ожидаю список фраз с полем words).",
                     "Нужен words.json из папки <ролик>_work, который создаёт montage.py.", 2)
    flat = []
    for si, seg in enumerate(segs):
        for wi, w in enumerate(seg.get("words", [])):
            try:
                flat.append({"w": str(w["w"]), "s": float(w["s"]), "e": float(w["e"]), "seg": si, "i": wi})
            except (KeyError, TypeError, ValueError):
                friendly.die(f"В {p.name} у слова №{wi + 1} фразы №{si + 1} нет текста или времени.", "Каждое слово: {\"w\": \"текст\", \"s\": 1.2, \"e\": 1.5}", 2)
    if not flat:
        friendly.die(f"В {p.name} нет ни одного слова.", "Проверь, что в ролике есть речь: python montage.py ролик.mp4", 3)
    return segs, flat


def load_memes(memes_dir: Path | None, explicit: bool, notes: list[str]):
    memes, unlisted = [], []
    if memes_dir is None or not memes_dir.exists():
        if explicit:
            friendly.die(f"Нет папки с мемами: {memes_dir}", "Создай папку и положи в неё memes.json (пустой список: []) — или запусти без --memes, тогда будут только стоп-кадры.", 2)
        notes.append("Папки memes/ нет — ставлю только стоп-кадры. Свои мемы: создай memes/ и memes/memes.json (см. README).")
        return memes, unlisted
    man = memes_dir / "memes.json"
    if not man.exists():
        friendly.die(f"В папке {memes_dir} нет memes.json — без манифеста мемы не используются.",
                     "Создай файл memes.json: [] — и добавь в него записи: {\"file\": \"wow.mp4\", \"tags\": [\"удивление\", \"шок\"], \"license\": \"own\", \"source\": \"\", \"duration\": 1.2}", 2)
    try:
        arr = json.loads(man.read_text(encoding="utf-8"))
    except ValueError as e:
        friendly.die(f"memes.json не читается как JSON: {str(e)[:100]}.", "Проверь запятые и кавычки (только двойные \"…\").", 2)
    if not isinstance(arr, list):
        friendly.die("memes.json должен быть списком: [ {...}, {...} ].", "Пустой манифест — просто []", 2)
    seen = set()
    for n, m in enumerate(arr, 1):
        if not isinstance(m, dict) or not m.get("file") or not isinstance(m.get("tags"), list) or not m["tags"]:
            friendly.die(f"В memes.json запись №{n} не по образцу: нужны file и непустой список tags.",
                         "Образец: {\"file\": \"wow.mp4\", \"tags\": [\"удивление\", \"шок\"], \"license\": \"own\", \"source\": \"\", \"duration\": 1.2}", 2)
        lic = str(m.get("license", "")).lower()
        if lic not in LICENSES:
            friendly.die(f"В memes.json у «{m['file']}» лицензия «{m.get('license', '')}» — не из списка.",
                         "Допустимо: cc0, own (твоё), link (чужое со ссылкой в source).", 2)
        if m["file"] in seen:
            notes.append(f"memes.json: «{m['file']}» записан дважды — беру первую запись.")
            continue
        seen.add(m["file"])
        f = (memes_dir / m["file"])
        if not f.exists():
            notes.append(f"memes.json: файла «{m['file']}» нет в папке — пропускаю запись.")
            continue
        info = probe(f)
        if not info["ok"] or not info["w"]:
            notes.append(f"«{m['file']}»: ffprobe не смог прочитать файл — пропускаю.")
            continue
        dur = None
        try:
            dur = float(m["duration"]) if m.get("duration") not in (None, "") else None
        except (TypeError, ValueError):
            notes.append(f"«{m['file']}»: duration в манифесте не число — беру из файла.")
        is_img = f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
        real = info["dur"] if info["dur"] > 0 and not is_img else None
        if is_img:
            dur = None          # картинка может показываться сколько нужно
        else:
            dur = real if real else dur
        memes.append({"file": f, "name": m["file"], "tags": [str(t) for t in m["tags"]], "license": lic,
                      "source": str(m.get("source", "")), "dur": dur, "w": info["w"], "h": info["h"],
                      "audio": info["audio"] and not is_img, "img": is_img})
    exts = {".mp4", ".mov", ".webm", ".mkv", ".gif", ".png", ".jpg", ".jpeg", ".webp"}
    for f in sorted(memes_dir.iterdir()):
        if f.suffix.lower() in exts and f.name not in seen:
            unlisted.append(f.name)
    return memes, unlisted


# ------------------------------------------------------------------ триггеры
def find_triggers(segs, flat):
    """Цифры/суммы/названия -> стоп-кадр; слова из словаря -> мем."""
    by_seg: dict[int, list[dict]] = {}
    for w in flat:
        by_seg.setdefault(w["seg"], []).append(w)
    trig = []
    for si, ws in by_seg.items():
        kinds = []
        for k, w in enumerate(ws):
            core = re.sub(r"^[^\w%₽$€]+|[^\w%₽$€]+$", "", w["w"], flags=re.U)
            n = norm(core)
            prev = ws[k - 1]["w"] if k else ""
            if re.search(r"\d", core) or core in ("%", "₽", "$", "€"):
                kinds.append("num")
            elif n and any(n.startswith(u) for u in UNIT_STEMS):
                kinds.append("unit")
            elif re.fullmatch(r"[A-Za-z][A-Za-z0-9+\-]{2,}", core):
                kinds.append("name")
            elif k and re.fullmatch(r"[А-ЯЁ][а-яё]{2,}", core) and not re.search(r"[.!?…]$", prev):
                kinds.append("name")
            else:
                kinds.append("")
        used = set()
        k = 0
        while k < len(ws):
            if kinds[k] in ("num", "name", "unit"):
                j = k
                while j + 1 < len(ws) and kinds[j + 1] in ("num", "name", "unit") and ws[j + 1]["s"] - ws[j]["e"] <= 0.6:
                    j += 1
                grp = list(range(k, j + 1))
                gk = {kinds[x] for x in grp}
                if "num" in gk or "name" in gk:
                    label = " ".join(re.sub(r"[.,!?…]+$", "", ws[x]["w"]) for x in grp)
                    money = any(any(norm(ws[x]["w"]).startswith(u) for u in MONEY_UNITS) or "%" in ws[x]["w"] for x in grp)
                    if "name" in gk:
                        kind, prio, why = "name", 6, "название"
                    else:
                        kind, prio = "number", (9 if money else 7)
                        why = "сумма" if money else "цифра"
                    trig.append({"kind": "freeze", "label": label, "why": why, "prio": prio, "seg": si,
                                 "first": ws[k], "last": ws[j], "end": ws[j]["e"], "win": ws, "idx": j})
                    used.update(grp)
                k = j + 1
            else:
                k += 1
        for k, w in enumerate(ws):
            if k in used:
                continue
            cs = cats_of(w["w"])
            if cs:
                trig.append({"kind": "meme", "label": re.sub(r"[.,!?…]+$", "", w["w"]), "cat": cs[0], "cats": cs, "seg": si,
                             "first": w, "last": w, "end": w["e"], "win": ws, "idx": k, "prio": 10})
    trig.sort(key=lambda t: (t["end"], t["label"]))
    # одно слово — один триггер; соседние триггеры ближе 1 с — оставляем более сильный
    out = []
    for t in trig:
        if out and t["end"] - out[-1]["end"] < 1.0:
            if t["prio"] > out[-1]["prio"]:
                out[-1] = t
            continue
        out.append(t)
    return out


def phrase_of(segs, t) -> str:
    """Фраза целиком, ключевые слова в «ёлочках» (знаки препинания остаются снаружи)."""
    out = []
    for x in t["win"]:
        w = x["w"]
        inside = x["s"] >= t["first"]["s"] - 1e-6 and x["e"] <= t["last"]["e"] + 1e-6
        if inside:
            m = re.match(r"^(.*?)([.,!?…;:]*)$", w)
            core, tail = m.group(1), m.group(2)
            if x is t["first"]:
                core = "«" + core
            if x is t["last"]:
                core = core + "»"
            w = core + tail
        out.append(w)
    return " ".join(out)


def match_memes(t, memes, used):
    """Список (score, meme, причины). Нужно >=2 совпавших тега, и хотя бы один — по самому триггеру."""
    res = []
    win = t["win"][max(0, t["idx"] - 7): t["idx"] + 5]
    for m in memes:
        if m["name"] in used:
            continue
        hits, trigger_hit = [], False
        for tag in m["tags"]:
            tc = tag_cats(tag)
            why = None
            if t["cat"] in tc or any(c in tc for c in t["cats"]):
                why = f"тег «{tag}» — тема «{t['cat']}» (слово «{t['label']}»)"
                trigger_hit = True
            elif same_stem(tag, t["label"]):
                why = f"тег «{tag}» совпал со словом «{t['label']}»"
                trigger_hit = True
            else:
                for w in win:
                    if w is t["first"]:
                        continue
                    if same_stem(tag, w["w"]) or any(c in tc for c in cats_of(w["w"])):
                        why = f"тег «{tag}» совпал с соседним словом «{re.sub(r'[.,!?…]+$', '', w['w'])}»"
                        break
            if why:
                hits.append((tag, why))
        res.append((len(hits), trigger_hit, m, hits))
    return res


# ------------------------------------------------------------------ стоп-кадр
FRAME = (1080, 1920)   # размер ролика из --video; выставляется в main()


def make_still(video: Path, t: float, out: Path):
    """Кадр в момент t, правый нижний угол прозрачный (там остаётся живое видео — кнопки площадок не закрываем)."""
    fw, fh = FRAME
    cx, cy = round(CORNER_X * fw / 1080), round(CORNER_Y * fh / 1920)
    vf = (f"scale={fw}:{fh}:force_original_aspect_ratio=increase,crop={fw}:{fh},format=rgba,"
          f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='if(gte(X,{cx})*gte(Y,{cy}),0,255)'")
    p = subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(video),
                        "-frames:v", "1", "-vf", vf, str(out)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0 or not out.exists():
        friendly.ffmpeg_failed(p.stderr, out, "ffmpeg не смог вырезать стоп-кадр")


# ------------------------------------------------------------------ main
def main():
    ap = friendly.RuParser(prog="make_inserts.py", description="Автоподбор вставок для inserts.py (стоп-кадры + мемы из своей папки).")
    ap.add_argument("words", nargs="?", help="words.json или папка <ролик>_work (там лежит words.json)")
    ap.add_argument("--video", help="готовый ролик из montage.py, вертикальный или горизонтальный (по нему берутся размер кадра, длительность и стоп-кадры)")
    ap.add_argument("--memes", help="папка с мемами и memes.json (по умолчанию ./memes или memes рядом со скриптом)")
    ap.add_argument("-o", "--output", default="inserts.json", help="куда сохранить план (отчёт inserts_report.txt — рядом)")
    ap.add_argument("--seed", type=int, default=0, help="вариация выбора: тот же seed — тот же результат")
    ap.add_argument("--max", type=int, default=MAX_INSERTS, help="сколько вставок максимум (не больше 3)")
    ap.add_argument("--stills-from", help="чистый ролик без субтитров, из которого брать стоп-кадры (то же время, что у --video)")
    ap.add_argument("--meme-audio", action="store_true", help="оставить звук мемов (тише голоса на 18 дБ); по умолчанию мемы без звука")
    ap.add_argument("--debug", action="store_true", help="показывать технические подробности ошибок")
    a = ap.parse_args()
    friendly.DEBUG = friendly.DEBUG or a.debug
    if not a.words:
        friendly.die("Не указан файл расшифровки words.json (или папка <ролик>_work).",
                     f"Пример: {friendly.py()} make_inserts.py ролик_work/words.json --video ролик_reel.mp4", 2)
    if not a.video:
        friendly.die("Не указан готовый рилс (--video): по нему берутся длительность ролика и стоп-кадры.",
                     f"Пример: {friendly.py()} make_inserts.py ролик_work/words.json --video ролик_reel.mp4", 2)
    if not shutil.which("ffmpeg"):
        friendly.tool_missing("ffmpeg")
    if not 1 <= a.max <= MAX_INSERTS:
        friendly.die(f"--max {a.max}: можно от 1 до {MAX_INSERTS}.", "Больше трёх вставок на ролик не ставим — рилс превращается в кашу.", 2)

    video = Path(a.video).expanduser().resolve()
    friendly.file_checks(video, "видео")
    vi = probe(video)
    if not vi["ok"] or not vi["w"]:
        friendly.unsupported_video(video, "ffprobe не нашёл в файле видеодорожку")
    total = vi["dur"]
    global FRAME
    FRAME = (vi["w"], vi["h"])
    VW, VH = FRAME
    KS = min(VW, VH) / 1080.0          # масштаб относительно кадра 1080 по короткой стороне
    pip_y = round(PIP_Y * VH / 1920) if VW > VH else round(PIP_Y * KS)
    pip_w_max, pip_h_max = PIP_W_MAX * KS, PIP_H_MAX * KS
    if VW > VH:                        # горизонталь: мем сверху не должен доходить до субтитров внизу
        pip_h_max = min(pip_h_max, 0.45 * VH)
        pip_w_max = min(pip_w_max, 0.60 * VW)
    corner_x, corner_y = CORNER_X * VW / 1080, CORNER_Y * VH / 1920
    notes: list[str] = []
    segs, flat = load_words(a.words)
    explicit = bool(a.memes)
    if a.memes:
        mdir = Path(a.memes).expanduser()
    else:
        cands = [Path("memes"), Path(__file__).resolve().parent / "memes"]
        mdir = next((c for c in cands if (c / "memes.json").exists()), None)
        if mdir is None:
            mdir = next((c for c in cands if c.exists()), None)
    memes, unlisted = load_memes(mdir, explicit, notes)
    still_src = video
    if a.stills_from:
        still_src = Path(a.stills_from).expanduser().resolve()
        friendly.file_checks(still_src, "ролик для стоп-кадров")

    if mdir is not None and mdir.exists() and not memes and not any("memes.json" in n_ for n_ in notes):
        notes.append("В memes.json пока нет ни одного мема (или все записи пропущены) — ставлю только стоп-кадры.")
    out = Path(a.output).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    assets = out.parent / "inserts_assets"
    report_path = out.parent / "inserts_report.txt"

    trig = find_triggers(segs, flat)
    last_end = flat[-1]["e"]
    if total <= 0:
        total = last_end + 0.5

    rejected: list[tuple[dict, str]] = []
    cand = []
    for t in trig:
        start = round(t["end"] + AFTER_WORD, 2)
        if start < MIN_START:
            rejected.append((t, f"слово заканчивается на {t['end']:.1f} с — раньше {MIN_START} с вставки не ставим (зритель ещё смотрит на человека)"))
            continue
        if start + (FREEZE_DUR if t["kind"] == "freeze" else MEME_MIN) > total - MIN_TAIL:
            rejected.append((t, f"слишком близко к концу ролика ({total:.1f} с): последние {MIN_TAIL:.0f} с не трогаем"))
            continue
        t["start"] = start
        if t["kind"] == "meme":
            sc = match_memes(t, memes, set())
            ok = [x for x in sc if x[0] >= 2 and x[1]]
            if not memes:
                rejected.append((t, f"слово «{t['label']}» (тема «{t['cat']}»), но своих мемов нет"))
                continue
            if not ok:
                best = max(sc, key=lambda x: (x[0], x[1])) if sc else None
                det = ""
                if best and best[0] == 1:
                    det = f" Ближе всего «{best[2]['name']}», но совпал один тег — этого мало (нужно два)."
                elif best:
                    det = " Подходящих по тегам мемов нет."
                rejected.append((t, f"слово «{t['label']}» (тема «{t['cat']}»).{det}"))
                continue
            t["prio"] = 6 + max(x[0] for x in ok)   # мем с двумя тегами = 8, чуть ниже суммы с валютой
        cand.append(t)

    rnd = random.Random(f"ins:{a.seed}")
    jit = {id(t): rnd.random() for t in cand}
    cand.sort(key=lambda t: (-t["prio"], jit[id(t)], t["start"]))
    chosen, used = [], set()
    for t in cand:
        if len(chosen) >= a.max:
            rejected.append((t, f"уже набрано {a.max} вставки — больше не ставим"))
            continue
        near = [c for c in chosen if abs(c["start"] - t["start"]) < MIN_STEP]
        if near:
            rejected.append((t, f"в {near[0]['start']:.1f} с уже есть вставка — между началами нужно хотя бы {MIN_STEP:.0f} с"))
            continue
        if t["kind"] == "freeze":
            t["dur"] = FREEZE_DUR
            t["row"] = {"mode": "full"}
            chosen.append(t)
            continue
        sc = [x for x in match_memes(t, memes, used) if x[0] >= 2 and x[1]]
        if not sc:
            rejected.append((t, f"слово «{t['label']}»: подходящие мемы уже использованы в этом ролике (повторять мем нельзя)"))
            continue
        viable, why_not = [], []
        for x in sc:
            m = x[2]
            if m["img"]:
                opts = list(MEME_DURS)
            else:
                opts = [d for d in MEME_DURS if d <= (m["dur"] or 99) + 1e-6]
                if not opts and (m["dur"] or 0) >= MEME_MIN:
                    opts = [round(min(m["dur"], MEME_MAX), 2)]
            if not opts:
                why_not.append(f"«{m['name']}» короче {MEME_MIN} с ({(m['dur'] or 0):.1f} с)")
                continue
            width = min(int(pip_w_max), int(pip_h_max * m["w"] / m["h"]) // 2 * 2)
            if width < 280 * KS:
                why_not.append(f"«{m['name']}» слишком узкий и высокий ({m['w']}x{m['h']})")
                continue
            hpx = round(width * m["h"] / m["w"])
            if (VW - width) // 2 + width > corner_x and pip_y + hpx > corner_y:
                why_not.append(f"«{m['name']}» зашёл бы в правый нижний угол")
                continue
            viable.append((x, opts, width))
        if not viable:
            rejected.append((t, f"слово «{t['label']}»: подходящие по тегам мемы не годятся — " + "; ".join(why_not)))
            continue
        top = max(v[0][0] for v in viable)
        pool = sorted([v for v in viable if v[0][0] == top], key=lambda v: v[0][2]["name"])
        r2 = random.Random(f"meme:{a.seed}:{round(t['start'] * 1000)}")
        (score, _, m, hits), opts, width = r2.choice(pool)
        dur = r2.choice(opts)
        if t["start"] + dur > total - MIN_TAIL + 1e-6:
            dur = round(total - MIN_TAIL - t["start"], 2)
            if dur < MEME_MIN:
                rejected.append((t, "до конца ролика не остаётся места на мем"))
                continue
        used.add(m["name"])
        t["dur"], t["meme"], t["hits"], t["score"] = dur, m, hits, score
        t["row"] = {"mode": "pip", "y": pip_y, "width": width}
        chosen.append(t)

    chosen.sort(key=lambda t: t["start"])
    plan, lines = [], []
    if chosen:
        assets.mkdir(exist_ok=True)
    for n, t in enumerate(chosen, 1):
        s = t["start"]
        e = round(s + t["dur"], 2)
        row = {"id": n, "start": s, "end": e}
        if t["kind"] == "freeze":
            png = assets / f"freeze_{n:02d}_{int(round(s * 1000)):06d}.png"
            make_still(still_src, s, png)
            row["file"] = os.path.relpath(png, out.parent).replace(os.sep, "/")
            row["mode"] = "full"
            reason = (f"в речи {t['why']} «{t['label']}» — стоп-кадр на ровно {FREEZE_DUR:.1f} с, чтобы зритель успел увидеть и запомнить. "
                      f"Начало через {AFTER_WORD:.1f} с после слова, правый нижний угол кадра прозрачный (кнопки площадок не закрыты).")
        else:
            m = t["meme"]
            row["file"] = os.path.relpath(m["file"], out.parent).replace(os.sep, "/")
            row["mode"] = "pip"
            row["y"] = t["row"]["y"]
            row["width"] = t["row"]["width"]
            if a.meme_audio and m["audio"]:
                row["audio"] = True
            cut = ""
            if m["dur"] and m["dur"] > e - s + 0.05:
                cut = f" Мем длится {m['dur']:.1f} с — беру первые {e - s:.1f} с."
            reason = (f"слово «{t['label']}» (тема «{t['cat']}»): совпало {t['score']} тега(ов) мема — " + "; ".join(h[1] for h in t["hits"]) + "."
                      f" Мем сверху кадра ({row['width']} px шириной, y={row['y']}), не в зоне кнопок.{cut}"
                      f" Звук: {'включён, тише голоса на 18 дБ' if row.get('audio') else 'без звука'}. Лицензия: {m['license']}" + (f", источник: {m['source']}" if m["source"] else "") + ".")
        row["note"] = reason[:160] + ("…" if len(reason) > 160 else "")
        plan.append(row)
        lines.append((n, t, row, reason))

    out.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # ---- отчёт
    R = []
    R.append("ОТЧЁТ ПО ВСТАВКАМ (make_inserts.py)")
    R.append(f"Ролик: {video.name}, {total:.1f} с | seed {a.seed} | мемов в манифесте: {len(memes)} | вставок в плане: {len(plan)} из {a.max} возможных")
    R.append("Как возразить: удали нужный блок {...} из inserts.json (рендер от этого не ломается) и запусти inserts.py. Файл отчёта править не нужно.")
    R.append("")
    if not plan:
        R.append("Ни одной вставки не поставлено — план пустой (inserts.py его пропустит и ничего не изменит). Причины — ниже.")
        R.append("")
    for n, t, row, reason in lines:
        R.append(f"№{n}  {row['start']:.2f}–{row['end']:.2f} с  [{row['mode']}]  {row['file']}")
        R.append(f"    Триггер: {t['why'] if t['kind'] == 'freeze' else 'слово из словаря, тема «' + t['cat'] + '»'} «{t['label']}»")
        R.append(f"    Фраза:   {phrase_of(segs, t)}")
        R.append(f"    Выбрано: {'стоп-кадр из ролика' if t['kind'] == 'freeze' else 'мем ' + t['meme']['name']}")
        R.append(f"    Почему:  {reason}")
        R.append("")
    if rejected:
        R.append("НЕ ПОСТАВЛЕНО (кандидаты, которые отсеялись):")
        for t, why in sorted(rejected, key=lambda x: x[0]["end"]):
            R.append(f"  {t['end']:.1f} с  «{t['label']}»  — {why}")
        R.append("")
    if unlisted:
        R.append("Файлы в папке мемов, которых нет в memes.json (не используются): " + ", ".join(unlisted))
        R.append("")
    for n_ in notes:
        R.append("Заметка: " + n_)
    R.append("")
    R.append("Правила: до 3 вставок, между началами >= 6 с, не раньше 1.5 с и не позже, чем за 2 с до конца; мем 0.6–1.2 с, стоп-кадр 1.0 с; мем не повторяется; без звука по умолчанию; правый нижний угол пуст.")
    report_path.write_text("\n".join(R) + "\n", encoding="utf-8")

    # ---- консоль
    print(f"Вставок в плане: {len(plan)}")
    for n, t, row, _ in lines:
        print(f"  №{n} {row['start']:.1f}–{row['end']:.1f} с  {row['mode']:<4} «{t['label']}» -> {Path(row['file']).name}")
    for n_ in notes:
        print("  ⚠", n_)
    print(f"План:  {out}\nОтчёт: {report_path}")
    if plan:
        print(f"Дальше: python inserts.py {video.name} {out.name} -o {video.stem}_ins.mp4")
    else:
        print("План пуст — смотри причины в отчёте.")


if __name__ == "__main__":
    friendly.run_main(main)
