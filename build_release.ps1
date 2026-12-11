<#
.SYNOPSIS
    Albedolizer release build: exe + viewer + CLI + installer.

.DESCRIPTION
    Self-contained: creates the build venv and installs dependencies if missing.
    Cleans build/ dist/ dist_cli/ before building, so stale .pyc files can never
    end up in a release again.

.PARAMETER SkipViewer
    Do not rebuild viewer.exe (use the existing one or the backup).

.PARAMETER SkipCli
    Do not rebuild the headless CLI.

.PARAMETER NoInstaller
    Build the exe only, skip Inno Setup.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\build_release.ps1
#>
param(
    [switch]$SkipViewer,
    [switch]$SkipCli,
    [switch]$NoInstaller
)

# Native tools write progress to stderr; without this PS 5.1 treats it as a
# terminating error. Exit codes are checked explicitly by Assert-Ok.
$ErrorActionPreference = "Continue"

$Root = $PSScriptRoot
$BuildRoot = Join-Path $env:LOCALAPPDATA "AlbedolizerBuild"
$VenvDir = Join-Path $BuildRoot "venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"

function Write-Step($msg) {
    Write-Host ""
    Write-Host "=== $msg ===" -ForegroundColor Cyan
}

function Assert-Ok($code, $what) {
    if ($code -ne 0) { throw "$what failed with exit code $code" }
}

# -------------------------------------------------------------
# 0. Version from config.py
# -------------------------------------------------------------
$ConfigSrc = Get-Content (Join-Path $Root "config.py") -Raw -Encoding UTF8
$AppVersion = [regex]::Match($ConfigSrc, 'APP_VERSION\s*=\s*"([^"]+)"').Groups[1].Value
if (-not $AppVersion) { throw "Cannot read APP_VERSION from config.py" }
Write-Host "Albedolizer $AppVersion" -ForegroundColor Green
Write-Host "Project: $Root"

# -------------------------------------------------------------
# 0b. Windows version resource (generated from config.py)
# -------------------------------------------------------------
$p = $AppVersion.Split(".")
$v4 = "$($p[0]), $($p[1]), $($p[2]), 0"
$viText = @"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($v4), prodvers=($v4), mask=0x3f, flags=0x0,
    OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'INV.LVL'),
      StringStruct('FileDescription', 'Albedolizer - PBR Albedo Checker & Optimizer'),
      StringStruct('FileVersion', '$AppVersion'),
      StringStruct('InternalName', 'Albedolizer'),
      StringStruct('LegalCopyright', 'MIT License. INV.LVL, 2026'),
      StringStruct('OriginalFilename', 'Albedolizer.exe'),
      StringStruct('ProductName', 'Albedolizer'),
      StringStruct('ProductVersion', '$AppVersion')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"@
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText((Join-Path $Root "version_info.txt"), $viText, $utf8NoBom)

# -------------------------------------------------------------
# 1. Build environment
# -------------------------------------------------------------
if (-not (Test-Path $VenvPy)) {
    Write-Step "Creating build venv: $VenvDir"
    python -m venv $VenvDir
    Assert-Ok $LASTEXITCODE "python -m venv"
}

Write-Step "Checking build dependencies"
& $VenvPy -c "import PyInstaller, flet, flet_cli, flet_desktop, cv2, numpy, PIL, onnxruntime, moderngl, glfw, imgui_bundle" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing missing packages..." -ForegroundColor Yellow
    & $VenvPy -m pip install --quiet --disable-pip-version-check --upgrade pip
    & $VenvPy -m pip install --quiet --disable-pip-version-check `
        "flet==1.0.3" "flet-cli==1.0.3" "flet-desktop==1.0.3" `
        "numpy>=1.26" "pillow>=10" "opencv-python-headless>=4.8" `
        "onnxruntime>=1.16" "pyinstaller>=6.0" `
        "moderngl" "glfw" "imgui-bundle"
    Assert-Ok $LASTEXITCODE "pip install"
    & $VenvPy -c "import PyInstaller, flet, flet_cli, flet_desktop, cv2, numpy, PIL, onnxruntime, moderngl, glfw, imgui_bundle" 2>$null
    Assert-Ok $LASTEXITCODE "dependency check after install"
}

