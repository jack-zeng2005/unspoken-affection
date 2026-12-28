@echo off
setlocal
cd /d "%~dp0"

set "PY_CMD="
where py >nul 2>nul
if not errorlevel 1 (
    py -3.14 -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PY_CMD=py -3.14"
)
if not defined PY_CMD (
    where python >nul 2>nul
    if not errorlevel 1 (
        python -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 14) else 1)" >nul 2>nul
        if not errorlevel 1 set "PY_CMD=python"
    )
)
if not defined PY_CMD (
    echo [ERROR] Python 3.14 was not found. Install 64-bit Python 3.14 and retry.
    exit /b 1
)

echo [1/3] Preparing the local .venv environment...
%PY_CMD% -m venv ".venv"
if errorlevel 1 goto :failed

echo [2/3] Installing dependencies from requirements.txt...
".venv\Scripts\python.exe" -m pip install --no-cache-dir --only-binary=:all: --disable-pip-version-check --no-input --requirement "requirements.txt"
if errorlevel 1 goto :failed

> ".venv\.wuyan-deps-ok" echo ok
echo [3/3] Ready. Start the app with run.bat.
exit /b 0

:failed
echo.
echo [ERROR] Setup failed. Check the Python installation and network connection, then rerun setup.bat.
exit /b 1
