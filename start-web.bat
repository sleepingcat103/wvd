@echo OFF
chcp 65001 >nul
setlocal
cd /d "%~dp0"

:: ============================================================
:: Start WvD browser (web) mode
:: Usage: start-web.bat [port]    (default port: 8765)
:: ============================================================

set "PORT=%~1"
if "%PORT%"=="" set "PORT=8765"

set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=py -3.10"

echo [INFO] Python : %PY%
echo [INFO] URL    : http://127.0.0.1:%PORT%
echo [INFO] Press Ctrl+C to stop the server.
echo.

:: Open the browser shortly after the server starts
start "" /b cmd /c "timeout /t 3 /nobreak >nul & start http://127.0.0.1:%PORT%"

%PY% src\main.py --web --port %PORT%
if errorlevel 1 (
    echo.
    echo [ERROR] Web server exited with an error.
    pause
)
endlocal
