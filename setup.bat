@echo off
rem One-time setup for IMU Wireless (IMU Record): Python packages + the "IMU Record" desktop shortcut.
rem With conda: the conda env "daq" from environment.yml (created, or brought up to the file's versions; an update
rem never removes packages, because on the lab PC the same env also runs the wired IMU DAQ GUI of Juno31/imu-daq).
rem Without conda: .venv in this folder from requirements.txt (the same versions). start.bat looks in both places.
rem No goto labels: safe with LF line endings.
rem   setup.bat --no-pause      does not wait for a key at the end (for a script or an assistant running the setup)
rem   setup.bat --pose          also the conda env "imu_pose" from environment-pose.yml (Video pose in Data review)
rem   setup.bat --no-shortcut   leaves the desktop shortcut alone (for a test copy of the folder)
rem   set IMU_ENV=name          before setup.bat: another env name than "daq" (for a test; start.bat only finds "daq")
cd /d "%~dp0"
set "FAILED="
set "NOPAUSE="
set "POSE="
set "NOSHORTCUT="
for %%a in (%*) do (
  if /i "%%~a"=="--no-pause" set "NOPAUSE=1"
  if /i "%%~a"=="--pose" set "POSE=1"
  if /i "%%~a"=="--no-shortcut" set "NOSHORTCUT=1"
)
if not defined IMU_ENV set "IMU_ENV=daq"
if not defined IMU_POSE_ENV set "IMU_POSE_ENV=imu_pose"
where conda >nul 2>nul
if %errorlevel%==0 (
  call conda env list | findstr /b /c:"%IMU_ENV% " >nul
  if errorlevel 1 (
    echo Creating conda env "%IMU_ENV%" from environment.yml ...
    call conda env create -y -n "%IMU_ENV%" -f environment.yml || set "FAILED=1"
  ) else (
    echo Updating conda env "%IMU_ENV%" from environment.yml ...
    call conda env update -n "%IMU_ENV%" -f environment.yml || set "FAILED=1"
  )
  if defined POSE if not defined FAILED (
    call conda env list | findstr /b /c:"%IMU_POSE_ENV% " >nul
    if errorlevel 1 (
      echo Creating conda env "%IMU_POSE_ENV%" from environment-pose.yml ...
      call conda env create -y -n "%IMU_POSE_ENV%" -f environment-pose.yml || set "FAILED=1"
    ) else (
      echo Updating conda env "%IMU_POSE_ENV%" from environment-pose.yml ...
      call conda env update -n "%IMU_POSE_ENV%" -f environment-pose.yml || set "FAILED=1"
    )
  )
) else (
  echo conda not found - using .venv with the system Python ...
  if not exist ".venv\Scripts\python.exe" python -m venv ".venv" || set "FAILED=1"
  if not defined FAILED ".venv\Scripts\python.exe" -m pip install --upgrade pip || set "FAILED=1"
  if not defined FAILED ".venv\Scripts\python.exe" -m pip install -r requirements.txt || set "FAILED=1"
  if defined POSE echo --pose needs conda ^(Miniconda^): the pose environment was not made.
)
if not defined FAILED if not defined NOSHORTCUT powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0make_shortcut.ps1" || set "FAILED=1"
echo.
if defined FAILED (
  echo Setup failed - see the messages above.
) else (
  echo Done. Double-click "IMU Record" on the desktop ^(or start.bat^) to open the GUI.
)
if not defined NOPAUSE pause
if defined FAILED exit /b 1
exit /b 0
