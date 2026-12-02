@echo off
rem One-click start: serve the three pages and open the browser.
rem Double-click this file; close the window (or Ctrl+C) to stop the server.
setlocal
chcp 65001 >nul 2>&1
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "HERE=%~dp0"
set "PY=%HERE%.venv\Scripts\python.exe"

if not exist "%PY%" (
  echo The virtual environment is missing. Run setup.cmd first.
  pause
  exit /b 1
)

if not exist "%HERE%data\library.jsonl" (
  echo No library yet.
  echo.
  echo If you copied papers.jsonl here from your other machine, run:
  echo   arxiv-tracker.cmd migrate      ^(builds a local library^)
  echo   arxiv-tracker.cmd sync         ^(merges papers.jsonl into it^)
  echo.
  pause
  exit /b 1
)

set "PYTHONPATH=%HERE%;%PYTHONPATH%"
echo Starting on http://127.0.0.1:5173 - press Ctrl+C to stop.
rem --open makes Python open the browser once the server is listening, which is
rem more reliable than starting a browser here and hoping the port is up.
"%PY%" -m tracker ui --open
pause
exit /b %ERRORLEVEL%
