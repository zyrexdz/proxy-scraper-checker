@echo off
setlocal
cd /d "%~dp0"

if exist "venv\Scripts\python.exe" (
    set "PY=venv\Scripts\python.exe"
) else (
    set "PY=python"
)

%PY% -c "import aiohttp, aiohttp_socks, rich" >nul 2>nul
if errorlevel 1 (
    echo Installing dependencies...
    %PY% -m pip install -q -r requirements.txt
)

%PY% main.py %*
endlocal