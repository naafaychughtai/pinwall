# Builds dist\Pinwall.exe. Run from this folder:
#   powershell -ExecutionPolicy Bypass -File build.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) { py -3.12 -m venv .venv }
.\.venv\Scripts\python.exe -m pip install --quiet --upgrade pip
.\.venv\Scripts\python.exe -m pip install --quiet -r requirements.txt pyinstaller
.\.venv\Scripts\python.exe -m unittest discover tests
.\.venv\Scripts\python.exe -m pinwall.icon assets\pinwall.ico
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name Pinwall --icon assets\pinwall.ico `
    --collect-data customtkinter --hidden-import pystray._win32 `
    --collect-all webview `
    run_pinwall.pyw
Write-Host "Built dist\Pinwall.exe" -ForegroundColor Green
