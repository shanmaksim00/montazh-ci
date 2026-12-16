# Установка ИИ-монтажёра на Windows 10/11. Один прогон, без ручных шагов после.
# Запуск из PowerShell в папке tools:
#   Set-ExecutionPolicy -Scope Process Bypass
#   .\install_windows.ps1
$ErrorActionPreference = "Stop"
try { chcp 65001 > $null } catch {}
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"   # чтобы Python печатал по-русски и эмодзи, даже если консоль не в UTF-8

function Refresh-Path {
  # winget прописывает PATH в реестр, но текущее окно его не видит — подхватываем сами, без перезапуска окна
  $m = [System.Environment]::GetEnvironmentVariable("Path", "Machine")
  $u = [System.Environment]::GetEnvironmentVariable("Path", "User")
  $env:Path = "$m;$u;$env:LOCALAPPDATA\Microsoft\WindowsApps"
}

function Find-Py312 {
  Refresh-Path
  $cands = @()
  $launcher = Get-Command py -ErrorAction SilentlyContinue
  if ($launcher) {
    try {
      $p = & py -3.12 -c "import sys; print(sys.executable)" 2>$null
      if ($LASTEXITCODE -eq 0 -and $p) { $cands += $p.Trim() }
    } catch {}
  }
  $cands += (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe")
  $cands += (Join-Path $env:ProgramFiles "Python312\python.exe")
  foreach ($c in $cands) { if ($c -and (Test-Path $c)) { return $c } }
  return $null
}

Write-Host "Компьютер: Windows. Ставлю ffmpeg и Python 3.12 через winget."
if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
  Write-Host "❌ Не нашёл winget. Обнови «Установщик приложений» (App Installer) из Microsoft Store и запусти снова." -ForegroundColor Red
  Write-Host "Если что-то красное — пришли скриншот, не выдумывай."
  exit 1
}

Refresh-Path
if (Get-Command ffmpeg -ErrorAction SilentlyContinue) {
  Write-Host "ffmpeg уже стоит: $((Get-Command ffmpeg).Source)"
} else {
  winget install -e --id Gyan.FFmpeg --accept-source-agreements --accept-package-agreements
}

$py = Find-Py312
if ($py) {
  Write-Host "Python 3.12 уже стоит: $py"
} else {
  winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
  $py = Find-Py312
}
if (-not $py) {
  Write-Host "❌ Python 3.12 не нашёлся после установки. Закрой PowerShell, открой новое окно и запусти этот скрипт ещё раз." -ForegroundColor Red
  Write-Host "Если что-то красное — пришли скриншот, не выдумывай."
  exit 1
}
Write-Host "Python: $(& $py --version)"

$dir = Join-Path $env:USERPROFILE "montazhnik"
New-Item -ItemType Directory -Force -Path $dir | Out-Null
Copy-Item -Path (Join-Path $PSScriptRoot "*") -Destination $dir -Recurse -Force
Set-Location $dir

& $py -m venv .venv
$vpy = Join-Path $dir ".venv\Scripts\python.exe"
& $vpy -m pip install --upgrade pip
& $vpy -m pip install -r requirements.txt

Refresh-Path
Write-Host ""
& $vpy check_setup.py
$rc = $LASTEXITCODE

Write-Host ""
Write-Host "Готово. Как запускать:" -ForegroundColor Green
Write-Host "  1. Открой папку $dir"
Write-Host "  2. Перетащи видео на run.bat — или в PowerShell:  cd `$dir`; .\run.bat C:\путь\мой_ролик.mp4"
Write-Host "  Готовый рилс ляжет рядом с исходником: мой_ролик_reel.mp4"
Write-Host ""
Write-Host "Если в окне вместо русских букв кракозябры или ошибка про charmap — в этом же окне PowerShell выполни:"
Write-Host "  chcp 65001"
Write-Host "  `$env:PYTHONIOENCODING = `"utf-8`""
Write-Host "  [Console]::OutputEncoding = [System.Text.Encoding]::UTF8"
Write-Host "и запусти монтаж ещё раз. Через run.bat это делается само."
Write-Host "Если что-то красное — пришли скриншот, не выдумывай."
exit $rc
