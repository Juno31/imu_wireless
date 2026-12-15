# IMU Wireless — spine IMUs, EMG and video from one GUI

Recording system for spine kinematics and trunk muscle activity (SID Lab, Hanyang University). Six IMUs along the
spine (Adafruit BNO085 on a Teensy 4.1) send their data over a radio link to a Windows PC. The program on the PC, a
browser GUI called **IMU Record**, shows the signals live and starts and stops each recording. With the same Start /
Stop it can also record **Delsys Trigno EMG** and **GoPro video**. Every IMU frame is also kept on the Teensy's SD
card.

![The GUI's connection check with every part connected: PC with the GUI; XIAO ESP32-S3 WiFi bridge (WiFi, TCP 3333) powered from Teensy VIN (5 V) and GND, its D6 (TX) to Teensy pin 7 (RX2) and D7 (RX) from pin 8 (TX2) at 1 Mbaud; Teensy 4.1 with microSD and power bank; Mux B (PCA9546A 0x70, Wire pins 19 / 18) with IMU4 L3, IMU5 L5, IMU6 S2 and Mux A (Wire1 pins 17 / 16) with IMU1 T1, IMU2 T7, IMU3 T12, all BNO085 at 0x4A, 100 Hz; Delsys Trigno base over USB and the Trigno Control Utility with six EMG sensors (LES_R, LES_L, MF_R, MF_L, OB_R, OB_L); three GoPro cameras on a WiFi network (COHN, HTTPS)](docs/connection_schematic/connection_schematic.svg)

This is the GUI's own *Connection check* drawing (step 1) with every part connected. In the GUI each wire and part
is coloured by the live data, so a broken cable or a silent IMU shows where it is. The picture is drawn from the
simulator (`node docs/connection_schematic/render.js`; PNG copy and details in
[docs/connection_schematic/](docs/connection_schematic/)). The bridge can also send over ESP-NOW to a USB dongle on
the PC, so the PC's own WiFi stays free, and GoPros can also be connected by USB: see the
[data-flow drawing](docs/data_flow/data_flow.png) and [docs/hardware.md](docs/hardware.md).

## Set up the program (Windows)

The PC needs Windows, an internet connection for the setup, and about 15 minutes. You do not need the hardware to
try the program: it has a board simulator.

### With ChatGPT

Copy the whole prompt below into ChatGPT. An assistant that can run commands on your PC (for example Codex) does the
setup itself; otherwise ChatGPT gives you one command at a time to paste into PowerShell and checks each result. The
program goes to `imu_wireless` on your Desktop.

```text
Help me install the "IMU Wireless" recording program (repository https://github.com/Juno31/imu_wireless) on this
Windows PC. Follow these steps in order and use only the commands given here; do not invent other steps.
- If you can run PowerShell commands on this PC yourself, run them one at a time and read each result.
- If you cannot, give me ONE step at a time as a PowerShell command, wait until I paste back what it printed, check
  it, and only then give the next step.
- If each of your commands runs in a new shell, set $desk and $dir (step 3) again at the start of each command.
- If a step fails, stop and tell me what failed. Never delete, overwrite or move my files without asking me first.

Step 1 - Git. Run: git --version
  If git is missing: winget install --id Git.Git -e --source winget
  Then close PowerShell, open a new one, and run git --version again.

Step 2 - Python. Run: cmd /c where conda
  a) If it prints a path ending in conda.bat or conda.exe: setup will create the conda environment "imu-record"
     from environment.yml (or bring an existing "imu-record" up to it). Skip to step 3.
  b) If it prints nothing: run py -3.11 --version
     If that fails: winget install --id Python.Python.3.11 -e --source winget
     Then open a new PowerShell and run py -3.11 --version again (it must print Python 3.11.x).

Step 3 - Get the program into the Desktop folder:
  $desk = [Environment]::GetFolderPath('Desktop')
  $dir = Join-Path $desk 'imu_wireless'
  Test-Path $dir
  If it prints False:  git clone https://github.com/Juno31/imu_wireless.git "$dir"
  If it prints True:   cd "$dir"; git status
    - If it says "nothing to commit, working tree clean": git pull --ff-only
    - Anything else (local changes, not a git folder, an error): stop and ask me what to do.

Step 4 - Install. Only if step 2 was b) (no conda), first make the Python environment:
  cd "$dir"; py -3.11 -m venv .venv
  Then, in both cases:
  cd "$dir"; cmd /c "setup.bat --no-pause"
  setup.bat installs the Python packages with the versions fixed in the folder (conda environment "imu-record" from
  environment.yml, or .venv in the folder from requirements.txt) and makes the desktop shortcut "IMU Record".
  The last line must be: Done. Double-click "IMU Record" on the desktop ...
  Only if I say I want markerless pose from the videos (Video pose in Data review) and conda is installed, run
  instead: cd "$dir"; cmd /c "setup.bat --no-pause --pose"   (adds the conda environment "imu_pose", about 1 GB).
  If it says "Setup failed", show me the messages above that line and stop.

Step 5 - Check the install.
  Set the Python to check:
    with conda: $py = (cmd /c conda run -n imu-record python -c "import sys; print(sys.executable)" | Where-Object { $_.Trim() } | Select-Object -Last 1).Trim()
    without:    $py = Join-Path $dir '.venv\Scripts\python.exe'
  & $py -c "import numpy, pandas, serial, imageio_ffmpeg, bleak; print('packages ok')"
  If a package is missing, run setup.bat again (step 4) and check again; if it is still missing, stop and show me
  the messages. Do not pip install packages by hand: the versions are fixed in environment.yml / requirements.txt.
  Test-Path (Join-Path $desk 'IMU Record.lnk')     must print True.
  Try the program with the board simulator (it writes only to a temporary folder):
    $p = Start-Process -PassThru -WorkingDirectory (Join-Path $dir 'host') -FilePath $py -ArgumentList 'server.py','--sim','--no-browser','--data',(Join-Path $env:TEMP 'imu_setup_check')
    Start-Sleep 10
    (Invoke-WebRequest http://127.0.0.1:8766/ -UseBasicParsing).StatusCode      must print 200
    Stop-Process -Id $p.Id

Step 6 - Do NOT install anything else unless I ask. Not needed to run the program:
  - Arduino IDE / Teensy / ESP32 tools: only to upload firmware to the boards (docs/hardware.md in the folder).
  - Delsys Trigno Control Utility: only for EMG recording; it comes from Delsys (docs/gui.md, "Delsys EMG").

When everything passed, tell me exactly this:
  "Setup is done. Start the program by double-clicking IMU Record on your desktop. A black server window opens
  together with the GUI in your browser (http://127.0.0.1:8766). Close the black window to stop the program.
  To try it without the hardware, run start.bat --sim in the imu_wireless folder on your Desktop."
```

### By hand

1. Install [Git](https://git-scm.com/download/win), and either Miniconda / Anaconda or Python 3.10 to 3.12 (tested on
   3.11).
2. In a terminal on the Desktop: `git clone https://github.com/Juno31/imu_wireless.git`
3. In the new `imu_wireless` folder, double-click **`setup.bat`**. With conda on the PATH it creates the conda
   environment `imu-record` from [environment.yml](environment.yml) (or brings an existing `imu-record` up to the file; packages
   are never removed); otherwise it makes `.venv` in the folder from [requirements.txt](requirements.txt) (same
   versions). It also makes the desktop shortcut **IMU Record** ([make_shortcut.ps1](make_shortcut.ps1)).
   `setup.bat --pose` also makes the conda environment `imu_pose` from [environment-pose.yml](environment-pose.yml),
   needed only for *Video pose* in Data review. By hand, without setup.bat:
   `conda env create -f environment.yml` (and `conda env create -f environment-pose.yml`).

## Start the program

Double-click **IMU Record** on the desktop (it runs `start.bat`). A server window opens and the GUI opens in the
browser at http://127.0.0.1:8766. Close the server window to stop.

```
start.bat          with the hardware (same as the IMU Record shortcut)
start.bat --sim    with the board simulator, no hardware needed
```

`--sim-delsys` adds a simulated Trigno base and `--sim-gopro 2` two simulated cameras. Recordings are written to
`data/` in the folder (another place: `start.bat --data D:\recordings`). `data/` is never put in the repository: it
holds participants' data. On another operating system the simulator runs with `python host/server.py --sim` (the Delsys Trigno
Control Utility itself is Windows only).

## Documentation

| Document | What is in it |
|---|---|
| [docs/gui.md](docs/gui.md) | the steps of a session (1 to 6, and 7 · 3D markerless after the experiment), what a recording contains, Settings, GoPro cameras, Delsys EMG, when the WiFi drops |
| [docs/hardware.md](docs/hardware.md) | wiring, uploading the firmware, how the firmware runs the IMUs, hardware reset, after an IMU restart, USB dongle, I2C budget |
| [docs/develop.md](docs/develop.md) | working on the project with Claude, folder map, tests, command-line tools, link protocol |
| [CLAUDE.md](CLAUDE.md) | the project description for Claude Code: structure, commands, rules of the project |
| [hardware/wiring.html](hardware/wiring.html) | pin-level wiring drawing |
| [hardware/bno085_qt/](hardware/bno085_qt/README.md) | own minimal BNO085 board, 14.4 × 12.3 mm, with stuck-SCL self-reset (KiCad, order files, not made yet) |

To change or extend the program, open the folder with [Claude Code](https://code.claude.com/docs) and ask: it reads
[CLAUDE.md](CLAUDE.md) by itself. Example questions are in [docs/develop.md](docs/develop.md#how-to-start-with-claude).
