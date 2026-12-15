"""Design data of the BNO085 STEMMA QT board: parts, footprints, nets and placement (one table for schematic and PCB).

Sources for every connection (see README.md for the full list):
  [DS]  CEVA BNO08X data sheet 1000-3927 v1.17 (2023): pin list Figure 1-6 (section 1.2.1), crystal Figure 1-7,
        I2C connection Figure 1-11 and its notes (section 1.2.2), operating conditions Figure 6-2, startup timing
        6.5.3 / Figure 6-9 (tnrst >= 10 ns, t1 90 ms), land pattern Figure 7-2. Checked against the older BNO080 data
        sheet rev 1.3 (2017), which has the same connections.
  [MG]  CEVA BNO080/BNO085 Migration Guide rev 1.6: BNO085 = BNO080 pinout, "32.768 kHz crystal is required ...
        50 ppm tolerance and 22 pF capacitor loading".
  [AF]  Adafruit 4754 (BNO085 STEMMA QT) Eagle files in hardware/dimension/adafruit_bno085/ (CC BY-SA 3.0): outline,
        holes, chip and STEMMA QT socket positions, STEMMA QT pin order (1 GND, 2 V+, 3 SDA, 4 SCL).
  [TPS] TI TPS3808 data sheet SBVS050N: pins (Table 5-1), VIT 0.405 V (G01), RESET delay CT open 12/20/28 ms,
        RESET pull-up 10 k to 1 M, MR internal 90 k pull-up, ISENSE +-25 nA.
  [G17] TI SN74LVC1G17 data sheet SCES351Y: DBV pins (1 NC, 2 A, 3 GND, 4 Y, 5 VCC), CI 4.5 pF, VT+ 1.48-1.92 V at 3 V.
  [D]   Diodes Inc. 1N4148W data sheet DS30086: IR <= 25 nA at 20 V, 25 C.
"""
KL = '/usr/share/kicad/footprints'
LOCAL = 'bno085_qt'          # project footprint library (bno085_qt.pretty)

# board: same outline, holes, chip and socket position as Adafruit 4754, so the IMU housing (hardware/imu_housing) fits.
BRD_W, BRD_H, CORNER_R = 25.4, 22.86, 2.54
HOLES = [(2.54, 2.54), (22.86, 2.54), (2.54, 20.32), (22.86, 20.32)]

