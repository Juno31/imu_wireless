"""Write bno085_qt.kicad_sch (KiCad 7) from design.py: KiCad library symbols embedded, nets joined by labels.

    python3 gen_sch.py
    kicad-cli sch export pdf -o bno085_qt_schematic.pdf bno085_qt.kicad_sch
    kicad-cli sch export netlist -o build/bno085_qt.net bno085_qt.kicad_sch     (check_board.py compares it with the PCB)
"""
import os, re, uuid
from design import P, NC

HERE = os.path.dirname(os.path.abspath(__file__))
SYMDIR = '/usr/share/kicad/symbols'
G = 2.54
ROOT = str(uuid.uuid4())
u = lambda: str(uuid.uuid4())
F = '(effects (font (size 1.27 1.27)))'


def lib_symbol(lib, name):
    s = open(os.path.join(SYMDIR, lib + '.kicad_sym'), encoding='utf-8').read()
    i = s.find(f'(symbol "{name}"')
    d = 0
    for j in range(i, len(s)):
        d += {'(': 1, ')': -1}.get(s[j], 0)
        if d == 0:
            return s[i:j + 1].replace(f'(symbol "{name}"', f'(symbol "{lib}:{name}"', 1)
    raise SystemExit(f'no symbol {lib}:{name}')


# BNO085: pins as data sheet Figure 1-6, grouped by function (left: host side, right: chip side)
BNO_L = [('VDD', '3'), ('VDDIO', '28'), None, ('H_SCL', '19'), ('H_SDA', '20'), ('H_INTN', '14'), ('NRST', '11'), ('BOOTN', '4'),
         ('SA0', '17'), ('H_CSN', '18'), ('PS0', '6'), ('PS1', '5'), ('CLKSEL0', '10'), None, ('GND', '2'), ('GND', '25')]
BNO_R = [('XIN32', '27'), ('XOUT32', '26'), ('CAP', '9'), ('ENV_SCL', '15'), ('ENV_SDA', '16'), None,
         ('NC', '1'), ('NC', '7'), ('NC', '8'), ('NC', '12'), ('NC', '13'), ('NC', '21'), ('NC', '22'), ('NC', '23'), ('NC', '24')]


def bno_symbol():
    rows = max(len(BNO_L), len(BNO_R))
    W, H = 10 * G, (rows + 1) * G
    pins = []
    for side, lst in (('L', BNO_L), ('R', BNO_R)):
        for i, p in enumerate(lst):
            if p:
                y = H / 2 - (i + 1) * G
                x = -W / 2 - G if side == 'L' else W / 2 + G
                pins.append(f'(pin {"no_connect" if p[0] == "NC" else "passive"} line (at {x:.2f} {y:.2f} {0 if side == "L" else 180}) '
                            f'(length 2.54) (name "{p[0]}" {F}) (number "{p[1]}" {F}))')
    return (f'(symbol "local:BNO085" (in_bom yes) (on_board yes)\n'
            f'  (property "Reference" "U" (at {-W / 2:.2f} {H / 2 + 1.27:.2f} 0) (effects (font (size 1.27 1.27)) (justify left bottom)))\n'
            f'  (property "Value" "BNO085" (at {-W / 2:.2f} {-H / 2 - 1.27:.2f} 0) (effects (font (size 1.27 1.27)) (justify left top)))\n'
            f'  (property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))\n'
            f'  (property "Datasheet" "BNO08X data sheet 1000-3927 v1.17" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))\n'
            f'  (symbol "BNO085_0_1" (rectangle (start {-W / 2:.2f} {H / 2:.2f}) (end {W / 2:.2f} {-H / 2:.2f}) (stroke (width 0.254) (type default)) (fill (type background))))\n'
            f'  (symbol "BNO085_1_1" {" ".join(pins)}))')


def pins_of(symtext):
    """(number, x, y, angle) of every pin of an embedded symbol (lib coordinates, y up)."""
    out = []
    for m in re.finditer(r'\(pin \w+ \w+(?: hide)?\s*\(at ([-\d.]+) ([-\d.]+) (\d+)\).*?\(number "([^"]+)"', symtext, re.S):
        out.append((m.group(4), float(m.group(1)), float(m.group(2)), int(m.group(3))))
    return out


LIBS, SYMPINS = {}, {}
body = []


