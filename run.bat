@echo off
rem EIS Studio launcher (creates .venv and installs requirements on first run)
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo [setup] creating virtual environment...
    py -3 -m venv .venv || python -m venv .venv || goto :fail
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto :fail
)
start "" ".venv\Scripts\pythonw.exe" -m eisstudio %*
exit /b 0
:fail
echo Setup failed. Python 3.11+ is required.
pause
exit /b 1
