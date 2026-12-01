#Requires -Version 5.1
<#
.SYNOPSIS
    Installs SelectiveRemoteAccess into a local virtual environment (.venv)
    and creates launcher scripts that activate the venv automatically.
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

# ── 2. Create virtual environment ────────────────────────────────────────────
$venvDir    = Join-Path $PSScriptRoot ".venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"

if (Test-Path $venvPython) {
    Write-Host "Virtual environment already exists — reusing it." -ForegroundColor Green
} else {
    Write-Host ""
    Write-Host "Creating virtual environment in .venv ..." -ForegroundColor Yellow
    & $python -m venv $venvDir
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Failed to create virtual environment." -ForegroundColor Red
        exit 1
    }
    Write-Host "  .venv created." -ForegroundColor Green
}

# ── 3. Upgrade pip inside the venv ───────────────────────────────────────────
Write-Host ""
Write-Host "Upgrading pip..." -ForegroundColor Yellow
& $venvPython -m pip install --upgrade pip --quiet

# ── 4. Install requirements ───────────────────────────────────────────────────
$reqFile = Join-Path $PSScriptRoot "requirements.txt"
if (-not (Test-Path $reqFile)) {
    Write-Host "requirements.txt not found. Run from the project folder." -ForegroundColor Red
    exit 1
}

Write-Host "Installing packages from requirements.txt..." -ForegroundColor Yellow
& $venvPython -m pip install -r $reqFile
if ($LASTEXITCODE -ne 0) {
    Write-Host "pip install failed. Check the error above." -ForegroundColor Red
    exit 1
}

# ── 5. pywin32 post-install ───────────────────────────────────────────────────
# After 'pip install pywin32' the DLLs must be copied into the right place.
# pywin32_postinstall.py -install does exactly that and lives in the venv's Scripts folder.
Write-Host ""
Write-Host "Running pywin32 post-install..." -ForegroundColor Yellow
$postInstallScript = Join-Path $venvDir "Scripts\pywin32_postinstall.py"
if (Test-Path $postInstallScript) {
    & $venvPython $postInstallScript -install
    if ($LASTEXITCODE -eq 0) {
        Write-Host "  pywin32 post-install done." -ForegroundColor Green
    } else {
        Write-Host "  pywin32 post-install reported an error — continuing anyway." -ForegroundColor Yellow
    }
} else {
    Write-Host "  pywin32_postinstall.py not found in .venv\Scripts — skipping." -ForegroundColor Yellow
}

# ── 6. Verify pywin32 works ───────────────────────────────────────────────────
Write-Host ""
Write-Host "Verifying pywin32..." -ForegroundColor Yellow
$check = & $venvPython -c "import win32api; print('OK')" 2>&1
if ($check -eq "OK") {
    Write-Host "  pywin32 import OK." -ForegroundColor Green
} else {
    Write-Host "  WARNING: pywin32 import failed: $check" -ForegroundColor Red
    Write-Host "  Try running this script as Administrator, or see:" -ForegroundColor Red
    Write-Host "  https://github.com/mhammond/pywin32#installing" -ForegroundColor Red
}

# ── 7. Create .bat launchers ──────────────────────────────────────────────────
$serverBat = Join-Path $PSScriptRoot "start-server.bat"
$clientBat = Join-Path $PSScriptRoot "start-client.bat"

@"
@echo off
title SelectiveRemoteAccess - SERVER
call "%~dp0.venv\Scripts\activate.bat"
echo Starting server on port 8765...
python "%~dp0server.py"
pause
"@ | Set-Content $serverBat -Encoding ASCII

@"
@echo off
title SelectiveRemoteAccess - CLIENT
call "%~dp0.venv\Scripts\activate.bat"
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
