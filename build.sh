#!/usr/bin/env bash
# Собирает архив курса ИИ-монтаж-рилсов.zip (всё, кроме мусора) и кладёт его копию
# в course/downloads/ai-montage-files.zip — это файл по кнопке «Скачать монтажёр» на сайте.
# Запуск:  bash build.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
OUT="$ROOT/ИИ-монтаж-рилсов.zip"
python3 - "$ROOT" "$OUT" <<'PY'
import os, sys, zipfile, time, shutil
root, out = sys.argv[1], sys.argv[2]
SKIP_DIRS = {".git", ".venv", "__pycache__", "raw_work", ".netlify", "node_modules"}
SKIP_FILES = {".DS_Store", "Thumbs.db", "ИИ-монтаж-рилсов.zip"}
def skip_file(name):
    return name in SKIP_FILES or name.endswith(".pyc") or name.endswith(".zip") or name.startswith("._") or name.endswith(".tmp")
files = []
for dirpath, dirnames, filenames in os.walk(root):
    dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.endswith("_work"))
    for f in sorted(filenames):
        if skip_file(f):
            continue
        full = os.path.join(dirpath, f)
        if os.path.islink(full):
            continue
        files.append(os.path.relpath(full, root))
tmp = out + ".tmp"
with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
    for rel in files:
        full = os.path.join(root, rel)
        zi = zipfile.ZipInfo(rel.replace(os.sep, "/"), date_time=time.localtime(os.path.getmtime(full))[:6])
        zi.compress_type = zipfile.ZIP_DEFLATED
        zi.flag_bits |= 0x800  # имена в UTF-8
        mode = os.stat(full).st_mode
        zi.external_attr = (mode & 0xFFFF) << 16
        with open(full, "rb") as fh:
            z.writestr(zi, fh.read())
# Python при записи снимает флаг UTF-8 у чисто латинских имён — ставим бит 0x800 во всех заголовках вручную.
# Идём по структуре архива (центральный каталог и локальные заголовки), а не поиском сигнатур в данных.
import struct
raw = bytearray(open(tmp, "rb").read())
eocd = raw.rfind(b"PK\x05\x06")
count, cd_size, cd_off = struct.unpack_from("<HII", raw, eocd + 10)
p = cd_off
for _ in range(count):
    assert raw[p:p + 4] == b"PK\x01\x02"
    raw[p + 9] |= 0x08
    n, m, k = struct.unpack_from("<HHH", raw, p + 28)
    lho = struct.unpack_from("<I", raw, p + 42)[0]
    assert raw[lho:lho + 4] == b"PK\x03\x04"
    raw[lho + 7] |= 0x08
    p += 46 + n + m + k
open(tmp, "wb").write(raw)
os.replace(tmp, out)
dl = os.path.join(root, "course", "downloads")
if os.path.isdir(dl):
    shutil.copyfile(out, os.path.join(dl, "ai-montage-files.zip"))
print(f"Собрано: {out} — файлов: {len(files)}")
PY
python3 - "$OUT" <<'PY'
import sys, zipfile
z = zipfile.ZipFile(sys.argv[1])
names = z.namelist()
bad = z.testzip()
junk = [n for n in names if any(p in (".git", ".venv", "__pycache__", "raw_work", ".netlify") for p in n.split("/")) or n.endswith((".pyc", ".DS_Store")) or "/._" in "/" + n]
noflag = [i.filename for i in z.infolist() if not (i.flag_bits & 0x800)]
need = ["ОТКРОЙ_МЕНЯ.html", "tools/install_mac.sh", "tools/install_windows.ps1", "tools/check_setup.py", "tools/run.sh", "tools/run.bat"]
missing = [n for n in need if n not in names]
print(f"Проверка: файлов {len(names)}, testzip {'ok' if bad is None else bad}, мусор: {junk or 'нет'}, без UTF-8 флага: {noflag or 'нет'}, обязательные отсутствуют: {missing or 'нет'}")
sys.exit(1 if (bad or junk or noflag or missing) else 0)
PY
