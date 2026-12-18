# Using the GUI

How the recording program works, step by step, and what it writes. Back to the [README](../README.md).

## Run the GUI

Double-click **`start.bat`** (Python from `.venv` in this folder, then the conda env `imu-record`, then the older env `daq`, then the PATH). Use
`start.bat --sim` to try everything with the **board simulator** (no hardware needed; `--sim-jig` puts its IMUs in a jig that rests on its 6 faces during a six-face recording). The simulator stands still
for 8 s, then bends for 8 s, and `--sim-drop 0.02` loses 2 % of the frames on the "WiFi". The GUI needs only the
Python standard library plus numpy and pandas; pyserial is needed only for the USB connection. The packages and
their versions are fixed in `environment.yml` (conda) and `requirements.txt` (without conda); `setup.bat` installs
them (README, *Set up the program*).

The top bar keeps the seven steps in order. An underline marks the current step and a check marks a completed
step. Select the IMU or EMG summary for device details. On smaller screens the steps move to a second row.

**Task recording** opens in **Compact** by default. The browser remembers your layout. Switch layouts
during a trial without interrupting recording. The recording controls stay at the bottom in both layouts.

- Choose a task by clicking its icon or name in either layout. With a task button focused, use the arrow
  keys to change tasks. Hover over a button to see how many trials you have recorded.
- **Compact** puts the task buttons below the device status and above the trial controls. At widths of 1000 px and above
  the IMU angles and EMG waveforms sit side by side. They stack on smaller screens. Select a heading to
  collapse one panel and give the other more room. Select **Raw** for EMG waveforms and **Live view**
  for a preview between trials. The time axis ends at the latest EMG sample. The 5, 10 and 30 second
  controls above the IMU angles set the time window for both panels.
- **Trial details** shows the task instructions, destination folder and SD status. **Event log** (key **2**)
  opens the log, including warnings and errors. **Recordings** opens saved trials between recordings.
  Close these panels with **Esc** or ×.
- **Full** shows the task buttons in a grid, IMU boards, accelerometer and gyroscope plots, and the inline log
  and saved recordings. At widths of 1280 px and above it also shows the spine panel on the right.
  Close the model with × and restore it under *Settings → IMU recording → Show the spine view in Task
  recording (Full)*. The model stops rendering when hidden.

