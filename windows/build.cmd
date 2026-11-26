@echo off
rem Double-click: build dist\windows\EngHelper\EngHelper.exe (needs setup.cmd -Dev once).
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\build_exe.ps1" %*
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" (
    echo Build finished: dist\windows\EngHelper\EngHelper.exe
) else (
    echo Build failed with exit code %RC%.
)
pause
exit /b %RC%
