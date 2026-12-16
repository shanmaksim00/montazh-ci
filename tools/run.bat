@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
rem Обёртка для Windows: перетащи видео на этот файл или запусти: run.bat ролик.mp4
if not exist "%~dp0.venv\Scripts\activate.bat" (
  echo Не нашёл окружение .venv — монтажёр ещё не установлен.
  echo Что делать: открой PowerShell в этой папке и выполни:  Set-ExecutionPolicy -Scope Process Bypass
  echo             потом:  .\install_windows.ps1
  pause
  exit /b 1
)
if "%~1"=="" (
  echo Перетащи видео на run.bat или запусти: run.bat ролик.mp4
  pause
  exit /b 2
)
call "%~dp0.venv\Scripts\activate.bat"
python "%~dp0montage.py" %*
pause
