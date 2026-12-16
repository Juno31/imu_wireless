# Hardware and firmware

Wiring, firmware upload and what the firmware does. Back to the [README](../README.md).

Acquisition system for spine kinematics and trunk muscle activity (SID Lab, Hanyang University). The Teensy 4.1
reads six Adafruit BNO085 (T1 T7 T12 L3 L5 S2) through two Adafruit PCA9546A muxes at 100 Hz and records every frame to
its SD card. A XIAO ESP32-S3 on the Teensy's Serial2 sends the frames to the PC over WiFi, or over ESP-NOW to a USB
dongle. The GUI on the PC plots them live, starts and stops the recordings, and with each trial it can also record
**Delsys Trigno EMG** (Trigno SDK) and **GoPro video** (USB), all from the same Start / Stop.

![Overall wiring of the wireless spine IMU system: PC, Trigno base, GoPro cameras, USB dongle, XIAO ESP32-S3 bridge, Teensy 4.1, two muxes and six IMUs](system_diagram/system_diagram.png)

Vector version and generator: [docs/system_diagram/](system_diagram/). Items marked † in the drawing are not
confirmed by the repository.

## Wiring

Pin-level drawing: [hardware/wiring.html](../hardware/wiring.html) (regenerate with `python hardware/gen_wiring.py`).

| From | To | Wire |
|---|---|---|
| Teensy pins 16 / 17 (SCL1 / SDA1), 3V3, GND | Mux A (PCA9546A, 0x70) IN | STEMMA QT lead A |
| Teensy pins 19 / 18 (SCL / SDA), 3V3, GND | Mux B (PCA9546A, 0x70) IN | STEMMA QT lead B |
| Mux A ch0 / ch1 / ch2 | T1 / T7 / T12 (BNO086, 0x4B) | STEMMA QT / Qwiic |
| Mux B ch0 / ch1 / ch2 | L3 / L5 / S2 (BNO086, 0x4B) | STEMMA QT / Qwiic |
| Teensy **pin 8 (TX2)** | XIAO **D7** (RX, GPIO44) | signal |
| Teensy **pin 7 (RX2)** | XIAO **D6** (TX, GPIO43) | signal |
| Teensy **VIN** (5 V) | XIAO **5V** | power |
| Teensy **GND** | XIAO **GND** | ground |

IMUs: since 2026-12-15 both modules use SparkFun VR IMU Breakout BNO086 (0x4B, the board's default) on Adafruit
PCA9546A muxes. The Adafruit BNO085 boards used before (0x4A, still drawn in `hardware/wiring.html`) work with the same
firmware: it looks for an IMU at 0x4A, then 0x4B. The Qwiic / STEMMA QT plug has the same four wires on both boards.

**Second module: the 50 x 70 mm perfboard (2026-12-15).** Teensy serial 21155840. Since firmware 2.11 it is wired to
the **same Teensy pins as the first module** (table above; user, 2026-12-15). The only difference: each bus goes
through an Adafruit 5961 STEMMA QT breakout soldered to the perfboard (perfboard v5 layout, 12 wires: pins 16 / 17 to
breakout A, pins 19 / 18 to breakout B, 3V3 and GND to both). It has no IMU / mux RST wires, no bus power switches and
no supply-monitor wires. The board as built (hole by hole, with a 3D view) is in
[hardware/perfboard/](../hardware/perfboard/README.md). With firmware 2.10 it was wired differently (SparkFun TCA9548A muxes, bus A on Wire2 24 / 25,
bus B on Wire1 16 / 17); 2.11 no longer supports that wiring.

- Power: a USB power bank into the Teensy. The XIAO takes 5 V from Teensy VIN; its own regulator makes 3.3 V.
  Do not feed it from the Teensy's 3V3 pin: WiFi transmit peaks (~350 mA) are more than that pin can give.
- Teensy and XIAO pins are both 3.3 V, so the UART needs no level shifter. **Never put 5 V on a Teensy pin** or on a
  STEMMA QT red wire.
- D6 / D7 are also the ESP32's UART0: at power-up it prints its boot log on D6. The Teensy ignores it, because it
  takes commands only as packets with a checksum.
- Use the XIAO's external antenna (U.FL) if it came with one: the brace and the body block a lot of 2.4 GHz.

## Firmware (once per board, Arduino IDE 2)

**Teensy 4.1:** board *Teensy 4.1*, USB Type *Serial* (Teensy package tested 1.62.0). No library to install.
Upload `firmware/teensy_imu_wifi/teensy_imu_wifi.ino` (version 2.11) to either module: the same build runs both.
The GUI shows the version the board runs (Settings → IMU recording); features marked *firmware 2.x* below need at
least that version on the board.

**Board profiles (firmware 2.10, 2.11).** What differs between the two modules is kept in
`firmware/teensy_imu_wifi/board_profile.h`: the I2C port and pins of each bus, the IMU RST, mux RST, bus power and
supply-monitor pins (-1 = not wired), and the Teensy serial number of each module. Since 2.11 the I2C ports and pins
are the same for both; only the optional wires differ.

| Profile | Teensy serial | Bus A | Bus B | Optional wires |
|---|---|---|---|---|
| `first` (2.10: `adafruit`) | 21570640 | Wire1, 16 SCL1 / 17 SDA1 | Wire, 19 SCL / 18 SDA | IMU RST 2 3 4 5 6 9, mux RST 20 21, power 22 23, supply A0 A1 |
| `perfboard` (2.10: `sparkfun`) | 21155840 | Wire1, 16 SCL1 / 17 SDA1 | Wire, 19 SCL / 18 SDA | none |

- At power-up the firmware reads the Teensy's serial number (the number Teensy Loader and Windows show; Teensyduino
  1.62.0 `usb_init_serialnumber()`) and takes the profile listed for it. A Teensy that is not listed gets `first`,
  the wiring of every firmware before 2.10. For a new Teensy, add its serial number to the table, or set
  `#define BOARD_PROFILE 2` (1 = first) at the top of `board_profile.h` to force a profile.