# ref: (value, symbol lib:name, footprint lib:name, MPN, {pad: net}, (x, y, rot, side))
# Coordinates in mm from the board's top-left corner (KiCad: y down). side F = top, B = bottom.
P = {
    'U1': ('BNO085', 'local:BNO085', f'{LOCAL}:CEVA_BNO08x_LGA-28_5.2x3.8mm_P0.5mm', 'CEVA BNO085', {
        '2': 'GND', '3': '+3V3', '4': 'BOOTN', '5': 'GND', '6': 'GND', '9': 'CAP', '10': 'GND', '11': 'NRST',
        '14': 'INT', '15': 'ENV_SCL', '16': 'ENV_SDA', '17': 'SA0', '18': 'CSN', '19': 'SCL', '20': 'SDA', '25': 'GND',
        '26': 'XOUT', '27': 'XIN', '28': '+3V3'}, (12.7, 10.6045, 0, 'F')),
    'J1': ('STEMMA QT', 'Connector_Generic_MountingPin:Conn_01x04_MountingPin',
           'Connector_JST:JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal', 'JST SM04B-SRSS-TB',
           {'1': 'GND', '2': '+3V3', '3': 'SDA', '4': 'SCL', 'MP': 'GND'}, (22.346, 11.43, 90, 'F')),   # KiCad origin 0.514 mm inboard of Adafruit's: same pad positions
    # supply decoupling [DS Fig 1-11: C1, C2 0.1 uF on VDD / VDDIO]; C6 bulk at the socket (Adafruit uses 10 uF)
    'C1': ('100nF', 'Device:C', 'Capacitor_SMD:C_0402_1005Metric', 'X7R 16 V 0402', {'1': '+3V3', '2': 'GND'}, (9.3, 7.9, 90, 'F')),
    'C2': ('100nF', 'Device:C', 'Capacitor_SMD:C_0402_1005Metric', 'X7R 16 V 0402', {'1': '+3V3', '2': 'GND'}, (8.9, 10.35, 180, 'F')),
    'C6': ('10uF', 'Device:C', 'Capacitor_SMD:C_0603_1608Metric', 'X5R 10 V 0603', {'1': '+3V3', '2': 'GND'}, (20.6, 6.3, 0, 'F')),
    # CAP pin: 100 nF to GND [DS Fig 1-6 pin 9]
    'C3': ('100nF', 'Device:C', 'Capacitor_SMD:C_0402_1005Metric', 'X7R 16 V 0402', {'1': 'CAP', '2': 'GND'}, (11.9, 13.75, 90, 'F')),
    # 32.768 kHz crystal across pins 26/27 with 22 pF to GND [DS Fig 1-7, Fig 1-11; MG 2.1]
    'Y1': ('32.768kHz', 'Device:Crystal', 'Crystal:Crystal_SMD_3215-2Pin_3.2x1.5mm', 'Epson FC-135 32.768 kHz CL 12.5 pF',
           {'1': 'XIN', '2': 'XOUT'}, (12.2, 6.3, 0, 'F')),
    'C4': ('22pF', 'Device:C', 'Capacitor_SMD:C_0402_1005Metric', 'C0G 50 V 0402', {'1': 'XIN', '2': 'GND'}, (10.0, 4.1, 90, 'F')),
    'C5': ('22pF', 'Device:C', 'Capacitor_SMD:C_0402_1005Metric', 'C0G 50 V 0402', {'1': 'XOUT', '2': 'GND'}, (14.4, 4.1, 90, 'F')),
    # host I2C pull-ups [DS note 7: typ 2-4 k]; 4.7 k here || 10 k on the Adafruit mux channel = 3.2 k
    'R1': ('4.7k', 'Device:R', 'Resistor_SMD:R_0402_1005Metric', '1 % 0402', {'1': '+3V3', '2': 'SCL'}, (17.4, 7.4, 90, 'F')),
    'R2': ('4.7k', 'Device:R', 'Resistor_SMD:R_0402_1005Metric', '1 % 0402', {'1': '+3V3', '2': 'SDA'}, (16.3, 7.4, 90, 'F')),
    # BOOTN 10 k pull-up [DS note 4]
    'R3': ('10k', 'Device:R', 'Resistor_SMD:R_0402_1005Metric', '1 % 0402', {'1': '+3V3', '2': 'BOOTN'}, (8.6, 11.7, 0, 'F')),
    # SA0 10 k pull-down = address 0x4A (Adafruit default); bridge JP1 for 0x4B [DS Fig 1-12]
    'R4': ('10k', 'Device:R', 'Resistor_SMD:R_0402_1005Metric', '1 % 0402', {'1': 'SA0', '2': 'GND'}, (16.8, 13.45, 0, 'F')),
    'JP1': ('0x4B', 'Jumper:SolderJumper_2_Open', 'Jumper:SolderJumper-2_P1.3mm_Open_RoundedPad1.0x1.5mm', '-',
            {'1': 'SA0', '2': '+3V3'}, (18.8, 20.3, 0, 'F')),
    # NRST pull-up (TPS3808 RESET is open drain, 10 k to 1 M [TPS Table 5-1])
    'R5': ('10k', 'Device:R', 'Resistor_SMD:R_0402_1005Metric', '1 % 0402', {'1': '+3V3', '2': 'NRST'}, (13.0, 13.75, 90, 'F')),
    # secondary (environmental sensor) I2C must be pulled up even with no sensor [DS note 8]
    'R6': ('10k', 'Device:R', 'Resistor_SMD:R_0402_1005Metric', '1 % 0402', {'1': '+3V3', '2': 'ENV_SCL'}, (14.9, 13.75, 90, 'F')),
    'R7': ('10k', 'Device:R', 'Resistor_SMD:R_0402_1005Metric', '1 % 0402', {'1': '+3V3', '2': 'ENV_SDA'}, (16.8, 11.45, 0, 'F')),
    # H_CSN unused in I2C mode; held high as on Adafruit 4754 (CEVA Fig 1-11 leaves it open)
    'R8': ('10k', 'Device:R', 'Resistor_SMD:R_0402_1005Metric', '1 % 0402', {'1': '+3V3', '2': 'CSN'}, (16.8, 12.45, 0, 'F')),
    # ---- stuck-SCL self-reset: SCL held low ~1 s -> NRST pulse 12-28 ms (design choice, see README) ----
    'U2': ('74LVC1G17', '74xGxx:74LVC1G17', 'Package_TO_SOT_SMD:SOT-23-5', 'TI SN74LVC1G17DBVR',
           {'2': 'SCL', '3': 'GND', '4': 'SCLB', '5': '+3V3'}, (16.9, 16.6, 0, 'F')),
    'C7': ('100nF', 'Device:C', 'Capacitor_SMD:C_0402_1005Metric', 'X7R 16 V 0402', {'1': '+3V3', '2': 'GND'}, (20.0, 17.0, 90, 'F')),
    'D1': ('1N4148W', 'Device:D', 'Diode_SMD:D_SOD-123', 'Diodes 1N4148W-7-F', {'1': 'DK', '2': 'SCLB'}, (7.0, 16.8, 0, 'F')),
    'R10': ('1k', 'Device:R', 'Resistor_SMD:R_0402_1005Metric', '1 % 0402', {'1': 'DK', '2': 'SNS'}, (6.6, 19.4, 0, 'F')),
    'R9': ('1M', 'Device:R', 'Resistor_SMD:R_0402_1005Metric', '1 % 0402', {'1': 'SCLB', '2': 'SNS'}, (5.0, 13.8, 90, 'F')),
    'C9': ('470nF', 'Device:C', 'Capacitor_SMD:C_0603_1608Metric', 'X7R 16 V 0603', {'1': 'SNS', '2': 'GND'}, (9.4, 19.4, 0, 'F')),
    'U3': ('TPS3808G01', 'Power_Supervisor:TPS3808DBV', 'Package_TO_SOT_SMD:SOT-23-6', 'TI TPS3808G01DBVR',
           {'1': 'RST_OUT', '2': 'GND', '3': '+3V3', '5': 'SNS', '6': '+3V3'}, (12.0, 16.6, 0, 'F')),
    'C8': ('100nF', 'Device:C', 'Capacitor_SMD:C_0402_1005Metric', 'X7R 16 V 0402', {'1': '+3V3', '2': 'GND'}, (12.0, 19.4, 180, 'F')),
    # remove R11 to switch the self-reset off (NRST then only has its pull-up)
    'R11': ('0R', 'Device:R', 'Resistor_SMD:R_0402_1005Metric', '0 ohm 0402', {'1': 'RST_OUT', '2': 'NRST'}, (14.6, 19.4, 0, 'F')),
    # bottom test pads (no headers): NRST for a manual reset, INT, BOOTN (firmware update)
    'TP1': ('NRST', 'Connector:TestPoint', 'TestPoint:TestPoint_Pad_D1.0mm', '-', {'1': 'NRST'}, (9.0, 14.4, 0, 'B')),
    'TP2': ('INT', 'Connector:TestPoint', 'TestPoint:TestPoint_Pad_D1.0mm', '-', {'1': 'INT'}, (14.4, 15.2, 0, 'B')),
    'TP3': ('BOOTN', 'Connector:TestPoint', 'TestPoint:TestPoint_Pad_D1.0mm', '-', {'1': 'BOOTN'}, (7.4, 7.0, 0, 'B')),
}
NC = {'U1': ['1', '7', '8', '12', '13', '21', '22', '23', '24'], 'U2': ['1'], 'U3': ['4']}
HOLE_FP = f'{LOCAL}:MountingHole_2.5mm_Pad3.2mm'


def nets():
    n = {}
    for ref, (_, _, _, _, pins, _) in P.items():
        for pad, net in pins.items():
            n.setdefault(net, []).append((ref, pad))
    return n
