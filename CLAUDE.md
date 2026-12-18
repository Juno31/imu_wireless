# CLAUDE.md — project description for Claude

Read this first. It says what the project is, where things are, how to run and test it, and the rules to follow.
The details are in [README.md](README.md) (setup and start) and in `docs/`: [docs/gui.md](docs/gui.md) (using the GUI,
recording files), [docs/hardware.md](docs/hardware.md) (wiring, firmware), [docs/develop.md](docs/develop.md) (folder map,
tools, link protocol). Read the section for the part you work on before changing it.

## What the project is

Acquisition system for spine kinematics and trunk muscle activity (SID Lab, Hanyang University; biomechanics
research with human participants). IMUs along the spine, surface EMG and video are recorded from one browser GUI on a
Windows lab PC. This repository is the **IMU Wireless** system, complete: firmware, host, tools, hardware, docs.

It was split out of `Juno31/imu-daq` (folder `imu_wireless/`, main `6582fdf`) on 2026-12-08 with its history. Older
commit messages name that repository's pull requests as `Juno31/imu-daq#N`. The first, wired system (NI USB-6363,
MyoWare EMG; called "the IMU DAQ GUI" in comments, port 8765) stays in `Juno31/imu-daq` and is not part of this
repository. Notes and pull requests written before the split use paths that start with `imu_wireless/`; drop that
prefix here.

## IMU Wireless in one page

- **Hardware:** 6 × Adafruit BNO085 (T1 T7 T12 L3 L5 S2, address 0x4A) on 2 × Adafruit PCA9546A muxes (bus A = Wire1,
  pins 16 / 17: T1 T7 T12; bus B = Wire, pins 19 / 18: L3 L5 S2) → Teensy 4.1 (SD card) → Serial2, 1 Mbaud → XIAO
  ESP32-S3 → WiFi (TCP 3333) or ESP-NOW → XIAO ESP32-C3 USB dongle → PC. Delsys Trigno base through the Trigno
  Control Utility (TCP 50040 commands, 50043 EMG, 50044 AUX). GoPro cameras on USB (Open GoPro HTTP).
- **IMUs since 2026-12-15:** SparkFun BNO086 (0x4B) on the same Adafruit muxes; the firmware finds 0x4A or 0x4B.
- **Second body module** (perfboard, Teensy serial 21155840): since firmware 2.11 the same pins as the first module,
  through two Adafruit 5961 STEMMA QT breakouts, no RST / power-switch / supply-monitor wires. Same firmware build;
  each module's wiring is in `firmware/teensy_imu_wifi/board_profile.h` (`first` / `perfboard`), picked by the Teensy's
  serial number (`@info board=`). Never hard-code a pin in the sketch: put it in the profile.
- **Firmware** (`firmware/`): `teensy_imu_wifi` (version in `FW_VERSION`), `esp32_wifi_bridge`,
  `esp32_espnow_dongle`. `espnow_link.h` / `espnow_radio.h` exist in both ESP32 sketches and must stay identical.
  **Bridge and dongle can each be a XIAO ESP32-S3 or ESP32-C3** (user, 2026-12-16; bridge 1.4). Every change to
  either sketch must compile for both boards (FQBNs in `docs/hardware.md`), keep board differences (pins, LED) in
  `#if CONFIG_IDF_TARGET_ESP32C3` blocks, and when flashing, build for the chip that is on the port (check with
  `esptool chip-id`).
