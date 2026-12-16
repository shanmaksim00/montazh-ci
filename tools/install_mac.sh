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
  echo "Проверяю ffmpeg и Python 3.12. На Intel-маке brew собирает python@3.12 из исходников: это 5–15 минут, это нормально — не прерывай."
else
  echo "Проверяю ffmpeg и Python 3.12 (готовые пакеты, обычно пара минут)."
fi
has_subtitles() { [ -x "$1" ] && "$1" -hide_banner -filters 2>/dev/null | grep -q " subtitles "; }

# ffmpeg: если он уже есть и умеет субтитры — не ставим и не пересобираем
FF_NOW="$(command -v ffmpeg || true)"
if [ -n "$FF_NOW" ] && has_subtitles "$FF_NOW"; then
  echo "ffmpeg уже есть и умеет вшивать субтитры — пропускаю установку."
else
  # не обновляем уже установленные пакеты до новых версий: brew install без этого апгрейдит ffmpeg и на Intel собирает его из исходников
  HOMEBREW_NO_INSTALL_UPGRADE=1 brew install ffmpeg
fi

# Python 3.12: сначала ищем уже установленный (в PATH или через brew), ставим только если нет
PY312="$(command -v python3.12 || true)"
if [ -z "$PY312" ]; then
  BREW_PY="$(brew --prefix python@3.12 2>/dev/null)/bin/python3.12"
  if [ -x "$BREW_PY" ]; then
    PY312="$BREW_PY"
  fi
fi
if [ -n "$PY312" ] && [ -x "$PY312" ]; then
  echo "Python 3.12 уже есть ($PY312) — пропускаю установку."
else
  HOMEBREW_NO_INSTALL_UPGRADE=1 brew install python@3.12
  PY312="$(brew --prefix python@3.12)/bin/python3.12"
fi

if [ -z "$PY312" ] || [ ! -x "$PY312" ]; then
  PY312="$(brew --prefix python@3.12 2>/dev/null)/bin/python3.12"
fi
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

# --- libass: без фильтра subtitles ffmpeg не вшивает субтитры.
# Обычный brew ffmpeg собран без libass. Если так — кладём ffmpeg с libass прямо в .venv/bin:
# монтажёр и check_setup сначала ищут ffmpeg рядом со своим python, поэтому ручной PATH не нужен.
has_subs() { [ -x "$1" ] && "$1" -hide_banner -filters 2>/dev/null | grep -q " subtitles "; }
VENV_BIN="$DIR/.venv/bin"
if has_subs "$VENV_BIN/ffmpeg"; then
  echo "ffmpeg с libass уже лежит в окружении курса: $VENV_BIN/ffmpeg"
elif has_subs "$(brew --prefix)/bin/ffmpeg"; then
  echo "brew ffmpeg умеет вшивать субтитры (libass)."
else
  echo "brew ffmpeg собран без libass (не умеет вшивать субтитры) — ставлю ffmpeg с libass в окружение курса."
  GOT_FULL=0
  if [ "$ARCH" = "arm64" ]; then
    # Apple Silicon: у ffmpeg-full есть готовый пакет (bottle), ставится быстро; он keg-only и не мешает обычному ffmpeg
    if HOMEBREW_NO_INSTALL_UPGRADE=1 brew install ffmpeg-full; then
      FULL="$(brew --prefix ffmpeg-full)/bin"
      if has_subs "$FULL/ffmpeg"; then
        ln -sf "$FULL/ffmpeg" "$VENV_BIN/ffmpeg"
        [ -x "$FULL/ffprobe" ] && ln -sf "$FULL/ffprobe" "$VENV_BIN/ffprobe"
        GOT_FULL=1
      fi
    fi
  fi
  if [ "$GOT_FULL" = 0 ] && [ "$ARCH" = "x86_64" ]; then
    # Intel: ffmpeg-full собирается из исходников вместе с ~47 зависимостями (часы), поэтому берём
    # готовую статическую сборку evermeet.cx с libass (~25 МБ на ffmpeg и ffprobe)
    TMPD="$(mktemp -d)"
    if curl -fsSL --retry 3 -o "$TMPD/ffmpeg.zip" "https://evermeet.cx/ffmpeg/ffmpeg-9.1.zip" && unzip -o -q "$TMPD/ffmpeg.zip" -d "$TMPD"; then
      curl -fsSL --retry 3 -o "$TMPD/ffprobe.zip" "https://evermeet.cx/ffmpeg/ffprobe-9.1.zip" && unzip -o -q "$TMPD/ffprobe.zip" -d "$TMPD" || true
      xattr -d com.apple.quarantine "$TMPD/ffmpeg" "$TMPD/ffprobe" 2>/dev/null || true
      chmod +x "$TMPD/ffmpeg"
      if has_subs "$TMPD/ffmpeg"; then
        cp "$TMPD/ffmpeg" "$VENV_BIN/ffmpeg"
        [ -x "$TMPD/ffprobe" ] && cp "$TMPD/ffprobe" "$VENV_BIN/ffprobe" && chmod +x "$VENV_BIN/ffprobe"
      fi
    fi
    rm -rf "$TMPD"
  fi
  if has_subs "$VENV_BIN/ffmpeg"; then
    echo "Готово: ffmpeg с libass лежит в $VENV_BIN/ffmpeg ($("$VENV_BIN/ffmpeg" -version | head -1 | cut -c1-40))."
  else
    echo "⚠️  Не удалось поставить ffmpeg с libass. Монтаж без субтитров работает (--no-subs)."
    echo "    Если что-то красное — пришли скриншот, не выдумывай."
  fi
fi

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