def tps3808_drv():
    """TPS3808 in the DRV (WSON-6) package: the KiCad DBV symbol with the pin numbers of TI SBVS050N Table 5-1
    (VDD 1, SENSE 2, CT 3, MR 4, GND 5, RESET 6) and the thermal pad as pin 7 on top of GND."""
    t = lib_symbol('Power_Supervisor', 'TPS3808DBV').replace('Power_Supervisor:TPS3808DBV', 'local:TPS3808DRV')
    t = t.replace('"TPS3808DBV_', '"TPS3808DRV_')
    dbv_to_drv = {'1': '6', '2': '5', '3': '4', '4': '3', '5': '2', '6': '1'}
    t = re.sub(r'\(number "(\d)"', lambda m: f'(number "{dbv_to_drv[m.group(1)]}"', t)
    gnd = re.search(r'\(pin (\w+) \w+ \(at ([-\d.]+) ([-\d.]+) (\d+)\) \(length ([\d.]+)\)(?: hide)?\s*\(name "GND"', t)
    ep = (f'(pin passive line (at {gnd.group(2)} {gnd.group(3)} {gnd.group(4)}) (length {gnd.group(5)}) hide '
          f'(name "EP" {F}) (number "7" {F}))')
    i = t.rindex('(pin ')
    return t[:i] + ep + ' ' + t[i:]


def need(sym):
    if sym not in LIBS:
        LIBS[sym] = (bno_symbol() if sym == 'local:BNO085' else tps3808_drv() if sym == 'local:TPS3808DRV'
                     else lib_symbol(*sym.split(':')))
        SYMPINS[sym] = pins_of(LIBS[sym])


OUTWARD = {0: (-1, 0), 180: (1, 0), 90: (0, 1), 270: (0, -1)}   # pin angle -> direction away from the body (schematic, y down)


def place(ref, x, y):
    val, sym, fp, mpn, nets, _ = P[ref]
    need(sym)
    pins = []
    for num, px, py, ang in SYMPINS[sym]:
        pins.append(f'(pin "{num}" (uuid {u()}))')
        ax, ay = x + px, y - py
        dx, dy = OUTWARD[ang]
        if num in NC.get(ref, []):
            body.append(f'(no_connect (at {ax:.2f} {ay:.2f}) (uuid {u()}))')
            continue
        net = nets[num]
        ex, ey = ax + dx * G, ay + dy * G
        body.append(f'(wire (pts (xy {ax:.2f} {ay:.2f}) (xy {ex:.2f} {ey:.2f})) (stroke (width 0) (type default)) (uuid {u()}))')
        rot = {(-1, 0): 180, (1, 0): 0, (0, 1): 270, (0, -1): 90}[(dx, dy)]
        just = 'right' if rot in (180, 270) else 'left'
        body.append(f'(label "{net}" (at {ex:.2f} {ey:.2f} {rot}) (effects (font (size 1.0 1.0)) (justify {just} bottom)) (uuid {u()}))')
    rx, ry = (x - 12.7, y - 22.0) if ref == 'U1' else (x + 3.5, y - 1.5)
    vx, vy = (x - 12.7, y + 22.0) if ref == 'U1' else (x + 3.5, y + 1.5)
    body.append(
        f'(symbol (lib_id "{sym}") (at {x:.2f} {y:.2f} 0) (unit 1) (in_bom yes) (on_board yes) (dnp no) (uuid {u()})\n'
        f'  (property "Reference" "{ref}" (at {rx:.2f} {ry:.2f} 0) (effects (font (size 1.27 1.27)) (justify left)))\n'
        f'  (property "Value" "{val}" (at {vx:.2f} {vy:.2f} 0) (effects (font (size 1.27 1.27)) (justify left)))\n'
        f'  (property "Footprint" "{fp}" (at {x:.2f} {y:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
        f'  (property "Datasheet" "" (at {x:.2f} {y:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
        f'  (property "MPN" "{mpn}" (at {x:.2f} {y:.2f} 0) (effects (font (size 1.27 1.27)) hide))\n'
        f'  {" ".join(pins)}\n'
        f'  (instances (project "bno085_qt" (path "/{ROOT}" (reference "{ref}") (unit 1)))))')


def text(t, x, y, size=1.27, bold=False):
    t = t.replace('"', "'").replace('\n', '\\n')
    body.append(f'(text "{t}" (at {x:.2f} {y:.2f} 0) (effects (font (size {size} {size}){" bold" if bold else ""}) (justify left bottom)) (uuid {u()}))')


def box(x0, y0, x1, y1, title):
    body.append(f'(rectangle (start {x0:.2f} {y0:.2f}) (end {x1:.2f} {y1:.2f}) (stroke (width 0.2) (type dash)) (fill (type none)) (uuid {u()}))')
    text(title, x0 + 1.5, y0 + 3.5, 1.6, True)


