@echo off
title IMU Wireless server (close this window to stop)
rem Starts the IMU Wireless server and opens the GUI in the browser (http://127.0.0.1:8766).
rem   start.bat          normal use
rem   start.bat --sim    with the board simulator (no hardware needed)
rem Python is taken from .venv in this folder, then the conda env "imu-record" (miniconda3 / anaconda3 in the user
rem folder, then wherever conda says it is), then the older env "daq" (the GUI's env before 2026-12-12, shared with the
rem wired IMU DAQ GUI) the same way, then the PATH.
cd /d "%~dp0host"
set "PY="
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
for %%e in (imu-record daq) do (
  if not defined PY if exist "%USERPROFILE%\miniconda3\envs\%%e\python.exe" set "PY=%USERPROFILE%\miniconda3\envs\%%e\python.exe"
  if not defined PY if exist "%USERPROFILE%\anaconda3\envs\%%e\python.exe" set "PY=%USERPROFILE%\anaconda3\envs\%%e\python.exe"
)
rem conda installed somewhere else: ask conda where the env is (2026-12-11, setup prompt in the README).
if not defined PY for /f "delims=" %%i in ('conda run -n imu-record python -c "import sys; print(sys.executable)" 2^>nul') do set "PY=%%i"
if not defined PY for /f "delims=" %%i in ('conda run -n daq python -c "import sys; print(sys.executable)" 2^>nul') do set "PY=%%i"
if not defined PY set "PY=python"
"%PY%" server.py %*
echo.
pause