# Flet desktop client (Flutter) is required by the PyInstaller hook and runtime.
$FletClient = Join-Path $env:USERPROFILE ".flet\client\flet-desktop-full-1.0.3\flet\flet.exe"
if (-not (Test-Path $FletClient)) {
    Write-Host "Flet client 1.0.3 not found, launching the app once to download it..." -ForegroundColor Yellow
    Push-Location $Root
    try {
        $p = Start-Process -FilePath $VenvPy -ArgumentList "main.py" -PassThru
        Start-Sleep -Seconds 20
        Get-Process flet -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
        Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
    } finally { Pop-Location }
}

# -------------------------------------------------------------
# 2. Clean cache (the usual reason for a "stale" build)
# -------------------------------------------------------------
Write-Step "Cleaning build/, dist/, dist_cli/, __pycache__"
foreach ($d in @("build", "dist", "dist_cli", "build_cli")) {
    $p = Join-Path $Root $d
    if (Test-Path $p) { Remove-Item $p -Recurse -Force }
}
Get-ChildItem $Root -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
    ForEach-Object { Remove-Item $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }

# -------------------------------------------------------------
# 3. GUI application
# -------------------------------------------------------------
Write-Step "Building Albedolizer.exe (PyInstaller onefile)"
& $VenvPy -m PyInstaller --noconfirm --clean `
    --distpath (Join-Path $Root "dist") --workpath (Join-Path $Root "build") `
    (Join-Path $Root "Albedolizer.spec")
Assert-Ok $LASTEXITCODE "PyInstaller (Albedolizer)"

# -------------------------------------------------------------
# 4. Viewer
# -------------------------------------------------------------
$ViewerExe = Join-Path $Root "dist\viewer.exe"
if (-not $SkipViewer) {
    Write-Step "Building viewer.exe"
    & $VenvPy -m PyInstaller --noconfirm --clean `
        --distpath (Join-Path $Root "dist") --workpath (Join-Path $Root "build") `
        (Join-Path $Root "viewer.spec")
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "viewer.exe build failed, trying the backup"
        $bak = Join-Path $BuildRoot "viewer_backup.exe"
        if (Test-Path $bak) { Copy-Item $bak $ViewerExe -Force }
        else { throw "No viewer build and no backup" }
    }
}

# -------------------------------------------------------------
# 5. Headless CLI for engine add-ons (separate folder)
# -------------------------------------------------------------
if (-not $SkipCli) {
    Write-Step "Building albedolizer_cli.exe"
    & $VenvPy -m PyInstaller --noconfirm --clean `
        --distpath (Join-Path $Root "dist_cli") --workpath (Join-Path $Root "build_cli") `
        (Join-Path $Root "albedolizer_cli.spec")
    if ($LASTEXITCODE -ne 0) { Write-Warning "CLI build failed (not required for the installer)" }
}

# -------------------------------------------------------------
# 6. Runtime assets next to the exe (installer.iss expects them)
# -------------------------------------------------------------
Write-Step "Copying models and assets into dist\"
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
    if (-not (Test-Path $src)) { throw "Required file is missing: $f" }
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
if ($missing) { throw "Missing in dist: $($missing -join ', ')" }

# -------------------------------------------------------------
# 7. Installer (Inno Setup)
# -------------------------------------------------------------
if (-not $NoInstaller) {
    Write-Step "Looking for Inno Setup"
    $Iscc = $null
    foreach ($p in @(
        "C:\Program Files\Inno Setup 7\ISCC.exe",
        "C:\Program Files (x86)\Inno Setup 7\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe",
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe")) {
        if (Test-Path $p) { $Iscc = $p; break }
    }
    if (-not $Iscc) {
        throw "Inno Setup (ISCC.exe) not found. Install Inno Setup 6/7 or run with -NoInstaller"
    }

    Write-Host "ISCC: $Iscc"
    Push-Location $Root
    try {
        & $Iscc "installer.iss"
        Assert-Ok $LASTEXITCODE "ISCC"
    } finally { Pop-Location }
}

# -------------------------------------------------------------
# 8. Summary
# -------------------------------------------------------------
Write-Step "Done"
$exe = Join-Path $Root "dist\Albedolizer.exe"
if (Test-Path $exe) {
    $vi = (Get-Item $exe).VersionInfo
    "{0,-28} {1,8:N1} MB  version {2}" -f "dist\Albedolizer.exe", ((Get-Item $exe).Length/1MB), $vi.ProductVersion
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
