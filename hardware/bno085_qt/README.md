# BNO085 STEMMA QT board (rev 1, 2026-12-16)

A replacement for the Adafruit BNO085 breakout (product 4754) in the IMU pods: the CEVA BNO085 with only what the
I2C mode needs and **one STEMMA QT socket** to the mux channel. No header pins, no 5 V regulator, no SPI / UART parts.
It has the same outline, the same four holes and the chip and socket in the same places as the Adafruit board, so it
goes into the existing housing (`hardware/imu_housing`) with the same chip axes, and the firmware needs no change
(address 0x4A, the default of both board profiles).

What it adds over the Adafruit board: a **stuck-SCL self-reset**. If the BNO085 holds SCL low for about one second,
the board resets the chip by itself (details below). On the perfboard module, which has no IMU reset wires, a chip
that held SCL low could so far only be cleared by pulling the Teensy's USB cable (2026-12-16 03:20-04:00 KST).

| Picture | File |
|---|---|
| Top copper and silk | [bno085_qt_top.png](bno085_qt_top.png) |
| Bottom (seen from below) | [bno085_qt_bottom.png](bno085_qt_bottom.png) |
| Assembly drawing | [bno085_qt_assembly.png](bno085_qt_assembly.png) |
| Schematic | [bno085_qt_schematic.pdf](bno085_qt_schematic.pdf) |

Order files: [fab/bno085_qt_gerber.zip](fab/bno085_qt_gerber.zip) (Gerber + Excellon, 2 layers, 1.6 mm),
[fab/bno085_qt_bom.csv](fab/bno085_qt_bom.csv), [fab/bno085_qt_pos.csv](fab/bno085_qt_pos.csv) (placement, origin
at the bottom-left board corner). KiCad 7 project: `bno085_qt.kicad_pro` / `.kicad_sch` / `.kicad_pcb`.

## Sources

| Tag | Document | Used for |
|---|---|---|
| DS | CEVA BNO08X data sheet 1000-3927 v1.17 (2023), checked against the BNO080 data sheet rev 1.3 | pins (Fig. 1-6), crystal (Fig. 1-7, 1-8), I2C connection Fig. 1-11 and its notes 1-8 (section 1.2.2), address (Fig. 1-12), operating conditions (Fig. 6-2), startup timing (6.5.3, Fig. 6-9), land pattern (Fig. 7-2) |
| MG | CEVA BNO080 / BNO085 migration guide 1.6 | BNO085 needs the 32.768 kHz crystal, 50 ppm, 22 pF loading |
| AF | Adafruit 4754 Eagle files, `hardware/dimension/adafruit_bno085/` (CC BY-SA 3.0) | outline, holes, chip and socket positions, STEMMA QT pin order |
| TPS | TI TPS3808 data sheet SBVS050N | supervisor pins, VIT 0.405 V (G01), RESET delay with CT open 12 / 20 / 28 ms, ISENSE ±25 nA |
| G17 | TI SN74LVC1G17 data sheet SCES351Y | Schmitt buffer pins (DBV), input capacitance 4.5 pF |
| D | Diodes Inc. 1N4148W data sheet DS30086 | leakage ≤ 25 nA at 20 V |
| HS | `hardware/imu_housing/gen_imu_housing.py` | board size, hole spacing and drill, lid opening and relief, corner bosses |

## Circuit

- **Supply:** 3.3 V from the STEMMA QT red wire straight to VDD and VDDIO (DS Fig. 6-2: VDDIO at most 3.63 V; VDD not
  later than VDDIO, met by one rail). 10 µF + 2 × 100 nF. No regulator: the Teensy's 3V3 feeds the muxes and IMUs
  already, and project rule 7 forbids 5 V on a STEMMA QT red wire.
- **I2C mode:** PS0 = PS1 = GND (DS note 5). BOOTN 10 k pull-up (note 4), NRST 10 k pull-up, H_CSN 10 k pull-up
  (as the Adafruit board), SA0 10 k pull-down = **0x4A**; the solder jumper **ADR** (bottom right) bridged = 0x4B.
- **Pull-ups:** 4.7 k on SCL and SDA. With the 10 k on the Adafruit mux channel that is 3.2 k, inside the data
  sheet's typical 2-4 k (note 7). The Adafruit board has 10 k, so mux 10 k || 10 k = 5 k, outside that range.
  ENV_SCL / ENV_SDA pulled up with 10 k although nothing is connected (note 8: the firmware polls them at reset).
- **Clock:** 32.768 kHz crystal (Epson FC-135, CL 12.5 pF) with 22 pF to GND on each side, CLKSEL0 = GND
  (DS Fig. 1-7 / 1-8, MG). The crystal's load-capacitance match was not calculated; 22 pF is the value both CEVA
  documents give.
- **Reserved pins** (1, 7, 8, 12, 13, 21-24) left open (DS Fig. 1-6).
- **Test pads on the bottom:** TP1 NRST, TP2 INT, TP3 BOOTN. TP1 can take a firmware reset wire later (drive it open
  drain: low or input, never high, because the supervisor also pulls NRST).
- **No copper under the chip on the top layer** inside its pad ring (rule area). This is a design choice; the Bosch
  LGA handling guide that CEVA refers to was not read.

