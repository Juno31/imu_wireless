# Perfboard body module (second module, as built 2026-12-15)

The second body module: Teensy 4.1 (serial 21155840, board profile `perfboard`), 2 × Adafruit 5961 STEMMA QT
breakouts (lead to mux B on top, lead to mux A below) and a XIAO ESP32-C3 bridge on a 50 × 70 mm perfboard, with
12 insulated wires on the underside. Pins are those of firmware 2.11 (the first module's pinout): bus A = Wire1
16 SCL1 / 17 SDA1, bus B = Wire 19 SCL / 18 SDA, Serial2 pin 8 → XIAO D7, pin 7 ← D6, VIN → XIAO 5V, GND.

| File | What |
|---|---|
| `final_layout.png` / `.svg` | top view: holes (columns A–R as printed on the board, rows 1–24 from the Teensy USB end), parts, numbered wires |
| `final_wires.md` | the 12 wires, hole to hole |
| `check.txt` | checks of `gen_final.py` (7 of 7 pass): pins as firmware 2.11, ends on the named pads, 5 V only to XIAO 5V, no hole shared by two nets, no wire across a used hole, no two wires on one line |
| `render/*.jpg` | 3D views: top three-quarter, underside (seen from below, left and right swapped), underside three-quarter, top-down |
| `wire_check.txt` | checks of `render3d_final.py` (4 of 4 pass) and the modelled wire lengths |

Regenerate: `python gen_final.py` (needs `cairosvg` for the PNG, not in `environment.yml`); `python render3d_final.py
<out_dir>` (Blender 5.3 as a Python module, `pip install bpy`, Cycles CPU, about 8 min; writes PNGs, the JPGs here are
those at 75 % size).

Sources and what is not verified:
- The grid, the part positions and the hole of each pad are read from the user's photo of the built board
  (2026-12-15 23:10 KST), not measured.
- 5961: 17.78 × 12.7 mm, pads VIN GND SCL SDA 2.54 mm apart (Adafruit Eagle files,
  Adafruit-Qwiic-Stemma-QT-Breakout-Board-PCB). Teensy 4.1 pin order: PJRC pinout card.
- Wires in the 3D model: AWG26 silicone, outer diameter 1.4 mm (Adafruit product 1881, Technical Details; the same
  page's description says 1.5 mm), conductor 0.405 mm. The wire actually used is not known. A 1.4 mm wire is wider
  than the 1.27 mm between neighbouring routes, so side-by-side wires touch; the model lifts a wire only where it
  passes over an earlier one or a pin stub. Part heights, the antenna position and the board colour are assumed.
- The bridge sketch (`firmware/esp32_wifi_bridge`) is written for the XIAO ESP32-S3 (UART on GPIO 43 / 44). The C3
  on this board needs its own build (C3: D6 = GPIO21 TX, D7 = GPIO20 RX); the wiring is the same.