- `@info` reports `board=<profile> board_by=serial|unknown|forced sn=<serial>`, and the start-up log prints
  `# board perfboard (Teensy serial 21155840, found by serial number)`. The GUI shows the profile in Settings → IMU
  recording (*Firmware*, *Board*), in the board card and in the step 1 connection drawing.
- The parts need no other code. The BNO086 speaks the same SH-2 protocol as the BNO085, and the SparkFun breakout
  answers at 0x4B by default (SparkFun_VR_IMU_Breakout_BNO086_QWIIC, docs/hardware_overview.md). Each SparkFun breakout
  has its own 2.2 kΩ pull-ups (same document). The SparkFun TCA9548A mux used with 2.10 has the PCA9546A's control
  register at the same 0x70 (SparkFun_I2C_Mux_Arduino_Library.h, `QWIIC_MUX_DEFAULT_ADDRESS`), so it works too.
- Without RST wires and power switches, the `perfboard` module's resets are the soft ones only: bus recovery (9 SCL
  clocks), the SH-2 soft reset of an IMU, and the Teensy reboot. The GUI's power-cycle and mux-reset buttons answer
  `refused … nowire` there, as on any module without those wires. An upload or a Teensy reboot leaves the muxes and
  IMUs powered, so an IMU that holds a bus low keeps holding it: after an upload, or when a bus shows *stuck*, pull the
  USB cable for about 5 s (seen on 2026-12-15 20:40-21:17 KST: every start with a bus already held low failed, the
  first start with both buses free streamed all six IMUs at 100 Hz).

How the Teensy firmware runs the IMUs (`bno085.cpp`, `pca9546a.h`):
- **One state machine per IMU:** switch the mux channel (the mux register is read back to check it switched), find
  the BNO085 at 0x4A (or 0x4B), reset it, read its start-up messages, ask for the game rotation vector every 9 ms,
  wait for the first one, then poll it when the next one is due.
- **Short steps, alternating buses:** one short I2C transaction per step, alternating Wire1 (bus A) and Wire
  (bus B). A missing, unplugged or stuck IMU never holds up the others.
- **Automatic recovery:** a failed IMU is tried again every second. One that stops reporting for 0.3 s, or resets
  itself, is set up again. Each change is reported to the GUI (`@pod … state=ok / nomux / noimu / nostart / lost`).
