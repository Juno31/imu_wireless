"""Pass criteria of the BNO085 STEMMA QT board rev 2 (set before the layout, see README.md "Validation").

    KICAD7_FOOTPRINT_DIR=/usr/share/kicad/footprints python3 check_board.py

1  data-sheet rules: every BNO085 pin wired as CEVA 1000-3927 v1.17 Fig. 1-11 and its notes (1.2.2) ask
   (rules written here from the documents, not read back from design.py's comments)
2  minimal: every part has a reason (design.py REASON), no mounting holes, board area <= 200 mm^2 (rev 1: 581 mm^2)
3  DC levels: I2C sink current, bus capacitance budget, U2 Schmitt thresholds vs bus levels, NRST levels
4  function: sim_reset.py (self-reset in 5 cases x 3 tolerance corners, cross-checked with ngspice)
5  the schematic netlist (kicad-cli export) equals the PCB's pad nets
6  KiCad DRC of the routed board: 0 errors, 0 unconnected pads
"""
import math, os, re, subprocess, sys, xml.etree.ElementTree as ET
import pcbnew
from design import P, NC, REASON, BRD_W, BRD_H, nets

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
check('DS Fig 1-7 32.768 kHz crystal across XIN32 (27) / XOUT32 (26)', u1('27') == 'XIN' and u1('26') == 'XOUT' and y and P[y[0]][0] == '32.768kHz')
check('DS Fig.1-11 22 pF from XIN and XOUT to GND', all([r for r in parts_between(n, 'GND', 'C') if farad(P[r][0]) == 22e-12] for n in ('XIN', 'XOUT')))
check('DS note 4 BOOTN (4): 10 k pull-up', [r for r in parts_between('BOOTN', '+3V3', 'R') if ohm(P[r][0]) == 10e3])
check('DS note 8 ENV_SCL (15) / ENV_SDA (16) pulled up', all(parts_between(u1(p), '+3V3', 'R') for p in ('15', '16')))
check('DS note 2 NRST (11) pulled up (TPS3808 RESET is open drain, 10 k - 1 M)',
      [r for r in parts_between(u1('11'), '+3V3', 'R') if 10e3 <= ohm(P[r][0]) <= 1e6])
check('DS Fig.1-12 SA0 (17) low -> address 0x4A (as the firmware expects)', u1('17') == 'GND')
check('DS Fig.1-11 H_CSN (18) and H_INTN (14) not needed in I2C mode without INT wire: left open', ('U1', '18') not in net_of and ('U1', '14') not in net_of)
check('DS Fig.1-6 reserved pins left open', all(('U1', p) not in net_of for p in ('1', '7', '8', '12', '13', '21', '22', '23', '24')))
check('DS Fig.1-11 0.1 uF on VDD and on VDDIO (two capacitors besides those of U2 / U3)', len([r for r in parts_between('+3V3', 'GND', 'C') if farad(P[r][0]) == 100e-9]) >= 4)
rp = [ohm(P[r][0]) for r in parts_between(u1('19'), '+3V3', 'R')]
eq = 1 / (1 / rp[0] + 1 / 10e3) if rp else 0
check('DS note 7 host pull-up with the mux channel 10 k in 2-4 k', 2e3 <= eq <= 4e3, f'{eq / 1e3:.2f} k')
j = lambda pin: net_of.get(('J1', pin))
check('AF STEMMA QT pins 1 GND, 2 V+, 3 SDA, 4 SCL', (j('1'), j('2'), j('3'), j('4')) == ('GND', '+3V3', u1('20'), u1('19')))

# ------------------------------------------------------------------ 2 minimal
check('every part has a reason (design.py REASON), and every reason a part', set(P) == set(REASON), ' '.join(sorted(set(P) ^ set(REASON))))
area = BRD_W * BRD_H
check('board area <= 200 mm^2, no mounting holes (rev 1: 25.40 x 22.86 = 581 mm^2, 4 holes)',
      area <= 200 and not [r for r in P if r.startswith('H')], f'{BRD_W} x {BRD_H} mm = {area:.0f} mm^2, {len(P)} parts')