| Step | What you do |
|---|---|
| **1 · Connect & check** | Bridges announce themselves every second and are listed; click *Connect*, or type the address (`192.168.4.1` on the bridge's own network). *Connect USB* uses the Teensy's cable instead (same protocol). The [connection check](#connection-check-step-1) shows every wire live. Recording options and GoPro cameras: *Settings*. The step is ticked in the step strip while every status card is green or *Off* (a part switched off in Settings, for example cameras: "trials without video"); a yellow or red card, or a part that is on but not connected, takes the tick away. |
| **2 · Session & participant** | One page, one form, one **Save**: test date, subject ID, name, group, age, sex, height, weight and notes → one record `data/<date>/<subject>/session_record.json` (and a row in `participants.xlsx`; BMI is calculated on saving). The height scales the spine model. The list of all participants above the form is sorted by Subject ID, lowest number first (IDs without a number last). Subject IDs are **S and three digits** (S021); typing `s21` or `21` gives S021, and **+ New participant** takes the next free number (highest ID below S900, plus one; S900 to S999 are kept for tests, S999 is the test subject). Participants that already have an ID of another form (MAGTEST) keep it. The chosen date and participant stay chosen: only a choice made in a window is saved, and every other open GUI tab (and Data review) takes it over, so the last choice wins. **Delete** on a row first shows what exists for that ID (recordings by kind, MVC / RVC repetitions, session days, files, size); with recordings, the ID must be typed to confirm. Nothing is erased: every `data/<date>/<subject>/` folder is moved to `data/_deleted/<time>_<subject>/` with a `deleted.json` (the participants.xlsx row and the counts), and the row leaves participants.xlsx. Camera and six-face jig calibration recordings stay in place unless unticked, because other participants' recordings use them. To undo, move the folders back and press Save in step 2. Older records with more fields (times, location, team, health items) stay readable, and those fields are kept when such a record is saved again. |
| **3 · Calibration** (subtabs *Camera* and *Sensor*, 2026-12-12) | **Camera** subtab: **once per camera placement, not per participant** (user, 2026-12-12). Two steps (user, 2026-12-13): **A · Lens, each camera**, one tile per camera with the still of its newest video (*Take view image* records 1.5 s on that camera so the image shows what it sees now) and *Record lens*, which records that camera only (task `camlens`, `<subject>_camlens_trialNN`) while the board is moved in front of it; **B · Placement, all cameras**, *Record placement* (task `camcal`, `<subject>_camcal_trialNN`) with the board flat on the floor. Video only, no IMU, no EMG, saved under the participant chosen in step 2 (or `sub01`). After Stop the videos are copied and the lens / placement are computed by themselves, with a progress bar, and the cards show the results and what is in use. Every recording uses the last calibration that passed its checks and was recorded before it, from any date or participant. See *Camera calibration* under the GoPro section. **Sensor** subtab (the earlier step 3), **per participant, in two groups.** **IMU** (with the live IMU signals): **a · jig alignment** (all IMUs in the jig, same orientation: tilt and heading against a reference IMU → `jig_alignment.json`), then on the body **b · still hold** (key `C`: records 5 / 10 / 20 s, stops by itself, saved as `<subject>_calstill_trialNN`) and **c · forward bend** (key `B` to start and stop, saved as `<subject>_calbend_trialNN`) → the spine calibration saved with every trial (`spine_cal.json`). There is no separate Static task any more; earlier recordings can be picked under *Use an earlier recording*. The IMU calibration recordings (a–c and the heading re-zero) are IMU only: they never start the Trigno base, so an EMG problem cannot warn during or block them. **EMG** (with the live EMG signals): **d · EMG offset**, a 5 / 10 / 20 s resting baseline (relaxed, still), saved under `mvc_rvc/<subject>_rest_repNN` → `rest_mV` per sensor in `normalization.json`. |
| **4 · Task recording** | Choose a task from `tasks.json` and a trial number. **Space** starts or stops recording, **M** adds a marker and **Z** zeros the display. The step counts as done once every task has 3 saved trials for this date and participant (or a task's own `"trials"` in `tasks.json`). |
| **5 · MVC / RVC** | **After the task trials. EMG only (Delsys), no IMU board.** Pick a test from the editable protocol (default, lab protocol: in this order: RVC obliques, RVC erector spinae + multifidus, MVC obliques right, MVC obliques left, MVC erector spinae + multifidus; 3 reps each), the live EMG is the main view (live view starts on entering, ready / contract phases shaded on the traces); *Start rep* (**Space**) begins the EMG recording and *Stop rep* (**Space**) ends it: nothing starts or stops by itself, and all sensors' traces fit on one screen. The whole recording counts as the contraction (for an RVC, start once the hold is steady and stop before release). A rest timer follows as a guide. Per rep and sensor: MVC = peak RMS in a moving 0.5 s window inside the hold, RVC = RMS over the recording without its first and last 0.5 s. References: MVC = the largest over all MVC tests, RVC = mean of the reps (untick a rep to leave it out) → `data/<date>/<subject>/mvc_rvc/normalization.json / .csv`, written into every task trial of the participant with EMG after each rep (`emg_normalization.json`). Method and sources: *Method and sources* on the page, `host/mvc.py`. |
| **6 · Data review** | `/review`, the IMU DAQ GUI's Review page: each IMU's angles (and acc / gyro), events, 3D replay with the **key spine angles** at the cursor (6-IMU set: flexion / lateral bend / axial rotation of upper thorax T1–T7, lower thorax T7–T12, upper lumbar T12–L3 and lower lumbar L3–L5, each upper sensor relative to the lower one and 0 in the still hold; **kyphosis** T1–T12 and **lordosis** T12–S2 as the sagittal angle between the two sensors' surfaces, standing curvature included when the calibration has a jig alignment, otherwise shown as Δ from the still hold; *Angles CSV* saves every frame), the GoPro video in step with the cursor (and *Fetch video* for a video still on the camera), the EMG-only recordings too (EMG offset, MVC and RVC reps from `mvc_rvc/`, tagged *EMG only*). The recordings list shows only the date and participant chosen in step 2 (*Only &lt;date · subject&gt;*, ticked on every page load; untick it, or press *Show all participants* in an empty list, to see everyone; a link with `?rel=` to another participant's recording unticks it). A change of participant in step 2 in another tab updates the list at once. *Only task recordings* (kept between page loads) leaves only the step 4 task trials in the list and hides the calibrations (jig, still hold, forward bend, re-zero) and the EMG-only recordings (EMG offset, MVC, RVC). For trials with EMG it shows the **EMG** card (raw envelope / 100 ms RMS / % of the MVC reference / *Processed*, time from `emg_sync_tap.json` or the PC clock) and the **EMG analysis** card (see *EMG post-processing* below). |
| **7 · 3D markerless** | `/markerless`, after the experiment: camera self-calibration of a session from the participant's keypoints, Video pose / 3D of its trials, the 3D skeleton with the cameras next to the aligned video (2D keypoints and the 3D drawn back on the image), exports (CSV, JSON, OpenSim TRC). Details: *Step 7 · 3D markerless* under GoPro cameras. |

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

The status strip summarizes the board, IMUs, storage, cameras and EMG. Select **WiFi** or **Radio**, **Board**,
**IMU** or **SD card** to inspect the corresponding connection. **Cameras** and **EMG** open their settings.
In **Board**, expand **Link test** to measure the connection or **Options** to manage the radio and WiFi.
Options opens automatically when a dongle connects.

**Connection check** draws the Teensy, bridge, both muxes and every IMU with its wires. The display uses the
firmware’s `@scan` and `@pod` reports. Select a wire or part to inspect it under **Check first**, where faults
and available actions appear. Use **Enlarge** for pin labels, **Fit** to see the whole diagram again and
**Link details** for individual link states and wire colours. Scroll down for **Hardware reset** and
**IMU restarts**, including heading status and I2C errors. The restart log is `data/imu_restart_log.csv`.

**Cameras in the drawing** (2026-12-11): while video is on (Settings → GoPro cameras), the GoPros are drawn top right,
from the PC: over **USB** one cable per camera; over **WiFi (COHN)** the PC goes to a box for the WiFi network (its name
from the camera setup; a router or the PC's hotspot) and from there to each camera. Each camera box shows the GUI's
name (cam1, cam2, …), over WiFi also the camera's own name (e.g. GoPro 8587), its address, the band it was set up on
(2.4 / 5 GHz) and the battery; its state is READY, REC, COPYING, a warning for battery below 20 % or SD below 5 GB
(the limits of the Cameras card in the top bar, lab thresholds), OFFLINE, or NOT FOUND (set up for WiFi on this PC but
never answered). Not connected yet: one *Check first* entry with *Connect cameras*. The **Cameras** summary shows the count of connected cameras.
*ALL CONNECTED* needs every enabled camera ready. With video off the branch is drawn dimmed (OFF) and is
not checked. Checked in a browser on the simulator (`--sim-gopro 3`, with and without `--sim-gopro-wifi`), not yet
with the real cameras.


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

**IMU readouts** in Task recording and Calibration show roll, pitch and yaw in the jig-aligned frame
(`conj(offset) · q`) once a jig alignment exists. The header identifies the frame. The saved quaternions
are unchanged. **Fresh** is the percentage of the last 120 received frames with a new sample for that
IMU. The recording bar reports missing frames separately. **Restarts** shows the individual sensor
restart count from the connection check (`restart_summary` in `host/server.py`). The board's own reboots
are counted separately. A dash means the count is unavailable. Missing IMUs show dashes for their
angles and no trace. Hover over a compact trend to see its angular scale and time window.

Each trend shows unwrapped roll, pitch and yaw. An angle that crosses ±180° goes on past the
edge instead of jumping from the top of the plot to the bottom. The newest sample keeps the displayed value.
Older samples are moved by whole turns, the scale grows past ±180° when needed, and dashed lines then mark
±180°. This is display only as well.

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

### Jig alignment: tilt vs ref

The jig capture (3a) fails only when the jig moved during it (an IMU more than 1.5° from its mean; lab threshold).
*Tilt vs ref* (the angle between an IMU's gravity direction and the reference IMU's) is shown as information and does
not fail the capture: the pods are taken as placed well (user, 2026-12-12), and the jig offset removes whatever tilt
they have. Until then 3° failed it. The game rotation vector alone may be off by 1.5° in tilt per chip (BNO080 / BNO08x
datasheet, Figure 6-12, static non-heading error), so two chips can differ by about 3° when both lie flat; S2 read
5.5–6.9° in every jig slot (2026-12-11), so its offset moves with the pod (chip or board-in-housing), and the jig
alignment is what corrects it. Any tilt error present at the capture is part of the offset, and so of the posture.

### Individual posture (kept calibration set)

The joint angles of a trial are zero in the still hold, so they do not contain the participant's own standing posture.
That posture is the still hold itself, measured in the jig-aligned frame: the jig makes the sensor frames parallel,
the still hold records how far apart they are on the back, and the forward bend gives the body's left-right axis to
express it in. Step 3 therefore keeps **one valid set** per participant (date / subject folder) and shows the posture
from it in the *Individual posture* card under the three IMU calibration cards (`host/posture_set.py`, 2026-12-11).

A set (jig capture + still hold + forward bend) is kept when the jig did not move during its capture (every IMU within 1.5° of its mean; tilt vs ref is not checked, see below), every IMU's heading
in the still hold comes straight from that jig capture (no IMU restarted between the jig and the still hold, so no
standing-posture, forward-bend, magnetometer or re-zero heading), no IMU restarted during the still-hold or bend
recording (`events.csv`), and the bend had at most 25° of twist (the card's existing warning limit; lab threshold,
no source). The **first** set that passes is kept and copied complete into `static/`; a newer set never replaces it
(user, 2026-12-12), and neither does a failed attempt or a still hold without its bend yet. The card's last line
says why the newest attempt was not kept, or that it also passed but is not used. A heading re-zero after the still hold
does not affect the kept set (the still hold was taken before it).

Angles: for each adjacent pair (T1–T7 … L5–S2) the upper sensor relative to the lower one, rel = conj(q0<sub>lo</sub>)·q0<sub>up</sub>
of the jig-aligned still-hold quaternions, in the lower segment's body axes, intrinsic X-Y-Z: flexion + forward,
lateral bend + left, axial rotation + left; 0 = parallel as in the jig. Kyphosis (T1 relative to T12) and lordosis
(T12 relative to S2, sign turned) are the same definitions as `kyphosis_deg` / `lordosis_deg` in
`spine_kinematics.csv`, at the still hold. Relative angles of back-mounted IMUs for kyphosis and lordosis: Paloschi
et al. 2021, *Sensors* 21:6610, doi 10.3390/s21196610 (T3 / T12 / S1, RMSE ≤ 5.6° against motion capture); Kim et al.
2024, *J Clin Med* 13:2728, doi 10.3390/jcm13092728 (T12 / S2). The pair rows use the same method for every pair. They are angles
between the sensor housings on the skin, not between vertebrae, and assume every pod sits on the back the same way
round as in the jig: a housing turned on the skin adds to the lateral / axial values one to one.

Files in `data/<date>/<subject>/` (recordings and `spine_cal.json` are not changed):

| File | Content |
|---|---|
| `static/` | the kept set, complete: copies of the still-hold and forward-bend trial folders, `jig_capture.json` (the jig capture's raw samples), `jig_alignment.json` (the jig values used), `calibration_set.json` (the set, its checks and the posture) and `static_posture.csv` (one row per pair: flexion, lateral bend, axial rotation; kyphosis / lordosis; degrees). Never overwritten; a heading re-zero does not touch the copies |
| `posture_set.json` | `current` = the kept set (same content as `static/calibration_set.json`); `candidate` = the newest still hold / bend and its checks; `later_valid` = later sets that also passed (noted, not used) |
| `jig_captures/jig_<time>.json` | every jig capture with its raw quaternion samples per IMU (the jig "recording"); `jig_alignment.json` keeps the averages only and names its capture in `capture_file` |

Checked with `tests/test_posture_set.py` (synthetic postures, parity with `spine_export.py`, the keep / not-keep rules)
and in a browser on the simulator (2026-12-11). **Not checked on a participant or against a reference system;** the
simulator's jig and body orientations do not match, so its posture values mean nothing.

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
| `video/` | with GoPros on: `<trial>_cam1.mp4` (`_cam1_ch01.mp4`, … for long videos split into chapters on the card), and `video.json`: each camera's model, serial, video settings, PC times of the start request / answer / first "encoding" state and of the stop, the camera clock measured before the start (`clock`) and after the stop (`clock_after`), the video start from the timecode (`timecode`), and the files (copied, or still on the card with their SD path). `sync_tap.json` from `tools/gopro_sync.py`, `sync.json` = offsets set by hand in Review, `aligned/` = the aligned copies (*Save aligned videos*), `pose/` = 2D body keypoints of the aligned videos (*Video pose*), overlay videos `<trial>_<cam>_pose.mp4` and, with a camera calibration, 3D keypoints and trunk angles, `camcal/camera_calibration.json` = the camera calibration made from this trial (*Camera calibration*) |
| `<emg>.csv` · `<emg>.xlsx` · `<emg>_aux.csv` · `<emg>_timing.csv` · `emg.json` | with Delsys EMG on (`<emg>` = the file name set in Settings, default `emg`): EMG of the active sensors, or all 16 slots (`sample, t_s`, `<name>_emg`, 2000 Hz), the 9 AUX channels of each sensor active at Start (`<name>_aux1..9`, 148.148 Hz; optional), the PC arrival time of every data block (optional), and `emg.json` (always this name): base, sensors, rates, sample counts, START / STOP times, the sync window and `files` (the names used). `<emg>.xlsx` is an Excel copy of `<emg>.csv`, written just after Stop: one worksheet named like the file (cut to Excel's 31 characters) with the same rows, and beside them an XY scatter chart with straight lines and no markers, "Raw EMG Signals", one line per EMG column against `t_s`. The CSV stays the file the tools read; a recording longer than a worksheet holds (1,048,575 samples, 524 s at 2000 Hz) gets no copy, and the log says so. For recordings made before: `python host/emg_xlsx.py data` (keeps existing copies; `--force` rewrites them). `emg_sync_tap.json` from `tools/emg_sync.py` |
| `emg_processed.json` | only after *Process EMG* in Data review (`host/emg_process.py`, see *EMG post-processing*): chain and parameters, artefact / zero-run marks per channel, flexion repetitions with their phases, per channel and phase the mean in mV, mean and 95th percentile in % MVC, mean in % RVC, the left-out share, FRR / ERR per repetition, flags. The recording's own files are not changed. |
| `imu_corrected.csv` · `imu_corrected.json` | optional, from `python host/sensor_correction.py <recording>`: every source column unchanged plus per IMU `ax_c … gz_c` (accelerometer / gyroscope corrected with the newest valid six-face jig calibration); the JSON names the calibration file (path, SHA-256) and the parameters used. The accelerometer is corrected only where a leave-one-face-out check shows the correction helps; the quaternions are not corrected. |

Next to the trial folders, `data/<date>/<subject>/sync_report.json` is the result of the last *Sync session* (per
recording: SD copy, each camera's video, aligned copies, complete or not, and why).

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
- **Which body module (firmware 2.10, 2.11):** *Settings → IMU recording → Firmware* shows the version and the board
  profile (`first` = the first module, `perfboard` = the perfboard module; with 2.10 `adafruit` / `sparkfun`); hover
  it, or see *Board* in the board card, for the bus pins, the optional wires and the Teensy serial number. Since 2.11
  both modules have the same pins, so the step 1 connection drawing is right for both. Older firmware shows no
  profile and is the first module. See *Board profiles* in [hardware.md](hardware.md).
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

### GoPro cameras (USB or WiFi)

`host/gopro.py` is the IMU DAQ GUI's module (`host/gopro.py` in Juno31/imu-daq); here it reaches the cameras over
the USB cable or over WiFi (*Settings → GoPro cameras*, *USB cable* / *WiFi (COHN)*; WiFi: see
[GoPro cameras over WiFi](#gopro-cameras-over-wifi-cohn) below). Everything else in this section holds for both. HERO9 Black and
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
  The GUI places the first frame more closely from the video's **timecode** and the measured camera clock (see
  [Video start from the camera timecode](#video-start-from-the-camera-timecode) below). For frame-accurate alignment tap one IMU sharply where the camera sees it, right after Start, and run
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
  it), `video/sync_tap.json` (`tools/gopro_sync.py`), the camera timecode (`video.json` `timecode`, when its
  check passed), else the middle of the timestamp window. The card names the source used. A HERO12 / HERO13
  records HEVC (H.265) only. The player never gives the browser a HEVC file (a browser plays it only through a
  hardware decoder in its graphics process, the part that fails first); it plays an **H.264 copy**
  (`host/video_h264.py`): `video/h264/<same name>.mp4`, picture only, the same frames and frame times as the camera's
  file (at most 1080 lines, a key frame every 0.5 s), made by ffmpeg at low priority right after every download
  (`settings.json` `"video_h264": false`: only when the trial is opened). A trial without a copy gets one when it is
  opened; the tile shows the progress. The camera's file stays untouched (use it for analysis and
  `tools/gopro_sync.py`). ffmpeg: `IMU_FFMPEG`, an `ffmpeg` on the PATH, or the Python package `imageio-ffmpeg` (in `environment.yml` /
  `requirements.txt`, installed by `setup.bat`). Since 2026-12-12 the GUI no longer pip-installs it when it is
  missing: the copy then fails with a message that says to run `setup.bat`.
- **Aligned videos** (Review, *Save aligned videos*; `host/video_aligned.py`, added 2026-12-11): the cameras start
  and stop at different moments, so their files differ in length and frame N is a different moment in each. The
  button writes `video/aligned/<trial>_<cam>_aligned.mp4`: every camera cut to the span covered by the IMU recording
  and by all cameras, the same number of frames in every file, frame k at IMU time `t0_imu_s + k / fps` (Review's
  time axis). Each camera's first frame is the one nearest that grid (within half a frame, 4.2 ms at 119.88 fps), on
  top of the uncertainty of the offset used (its source is written per camera). `video/aligned/aligned.json` gives
  `t0_imu_s`, `fps`, `frames` and per camera `first_frame` (index in the camera's own file), `offset_s`,
  `offset_src`, `residual_ms`. Made with the offsets current when the button is pressed: press it again after
  changing an offset. Re-encoded (libx264, CRF 18, audio kept as AAC), so it is for viewing and frame counting; for
  pixel analysis use the camera's file from `first_frame` on. The camera's files are not changed.
  When an aligned file is open elsewhere (a video player, Video pose reading it), Windows does not let the new copy
  replace it; the save waits up to 30 s for it to be closed, then says which file is held and keeps the old one
  (seen 2026-12-12 as "[WinError 5] Access denied").
  `tests/test_video_aligned.py` checks the frame-for-frame match on synthetic videos. Not yet run on a real trial.
- **Video pose** (Review, *Video pose*; `host/video_pose.py`, `host/pose_worker.py`, added 2026-12-11; phase 1 of
  markerless pose, the plan with its sources is the project document "Markerless pose estimation from the GoPro
  videos: plan"): finds the participant's 2D body keypoints in every aligned video (made first when the trial has
  none) with RTMPose-m and the YOLOX-m person detector, Halpe26 keypoints (shoulders, hips, neck, knees, feet; no
  spinal points), through rtmlib 0.0.16 (Apache-2.0) and OpenVINO. Writes `video/pose/<trial>_<cam>_keypoints.csv`
  (row k = IMU time `t0_imu_s + k / fps`, as the aligned videos; `<kp>_x`, `<kp>_y` in pixels of the video, origin top
  left, y down; `<kp>_s` = the model's confidence 0 to 1; empty when nobody was found; of several people one is
  followed through the video (2026-12-12; until then the one with the highest mean confidence, which switched person in
  up to 23 of 300 frames on a trial with 3 to 4 people in view): the person nearest to where the followed one was,
  within half its height; nobody there, the row stays empty for up to 60 frames (0.5 s), then the largest person
  is taken again; at the start the largest person; lab choices, `pose_worker.Picker`) and `video/pose/pose.json` (model, device, speed, the aligned time base and offsets
  used, and per camera how many rows hold a person (`frames_written`), how often the followed person was lost and
  the largest taken again (`person_reacquired`), how many frames have both shoulders and both hips at confidence 0.5 or more, a lab threshold).
  Review draws the keypoints over the videos at the cursor (*Skeleton*; points below confidence 0.3 are not drawn).
  The model runs in its own Python environment, looked up in this order (2026-12-12): `IMU_POSE_PYTHON` if set, the
  conda env `imu_pose` (from `environment-pose.yml`; the user-folder miniconda3 / anaconda3, then `conda run`), then
  `.pose_env` in the top folder. On the first press without a working one, conda makes `imu_pose` from
  `environment-pose.yml`; without conda, `.pose_env` is made with venv and pip from the same file's pip pins
  (about 300 MB, needs internet once; the weights, about 100 MB, go to `~/.cache/rtmlib`). A `.pose_env` that already
  works is kept.
  It uses the Intel Arc GPU in float32 when OpenVINO finds it, else the CPU. Measured on juno (2026-12-11): 29.8
  frames/s on the Arc GPU against 5.7 frames/s with ONNX Runtime on the CPU (300 frames), and a whole trial of
  3 × 1,898 frames in 131 s (about 46 frames/s per camera); the GPU's default float16 moved the keypoints by tens
  of pixels in that test, float32 gave the CPU's coordinates to 0.1 px. Recorded files are only read: the SHA-256 of
  all 24 files of S999_lifting_trial01 was unchanged after a run. `tests/test_video_pose.py` checks the time base,
  the person choice and the files without the model. **Not verified yet:** detection on a participant (the
  recordings on juno so far show the cameras' desk, not a person; validation V3 needs a trial with a person in view
  of all cameras) and the NVIDIA GPU (not used: OpenVINO runs on the Intel GPU).
- **Progress bars** (added 2026-12-12 at the user's request): *Save aligned videos*, *Video pose*, *Camera
  calibration*, *3D angles*, the H.264 copies in the video tiles and *Sync session* show a bar with the job's
  percentage while they run (frames read by the pose model over the frames of all cameras, frames encoded, bytes
  copied); a moving bar without a number while no percentage is known yet (installing the pose packages or ffmpeg).
  It is the job's own count, not a time estimate. Checked in a browser against the simulator with the job states
  replayed; the H.264 tile bar was not shown in that check (the test trial already had its copies).
- **Camera calibration** (step 3 *Calibration*, subtab *Camera*; also *Camera calibration* in Review to redo it
  on a recording; `host/camcal_worker.py`, added 2026-12-12; phase 2). Needed once for each camera placement, not
  per participant (user, 2026-12-12; the user chose a printed board the same day). Board: project file
  `charuco_7x5_115mm_A1.pdf` (7 × 5 squares of 115 mm, markers 86 mm, OpenCV `DICT_5X5_100`), printed at 100 % on
  A1 and mounted flat on a rigid backing; measure one square on the print, and if it is not 115.0 mm change
  `BOARD` in `host/video_pose.py`. **Two steps since 2026-12-13** (user: "divide each camera board recording and all
  camera board recording step", with an image of each camera to know which camera is which). **A · Lens, each
  camera:** *Record lens* on one camera's tile records that camera alone (`gopro.start_all(only=...)`); hold the board 1
  to 2 m in front of it and move and tilt it into the corners of the picture for about 20 s, *Stop*. Once the video is
  on the PC the lens is computed from the camera's own file (`camcal_worker.py --lens-only`) and saved in
  `video/camcal/lens_calibration.json` (camera, serial, recording time, check lens error ≤ 1 px). A lens is used for a
  camera (by serial, by name without one) from its last passing lens recording made before the placement, at the same
  image size; it stays valid when the camera is moved. The tile's image is the camera's own still of its newest video
  on the SD card (`GET /gopro/media/screennail?path=`, Open GoPro HTTP API as in GoPro's SDK
  `open_gopro/api/http_commands.py`); over WiFi the cameras give no live preview (Open GoPro FAQ: preview stream over
  the camera's own WiFi or USB only), so *Take view image* records a 1.5 s clip on that camera first (the clip stays
  on its card). **B · Placement, all cameras:** *Record placement*, board flat on the floor where every camera sees
  it, everything still for at least 2 s, *Stop*. Once every camera's video is on the PC the server aligns the videos
  and computes the placement with each camera's lens from A (`--intrinsics`); a camera without one gets its lens from
  this recording as before (the card warns, and the result names the source of each camera's lens). Lens views count
  only when the board moved at least 20 px (mean over its corners, lab threshold) from every view already taken: on
  synthetic video, 15 copies of one still view gave a lens with 0.11 px error but a meaningless focal length, so a
  board that never moved now gives no lens. It finds each camera's lens (`cv2.calibrateCamera`, at most 60
  spread views with 8 or more corners) and placement (`cv2.solvePnP` on the still stretch, median over it), with the
  world on the board: origin at its first inner corner, Z up, metres. Checks (plan validation, lab thresholds): lens
  reprojection error ≤ 1 px per camera (V6), board squares triangulated from the cameras within 1 % of the printed
  size (V7), every camera placed. Saved in `video/camcal/camera_calibration.json` of that recording (with the
  cameras' serials and the recording's start time); a calibration of the same recording that is replaced is kept,
  renamed with its creation time. **Which calibration a recording uses:** the last one that passed its checks and was
  recorded before it (start time from `events.csv`), searched over every date and participant; a failed one is never
  used. So after a camera moved, record a new placement: earlier recordings keep the old one, later ones take the new
  one. **Choosing it per recording** (user, 2026-12-13): step 7 *3D markerless* shows in each trial's *Camera
  calibration* column the calibration it uses, with a picker: *Auto* (the rule above; the session's self-calibration
  when switched on) or one of the passing calibrations recorded in the same date / participant folder (board
  placements and the session's self-calibration). The choice is saved in `<trial>/video/calibration_choice.json`
  (the recording's files are not changed); a choice that no longer passes falls back to Auto and is flagged. The
  3D is not redone by itself: the row says "3D made with another calibration" until *3D again* is pressed, and the
  3D view draws the cameras of the calibration the 3D was made with. Data review's video card names the calibration
  and whether it was chosen. Checked by test P10 in `tests/test_video_pose.py` and on the simulator in a browser
  (pick, 3D again with the chosen placement, note cleared). On synthetic rendered board videos (`tests/test_camcal.py` and an end-to-end run through the GUI code):
  focal length and centre within 1 %, scale error 0.95 %, camera positions within 1 % of their distance. The tab was
  run on the simulator (record, stop, copy, align, calibrate, result shown; the simulated cameras all send the same
  video, so that calibration correctly failed the scale check). Two-step version (2026-12-13): synthetic test C5 in
  `tests/test_camcal.py` (lens of each camera from its own video within 1 %, placement from a still-only recording
  with those lenses within 1 % of the distance, scale 0.99 %); on the simulator in a browser: tiles with each camera's
  image, *Take view image*, *Record lens* on cam1 and cam2 (each recording held only that camera; focal 1100 px = the
  rendered camera), then *Record placement* used the lenses of A for cam1 and cam2 and this recording for cam3.
  **Not verified yet:** a real board recording; the screennail and the 1.5 s clip on the real HERO13 cameras over
  WiFi.
- **Pose overlay videos** (added 2026-12-12 at the user's request): *Video pose* also saves, for each camera, `video/pose/<trial>_<cam>_pose.mp4`: the aligned video with the keypoints and skeleton drawn on it (points with confidence ≥ 0.3, trunk lines in orange, the rest white) and a label with the frame number and IMU time. H.264 (libx264 veryfast, CRF 23, lab choice), same frame count and rate as the aligned video, no audio. The keypoint CSV stays the data; the overlay is for looking. Checked in `tests/test_video_pose.py` (P7: drawn pixels, frame count, codec); **not yet run on a real trial**, and its encoding time on juno is not measured.
- **Pose all** (button in the session head of Data review, next to *Sync session*; `host/pose_batch.py`, added
  2026-12-12 at the user's request for processing many trials after the experiment). Runs *Video pose* for every
  recording of the session that needs it, one after the other, exactly as the trial's own button: 2D keypoints and
  overlay videos where there is no `pose.json` yet or it is older than the aligned videos, and only the 3D step where
  the 2D keypoints are there but a camera calibration that applies was not used yet (for example a calibration
  recorded later). Recordings already done are skipped, so it can be pressed again; the button shows how many need
  it. Not run, with the reason: videos not all on the PC or aligned videos out of date (*Sync session* first), and
  camera calibration recordings. One bar shows the running recording's percentage and its position; *Cancel* stops
  the running recording's model (that recording stays as it was) and starts no other. A recording that fails is
  noted and the next one runs. Nothing can be recorded, no MVC trial and no sync started while it runs. Report:
  `data/<date>/<subject>/pose_report.json`. One recording at a time because the model already uses the whole GPU,
  and one backend for all (see the NVIDIA comparison). Checked with `tests/test_pose_batch.py` (B1 to B5, stand-in
  workers) and in a browser on the simulator (3 recordings run through, recording start and sync refused while it
  ran, Cancel left no file); **not yet run on real trials**.
- **3D trunk angles** (part of *Video pose* when a calibration applies, or *3D angles* to add them to a trial whose
  2D keypoints exist; `host/pose3d_worker.py`, added 2026-12-12). Every keypoint seen with confidence ≥ 0.3 by at
  least 2 cameras is triangulated (lens distortion removed, confidence-weighted linear DLT); gaps up to 10 frames are
  filled linearly and the coordinates low-pass filtered (Butterworth order 4, 6 Hz, zero lag); these three numbers
  are lab choices without a source. The calibration is the last passing one recorded before the recording (see
  *Camera calibration*). Cameras whose video start is known only from the timestamp window are left out
  (plan V8), and so is a camera whose serial differs from the one calibrated under its name. Thorax = shoulder line
  and the line from the hip midpoint to the shoulder midpoint; pelvis = hip line with the vertical; pelvic tilt
  cannot be seen from the hip keypoints and is not given. Angles are rotations since the first 0.5 s of the trial,
  in body axes (X left from the hips, Z up), intrinsic X-Y-Z as the IMU angles: flexion + forward, lateral bend
  + left, axial rotation + left. Writes `video/pose/<trial>_pose3d.csv` (X, Y, Z in m, cameras used, reprojection
  error in px per keypoint) and `video/pose/<trial>_trunk_angles.csv` (`thorax_*`, `pelvis_lat/axial`,
  `thorax_pelvis_*`, degrees); `pose.json` `pose3d` names the cameras used and left out and the calibration. Review
  shows the card *Video trunk angles vs IMU*: the video angles dashed over the IMU angles of the brace's top sensor
  (thorax) and bottom sensor (pelvis), both re-referenced to the first 0.5 s, with the RMSD per angle; above 11° it is
  marked (plan V9, a lab threshold). Synthetic checks (`tests/test_pose3d.py`): exact projections give the points to
  1e-6 m and the angles to 1°, 2 px keypoint noise gives 0.23° RMS error in flexion. **Not verified yet:** any real
  trial; accuracy against the IMU on participants.
- **Camera self-calibration, no board** (step 7 *3D markerless*, see below; `host/mvgeom.py`,
  `host/selfcal_worker.py`, added 2026-12-12 at the user's request for calibration-free 3D markerless capture). The
  participant is the calibration target (method of Lee et al. 2022, IEEE RA-L, doi 10.1109/LRA.2022.3192629; time
  offsets as Takahashi et al. 2018, CVPR Workshops). Needs *Video pose* on at least one trial of the session in
  which the participant walks through the capture area and is seen by two or more cameras (trials whose trunk is seen
  in fewer than 20 % of the frames by two cameras are left out, with the reason shown). Steps: detector jumps out
  (a 2D keypoint more than 25 px from its 7-frame running median), up to 400 frames with movement, start from the
  essential matrix of the best camera pair and PnP for the others, sparse bundle adjustment (SciPy, soft-L1 loss,
  confidence-weighted, one free length per bone with a 3 % prior and a 5 % left/right symmetry prior; the reference
  camera and the distance of the start pair fix the gauge), then the time offset of every camera from the epipolar
  error of all camera pairs (solved jointly, sub-frame), repeated up to 5 rounds. Lens: the board lens values when a
  board calibration of the same cameras (same serials) exists (*Lens: board lens values when they exist*), else the
  focal length is estimated (range search 500 to 3000 px, then refined with its standard error); k1 only when ticked.
  **Scale:** without a measured length positions are in arbitrary units (angles are unaffected) and no OpenSim file
  is written; *camera distance* (a measured camera-to-camera distance, measured scale) or *participant height*
  (approximate: the heel-to-head keypoint height is ASSUMED equal to stature, no source). **World:** floor from the
  foot keypoints in stance (one height per keypoint type), Z up, origin between the heels in the quietest upright
  0.5 s, X from the right hip to the left hip; standing only gives an ASSUMED floor. Checks (lab thresholds, no
  source): median reprojection ≤ 5 px per camera, ≥ 100 frames, widest camera-pair angle ≥ 5°, segment-length
  variability ≤ 5 %, focal standard error ≤ 3 %. Saved in `data/<date>/<subject>/selfcal/camera_calibration.json`
  (a replaced one is kept, renamed with its time); then the 3D of every trial of the session is made again with it.
  A passing self-calibration is used for its own session's trials while *Use for the 3D of this session's trials* is
  ticked; otherwise the board calibration rule above applies. The 3D step now drops detector jumps, rejects a camera
  whose reprojection error is above 15 px when others agree, applies the stored time offsets (self-calibration) or
  reports estimated ones (board), and writes `<trial>_pose3d.json` (units, metric or not, offsets, reprojection per
  camera, segment-length variability, share of frames in 3D per keypoint) and, only with a metric scale,
  `<trial>_pose3d.trc` (OpenSim, mm, X forward, Y up, Z right). Step 7 *3D markerless* shows the 3D skeleton with
  the cameras next to the video, with the export links.
  Synthetic checks (`tests/test_selfcal.py`, S1 to S10, criteria set before the code; 3 cameras, 2 px noise):
  camera rotation ≤ 0.03°, position ≤ 0.1 % of the camera distance, MPJPE 9 to 12 mm; focal length unknown: within
  0.1 % (SE 1.3 to 2.1 px); time offsets of 14.2 and -29.1 ms found within 0.3 ms; trunk angle RMSE ≤ 1.04°; with 20 %
  keypoints missing and 5 % jumps of 50 to 200 px: all jumps caught, trunk in 3D in 100 % of the frames after gap
  filling; 2 cameras only: MPJPE 9.9 mm; standing still refused; cameras on one line fail the checks; segment lengths
  within 0.4 % with either scale; vertical within 0.2°. The synthetic cameras stand at different heights, which makes
  the focal length identifiable; cameras at one height with level optical axes are a known weak case. Run on the
  simulator through the Review page. **Real recordings (2026-12-12, run in the cloud container on keypoints made on
  juno): both FAILED the checks.** S999_lifting_trial05 (3 HERO13, 7.4 s, lifting in place, no walk): focal range
  search flat (3.4 to 4.6 px over 500 to 3000 px), estimate 2500 to 2940 px, shoulder-width variability 26 %; with
  the focal fixed at 967 px (GoPro HERO13 manual p. 119: Linear = 19 mm equivalent, converted on the image
  diagonal, an assumption) still 5.3 px median reprojection and 25 % shoulder-width variability. A two-camera clip
  (1280 × 720, 30 fps, 33 s, unknown cameras): 0.94 px median reprojection, focal 577 ± 16 px, but shoulder-width
  variability 11 % (limit 5 %). Left/right keypoint swaps were tested as a cause and ruled out for the S999 trial.
  A four-camera treadmill clip (portrait, 60 fps, 100 frames, unknown cameras): 5.1 to 6.2 px median reprojection
  (limit 5 px, failed), segment-length variability 4.9 %, focal standard error 1.8 %, shoulder-width variability
  1.5 %; floor ASSUMED (standing only in the frames used). The user accepted this result and asked for the merge
  (2026-12-12). **Not verified yet:** a recording with the participant walking through the capture area, accuracy
  against a board calibration or OptiTrack, run time on juno (cloud CPU: 4 to 12 min per run).
- **Step 7 · 3D markerless** (`/markerless`: `static/markerless.html`, `markerless.js`, `markerless.css`; user,
  2026-12-12: "make another tab for this separately after data review"). Left: the sessions (date · participant)
  with camera video. For the open session: the camera self-calibration (options, *Self-calibrate*, checks against
  their limits, per camera reprojection, focal length and position, scale, floor, time offsets, *Use for the 3D of
  this session's trials*); the trials with their 2D keypoint and 3D state and *Video pose* / *3D again* / *Open*, and
  *Pose all*. *Open* shows the 3D skeleton with the cameras (drag to turn, wheel to zoom, double-click to reset; the
  chosen camera in the accent colour) next to that camera's aligned video
  (`video/aligned/<trial>_<cam>_aligned.mp4`) with the 2D keypoints in green and the 3D keypoints drawn back onto
  the image through the camera's calibration (OpenCV model, as `mvgeom.project`) in red dashes; play / pause (space),
  frame steps (← →), 0.25× to 1×. When the 3D was made with time offsets, camera c is shown at the 3D time minus its
  offset (the frame the 3D used). A line under the video gives the median 2D-to-3D distance in pixels for the frame
  shown; it uses the filtered 3D of `pose3d.csv` against the nearest video frame, so it is larger than the trial's
  reprojection figure (unfiltered triangulation at the shifted camera time): synthetic trial on the simulator,
  2026-12-12: 2.2 to 4.3 px per frame against 1.3 px reported, and the page's projection agreed with Python's
  `mvgeom.project` to 0.06 px. Display only, nothing is written. Checked in a browser (Playwright) on the simulator
  with a synthetic trial and aligned test videos made for the check; **not checked on juno or with a real trial.**
- **Without a camera:** `start.bat --sim --sim-gopro 2` adds two simulated cameras (`host/sim_gopro.py`);
  `--sim-gopro-mp4 FILE` makes them record a real MP4 (to try the player); `--sim-gopro-wifi` makes them WiFi cameras
  that are not set up yet (any network name, password `simwifi`) with a simulated hotspot `SIM-HOTSPOT` (off at
  start, key `simwifi`), so the automatic connect runs by itself.

#### GoPro cameras over WiFi (COHN)

Added 2026-12-11 because the cameras kept dropping off the USB dock. Open GoPro *Camera on the Home Network* (COHN):
the cameras join one WiFi network (a router) as stations and the GUI sends them the same HTTP commands as over USB,
through the router, over HTTPS. COHN is offered for HERO12 Black and HERO13 Black (Open GoPro HTTP specification,
`x-supported-cameras` of the COHN operations; GoPro's documentation read 2026-12-11, repository gopro/OpenGoPro).
First run on the real cameras 2026-12-11 (lab PC, three HERO13 Black, firmware H24.01.02.10.00, router on WPA2-Personal
with one name on 2.4 and 5 GHz): all three set up over Bluetooth in 15 to 17 s each (one camera already on the
network: 3 s), each joined at 5745 MHz (the only frequency it saw under that name; setting 178 Wireless Band read 1
= 5 GHz), and a 3 s test recording with download worked. Measured then: one request over HTTPS 140 to 210 ms
(keep-alive, 10 tries), start answered 483 to 495 ms, encoding seen 711 to 1194 ms (one trial, three cameras).
Over USB the same cameras gave, over 46 earlier trials (`tools/gopro_sync.py --summary`), start answered median
430 ms and encoding seen median 609 to 719 ms. Not yet measured: long recordings, download speed of large files,
range, a router restart.

- **Setup, once per camera and network**, in *Settings → GoPro cameras → WiFi (COHN)*: network name and password,
  *Set up cameras*. The GUI finds every switched-on camera over Bluetooth (`host/gopro_cohn.py`, needs the Python
  package `bleak`, in `environment.yml` / `requirements.txt`), sets its clock, joins it to the network, has it make its certificate and
  reads the certificate, the user name / password and the camera's address. A camera that was never connected to
  this PC must be in pairing mode first (*Connections → Connect Device → Quik App*). Bluetooth is needed because
  joining a network exists only as a Bluetooth operation in Open GoPro (BLE specification, *Access Points*); the
  certificate steps would also work over USB. The WiFi key is saved in `host/settings.json` (`gopro.cohn.password`,
  since 2026-12-11 at the user's request; never shown on the page, the key field then reads *saved* and may be left
  empty) once a camera joined with it; `host/settings.json` also keeps, per camera, its address, certificate and credentials (`gopro.cohn.cams`; never shown on
  the page). *Forget* removes a camera's entry on this PC. *New certificates* makes the cameras replace theirs.
- **After the setup:** the camera keeps the setup over restarts ("the camera will remember and apply the COHN
  configuration on future boots", HTTP specification, *COHN*); press *Connect* as with USB. Each request goes to
  `https://<address>/...` with HTTP Basic credentials; the connection is accepted only with that camera's own root
  certificate (the camera is its own certificate authority, BLE specification *COHN*). The host name is not
  compared, because the certificate holds the address the camera had when it was made.
- **The address can change:** the router (or the hotspot) assigns it. With *Connect automatically* the GUI reads it
  again over Bluetooth by itself (next point); otherwise run *Set up cameras* again (a camera already on the network
  keeps its certificate; only the address is read again), or give the cameras fixed addresses in the router.
- **This PC's mobile hotspot** (added 2026-12-11; the lab laptop's Windows *Mobile hotspot* instead of a router):
  `host/hotspot.py` / `hotspot.ps1` read the hotspot through the Windows API (WinRT
  `NetworkOperatorTetheringManager`, Microsoft Learn) with Windows PowerShell, no extra Python package. At the GUI's
  start, when no network was typed by hand, the hotspot's name and key become the cameras' network and are saved
  (key `00000000`, the lab key, when Windows does not give it). While *Record video* and WiFi are on, the GUI checks
  the hotspot every 30 s (lab choice), turns it on when it is off and switches off its *Power saving*, because
  Windows otherwise turns the hotspot off 5 min after the last device leaves (Microsoft Learn,
  `EnableNoConnectionsTimeout`; seen 2026-12-11: a camera's network scan no longer listed the hotspot). That
  Windows setting stays off after the GUI closes (*Settings → Network & internet → Mobile hotspot → Power saving*
  turns it back on). The row *Hotspot* in the WiFi setup shows name, state and devices. A network typed by hand
  (*Set up cameras* with another name) is kept and the hotspot is then left alone; *Use hotspot* goes back.
- **Connect automatically** (on by default): with WiFi and *Record video* on, the GUI connects the cameras when it
  starts, and every minute (lab choice) while a set-up camera does not answer, and every 10 min otherwise, looks for
  cameras over Bluetooth and joins each one it cannot reach over WiFi (new address, never set up, or not on the
  network) to the saved network with the saved key, as *Set up cameras* does. Cameras that answer over WiFi get no
  Bluetooth call; nothing runs during a recording, after *Disconnect*, or without a saved key. A failure is logged
  once per new reason; a camera that "does not see the network" is tried again after 5 min (lab choice), not every
  minute. A camera that does not answer at its saved address is first looked up by its MAC in this PC's neighbour
  table (`arp -a`; on the Windows hotspot every client is listed), so a new address from the hotspot is found
  without Bluetooth (seen 2026-12-11: two cameras rejoined JUNO31 at new addresses while Bluetooth to them failed).
  A camera that already knows the network is first asked to join with its own saved entry; when that ends in "could
  not associate with the access point" or "wrong WiFi password", the GUI asks once more with the saved key, which
  replaces the camera's entry (seen 2026-12-14 on the lab laptop: all three cameras failed with their saved entry for
  JUNO31 for 15 min, each associating for about 1 s, and one joined at once when given the key again). Tested on the simulator (`tests/test_gopro_hotspot.py`); not yet on the real cameras and
  the lab laptop's hotspot.
- **5 GHz:** the IMU link (ESP32 WiFi / ESP-NOW) uses 2.4 GHz, so use a network on 5 GHz for the cameras where
  possible (a hotspot set to 2.4 GHz so the bridge can join it puts both on one band; not measured). The
  HERO13 Black has a *Wireless Band* setting (id 178, 2.4 / 5 GHz; HTTP specification); whether it governs station
  mode is not stated by GoPro, so the setup shows the frequency of the network the camera joined (from its scan,
  `signal_frequency_mhz`). Check it reads about 5,000 to 5,900 MHz. Not verified on a camera.
- **What differs from USB:** the cameras run on their batteries (no USB power); a refused start (HTTP 500) is not
  retried with the wired-USB reset; `video.json` start rows carry `"link": "WiFi"`. Downloads go through the router
  and are slower than USB (not measured); *Download after stop* off and *Fetch video* later is the safer choice for
  long trials. Start-time spread between cameras: GoPro's FAQ gives "20 - 500 ms" best case for several cameras on a
  network; the `gopro_start_*` rows in `events.csv` and the sync tap stay the way to align the video.
- **Still to check on the real cameras:** start latency over many trials (`tools/gopro_sync.py --summary`), download
  speed of full-length videos, range, behaviour after a router restart (address change).
- **Bluetooth scan:** without a service filter. On the lab PC a scan filtered for the GoPro service found no camera
  while an unfiltered scan of the same length found it (2026-12-11), and a camera advertises only now and then when
  it is idle: if the setup finds fewer cameras than are on, press it again.

#### Video start from the camera timecode

Added 2026-12-11 (asked for as "GoPro timecode sync"). What GoPro offers: the Quik app's timecode sync and the GoPro
Labs *precise time* QR code set the camera clock from a code the camera reads through its lens; the millisecond QR
code is a GoPro Labs firmware feature (GoPro Labs documentation, gopro.github.io/labs), and the stock firmware's
`set_date_time` (Open GoPro HTTP specification) takes whole seconds. The lab cameras run stock firmware, so the GUI
does not set the clock more finely; it **measures** it instead and uses the timecode track every HERO13 MP4 carries.

- **Camera clock:** `GET /gopro/camera/get_date_time` (whole seconds) read back to back on one kept-open
  connection for 6 s; each change of the camera's second narrows camera clock − PC clock
  (`gopro.clock_from_reads`). Measured after every connect, again every 5 min while idle (lab choice), and right
  after every stop (next to the download). Over WiFi on 2026-12-11: fastest read 45 to 55 ms, result ±26 to 41 ms in
  4 to 8 s. On 2026-12-11 the three clocks were 0.18 to 0.70 s behind the PC (whole seconds set at a random moment); that is what
  is measured, not corrected.
- **Timecode:** the HERO13 writes a timecode track (ffmpeg: `timecode : HH:MM:SS:FF`). Measured on the three lab
  cameras (2026-12-11, firmware H24.01.02.10.00, 119.88 fps): it is the camera clock's time of day at the first frame,
  counted at 120 frames per timecode second while the video runs at 119.88 fps, so seconds = frames / 119.88. The
  same rule is assumed for other frame rates (not measured).
- **Result:** `video.json` `timecode` per camera: the timecode, frame rate, first frame on the PC clock (`t0_unix`),
  how long after the start request (`after_send_ms`), the clock measurement used (before the start or after the stop,
  the tighter one; `bound_ms`) and, with both, how far the clock moved during the trial (`clock_change_ms`; more than the two bounds + 20 ms,
  lab threshold: not used). A first
  frame more than 0.1 s before the start request or 0.5 s after *encoding seen* is not used (lab thresholds). Review then puts the
  video at `t0_unix` − (PC time − IMU time of the fastest-arriving IMU frame).
- **Measured on the real cameras (2026-12-11, three HERO13 Black over WiFi, two trials, three PC beeps each, beep
  onsets found in each camera's audio):** "beep heard − beep sent" on the camera clock was constant per camera within
  about ±3 ms across beeps and trials, and the differences between cameras matched the measured clock offsets within
  about 6 ms. So **camera to camera** the timecode with the measured clock agrees within about 6 ms. **Camera to
  PC / IMU** it is as good as the clock measurement (±26 to 41 ms); the audio could not test that part, because the
  PC's sound output delay (about 290 ms in that test, the same on all cameras) is not known separately.
- **Test recordings in the GUI the same evening (three HERO13 on the lab PC's Windows mobile hotspot, clocks
  measured once afterwards, start beep 1320 Hz and stop beep 440 Hz found in each camera's audio):** in the trial
  recorded 2 min before the clock measurement the beep heard by the three cameras, placed by timecode + clock, agreed
  within 2.3 ms (start) and 2.7 ms (stop); in one 8 min earlier within 27 ms (start beep). In five trials 20 min
  earlier they were up to 0.66 s apart: the camera clocks had moved since (cause not found). That is why the GUI
  measures the clock before every start and after every stop instead of once per session, and writes
  `clock_change_ms`.
- **For a tighter tie to the IMU:** the sync tap (`tools/gopro_sync.py`) stays the reference. Not built yet: finding
  the GUI's start / stop beep in each camera's audio automatically, which would need the sound output delay of the
  PC measured once.
- Not verified: other frame rates and resolutions, chapters (only the first file's timecode is used), camera clock
  drift over long sessions (`clock_change_ms` will show it), the USB link (same requests, not run on a camera).

### EMG post-processing (Data review · EMG analysis)

Run by hand **after the experiment** (user, 2026-12-12), never during a session: *Process EMG* on the EMG analysis card of any
task trial of a participant processes every EMG trial of that participant (18.5-23.2 s for 27-31 trials per participant,
measured in a Linux VM on the lab PC, 2026-12-12) and is refused while a recording runs.
Participants without EMG are not analysed. The code and the source of every value are in `host/emg_process.py`; the plan with
the validation criteria is the Claude Doc "EMG post-processing pipeline plan (IMU Wireless)".

Chain, the same for the task trials and the MVC / RVC / rest reps:

1. **Marks** before any filter: a run with |x − median| ≥ 3 mV is left out from 20 ms before to 150 ms after (labelled
   *saturation* at ≥ 0.95 × the sensor's 11 mV input range, else *artefact*); a run of exact zeros of ≥ 100 ms (sensor not
   delivering) is left out. The 3 mV / 20 ms / 150 ms are lab values set from the recordings of 2026-12-07: every run above
   3 mV had the same shape (rise ≤ 6 ms, decay ≤ 104 ms), none was in an MVC rep, and the largest MVC peak was 2.44 mV.
   Marked samples are left out of every value (not interpolated).
2. Mean removed, **high-pass Butterworth 4th order 30 Hz, zero lag** (removes ECG and movement artefact; Drake & Callaghan
   2006, chosen by the user on 2026-12-11). No notch filter (no 60 Hz peak in the recordings).
3. **Envelope** = 100 ms centred RMS of the unmarked samples.
4. **References** recomputed with this chain → `mvc_rvc/normalization_processed.json` (the step 5 `normalization.json`, raw
   signal, stays as it is). Each sensor only from its own target tests (user, 2026-12-12): LES and MF from the erector spinae +
   multifidus tests, OB from the oblique tests. MVC = largest 0.5 s RMS in the hold of any rep (Vera-Garcia et al. 2010); RVC =
   mean of the reps' RMS without the first and last 0.5 s; rest = the EMG offset rep.
5. **Phases** (Upper Body Flexion only for now): from the trunk inclination of the first IMU of T7, T12, T1, L3 that ran in
   ≥ 80 % of the frames (angle between the gravity direction in the sensor frame and that of the first second). A repetition =
   inclination above 50 % of the trial's range; flexion from 10 % to 90 % of the repetition's range, full flexion ≥ 90 %,
   extension back to 10 % (lab values; to be checked against the video). The joint angles of `spine_kinematics.csv` are not
   used for this: on 2026-12-12 their lumbar flexion was not plausible in S015 / S016.
6. **Outcomes** per channel and phase (whole trial; flexion, full flexion and extension of each repetition): mean and 95th
   percentile of the envelope in % MVC, mean in % RVC, left-out share; **FRR** = largest 1 s mean in flexion ÷ mean in full
   flexion and **ERR** likewise for extension (Watson et al. 1997; Gouteron et al. 2022).

Files: `emg_processed.json` in each trial, `mvc_rvc/normalization_processed.json`, and `<subject>_emg_outcomes.csv` in the
participant folder (one row per trial × channel × phase: `date, subject, trial, task, channel, phase, rep, t_start_s, t_end_s,
mean_mV, mean_pct_mvc, p95_pct_mvc, mean_pct_rvc, masked_pct, frr, err, flags`; FRR / ERR on the full-flexion rows, flags on
the whole-trial row). The EMG card's *Processed* view draws the envelope in % MVC with the left-out spans (red) and the flexion
phases (yellow flexion, orange full flexion, green extension). Running it again overwrites these three files.

Not verified: the constant Trigno delay between the EMG and the IMU time axis (sample 0 is placed at the end of its PC-clock
window; the FRR of S018's erector spinae / multifidus changed by 9-42 % for a ±100 ms shift, that of S015-S017 by at most 7.6 %); the phase thresholds against the video; tasks other than flexion have only the whole-trial row; residual ECG after
the 30 Hz high-pass in some rest channels.

### Delsys EMG (Trigno SDK)

`host/delsys.py` records Delsys Trigno EMG itself through the **Trigno SDK**: the Trigno Control Utility's TCP server
(Delsys: "a license-free server which delivers digital samples over a TCP/IP connection",
[delsys.com/support/trigno-sdk](https://delsys.com/support/trigno-sdk/); protocol from the *Trigno SDK User's Guide*
MAN-025-3-5). EMGworks is not used and cannot be started from here: Delsys documents no remote control for it (its only
external start / stop is the hardware Trigger Module). Used with the lab's Trigno Control Utility 3.5.9 (rates and command timing below were measured on the lab PC, 2026-12-04) and tested against the simulator `host/sim_delsys.py`.

- **Setup:** close EMGworks (the guide does not say whether both can use the base at once), start the Trigno Control
  Utility (installed with EMGworks, or standalone from the SDK page), pair the sensors there, then Settings → Delsys EMG
  → *Record EMG* and *Connect*. The SDK host is `127.0.0.1` when the base is on this PC. The field takes an IP
  address or a computer name and refuses anything else with a message (a slip like `127.0.0.1s` was saved once and
  made Connect fail with "getaddrinfo failed").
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
  TCU 3.5.9 reply framing and START / STOP delays; four sensors are paired, `--sim-emg-sensors 6` pairs six). **With one, but no IMU board:** `python tools/emg_hwcheck.py`
  records a few trials and checks them (whole samples, rates, file rows, sync window, per-sensor levels).

### After the experiment: Sync session

In *Data review* each session (date · participant) in the recordings list has one button, **Sync session · n**
(`host/session_sync.py`, added 2026-12-11; n = recordings of the session that are not complete on the PC). It runs
three steps, one after the other:

1. **SD copies:** the Teensy's SD file of every board recording that has no copy in its folder yet, checked and used
   to fill the gaps (the whole-session SD fetch, see *When the WiFi drops*).
2. **Camera videos:** every GoPro video of the session that is still only on a camera's card (Download after stop
   off, a download that failed, a camera that was out of reach after Stop). Trials one after the other, the cameras
   of a trial at the same time. A download that fails is tried once more.
3. **Aligned videos:** the aligned copies of every trial whose videos are all on the PC (*Save aligned videos*, see
   *GoPro cameras*); made again when an offset was changed in Review or a video was copied after the last alignment.

What is already on the PC is skipped, so the button can be pressed again at any time, for example after a camera
was out of reach: a second run on a complete session downloads and encodes nothing and ends within seconds. A step
that cannot run (no board connected, a camera not connected) is reported and the next step still runs. While it
runs the button shows the step and becomes *Cancel*; the box under the session head shows what is being copied or
encoded, with a progress bar of that file (its percentage of bytes copied or frames encoded; the tooltip names the
step and the recording, "recording 3 of 8"; there is no percentage over the whole sync, because the steps take very
different times). At the end the box keeps its two lines when everything is complete, and adds a line for every recording
that is not, with the reason (SD copy missing, a camera's video missing, not aligned). The button turns into
**Synced · n** when every recording is complete. The same result is saved as `data/<date>/<subject>/sync_report.json`.
Nothing can be recorded while a sync runs (its downloads and the video encoder would take WiFi and CPU from the
recording), and a sync does not start while recording. EMG needs no sync: it is saved on the PC during the recording.

Download speed measured on the lab PC on 2026-12-11 (three HERO13 on the laptop's Windows mobile hotspot, 5 GHz,
WiFi / COHN, files of 173 to 293 MB): one camera alone 8.7 to 9.0 MB/s, three at once 6.5 to 7.6 MB/s each, 15.5 MB/s
together. One of seven large downloads broke off half way (153 of 293 MB), which is why a failed download is tried
again. The aligned copies are encoded on the PC (x264, CRF 18); that time was not measured on the lab PC yet.
`tests/test_session_sync.py` (S1 to S8: all steps, a second run does nothing, no board, one camera missing,
recording guard, cancel and resume, broken download retried, stale aligned copies) runs on the simulators.
**Not yet run with the real board and cameras.**

### When the WiFi drops

- **The SD card always has every frame.** When frames go missing on the link, the GUI fetches the SD file after
  *Stop* and fills the gaps (option in ⚙ Settings → IMU recording, on by default; or *Fetch SD* per recording).
- **All SD copies of a session at once.** In *Data review*, the button **Fetch all SD · n** in the session head
  (n = board recordings of that session without an SD copy on the PC; back as its own button since 2026-12-14, before
  that only inside *Sync session*), and the first step of **Sync session · n** (see *After the experiment*), download
  the SD file of every board recording of that session that has no copy in its folder yet (task trials, calibration holds, jig recordings), oldest first, one after
  the other, and skips the ones already there. A recording cannot start while it runs. Each copy is
  checked against the frames that arrived over the link (`summary.json` → `sd_check`: common frames, time stamp and
  quaternion mismatches, frames missing in the SD file itself) before the gaps are filled. A file that holds another
  recording under the same number (card cleared or swapped since) is not used: it is kept as `wrong_sd_TRIALnnn.CSV`
  and reported. While *Fetch all SD* runs it becomes *Cancel · k / n* (the copies already fetched stay; pressing it
  again later fetches the rest), the box under the session head shows the file being copied with a progress bar of its
  bytes, and *Sync session* waits; at the end the button reads **SD n / n** when every copy is on the PC. Use it when
  only the IMU data is wanted or the cameras are not connected. The result under the session head lists every
  recording whose SD copy is still missing, with the reason. No firmware change (uses `#Fnnn`, firmware 2.3 or newer).
  `tests/test_sd_fetch_all.py`.
  *Fetch SD* works for any recording whose file is still on the card, not only the newest: the PC asks for the file
  by its number (`#F007` → `TRIAL007.CSV`, the name in `summary.json`). This needs firmware 2.3 (`@info … fetch=1`).
  With older firmware the PC falls back to `D`, which sends only the last closed file. Every board recording makes
  a new file (each task trial, each calibration hold, each jig recording), so there only the most recent one can be
  fetched; the GUI then says to flash 2.3 or to copy the file from the card.
  In the *Data review* list, *Fetch SD copy* stands under every recording that has missing frames and no SD copy yet.
  A recording without missing frames shows it only after its card was clicked (the button then stays for that card
  until the page is reloaded); *Sync session* still includes it.
- **A recording keeps going if the link is lost.** The GUI reconnects by itself. If *Stop* is pressed while the
  link is down, the PC files are closed and the board is told to stop as soon as the link is back.
- No SD card: recordings are saved on the PC only (the GUI warns).
