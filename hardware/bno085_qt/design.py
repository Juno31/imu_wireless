"""Design data of the BNO085 STEMMA QT board, rev 2 (minimal): parts, footprints, nets and placement (one table for
schematic and PCB). Every part is there for a rule in a source document or for the self-reset; REASON names it, and
check_board.py fails for a part without one.

Sources (see README.md for the full list):
  [DS]  CEVA BNO08X data sheet 1000-3927 v1.17 (2023): pin list Figure 1-6 (section 1.2.1), crystal Figure 1-7 / 1-8,
        I2C connection Figure 1-11 and its notes 1-8 (section 1.2.2), operating conditions Figure 6-2, electrical
        characteristics Figure 6-3, startup timing 6.5.3, land pattern Figure 7-2.
  [AF]  Adafruit 4754 Eagle files in hardware/dimension/adafruit_bno085/ (CC BY-SA 3.0): STEMMA QT pin order
        (1 GND, 2 V+, 3 SDA, 4 SCL).
  [TPS] TI TPS3808 data sheet SBVS050N: DRV (WSON-6) pins Table 5-1, VIT 0.405 V (G01), td 12/20/28 ms (CT open),
        RESET pull-up 10 k to 1 M, MR internal 90 k pull-up, 0.1 uF at VDD, ISENSE +-25 nA.
  [G17] TI SN74LVC1G17 data sheet SCES351Y: DCK (SC70-5) pins (1 NC, 2 A, 3 GND, 4 Y, 5 VCC), 0.1 uF at VCC (10).
  [D]   Diodes Inc. 1N4148WS data sheet DS30097 rev 30-2: SOD-323, VF <= 0.855 V at 10 mA, IR <= 25 nA at 20 V.
"""
import re

KL = '/usr/share/kicad/footprints'
LOCAL = 'bno085_qt'          # project footprint library (bno085_qt.pretty)
REV = '2'

# board: smallest rectangle that holds the parts below with the lab design rules (gen_pcb.py); no mounting holes
BRD_W, BRD_H, CORNER_R = 14.4, 12.3, 1.0
HOLES = []

R0402, C0402, C0603 = 'Resistor_SMD:R_0402_1005Metric', 'Capacitor_SMD:C_0402_1005Metric', 'Capacitor_SMD:C_0603_1608Metric'

# ref: (value, symbol lib:name, footprint lib:name, MPN, {pad: net}, (x, y, rot, side))
# Coordinates in mm from the board's top-left corner (KiCad: y down). side F = top, B = bottom.
P = {
    'U1': ('BNO085', 'local:BNO085', f'{LOCAL}:CEVA_BNO08x_LGA-28_5.2x3.8mm_P0.5mm', 'CEVA BNO085', {
        '2': 'GND', '3': '+3V3', '4': 'BOOTN', '5': 'GND', '6': 'GND', '9': 'CAP', '10': 'GND', '11': 'NRST',
        '15': 'ENV_SCL', '16': 'ENV_SDA', '17': 'GND', '19': 'SCL', '20': 'SDA', '25': 'GND',
        '26': 'XOUT', '27': 'XIN', '28': '+3V3'}, (5.2, 5.0, 0, 'F')),
    'J1': ('STEMMA QT', 'Connector_Generic_MountingPin:Conn_01x04_MountingPin',
           'Connector_JST:JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal', 'JST SM04B-SRSS-TB',
           {'1': 'GND', '2': '+3V3', '3': 'SDA', '4': 'SCL', 'MP': 'GND'}, (BRD_W - 3.054, 5.6, 90, 'F')),
    'C1': ('100nF', 'Device:C', C0402, 'X7R 16 V 0402', {'1': '+3V3', '2': 'GND'}, (1.82, 3.95, 90, 'F')),
    'C2': ('100nF', 'Device:C', C0402, 'X7R 16 V 0402', {'1': '+3V3', '2': 'GND'}, (0.8, 3.5, 90, 'F')),
    'C3': ('100nF', 'Device:C', C0402, 'X7R 16 V 0402', {'1': 'CAP', '2': 'GND'}, (3.6, 7.9, 0, 'F')),
    'Y1': ('32.768kHz', 'Device:Crystal', 'Crystal:Crystal_SMD_3215-2Pin_3.2x1.5mm', 'Epson FC-135 32.768 kHz CL 12.5 pF',
           {'1': 'XIN', '2': 'XOUT'}, (4.35, 1.4, 180, 'F')),
    'C4': ('22pF', 'Device:C', C0402, 'C0G 50 V 0402', {'1': 'XIN', '2': 'GND'}, (1.85, 1.45, 90, 'F')),
    'C5': ('22pF', 'Device:C', C0402, 'C0G 50 V 0402', {'1': 'XOUT', '2': 'GND'}, (7.2, 1.45, 90, 'F')),
    'R1': ('4.7k', 'Device:R', R0402, '1 % 0402', {'1': '+3V3', '2': 'SCL'}, (9.6, 0.85, 180, 'F')),
    'R2': ('4.7k', 'Device:R', R0402, '1 % 0402', {'1': '+3V3', '2': 'SDA'}, (11.6, 0.85, 0, 'F')),
    'R3': ('10k', 'Device:R', R0402, '1 % 0402', {'1': '+3V3', '2': 'BOOTN'}, (1.82, 5.9, 90, 'F')),
    'R5': ('10k', 'Device:R', R0402, '1 % 0402', {'1': '+3V3', '2': 'NRST'}, (0.8, 7.5, 90, 'F')),
    'R6': ('10k', 'Device:R', R0402, '1 % 0402', {'1': '+3V3', '2': 'ENV_SCL'}, (5.8, 7.7, 0, 'F')),
    'R7': ('10k', 'Device:R', R0402, '1 % 0402', {'1': '+3V3', '2': 'ENV_SDA'}, (7.55, 8.35, 90, 'F')),
    'U2': ('74LVC1G17', '74xGxx:74LVC1G17', 'Package_TO_SOT_SMD:SOT-353_SC-70-5', 'TI SN74LVC1G17DCKR',
           {'2': 'SCL', '3': 'GND', '4': 'SCLB', '5': '+3V3'}, (5.65, 10.0, 90, 'F')),
    'C7': ('100nF', 'Device:C', C0402, 'X7R 16 V 0402', {'1': '+3V3', '2': 'GND'}, (7.55, 11.1, 90, 'F')),
    'D1': ('1N4148WS', 'Device:D', 'Diode_SMD:D_SOD-323', 'Diodes 1N4148WS-7-F', {'1': 'DK', '2': 'SCLB'}, (9.8, 10.9, 0, 'F')),
    'R10': ('150', 'Device:R', R0402, '1 % 0402', {'1': 'DK', '2': 'SNS'}, (12.5, 11.1, 0, 'F')),
    'R9': ('5.1M', 'Device:R', R0402, '1 % 0402', {'1': 'SCLB', '2': 'SNS'}, (12.5, 10.05, 0, 'F')),
    'C9': ('100nF', 'Device:C', C0402, 'X7R 16 V 0402', {'1': 'SNS', '2': 'GND'}, (1.82, 7.85, 90, 'F')),
    'U3': ('TPS3808G01', 'local:TPS3808DRV', 'Package_SON:WSON-6-1EP_2x2mm_P0.65mm_EP1x1.6mm', 'TI TPS3808G01DRVR',
           {'1': '+3V3', '2': 'SNS', '5': 'GND', '6': 'NRST', '7': 'GND'}, (2.75, 10.15, 270, 'F')),
    'C8': ('100nF', 'Device:C', C0402, 'X7R 16 V 0402', {'1': '+3V3', '2': 'GND'}, (0.8, 10.0, 270, 'F')),
    'TP1': ('NRST', 'Connector:TestPoint', 'TestPoint:TestPoint_Pad_D1.0mm', '-', {'1': 'NRST'}, (5.2, 5.0, 0, 'B')),
}
# no-connect pins: BNO085 reserved pins [DS Fig 1-6], H_INTN 14 (no host wire), H_CSN 18 (I2C mode: open as Fig 1-11);
# U2 pin 1 NC [G17]; U3 CT 3 open = 20 ms, MR 4 open (internal 90 k pull-up) [TPS]
NC = {'U1': ['1', '7', '8', '12', '13', '14', '18', '21', '22', '23', '24'], 'U2': ['1'], 'U3': ['3', '4']}
HOLE_FP = f'{LOCAL}:MountingHole_2.5mm_Pad3.2mm'

