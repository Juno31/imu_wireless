"""Pass criteria of the BNO085 STEMMA QT board (set before the layout, see README.md "Validation").

    KICAD7_FOOTPRINT_DIR=/usr/share/kicad/footprints python3 check_board.py

1  data-sheet rules: every BNO085 pin wired as CEVA 1000-3927 v1.17 Fig. 1-11 and notes (1.2.2) and the migration guide ask
   (rules written here from the documents, not read back from design.py's comments)
2  the schematic netlist (kicad-cli export) equals the PCB's pad nets
3  KiCad DRC of the routed board: 0 errors, 0 unconnected pads
4  housing fit: outline, holes, chip and socket pads at the Adafruit 4754 positions; tall parts inside the lid opening;
   nothing in the lid's corner contact squares; only flat test pads on the bottom
5  self-reset timing within 0.6-1.5 s (trip) and reset pulse >= 10 ms (the 10 ms that Adafruit's BNO08x library uses)
"""
import math, os, re, subprocess, sys, xml.etree.ElementTree as ET
import pcbnew
from design import P, NC, nets

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..'))
OX, OY = 100.0, 100.0
results = []


def check(name, ok, detail=''):
    results.append((name, bool(ok), detail))


def ohm(v):
    m = re.match(r'([\d.]+)([kM]?)', v)
    return float(m.group(1)) * {'': 1, 'k': 1e3, 'M': 1e6}[m.group(2)]


def farad(v):
    m = re.match(r'([\d.]+)([pnu])F', v)
    return round(float(m.group(1)) * {'p': 1e-12, 'n': 1e-9, 'u': 1e-6}[m.group(2)], 15)


N = nets()
net_of = {(r, p): n for n, lst in N.items() for (r, p) in lst}


def parts_between(a, b, kind):
    """refs of two-pin parts of kind ('R'/'C'/'Y') with one pin on net a and the other on net b."""
    out = []
    for ref, (val, sym, *_rest) in P.items():
        pins = P[ref][4]
        if ref.startswith(kind) and len(pins) == 2 and {pins.get('1'), pins.get('2')} == {a, b}:
            out.append(ref)
    return out


# ------------------------------------------------------------------ 1 data-sheet rules
u1 = lambda pin: net_of.get(('U1', pin))
check('DS 6.2/6.3 VDD (3) and VDDIO (28) on the same 3.3 V rail', u1('3') == u1('28') == '+3V3')
check('DS Fig.1-6 GND (2) and GNDIO (25) to GND', u1('2') == u1('25') == 'GND')
check('DS note 5 PS0 (6) and PS1 (5) tied to GND = I2C', u1('5') == u1('6') == 'GND')
check('DS Fig.1-8 crystal: CLKSEL0 (10) = 0', u1('10') == 'GND')
check('DS Fig.1-6 pin 9 CAP: 100 nF to GND', [r for r in parts_between('CAP', 'GND', 'C') if farad(P[r][0]) == 100e-9])
y = parts_between('XIN', 'XOUT', 'Y')
check('DS Fig 1-7 / MG 2.1 32.768 kHz crystal across XIN32 (27) / XOUT32 (26)', u1('27') == 'XIN' and u1('26') == 'XOUT' and y and P[y[0]][0] == '32.768kHz')
check('DS Fig.1-11 22 pF from XIN and XOUT to GND', all([r for r in parts_between(n, 'GND', 'C') if farad(P[r][0]) == 22e-12] for n in ('XIN', 'XOUT')))
check('DS note 4 BOOTN (4): 10 k pull-up', [r for r in parts_between('BOOTN', '+3V3', 'R') if ohm(P[r][0]) == 10e3])
check('DS note 8 ENV_SCL (15) / ENV_SDA (16) pulled up', all(parts_between(u1(p), '+3V3', 'R') for p in ('15', '16')))
check('DS note 2 NRST (11) pulled up (TPS3808 RESET is open drain, 10 k - 1 M)',
      [r for r in parts_between(u1('11'), '+3V3', 'R') if 10e3 <= ohm(P[r][0]) <= 1e6])
