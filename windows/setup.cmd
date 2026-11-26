@echo off
rem Double-click: create windows\.venv, install dependencies, restore the dictionary.
rem Extra arguments are passed to setup.ps1, e.g.  setup.cmd -Dev -Recreate
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
set "RC=%ERRORLEVEL%"
echo.
if not "%RC%"=="0" (
    echo Setup failed with exit code %RC%.
) else (
    echo Setup finished. Double-click windows\run.cmd to start EngHelper.
)
pause
exit /b %RC%