REASON = {
    'U1': 'the sensor', 'J1': 'STEMMA QT socket to the mux channel (only connection) [AF]',
    'C1': '0.1 uF at VDD (pin 3) [DS Fig 1-11]', 'C2': '0.1 uF at VDDIO (pin 28) [DS Fig 1-11]',
    'C3': '100 nF on CAP (pin 9) [DS Fig 1-6]',
    'Y1': '32.768 kHz crystal: Fig 6-14 performance is given only with crystal / external clock [DS 1.2.1, 6.7]',
    'C4': '22 pF crystal load XIN [DS Fig 1-11]', 'C5': '22 pF crystal load XOUT [DS Fig 1-11]',
    'R1': 'host SCL pull-up, typ 2-4 k with the mux 10 k [DS note 7]', 'R2': 'host SDA pull-up [DS note 7]',
    'R3': 'BOOTN 10 k pull-up [DS note 4]', 'R6': 'ENV_SCL pull-up [DS note 8]', 'R7': 'ENV_SDA pull-up [DS note 8]',
    'R5': 'NRST pull-up: TPS3808 RESET is open drain, 10 k - 1 M [TPS Table 5-1]',
    'U2': 'self-reset: Schmitt buffer, keeps the RC off the SCL line', 'C7': '0.1 uF at U2 VCC [G17 10]',
    'D1': 'self-reset: SCL high recharges SNS fast', 'R10': 'self-reset: limits the recharge current',
    'R9': 'self-reset: discharge, sets the ~1 s trip with C9', 'C9': 'self-reset: timing capacitor (also the SENSE bypass [TPS 7.3.1])',
    'U3': 'self-reset: TPS3808 supervisor drives NRST', 'C8': '0.1 uF at U3 VDD [TPS Table 5-1]',
    'TP1': 'NRST test pad (bare copper): probe the reset, or a firmware reset wire later',
}


def nets():
    n = {}
    for ref, (_, _, _, _, pins, _) in P.items():
        for pad, net in pins.items():
            n.setdefault(net, []).append((ref, pad))
    return n


def ohm_of(ref):
    m = re.match(r'([\d.]+)([kM]?)', P[ref][0])
    return float(m.group(1)) * {'': 1, 'k': 1e3, 'M': 1e6}[m.group(2)]


def farad_of(ref):
    m = re.match(r'([\d.]+)([pnu])F', P[ref][0])
    return round(float(m.group(1)) * {'p': 1e-12, 'n': 1e-9, 'u': 1e-6}[m.group(2)], 15)
