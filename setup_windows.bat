@echo off
setlocal
cd /d "%~dp0"
echo ==========================================
echo MarketPilot V4 One-Click - Windows setup
echo ==========================================
where py >nul 2>nul
if errorlevel 1 (
  echo Python Launcher not found. Install Python 3.11 or 3.12 from python.org.
  echo During setup, enable: Add Python to PATH.
  pause
  exit /b 1
)
py -3.11 -m venv .venv
if errorlevel 1 py -3.12 -m venv .venv
if errorlevel 1 (
  echo Could not create virtual environment. Install Python 3.11 or 3.12.
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
if errorlevel 1 goto failed
pip install -r requirements.txt
if errorlevel 1 goto failed
if not exist .env copy .env.example .env
echo.
echo Setup complete. Run run_windows.bat to start MarketPilot.
pause
exit /b 0
:failed
echo Dependency installation failed. Check internet connection and Python version.
pause
exit /b 1
