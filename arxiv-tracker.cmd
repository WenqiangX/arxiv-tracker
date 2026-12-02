@echo off
rem Windows launcher. Mirrors the bash ./arxiv-tracker, so the commands you
rem type are identical on both machines.
rem
rem   arxiv-tracker sync
rem   arxiv-tracker ui --open
setlocal

rem UTF-8 console: the notes and paper titles are Chinese, and the default code
rem page here (cp936) cannot encode everything the tool prints. PYTHONUTF8 also
rem makes Python itself default to UTF-8 for any file opened without an explicit
rem encoding.
chcp 65001 >nul 2>&1
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

set "HERE=%~dp0"
set "PY=%HERE%.venv\Scripts\python.exe"

if not exist "%PY%" (
  echo The virtual environment is missing. Run setup.cmd first.
  echo   setup.cmd
  exit /b 1
)

set "PYTHONPATH=%HERE%;%PYTHONPATH%"
"%PY%" -m tracker %*
exit /b %ERRORLEVEL%
