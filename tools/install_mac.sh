#!/usr/bin/env bash
# Установка ИИ-монтажёра на macOS (Intel и Apple Silicon). Запуск из папки tools:  bash install_mac.sh
# Платформа определяется через uname -m: arm64 — Apple Silicon, x86_64 — Intel.
set -e

ARCH="$(uname -m)"
echo "Компьютер: macOS, $ARCH"
case "$ARCH" in
  arm64)
    echo "Apple Silicon — ставится свежая версия автоматики резки пауз (auto-editor 31.12.0)."
    ;;
  x86_64)
    echo "⚠️  Intel-мак: для него есть только старая версия автоматики резки (auto-editor 29.3.1), склейки могут быть чуть грубее."
    echo "    Если на стыках слышны обрезанные слова — увеличь margin: в config.ini (блок [silence]) поставь margin = 0.25s,0.3s вместо 0.15s,0.2s."
    echo "    Если auto-editor не установится или упадёт, монтажёр сам переключится на встроенный резчик ffmpeg — монтаж не сломается."
    ;;
  *)
    echo "⚠️  Неизвестная архитектура $ARCH — продолжаю установку, при ошибке пришли скриншот."
    ;;
esac

if ! command -v brew >/dev/null 2>&1; then
  # Homebrew на Apple Silicon лежит в /opt/homebrew, на Intel — в /usr/local
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
    if [ -x "$b" ]; then eval "$("$b" shellenv)"; break; fi
  done
fi
if ! command -v brew >/dev/null 2>&1; then
  echo ""
  echo "❌ Нет Homebrew. Поставь его одной командой с сайта https://brew.sh и запусти этот скрипт снова."
  exit 1
fi
echo "Homebrew: $(brew --prefix)"

if [ "$ARCH" = "x86_64" ]; then
  echo "Ставлю ffmpeg и Python 3.12. На Intel-маке brew собирает python@3.12 из исходников: это 5–15 минут, это нормально — не прерывай."
else
  echo "Ставлю ffmpeg и Python 3.12 (готовые пакеты, обычно пара минут)."
fi
brew install ffmpeg python@3.12

PY312="$(brew --prefix python@3.12)/bin/python3.12"
if [ ! -x "$PY312" ]; then
  echo "❌ Python 3.12 не установился. Выполни: brew install python@3.12 — и запусти скрипт снова."
  exit 1
fi
echo "Python: $("$PY312" --version)"

DIR="$HOME/montazhnik"
mkdir -p "$DIR"
SRC="$(cd "$(dirname "$0")" && pwd)"
if [ "$SRC" != "$DIR" ]; then
  cp -R "$SRC/." "$DIR/"
fi
cd "$DIR"
"$PY312" -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
echo ""
set +e
python check_setup.py
RC=$?
set -e
echo ""
echo "Готово. Каждый раз перед работой:  cd ~/montazhnik && source .venv/bin/activate"
echo "Потом:  python montage.py ~/Desktop/мой_ролик.mp4"
echo "Если что-то красное — пришли скриншот, не выдумывай."
exit $RC
