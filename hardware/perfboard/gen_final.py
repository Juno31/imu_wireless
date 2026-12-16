"""Final perfboard layout + wiring as built (user photo 2026-12-15 23:10 KST), firmware 2.11 (imu_wireless PR 42, merged 2026-12-16, main 51cd2d7): the old module's pinout.

Board: 50 x 70 mm, portrait, columns A..R (18) x rows 1..24 at 2.54 mm. Column letters are printed on the user's board
(H..N visible right of the Teensy); row numbers are this drawing's (counted from the Teensy USB end). Grid count and
the XIAO / 5961 hole positions are read from the photo (approximate, not measured).
Pins: firmware 2.11 (PR 42, coordinator note 2026-12-15 23:14 KST): bus A (T1 T7 T12) = Wire1 SCL 16 / SDA 17,
bus B (L3 L5 S2) = Wire SCL 19 / SDA 18, as the old Adafruit module. Earlier 2.10 drawing kept as fw2.10_*. Serial2 pin 8 TX2 -> XIAO D7, pin 7 RX2 <- D6,
VIN -> XIAO 5V, GND. Teensy 4.1 pin order: PJRC card (as in hardware/wiring/gen_wiring.py TOP / BOT).
Run: python3 gen_final.py  -> final_layout.svg / .png, final_wires.md, check.txt
"""
import math, pathlib
HERE = pathlib.Path(__file__).resolve().parent
P = 2.54; BW, BH = 50.0, 70.0; NC, NR = 18, 24
X1 = (BW - (NC - 1) * P) / 2; Y1 = (BH - (NR - 1) * P) / 2
COLS = "ABCDEFGHIJKLMNOPQR"
x = lambda c: X1 + (c - 1) * P
y = lambda r: Y1 + (r - 1) * P
hole = lambda c, r: f"{COLS[int(c) - 1]}{int(r)}"

# Teensy 4.1, USB at the top (row 1), top view. Column G = VIN-side row, column A = GND / 0..12 row.
RIGHT = ["VIN", "GND", "3V3", "23", "22", "21", "20", "19", "18", "17", "16", "15", "14", "13", "GND",
         "41", "40", "39", "38", "37", "36", "35", "34", "33"]
LEFT = ["GND", "0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "3V3",
        "24", "25", "26", "27", "28", "29", "30", "31", "32"]
T = {}
for i, n in enumerate(RIGHT): T.setdefault(n, (7, i + 1)); T[f"{n}@G{i+1}"] = (7, i + 1)
for i, n in enumerate(LEFT): T.setdefault(n, (1, i + 1)); T[f"{n}@A{i+1}"] = (1, i + 1)
# 5961 (17.78 x 12.7, pads VIN GND SCL SDA 2.54 apart along the long side, 2.54 from it; Adafruit .brd), long side
# vertical, socket to the right edge. B on top (photo: two boards at the top right), A below.
Q = {"B": {"VIN": (15, 2), "GND": (15, 3), "SCL": (15, 4), "SDA": (15, 5)},
     "A": {"VIN": (15, 10), "GND": (15, 11), "SCL": (15, 12), "SDA": (15, 13)}}
# XIAO ESP32-C3 (photo), USB-C at the bottom edge; pad columns L and R (15.24 mm apart), rows 18..24.
# Front view USB up: left D0..D6, right 5V GND 3V3 D10 D9 D8 D7 -> turned 180 deg.
XI = {}
for i, n in enumerate(["D6", "D5", "D4", "D3", "D2", "D1", "D0"]): XI[n] = (18, 18 + i)
for i, n in enumerate(["D7", "D8", "D9", "D10", "3V3", "GND", "5V"]): XI[n] = (12, 18 + i)

