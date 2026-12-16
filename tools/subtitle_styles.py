# -*- coding: utf-8 -*-
"""
subtitle_styles.py — пресеты субтитров для montage.py (флаг --preset).

Пять пресетов: clean-white, bold-yellow, neon, paper, impact.
Общие правила (из брифа): шрифт Inter Black (OFL, лежит в tools/fonts), только КАПС, трекинг −2 %,
не больше двух строк, ОДИН кегль на весь ролик (не меньше 52 px на кадре 1080 px по короткой стороне),
без обводки: подложка-плашка или мягкая тень 0 4 18 rgba(0,0,0,.55), затемнение 35–45 % без размытия,
один акцентный цвет на ролик (одно слово в строке: цвет + кегль +12 %), без свечений и отскоков.
Появление: прозрачность 0→1 и масштаб 1.08→1.0 за 110–130 мс (ease-out). Исчезновение — резкая смена (cut).
Безопасные зоны: снизу 220 px и сверху 140 px на высоте кадра 1920 (для другой высоты — пропорционально),
правый нижний угол (кнопки площадок) всегда пустой. Формат кадра не меняем: горизонтальное остаётся горизонтальным.
--seed — второй слой вариаций (акцентный цвет, длина фразы, правило выбора слова, высота над безопасной зоной,
длительность появления, плотность затемнения). Тот же seed = то же оформление.
"""
from __future__ import annotations

import json
import random
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
FONT_FAMILY = "Inter Black"
FONT_FILE = "InterBlack.ttf"
TRACKING = -0.02          # −2 % от кегля
ACCENT_SCALE = 1.12       # слово-акцент крупнее на 12 %
LINE_CHARS = 32          # знаков в строке: под них подбирается кегль (один на все пресеты и весь ролик)
FLOOR_PX = 52             # минимум на кадре 1080 по короткой стороне
SHADOW_ALPHA_HEX = "73"   # opacity .55 -> alpha 0x73

PRESETS: dict[str, dict] = {
    "clean-white": dict(size=1.00, body="FFFFFF", plate=None, plate_opacity=0.0, shadow=True, strip=0.0,
                        accents=["FFFFFF", "CFE8FF", "FFE9A8"],
                        about="белый капс, мягкая тень, акцент — только размер слова"),
    "bold-yellow": dict(size=1.00, body="FFFFFF", plate=None, plate_opacity=0.0, shadow=True, strip=0.0,
                        accents=["FFD400", "FFC21A", "FFE14D"],
                        about="белый капс, мягкая тень, ключевое слово жёлтое"),
    "neon": dict(size=1.00, body="FFFFFF", plate="0A0A14", plate_opacity=0.72, shadow=False, strip=0.0,
                 accents=["00F0FF", "39FF14", "FF2BD6"],
                 about="тёмная плашка, неоновое ключевое слово (без свечения)"),
    "paper": dict(size=1.00, body="14141C", plate="F3EFE6", plate_opacity=0.94, shadow=False, strip=0.0,
                  accents=["D7263D", "1B6CA8", "E36414"],
                  about="светлая бумажная плашка, тёмный текст, акцент красный"),
    "impact": dict(size=1.00, body="FFFFFF", plate=None, plate_opacity=0.0, shadow=True, strip=0.40,
                   accents=["00D1C1", "FFD400", "FF4D8D"],
                   about="крупный белый вес на затемнении 40 % без плашки"),
}

_WIDTHS: dict | None = None


def _widths() -> dict:
    global _WIDTHS
    if _WIDTHS is None:
        p = HERE / "fonts" / "inter_black_widths.json"
        _WIDTHS = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    return _WIDTHS


def em_width(text: str) -> float:
    """Ширина строки в «em» Inter Black с трекингом −2 % (кернинг не учитываем — берём запас)."""
    w = _widths()
    d = w.get("_default", 0.72)
    return sum(w.get(ch, d) for ch in text) + TRACKING * len(text)


