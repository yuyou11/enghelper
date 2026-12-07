<#
.SYNOPSIS
    Build dist\windows\EngHelper\EngHelper.exe with PyInstaller.

.DESCRIPTION
    Requires the dev environment (windows\setup.ps1 -Dev).  The bundle is a
    one-directory build: EngHelper.exe plus _internal\ with Qt, the 118 MB
    ECDICT database and the PP-OCR models.

    powershell -ExecutionPolicy Bypass -File windows\scripts\build_exe.ps1
    powershell -ExecutionPolicy Bypass -File windows\scripts\build_exe.ps1 -Installer

.PARAMETER Installer
    Also compile windows\packaging\enghelper.iss with Inno Setup (ISCC.exe).

.PARAMETER SkipDb
    Do not restore data\ecdict.db when it is missing.
#>
[CmdletBinding()]
param(
    [switch]$Installer,
    [switch]$SkipDb
)

$ErrorActionPreference = "Stop"

$WindowsDir = Split-Path -Parent $PSScriptRoot
$Root = Split-Path -Parent $WindowsDir
$VenvPy = Join-Path $WindowsDir ".venv\Scripts\python.exe"
$DistDir = Join-Path $Root "dist\windows"
$WorkDir = Join-Path $WindowsDir "build\pyinstaller"
$ExePath = Join-Path $DistDir "EngHelper\EngHelper.exe"

if (-not (Test-Path $VenvPy)) {
    throw "missing $VenvPy - run: powershell -ExecutionPolicy Bypass -File windows\setup.ps1 -Dev"
}

$db = Join-Path $Root "data\ecdict.db"
$fuzzy = Join-Path $Root "data\fuzzy.bin"
if (-not $SkipDb) {
    if (-not (Test-Path $db)) {
        Write-Host "==> restoring data\ecdict.db"
        & $VenvPy (Join-Path $Root "scripts\install_ecdict_db.py")
        if ($LASTEXITCODE -ne 0) { throw "cannot restore the dictionary" }
    }
    if (-not (Test-Path $fuzzy) -or
        (Get-Item $fuzzy).LastWriteTime -lt (Get-Item $db).LastWriteTime) {
        Write-Host "==> generating data\fuzzy.bin"
        & $VenvPy (Join-Path $Root "scripts\build_fuzzy_index.py")
        if ($LASTEXITCODE -ne 0) { throw "cannot build the fuzzy lookup index" }
    }
}

Write-Host "==> generating the window icon"
& $VenvPy (Join-Path $WindowsDir "packaging\make_icon.py")
if ($LASTEXITCODE -ne 0) { throw "make_icon.py failed" }

Write-Host "==> running PyInstaller"
& $VenvPy -m PyInstaller `
    --noconfirm --clean `
    (Join-Path $WindowsDir "packaging\enghelper.spec") `
    --distpath $DistDir `
    --workpath $WorkDir
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

if (-not (Test-Path $ExePath)) { throw "expected $ExePath after the build" }

$directory = Split-Path -Parent $ExePath
$totalMb = [math]::Round(((Get-ChildItem -Recurse -File $directory | Measure-Object Length -Sum).Sum / 1MB), 1)
$exeMb = [math]::Round(((Get-Item $ExePath).Length / 1MB), 1)
$sha = (Get-FileHash -Algorithm SHA256 $ExePath).Hash.ToLower()

Write-Host ""
Write-Host "built      : $ExePath"
Write-Host "exe size   : $exeMb MB"
Write-Host "bundle size: $totalMb MB"
Write-Host "sha256     : $sha"

if ($Installer) {
    $iscc = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Inno Setup 6\ISCC.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $iscc) {
        $command = Get-Command iscc.exe -ErrorAction SilentlyContinue
        if ($command) { $iscc = $command.Source }
    }
    if (-not $iscc) {
        Write-Warning "ISCC.exe not found; install Inno Setup 6 or skip -Installer"
    } else {
        Write-Host "==> building the installer with $iscc"
        & $iscc (Join-Path $WindowsDir "packaging\enghelper.iss")
        if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
        Get-ChildItem (Join-Path $Root "dist") -Filter "EngHelper-Setup-*.exe" -Recurse |
            Select-Object FullName, @{n = "MB"; e = { [math]::Round($_.Length / 1MB, 1) } } |
            Format-Table -AutoSize
    }
}