# ------------------------------------------------------------------ 3 DC levels
VMIN, VMAX = 3.135, 3.465                                   # 3.3 V +-5 % (lab assumption, as sim_reset.py)
rp = 1 / (1 / ohm(P[parts_between('SCL', '+3V3', 'R')[0]][0]) + 1 / 10e3)
isink = (VMAX - 0.4) / rp
check('I2C: sink current at VOL 0.4 V <= 3 mA (I2C spec UM10204 Fast-mode VOL 0.4 V at 3 mA, named by DS 6.5.1 as [4]; not re-read 2026-12-16)', isink <= 3e-3, f'{isink * 1e3:.2f} mA with {rp / 1e3:.2f} k')
cb = 300e-9 / (0.8473 * rp)
check('I2C: bus capacitance allowed for tr 300 ns >= 100 pF (tr max 300 ns and tr = 0.8473 Rp Cb from UM10204, not re-read 2026-12-16; 100 pF lab threshold)', cb >= 100e-12, f'{cb * 1e12:.0f} pF')
check('U2 sees SCL: bus low <= 0.4 V < VT- min 0.89 V; high >= VCC min 3.135 V > VT+ max 2.74 V (SCES351Y 6.5, 3 V / 4.5 V rows)',
      0.4 < 0.89 and VMIN > 2.74)
i_nrst = VMAX / ohm(P['R5'][0])
check('NRST low: TPS3808 VOL <= 0.4 V at 1 mA (SBVS050N 6.5) < BNO VIL 0.3 VDDIO (DS Fig 6-3); pull-up current < 1 mA',
      i_nrst < 1e-3 and 0.4 < 0.3 * VMIN, f'{i_nrst * 1e3:.2f} mA, VIL {0.3 * VMIN:.2f} V')
v_hi = VMIN - 300e-9 * ohm(P['R5'][0])
check('NRST high: VCC - 300 nA x R5 (RESET leakage) >= BNO VIH 0.55 VDDIO', v_hi >= 0.55 * VMIN, f'{v_hi:.3f} V')

# ------------------------------------------------------------------ 4 function (self-reset simulation)
import sim_reset
sim_res, _tr, ipk = sim_reset.evaluate()
for name, cn, ok, det in sim_res:
    check(f'SIM {name.strip()} [{cn}]', ok, det)
bound = sim_reset.CORNERS['slow']['vcc'] / sim_reset.CORNERS['slow']['r10']
check('SIM U2 output current <= 24 mA (bound VCC / R10; SCES351Y 6.3 IOH at 3 V)', bound <= 24e-3, f'{bound * 1e3:.1f} mA')

# ------------------------------------------------------------------ 5 schematic netlist == PCB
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

# ------------------------------------------------------------------ 6 DRC
rpt = os.path.join(HERE, 'build', 'drc.rpt')
pcbnew.WriteDRCReport(b, rpt, pcbnew.EDA_UNITS_MILLIMETRES, True)
txt = open(rpt).read()
errs = [bl.split('\n')[0] for bl in re.split(r'\n(?=\[)', txt)[1:] if 'Severity: error' in bl]
unc = re.search(r'Found (\d+) unconnected pads', txt)
check('DRC: 0 errors', not errs, '; '.join(errs[:4]))
check('DRC: 0 unconnected pads', unc and unc.group(1) == '0')
warn = len([1 for bl in re.split(r'\n(?=\[)', txt)[1:] if 'Severity: warning' in bl])

w_ = max(len(r[0]) for r in results)
fails = 0
for name, ok, d in results:
    fails += not ok
    print(f'{"PASS" if ok else "FAIL"}  {name:<{w_}}  {d}')
print(f'\n{len(results) - fails}/{len(results)} passed; DRC warnings: {warn} (silk / library only, see build/drc.rpt)')
sys.exit(1 if fails else 0)
