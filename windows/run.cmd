@echo off
rem Double-click launcher: prefers the bundled exe, falls back to the source venv.
setlocal
set "HERE=%~dp0"
set "ROOT=%~dp0.."
set "EXE=%ROOT%\dist\windows\EngHelper\EngHelper.exe"

if exist "%EXE%" (
    start "" "%EXE%"
    exit /b 0
)

if not exist "%HERE%.venv\Scripts\pythonw.exe" (
    echo EngHelper is not set up on this machine yet.
    echo Run windows\setup.cmd once, then try again.
    pause
    exit /b 1
)

start "" "%HERE%.venv\Scripts\pythonw.exe" "%HERE%main.py"