- **Host** (`host/`): `server.py` (HTTP API, state, start / stop sequence), `link.py` (packet link),
  `recorder.py` (trial folder and files), `spinecal.py` (jig alignment, still hold, forward bend, heading re-zero),
  `spine_export.py` (`spine_kinematics.csv`), `posture_set.py` (kept jig + still hold + bend set, individual standing posture), `delsys.py`, `emg_process.py` (EMG post-processing after the experiment: filter, artefact marks, references, flexion phases, outcomes), `emg_xlsx.py` (Excel copy of the EMG with the Raw EMG Signals chart), `mvc.py`, `gopro.py` (USB or WiFi / COHN), `hotspot.py` + `hotspot.ps1` (this PC's Windows mobile hotspot for the cameras), `gopro_cohn.py`
  (WiFi setup of the cameras over Bluetooth), `video_h264.py`, `video_aligned.py` (Review: videos cut to the IMU recording), `video_pose.py` + `pose_worker.py` + `camcal_worker.py` + `pose3d_worker.py` + `selfcal_worker.py` + `mvgeom.py` (Review: 2D body keypoints of the aligned videos, camera calibration from a ChArUco board or self-calibration from the participant's keypoints, 3D trunk angles and 3D keypoints / OpenSim TRC; workers run in their own environment: conda env `imu_pose`, else `.pose_env`), `session_sync.py` (Review: Sync session = SD copies, videos, aligned videos), `pose_batch.py` (Review: Pose all = Video pose of every trial of a session), `mag_compare.py`, `magbridge.py` (heading jump of a restarted IMU from the magnetometer), `review_data.py`, `hwdiag.py`
  (hardware diagnose over the Teensy's USB cable), simulators `sim_board.py` / `sim_delsys.py` / `sim_gopro.py`.
- **GUI** (`host/static/`): plain HTML / CSS / JavaScript, no framework and no build step. `index.html`
  + `app.js` (steps 1 to 5), `review.html` + `review.js` (step 6), `markerless.html` + `markerless.js` (step 7: camera self-calibration, 3D skeleton next to the video), `spine*.js` (3D model and angle math),
  `connections.js` (wiring view), `hwdiag.js` (hardware diagnose popup), `settingsframe.js` (the Settings drawer of
  `index.html` shown on other pages, e.g. Review), `mvc.js`, `headingbar.js`, `themes.css` (generated by `tools/themes/`).
- **Data:** `data/<date>/<subject>/<subject>_<task>_trialNN/` in the top folder (or the folder given with `--data`).
  File list and columns: *What a recording contains* in `docs/gui.md`.
- **Orientation:** the recorded quaternion is the BNO085 **game rotation vector** (no magnetometer). Its heading is
  set when the chip starts, so every IMU reset costs the heading. Much of the firmware and of the calibration code
  exists to avoid resets and to restore the heading. Do not add a reset without weighing that.

## Run

```
start.bat --sim                               Windows, board simulator, GUI at http://127.0.0.1:8766
python host/server.py --sim --no-browser      any system (from the repository's top folder)
```

More simulator switches: `--sim-delsys` (`--sim-emg-sensors N`: N paired sensors, default 4), `--sim-gopro N` (`--sim-gopro-wifi`: as WiFi cameras), `--sim-jig`, `--sim-dongle`, `--sim-drop 0.02`,
`--sim-fault imu:T7,busB` (see `sim_board.py`). The server needs only the Python standard library plus numpy and
pandas; pyserial for USB, `imageio-ffmpeg` for the Review video copies, `bleak` for the GoPro WiFi setup.
**Dependencies live in `environment.yml`** (conda env `imu-record`, exact versions from the lab PC) and, for a setup without
conda, in `requirements.txt` (same pins); `environment-pose.yml` is the separate conda env `imu_pose` for Video pose
(`setup.bat --pose`). A new package goes into these files with its version, never into a pip call at run time.
`setup.bat` creates `imu-record` or runs `conda env update` on it (never `--prune`). Until 2026-12-12 the GUI ran
in the env `daq` of the wired IMU DAQ GUI; `start.bat` still falls back to it. `start.bat` takes Python from `.venv` in the top
folder, then the conda env `imu-record`, then the older `daq` (each: user-folder miniconda3 / anaconda3, then
wherever `conda run` finds it), then the PATH. `setup.bat --no-pause` is the unattended form used by the ChatGPT setup prompt in the README; change the
prompt when setup.bat, start.bat, make_shortcut.ps1, environment*.yml or requirements.txt change.

The running server keeps the Python code it started with: after a Python change, the server window must be closed
and started again. A change in `static/` needs only a browser reload.

## Test

```
python -m unittest discover -s host/tests          about 7 minutes; no hardware (from the top folder)
python -m unittest host.tests.test_rezero          one file (from host/: python -m unittest tests.test_rezero)
```

- The firmware logic tests (`test_fw_*.py`) compile parts of the sketches with `g++` against `tests/fw/arduino_stub`;
  the JavaScript checks (`*.mjs`) need `node`. Both are skipped when the program is missing.
- **Known failures (2026-12-08):** 6 in `test_delsys` and 7 in `test_gopro` fail and have for some time (they failed
  the same way in `Juno31/imu-daq` before the split). In the cloud container some tests of `test_rezero` (1 to 4) and
  1 of `test_sd_fetch` also fail from run to run ("no live data" or a state one step behind the expected one); they
  passed when their features were merged, so they look timing-dependent, but the cause has not been investigated.
  The first run in this repository's layout (212 tests): 6 `test_delsys`, 7 `test_gopro`, 1 `test_rezero`. Compare a
  new run with this list instead of assuming a failure is yours, and never skip or disable a test to get a clean run.
- GUI changes: check them in a browser against `--sim` (Playwright works), not only with the unit tests.

Compile firmware (needs `arduino-cli` with the Teensy and esp32 board packages; the FQBNs are in `docs/hardware.md`):

```
arduino-cli compile --fqbn teensy:avr:teensy41:usb=serial firmware/teensy_imu_wifi
```

## Rules of this project

1. **Facts only.** Every number, threshold and method in the code and the documentation is either measured (say
   where and when), taken from a source (name the document and section, as the firmware comments do for the SH-2
   manual), or marked as a lab threshold without a source. Do not invent values or citations. Literature sources
   should be peer-reviewed, from journals in the upper half of their field (Q1 / Q2), or the manufacturer's own
   documentation.
2. **Say what was not verified.** You cannot see the hardware. State for each change whether it was checked on the
   simulator, in a browser, or on the real boards, and list what remains unverified. The existing READMEs and pull
   requests do this ("Not tested on the real board"); keep it up.
3. **Set the validation before the implementation.** Write down the pass criteria (tests, numbers, what the GUI must
   show) first, then implement, then report against them.
4. **Recorded data is never changed by display features.** Display corrections (jig-aligned cards, zeroing, heading
   offsets in the view) leave `imu.csv` as it arrived. Calibrations are saved next to the data (`spine_cal.json`),
   with the old values kept when something is replaced.
5. **One GUI.** Everything the operator needs during a session is controlled from the IMU Wireless GUI (it starts the
   Trigno Control Utility itself). Do not add steps that need another program or a terminal during a session.
6. **Participants' data stays out of git.** `data/`, `host/settings.json` and `wifi_config.h` are ignored; never
   commit recordings, names or WiFi passwords, and do not paste participant information into issues or pull requests.
7. **Electrical:** all Teensy, XIAO, mux and IMU signals are 3.3 V. Never suggest 5 V on a Teensy pin or on a
   STEMMA QT / Qwiic red wire. The XIAO is powered from Teensy VIN (5 V), not from the 3V3 pin.
8. **Firmware changes:** raise `FW_VERSION`, describe the change in `docs/hardware.md` (and `docs/gui.md` for what the GUI shows) with the version it needs,
   keep older host / firmware combinations working where the code already does (the host checks `@info` fields such
   as `fetch=1`), and tell the user that the board must be flashed: a merged sketch changes nothing until it is
   uploaded.
9. **Keep the documentation true.** A change to how the system is used, built or wired updates the README or
   the `docs/` page of that part in the same pull request (keep the README short: setup, start, links), and this file when the structure, the commands or the rules change.
10. **Style in use:** commit and pull request titles start with the part (`host: …`, `firmware: …`, `gui: …`, `docs: …`;
    before the split every title started with `imu_wireless: …`); documentation in plain
    full sentences; Python without new dependencies unless needed; JavaScript without libraries; comments explain why
    (with the date and the observation that led to the code).

## Where to look for what

| Question | Start here |
|---|---|
| What happens at Start / Stop, and in which order (GoPro, EMG, IMU) | `host/server.py`, the `docs/gui.md` sections on GoPro and Delsys |
| Joint angles, kyphosis / lordosis, body frame | `host/spinecal.py`, `host/spine_export.py`, `static/spinemath.js`, `tests/test_spine_export.py` |
| Participant's standing posture, which calibration set is kept | `host/posture_set.py`, `docs/gui.md` *Individual posture*, `tests/test_posture_set.py` |
| Heading after an IMU restart | `docs/hardware.md` *After an IMU restart*; `spinecal.rezero_headings`, `tests/test_rezero.py`; magnetometer bridge `magbridge.py`, `tests/test_mag_bridge.py`, `tools/mag_bridge_report.py` |
| Why IMUs restart, reset logic, fault log | `docs/hardware.md` *Firmware* and *Hardware reset*; `firmware/teensy_imu_wifi/bno085.cpp`; `tools/restart_report.py` |
| EMG normalisation (MVC / RVC) | `host/mvc.py` (method and sources in the file and on the GUI page) |
| EMG post-processing and outcomes (FRR, % MVC per phase) | `host/emg_process.py`, `docs/gui.md` *EMG post-processing*, `tests/test_emg_process.py` |
| EMG / video time alignment | `tools/emg_sync.py`, `tools/gopro_sync.py`; the timing paragraphs in `docs/gui.md` |
| Packet formats | `docs/develop.md` *Link protocol*; `host/link.py`; `firmware/esp32_wifi_bridge/espnow_link.h` |
| Bench check of the hardware (USB) | `docs/gui.md` *Hardware diagnose*; `host/hwdiag.py`, `static/hwdiag.js`, `tests/test_hwdiag.py` |
| Wiring | `hardware/wiring.html`, `hardware/perfboard/` (second module as built), `hardware/schematic/`, `docs/system_diagram/`, `docs/connection_schematic/` (README picture: `node docs/connection_schematic/render.js` after a change to `connections.js`) |
| Long GPU jobs on juno (queue, progress page for other PCs) | `tools/compute_monitor/README.md`, `tests/test_compute_monitor.py` |
| Board dimensions for housings | `hardware/dimension/` (`sources.json`, `dimensions.csv`) |

## Open hardware questions (as of 2026-12-08)

These are documented as unverified; do not describe them as working: ESP-NOW dongle range and loss while worn (the
bench-test table in `docs/hardware.md`), the automatic reset logic of firmware 2.6 on the real boards, the
standing-posture heading against a valid jig alignment, the audio output delay of the start / stop beep, and the
cause of the IMU restarts on bus A (fault logging of firmware 2.7 was added to find it).
