#!/usr/bin/env bash
# Делает тестовое видео «с паузами и повтором фразы», чтобы проверить пайплайн без своего ролика.
# Нужен espeak-ng (Mac: brew install espeak-ng; Linux: apt install espeak-ng) и ffmpeg.
set -euo pipefail
fail() { echo "" >&2; echo "❌ $1" >&2; echo "   Что делать: $2" >&2; c=$3; [ -n "$c" ] || c=2; exit "$c"; }
command -v ffmpeg >/dev/null 2>&1 || fail "Не нашёл ffmpeg." "Mac: brew install ffmpeg   |   Linux: sudo apt install ffmpeg" 2
command -v espeak-ng >/dev/null 2>&1 || fail "Не нашёл espeak-ng — им делается голос для тестового ролика." "Mac: brew install espeak-ng   |   Linux: sudo apt install espeak-ng. Можно и без него: возьми любой свой короткий ролик." 2
OUT="${1:-sample_raw.mp4}"
TMP="$(mktemp -d)"
cd "$TMP"
S1="Привет! Сегодня покажу, как смонтировать рилс без монтажёра."
S2="Первое. Режем паузы автоматически."
S3="Второе. Добавляем субтитры по словам."
S4="Третье. Рендерим вертикальное видео для рилс."
: > list.txt
i=0
for t in "$S1" "$S2" "$S2" "$S3" "$S4"; do   # S2 дважды = «повторный дубль»
  i=$((i+1))
  espeak-ng -v ru -s 150 -w s$i.wav "$t"
  ffmpeg -y -loglevel error -i s$i.wav -ar 44100 -ac 1 p$i.wav
  ffmpeg -y -loglevel error -f lavfi -i anullsrc=r=44100:cl=mono -t 1.6 sil$i.wav   # пауза 1.6 с
  echo "file 'p$i.wav'" >> list.txt
  echo "file 'sil$i.wav'" >> list.txt
done
ffmpeg -y -loglevel error -f concat -safe 0 -i list.txt -c copy speech.wav
D=$(ffprobe -v error -show_entries format=duration -of csv=p=0 speech.wav)
ffmpeg -y -loglevel error -f lavfi -i "gradients=size=1920x1080:rate=30:c0=0x1b0f33:c1=0x4a1546:c2=0x7a1f4f:nb_colors=3:speed=0.02:seed=7" -i speech.wav -t "$D" \
  -c:v libx264 -preset veryfast -crf 30 -pix_fmt yuv420p -c:a aac -b:a 128k -shortest sample_raw.mp4
cd - >/dev/null
mv "$TMP/sample_raw.mp4" "$OUT"
rm -rf "$TMP"
echo "Готово: $OUT"
