# Using the GUI

How the recording program works, step by step, and what it writes. Back to the [README](../README.md).

## Run the GUI

Double-click **`start.bat`** (Python from `.venv` in this folder, then the `daq` conda env, then the PATH). Use
`start.bat --sim` to try everything with the **board simulator** (no hardware needed; `--sim-jig` puts its IMUs in a jig that rests on its 6 faces during a six-face recording). The simulator stands still
for 8 s, then bends for 8 s, and `--sim-drop 0.02` loses 2 % of the frames on the "WiFi". The GUI needs only the
Python standard library; pyserial is needed only for the USB connection.

The pages follow the IMU DAQ GUI's layout: the step strip in the top bar, one page per step, and on Task recording the
spine panel (left, wide screens), the live IMU cards, Saved recordings (right) and the transport bar at the bottom.

| Step | What you do |
|---|---|
| **1 · Connect & check** | Bridges announce themselves every second and are listed; click *Connect*, or type the address (`192.168.4.1` on the bridge's own network). *Connect USB* uses the Teensy's cable instead (same protocol). The [connection check](#connection-check-step-1) shows every wire live. Recording options and GoPro cameras: *Settings*. |
| **2 · Session & participant** | One page, one form, one **Save**: test date, subject ID, name, group, age, sex, height, weight and notes → one record `data/<date>/<subject>/session_record.json` (and a row in `participants.xlsx`; BMI is calculated on saving). The height scales the spine model. The list of all participants above the form is sorted by Subject ID, lowest number first (IDs without a number last). Older records with more fields (times, location, team, health items) stay readable, and those fields are kept when such a record is saved again. |
| **3 · Calibration** | **Per participant, in two groups.** **IMU** (with the live IMU signals): **a · jig alignment** (all IMUs in the jig, same orientation: tilt and heading against a reference IMU → `jig_alignment.json`), then on the body **b · still hold** (key `C`: records 5 / 10 / 20 s, stops by itself, saved as `<subject>_calstill_trialNN`) and **c · forward bend** (key `B` to start and stop, saved as `<subject>_calbend_trialNN`) → the spine calibration saved with every trial (`spine_cal.json`). There is no separate Static task any more; earlier recordings can be picked under *Use an earlier recording*. The IMU calibration recordings (a–c and the heading re-zero) are IMU only: they never start the Trigno base, so an EMG problem cannot warn during or block them. **EMG** (with the live EMG signals): **d · EMG offset**, a 5 / 10 / 20 s resting baseline (relaxed, still), saved under `mvc_rvc/<subject>_rest_repNN` → `rest_mV` per sensor in `normalization.json`. |
| **4 · Task recording** | Live signals first: slim status and trial header, all IMUs and the EMG traces below. task (from `tasks.json`) and trial, **Space** = start / stop, **M** = marker, **Z** = zero the display. The step counts as done once every task has 3 saved trials for this date and participant (or a task's own `"trials"` in `tasks.json`); each task button's tooltip shows the count. |
| **5 · MVC / RVC** | **After the task trials. EMG only (Delsys), no IMU board.** Pick a test from the editable protocol (default, lab protocol: in this order: RVC obliques, RVC erector spinae + multifidus, MVC obliques right, MVC obliques left, MVC erector spinae + multifidus; 3 reps each), the live EMG is the main view (live view starts on entering, ready / contract phases shaded on the traces); *Start rep* (**Space**) begins the EMG recording and *Stop rep* (**Space**) ends it: nothing starts or stops by itself, and all sensors' traces fit on one screen. The whole recording counts as the contraction (for an RVC, start once the hold is steady and stop before release). A rest timer follows as a guide. Per rep and sensor: MVC = peak RMS in a moving 0.5 s window inside the hold, RVC = RMS over the recording without its first and last 0.5 s. References: MVC = the largest over all MVC tests, RVC = mean of the reps (untick a rep to leave it out) → `data/<date>/<subject>/mvc_rvc/normalization.json / .csv`, written into every task trial of the participant with EMG after each rep (`emg_normalization.json`). Method and sources: *Method and sources* on the page, `host/mvc.py`. |
| **6 · Data review** | `/review`, the IMU DAQ GUI's Review page: each IMU's angles (and acc / gyro), events, 3D replay with the **key spine angles** at the cursor (6-IMU set: flexion / lateral bend / axial rotation of upper thorax T1–T7, lower thorax T7–T12, upper lumbar T12–L3 and lower lumbar L3–L5, each upper sensor relative to the lower one and 0 in the still hold; **kyphosis** T1–T12 and **lordosis** T12–S2 as the sagittal angle between the two sensors' surfaces, standing curvature included when the calibration has a jig alignment, otherwise shown as Δ from the still hold; *Angles CSV* saves every frame), the GoPro video in step with the cursor (and *Fetch video* for a video still on the camera), the EMG-only recordings too (EMG offset, MVC and RVC reps from `mvc_rvc/`, tagged *EMG only*). The recordings list shows only the date and participant chosen in step 2 (*Only &lt;date · subject&gt;*, ticked on every page load; untick it, or press *Show all participants* in an empty list, to see everyone; a link with `?rel=` to another participant's recording unticks it). A change of participant in step 2 in another tab updates the list at once. For trials with EMG it shows the **EMG** card (raw envelope / 100 ms RMS / % of the MVC reference, time from `emg_sync_tap.json` or the PC clock). |

**Six-face sensor calibration (hidden from the GUI since 2026-12-04):** its result (`jig_calibration.json`) is not
applied to the recordings by the GUI (only by the command-line tool `host/sensor_correction.py`, accelerometer /
gyroscope only), so the step is hidden. The page is still in `index.html` (`data-view="sensorcal"`, add it back to
`VIEWS` in `app.js` and `STEPS` in `flownav.js`). What it did:

**Six-face jig calibration, per board**, before or apart from a session. Boards in the jig, all facing the same way, warm up 10–15 min (the page shows how long the board has been on). *Record six-face trial*, hold each of the 6 faces still ≥ 15 s (a live table ticks off each face), *Stop*: the analysis runs by itself and gives each IMU's accelerometer bias, scale and axis alignment and gyroscope bias (`jig_calibration.json`). The board streams accelerometer + gyroscope (50 Hz) during this recording.

If the server is not running, the browser page shows *Server offline*. Only one server runs at a time; a second
start just opens the browser.

Tests (no hardware, standard library only): `python -m unittest discover -s host/tests -v` from the top folder.
They feed packets built as the firmware builds them through the link parser into the server and check `imu.csv`.

### Connection check (step 1)

A live drawing of the body module (`static/connections.js`): Teensy, bridge, both muxes and every IMU with its wires,
each part OK or with the fault found (`@scan` / `@pod` lines of the firmware), a *Check first* list, and a reset
button on each problem. Cards on the same page: **Hardware reset**, **IMU restarts** (per IMU: restarts, heading kept
or lost, I2C errors; the log is `data/imu_restart_log.csv`) and the **USB dongle**.

**Linked, but the Teensy sends nothing:** the bridge counts the packets it gets from the Teensy (`@bridge … rx=`).
When that count stands still for 3 s while the link to the bridge is up, the *Board* tile shows *Teensy silent* with
the seconds and a banner says what it can be: the Teensy is starting (firmware before 2.8: up to a minute, see
*Start-up time*), has no power, or the wire Teensy pin 8 (TX2) → XIAO D7 is open. No reconnect is needed; the log
says when the Teensy sends again. *USB* is refused for a COM port with Espressif's USB id (the dongle or a bridge):
connected that way, frames arrive but no command reaches the board (seen 2026-12-11); use *Connect dongle*.

**Exclude an IMU:** click an IMU (or its problem card), then *Exclude*; *Include* brings it back (saved in
`settings.json` → `excluded_imus`). An excluded IMU is drawn dimmed, is not counted (`IMU 5 / 5 OK · 1 excluded`),
raises no warning, is not in the live views, the spine view or the heading check, and has no columns in `imu.csv`
(`session.json` → `excluded_imus`). The Teensy still writes it to the SD file. Not while a recording runs; a
recording with every IMU excluded is refused. A Delsys sensor slot that is paired on the base but not used is excluded in Settings → Delsys EMG (*Exclude* / *Include* in the sensor list).

**IMU cards** (Task recording, Calibration): the 3D board and roll / pitch / yaw show the jig-aligned orientation
(`conj(offset) · q`) once a jig alignment exists, so boards that sit parallel read the same; the header says which
frame is shown. Display only, the recorded quaternions are unchanged.

### Hardware diagnose (Teensy on USB)

*Hardware diagnose* (Connection check card, step 1) opens a popup that leads through a bench check of the body
module with the Teensy plugged into the lab PC, so no radio is between the PC and the board (`host/hwdiag.py`,
`static/hwdiag.js`). It was added on 2026-12-11 after the contact fault on bus A (see *Open hardware questions* in
`CLAUDE.md`) took several manual swaps to locate. The popup has five pages: prepare (module and IMUs on the table),
move the USB cable from the power bank to the PC (each with a schematic drawing), the checks, the wiggle test, and
the result. Nothing runs or moves on by itself (the operator's request, 2026-12-11): *Open the port* connects and runs
only the USB check; every other check runs when its own *Run* button or the footer's *Run next check* is pressed, and
then waits; a check can be run again; the page changes only on a button press. Checks that were never run are
"skipped (not run)" in the report.

| Check | What is done | Pass |
|---|---|---|
| Teensy on USB | the port is opened and `@info` awaited for 10 s | the firmware answers |
| Firmware and start-up | version against `FW_VERSION` of the sketch in this folder, `srsr`, `boot_bus` | not older than the sketch; not started by the watchdog; both buses idle at power-up |
| SD card | `@stat sd=`, `free_mb` (no file is written) | card found, at least 500 MB free |
| Muxes and IMUs | `k` (scan): every mux at 0x70, every channel of the pod list | each mux answers, a BNO085 at 0x4A / 0x4B behind each channel in use, nothing on the others |
| Data rate and I2C errors | 5 s of `@stat` after the IMUs started again | each IMU at least 90 % of the frame rate; no I2C error, no missed frame tick |
| Bus power switches | `#Pa`, `#Pb` where `@info bus_pwr` has them | the IMUs of the bus start again within 25 s (their reset cause, `@imuid`, is shown but not judged) |
| Serial wires to the XIAO | a second connection over the radio link used last (WiFi or dongle) while USB stays connected | the Teensy's lines arrive through the bridge (TX2, pin 8); a command sent through the bridge raises `@pong rx=` (RX2, pin 7) |
| Cable wiggle test | 30 s (repeatable) in which the operator bends every cable; every `@pod` loss, I2C error, `@vdip`, Teensy restart and USB drop is listed as it happens | no event |

A failed check names the part to look at: "mux does not answer" points to the Teensy → mux lead and the Teensy
pins of that bus, "nothing behind channel n" to that IMU's cable, and in the wiggle test the firmware's `nomux` /
`noimu` counts (firmware 2.7) say whether the mux or the IMU stopped answering. The numbers 90 %, 5 s, 500 MB and
30 s are lab choices without a literature source. The result is saved as `data/hw_diag/hwdiag_<time>.json`, and
*Reconnect* on the last page goes back to the WiFi or dongle link once the cable is back on the power bank.

**Restarts:** where a restart can cure what a check found, the diagnose does it itself, once, and repeats the check:
the Teensy (`#!T`) when it is silent on USB, does not answer the scan or not every IMU starts after it; the bridge
(`Z` restart) when its serial wires pass no data; the dongle (`Y` restart) when nothing arrives through it. A board
that records by itself is first told to end (`E`). A check that passed only after a restart is a warning, and the
restart is listed with it and in the report (`restarts`). A bridge that is not reached over WiFi cannot be restarted
from the PC; the popup then says to unplug the USB cable for a few seconds.

Limits: the power-switch check shows that the firmware cycled the bus and the IMUs came back, not that the supply
really dropped: on 2026-12-11 the lab board's IMUs reported "internal reset" after the whole module had lost its
5 V, because the firmware sends each IMU a reset command at start, so the reset cause cannot confirm a power cut.
The scan and the power-switch test restart the IMUs (new headings: do the spine calibration again), so the
diagnose is refused while a recording, an SD fetch or a link test runs. The IMU and mux reset wires are only
reported as set in the firmware, not tested. With the simulator (`--sim`) the simulator stands in for the USB port
and the bridge check is skipped; `--sim-fault flaky:T7` gives the wiggle test something to find, `nopwr:A` a power
switch that does not cut. **Checked on the simulator and in a browser only (2026-12-11). Not tested on the real
board:** the USB run on the Teensy (also how the COM port comes back after the Teensy restart), the bridge check
over the dongle, and the bridge and dongle restarts.

### Spine view

The 3D spine model (Task recording panel, the Spine page, and the *Spine model* card in Data review) is posed from
the calibrated IMUs. *IMU trails* draws each sensor's path in its own colour (live: the last 400 poses; Review: the
3 s before the cursor, at most 120 poses). *Global axes* shows the X / Y / Z triad of the frame the model moves in: fixed at the
calibration, vertical = gravity, left-right = the forward-bend axis. The letters are the sensors' own axes in the
still hold, snapped to the nearest anatomical direction. The frame does not follow the body, and its heading comes
from the jig alignment, not from north.

### What a recording contains

`data/<date>/<subject>/<subject>_<task>_trialNN/`

| File | Content |
|---|---|
| `imu.csv` | every frame that arrived over the link: `frame, t_us` (Teensy clock), `pc_time_s`, per IMU `ok, fresh, w, x, y, z`, then per IMU `age_us`; with accelerometer + gyroscope on (option *Record accelerometer + gyroscope in every trial*, default on) then per IMU `ax, ay, az` (m/s², with gravity), `gx, gy, gz` (rad/s), `acc_new, gyr_new` (1 = a new 50 Hz sample on this frame; other frames repeat the last one) |
| `events.csv` | start, stop, markers, link drops: PC time, frame, Teensy time; `beep_start` / `beep_stop` = when the start / stop tone began on the PC's speakers |
| `session.json` · `summary.json` | what / who / when, firmware and bridge, `extras` / `extras_hz`; frames, missing frames (with ranges), length, SD file name, `rates_hz` (new quaternion / accelerometer / gyroscope samples per second, per IMU) |
| `sd_TRIALnnn.CSV` | the Teensy's SD copy (fetched over the link) |
| `imu_filled.csv` | `imu.csv` with every missing frame taken from the SD copy (`src` = `link` or `sd`) |
| `spine_cal.json`, `session_record.json` | calibration and the session + participant information at the time of recording. `session_record.json` = `{"session": {...}, "participant": {...}}`, one record saved by step 2 in the subject folder and copied into every trial. Folders from before 2026-12-04 have `session_info.json` and `participant.json` instead; the GUI reads both forms (`recorder.read_record`). |
| `spine_kinematics.csv` · `spine_kinematics.json` | written by itself when a task recording stops (`host/spine_export.py`; not for the calibration recordings), one row per frame of `imu_filled.csv` (or `imu.csv`): **sensor-to-sensor orientations** of adjacent IMUs (`rel_<up>_<lo>_qw..qz` = conj(q<sub>lo</sub>)·q<sub>up</sub> of the jig-aligned quaternions: the upper sensor in the lower sensor's frame, identity when parallel as in the jig), the **joint rotations** since the still hold in the body frame (`<joint>_<up>_<lo>_qw..qz`) and their **joint angles** (`…_flex_deg`, `…_lat_deg`, `…_axial_deg`: intrinsic X-Y-Z, + = forward / left / left, 0 in the still hold), `kyphosis_deg`, `lordosis_deg` (`…_delta_deg` without a jig alignment). Same maths and calibration as the Review page (jig offsets, and the new offset from the restart on for an IMU that restarted mid-trial); cells are empty where an IMU of the pair was not running. The `.json` lists every column with its unit, sign and frame, and the calibration used. Rewritten when the gaps are filled from the SD copy, a heading re-zero or a heading from the forward bend (jig alignment lost) changes the trial's `spine_cal.json`; made on first opening in Data review for older recordings, or `python host/spine_export.py <trial folder>`. `tests/test_spine_export.py` checks it against the page's JavaScript. |
| `video/` | with GoPros on: `<trial>_cam1.mp4` (`_cam1_ch01.mp4`, … for long videos split into chapters on the card), and `video.json`: each camera's model, serial, video settings, PC times of the start request / answer / first "encoding" state and of the stop, and the files (copied, or still on the card with their SD path). `sync_tap.json` from `tools/gopro_sync.py`, `sync.json` = offsets set by hand in Review |
| `<emg>.csv` · `<emg>_aux.csv` · `<emg>_timing.csv` · `emg.json` | with Delsys EMG on (`<emg>` = the file name set in Settings, default `emg`): EMG of the active sensors, or all 16 slots (`sample, t_s`, `<name>_emg`, 2000 Hz), the 9 AUX channels of each sensor active at Start (`<name>_aux1..9`, 148.148 Hz; optional), the PC arrival time of every data block (optional), and `emg.json` (always this name): base, sensors, rates, sample counts, START / STOP times, the sync window and `files` (the names used). `emg_sync_tap.json` from `tools/emg_sync.py` |
| `imu_corrected.csv` · `imu_corrected.json` | optional, from `python host/sensor_correction.py <recording>`: every source column unchanged plus per IMU `ax_c … gz_c` (accelerometer / gyroscope corrected with the newest valid six-face jig calibration); the JSON names the calibration file (path, SHA-256) and the parameters used. The accelerometer is corrected only where a leave-one-face-out check shows the correction helps; the quaternions are not corrected. |

### Data quality alarm

A task trial (not the step 3 calibrations) is checked against these rules, and a red alarm shows for 3 s when one is
broken (added 2026-12-12 at the user's request for research-grade data; `server.py` *data-quality alarm*,
`tests/test_quality.py`):

- **At the start:** an IMU in use has no valid heading: it restarted and was not restored, lost its jig alignment, or
  its heading came from the standing posture, the forward bend or the magnetometer bridge (none of these three is
  validated against a reference yet). There is also an alarm when the participant has no spine calibration.
- **During the trial:** an IMU restarted (heading lost: re-record), or an IMU sent no data (`<IMU>_ok` = 0) in any
  frame. Every missing frame counts; a short dropout with the heading kept still leaves frames empty.
- **At Stop:** one alarm lists everything that was found.

Frames lost on the radio are not counted: the SD copy fills them. The result is saved in `summary.json` as
`quality` (`research_grade` true / false, `issues`, `missing_frames` per IMU, `restarted`) and each alarm as a
`quality` row in `events.csv`; the recorded data is not changed. These rules are the lab's own choice of "research
grade" (complete data, a heading from the jig or a still-stand re-zero), not a published standard.

### Settings (⚙ in the top bar, key `S`)

A drawer on the right, as in the IMU DAQ GUI. It opens from every step and from Data review (the same button and key
there). Data review shows the main page's own drawer: it loads the main page as `/?embed=settings` in a frame over the
whole window (`static/settingsframe.js`, `settingsframe.css`), where only the drawer is shown, and removes the frame
when the drawer closes. So every setting and every card behaves the same on both pages, and a setting changed in Data
review is saved the same way. Inside that frame only `S` and `Esc` work (no `Space` = record), and a link in the drawer,
such as *Connection check ›*, opens that step of the main page in the window.

- **GoPro cameras:** *Record video*, *Download after stop*, *Require all cameras* (refuse to start when a camera does
  not start), *Connect* / *Disconnect*, the cameras found (battery, SD card, recording, copy progress) and their video
  settings (resolution, frame rate, lens, HyperSmooth: same on all cameras, applied again whenever a camera connects).
- **Delsys EMG:** *Record EMG*, *Require EMG*, the Trigno SDK host, *Connect* / *Disconnect*, the paired sensors (give
  each slot a name, e.g. `ESL`, to name its columns), live EMG / AUX rates, base serial and firmware. **Files:** the
  file name (fields `{trial}` = trial folder name, `{subject}`, `{task}`, `{date}`, `{trialno}`; e.g. `{trial}_emg` →
  `sub01_walking_trial01_emg.csv`; letters, digits, `_ - .` only; the next trial's names are previewed), EMG columns
  (active sensors, or all 16 slots; all 16 are kept anyway when an active sensor has several EMG channels), *Save AUX*
  (needed for the tap sync check) and *Save timing log*.
- **IMU recording:** *Record IMU* (on by default). **Off** is for sessions without the IMU set: trials record EMG
  and / or video only. The board is then not connected (turning it off closes the link, turning it on opens it again),
  nothing of it is checked or shown, the IMU calibration (3a to 3c) is skipped, and Task recording starts without a
  board as long as *Record EMG* or *Record video* is on. Such a trial has no `imu.csv`; `session.json` and
  `summary.json` say `"imu_recording": false`, and its duration is the time between start and stop on the PC clock.
  In Review its time axis is the PC clock from the first EMG sample (without EMG: from the trial's start), and it is
  tagged *no IMU*. Also: record accelerometer + gyroscope in every trial, fill missing frames from the SD copy, reconnect
  to the last board at start; frame and accelerometer rates, firmware, IMUs streaming; *Restart IMUs*. The IMU rates
  themselves are firmware constants (`FRAME_PERIOD_US`, `EXTRAS_US`).
  *Beep when a recording starts and stops* (on by default; *Test* plays both tones): the PC's speakers sound a high
  tone (1320 Hz, 0.35 s) once a recording runs and a low tone (440 Hz) as soon as Stop is pressed, for task trials,
  the calibration recordings and jig recordings, also with *Record IMU* off. One open GUI page plays it (a browser
  lets a page make sound only after a click or key press in it) and reports when the tone began; `events.csv` gets a
  `beep_start` / `beep_stop` row at that PC time with the IMU frame / Teensy time that had arrived by then. The start
  tone begins about 0.1 s after the recording started (inside the IMU data and the video); the stop tone about 0.1 s
  after Stop, when the IMUs have usually stopped already. The time includes the browser's estimate of the audio
  output delay, which has not been checked against a microphone: for frame-accurate video sync keep using the tap.
  MVC / RVC trials have their own cue beeps on that page.

### Magnetometer comparison (firmware 2.5)

*Settings → IMU recording → Magnetometer comparison* (Off / 10 / 50 / 100 Hz). The orientation the GUI records and
uses is the BNO085 **game rotation vector** (accelerometer + gyroscope): no magnetometer, so its heading starts
wherever the IMU started and is lost by a restart. With the comparison on, each BNO085 *also* sends its **rotation
vector** (the same fusion with the magnetometer: heading against magnetic north, the same after every restart) and its
calibrated magnetic field. Nothing else changes: `imu.csv`, the spine model, the calibrations and every angle keep
using the game rotation vector. This is for finding out, in the room where you measure, whether the magnetometer
heading is good enough to use: steel and electronics bend the field indoors, by a different amount at every sensor.

- Board: `#V0` off, `#V1` / `#V5` / `#V9` = 10 / 50 / 100 Hz (`@info … mag_us=`; off at power-up, the GUI switches it
  on again). `@stat` gains `mhz=` (rotation vector rate per IMU), `racc=` / `macc=` (rotation vector / magnetometer
  accuracy, 0 unreliable … 3 high). The SD file gains per IMU `mw mx my mz rv_err bx by bz rv_acc mag_acc rv_new mag_new`.
  Every extra report costs I2C time (see *I2C budget*): start with 10 Hz and check that *Frames* stays at 100 Hz.
- Trial folder: `mag.csv` (one row per frame with a new sample, joined to `imu.csv` by `frame`) and
  `mag_compare.json` (`host/mag_compare.py`, also `python mag_compare.py <trial folder>`).
- IMU cards: magnetometer accuracy, field strength, and Δ = heading of the rotation vector minus the game rotation
  vector's. Review: a *Magnetometer comparison* card.
- After an IMU restart the comparison is also used for one thing: the heading jump of the restarted IMU is measured
  from Δ just before and after the restart (*magnetometer bridge*, `docs/hardware.md` *After an IMU restart*). Only
  the jump is taken from the magnetometer; the recorded quaternion stays the game rotation vector.
- What is compared: both quaternions agree on "up", so `q_rv = Rz(δ) · q_game`. δ of one IMU is constant while neither
  is wrong. For a pair of neighbours, `δ_upper − δ_lower` (minus its start value) is the disagreement of the two methods
  about the pair's relative heading. *Return* (first vs last second, per method) is that method's own error when the
  posture is the same at both ends; with the sensors fixed in the jig and carried through the measuring space, any
  change of the sensor-to-sensor orientation (`rel_max`) is error.
- Over the USB dongle the bridge sends the `M` packets on its reliable channel (they can arrive after their frame; the
  PC matches by frame number). The SD copy holds every sample; the comparison reads it when it was fetched.

### GoPro cameras (USB)

`host/gopro.py` is the IMU DAQ GUI's module (`host/gopro.py` in Juno31/imu-daq), USB only here. HERO9 Black and
newer (Open GoPro; written for the HERO13 Black; used with three cameras on 2026-12-07, when a start refused with HTTP 500 led to the retry in `gopro.py`; tested against the simulator `host/sim_gopro.py`). On each camera: *Preferences → Connections → USB Connection → GoPro
Connect*, and *Auto Power Down → Never*: over USB a camera cannot be switched on or woken up. Each camera on USB-C is
its own network adapter; the camera is at `172.2X.1YZ.51:8080` (X Y Z = last three digits of its serial number) and is
found from the PC's own address on that network, no setup. Press *Connect* in Settings once per session.

- **Start:** the cameras are switched to video, then started; the GUI waits until each one reports *encoding*
  (Open GoPro status 10), at most 3 s, and only then starts the IMUs. **Stop:** IMUs first, then the cameras. So the
  video always covers the whole IMU recording. Six-face jig trials and the calibration trials (still hold, bend) have
  no video.
- **Timing:** `events.csv` gets `gopro_start_sent`, `gopro_start_ack`, `gopro_start_encoding`, `gopro_stop_sent`,
  `gopro_stop_ack` per camera (text = camera, ms after the request), at the PC time of each step, with the board time
  `t_us` of the newest IMU frame that had arrived by then. Use `t_us` (or `pc_time_s`) to place them on the IMU time axis;
  the `frame` of the start rows is the live stream's numbering, which restarts at 0 with the recording.
- **What the timestamps can and cannot do:** the first video frame lies between the start request and the first
  *encoding* state (~0.3 s apart on the simulator; measure your camera with `tools/gopro_sync.py --summary data`).
  GoPro does not publish where in that window recording begins, and the camera clock (file times) has 1 s steps.
  For frame-accurate alignment tap one IMU sharply where the camera sees it, right after Start, and run
  `python tools/gopro_sync.py <trial folder> --imu L5 --video-tap <s>`: it finds the tap in that IMU's accelerometer
  (±10 ms at 50 Hz) and writes `video/sync_tap.json` with the offset (video time + offset = IMU time) and how far the
  timestamps alone were from it.
- **Failures:** no camera, a camera that does not answer (3 s) or does not start recording: the trial is recorded
  without video, with a warning and a `gopro_start_error` event, unless *Require all cameras* is on (then it does not
  start). A camera unplugged during a trial: `gopro_stop_error`, the IMU recording is unaffected. A copy that breaks
  leaves no half file; the video stays on the SD card.
- **Video left on the card:** with *Download after stop* off (or after a failed copy) `video.json` notes each
  camera's files on the SD card (`"state": "on card"`). The Review list then shows *Fetch video from GoPro*, and the
  Review video card a *Fetch video* button: connect the camera (Settings → GoPro cameras → Connect) and press it. The
  camera is recognised by its serial number; the files by the SD paths noted at Stop or, for trials without them, by
  the file creation time closest to the start request (within 30 s; the camera clock may report PC local time or UTC,
  both are tried). Chapters of a long video are copied together.
- **Review video player** (`/review`, card *Video*): every camera of the trial side by side in one row, each in step with the IMU cursor (play, pause,
  step, speed, drag). Each camera has its own offset; the controls act on the camera picked in *Offset of* or clicked. The offset (IMU time at video time 0, in s) comes from, in
  this order: `video/sync.json` (set by hand here: *−1 frame* / *+1 frame* / type it, *Save offset*; *Reset* removes
  it), `video/sync_tap.json` (`tools/gopro_sync.py`), else the middle of the timestamp window. A HERO12 / HERO13
  records HEVC (H.265) only. The player never gives the browser a HEVC file (a browser plays it only through a
  hardware decoder in its graphics process, the part that fails first); it plays an **H.264 copy**
  (`host/video_h264.py`): `video/h264/<same name>.mp4`, picture only, the same frames and frame times as the camera's
  file (at most 1080 lines, a key frame every 0.5 s), made by ffmpeg at low priority right after every download
  (`settings.json` `"video_h264": false`: only when the trial is opened). A trial without a copy gets one when it is
  opened; the tile shows the progress. The camera's file stays untouched (use it for analysis and
  `tools/gopro_sync.py`). ffmpeg: `IMU_FFMPEG`, an `ffmpeg` on the PATH, or the Python package `imageio-ffmpeg` (in
  `requirements.txt`; installed with pip on first use when missing, which needs internet once).
- **Without a camera:** `start.bat --sim --sim-gopro 2` adds two simulated cameras (`host/sim_gopro.py`);
  `--sim-gopro-mp4 FILE` makes them record a real MP4 (to try the player).

### Delsys EMG (Trigno SDK)

`host/delsys.py` records Delsys Trigno EMG itself through the **Trigno SDK**: the Trigno Control Utility's TCP server
(Delsys: "a license-free server which delivers digital samples over a TCP/IP connection",
[delsys.com/support/trigno-sdk](https://delsys.com/support/trigno-sdk/); protocol from the *Trigno SDK User's Guide*
MAN-025-3-5). EMGworks is not used and cannot be started from here: Delsys documents no remote control for it (its only
external start / stop is the hardware Trigger Module). Used with the lab's Trigno Control Utility 3.5.9 (rates and command timing below were measured on the lab PC, 2026-12-04) and tested against the simulator `host/sim_delsys.py`.

- **Setup:** close EMGworks (the guide does not say whether both can use the base at once), start the Trigno Control
  Utility (installed with EMGworks, or standalone from the SDK page), pair the sensors there, then Settings → Delsys EMG
  → *Record EMG* and *Connect*. The SDK host is `127.0.0.1` when the base is on this PC.
- **Rates:** on Connect the GUI sets `ENDIAN LITTLE`, `BACKWARDS COMPATIBILITY ON`, `UPSAMPLE ON` (the guide's fixed
  2000 Hz EMG / 148.148 Hz AUX on the data ports). `MAX SAMPLES EMG? / FRAME INTERVAL?` gives the sensors' native
  rate instead (1925.9 Hz for the lab's sensor; 0 with none paired), so it is saved only as `rates.native`. Checked on
  the lab PC (TCU 3.5.9, 2026-12-04): the ports delivered 2000.0 / 148.15 samples per second of PC clock. AUX 1–3 of
  that sensor are its accelerometer (|a| ≈ 1 g at rest). Data: port 50043 = 16 EMG channels, 50044 = 16 × 9 AUX channels, float32 (guide 6.1). Which AUX
  channels hold the accelerometer depends on the sensor model and mode (guide section 7).
- **Start:** after the GoPros, before the IMUs: `START`, then the GUI waits for the first EMG data (≤ 3 s) and only
  then starts the IMUs. **Stop:** IMUs first, then, 0.3 s later, `STOP` (the real Trigno Control Utility stops the stream the moment STOP arrives); data still on the way is kept (until 0.3 s without any). START and STOP each take 1.5–2.9 s to be answered on TCU 3.5.9, so Start and Stop take that much longer. So
  the EMG covers the whole IMU recording. Six-face jig trials have no EMG.
- **Timing:** `events.csv` gets `emg_start_sent`, `emg_start_ack`, `emg_start_first_data`, `emg_stop_sent`,
  `emg_stop_ack` with the PC time and the board time `t_us` of the newest IMU frame by then.
- **What the timestamps can and cannot do:** EMG sample 0 was taken after `START` was sent and no later than the
  arrival time of any data block minus the samples before it (a sample cannot arrive before it is taken). `emg.json`
  `sync.emg_t0_window` is that window (PC time) and `emg_t0_window_ms` its width; the Stop summary shows it too.
  On TCU 3.5.9 the window is 2.6–2.7 s wide, because `START` is answered only ~2.6 s after it is sent, and the
  latest possible sample-0 time is 33–57 ms after that answer. So the timestamps alone do not align EMG to the IMUs. Measure it over many trials with
  `python tools/emg_sync.py --summary data`. For the true offset, tape an IMU to a Trigno sensor (or tap both
  together), tap sharply right after Start, record with accelerometer + gyroscope on, and run
  `python tools/emg_sync.py <trial folder> --imu L5 --slot 1`: offset of EMG sample 0 on the IMU time axis
  (± ~13 ms from the two accelerometer rates), and its distance from the timestamp window (`emg_sync_tap.json`).
- **Live EMG view** (Task recording → Live signals → *EMG*): each active sensor's signal (up to 8), *Raw* (min / max
  of every 5 ms, in mV) or *RMS* (moving 50 ms), scale *Auto* / ±0.2 / ±1 / ±5 mV, same 5 / 10 / 30 s window as the
  IMU plots, and each sensor's RMS over the window. It shows during a trial, and between trials with *Live view* on:
  the base then keeps streaming (nothing is saved outside trials) and a trial joins that stream at the next whole
  sample instead of sending `START`, so it starts without the ~2.6 s wait. `emg.json` `sync.file_start_in_stream`
  is the stream sample where the file begins; the sync window is shifted by it. *Live view* off (or Disconnect)
  sends `STOP`. The section is hidden while *Record EMG* is off.
- **Failures:** no SDK server, `START` refused, or no data within 3 s: the trial is recorded without EMG, with a
  warning and an `emg_start_error` event (no half EMG files), unless *Require EMG* is on (then it does not start).
  A stop trigger from a Trigger Module is noted (`emg_stop_trigger`).
- **Without a base station:** `start.bat --sim --sim-delsys` adds a simulated Trigno SDK server (it copies the real
  TCU 3.5.9 reply framing and START / STOP delays). **With one, but no IMU board:** `python tools/emg_hwcheck.py`
  records a few trials and checks them (whole samples, rates, file rows, sync window, per-sensor levels).

### When the WiFi drops

- **The SD card always has every frame.** When frames go missing on the link, the GUI fetches the SD file after
  *Stop* and fills the gaps (option in ⚙ Settings → IMU recording, on by default; or *Fetch SD* per recording).
- **All SD copies of a session at once.** In *Data review*, each session (date · participant) in the recordings list has
  **Fetch all SD · n**: it downloads the SD file of every board recording of that session that has no copy in its folder
  yet (task trials, calibration holds, jig recordings), oldest first, one after the other, and skips the ones already
  there. The button shows the progress and becomes *Cancel*; a recording cannot start while it runs. Each copy is
  checked against the frames that arrived over the link (`summary.json` → `sd_check`: common frames, time stamp and
  quaternion mismatches, frames missing in the SD file itself) before the gaps are filled. A file that holds another
  recording under the same number (card cleared or swapped since) is not used: it is kept as `wrong_sd_TRIALnnn.CSV`
  and reported. The result under the session head lists fetched / already here / failed, frames filled and still
  missing, and the reason for every failure. No firmware change (uses `#Fnnn`, firmware 2.3 or newer).
  `tests/test_sd_fetch_all.py`.
  *Fetch SD* works for any recording whose file is still on the card, not only the newest: the PC asks for the file
  by its number (`#F007` → `TRIAL007.CSV`, the name in `summary.json`). This needs firmware 2.3 (`@info … fetch=1`).
  With older firmware the PC falls back to `D`, which sends only the last closed file. Every board recording makes
  a new file (each task trial, each calibration hold, each jig recording), so there only the most recent one can be
  fetched; the GUI then says to flash 2.3 or to copy the file from the card.
  In the *Data review* list, *Fetch SD copy* stands under every recording that has missing frames and no SD copy yet.
  A recording without missing frames shows it only after its card was clicked (the button then stays for that card
  until the page is reloaded); *Fetch all SD* still includes it.
- **A recording keeps going if the link is lost.** The GUI reconnects by itself. If *Stop* is pressed while the
  link is down, the PC files are closed and the board is told to stop as soon as the link is back.
- No SD card: recordings are saved on the PC only (the GUI warns).
