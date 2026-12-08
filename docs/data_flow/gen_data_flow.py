#!/usr/bin/env python3
"""Data flow of the wireless spine IMU system (the drawing at the top of README.md), in the style of the GUI's
wiring view and of docs/system_diagram (dark theme, same colours and fonts).
   python3 gen_data_flow.py data_flow.svg
PNG: screenshot of the SVG in Chromium (Playwright) at 1280 x 640, device scale factor 2.
Facts (2026-12-08): README.md (Wiring, Link protocol), firmware/teensy_imu_wifi and firmware/esp32_wifi_bridge
headers: IMUs T1 T7 T12 on mux A (Wire1, pins 16 / 17), L3 L5 S2 on mux B (Wire, pins 19 / 18), Serial2 at 1 Mbaud
on pins 7 / 8, WiFi TCP 3333 with beacon UDP 3334, ESP-NOW to the XIAO ESP32-C3 dongle, GUI at 127.0.0.1:8766.
Delsys (README, Delsys EMG; host/delsys.py): Trigno Control Utility 3.5.9 on the PC, started by the GUI, Trigno SDK
over TCP 50040 (commands), 50043 (EMG, 2000 Hz), 50044 (AUX, 148.148 Hz). The code only talks to the utility, so the
sensor radio and the number of sensors are marked as not confirmed by the repository."""
import sys
from xml.sax.saxutils import escape

W, H = 1280, 640
K = dict(bg="#1c1c1c", surface="#1c1c1c", surface2="#232323", border="#404040", text="#ececeb", text2="#adaba8",
         text3="#8f8d8a", ok="#4bc37f", board="#17261d", boardline="#3f6b4f",
         sda="#1c7ed6", tx="#2f9e44", wifi="#3867d6", qwiic="#aab2c0", usb="#9aa3b2", sd="#e0b000", now="#e8590c", emg="#b06cd9")
SANS = "Inter, 'Segoe UI', Arial, Helvetica, sans-serif"
MONO = "'DejaVu Sans Mono', Consolas, Menlo, monospace"
wires, parts = [], []


def P(pts):
    return "M" + "L".join(f"{x},{y}" for x, y in pts)


def link(sig, pts, cable=False, dash=False):
    """A connection with an arrow head at its last point (the direction the IMU frames travel)."""
    d = ' stroke-dasharray="7 5"' if dash else ""
    wires.append(f'<path d="{P(pts)}" fill="none" stroke="{K["text3"]}" stroke-width="{15 if cable else 11}" opacity=".18" '
                 f'stroke-linejoin="round" stroke-linecap="round"/>')
    wires.append(f'<path d="{P(pts)}" fill="none" stroke="{K[sig]}" stroke-width="{5 if cable else 2.6}" stroke-linejoin="round" '
                 f'stroke-linecap="round"{d}/>')
    (x0, y0), (x1, y1) = pts[-2], pts[-1]
    ux, uy = (1 if x1 > x0 else -1 if x1 < x0 else 0), (1 if y1 > y0 else -1 if y1 < y0 else 0)
    a, b = 11, 6
    tip = [(x1, y1), (x1 - ux * a - uy * b, y1 - uy * a - ux * b), (x1 - ux * a + uy * b, y1 - uy * a + ux * b)]
    wires.append(f'<path d="{P(tip)}Z" fill="{K[sig]}" stroke="{K[sig]}" stroke-width="1.5" stroke-linejoin="round"/>')


def box(x, y, w, h, kind="", rx=7):
    fill, stroke, sw = K["surface"], K["border"], 1.5
    if kind == "board":
        fill, stroke = K["board"], K["boardline"]
    if kind == "pc":
        fill, stroke, sw = "none", K["ok"], 2.2          # no fill: the connections that end inside the PC stay visible
    parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')


def txt(x, y, s, cls="s", a="start"):
    f = {"t": (SANS, 14, 700, K["text"]), "s": (SANS, 11.5, 400, K["text2"]), "m": (MONO, 11, 400, K["text2"]),
         "l": (SANS, 11.5, 700, K["text"]), "h": (SANS, 18, 700, K["text"]), "n": (SANS, 11, 400, K["text3"])}[cls]
    parts.append(f'<text x="{x}" y="{y}" font-family="{f[0]}" font-size="{f[1]}" font-weight="{f[2]}" fill="{f[3]}" '
                 f'text-anchor="{a}">{escape(s)}</text>')


def pill(x, y, s):
    parts.append(f'<rect x="{x}" y="{y}" width="50" height="22" rx="11" fill="{K["board"]}" stroke="{K["boardline"]}" stroke-width="1.3"/>')
    txt(x + 25, y + 15, s, "l", "middle")


txt(30, 34, "Wireless spine IMU system · data flow", "h")

