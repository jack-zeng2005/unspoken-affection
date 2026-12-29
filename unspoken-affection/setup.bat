@echo off
setlocal
cd /d "%~dp0"

set "PY_VERSION_CHECK=import sys, struct; raise SystemExit(0 if (3, 8) <= sys.version_info[:2] <= (3, 14) and struct.calcsize('P') == 8 else 1)"
set "PY_CMD="

py -3.14 -c "%PY_VERSION_CHECK%" >nul 2>nul
if not errorlevel 1 (
    set "PY_CMD=py -3.14"
    goto :have_python
)
py -3.13 -c "%PY_VERSION_CHECK%" >nul 2>nul
if not errorlevel 1 (
    set "PY_CMD=py -3.13"
    goto :have_python
)
py -3.12 -c "%PY_VERSION_CHECK%" >nul 2>nul
if not errorlevel 1 (
    set "PY_CMD=py -3.12"
    goto :have_python
)
py -3.11 -c "%PY_VERSION_CHECK%" >nul 2>nul
if not errorlevel 1 (
    set "PY_CMD=py -3.11"
    goto :have_python
)
py -3.10 -c "%PY_VERSION_CHECK%" >nul 2>nul
if not errorlevel 1 (
    set "PY_CMD=py -3.10"
    goto :have_python
)
py -3.9 -c "%PY_VERSION_CHECK%" >nul 2>nul
if not errorlevel 1 (
    set "PY_CMD=py -3.9"
    goto :have_python
)
py -3.8 -c "%PY_VERSION_CHECK%" >nul 2>nul
if not errorlevel 1 (
    set "PY_CMD=py -3.8"
    goto :have_python
)

where python >nul 2>nul
if errorlevel 1 goto :no_python
python -c "%PY_VERSION_CHECK%" >nul 2>nul
if errorlevel 1 goto :no_python
set "PY_CMD=python"

:have_python
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "%PY_VERSION_CHECK%" >nul 2>nul
    if errorlevel 1 (
        echo [INFO] Rebuilding .venv for a supported Python version...
        rmdir /s /q ".venv"
    )
)

echo [1/4] Preparing the local .venv environment...
%PY_CMD% -m venv ".venv"
if errorlevel 1 goto :failed

set "PY_MINOR="
for /f %%i in ('.venv\Scripts\python.exe -c "import sys; print(sys.version_info[1])"') do set "PY_MINOR=%%i"
set "REQ_FILE=requirements.txt"
if "%PY_MINOR%"=="8" set "REQ_FILE=requirements-py38.txt"
if "%PY_MINOR%"=="9" set "REQ_FILE=requirements-py39-310.txt"
if "%PY_MINOR%"=="10" set "REQ_FILE=requirements-py39-310.txt"

if not "%REQ_FILE%"=="requirements.txt" (
    echo Preparing legacy dependency antlr4-python3-runtime 4.9.3...
    ".venv\Scripts\python.exe" -m pip install --no-cache-dir --disable-pip-version-check --no-input --timeout 120 --retries 5 --no-build-isolation "antlr4-python3-runtime==4.9.3"
    if errorlevel 1 goto :failed
)

echo [2/4] Installing dependencies from %REQ_FILE%...
".venv\Scripts\python.exe" -m pip install --no-cache-dir --only-binary=:all: --disable-pip-version-check --no-input --timeout 120 --retries 5 --requirement "%REQ_FILE%"
if errorlevel 1 goto :failed

echo [3/4] Verifying imports...
".venv\Scripts\python.exe" -c "import PIL, numpy, onnxruntime, cv2" >nul 2>nul
if errorlevel 1 goto :failed
".venv\Scripts\python.exe" -c "import rapidocr" >nul 2>nul
if errorlevel 1 goto :failed
".venv\Scripts\python.exe" -c "import winrt" >nul 2>nul
if errorlevel 1 echo [INFO] Windows OCR fallback (winrt) is not installed for this Python; RapidOCR is still available.

echo [4/4] Ready. Start the app with run.bat.
> ".venv\.wuyan-deps-ok" echo ok
exit /b 0

:no_python
echo [ERROR] Supported 64-bit Python was not found.
echo Install Python 3.8-3.14 (64-bit) from https://www.python.org/downloads/
echo Make sure the optional "tcl/tk and IDLE" component is installed.
exit /b 1

:failed
echo.
echo [ERROR] Setup failed. Check the Python installation and network connection, then rerun setup.bat.
exit /b 1