# (no, net, colour, from, to, route in grid units incl. ends; half rows/cols run between holes)
W = [
    (1, "3V3", "#e5534b", "Teensy 3V3", "5961 B VIN", [(7, 3), (7, 2.5), (14.5, 2.5), (14.5, 2), (15, 2)]),
    (2, "GND", "#9aa0a6", "Teensy GND", "5961 B GND", [(7, 2), (13, 2), (13, 3), (15, 3)]),
    (3, "SCL · bus B", "#e8b400", "Teensy 19", "5961 B SCL", [(7, 8), (12, 8), (12, 4), (15, 4)]),
    (4, "SDA · bus B", "#4c8df6", "Teensy 18", "5961 B SDA", [(7, 9), (11, 9), (11, 5), (15, 5)]),
    (5, "3V3", "#e5534b", "Teensy 3V3", "5961 A VIN", [(1, 15), (1, 14.5), (10, 14.5), (10, 9.5), (14.5, 9.5), (14.5, 10), (15, 10)]),
    (6, "GND", "#9aa0a6", "Teensy GND", "5961 A GND", [(7, 15), (9, 15), (9, 11.5), (14.5, 11.5), (14.5, 11), (15, 11)]),
    (7, "SCL1 · bus A", "#e8b400", "Teensy 16", "5961 A SCL", [(7, 11), (13, 11), (13, 12), (15, 12)]),
    (8, "SDA1 · bus A", "#4c8df6", "Teensy 17", "5961 A SDA", [(7, 10), (12, 10), (12, 13), (15, 13)]),
    (9, "TX2 → RX", "#3fb950", "Teensy 8", "XIAO D7", [(1, 10), (1, 10.5), (4, 10.5), (4, 18.5), (11.5, 18.5), (11.5, 18), (12, 18)]),
    (10, "RX2 ← TX", "#39c5cf", "Teensy 7", "XIAO D6", [(1, 9), (1, 9.5), (5, 9.5), (5, 19.5), (17.5, 19.5), (17.5, 18), (18, 18)]),
    (11, "5V (VIN)", "#f0883e", "Teensy VIN", "XIAO 5V", [(7, 1), (7.5, 1), (7.5, 24.5), (12, 24.5), (12, 24)]),
    (12, "GND", "#9aa0a6", "Teensy GND", "XIAO GND", [(7, 15), (7, 15.5), (11, 15.5), (11, 23), (12, 23)]),
]
PIN = {**{f"Teensy {k.split('@')[0]}": v for k, v in T.items() if "@" not in k},
       **{f"5961 {b} {k}": v for b, d in Q.items() for k, v in d.items()}, **{f"XIAO {k}": v for k, v in XI.items()}}
# Teensy pins with two GND / 3V3 copies: the route's first point says which one
def label(end, pt):
    if end.startswith("Teensy"):
        n = end.split()[1]; c, r = pt
        return f"{end} ({hole(c, r)})"
    return f"{end} ({hole(*PIN[end])})"

# ---------------- checks (set before drawing)
out = []; ok = True
def res(name, good, det=""):
    global ok; ok &= good; out.append(f"{'PASS' if good else 'FAIL'}  {name}{(': ' + det) if det else ''}")
fw = {"Teensy 16": "5961 A SCL", "Teensy 17": "5961 A SDA", "Teensy 19": "5961 B SCL", "Teensy 18": "5961 B SDA",
      "Teensy 8": "XIAO D7", "Teensy 7": "XIAO D6", "Teensy VIN": "XIAO 5V"}
got = {a: b for _, _, _, a, b, _ in W if a in fw}
res("1 signal + 5 V wires as firmware 2.11 (PR 42) / bridge sketch", got == fw, str({k: v for k, v in got.items() if fw[k] != v}))
bad = []
for no, net, col, a, b, rt in W:
    ca, ra = rt[0]
    if a.startswith("Teensy"):
        name = (RIGHT if ca == 7 else LEFT)[int(ra) - 1]
        if name != a.split()[1]: bad.append(f"{no}: {hole(ca, ra)} is {name}, not {a}")
    if tuple(rt[-1]) != PIN[b]: bad.append(f"{no}: ends at {rt[-1]}, {b} is {PIN[b]}")