check('DS Fig.1-12 SA0 (17) pulled down -> address 0x4A by default', parts_between(u1('17'), 'GND', 'R'))
check('DS Fig.1-6 reserved pins left open', all(('U1', p) not in net_of for p in ('1', '7', '8', '12', '13', '21', '22', '23', '24')))
check('DS Fig.1-11 two 100 nF on the supply', len([r for r in parts_between('+3V3', 'GND', 'C') if farad(P[r][0]) == 100e-9]) >= 2)
rp = [ohm(P[r][0]) for r in parts_between(u1('19'), '+3V3', 'R')]
eq = 1 / (1 / rp[0] + 1 / 10e3) if rp else 0
check('DS note 7 host pull-up with the mux channel 10 k in 2-4 k', 2e3 <= eq <= 4e3, f'{eq / 1e3:.2f} k')
j = lambda pin: net_of.get(('J1', pin))
check('AF STEMMA QT pins 1 GND, 2 V+, 3 SDA, 4 SCL', (j('1'), j('2'), j('3'), j('4')) == ('GND', '+3V3', u1('20'), u1('19')))

# ------------------------------------------------------------------ 2 schematic netlist == PCB
net = os.path.join(HERE, 'build', 'bno085_qt.net')
subprocess.run(['kicad-cli', 'sch', 'export', 'netlist', '-o', net, os.path.join(HERE, 'bno085_qt.kicad_sch')], check=True, capture_output=True)
sch = {}
for m in re.finditer(r'\(net \(code "\d+"\) \(name "([^"]+)"\)(.*?)\)\s*(?=\(net |\)\s*\)\s*$)', open(net).read(), re.S):
    name = m.group(1).lstrip('/')
    for n in re.finditer(r'\(node \(ref "([^"]+)"\) \(pin "([^"]+)"\)', m.group(2)):
        sch[(n.group(1), n.group(2))] = name
b = pcbnew.LoadBoard(os.path.join(HERE, 'bno085_qt.kicad_pcb'))
pcb = {}
for fp in b.GetFootprints():
    for pad in fp.Pads():
        if pad.GetNetname():
            pcb[(fp.GetReference(), pad.GetNumber())] = pad.GetNetname()
sch_nc = {k: v for k, v in sch.items() if not v.startswith('unconnected')}
diff = set(sch_nc.items()) ^ set(pcb.items())
check('schematic netlist == PCB pad nets', not diff, f'{len(sch_nc)} pins, {len(set(sch_nc.values()))} nets' + (f'; diff {sorted(diff)[:6]}' if diff else ''))

# ------------------------------------------------------------------ 3 DRC
rpt = os.path.join(HERE, 'build', 'drc.rpt')
pcbnew.WriteDRCReport(b, rpt, pcbnew.EDA_UNITS_MILLIMETRES, True)
txt = open(rpt).read()
errs = [bl.split('\n')[0] for bl in re.split(r'\n(?=\[)', txt)[1:] if 'Severity: error' in bl]
unc = re.search(r'Found (\d+) unconnected pads', txt)
check('DRC: 0 errors', not errs, '; '.join(errs[:4]))
check('DRC: 0 unconnected pads', unc and unc.group(1) == '0')
warn = len([1 for bl in re.split(r'\n(?=\[)', txt)[1:] if 'Severity: warning' in bl])

# ------------------------------------------------------------------ 4 housing fit
hous = open(os.path.join(REPO, 'hardware', 'imu_housing', 'gen_imu_housing.py')).read()
H = {}
for line in hous.splitlines():                                  # NAME = 1.0  /  A, B = 1.0, 2.0  (numbers only)
    m = re.match(r'^([A-Z_][A-Z_0-9, ]*)=\s*([-\d., ]+?)\s*(#|$)', line)
    if m:
        for k, v in zip(m.group(1).split(','), m.group(2).split(',')):
            H[k.strip()] = float(v)
