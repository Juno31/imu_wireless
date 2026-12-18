# Working on the project

For whoever changes the code, the firmware or the documentation. Back to the [README](../README.md).

This repository holds the firmware, the PC software (Python server + browser GUI), the hardware design files and the
documentation. It was split out of [Juno31/imu-daq](https://github.com/Juno31/imu-daq) on 2026-12-08 with its history
(folder `imu_wireless/` there, as of main `6582fdf`); pull request numbers in older commit messages are written as
`Juno31/imu-daq#N`. The first, wired system (NI USB-6363, MyoWare EMG; "the IMU DAQ GUI" in this text and in code
comments) stays in that repository.

## How to start with Claude

The project was built with [Claude Code](https://code.claude.com/docs), and the quickest way into it is to ask Claude.
[CLAUDE.md](../CLAUDE.md) at the top of the repository is the project description written for Claude: what the project
is, where everything is, how to run and test it, and the rules of the project. Claude Code reads it by itself at the
start of every session, so you do not have to explain the project first.

1. Install Claude Code (terminal, desktop app, IDE extension or web: see the link above).
2. Get the code: `git clone https://github.com/Juno31/imu_wireless.git`
3. Open the folder with Claude: in a terminal, `cd imu_wireless`, then `claude`.
4. Ask. Examples that work without any hardware:

   | To … | Ask Claude |
   |---|---|
   | get an overview | "Read CLAUDE.md and the README and explain how a recording goes from the IMUs to the files on the PC." |
   | see the GUI | "Start the GUI with the board simulator and tell me what each of the six steps does." |
   | understand the data | "Which files does a task trial write, and which columns hold the joint angles?" |
   | check a method | "How is the heading restored after an IMU restart, and what does the method assume? Show me the code and the tests." |
   | change something | "Add … to the Task recording page. Write the test first, then run the simulator and show me the result." |
   | review the state | "Run the tests and tell me which failures are new compared with the list in CLAUDE.md." |

5. With hardware: Claude can compile and upload firmware with `arduino-cli` and start the GUI on the lab PC. It
   cannot see the hardware, so tell it what the board and the GUI show (Claude then reads the GUI log and the
   recording's files). The documentation says for each feature whether it was tested on the hardware or only on the
   simulator.

When a change alters how the system is used or built, ask Claude to update this README and `CLAUDE.md` in the same
change, so the description Claude reads stays true.


## Folder map

| Path | Content |
|---|---|
| `CLAUDE.md` | the project description for Claude (see above) |
| `firmware/` | `teensy_imu_wifi` (Teensy 4.1: IMUs, SD card), `esp32_wifi_bridge` (XIAO ESP32-S3: WiFi + ESP-NOW), `esp32_espnow_dongle` (XIAO ESP32-C3 on the PC) |
| `host/` | Python server (`server.py`), link, recorder, calibration, EMG, GoPro, simulators (`sim_*.py`), browser GUI (`static/`), tests (`tests/`) |
| `tools/` | command-line tools: tap synchronisation for video and EMG, hardware checks, restart report, GUI themes, compute monitor |
| `hardware/` | wiring drawing (`wiring.html`, `gen_wiring.py`; its drawing helpers in `wiring/`), KiCad schematic, housings and enclosure (generator scripts and printable files) |
| `hardware/dimension/` | manufacturers' dimension drawings and CAD files of the boards, with sources (`sources.json`; README in Korean) |
| `docs/connection_schematic/` | the connection-check drawing at the top of the README, all connected (SVG, PNG, `render.js` draws it from the GUI on the simulator) |
| `docs/data_flow/` | the data-flow drawing (SVG, PNG, generator) |
| `docs/system_diagram/` | the system drawing above (SVG, PNG, generator) |
| `setup.bat`, `start.bat`, `make_shortcut.ps1` | set-up and start on Windows |
| `environment.yml`, `environment-pose.yml`, `requirements.txt` | Python packages with fixed versions: conda env `imu-record` (GUI), conda env `imu_pose` (Video pose only, `setup.bat --pose`), the same list as `environment.yml` for a setup without conda |


## Command-line tools

Run from the top folder. The tools with options list them with `--help`; the two hardware tests take the Teensy's COM port
(`python tools/i2c_cable_test.py COM5`; close the GUI first) and explain themselves at the top of the file.

| Tool | Use |
|---|---|
| `tools/gopro_sync.py` | video ↔ IMU offset from a tap (`video/sync_tap.json`); `--summary` over many trials |
| `tools/emg_sync.py` | EMG ↔ IMU offset from a tap (`emg_sync_tap.json`); `--summary` over many trials |
| `tools/emg_hwcheck.py` | records a few EMG trials with the Trigno base, without the IMU board, and checks them |
| `tools/restart_report.py` | groups `data/imu_restart_log.csv` into incidents and names the likely cause of each |
| `tools/hw_recover_test.py` | on the real Teensy over USB: leaves each IMU and mux stuck mid-byte (`#J`) and checks the bus recovery (`#R`, automatic, at boot) |
| `tools/i2c_cable_test.py` | on the real Teensy over USB: 400 kHz streaming (rates, I2C errors, drop-outs), 5 start-ups at 100 kHz, one bus recovery per bus; compare known-good wiring with new cables |
| `tools/compute_monitor/` | web page for other computers: GPU use, running job with progress, job queue of the compute PC (port 8790; read-only unless `--allow-input`, which adds a terminal and needs `--key`); its own README |
| `tools/themes/` | generates and validates the GUI colour themes (`static/themes.css`) |
| `tools/logo/` | the SIDLAB logo of the top bar as a vector drawing: `gen_logo.py` writes `static/img/sidlab_logo.svg` (tagline in the theme's text colour) and `sidlab_logo_light.svg` (dark tagline, for light backgrounds outside the GUI) from `params.json`; `fit_logo.py --check` compares the drawing with the lab's PNG |
| `host/sensor_correction.py` | accelerometer / gyroscope correction from a six-face jig calibration (`imu_corrected.csv`) |
| `host/mag_compare.py` | magnetometer comparison of a trial (`mag_compare.json`) |

## Link protocol

Packets in both directions: `A5 | type | length u16 | payload | Fletcher-16`.

| Type | Direction | Payload |
|---|---|---|
| `F` | Teensy → PC | frame u32, t_us u32, ok bits, fresh bits, IMU count, per IMU w x y z (int16, Q14), per IMU age_us (int32) |
| `X` | Teensy → PC | accelerometer (Q8 m/s²) and gyroscope (Q9 rad/s) of the next frame, only with extras on (`a` / `A`) |
| `T` | Teensy → PC | a text line: `#…` log, `@info`, `@stat` (every second), `@pod` (IMU scan result), `@pong`, `@rec start/stop`, `@dump …`, `@reset …` |
| `M` | Teensy → PC | magnetometer comparison on (`#V`, firmware 2.5), before a frame with a new sample: frame u32, npods u8, rotation-vector-new bits u8, field-new bits u8, per IMU rotation vector w x y z (int16 Q14), accuracy estimate (int16 Q12 rad), field x y z (int16 Q4 µT), status u8 (bits 1:0 rotation vector, 3:2 magnetometer accuracy) |
| `D` | Teensy → PC | SD file bytes: offset u32 + data (the PC confirms every 4 KB with `n`) |
| `B` | bridge → PC | `@bridge name=… mode=sta/ap ip=… rssi=… now=… via=tcp/now …` every second (`now_*`: the ESP-NOW side) |
| `B` | dongle → PC | `@dongle name=… link=0/1 peer=… ch=… rssi=… rate=… pair=… rx_s=… lost=… retx=…` every second, and `@seen name=… mac=… rssi=… linked=…` per bridge heard |
| `C` | PC → Teensy | command letters: `i` info, `p` ping, `s` status, `h` header, `r` restart IMUs, `S` start, `E` end, `D` send last SD file, `#Fnnn` send `TRIALnnn.CSV` (firmware 2.3), `n` / `x` download ack / abort, `#…` resets (see *Hardware reset*) |
| `Z` | PC → bridge | for the XIAO itself, not passed on: `restart` |
| `Y` | PC → dongle | for the dongle itself: `pair any`, `pair <address>`, `rate 0`…`rate 6`, `status`, `restart` |

The bridge reads the Teensy's stream packet by packet, so its own `B` packets never split one. Commands are framed,
so stray bytes (an ESP32 reset, noise) can never start or stop a recording. Over USB, plain command letters work
too (Arduino Serial Monitor), and `b` switches USB to the packets above.
