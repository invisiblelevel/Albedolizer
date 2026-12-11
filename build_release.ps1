<#
.SYNOPSIS
    Сборка релиза Albedolizer: exe + viewer + CLI + инсталлятор.

.DESCRIPTION
    Скрипт самодостаточный: если нет venv для сборки — создаст его и поставит
    зависимости. Чистит build/ dist/ dist_cli/ перед сборкой, чтобы в релиз
    не попадали старые .pyc (именно из-за кэша получалась «старая версия»).

.PARAMETER SkipViewer
    Не пересобирать viewer.exe (взять ранее собранный/бэкап).

.PARAMETER SkipCli
    Не пересобирать headless CLI.

.PARAMETER NoInstaller
    Только exe, без вызова Inno Setup.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\build_release.ps1
#>
param(
    [switch]$SkipViewer,
    [switch]$SkipCli,
    [switch]$NoInstaller
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
$BuildRoot = Join-Path $env:LOCALAPPDATA "AlbedolizerBuild"
$VenvDir = Join-Path $BuildRoot "venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"

function Write-Step($msg) {
    Write-Host ""
    Write-Host "=== $msg ===" -ForegroundColor Cyan
}

function Assert-Ok($code, $what) {
    if ($code -ne 0) { throw "$what завершился с кодом $code" }
}

# ─────────────────────────────────────────────────────────────
# 0. Версия из config.py
# ─────────────────────────────────────────────────────────────
$ConfigSrc = Get-Content (Join-Path $Root "config.py") -Raw -Encoding UTF8
$AppVersion = [regex]::Match($ConfigSrc, 'APP_VERSION\s*=\s*"([^"]+)"').Groups[1].Value
if (-not $AppVersion) { throw "Не удалось прочитать APP_VERSION из config.py" }
Write-Host "Albedolizer $AppVersion" -ForegroundColor Green
Write-Host "Проект: $Root"

# ─────────────────────────────────────────────────────────────
# 1. Окружение сборки
# ─────────────────────────────────────────────────────────────
if (-not (Test-Path $VenvPy)) {
    Write-Step "Создаю venv для сборки: $VenvDir"
    python -m venv $VenvDir
    Assert-Ok $LASTEXITCODE "python -m venv"
}

Write-Step "Проверяю зависимости сборки"
& $VenvPy -c "import PyInstaller, flet, flet_cli, flet_desktop, cv2, numpy, PIL, onnxruntime" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Ставлю недостающие пакеты..." -ForegroundColor Yellow
    & $VenvPy -m pip install --quiet --disable-pip-version-check --upgrade pip
    & $VenvPy -m pip install --quiet --disable-pip-version-check `
        "flet==1.0.3" "flet-cli==1.0.3" "flet-desktop==1.0.3" `
        "numpy>=1.26" "pillow>=10" "opencv-python-headless>=4.8" `
        "onnxruntime>=1.16" "pyinstaller>=6.0"
    Assert-Ok $LASTEXITCODE "pip install"
}

# Клиент Flet (Flutter) нужен и PyInstaller-хуку, и рантайму.
$FletClient = Join-Path $env:USERPROFILE ".flet\client\flet-desktop-full-1.0.3\flet\flet.exe"
if (-not (Test-Path $FletClient)) {
    Write-Host "Клиент flet 1.0.3 не найден, запускаю приложение один раз для догрузки..." -ForegroundColor Yellow
    Push-Location $Root
    try {
        $p = Start-Process -FilePath $VenvPy -ArgumentList "main.py" -PassThru
        Start-Sleep -Seconds 20
        Get-Process flet -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
        Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
    } finally { Pop-Location }
}

# ─────────────────────────────────────────────────────────────
# 2. Чистка кэша (главная причина «старой версии» в сборке)
# ─────────────────────────────────────────────────────────────
Write-Step "Чищу build/, dist/, dist_cli/, __pycache__"
foreach ($d in @("build", "dist", "dist_cli")) {
    $p = Join-Path $Root $d
    if (Test-Path $p) { Remove-Item $p -Recurse -Force }
}
Get-ChildItem $Root -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
    ForEach-Object { Remove-Item $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }

# ─────────────────────────────────────────────────────────────
# 3. GUI-приложение
# ─────────────────────────────────────────────────────────────
Write-Step "Собираю Albedolizer.exe (PyInstaller onefile)"
& $VenvPy -m PyInstaller --noconfirm --clean `
    --distpath (Join-Path $Root "dist") --workpath (Join-Path $Root "build") `
    (Join-Path $Root "Albedolizer.spec")
Assert-Ok $LASTEXITCODE "PyInstaller (Albedolizer)"

# ─────────────────────────────────────────────────────────────
# 4. Viewer
# ─────────────────────────────────────────────────────────────
$ViewerExe = Join-Path $Root "dist\viewer.exe"
if (-not $SkipViewer) {
    Write-Step "Собираю viewer.exe"
    & $VenvPy -m PyInstaller --noconfirm --clean `
        --distpath (Join-Path $Root "dist") --workpath (Join-Path $Root "build") `
        (Join-Path $Root "viewer.spec")
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "viewer.exe не собрался — пробую взять бэкап"
        $bak = Join-Path $BuildRoot "viewer_backup.exe"
        if (Test-Path $bak) { Copy-Item $bak $ViewerExe -Force }
        else { throw "Нет ни сборки viewer, ни бэкапа" }
    }
}

# ─────────────────────────────────────────────────────────────
# 5. CLI (headless, для аддонов) — в отдельную папку
# ─────────────────────────────────────────────────────────────
if (-not $SkipCli) {
    Write-Step "Собираю albedolizer_cli.exe"
    & $VenvPy -m PyInstaller --noconfirm --clean `
        --distpath (Join-Path $Root "dist_cli") --workpath (Join-Path $Root "build_cli") `
        (Join-Path $Root "albedolizer_cli.spec")
    if ($LASTEXITCODE -ne 0) { Write-Warning "CLI не собрался (не критично для инсталлятора)" }
}

# ─────────────────────────────────────────────────────────────
# 6. Ассеты рядом с exe (их ждёт installer.iss)
# ─────────────────────────────────────────────────────────────
Write-Step "Раскладываю модели и ассеты в dist\"
$Assets = @(
    "autolevels.exe",
    "clip_text_encoder.onnx",
    "clip_vision_int8.onnx",
    "free_xcittiny_wa14.onnx",
    "lutwithbgrid_fivek.onnx",
    "icon.ico",
    "manual.html",
    "NotoSansSC-VariableFont_wght.ttf",
    "env.png",
    "env_blur.png"
)
foreach ($f in $Assets) {
    $src = Join-Path $Root $f
    if (-not (Test-Path $src)) { throw "Не найден обязательный файл: $f" }
    Copy-Item $src (Join-Path $Root "dist\$f") -Force
}
foreach ($d in @("clip_tokenizer", "screenshots")) {
    $src = Join-Path $Root $d
    if (Test-Path $src) {
        Copy-Item $src (Join-Path $Root "dist\$d") -Recurse -Force
    }
}

$Need = @("Albedolizer.exe", "viewer.exe", "autolevels.exe",
          "clip_text_encoder.onnx", "clip_vision_int8.onnx",
          "free_xcittiny_wa14.onnx", "lutwithbgrid_fivek.onnx",
          "icon.ico", "manual.html", "NotoSansSC-VariableFont_wght.ttf",
          "env.png", "env_blur.png")
$missing = $Need | Where-Object { -not (Test-Path (Join-Path $Root "dist\$_")) }
if ($missing) { throw "В dist\ не хватает: $($missing -join ', ')" }

# ─────────────────────────────────────────────────────────────
# 7. Инсталлятор (Inno Setup)
# ─────────────────────────────────────────────────────────────
if (-not $NoInstaller) {
    Write-Step "Ищу Inno Setup"
    $Iscc = $null
    foreach ($p in @(
        "C:\Program Files\Inno Setup 7\ISCC.exe",
        "C:\Program Files (x86)\Inno Setup 7\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe",
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe")) {
        if (Test-Path $p) { $Iscc = $p; break }
    }
    if (-not $Iscc) {
        $reg = Get-ItemProperty "HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup*",
                                "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup*" `
               -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($reg -and $reg.InstallLocation) {
            $cand = Join-Path $reg.InstallLocation "ISCC.exe"
            if (Test-Path $cand) { $Iscc = $cand }
        }
    }
    if (-not $Iscc) { throw "Inno Setup (ISCC.exe) не найден. Установи Inno Setup 6/7 или запусти с -NoInstaller" }

    Write-Host "ISCC: $Iscc"
    Push-Location $Root
    try {
        & $Iscc "installer.iss"
        Assert-Ok $LASTEXITCODE "ISCC"
    } finally { Pop-Location }
}

# ─────────────────────────────────────────────────────────────
# 8. Итог
# ─────────────────────────────────────────────────────────────
Write-Step "Готово"
$exe = Join-Path $Root "dist\Albedolizer.exe"
if (Test-Path $exe) {
    $vi = (Get-Item $exe).VersionInfo
    "{0,-28} {1,8:N1} MB  версия {2}" -f "dist\Albedolizer.exe", ((Get-Item $exe).Length/1MB), $vi.ProductVersion
}
$viewer = Join-Path $Root "dist\viewer.exe"
if (Test-Path $viewer) {
    "{0,-28} {1,8:N1} MB" -f "dist\viewer.exe", ((Get-Item $viewer).Length/1MB)
}
$inst = Get-ChildItem (Join-Path $Root "installer_output") -Filter "*.exe" -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($inst) {
    "{0,-28} {1,8:N1} MB  {2}" -f $inst.Name, ($inst.Length/1MB), $inst.LastWriteTime
}
