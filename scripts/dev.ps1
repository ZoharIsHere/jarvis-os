# Development run on Windows: creates build\venv, installs the full core requirements,
# starts `python -m core` in dev mode, then launches the Tauri dev window.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 [-Python py -3.11]
param(
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Build = Join-Path $Root "build"
$Venv = Join-Path $Build "venv"
$VPy = Join-Path $Venv "Scripts\python.exe"
New-Item -ItemType Directory -Force -Path $Build | Out-Null

if (-not (Test-Path $VPy)) {
    & $Python -m venv $Venv
    if ($LASTEXITCODE -ne 0) { throw "venv creation failed" }
}

& $VPy -m pip install --quiet --upgrade pip
& $VPy scripts\ci_requirements.py --full --out build\dev-requirements.txt
if ($LASTEXITCODE -ne 0) { throw "requirement merge failed" }
& $VPy -m pip install --quiet -r build\dev-requirements.txt
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

$env:JARVIS_DEV = "1"
$core = Start-Process -FilePath $VPy -ArgumentList "-m", "core" -WorkingDirectory $Root -PassThru -NoNewWindow

try {
    Set-Location (Join-Path $Root "desktop")
    if (-not (Test-Path "node_modules")) {
        if (Test-Path "package-lock.json") { npm ci } else { npm install }
        if ($LASTEXITCODE -ne 0) { throw "npm install failed" }
    }
    npm run tauri dev
} finally {
    if ($core -and -not $core.HasExited) { Stop-Process -Id $core.Id -Force }
    Set-Location $Root
}
