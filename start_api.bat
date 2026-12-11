@echo off
setlocal
cd /d "%~dp0"

set "SUPERVISOR=%~dp0scripts\docuflow_backend_supervisor.ps1"
if not defined LOCALAPPDATA set "LOCALAPPDATA=%USERPROFILE%\AppData\Local"
if not exist "%SUPERVISOR%" (
    echo ERROR: The DocuFlow backend startup helper is missing.
    exit /b 1
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%SUPERVISOR%" -Mode Ensure -ProjectRoot "%~dp0."
exit /b %ERRORLEVEL%