- **A lost IMU is not reset unless it has to be (firmware 2.4):** the game rotation vector's heading is set when the
  BNO085 starts, so every reset costs the heading. An IMU lost through I2C errors (10 failed transfers in a row, e.g. a
  cable contact that opens for a few ms) is first looked for again *without* a reset. If its reports come by
  themselves it never restarted (a restarted BNO085 sends nothing until it gets Set Feature) and it carries on with
  the same heading: `@pod … state=lost why=i2c`, then `state=ok kept=1 reset=none down_ms=…`. If none come, Set Feature
  is sent again (`kept=0 reset=unknown`: it may have restarted unseen), and only then is it reset as before
  (`reset=host`). `why=selfreset` / `reset=self` = the chip sent its own start-up message. `why=silent` = it answered
  but sent no report for 0.3 s. The GUI counts these per IMU (step 1, **IMU restarts**) and appends every event to
  `data/imu_restart_log.csv` (and to a running recording's `events.csv`); only `kept=0` counts as a restart for the
  calibration. The Teensy's own starts are logged with the cause (`@info srsr=`, the i.MX RT1060 `SRC_SRSR` register).
  Checked on the PC against a simulated bus: `host/tests/test_fw_bno085_resume.py`.
- **Start-up time (firmware 2.8):** after a power-on or restart the Teensy repairs recordings that a power cut left
  open, before it sends anything. Up to 2.7 it read every `TRIALnnn.CSV` on the card for that, so the wait grew with
  every recording: 44.6 s from the start-up line to the first data with 368 files (measured 2026-12-11, firmware
  2.6; 46 s at a power-on the same day). In that time the GUI was linked to the bridge but showed 0 Hz, which looked
  like a failed connect. 2.8 reads one byte per file instead: a closed file ends with the line feed of its last
  line, a file left open by a power cut ends in the middle of a line (or with the zero bytes of a prepared file), and
  only those are read in full and cut after the last good line. The newest file is also cut to its length without
  reading it, which gives back a left-over 256 MB pre-allocation. No longer found: damage in the middle of a file
  that ends with a line feed (a power cut does not produce it). `@info … sd_ms=a,b,c,d sd_read=n/m` gives the ms for
  card start, repair, free-space count and preparing the next file, and how many of the m files were read in full.
  Measured on the lab board (2026-12-11, 369 to 373 files, exFAT) with a first 2.8 build that opened every file
  but read none: 0.48, 0.59 and 0.48 s from the start-up line to the first data on three restarts
  (`sd_ms=30,8,4,395`: preparing the next file is now the longest step). The released rule (one byte per file) is
  checked on the PC against a card in memory (`host/tests/test_fw_sd_repair.py`); its time on the board, and a real
  power cut during a recording with 2.8, are not measured yet. With firmware 2.6 or 2.7 on the board, deleting fetched recordings from the SD card (in a card reader)
  shortens the wait.
- **Fault logging (firmware 2.7, reports only):** to find *where* a fault is, not just that it happened.
  - Come-back lines carry `nomux=N noimu=N errs=N`: looks at which the mux did not answer (Teensy → mux cable / its
    power, or the mux), looks at which the mux answered but the IMU did not (mux → IMU cable, or the IMU without
    power), I2C errors while it was down.
  - After every start that cost the heading the firmware asks the BNO085 why it started (SH-2 Product ID Request
    `0xF9` → Response `0xF8`, byte 1; SH-2 Reference Manual 1000-3625 v1.2, 6.3.1 / 6.3.2): `@imuid T7 cause=1` =
    **power-on reset** (its 3.3 V dropped out), 2 internal (the reset command), 3 watchdog, 4 RST pin, 5 other.
  - Optional supply monitor: one wire from mux A's 3.3 V pad to pin 14 (A0), mux B's to pin 15 (A1). Measured every
    loop *relative to the Teensy's own 3.3 V* (the ADC reference), so it shows the drop over that bus's cable and
    contacts. `@stat … vmin=A:3291,B:-` (lowest mV per second, `-` = no wire) and `@vdip bus=A min_mv=… ms=…` for
    every dip below 90 % (dips shorter than one loop pass can be missed). Without the wires nothing changes.
  - The GUI server adds to `data/imu_restart_log.csv`: `incident` (rows within 3 s), `nomux`, `noimu`,
    `i2c_errs_down`, `imu_reset_cause`, `vmin_a_mv` / `vmin_b_mv`, `dip_min_mv` / `dip_ms`, `teensy_up_s` (so a
    Teensy start can be placed at its real time), `radio_rssi`, and `cal_phase` (`jig->still` = jig alignment
    saved and no still hold since, `calibrated`, `recording`). Radio link lost / back rows timestamp a body-module
    power loss. A log with the old columns is kept as `imu_restart_log_until_<time>.csv`.
  - `python tools/restart_report.py [--day 2026-12-08] [--list] [--csv out.csv]` groups the rows into incidents and
    names each one: `teensy_power`, `bus_power` (2+ IMUs of a bus restarted by themselves and at least one said
    power-on, or none answered = their shared power / GND path), `imu_power`, `bus_selfreset` / `imu_selfreset` (they
    restarted by themselves but every answer was internal / watchdog / other: the supply did not fall below the
    BNO085's power-on threshold, 0.99 V falling on VDDIO, data sheet 1000-3927 rev 1.3, 6.4 Figure 6-3),
    `mux_unreachable`, `imu_unreachable`, `data_contact` (heading kept: SDA / SCL), `supply_dip`, with counts per
    calibration phase and per IMU.
  - **What the IMUs answered (juno, 2026-12-11 17:28 to 2026-12-14 17:16 KST, firmware 2.8):** 258 answers, 252
    internal, 3 watchdog, 3 other, **no power-on reset**. On 2026-12-14 (12:17 to 17:16) 60 headings were lost, 58 by
    the IMU itself (the board sent no reset); 57 of them began as a loss on I2C errors, and the IMU was back with its
    start-up message after a median 0.51 s (46 under 0.7 s). 22 fell between jig alignment and still hold, 21 after calibration, 14 before the
    jig, 3 in recordings; T7 20, T12 13, T1 11, L3 7, L5 6, S2 3; bus A's SDA was found held low twice. So these
    restarts are not full supply dropouts, as was assumed until then. Which of the two remaining causes it is, a
    disturbance on SDA / SCL that the BNO085 answers with an internal reset or a short partial dip of its supply, the
    log cannot tell; the optional supply wires (pins 14 / 15, `@vdip`) and the *I2C clock while streaming* test
    (repeat the same handling at 200 or 100 kHz) separate them. Until that date the GUI card also counted every
    restart twice (the answer row was counted as a second restart).
- **I2C clock test:** `#S1` / `#S2` / `#S4` (GUI: *I2C clock while streaming* in the IMU restarts card) set the
  streaming clock to 100 / 200 / 400 kHz until the next power-up. A test for the wiring, not a setting to record
  with: at 100 kHz the six IMUs no longer fit the 10 ms frame (see *I2C budget*).
- **I2C speeds:** start-up traffic at 100 kHz (safe on longer cables), streaming at 400 kHz. Teensy's `Wire`
  allows the BNO085's long clock stretching.
- **Rate:** frames at 100 Hz, a native BNO085 rate (set `FRAME_PERIOD_US 8333` for 120 Hz).
- **Accelerometer + gyroscope (extras):** while the PC switches them on (every recording by default, always for jig
  trials) at `EXTRAS_US` = 20000 µs, **50 Hz**. At the quaternion rate (firmware 2.1) the quaternions of six IMUs fell
  to ~64 Hz: each I2C transfer blocks the loop, so both buses share one budget of ~10 ms per frame. See *I2C budget* below.
- **Reset wires** (see *Hardware reset* below; STEMMA QT alone still works): each BNO085 RST pad, each mux RST pad
  and a power switch per bus. Set `IMU_RST` / `MUX_RST` / `BUS_PWR` at the top of the sketch (−1 = not wired).
  `IMU_INT` (optional) lets the Teensy read an IMU only when it has data.

**Bench check:** in the Arduino Serial Monitor (115200), type `k`. Each mux reports what answers on each channel:
```
@scan bus=A mux=ok ch0=4A ch1=4A ch2=4A ch3=-
@scan bus=B mux=ok ch0=4A ch1=4A ch2=4A ch3=-
```
`mux=none` = that mux is not reached (lead wires, SDA/SCL swapped, power). `chN=-` = no IMU on that channel (cable).
`switch-failed` = the mux does not take the channel. `s` prints each IMU's state, resets and I2C errors.

If an IMU still drops out:
- Use short STEMMA QT cables (≤ 20 cm) on the IMU side. Every Adafruit board adds its own 10 kΩ pull-ups,
  which is fine, but long cables slow the edges at 400 kHz.
- Keep the BNO085 DI pad open (0x4A) and the mux A0–A2 open (0x70).
- Power everything from the Teensy's 3V3, never 5 V on the STEMMA QT red wire.
- Wire the IMU's RST pad if `s` shows it reaching `nostart` again and again.

### Hardware reset

From the GUI (step 1, card **Hardware reset**, and a button on each problem in the connection check), from least to
most drastic. Wiring: second drawing in `hardware/wiring.html`.

| Reset | Command | Wires | What it clears |
|---|---|---|---|
| I2C bus recovery | `#Ra` / `#Rb` | none | A chip left in the middle of a byte (e.g. the Teensy reset during a read) holds SDA low, so no START is possible. Up to 9 SCL clocks (8 bits + ACK) free it, then a START + STOP with SCL high (resets every chip's I2C state). Open-drain only; stops as soon as SDA is free. Also runs at every power-up when SDA or SCL is found low (result in `@info` as `boot_bus=A:-,B:6+`: - idle, N clocks then free +, still stuck !). |
| IMU reset | `#L0`…`#L5`, `#La` | BNO085 RST → pins 2 3 4 (T1 T7 T12), 5 6 9 (L3 L5 S2) | A hung BNO085, even one that no longer answers on I2C. Without the wire: soft reset over SHTP. |
| Mux reset | `#Ma` / `#Mb` | mux RST → pin 20 (A), 21 (B) | The mux's own I2C state; all channels off. |
| Bus power cycle | `#Pa` / `#Pb` | P-MOSFET gate → pin 22 (A), 23 (B) | Everything on the bus: 3.3 V off for 0.3 s (SDA, SCL and the RST wires are held low meanwhile so nothing back-powers the boards), then the IMUs start again. |
| Teensy reboot | `#T` | none | The Teensy (closes an open SD recording first). |
| Bridge restart | `Z` packet `restart` | none | The XIAO. The link reconnects by itself (~5 s). |

- **Automatic** (`#A1` / `#A0`, the *Automatic* box), firmware 2.6: the gentlest step first, and a reset only for
  the part that shows the fault, because every IMU reset costs its heading.
  - One IMU that stops answering is looked for without a reset for 30 s (an open SDA / SCL contact looks like this
    and the chip runs on behind it); only then is it reset. While its mux does not answer it is never reset. One that
    answers but is silent gets Set Feature three times first.
  - A bus with none of its IMUs running gets a bus recovery after 2 s and then every 5 s (it resets no chip, so also
    while recording). The mux is reset only when the mux itself does not answer (after 5, 20 and 60 s). A power cycle
    comes only after 60 s, and only when the bus is still stuck low or none of its IMUs has a heading left to lose;
    while un-reset IMUs are still waiting, not before 5 min. At most three, then the bus is left alone until one of
    its IMUs runs again. Mux resets and power cycles not while recording.
  - After a Teensy restart, IMUs that are still running are taken over without a reset (`kept=1 … boot=1`): same
    heading. The GUI then does not count that IMU as restarted.
- **Test:** `#J0`…`#J5` (an IMU) or `#Ja` / `#Jb` (a mux) leaves that chip stuck in the middle of a read, holding SDA
  low, exactly as a Teensy reset during a read does; the bus stays down until a recovery (`#R`, automatic or at boot).
  Refused while recording. Tested on the hardware: every IMU and both muxes, 3 times each, all freed (3-8 clocks).
- **While recording** (or sending an SD file) the firmware refuses a reset unless forced (`#!Pa`); the GUI asks first.
- Every reset is answered with `@reset what=… target=… event=… by=user|auto|boot`, listed in the card and the event log.
- A reset restarts the IMU's game rotation vector (a new heading; tilt stays referenced to gravity). What the GUI
  does about it: [After an IMU restart](#after-an-imu-restart-heading-check).

**XIAO ESP32-S3:** Boards Manager **esp32 by Espressif** (tested 3.3.5), board *XIAO_ESP32S3*, *USB CDC On Boot: Enabled*.

1. Copy `firmware/esp32_wifi_bridge/wifi_config.example.h` to `wifi_config.h` (same folder) and enter your WiFi name and
   password. `wifi_config.h` is not committed. Bridge **1.3** takes up to three networks (`WIFI_SSID` / `WIFI_PASS`,
   `WIFI_SSID2` / `WIFI_PASS2`, `WIFI_SSID3` / `WIFI_PASS3`), for example the lab router and the laptop's hotspot.
2. Upload `firmware/esp32_wifi_bridge/esp32_wifi_bridge.ino`.

At start the bridge scans once and joins the first listed network that is on the air (15 s to join each). When none
is heard or joined, or without `wifi_config.h`, it makes its **own network** `IMU-WIFI-xxxx` (password `imu12345`).
Join it from the PC and connect to **192.168.4.1**. This works anywhere and needs no router. The choice is made only
at start: a network that comes up later (the hotspot switched on after the body module) is used after a bridge
restart (board card, or power off and on). Hidden networks are not found by the scan.

**Laptop hotspot.** The PC's Windows mobile hotspot works as one of the listed networks (Settings → Network &
internet → Mobile hotspot, **Band 2.4 GHz**: the ESP32-S3 has no 5 GHz radio). The PC stays on its own WiFi for the
internet, and the bridge and the GoPros (WiFi / COHN) are on the hotspot together. The hotspot gives addresses in
192.168.137.x; the bridge's address shows in the GUI's list of bridges (UDP 3334 broadcast) and in Windows under
Mobile hotspot → Devices. With the bridge on the hotspot the ESP-NOW radio is on the hotspot's channel, which Windows
chooses; the dongle finds it by its channel scan.

With arduino-cli:
```
arduino-cli compile --upload -p COM5 --fqbn teensy:avr:teensy41:usb=serial firmware/teensy_imu_wifi
arduino-cli compile --upload -p COM6 --fqbn esp32:esp32:XIAO_ESP32S3:USBMode=hwcdc,CDCOnBoot=default firmware/esp32_wifi_bridge
```

**Bridge on a XIAO ESP32-C3 (bridge 1.4, 2026-12-16).** The perfboard module's bridge is a XIAO ESP32-C3, because no
second S3 was at hand. It is wired to the same XIAO pads (D7 RX ← Teensy pin 8, D6 TX → Teensy pin 7, 5V ← VIN, GND);
on the C3 these are GPIO 20 / 21, which the sketch picks by itself when it is built for the C3. The C3 has no user LED,
so the bridge shows nothing on the board. Build it with:
```
arduino-cli compile --upload -p COM3 --fqbn esp32:esp32:XIAO_ESP32C3 firmware/esp32_wifi_bridge
```
Checked on 2026-12-16 with the C3 on USB: it starts, makes its own network on channel 6 and starts ESP-NOW. Not yet
checked: frames from the Teensy through the C3, the ESP-NOW link to a dongle, and WiFi range with the C3's antenna.

### After an IMU restart (heading check)

The game rotation vector has no magnetometer, so its heading is set when the BNO085 starts. An IMU that restarts after
the calibration has a new heading; its tilt is still right. The GUI repairs this from a short still stand, without the
jig (`host/spinecal.py`, `server.py` *heading check*, `tests/test_rezero.py`):

- **Heading bar:** when an IMU restarted since the calibration, a bar at the top of every page names it. *Start*, then
  the participant stands still and upright; the bar fills while every IMU is still, and after **3 s** the restarted
  IMUs get new heading offsets and a tone sounds. The still stand starts 2 s after the restart at the earliest, and
  when nobody stood still within 20 s of *Start* it asks for *Start* again. With *Settings → Start the 3 s still stand
  by itself after an IMU restart* (off by default) no *Start* press is needed, except while a trial records.
- **Posture gate:** the stand is used when every IMU is within **15°** of its still-hold tilt and the IMUs that did
  not restart agree within **3°** in heading. Outside that the bar says which IMU and angle block it; *Use this
  posture* applies it anyway, with a warning. Both limits are lab thresholds without a literature source: a tilt
  about one horizontal axis leaves the heading exact, a tilt about two axes costs at most 1.0° of heading at 15°
  (test H1 in `tests/test_rezero.py`).
- **Magnetometer bridge (2026-12-11, `host/magbridge.py`, `tests/test_mag_bridge.py`):** with *Settings → IMU
  recording → Magnetometer comparison* on (firmware 2.5 or newer, 10 Hz is enough), the GUI measures the heading jump
  of a restarted IMU itself and no stand is needed. The rotation vector (with magnetometer) keeps pointing at magnetic
  north through a restart, so the jump is δ before minus δ after (δ = rotation vector heading minus game rotation
  vector heading): mean of 1.5 s before the IMU was lost against 2 s starting 2 s after it is back (the rotation vector
  is still settling by 2 to 4° in the first seconds). Restarts of the same IMU before that window is complete count
  as one. The bar says *Measuring the heading jump with the magnetometer* for about 5 s, then *Heading restored*.
  The jump is refused, and the 3 s still stand applies as before, when the magnetometer accuracy is below 2 of 3, δ
  moves more than 3° (SD) in a window, the BNO085's own heading-error estimate is above 20°, there are fewer than
  5 samples in a window, the IMU was away more than 2 s (from the loss to its last return), or the last sample
  before the restart is more than 30 s old. All of these are lab
  thresholds from the analysis below, not literature values. An IMU restarted after the still hold gets its offset
  through the same path as a stand (`spine_cal.json` `rezero[]` with `rel` "magnetometer" and the old offset in
  `align_before`); an IMU restarted between the jig alignment and the still hold gets its `q_world_offset` and
  `q_mean` in `jig_alignment.json` turned by the jump (old values in `before_mag_bridge`, `heading_valid_from`), so
  the jig alignment stays valid for it and the still hold needs no standing-posture fallback. Not used when the
  IMU's heading was already lost before the restart. Why only across the restart: on juno's recordings δ of IMUs
  that did not restart moved 2 to 6° from trial to trial and 28 to 43° over a 28 min session (261210 S019), so the
  magnetometer is not a heading source by itself. Replay on juno's recordings (`tools/mag_bridge_report.py`, 261207
  S018 + 261210 S019, 135 restarts in 74 bursts): 31 bridged, 25 refused by the gates (14 of them away more than
  2 s), 18 not checkable because the recording ended first; against the change of the relative heading to the
  adjacent IMU (24 bridges whose neighbour did not restart) |difference| median 3.2°, 75th percentile 4.6°, worst
  15.8° (a 0.6 s gap, no gate flagged it). That comparison is an
  upper bound, since it also contains the segments' own movement during the gap. Before the heading-error gate the
  worst cases were 34 to 55° (S018 T1, BNO085 estimate 52 to 59°). Not yet checked against a reference system or a
  valid jig alignment, and not yet run live on the real board.
- **What is kept:** the jig alignment, the still hold and the forward bend. A trial that was running when the IMU
  restarted keeps the old offset before the restart and gets `align_after_restart` in its `spine_cal.json`; Review
  uses the new offset from that moment on.
- **Every IMU restarted:** there is no IMU left as the heading reference. Each IMU's heading is then set so the stand
  matches its own still hold. The participant is taken as facing the way they faced in the still hold; a real turn
  becomes one heading shared by all IMUs, which cancels in the joint angles.
- **Restart between the jig alignment and the still hold:** that IMU's jig alignment is lost. The still hold then
  sets its heading from the standing posture (its yaw equal to the other IMUs' yaw; less exact, and a housing twisted
  about the vertical goes into the heading degree for degree). The forward bend (c) then replaces that heading
  (2026-12-11): in a forward bend every segment turns about the body's left-right axis, so the lost IMU's heading is
  set to make its bend axis (horizontal part, measured from the posture at the start of the bend recording) match
  the other IMUs' bend axis. How the housing sits on the back no longer matters; a bend that is not a pure flexion
  does (a lateral bend of 10 % of the flexion at that segment gives 5.3° in test B4 of `tests/test_bend_heading.py`).
  When every IMU was lost, the IMUs are set to a common bend axis (relative headings only). An IMU that bends less
  than 15° or whose bend axis is more than 45° from horizontal keeps the standing heading; the GUI warns when the
  other IMUs' bend axes differ by 5° or more (both lab thresholds, no source). The old offset and still-hold value
  are kept in `spine_cal.json` (`heading_bend`), and trials recorded between the still hold and the bend get the new
  values (old ones in `before_bend_heading`). For the exact alignment capture the jig alignment again.
  On juno's recordings (2026-12-11 analysis, IMUs whose heading came from a jig alignment, each IMU against the
  mean of the others): rigid bench bends 261208 / 261210 S999 0.2 to 0.3° RMS for the bend axis; participants
  261210 S019 3.2° RMS for the bend axis against 5.5° for the standing yaw, 261207 S018 4.2 to 5.7° against 2.1 to
  3.2°. Neither is better in every session, and none of these IMUs had a heading that was certainly right (some had
  been re-zeroed), so this is not an accuracy measurement.
- **Assumption and limit:** the twist between the restarted IMU and the others is the same as in the still hold; a
  difference goes into the heading degree for degree. The calibration must have a jig alignment.
- The bar's × closes it with one click; it comes back when another IMU restarts more than 15 s later
  (`static/headingbar.js`). An IMU that only lost contact and kept running (`kept=1`, firmware 2.4) needs none of
  this. Not yet checked on hardware: the standing-posture and forward-bend headings against a valid jig alignment
  in a session without restarts.

### USB dongle (ESP-NOW)

A second XIAO (ESP32-C3, or an ESP32-S3: either works as bridge or dongle) on a USB port of the PC talks to the bridge over ESP-NOW, Espressif's direct radio protocol
on the 2.4 GHz WiFi channels. Neither board joins a network, and the PC's WiFi is not involved.

1. Bridge: upload `firmware/esp32_wifi_bridge` **1.2 or later** to the XIAO ESP32-S3 (**1.4 or later** on an ESP32-C3; same sketch as for WiFi; nothing to set).
   Leave `wifi_config.h` out, so the bridge makes its own network on `AP_CHANNEL` (6) and the radio stays on that
   channel. (With `wifi_config.h` it follows the router's or the hotspot's channel, and loses the dongle while it looks
   for that network again after losing it.)
2. Dongle: board *XIAO_ESP32C3*, *USB CDC On Boot: Enabled* (the default), upload `firmware/esp32_espnow_dongle`:
   ```
   arduino-cli compile --upload -p COM7 --fqbn esp32:esp32:XIAO_ESP32C3 firmware/esp32_espnow_dongle
   arduino-cli compile --upload -p COM7 --fqbn esp32:esp32:XIAO_ESP32S3:USBMode=hwcdc,CDCOnBoot=default firmware/esp32_espnow_dongle
   ```
   No wiring: only the USB-C cable. Fit the antennas on both XIAOs.
3. GUI, step 1 *Connect & check* → **USB dongle (ESP-NOW)**: pick the dongle's COM port, *Connect dongle*. The dongle
   looks through channels 1–13, finds the bridge and connects by itself; the bridges it hears are listed with their
   signal. *Pair* ties the dongle to one bridge (kept in the dongle; needed only when several body modules are on);
   *Any bridge* removes the pairing. The GUI reconnects to the dongle at the next start (*Reconnect at start*).

What is different from WiFi:

- **Frames** (`F`, `X`) are sent once and numbered. A lost radio packet is a missing frame on the PC, counted by the
  dongle (*frame packets lost*, also in `summary.json` → `radio`) and filled from the SD file after *Stop* as before.
  An `X` packet travels in the same radio packet as its frame.
- **Everything else** (text, SD file chunks, status, and the PC's commands) is repeated until the other side
  acknowledges it and arrives complete and in order, so *Start* / *Stop* and *Fetch SD* work as over TCP.
  ESP-NOW itself does not guarantee delivery to the application
  ([Espressif](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-reference/network/esp_now.html)); this
  is done in `espnow_link.h` (protocol at the top of that file), which both sketches share.
- **Radio rate**: 1 Mbps by default (ESP-NOW's default, longest range). Espressif measured about 214 kbit/s in open air
  at this rate ([ESP-FAQ](https://docs.espressif.com/projects/esp-faq/en/latest/application-solution/esp-now.html));
  100 Hz frames with accelerometer + gyroscope need about 142 kbit/s, so the margin is small and *Fetch SD* is slower
  than over WiFi. A faster rate (*Radio rate* in the GUI, kept in the dongle, used by both ends) shortens every packet
  on the air at the cost of range. Which rate suits the lab is what the link test is for.
- Not encrypted and not authenticated, like the TCP port: any dongle in range can connect to a bridge.
- **WiFi and dongle at once:** the bridge sends to the link the GUI last sent a command on. A dongle that is plugged in
  but not opened in the GUI no longer takes the data from a WiFi connection (bridge 1.3; with 1.2 it did, every few
  seconds, which the GUI showed as *no data for 4 s* and a reconnect).
- If the radio link drops, the dongle stays connected to the PC, the GUI shows *No radio*, the board keeps recording
  to SD, and the dongle reconnects by itself.

**Link test** (same card, any link): *Test link* measures for 15–120 s and saves `data/link_tests/<time>_<label>.json`:

| Value | Meaning |
|---|---|
| frames received / expected, % lost, longest gap | from the board's own frame numbers |
| delay p50 / p95 / max | how much later than the fastest frames a frame arrives (PC arrival time − board frame time, clock offset and drift removed). Jitter and queueing; not the fixed part of the delay |
| ping median / p95 | round trip of a command (`p` → `@pong`), 4 per second; half of it bounds the one-way command delay |
| radio | dongle and bridge counters over the test: frame packets lost, repeats, packets the radio did not acknowledge, signal at both ends |
| kbit/s | what arrived at the PC |

*Fetch SD* reports its speed in the event log (`… kB/s`), and the next link test result includes the last one.

#### Bench test before relying on the dongle

None of the numbers above are measured on this hardware yet. Suggested checks, each one a 30 s link test with
*acc + gyro* ticked (the recording stream), label as given, and the same with the WiFi link for comparison:

| # | Setup | Label | Accept when |
|---|---|---|---|
| 1 | module on the bench, 1 m from the dongle | `bench_1m` | 0 % frames lost, no repeats to speak of: the baseline |
| 2 | module worn, participant facing the PC, 2 m | `worn_front_2m` | frames lost < 1 %, longest gap ≤ 50 ms |
| 3 | worn, back to the PC (body and brace between the antennas), 2 m | `worn_back_2m` | as 2 |
| 4 | worn, moving through the tasks (bending, turning) | `worn_moving` | as 2; note the longest gap |
| 5 | worn at the far end of the working area (e.g. 5 m) | `worn_5m` | frames lost < 2 % |
| 6 | 2–5 again at another radio rate (e.g. 6 or 12 Mbps) | `…_6M` | keep the rate with the lowest loss at the far end |
| 7 | a 60 s recording with acc + gyro, then *Fetch SD* | — | fetch completes; note kB/s; `imu_filled.csv` has 0 frames still missing |
| 8 | 10 × Start / Stop while worn | — | every one confirmed; no "did not confirm" in the log |
| 9 | walk out of range during a recording and come back | — | GUI shows *No radio*, then recovers; the SD file is complete |

The accept values are a starting point, not a standard: the SD copy makes every recording complete regardless, so
they only decide how good the live view is and how often the (slow) SD fetch is needed. For GoPro / EMG timing the
ping and delay rows show how far the "frame that had arrived" in `events.csv` can lag; the tap tools give the offset
itself and do not depend on the link.

### I2C budget (six IMUs)

Teensy `Wire` / `Wire1` transfers block the loop, so bus A and bus B do **not** run in parallel: all six IMUs share one
budget of 10 ms per 100 Hz frame. Estimate at 400 kHz (9 clocks = 22.5 µs per byte, address byte included), SHTP
packet = 4 B header + 5 B timestamp + reports (game rotation vector 12 B, accelerometer 10 B, gyroscope 10 B; the
lengths in `reportLen()`). Each packet read = mux select (~50 µs) + header read (5 B, ~115 µs) + packet read. Clock
stretching by the BNO085 is not included (not measured), so these are lower bounds.

| Per 10 ms, 6 IMUs | quaternion only | + acc/gyro 100 Hz (fw 2.1) | + acc/gyro 50 Hz (fw 2.2) |
|---|---|---|---|
| reports in one packet (41 B) | 3.9 ms (39 %) | 6.6 ms (66 %) | 5.3 ms (53 %) |
| reports in separate packets (21 / 19 / 19 B) | 3.9 ms (39 %) | 11.3 ms (113 %) | 7.6 ms (76 %) |

Measured (2026-12-02, six IMUs, `summary.json` / `imu.csv`): quaternion only 92–100 new quaternions/s per IMU; with
acc/gyro at 100 Hz 63–64/s for quaternion, accelerometer and gyroscope alike, i.e. the bus was saturated. Empty
polls (header reads that find nothing) use the remaining time; firmware 2.2 no longer polls every 600 µs after an
accelerometer / gyroscope packet but waits until the next quaternion is due. Serial2 to the bridge: 'F' 89 B + 'X'
85 B per frame = 17.4 kB/s, 17 % of 1 Mbaud (unchanged at 50 Hz, 'X' is sent with every frame). Check each new
recording's `rates_hz`: quaternions should stay at the quaternion-only level, accelerometer / gyroscope ≈ 50.
If they do not, the next steps are the INT wires (`IMU_INT`, no empty polls) or non-blocking I2C so both buses
transfer at once.

**Fewer empty polls (firmware 2.9, 2026-12-15).** Up to 2.8 the firmware looked for the next quaternion from 60 % of
`REPORT_US` on, every 600 µs. 2.9 measures each IMU's real quaternion interval (`gapEstUs`, the BNO085 picks its own
rate) and starts looking at 85 % of it; a quaternion found at the very first look shortens the wait by 5 %. In the PC
simulation (`tests/fw/bno085_poll_check.cpp`, transfers timed at 400 kHz) the empty header reads per quaternion went
from 5.5 / 7.1 / 8.8 to 1.8 / 2.1 / 2.3 at a 9 / 10 / 11 ms interval, with every quaternion read and the mean delay
from "made" to "read" (the read itself included) from 913 µs to 896–1028 µs. Purpose: fewer transfers on a bus whose
contact is disturbed during handling. Whether that lowers the IMU restart rate is **not known** (the restarts are the
BNO085's own resets, see *What the IMUs answered*); compare restarts per hour of handling before and after.
Measured on the board (2026-12-15, juno, Teensy on USB COM5, six IMUs on the bench, 30 s S999 recordings in a temporary
data folder): `s` with extras off showed ~100 quaternions/s per IMU, 0.58 empty reads per quaternion and 0 I2C
errors. With accelerometer + gyroscope on and the magnetometer comparison off, `rates_hz` was quaternion 90.7–91.5,
accelerometer 62.6–63.4, gyroscope 49.5–49.8. With the lab's setting (magnetometer comparison 50 Hz, so the rotation
vector is a fourth report) it was quaternion 59.0–59.1, accelerometer 56.0–57.2, gyroscope 49.5–49.8, rotation vector
49.6–49.8: the same as the 2.8 recordings of 2026-12-14 (quaternion ~59–62), i.e. the bus is still saturated with four
reports and 2.9 neither gains nor loses rate there. No 2.8 bench run under the same conditions was made.
Works with every GUI version; nothing in the link protocol changed.