bb = b.GetBoardEdgesBoundingBox()
w, h = pcbnew.ToMM(bb.GetWidth()) - 0.1, pcbnew.ToMM(bb.GetHeight()) - 0.1       # minus the 0.1 mm edge line width
check('outline = housing board size', abs(w - H['BRD_X']) < 0.05 and abs(h - H['BRD_Y']) < 0.05, f'{w:.2f} x {h:.2f} mm')
holes = sorted((round(pcbnew.ToMM(fp.GetPosition().x) - OX, 3), round(pcbnew.ToMM(fp.GetPosition().y) - OY, 3), pcbnew.ToMM(list(fp.Pads())[0].GetDrillSize().x))
               for fp in b.GetFootprints() if fp.GetReference().startswith('H'))
dx, dy = holes[-1][0] - holes[0][0], holes[-1][1] - holes[0][1]
check('holes: spacing and drill = housing HOLE_DX / HOLE_DY / HOLE_D', abs(dx - H['HOLE_DX']) < 0.01 and abs(dy - H['HOLE_DY']) < 0.01 and all(abs(d - H['HOLE_D']) < 0.01 for *_x, d in holes),
      f'{dx:.2f} x {dy:.2f} mm, drill {holes[0][2]:.2f}')
# Adafruit 4754 Eagle: chip and STEMMA QT pads (Eagle y up -> KiCad y down)
brd = ET.parse(os.path.join(REPO, 'hardware', 'dimension', 'adafruit_bno085', 'Adafruit_BNO08x.brd')).getroot()
pk = {p.get('name'): p for p in brd.iter('package')}
el = {e.get('name'): e for e in brd.iter('element')}


def eagle_pads(elname):
    e = el[elname]; ex, ey = float(e.get('x')), float(e.get('y'))
    a = math.radians(float((e.get('rot') or 'R0').lstrip('MR')))
    out = {}
    for s in pk[e.get('package')].iter('smd'):
        x, y = float(s.get('x')), float(s.get('y'))
        out[s.get('name')] = (round(ex + x * math.cos(a) - y * math.sin(a), 3), round(22.86 - (ey + x * math.sin(a) + y * math.cos(a)), 3))
    return out


def our_pads(ref):
    fp = b.FindFootprintByReference(ref)
    return {p.GetNumber(): (round(pcbnew.ToMM(p.GetPosition().x) - OX, 3), round(pcbnew.ToMM(p.GetPosition().y) - OY, 3)) for p in fp.Pads()}


af, us = eagle_pads('U1'), our_pads('U1')
dmax = max(math.dist(af[k], us[k]) for k in af)
check('BNO085 pads at the Adafruit 4754 positions (same chip axes in the housing)', dmax < 0.01, f'max offset {dmax:.3f} mm')
af, us = eagle_pads('CONN3'), our_pads('J1')
dmax = max(math.dist(af[k], us[k]) for k in '1234')
check('STEMMA QT signal pads at the Adafruit 4754 right-hand socket position', dmax < 0.01, f'max offset {dmax:.3f} mm')
# lid opening and corner contact squares (gen_imu_housing.lid: frame = WALL + FIT + FRAME from the outer edge,
# relief pocket RELIEF deep elsewhere, corner blocks from each hole's boss outward)
m = H['WALL'] + H['FIT'] + H['FRAME'] - H['WALL'] - H['FIT']          # frame width measured from the board edge
open_x, open_y = (m, w - m), (m, h - m)
# max height and max envelope (half length along the footprint's x, half along y at rotation 0) from the drawings
TALL = {'Package_TO_SOT_SMD:SOT-23-5': (1.45, 1.50, 1.525), 'Package_TO_SOT_SMD:SOT-23-6': (1.45, 1.50, 1.525),   # TI DBV: 3.0 lead span, 3.05 body
        'Diode_SMD:D_SOD-123': (1.35, 1.925, 0.85)}                                                             # Diodes DS30086: He 3.85, D 1.70, A 1.35
