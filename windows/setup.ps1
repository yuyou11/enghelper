<#
.SYNOPSIS
    Create windows\.venv and install the EngHelper Windows dependencies.

.DESCRIPTION
    Finds a Python >= 3.11 (preferring the py launcher), creates
    windows\.venv, installs runtime (and optionally build) dependencies from
    PyPI, then restores data\ecdict.db from the bundled xz snapshot.

    Run from anywhere:
        powershell -ExecutionPolicy Bypass -File windows\setup.ps1
        powershell -ExecutionPolicy Bypass -File windows\setup.ps1 -Dev -Mirror ""

.PARAMETER Python
    Explicit interpreter path; skips detection.

.PARAMETER Mirror
    pip index URL. Defaults to the Tsinghua mirror; pass "" for PyPI.

.PARAMETER Dev
    Also install windows\requirements-dev.txt (PyInstaller).

.PARAMETER Recreate
    Delete windows\.venv first.

.PARAMETER SkipDb
    Do not restore data\ecdict.db.
#>
[CmdletBinding()]
param(
    [string]$Python = "",
    [string]$Mirror = "https://pypi.tuna.tsinghua.edu.cn/simple",
    [switch]$Dev,
    [switch]$Recreate,
    [switch]$SkipDb
)

$ErrorActionPreference = "Stop"

$WindowsDir = $PSScriptRoot
$Root = Split-Path -Parent $WindowsDir
$Venv = Join-Path $WindowsDir ".venv"
$VenvPy = Join-Path $Venv "Scripts\python.exe"

function Test-Interpreter {
    param([string]$File, [string[]]$ArgList)

    if (-not (Get-Command $File -ErrorAction SilentlyContinue)) { return $null }
    try {
        $out = & $File @ArgList -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
    } catch {
        return $null
    }
    if ($LASTEXITCODE -ne 0 -or -not $out) { return $null }
    $raw = ($out | Select-Object -First 1).Trim()
    $version = $null
    if (-not [version]::TryParse($raw, [ref]$version)) { return $null }
    if ($version -lt [version]"3.11") {
        Write-Host "skip $File $($ArgList -join ' '): Python $version is too old (need >= 3.11)"
        return $null
    }
    return [pscustomobject]@{ File = $File; ArgList = $ArgList; Version = $version }
}

function Find-Interpreter {
    if ($Python) {
        $found = Test-Interpreter -File $Python -ArgList @()
        if (-not $found) { throw "cannot use -Python '$Python' (needs Python >= 3.11)" }
        return $found
    }
    $candidates = @()
    foreach ($version in @("3.14", "3.13", "3.12", "3.11")) {
        $candidates += , @("py", "-$version")
    }
    $candidates += , @("python", "")
    $candidates += , @("python3", "")

    foreach ($candidate in $candidates) {
        $file = $candidate[0]
        $argList = @()
        if ($candidate[1]) { $argList = @($candidate[1]) }
        $found = Test-Interpreter -File $file -ArgList $argList
        if ($found) { return $found }
    }
    throw "no Python >= 3.11 found. Install it with: winget install -e --id Python.Python.3.14"
}

Write-Host "EngHelper Windows setup"
Write-Host "  repository : $Root"
Write-Host "  virtualenv : $Venv"

$interpreter = Find-Interpreter
Write-Host "  python     : $($interpreter.File) $($interpreter.ArgList -join ' ') -> $($interpreter.Version)"

if ($Recreate -and (Test-Path $Venv)) {
    Write-Host "removing $Venv"
    Remove-Item -Recurse -Force $Venv
}

if (-not (Test-Path $VenvPy)) {
    Write-Host "==> creating virtualenv"
    $interpreterArgs = $interpreter.ArgList
    & $interpreter.File @interpreterArgs -m venv $Venv
    if ($LASTEXITCODE -ne 0) { throw "python -m venv failed" }
} else {
    Write-Host "==> reusing existing virtualenv"
}

& $VenvPy -m pip install --disable-pip-version-check --quiet --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed" }

$common = @("-m", "pip", "install", "--disable-pip-version-check", "--progress-bar", "off")
if ($Mirror) { $common += @("-i", $Mirror) }

Write-Host "==> installing runtime dependencies"
& $VenvPy @common -r (Join-Path $WindowsDir "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install -r windows\requirements.txt failed" }

if ($Dev) {
    Write-Host "==> installing build dependencies"
    & $VenvPy @common -r (Join-Path $WindowsDir "requirements-dev.txt")
    if ($LASTEXITCODE -ne 0) { throw "pip install -r windows\requirements-dev.txt failed" }
}

if (-not $SkipDb) {
    $db = Join-Path $Root "data\ecdict.db"
    if (Test-Path $db) {
        Write-Host "==> dictionary already present: $db"
    } else {
        Write-Host "==> restoring data\ecdict.db from data\ecdict.db.xz"
        & $VenvPy (Join-Path $Root "scripts\install_ecdict_db.py")
        if ($LASTEXITCODE -ne 0) { throw "scripts\install_ecdict_db.py failed" }
    }
}

Write-Host "==> checking imports"
& $VenvPy -c @"
import importlib.util, sys
required = ['PyQt6', 'numpy', 'requests', 'PIL', 'onnxruntime']
missing = [name for name in required if importlib.util.find_spec(name) is None]
print('python', sys.version.split()[0])
print('missing:', ', '.join(missing) if missing else 'none')
if 'onnxruntime' in missing:
    print('note: local PP-OCR is unavailable without onnxruntime; cloud/CLI paths still work')
"@

Write-Host ""
Write-Host "Done. Next steps:"
Write-Host "  run    : windows\.venv\Scripts\python.exe windows\main.py"
Write-Host "  tests  : `$env:QT_QPA_PLATFORM='offscreen'; windows\.venv\Scripts\python.exe -m unittest discover -s desktop\tests"
if ($Dev) {
    Write-Host "  exe    : powershell -ExecutionPolicy Bypass -File windows\scripts\build_exe.ps1"
}
