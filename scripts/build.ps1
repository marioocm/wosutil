<#
.SYNOPSIS
    Builds the single-file WosUtil.exe.

.DESCRIPTION
    Reuses PyInstaller's work directory by default. Pass -Clean to discard the
    cache and rebuild from scratch.

.EXAMPLE
    .\scripts\build.ps1

.EXAMPLE
    .\scripts\build.ps1 -Clean
#>

param([switch]$Clean)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $Python)) {
    $Python = "python"
}

Write-Host "Fetching the pinned UI bundle..."
& $Python (Join-Path $Root "scripts\fetch_ui.py")
if ($LASTEXITCODE -ne 0) { throw "Could not fetch the UI bundle." }

$PyInstaller = Join-Path $Root ".venv\Scripts\pyinstaller.exe"
if (-not (Test-Path -LiteralPath $PyInstaller)) {
    $PyInstaller = Get-Command pyinstaller -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source
}
if (-not $PyInstaller) {
    throw "PyInstaller not found. Run: .venv\Scripts\pip install -e '.[dev]'"
}

Write-Host "Running PyInstaller ($PyInstaller)..."
$PyInstallerArgs = @("--noconfirm")
if ($Clean) { $PyInstallerArgs += "--clean" }
$PyInstallerArgs += (Join-Path $Root "wosutil.spec")
& $PyInstaller @PyInstallerArgs
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }
Write-Host "Done: $(Join-Path $Root 'dist\WosUtil.exe')"