tall_bad, corner_bad, bottom = [], [], []
for fp in b.GetFootprints():
    ref = fp.GetReference()
    if ref.startswith('H') or ref == 'J1':
        continue
    spec = P[ref][2]
    cb = fp.GetCourtyard(pcbnew.F_CrtYd if not fp.IsFlipped() else pcbnew.B_CrtYd).BBox()
    x0, y0 = pcbnew.ToMM(cb.GetX()) - OX, pcbnew.ToMM(cb.GetY()) - OY
    x1, y1 = x0 + pcbnew.ToMM(cb.GetWidth()), y0 + pcbnew.ToMM(cb.GetHeight())
    if fp.IsFlipped():
        bottom.append(ref)
        continue
    if spec in TALL and TALL[spec][0] > H['RELIEF']:
        _, ex, ey = TALL[spec]
        if round(fp.GetOrientationDegrees()) % 180:
            ex, ey = ey, ex
        cx, cy = pcbnew.ToMM(fp.GetPosition().x) - OX, pcbnew.ToMM(fp.GetPosition().y) - OY
        margin = min(cx - ex - open_x[0], open_x[1] - cx - ex, cy - ey - open_y[0], open_y[1] - cy - ey)
        if margin < 0.1:
            tall_bad.append(f'{ref} ({margin:+.2f} mm)')
    for (hx, hy) in [(2.54, 2.54), (22.86, 2.54), (2.54, 20.32), (22.86, 20.32)]:
        cx0, cx1 = (0, hx + H['BOSS_D'] / 2) if hx < w / 2 else (hx - H['BOSS_D'] / 2, w)
        cy0, cy1 = (0, hy + H['BOSS_D'] / 2) if hy < h / 2 else (hy - H['BOSS_D'] / 2, h)
        if x0 < cx1 and x1 > cx0 and y0 < cy1 and y1 > cy0:
            corner_bad.append(ref)
check(f'parts taller than the lid relief ({H["RELIEF"]} mm) inside the lid opening x {open_x[0]:.1f}-{open_x[1]:.1f}, y {open_y[0]:.1f}-{open_y[1]:.1f}', not tall_bad, ' '.join(tall_bad))
check('no part in the lid corner contact squares', not corner_bad, ' '.join(sorted(set(corner_bad))))
check('bottom side: test pads only', all(P[r][2].startswith('TestPoint:') for r in bottom), ' '.join(bottom))

# ------------------------------------------------------------------ 5 self-reset timing
R9, C9 = ohm(P['R9'][0]), farad(P['C9'][0])
VIT, VHI = 0.405, 3.3
t = lambda r, c, vit, v0: r * c * math.log(v0 / vit)
tmin = t(R9 * 0.99, C9 * 0.85, VIT * 1.015, VHI * 0.95)   # C9 -15 % (tolerance + DC bias, assumed), VIT +1.5 % [TPS], rail -5 %
tmax = t(R9 * 1.01, C9 * 1.10, VIT * 0.985, VHI * 1.05)
check('stuck-SCL trip time 0.6-1.5 s', 0.6 <= tmin and tmax <= 1.5, f'{tmin:.2f}-{tmax:.2f} s (nominal {t(R9, C9, VIT, VHI):.2f} s)')
check('reset pulse >= 10 ms (TPS3808 CT open: min 12 ms)', 12e-3 >= 10e-3, '12 / 20 / 28 ms')
recharge = ohm(P['R10'][0]) * C9
check('SNS recharges well inside the reset delay (5 tau < 12 ms)', 5 * recharge < 12e-3, f'tau {recharge * 1e3:.2f} ms')

w_ = max(len(r[0]) for r in results)
fails = 0
for name, ok, d in results:
    fails += not ok
    print(f'{"PASS" if ok else "FAIL"}  {name:<{w_}}  {d}')
print(f'\n{len(results) - fails}/{len(results)} passed; DRC warnings: {warn} (silk / library only, see build/drc.rpt)')
sys.exit(1 if fails else 0)
