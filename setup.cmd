@echo off
rem First-time setup on Windows: build the venv and install the two dependencies.
rem Safe to re-run - it will reuse an existing venv and just reinstall.
setlocal
chcp 65001 >nul 2>&1
set "PYTHONUTF8=1"

set "HERE=%~dp0"
set "VENV=%HERE%.venv"

rem The launcher is `py` on a standard python.org install; fall back to python
rem for a Microsoft Store or custom install that only provides that.
where py >nul 2>&1 && (set "LAUNCH=py -3") || (set "LAUNCH=python")

echo Checking Python...
%LAUNCH% --version
if errorlevel 1 (
  echo.
  echo Python 3.9 or newer was not found. Install it from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" in the installer.
  exit /b 1
)

if not exist "%VENV%\Scripts\python.exe" (
  echo Creating the virtual environment in .venv ...
  %LAUNCH% -m venv "%VENV%"
  if errorlevel 1 (
    echo Could not create the virtual environment.
    exit /b 1
  )
)

echo Installing scikit-learn and flask ...
"%VENV%\Scripts\python.exe" -m pip install --upgrade pip --quiet
"%VENV%\Scripts\python.exe" -m pip install scikit-learn flask
if errorlevel 1 (
  echo.
  echo Dependency installation failed. If you are behind a proxy, set it first:
  echo   set HTTPS_PROXY=http://your-proxy:port
  exit /b 1
)

echo.
echo Done. Next:
echo.
echo   1. Copy papers.jsonl from your other machine into this folder
echo   2. arxiv-tracker.cmd sync --dry-run     (see what the merge would do)
echo   3. arxiv-tracker.cmd sync              (do it)
echo   4. start-ui.cmd                        (open the pages)
echo.
echo If there is no papers.jsonl yet, run: arxiv-tracker.cmd migrate
exit /b 0