def gx(n):
    return round(n * G, 2)


# ---------------------------------------------------------------- layout (A4 landscape, grid units of 2.54 mm)
box(gx(4), gx(6), gx(26), gx(30), 'STEMMA QT socket (only connection)')
place('J1', gx(10), gx(14))
text('3.3 V only: VDDIO absolute max 3.63 V\n(data sheet Fig. 6-1). Never 5 V.\nPin order as Adafruit 4754:\n1 GND, 2 V+, 3 SDA, 4 SCL', gx(5), gx(23), 1.1)

box(gx(4), gx(32), gx(26), gx(76), 'Host I2C and straps')
for i, r in enumerate(['R1', 'R2']):
    place(r, gx(8 + 7 * i), gx(40))
text('Host pull-ups: data sheet note 7 (typ. 2-4 k).\n4.7 k || 10 k on the mux channel = 3.2 k', gx(5), gx(47), 1.1)
place('R3', gx(8), gx(56))
text('BOOTN 10 k pull-up (note 4).\nSA0 to GND: address 0x4A.\nH_CSN and H_INTN open (I2C, no INT wire).', gx(5), gx(64), 1.1)

box(gx(28), gx(6), gx(70), gx(76), 'CEVA BNO085 (I2C mode: PS0 = PS1 = 0, crystal: CLKSEL0 = 0)')
place('U1', gx(50), gx(40))
place('C1', gx(32), gx(16)); place('C2', gx(37), gx(16)); place('C3', gx(65), gx(16))
text('VDD + VDDIO from one 3.3 V rail: VDD not later than VDDIO\n(data sheet 6.3). C1 C2 0.1 uF as Fig. 1-11, C3 on CAP.', gx(29), gx(72), 1.1)

box(gx(72), gx(6), gx(112), gx(30), '32.768 kHz crystal')
place('Y1', gx(90), gx(14)); place('C4', gx(83), gx(21)); place('C5', gx(97), gx(21))
text('50 ppm, CL 12.5 pF (data sheet 1.2.1), 22 pF as Fig. 1-11.\nPerformance (Fig. 6-14) is given with crystal / external clock only.', gx(73), gx(28), 1.1)
box(gx(72), gx(32), gx(112), gx(46), 'Secondary I2C pull-ups (data sheet note 8)')
place('R6', gx(80), gx(39)); place('R7', gx(90), gx(39))

box(gx(72), gx(48), gx(158), gx(92), 'Stuck-SCL self-reset: SCL held low ~1 s -> NRST low until SCL is high + 12-28 ms')
place('U2', gx(82), gx(62)); place('C7', gx(92), gx(62))
place('D1', gx(106), gx(58)); place('R10', gx(116), gx(56)); place('R9', gx(106), gx(68)); place('C9', gx(124), gx(68))
place('U3', gx(140), gx(62)); place('C8', gx(152), gx(56)); place('R5', gx(152), gx(72)); place('TP1', gx(146), gx(80))
text('SCL high: D1 + R10 recharge C9 (time constant 13 us).\n'
     'SCL low: C9 discharges through R9 into U2 output; SNS < 0.405 V after\n'
     'about R9 C9 ln(3.3 / 0.405) = 1.07 s (0.63-1.36 s in the simulation corners) -> U3 pulls NRST low.\n'
     'After SCL is released U3 keeps NRST low for its delay (CT open: 12 / 20 / 28 ms).\n'
     'SDA is not watched: the firmware clocks a stuck SDA free without a reset.\n'
     'Function check: sim_reset.py (ngspice). To switch the self-reset off, leave U3 unfitted.', gx(74), gx(90), 1.1)

def main():
    sch = (f'(kicad_sch (version 20230121) (generator "gen_sch.py")\n(uuid {ROOT})\n(paper "A3")\n'
           '(title_block (title "BNO085 STEMMA QT board") (date "2026-12-16") (rev "2") (company "SID Lab, Hanyang University")\n'
           '  (comment 1 "CEVA 1000-3927 v1.17; TI SBVS050N, SCES351Y; Diodes DS30097")\n'
           '  (comment 2 "Rev 2: each part has a reason (design.py REASON)"))\n'
           '(lib_symbols\n' + '\n'.join(LIBS.values()) + '\n)\n' + '\n'.join(body) +
           '\n(sheet_instances (path "/" (page "1")))\n)\n')
    open(os.path.join(HERE, 'bno085_qt.kicad_sch'), 'w', encoding='utf-8').write(sch)
    print(len(P), 'symbols')


if __name__ == '__main__':
    main()
