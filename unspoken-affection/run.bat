@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\.wuyan-deps-ok" (
    call "%~dp0setup.bat"
    if errorlevel 1 (
        echo.
        echo Run setup.bat again after fixing the problem.
        pause
        exit /b 1
    )
)

if not exist ".venv\Scripts\pythonw.exe" (
    echo [ERROR] .venv\Scripts\pythonw.exe was not found. Run setup.bat again.
    pause
    exit /b 1
)

start "" ".venv\Scripts\pythonw.exe" "%~dp0app.py"
exit /b 0