def ass_time(t: float) -> str:
    t = max(t, 0.0)
    cs = int(round(t * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def _bgr(hex_rgb: str) -> str:
    r, g, b = hex_rgb[0:2], hex_rgb[2:4], hex_rgb[4:6]
    return f"&H{b}{g}{r}&".upper()


def _alpha(opacity: float) -> str:
    return "&H%02X&" % max(0, min(255, int(round(255 * (1 - opacity)))))


def frame_zones(W: int, H: int) -> dict:
    """Безопасные зоны для кадра W x H (px)."""
    S = min(W, H) / 1080.0
    portrait = H > W * 1.15
    sq = abs(W / H - 1) < 0.15
    if portrait or sq:
        left, right = 0.056 * W, 0.86 * W
        corner = (0.86 * W, 0.50 * H)
    else:
        left, right = 0.13 * W, 0.865 * W
        corner = (0.87 * W, 0.60 * H)
    return dict(S=S, portrait=portrait, left=left, right=right, cx=(left + right) / 2,
                bottom=220.0 * H / 1920.0, top=140.0 * H / 1920.0, corner=corner)


def _clean_word(w: str) -> str:
    return w.strip().replace("{", "(").replace("}", ")").upper()


def _strip_end(s: str) -> str:
    return re.sub(r"[,;:.\-–—]+$", "", s)


def _best_split(words: list[str], max_chars: int):
    """Лучшее деление фразы на 1–2 строки: (строки, влезли_ли_в_max_chars)."""
    full = " ".join(words)
    if len(full) <= max_chars or len(words) == 1:
        return [words], len(full) <= max_chars
    best = None
    for i in range(1, len(words)):
        a, b = words[:i], words[i:]
        la, lb = len(" ".join(a)), len(" ".join(b))
        score = max(em_width(" ".join(a)), em_width(" ".join(b)))
        ok = la <= max_chars and lb <= max_chars
        key = (0 if ok else 1, score)
        if best is None or key < best[0]:
            best = (key, [a, b], ok)
    return best[1], best[2]


def _make_chunks(words: list[dict], max_chars: int, max_words: int, gap: float = 0.55, max_dur: float = 3.2):
    chunks: list[list[dict]] = []
    cur: list[dict] = []

    def flush():
        nonlocal cur
        if cur:
            chunks.append(cur)
        cur = []

    for w in words:
        if cur:
            too_long = len(" ".join(x["t"] for x in cur + [w])) > 2 * max_chars
            if (w["s"] - cur[-1]["e"] > gap) or too_long or len(cur) >= max_words or (w["e"] - cur[0]["s"]) > max_dur:
                flush()
        cur.append(w)
        if re.search(r"[.!?…]$", w["t"]):
            flush()
    flush()

    out: list[list[dict]] = []

    def place(ch: list[dict]):
        lines, ok = _best_split([x["t"] for x in ch], max_chars)
        if ok or len(ch) == 1:
            out.append(ch)
        else:
            m = len(ch) // 2
            place(ch[:m])
            place(ch[m:])

    for ch in chunks:
        place(ch)
    return out


def _chunk_keyword(lines: list[list[str]], mode: str):
    """Один акцент на всю фразу (на экране): (номер строки, номер слова) или None."""
    best = None
    for li, ln in enumerate(lines):
        for wi, t in enumerate(ln):
            core = re.sub(r"[^\w]", "", t)
            if not core:
                continue
            if re.search(r"\d", core):
                return (li, wi)
            key = len(core)
            if best is None or key > best[0] or (mode == "last" and key == best[0]):
                best = (key, li, wi)
    if best is not None and best[0] >= 4:
        return (best[1], best[2])
    return None


def knobs(seed: int | None, preset: dict) -> dict:
    """Второй слой вариаций. Без seed — значения по умолчанию."""
    k = dict(accent=preset["accents"][0], max_words=6, kw_mode="longest", lift=0.0, enter_ms=120,
             strip=preset["strip"], seed=seed)
    if seed is None:
        return k
    r = random.Random(seed)
    k["accent"] = r.choice(preset["accents"])
    k["max_words"] = r.choice([5, 6, 7])
    k["kw_mode"] = r.choice(["longest", "last"])
    k["lift"] = r.choice([0.0, 0.0, 12.0, 24.0, 40.0])        # px на 1080: выше безопасной зоны, не ниже
    k["enter_ms"] = r.choice([110, 120, 130])
    if preset["strip"]:
        k["strip"] = r.choice([0.35, 0.40, 0.45])
    return k


def build_preset_ass(segs: list[dict], out: Path, W: int, H: int, preset_name: str, seed: int | None = None) -> dict:
    """Пишет .ass для кадра W x H. Возвращает отчёт о раскладке (кегль, зоны, число фраз)."""
    if preset_name not in PRESETS:
        raise KeyError(preset_name)
    P = PRESETS[preset_name]
    K = knobs(seed, P)
    Z = frame_zones(W, H)
    S = Z["S"]
    floor = FLOOR_PX * S
    target = 66.0 * S * P["size"] * (1.0 if Z["portrait"] or abs(W / H - 1) < 0.15 else 1.3)
    boxw = Z["right"] - Z["left"]
    plate = P["plate"] is not None
    plate_k = 0.4 if plate else 0.0     # плашка: отступ 0.2 кегля с каждой стороны

    words = []
    for seg in segs:
        for w in seg["words"]:
            t = _clean_word(w["w"])
            if not t:
                continue
            if t.startswith("-") and len(t) > 1 and words and not re.search(r"[.!?…,]$", words[-1]["t"]):
                words[-1]["t"] += t          # «раз» + «-таки» -> «РАЗ-ТАКИ», слово не рвём
                words[-1]["e"] = float(w["e"])
                continue
            words.append({"t": t, "s": float(w["s"]), "e": float(w["e"])})
    if not words:
        raise ValueError("no words")

    # Один кегль на ролик и на ВСЕ пресеты: чтобы строка в LINE_CHARS знаков влезла в безопасную ширину
    # (плашке отведён запас 0.4 кегля у всех пресетов, иначе кегль зависел бы от пресета).
    text_all = " ".join(x["t"] for x in words)
    avg_adv = em_width(text_all) / max(1, len(text_all))
    longest = max(em_width(x["t"]) for x in words)
    need_ref = avg_adv * LINE_CHARS + longest * (ACCENT_SCALE - 1)
    PLATE_K = 0.4
    fit_ref = boxw / (need_ref + PLATE_K)
    size = int(min(target, fit_ref) // 2 * 2)
    chosen = None
    for max_chars in (LINE_CHARS, 30, 28, 26, 24, 22, 20, 18, 16, 13, 10):
        chunks = _make_chunks(words, max_chars, K["max_words"])
        need = 0.0
        for ch in chunks:
            lines, _ = _best_split([x["t"] for x in ch], max_chars)
            kw = _chunk_keyword(lines, K["kw_mode"])
            for li, ln in enumerate(lines):
                txt = _strip_end(" ".join(ln))
                e = em_width(txt)
                if kw is not None and kw[0] == li:
                    e += em_width(ln[kw[1]]) * (ACCENT_SCALE - 1)
                need = max(need, e)
        fit = boxw / (need + PLATE_K)
        chosen = (max_chars, chunks, fit, need)
        if fit >= size:
            break
    max_chars, chunks, fit, need_real = chosen
    acc_size = int(round(size * ACCENT_SCALE))
    spacing = TRACKING * size
    pad = int(round(0.2 * size)) if plate else 0
    enter = K["enter_ms"]
    shadow_dy = round(4 * S)
    blur = round(9 * S, 1)   # CSS blur 18 px ~ sigma 9
    y = H - Z["bottom"] - pad - (0.07 * size if plate else 0) - K["lift"] * S
    cx = Z["cx"]

    c_body, c_acc = _bgr(P["body"]), _bgr(K["accent"])
    c_plate = _bgr(P["plate"]) if plate else "&H000000&"
    a_plate = _alpha(P["plate_opacity"]) if plate else "&HFF&"
    bs = 3 if plate else 1
    outline = pad if plate else 0

    # время показа
    timed = []
    for i, ch in enumerate(chunks):
        start = ch[0]["s"]
        nxt = chunks[i + 1][0]["s"] if i + 1 < len(chunks) else None
        end = ch[-1]["e"] + 0.20
        if nxt is not None:
            end = min(end, nxt)
        end = max(end, min(start + 0.40, nxt if nxt is not None else start + 0.40))
        timed.append((start, end, ch))

    def line_text(ln: list[str], with_color: bool, ki=None) -> str:
        parts = []
        for j, t in enumerate(ln):
            t = t if j < len(ln) - 1 else _strip_end(t)
            if j == ki:
                if with_color:
                    parts.append(r"{\fs%d\1c%s}%s{\fs%d\1c%s}" % (acc_size, c_acc, t, size, c_body))
                else:
                    parts.append(r"{\fs%d}%s{\fs%d}" % (acc_size, t, size))
            else:
                parts.append(t)
        return " ".join(parts)

    header = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {W}\nPlayResY: {H}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Main,{FONT_FAMILY},{size},{c_body},{c_body},{c_plate},&H00000000&,0,0,0,0,100,100,{spacing:.2f},0,{bs},{outline},0,2,0,0,0,1\n"
        f"Style: Shade,{FONT_FAMILY},{size},&H00000000&,&H00000000&,&H00000000&,&H00000000&,0,0,0,0,100,100,{spacing:.2f},0,1,0,0,2,0,0,0,1\n"
        "Style: Strip,Arial,20,&H00000000&,&H00000000&,&H00000000&,&H00000000&,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    rows: list[str] = []
    n_lines_max = 1
    # затемнение (impact): одна полоса на непрерывную речь, высота — на две строки
    if K["strip"]:
        line_h = size * 1.25
        block_h = 2 * line_h + 0.5 * size
        y_bot = H - Z["bottom"]
        y_top = y_bot - block_h - K["lift"] * S
        spans: list[list[float]] = []
        for s, e, _ in timed:
            if spans and s - spans[-1][1] < 0.45:
                spans[-1][1] = e
            else:
                spans.append([s, e])
        a_strip = _alpha(K["strip"])
        for s, e in spans:
            rows.append(
                f"Dialogue: 0,{ass_time(s)},{ass_time(e)},Strip,,0,0,0,,"
                r"{\an7\pos(0,%d)\bord0\shad0\1c&H000000&\1a%s\p1}m 0 0 l %d 0 %d %d 0 %d{\p0}" % (y_top, a_strip, int(Z["right"]), int(Z["right"]), block_h, block_h))

    for s, e, ch in timed:
        lines, _ = _best_split([x["t"] for x in ch], max_chars)
        n_lines_max = max(n_lines_max, len(lines))
        kw = _chunk_keyword(lines, K["kw_mode"])
        kis = [kw[1] if (kw and kw[0] == li) else None for li in range(len(lines))]
        body = r"\N".join(line_text(ln, True, kis[li]) for li, ln in enumerate(lines))
        shade = r"\N".join(line_text(ln, False, kis[li]) for li, ln in enumerate(lines))
        t_in = (r"\t(0,%d,0.5,\1a&H00&\3a%s\4a&HFF&\fscx100\fscy100)" % (enter, a_plate))
        pre = r"{\an2\pos(%.1f,%.1f)\1a&HFF&\3c%s\3a&HFF&\4a&HFF&\fscx108\fscy108%s}" % (cx, y, c_plate, t_in)
        if P["shadow"]:
            sh_in = r"\t(0,%d,0.5,\1a&H%s&\fscx100\fscy100)" % (enter, SHADOW_ALPHA_HEX)
            pre_sh = r"{\an2\pos(%.1f,%.1f)\1c&H000000&\1a&HFF&\bord0\shad0\blur%s\fscx108\fscy108%s}" % (cx, y + shadow_dy, blur, sh_in)
            rows.append(f"Dialogue: 1,{ass_time(s)},{ass_time(e)},Shade,,0,0,0,,{pre_sh}{shade}")
        rows.append(f"Dialogue: 2,{ass_time(s)},{ass_time(e)},Main,,0,0,0,,{pre}{body}")

    out.write_text(header + "\n".join(rows) + "\n", encoding="utf-8")
    return dict(preset=preset_name, seed=seed, size=size, floor=round(floor), target=round(target), accent=K["accent"],
                below_floor=size < floor, ref32_px=round(avg_adv * LINE_CHARS * size), widest_line_px=round(need_real * size), box_px=round(boxw),
                max_chars=max_chars, chunks=len(timed), lines_max=n_lines_max, enter_ms=enter,
                strip=K["strip"], box=(round(Z["left"]), round(Z["right"])), bottom_safe=round(Z["bottom"]),
                top_safe=round(Z["top"]), corner=tuple(round(c) for c in Z["corner"]), fit_px=round(fit),
                knobs={k: v for k, v in K.items() if k != "accent"})
