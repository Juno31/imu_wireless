# BNO085 STEMMA QT board (rev 2, 2026-12-16)

The smallest board that runs the CEVA BNO085 in I2C mode from **one STEMMA QT socket** to the mux channel, with a
**stuck-SCL self-reset** on the board. No header pins, no regulator, no SPI / UART parts, no address jumper, no
mounting holes.

- **14.4 × 12.3 mm** (177 mm²), 2 layers, 1.6 mm. Rev 1 was the Adafruit 4754 outline, 25.4 × 22.86 mm (581 mm²)
  with 4 holes.
- **22 parts + 1 test pad** (rev 1: 29). Every part is in the table below with the reason it is there.
- Address **0x4A** (SA0 to GND), the default of both board profiles: the firmware needs no change.
- **It no longer fits `hardware/imu_housing`** (that housing is built round the Adafruit outline and its holes). A pod
  for this board needs a new housing pocket; none is drawn yet. Check the chip's axes against the jig when it is
  first used.

| Picture | File |
|---|---|
| Top copper and silk | [bno085_qt_top.png](bno085_qt_top.png) |
| Bottom (seen from below) | [bno085_qt_bottom.png](bno085_qt_bottom.png) |
| Assembly drawing | [bno085_qt_assembly.png](bno085_qt_assembly.png) |
| Schematic | [bno085_qt_schematic.pdf](bno085_qt_schematic.pdf) |
| Self-reset simulation | [sim_reset.png](sim_reset.png) |
| 3D, expected assembly (angled / top / side / bottom) | [render/bno085_qt_3d_iso.png](render/bno085_qt_3d_iso.png), [top](render/bno085_qt_3d_top.png), [side](render/bno085_qt_3d_side.png), [bottom](render/bno085_qt_3d_bottom.png) |

The 3D pictures (`python3 render3d.py`, needs `pip install bpy`) use the board's own copper, mask, silk and via
layers as textures. The parts are boxes on their footprints' fab outlines: KiCad's 3D model library is not installed
here. Only the BNO085 height (1.1 mm, DS section 1) is from a data sheet; the socket (2.95 mm), crystal, SC-70, WSON,
SOD-323 and 0402 heights are typical values, assumed. Mask, silk and pad colours are a choice made at ordering.

Order files: [fab/bno085_qt_gerber.zip](fab/bno085_qt_gerber.zip) (Gerber + Excellon),
[fab/bno085_qt_bom.csv](fab/bno085_qt_bom.csv), [fab/bno085_qt_pos.csv](fab/bno085_qt_pos.csv) (placement, origin
at the bottom-left board corner). KiCad 7 project: `bno085_qt.kicad_pro` / `.kicad_sch` / `.kicad_pcb`.

## Sources

| Tag | Document | Used for |
|---|---|---|
| DS | CEVA BNO08X data sheet 1000-3927 v1.17 (2023) | pins (Fig. 1-6), crystal (1.2.1, Fig. 1-7, 1-8), I2C connection Fig. 1-11 and its notes (1.2.2), address (Fig. 1-12), levels (Fig. 6-3), I2C timing (Fig. 6-4), startup (6.5.3), performance with crystal (6.7, Fig. 6-14), land pattern (Fig. 7-2) |
| AF | Adafruit 4754 Eagle files, `hardware/dimension/adafruit_bno085/` | STEMMA QT pin order and socket part |
| TPS | TI TPS3808 data sheet SBVS050N | supervisor pins (DRV), VIT 0.405 V ±2 % (G01), hysteresis, ISENSE ±25 nA, RESET delay with CT open 12 / 20 / 28 ms, VOL, leakage |
| G17 | TI SN74LVC1G17 data sheet SCES351Y | Schmitt buffer pins (DCK), VT+ / VT−, IOH / VOH, bypass |
| D | Diodes Inc. 1N4148WS data sheet DS30097 rev 30-2 | VF at 1 mA / 10 mA, reverse current ≤ 25 nA |
| I2C | NXP UM10204 (the I2C specification, DS 6.5.1 reference [4]) | Fast-mode VOL 0.4 V at 3 mA, rise time ≤ 300 ns, tr = 0.8473 Rp Cb; values used from memory of the document, **not re-read on 2026-12-16** |

## Parts and why each one is there