# ---------------- IMUs and muxes ----------------
for y, names, mux, bus in ((62, ("T1", "T7", "T12"), "Mux A", "Wire1 · pins 16 / 17"), (166, ("L3", "L5", "S2"), "Mux B", "Wire · pins 19 / 18")):
    box(30, y, 200, 78)
    txt(44, y + 22, "3 × BNO085", "t")
    for i, n in enumerate(names):
        pill(44 + i * 58, y + 38, n)
    box(310, y + 10, 150, 58, "board")
    txt(385, y + 34, mux, "t", "middle")
    txt(385, y + 52, "PCA9546A", "s", "middle")
    link("qwiic", [(230, y + 39), (310, y + 39)], cable=True)
    txt(270, y + 26, "STEMMA QT", "n", "middle")
    link("sda", [(460, y + 39), (570, y + 39)])
    txt(515, y + 26, "I2C", "l", "middle")
    txt(515, y + 58, bus, "n", "middle")

# ---------------- Teensy and SD card ----------------
box(570, 62, 170, 182, "board")
txt(655, 140, "Teensy 4.1", "t", "middle")
txt(655, 159, "teensy_imu_wifi", "m", "middle")
txt(655, 177, "six IMUs at 100 Hz", "s", "middle")
box(850, 72, 260, 58)
txt(866, 96, "SD card", "t")
txt(866, 114, "full copy of every recording", "s")
link("sd", [(740, 101), (850, 101)])

# ---------------- radio bridge ----------------
box(570, 330, 170, 86, "board")
txt(655, 360, "XIAO ESP32-S3", "t", "middle")
txt(655, 379, "esp32_wifi_bridge", "m", "middle")
txt(655, 397, "WiFi + ESP-NOW", "s", "middle")
link("tx", [(655, 244), (655, 330)])
txt(669, 283, "Serial2 · 1 Mbaud", "l")
txt(669, 299, "pins 7 / 8", "n")

# ---------------- PC ----------------
box(980, 250, 270, 340, "pc")
txt(996, 276, "PC", "t")
txt(996, 298, "host/server.py", "m")
txt(996, 318, "browser GUI", "s")
txt(996, 336, "http://127.0.0.1:8766", "m")
link("wifi", [(740, 352), (980, 352)])
txt(860, 322, "WiFi", "l", "middle")
txt(860, 338, "TCP 3333 · beacon UDP 3334", "n", "middle")

# ---------------- ESP-NOW dongle ----------------
box(800, 384, 140, 56, "board")
txt(870, 407, "XIAO ESP32-C3", "t", "middle")
txt(870, 425, "USB dongle", "s", "middle")
link("now", [(740, 398), (770, 398), (770, 412), (800, 412)], dash=True)
txt(750, 381, "ESP-NOW", "l")
link("usb", [(940, 412), (980, 412)], cable=True)
txt(960, 398, "USB", "l", "middle")
txt(966, 460, "or, without the PC's WiFi: ESP-NOW to the dongle", "n", "end")

# ---------------- Delsys EMG ----------------
box(30, 500, 200, 78)
txt(44, 524, "Trigno Avanti sensors", "t")
txt(44, 543, "surface EMG", "s")
txt(44, 561, "number in use †", "n")
box(310, 510, 150, 58, "board")
txt(385, 534, "Delsys Trigno base", "t", "middle")
txt(385, 552, "classic base station", "s", "middle")
link("emg", [(230, 539), (310, 539)], dash=True)
txt(270, 526, "radio †", "l", "middle")
box(996, 506, 238, 68)
txt(1010, 529, "Trigno Control Utility 3.5.9", "t")
txt(1010, 547, "started by the GUI", "s")
txt(1010, 563, "EMG 2000 Hz · AUX 148.148 Hz", "s")
link("usb", [(460, 539), (996, 539)], cable=True)
txt(728, 526, "USB", "l", "middle")
link("emg", [(1016, 506), (1016, 352)])
txt(1030, 420, "Trigno SDK over TCP", "l")
txt(1030, 437, "50040 commands · 50043 EMG", "n")
txt(1030, 453, "50044 AUX", "n")
txt(30, 612, "† not confirmed by the repository: the sensor radio link and the number of sensors in use (the code only talks to the "
             "Control Utility over TCP).", "n")
txt(30, 628, "Classic base station, Avanti sensors and Control Utility 3.5.9 are the lab's hardware as recorded in the project notes.", "n")

svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
       f'aria-label="Data flow of the wireless spine IMU system">\n'
       f'<title>Wireless spine IMU system: data flow from the six IMUs and the Delsys EMG sensors to the PC</title>\n'
       f'<rect width="{W}" height="{H}" fill="{K["bg"]}"/>\n' + "\n".join(wires) + "\n" + "\n".join(parts) + "\n</svg>\n")
open(sys.argv[1] if len(sys.argv) > 1 else "data_flow.svg", "w", encoding="utf-8").write(svg)
