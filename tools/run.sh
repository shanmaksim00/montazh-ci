#!/usr/bin/env bash
# Обёртка: ./run.sh ролик.mp4  — сама включает окружение и запускает монтажёра.
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ ! -f "$DIR/.venv/bin/activate" ]; then
  echo "Не нашёл окружение .venv — монтажёр ещё не установлен."
  echo "Что делать: cd в папку tools и выполни: bash install_mac.sh"
  exit 1
fi
. "$DIR/.venv/bin/activate"
python "$DIR/montage.py" "$@"