| Ref | Part | Reason |
|---|---|---|
| U1 | CEVA BNO085, LGA-28 | the sensor |
| J1 | JST SM04B-SRSS-TB (STEMMA QT) | the only connection: GND, 3.3 V, SDA, SCL [AF] |
| C1, C2 | 100 nF | VDD (pin 3) and VDDIO (pin 28) decoupling [DS Fig. 1-11] |
| C3 | 100 nF | CAP pin 9 [DS Fig. 1-6] |
| Y1, C4, C5 | Epson FC-135 32.768 kHz, 2 × 22 pF | the data sheet allows the internal oscillator in I2C mode (1.2.1), but gives the orientation accuracy only with a crystal or external clock (6.7, Fig. 6-14); kept |
| R1, R2 | 4.7 k | SCL / SDA pull-ups: with the mux channel's 10 k that is 3.2 k, inside the typical 2-4 k [DS note 7] |
| R3 | 10 k | BOOTN pull-up [DS note 4] |
| R6, R7 | 10 k | ENV_SCL / ENV_SDA pull-ups although nothing is connected [DS note 8] |
| R5 | 10 k | NRST pull-up (the supervisor's RESET is open drain) [TPS] |
| U2, C7 | SN74LVC1G17 + 100 nF | self-reset: Schmitt buffer, keeps the timing network off the SCL line [G17] |
| D1, R10 | 1N4148WS, 150 Ω | self-reset: SCL high recharges the timing capacitor fast; R10 limits the current |
| R9, C9 | 5.1 MΩ, 100 nF | self-reset: discharge with SCL low, sets the ~1 s trip; C9 is also the SENSE bypass [TPS] |
| U3, C8 | TPS3808G01DRV + 100 nF | self-reset: supervisor that pulls NRST low [TPS] |
| TP1 | bottom pad | NRST: probe the reset, or a firmware reset wire later (drive it open drain only) |

Pins tied directly (no part): PS0 = PS1 = GND (I2C, DS note 5), CLKSEL0 = GND (crystal, Fig. 1-8), SA0 = GND
(0x4A, Fig. 1-12). H_CSN and H_INTN are left open (not used in I2C mode without an INT wire), as are the reserved
pins 1, 7, 8, 12, 13, 21-24 (Fig. 1-6).

Removed from rev 1: the 10 µF bulk capacitor (DS Fig. 1-11 shows only the 0.1 µF capacitors), the address jumper and the SA0 / H_CSN resistors, the 0 Ω link R11, the INT and BOOTN test
pads and the four mounting holes. Without the self-reset (U2, C7, D1, R10, R9, C9, U3, C8) the board would have 14
parts; the self-reset stays because a chip that holds SCL low on the perfboard module (no IMU reset wires) could so
far only be cleared by pulling the Teensy's USB cable (2026-12-16 03:20-04:00 KST).

## Stuck-SCL self-reset

```
SCL ──► U2 Schmitt buffer ──► D1 + R10 150 Ω (fast recharge) ──┐
                         └──► R9 5.1 MΩ (slow discharge) ───────┴── SNS ── C9 100 nF ── GND
SNS ──► U3 TPS3808G01 SENSE (0.405 V) ── RESET (open drain) ── BNO085 NRST (R5 10 k pull-up)
```

While SCL toggles or stays high, C9 stays charged through D1 and R10. When SCL stays low, C9 discharges through R9;
after about R9 · C9 · ln(3.3 / 0.405) = **1.07 s** SENSE falls below 0.405 V and the TPS3808 pulls NRST low. It
holds it until SCL is high again and then 12-28 ms more (CT open); the data sheet asks only ≥ 10 ns for NRST
(6.5.3). After the reset the chip needs about 94 ms before it answers (t1 + t2).

Why about one second: a normal transfer keeps SCL low for microseconds; the BNO085 stretches the clock when it is read
with nothing to send, "until it has data to send" (DS 1.2.2), at 50-100 Hz reports at most ~20 ms. The firmware's
bus recovery starts after 2 s, so the board acts before the firmware gives up on the bus. That a chip read with no
report enabled stretches indefinitely, and that this is the SCL-low hang seen on the perfboard module, is a
**hypothesis**; it was not tested.

Only SCL is watched. A stuck SDA is freed by the firmware's bus recovery (nine clocks) without a reset; resetting on
SDA would cost the heading where the firmware could have recovered it. Every reset costs the heading (game rotation
vector), as any IMU restart does; the existing re-zero / heading check handles it the same way.

To build the board without the self-reset, leave U3 unfitted (NRST then stays pulled up by R5); U2, C7, D1, R10,
R9, C9 and C8 can be left off too.

### Simulation (function check)

`python3 sim_reset.py` simulates the network and the supervisor logic in five cases at three tolerance corners
(fast / nominal / slow: supply 3.135 / 3.3 / 3.465 V, resistors 1 %, C9 −20 % / +10 % including an assumed DC-bias
loss, TPS3808 threshold ±2 %, hysteresis 0-3 %, SENSE current ±25 nA, diode leakage 0-25 nA, delay 12-28 ms). The
models and their data-sheet lines are in the file's header. Pass criteria were fixed before the values were chosen:

| Case | Criterion | Result (fast / nom / slow) |
|---|---|---|
| Power-up, SCL idle high 3 s | NRST goes high once, no reset after | high at 29.3 / 21.4 / 12.5 ms |
| 400 kHz traffic 50 ms | no reset | SNS min 2.88 / 3.08 / 3.25 V |
| SCL low 100 ms, then 9 clocks at 0.6 / 1.3 µs (DS Fig. 6-4 minimums), repeated for 3 s | no reset | SNS min 1.08 / 1.33 / 1.51 V |
| Single 500 ms stretch | no reset | SNS min 0.67 / 1.20 / 1.48 V |
| SCL stuck low 3 s | trip in 0.6-1.5 s, NRST high 10-30 ms after SCL is released | trip 0.63 / 1.03 / 1.36 s, release 28.9 / 21.0 / 12.5 ms |
| U2 output current | ≤ 24 mA (IOH at 3 V, G17) | bound VCC / R10 = 23.3 mA, simulated peak 14.5 mA |

**What the simulation changed:** the rev 1 values (R9 1 MΩ, C9 470 nF, R10 1 k) and a first rev 2 set
(1 MΩ / 470 nF / 150 Ω) gave a **false reset** in the repeated-stretch case, because nine short clocks do not
recharge a large C9 enough after each 100 ms stretch. A smaller C9 with a larger R9 keeps the same trip time and
recharges per clock far more; R10 = 150 Ω is the smallest value that keeps U2 inside its 24 mA rating.

**Two solvers.** The main one is an event solver in `sim_reset.py` (exact solution while SCL is low, RK4 while it is
high, every clock edge computed). ngspice (`apt install ngspice`) runs the cases without short pulses as a
cross-check; the two agree within 0.1 % (criterion 2 %). ngspice was the main solver first, but on 2026-12-16 it
stepped over 18 of 253 short clock pulses after long flat stretches, whatever time-step setting ran in reasonable
time; its edge count is checked on every cross-check run.

The thresholds (0.6-1.5 s trip, 10-30 ms release, 2 % agreement) are lab choices without a source.

## Validation (set before the layout; result 2026-12-16)

`KICAD7_FOOTPRINT_DIR=/usr/share/kicad/footprints python3 check_board.py` → **51 / 51 pass**:

| Group | Checks | Result |
|---|---|---|
| 1 Data sheet | every BNO085 pin as DS Fig. 1-11 and its notes, crystal, CAP, decoupling, reserved pins open, pull-up 2-4 k with the mux, STEMMA QT pin order | 16 / 16, pull-up 3.20 k |
| 2 Minimal | every part has a reason and every reason a part; area ≤ 200 mm², no holes | 177 mm², 23 entries |
| 3 DC levels | I2C sink ≤ 3 mA at 0.4 V; bus capacitance allowed for 300 ns rise ≥ 100 pF; SCL levels vs U2 thresholds; NRST low / high vs DS VIL / VIH | 0.96 mA; 111 pF; low 0.4 < 0.89 V, high 3.135 > 2.74 V; NRST high 3.132 V |
| 4 Function | `sim_reset.py`: 5 cases × 3 corners, 8 ngspice cross-checks, U2 current bound | 25 / 25 + bound |
| 5 Netlist | schematic nets = PCB pad nets | 68 pins, 14 nets |
| 6 DRC | KiCad DRC (track / clearance 0.15 mm, via 0.3 / 0.6 mm, edge 0.25 mm) | 0 errors, 0 unconnected |

DRC warnings left: the two bottom silk labels are 0.6 mm high, under KiCad's default 0.8 mm minimum; a fab may
print them poorly. The 0.15 mm rules and 100 pF are lab choices without a source. The U2 thresholds at 3.3 V lie
between the data sheet's 3 V and 4.5 V rows; the check uses the worse end of both.

## Not verified

- No board has been made. Nothing here was tested on hardware; the self-reset is checked by simulation only.
- Whether a reset frees SCL on a real stuck BNO085 (the chip's SCL driver should release at reset; not seen).
- Crystal load match (22 pF is the value CEVA gives; not calculated for CL 12.5 pF), C9's real DC-bias loss, the mux
  channel's 10 k (Adafruit product page, not measured), the real bus capacitance.
- The fab house's minimums (0.15 mm track / gap, 0.3 mm via, WSON-6 and LGA-28 assembly) and part numbers at an
  assembly service were not checked. The LGA-28 and WSON-6 need a stencil and reflow; they cannot be hand-soldered
  with an iron.
- No housing for the new outline.

## Regenerate

```
sudo apt install kicad ngspice    # KiCad 7 (pcbnew Python API, kicad-cli), ngspice for the cross-check
python3 gen_sch.py                 # schematic from design.py
python3 gen_pcb.py place           # board outline and parts
python3 gen_pcb.py route freerouting-2.6.0.jar   # Freerouting from Maven Central, needs Java 25
python3 sim_reset.py --plot        # self-reset simulation (sim_reset.png needs matplotlib)
python3 check_board.py             # the 51 pass criteria (runs the simulation too)
python3 export_fab.py              # Gerber, drill, BOM, placement, PDF, PNGs (cairosvg, Pillow)
```

`design.py` is the one table of parts, nets, positions and reasons for both schematic and board; change it, not
the KiCad files. Freerouting 2.6.0: `app.freerouting:freerouting:2.6.0` (SHA-1
b3623cb0b28620d9a34768c91dce046345739fee). `route` retries up to six times and keeps the first result with 0 DRC
errors and 0 unconnected pads; on this placement the first try was clean.