res("2 every wire starts on the named Teensy pin and ends on the named pad", not bad, "; ".join(bad))
five = [no for no, net, *_ in W if net.startswith("5V") and W[no - 1][4] != "XIAO 5V"]
red = [no for no, net, c, a, b, rt in W if b.endswith("VIN") and b.startswith("5961") and net != "3V3"]
res("3 5 V only to XIAO 5V; 5961 VIN (STEMMA red) = Teensy 3.3 V", not five and not red, f"{five} {red}")
used = {}
for no, net, c, a, b, rt in W:
    for e in (rt[0], rt[-1]): used.setdefault(e, set()).add(net.split()[0])
mixed = [f"{hole(*k)}: {v}" for k, v in used.items() if len(v) > 1]
res("4 no hole joins two different nets", not mixed, "; ".join(mixed))
pads = set(PIN.values())
thru = []
for no, net, c, a, b, rt in W:
    for (c0, r0), (c1, r1) in zip(rt, rt[1:]):
        steps = int(max(abs(c1 - c0), abs(r1 - r0)) * 2)
        for k in range(1, steps):
            p = (c0 + (c1 - c0) * k / steps, r0 + (r1 - r0) * k / steps)
            if p in pads and p not in (rt[0], rt[-1]): thru.append(f"{no} over {hole(*p)}")
res("5 no wire runs across another pin's hole", not thru, "; ".join(thru))
ov = []
segs = [(no, a, b) for no, *_, rt in W for a, b in zip(rt, rt[1:])]
for i, (n1, a1, b1) in enumerate(segs):
    for n2, a2, b2 in segs[i + 1:]:
        if n1 == n2: continue
        for k in (0, 1):            # both segments along the same line, ranges overlapping by more than a point
            o_ = 1 - k
            if a1[o_] == b1[o_] == a2[o_] == b2[o_]:
                lo = max(min(a1[k], b1[k]), min(a2[k], b2[k])); hi = min(max(a1[k], b1[k]), max(a2[k], b2[k]))
                if hi - lo > 1e-9: ov.append(f"{n1}/{n2}")
res("5b no two wires run along the same line", not ov, ", ".join(sorted(set(ov))))
res("6 XIAO, 5961 and Teensy inside the 50 x 70 outline (USB-C may stick out)", x(18) + 1.27 < BW and y(24) + 1.27 < BH)
(HERE / "check.txt").write_text("\n".join(out) + "\n")
print("\n".join(out)); print("ALL PASS" if ok else "SOME FAIL")

# ---------------- drawing (top view; wires are on the underside, drawn through the board)
S = 11; M = 50; TW = 560
X = lambda mm: M + mm * S; Y = lambda mm: M + 30 + mm * S
gx = lambda c: X(x(c)); gy = lambda r: Y(y(r))
o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(BW*S + 2*M + TW)}" height="{int(BH*S + 2*M + 60)}" font-family="Arial">',
     '<rect width="100%" height="100%" fill="#1b1f23"/>',
     f'<text x="{M}" y="{M}" fill="#e6edf3" font-size="18" font-weight="bold">Perfboard body module · as built · firmware 2.11 (old module pinout)</text>',
     f'<rect x="{X(0)}" y="{Y(0)}" width="{BW*S}" height="{BH*S}" rx="6" fill="#0f3d2a" stroke="#3a6b52"/>']
for c in range(1, NC + 1):
    o.append(f'<text x="{gx(c)}" y="{Y(0) - 6}" fill="#8b949e" font-size="10" text-anchor="middle">{COLS[c-1]}</text>')
    for r in range(1, NR + 1):
        o.append(f'<circle cx="{gx(c):.1f}" cy="{gy(r):.1f}" r="4" fill="#0b2a1d" stroke="#b08d57" stroke-width="1.2"/>')
for r in range(1, NR + 1, 1):
    o.append(f'<text x="{X(0) - 6}" y="{gy(r) + 3:.1f}" fill="#8b949e" font-size="9" text-anchor="end">{r}</text>')
