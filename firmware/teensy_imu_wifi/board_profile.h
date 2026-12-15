// Board profiles (firmware 2.10, 2026-12-15): one sketch for the two body modules in the lab. What differs between
// them is only the wiring: which Teensy I2C port each bus uses, and which optional reset / power / supply wires exist.
// The IMU and mux code is the same for both (reasons below).
//
//  "adafruit"  the first module (Teensy serial 21570640): 2 x Adafruit PCA9546A (product 5664) + 6 x Adafruit BNO085.
//              Bus A = Wire1 (16 SCL1 / 17 SDA1), bus B = Wire (19 SCL / 18 SDA). IMU RST 2 3 4 5 6 9, mux RST 20 21,
//              bus power switches 22 23, supply monitor A0 / A1 (pins 14 / 15) - the wiring of hardware/wiring.html.
//  "sparkfun"  the 50 x 70 mm perfboard module (Teensy serial 21155840, 2026-12-15): 2 x SparkFun Qwiic Mux (TCA9548A)
//              + 6 x SparkFun VR IMU Breakout BNO086, joined through 2 x Adafruit 5961 STEMMA QT breakouts.
//              Bus A = Wire2 (24 SCL2 / 25 SDA2), bus B = Wire1 (16 SCL1 / 17 SDA1). No RST wires, no bus power
//              switches, no supply-monitor wires (the user's parts list of 2026-12-15: Teensy, XIAO, 2 x 5961 only).
//              Bus A on Wire2 was seen working on that board on 2026-12-15 (test build "2.9w2": T1 T7 T12 at 100 Hz).
//
//  Why the same driver code works for the SparkFun parts:
//  - TCA9548A: same single control register as the PCA9546A (bit n = channel n), default address 0x70
//    (SparkFun_I2C_Mux_Arduino_Library.h: QWIIC_MUX_DEFAULT_ADDRESS 0x70). It has 8 channels; we use 0..3 only, and
//    the read-back check (low 4 bits) is the same.
//  - BNO086: same SH-2 protocol as the BNO085 (CEVA BNO08X datasheet covers both). The SparkFun breakout's default
//    address is 0x4B, 0x4A with the ADR jumper (SparkFun_VR_IMU_Breakout_BNO086_QWIIC docs/hardware_overview.md); the
//    driver already looks at 0x4A, then 0x4B. Each SparkFun board has its own 2.2 kOhm I2C pull-ups (same document).
//
//  Which profile runs: BOARD_PROFILE 0 (default) picks it from the Teensy's serial number, so the same build can be
//  uploaded to either Teensy and a mix-up of the two boards cannot give the wrong pins. An unknown Teensy gets the
//  "adafruit" profile (the behaviour of every firmware before 2.10). BOARD_PROFILE 1 / 2 force adafruit / sparkfun,
//  for a new Teensy: set it in the line below. "@info" reports board=<name> board_by=serial|unknown|forced sn=<serial>.
#pragma once
#include <Arduino.h>
#include <Wire.h>

#ifndef BOARD_PROFILE
#define BOARD_PROFILE 0              // 0 = by Teensy serial number, 1 = adafruit, 2 = sparkfun
#endif

struct BoardProfile {
  const char* name;
  const char* parts;                 // for the start-up line
  uint32_t serial;                   // Teensy serial number (as Teensy Loader / Windows show it), 0 = none
  TwoWire* wire[2];                  // bus A, bus B
  uint8_t sda[2], scl[2];            // the pins of those ports (bus recovery drives them directly)
  int8_t imuRst[6];                  // in IMU order T1 T7 T12 L3 L5 S2; -1 = not wired
  int8_t muxRst[2], busPwr[2], vmon[2];
};

static const BoardProfile BOARD_PROFILES[2] = {
  {"adafruit", "BNO085 on 2 x PCA9546A", 21570640, {&Wire1, &Wire}, {17, 18}, {16, 19},
   {2, 3, 4, 5, 6, 9}, {20, 21}, {22, 23}, {14, 15}},
  {"sparkfun", "BNO086 on 2 x TCA9548A", 21155840, {&Wire2, &Wire1}, {25, 17}, {24, 16},
   {-1, -1, -1, -1, -1, -1}, {-1, -1}, {-1, -1}, {-1, -1}},
};

// The number Teensyduino puts in the USB serial descriptor (cores/teensy4/usb_desc.c, usb_init_serialnumber(),
// Teensyduino 1.62.0): the low 24 bits of OCOTP MAC0, times 10 when below 10000000.
inline uint32_t teensySerial() {
#if defined(__IMXRT1062__)
  uint32_t num = HW_OCOTP_MAC0 & 0xFFFFFF;
  if (num < 10000000) num = num * 10;
  return num;
#else
  return 0;
#endif
}

// by: "serial" (found by its serial number), "unknown" (serial not in the table: adafruit), "forced" (BOARD_PROFILE)
inline const BoardProfile& pickBoard(uint32_t sn, const char*& by) {
  if (BOARD_PROFILE == 1 || BOARD_PROFILE == 2) { by = "forced"; return BOARD_PROFILES[BOARD_PROFILE - 1]; }
  for (const BoardProfile& p : BOARD_PROFILES) if (p.serial && p.serial == sn) { by = "serial"; return p; }
  by = "unknown";
  return BOARD_PROFILES[0];
}
