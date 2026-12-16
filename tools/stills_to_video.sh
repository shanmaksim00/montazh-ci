#!/usr/bin/env bash
# Урок 7: превращает озвучку (mp3/wav) + одну картинку в видео, чтобы прогнать через montage.py
# Использование: bash stills_to_video.sh голос.mp3 картинка.jpg выход.mp4
set -euo pipefail
fail() { echo "" >&2; echo "❌ $1" >&2; echo "   Что делать: $2" >&2; c=$3; [ -n "$c" ] || c=2; exit "$c"; }
command -v ffmpeg >/dev/null 2>&1 || fail "Не нашёл ffmpeg." "Mac: brew install ffmpeg   |   Linux: sudo apt install ffmpeg   |   Windows (Git Bash): winget install Gyan.FFmpeg" 2
[ "$#" -ge 3 ] || fail "Не хватает параметров." "Пример: bash stills_to_video.sh голос.mp3 картинка.jpg выход.mp4" 2
[ -f "$1" ] || fail "Не нашёл аудио: $1" "Проверь путь и имя файла (путь с пробелами бери в кавычки)." 2
[ -f "$2" ] || fail "Не нашёл картинку: $2" "Проверь путь и имя файла (jpg или png)." 2
ERR="$(mktemp)"
if ! ffmpeg -y -loglevel error -loop 1 -framerate 30 -i "$2" -i "$1" \
  -vf "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,format=yuv420p" \
  -c:v libx264 -tune stillimage -crf 22 -c:a aac -b:a 192k -shortest "$3" 2>"$ERR"; then
  if grep -qi "no space left" "$ERR"; then fail "Закончилось место на диске." "Освободи место и запусти ещё раз." 4; fi
  if grep -qiE "invalid data|moov atom" "$ERR"; then fail "Не получилось прочитать аудио или картинку (файл повреждён или не тот формат)." "Проверь, что оба файла открываются; подходят mp3/wav и jpg/png." 2; fi
  fail "ffmpeg завершился с ошибкой: $(tail -n 2 "$ERR" | tr '\n' ' ')" "Проверь оба файла и права на запись в папку результата." 5
fi
rm -f "$ERR"
echo "Готово: $3"