### Stuck-SCL self-reset

```
SCL ──► U2 Schmitt buffer ──► D1 + R10 1 k (fast charge) ──┐
                         └──► R9 1 M (slow discharge) ─────┴── SNS ── C9 470 nF ── GND
SNS ──► U3 TPS3808G01 SENSE (0.405 V) ── RESET (open drain) ── R11 0 Ω ── BNO085 NRST
```

While SCL toggles or stays high, C9 is kept charged through D1 (time constant 0.47 ms). When SCL stays low, C9
discharges through R9; after t = R9 · C9 · ln(3.3 / 0.405) = **0.99 s** (0.80-1.13 s with 1 % resistors, ±10 %
capacitor and the supervisor's threshold tolerance) SENSE falls below 0.405 V and the TPS3808 pulls NRST low. It
holds it low until SCL is high again and then for 12-28 ms more (CT open). The data sheet asks only ≥ 10 ns for NRST
(6.5.3); the 12 ms minimum is far above that. After the reset the chip needs about 94 ms before it answers (t1 + t2).

Why one second: a normal transfer keeps SCL low for microseconds. The data sheet says the BNO085 stretches the clock
when it is read with nothing to send, "until it has data to send" (section 1.2.2); with reports at 50-100 Hz that is
at most ~20 ms. The firmware's bus recovery starts after 2 s and a power cycle after 60 s, so the board acts before
the firmware gives up on the bus. Possible link to the SCL-low hangs seen on the perfboard module: a chip read with no
report enabled could stretch indefinitely. This is a **hypothesis**; it was not tested.

Only SCL is watched. A stuck SDA is freed by the firmware's bus recovery (nine clocks) without a reset, and resetting
on SDA would cost the heading every time the firmware could have recovered it. A reset always costs the heading (game
rotation vector), as any IMU restart does; the existing re-zero / heading check handles it the same way.

To turn the self-reset off, remove **R11**. The power-up is unchanged otherwise, except that NRST is released
12-28 ms after the supply is up (C9 charges first).

## Fit in the housing

`check_board.py` compares the board with the constants in `hardware/imu_housing/gen_imu_housing.py`: outline
25.40 × 22.86 mm, holes 20.32 × 17.78 mm with 2.5 mm drill, parts taller than the lid relief (1.2 mm: the SOT-23
parts, the diode, the socket) inside the lid opening, nothing in the lid's corner contact squares, only flat test pads
on the bottom. The BNO085 pads are within 0.001 mm of the Adafruit chip position and the STEMMA QT pads on the
Adafruit right-hand socket (there is no second socket). The housing was not re-printed or tried with this board.

## Validation (set before the layout; result 2026-12-16)

`KICAD7_FOOTPRINT_DIR=/usr/share/kicad/footprints python3 check_board.py` → **28 / 28 pass**:

| Group | Checks | Result |
|---|---|---|
| Data sheet | every BNO085 pin as DS Fig. 1-11 and notes 1-8, crystal, CAP, decoupling, reserved pins open, pull-up 2-4 k with the mux | 15 / 15, pull-up 3.20 k |
| Netlist | schematic nets = PCB pad nets | 82 pins, 18 nets |
| DRC | KiCad DRC (track / clearance 0.15 mm, via 0.3 / 0.6 mm, edge 0.25 mm) | 0 errors, 0 unconnected |
| Housing | outline, holes, chip and socket position, tall parts, corners, bottom | 7 / 7 |
| Self-reset | trip 0.6-1.5 s, pulse ≥ 10 ms, recharge 5τ < 12 ms | 0.80-1.13 s, 12 ms, τ 0.47 ms |

The thresholds 0.6-1.5 s and 0.15 mm rules are lab choices without a source.

## Not verified

- No board has been made. Nothing here was tested on hardware.
- Whether the reset frees SCL on a real stuck BNO085 (the chip's own SCL driver should release at reset; not seen).
- Crystal load match, FC-135 height under the lid, the mux channel's 10 k (from the Adafruit 5664 product page, not
  measured), bus capacitance.
- The fab house's minimums (0.15 mm track / gap, 0.3 mm via) and part numbers at an assembly service were not checked.
- The LGA-28 needs a stencil and reflow (or an assembly service); it cannot be hand-soldered with an iron.

## Regenerate

```
sudo apt install kicad            # KiCad 7 (pcbnew Python API, kicad-cli)
python3 gen_sch.py                 # schematic from design.py
python3 gen_pcb.py place           # board outline, holes, parts
python3 gen_pcb.py route freerouting-2.6.0.jar   # Freerouting from Maven Central, needs Java 25
python3 check_board.py             # the 28 pass criteria
python3 export_fab.py              # Gerber, drill, BOM, placement, PDF, PNGs
```

`design.py` is the one table of parts, nets and positions for both schematic and board; change it, not the KiCad
files. Freerouting 2.6.0: `app.freerouting:freerouting:2.6.0` (SHA-1 b3623cb0b28620d9a34768c91dce046345739fee).

The outline, holes and chip / socket positions come from Adafruit's design (CC BY-SA 3.0, Adafruit Industries); this
board is shared under the same license.
