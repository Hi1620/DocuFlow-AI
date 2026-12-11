@echo off
setlocal
cd /d "%~dp0"

set "FRONTEND=%~dp0frontend"
set "SUPERVISOR=%~dp0scripts\docuflow_backend_supervisor.ps1"
if not defined LOCALAPPDATA set "LOCALAPPDATA=%USERPROFILE%\AppData\Local"

if not exist "%FRONTEND%\node_modules\vite\bin\vite.js" (
    echo ERROR: Frontend dependencies are not installed.
    echo From the project directory, run: npm --prefix frontend install
    exit /b 1
)
if not exist "%SUPERVISOR%" (
    echo ERROR: The DocuFlow backend startup helper is missing.
    exit /b 1
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%SUPERVISOR%" -Mode Ensure -ProjectRoot "%~dp0."
if errorlevel 1 exit /b 1

curl.exe --fail --silent --max-time 2 http://127.0.0.1:5173/ >nul 2>nul
if errorlevel 1 goto frontend_not_ready
call :frontend_contract_ready
if not errorlevel 1 goto frontend_ready

:frontend_not_ready
netstat -ano | findstr /R /C:":5173 .*LISTENING" >nul
if errorlevel 1 (
    echo Starting the React frontend...
    powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$front = '%FRONTEND%'; Start-Process -FilePath $env:ComSpec -ArgumentList '/d /k npm run dev -- --port 5173 --strictPort' -WorkingDirectory $front -WindowStyle Minimized"
    if errorlevel 1 (
        echo ERROR: Could not start the React frontend.
        exit /b 1
    )
)

set "FRONTEND_ATTEMPTS=0"
:wait_for_frontend
timeout /t 1 /nobreak >nul
curl.exe --fail --silent --max-time 2 http://127.0.0.1:5173/ >nul 2>nul
if errorlevel 1 goto frontend_wait_retry
call :frontend_contract_ready
if errorlevel 1 goto frontend_wait_retry
goto frontend_ready

:frontend_wait_retry
set /a FRONTEND_ATTEMPTS+=1
if %FRONTEND_ATTEMPTS% LSS 30 goto wait_for_frontend
echo ERROR: React did not become ready with the DocuFlow API proxy on port 5173.
echo No process was stopped. Review the frontend window and verify its API proxy target.
exit /b 1

:frontend_ready
echo DocuFlow AI is ready at http://127.0.0.1:5173
start "" "http://127.0.0.1:5173"
exit /b 0

:frontend_contract_ready
set "FRONTEND_API_HEALTH_STATUS="
for /f "delims=" %%S in ('curl.exe --silent --output NUL --write-out "%%{http_code}" --max-time 3 http://127.0.0.1:5173/api/v1/health') do set "FRONTEND_API_HEALTH_STATUS=%%S"
if not "%FRONTEND_API_HEALTH_STATUS%"=="200" exit /b 1
set "FRONTEND_API_CSRF_STATUS="
for /f "delims=" %%S in ('curl.exe --silent --output NUL --write-out "%%{http_code}" --max-time 3 http://127.0.0.1:5173/api/v1/auth/csrf') do set "FRONTEND_API_CSRF_STATUS=%%S"
if not "%FRONTEND_API_CSRF_STATUS%"=="200" exit /b 1
set "FRONTEND_API_SESSION_STATUS="
for /f "delims=" %%S in ('curl.exe --silent --output NUL --write-out "%%{http_code}" --max-time 3 http://127.0.0.1:5173/api/v1/auth/me') do set "FRONTEND_API_SESSION_STATUS=%%S"
if not "%FRONTEND_API_SESSION_STATUS%"=="401" exit /b 1
exit /b 0
