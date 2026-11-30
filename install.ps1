#Requires -Version 5.1
<#
.SYNOPSIS
    Installs SelectiveRemoteAccess dependencies and creates launcher scripts.
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

Write-Host ""
Write-Host "=== SelectiveRemoteAccess Installer ===" -ForegroundColor Cyan
Write-Host ""

# ── 1. Python check ──────────────────────────────────────────────────────────
$python = $null
foreach ($cmd in @("python", "python3", "py")) {
    try {
        $ver = & $cmd --version 2>&1
        if ($ver -match "Python 3\.(1[0-9]|[89])") {
            $python = $cmd
            Write-Host "Found: $ver  ($cmd)" -ForegroundColor Green
            break
        }
    } catch { }
}

if (-not $python) {
    Write-Host "Python 3.8+ not found." -ForegroundColor Red
    Write-Host "Download it from https://python.org/downloads/ and re-run this script."
    exit 1
}

# ── 2. pip upgrade ───────────────────────────────────────────────────────────
Write-Host ""
Write-Host "Upgrading pip..." -ForegroundColor Yellow
& $python -m pip install --upgrade pip --quiet

# ── 3. Install requirements ──────────────────────────────────────────────────
$reqFile = Join-Path $PSScriptRoot "requirements.txt"
if (-not (Test-Path $reqFile)) {
    Write-Host "requirements.txt not found. Run from the project folder." -ForegroundColor Red
    exit 1
}

Write-Host "Installing packages from requirements.txt..." -ForegroundColor Yellow
& $python -m pip install -r $reqFile
if ($LASTEXITCODE -ne 0) {
    Write-Host "pip install failed. Check the error above." -ForegroundColor Red
    exit 1
}

# ── 4. pywin32 post-install hook ─────────────────────────────────────────────
Write-Host ""
Write-Host "Running pywin32 post-install..." -ForegroundColor Yellow
try {
    & $python -c "import win32api" 2>$null
} catch {
    # Try running the pywin32 post-install script
    $sitePackages = & $python -c "import site; print(site.getsitepackages()[0])"
    $postInstall  = Join-Path $sitePackages "pywin32_system32"
    if (Test-Path $postInstall) {
        Write-Host "  pywin32 system files found."
    }
    # pywin32_postinstall.py path
    $script = Join-Path $sitePackages "..\Scripts\pywin32_postinstall.py" | Resolve-Path -ErrorAction SilentlyContinue
    if ($script) {
        & $python $script -install 2>$null
    }
}

# ── 5. Create .bat launchers ──────────────────────────────────────────────────
$serverBat = Join-Path $PSScriptRoot "start-server.bat"
$clientBat = Join-Path $PSScriptRoot "start-client.bat"

@"
@echo off
title SelectiveRemoteAccess - SERVER
echo Starting server on port 8765...
python "%~dp0server.py"
pause
"@ | Set-Content $serverBat -Encoding ASCII

@"
@echo off
title SelectiveRemoteAccess - CLIENT
python "%~dp0client.py"
"@ | Set-Content $clientBat -Encoding ASCII

Write-Host ""
Write-Host "=== Installation complete ===" -ForegroundColor Green
Write-Host ""
Write-Host "  On the host machine  :  double-click  start-server.bat"
Write-Host "  On your machine      :  double-click  start-client.bat"
Write-Host "                       or open          client.html  in a browser"
Write-Host ""
Write-Host "See USER_MANUAL.md for full instructions." -ForegroundColor Cyan
Write-Host ""