def box(c0, r0, c1, r1, col, name, sub="", pad=1.4):
    x0, y0, x1, y1 = gx(c0) - pad*S, gy(r0) - pad*S, gx(c1) + pad*S, gy(r1) + pad*S
    o.append(f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{x1-x0:.1f}" height="{y1-y0:.1f}" rx="5" fill="{col}" fill-opacity="0.35" stroke="{col}" stroke-width="2"/>')
    return x0, y0, x1, y1
# Teensy 17.78 wide: pins A and G
tx0, ty0, tx1, ty1 = box(1, 1, 7, 24, "#2ea043", "Teensy")
o.append(f'<rect x="{(tx0+tx1)/2-28:.1f}" y="{ty0-8:.1f}" width="56" height="30" rx="3" fill="#6e7681"/><text x="{(tx0+tx1)/2:.1f}" y="{ty0+12:.1f}" fill="#fff" font-size="10" text-anchor="middle">USB</text>')
o.append(f'<text x="{(tx0+tx1)/2:.1f}" y="{gy(12):.1f}" fill="#e6edf3" font-size="14" font-weight="bold" text-anchor="middle" transform="rotate(-90 {(tx0+tx1)/2:.1f} {gy(12):.1f})">Teensy 4.1 · USB up · power bank</text>')
o.append(f'<rect x="{(tx0+tx1)/2-40:.1f}" y="{gy(21):.1f}" width="80" height="55" rx="3" fill="#6e7681" fill-opacity="0.7"/><text x="{(tx0+tx1)/2:.1f}" y="{gy(22.3):.1f}" fill="#fff" font-size="10" text-anchor="middle">microSD</text>')
for i, n in enumerate(RIGHT): o.append(f'<text x="{gx(7) - 8}" y="{gy(i+1) + 3:.1f}" fill="#c9d1d9" font-size="8" text-anchor="end">{n}</text>')
for i, n in enumerate(LEFT): o.append(f'<text x="{gx(1) + 8}" y="{gy(i+1) + 3:.1f}" fill="#c9d1d9" font-size="8">{n}</text>')
for b, d in Q.items():
    r0 = d["VIN"][1]
    x0 = gx(15) - P * S; y0 = Y(y(r0) - 5.08); w = 12.7 * S; h = 17.78 * S
    o.append(f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{w:.1f}" height="{h:.1f}" rx="6" fill="#30363d" fill-opacity="0.85" stroke="#a371f7" stroke-width="2"/>')
    o.append(f'<rect x="{x0 + w - 30:.1f}" y="{y0 + h/2 - 26:.1f}" width="34" height="52" rx="3" fill="#d0d7de"/>')
    o.append(f'<text x="{x0 + w - 13:.1f}" y="{y0 + h/2 + 4:.1f}" fill="#24292f" font-size="9" text-anchor="middle" transform="rotate(-90 {x0 + w - 13:.1f} {y0 + h/2 + 4:.1f})">STEMMA</text>')
    o.append(f'<text x="{x0 + w/2:.1f}" y="{y0 + 16:.1f}" fill="#d2a8ff" font-size="11" font-weight="bold" text-anchor="middle">5961 · bus {b}</text>')
    o.append(f'<text x="{x0 + w/2:.1f}" y="{y0 + h - 8:.1f}" fill="#d2a8ff" font-size="9" text-anchor="middle">→ mux {b} IN</text>')
    for k, (c, r) in d.items(): o.append(f'<text x="{gx(c) + 8}" y="{gy(r) + 3:.1f}" fill="#e6edf3" font-size="8">{k}</text>')
xx0, xy0, xx1, xy1 = gx(12) - 1.27*S, Y(y(21) - 10.5), gx(18) + 1.27*S, Y(y(21) + 10.5)
o.append(f'<rect x="{xx0:.1f}" y="{xy0:.1f}" width="{xx1-xx0:.1f}" height="{xy1-xy0:.1f}" rx="6" fill="#1f6feb" fill-opacity="0.35" stroke="#58a6ff" stroke-width="2"/>')
o.append(f'<rect x="{(xx0+xx1)/2-24:.1f}" y="{xy1-26:.1f}" width="48" height="34" rx="3" fill="#6e7681"/><text x="{(xx0+xx1)/2:.1f}" y="{xy1-6:.1f}" fill="#fff" font-size="9" text-anchor="middle">USB-C</text>')
o.append(f'<text x="{(xx0+xx1)/2:.1f}" y="{xy0+16:.1f}" fill="#79c0ff" font-size="11" font-weight="bold" text-anchor="middle">XIAO ESP32-C3</text>')
o.append(f'<text x="{(xx0+xx1)/2:.1f}" y="{xy0+30:.1f}" fill="#79c0ff" font-size="9" text-anchor="middle">bridge · U.FL antenna</text>')
for k, (c, r) in XI.items():
    anchor, dx = ("start", 8) if c == 12 else ("end", -8)
    o.append(f'<text x="{gx(c) + dx}" y="{gy(r) + 3:.1f}" fill="#e6edf3" font-size="8" text-anchor="{anchor}">{k}</text>')
# wires
for no, net, col, a, b, rt in W:
    pts = " ".join(f"{gx(c):.1f},{gy(r):.1f}" for c, r in rt)
    o.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="3" stroke-linejoin="round" opacity="0.9"/>')
    for e in (rt[0], rt[-1]): o.append(f'<circle cx="{gx(e[0]):.1f}" cy="{gy(e[1]):.1f}" r="5" fill="{col}"/>')
    seg = max(zip(rt, rt[1:]), key=lambda s: abs(s[1][0]-s[0][0]) + abs(s[1][1]-s[0][1]))
    mx, my = (seg[0][0] + seg[1][0]) / 2, (seg[0][1] + seg[1][1]) / 2
    o.append(f'<circle cx="{gx(mx):.1f}" cy="{gy(my):.1f}" r="8" fill="#0d1117" stroke="{col}" stroke-width="1.5"/><text x="{gx(mx):.1f}" y="{gy(my)+3.5:.1f}" fill="#e6edf3" font-size="9" text-anchor="middle">{no}</text>')
# table
tx = X(BW) + 30; ty = Y(0) + 4
o.append(f'<text x="{tx}" y="{ty}" fill="#e6edf3" font-size="13" font-weight="bold">Wires (underside, insulated; holes = column letter + row)</text>')
for i, (no, net, col, a, b, rt) in enumerate(W):
    yy = ty + 26 + i * 24
    o.append(f'<rect x="{tx}" y="{yy-11}" width="14" height="14" rx="3" fill="{col}"/><text x="{tx+7}" y="{yy}" fill="#0d1117" font-size="9" font-weight="bold" text-anchor="middle">{no}</text>')
    o.append(f'<text x="{tx+22}" y="{yy}" fill="#c9d1d9" font-size="11">{net}: {label(a, rt[0])} → {label(b, rt[-1])}</text>')
notes = ["Bus A = Wire1 (16 SCL1 / 17 SDA1) → 5961 A → mux A: T1 ch0, T7 ch1, T12 ch2",
         "Bus B = Wire (19 SCL / 18 SDA) → 5961 B → mux B: L3 ch0, L5 ch1, S2 ch2",
         "Mux: Adafruit PCA9546A 0x70 · IMU: SparkFun BNO086 0x4B · fw 2.11 (PR 42, flashed 2026-12-16)",
         "Power: power bank → Teensy USB. Do not cut VUSB–VIN. No diode on XIAO 5V:",
         "  unplug the power bank before plugging in the XIAO's USB.",
         "No RST, power-switch or supply wires on this board.",
         "Bridge firmware targets XIAO ESP32-S3 (UART GPIO 43/44): the C3 needs its own build",
         "  (C3: D6 = GPIO21 TX, D7 = GPIO20 RX). Same D6 / D7 positions, same wiring.",
         "Grid and part positions read from the photo of 2026-12-15 (not measured)."]
for i, t in enumerate(notes):
    o.append(f'<text x="{tx}" y="{ty + 26 + len(W)*24 + 24 + i*18}" fill="#8b949e" font-size="11">{t}</text>')
o.append("</svg>")
(HERE / "final_layout.svg").write_text("\n".join(o))
md = ["| No | Net | From | To |", "|---|---|---|---|"] + [f"| {no} | {net} | {label(a, rt[0])} | {label(b, rt[-1])} |" for no, net, c, a, b, rt in W]
(HERE / "final_wires.md").write_text("\n".join(md) + "\n")
