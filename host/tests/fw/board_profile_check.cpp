// Firmware 2.10: board profiles (board_profile.h) on the PC. What is checked: the "adafruit" profile is exactly the
// wiring every firmware before 2.10 had built in (teensy_imu_wifi.ino at main 4a9dd0b), the "sparkfun" profile has
// bus A on Wire2 24/25 and bus B on Wire1 16/17 with no optional wires, and the choice by serial number.
#include <cstdio>
#include <cstring>
#include "Wire.h"
uint8_t TwoWire::endTransmission() { return 0; }
uint8_t TwoWire::requestFrom(uint8_t, uint8_t) { return 0; }
TwoWire Wire, Wire1, Wire2;
#include "board_profile.h"

static int fails = 0;
static void check(bool ok, const char* what) { printf("%s  %s\n", ok ? "ok  " : "FAIL", what); if (!ok) fails++; }
template <class T, size_t N> static bool same(const T (&a)[N], std::initializer_list<int> b) {
  size_t i = 0; for (int v : b) { if (i >= N || a[i] != v) return false; i++; } return i == N;
}

int main() {
  const BoardProfile& a = BOARD_PROFILES[0];
  const BoardProfile& s = BOARD_PROFILES[1];
  check(!strcmp(a.name, "adafruit") && !strcmp(s.name, "sparkfun"), "profile names");
  // adafruit = the wiring built into firmware 2.9 and older
  check(a.wire[0] == &Wire1 && a.wire[1] == &Wire, "adafruit: bus A Wire1, bus B Wire");
  check(same(a.sda, {17, 18}) && same(a.scl, {16, 19}), "adafruit: SDA 17/18, SCL 16/19");
  check(same(a.imuRst, {2, 3, 4, 5, 6, 9}), "adafruit: IMU RST 2 3 4 5 6 9");
  check(same(a.muxRst, {20, 21}) && same(a.busPwr, {22, 23}) && same(a.vmon, {14, 15}), "adafruit: mux RST 20 21, power 22 23, vmon 14 15");
  // sparkfun perfboard
  check(s.wire[0] == &Wire2 && s.wire[1] == &Wire1, "sparkfun: bus A Wire2, bus B Wire1");
  check(same(s.sda, {25, 17}) && same(s.scl, {24, 16}), "sparkfun: SDA 25/17, SCL 24/16 (Teensy 4.1 SDA2 25, SCL2 24, SDA1 17, SCL1 16)");
  check(same(s.imuRst, {-1, -1, -1, -1, -1, -1}) && same(s.muxRst, {-1, -1}) && same(s.busPwr, {-1, -1}) && same(s.vmon, {-1, -1}),
        "sparkfun: no optional wires");
  const char* by = "";
#if BOARD_PROFILE == 2
  check(&pickBoard(21570640, by) == &s && !strcmp(by, "forced"), "forced: serial 21570640 -> sparkfun");
  check(&pickBoard(0, by) == &s && !strcmp(by, "forced"), "forced: no serial -> sparkfun");
#else
  // choice by serial number
  check(&pickBoard(21155840, by) == &s && !strcmp(by, "serial"), "serial 21155840 -> sparkfun");
  check(&pickBoard(21570640, by) == &a && !strcmp(by, "serial"), "serial 21570640 -> adafruit");
  check(&pickBoard(12345670, by) == &a && !strcmp(by, "unknown"), "unknown serial -> adafruit");
  check(&pickBoard(0, by) == &a && !strcmp(by, "unknown"), "no serial -> adafruit");
#endif
  check(teensySerial() == 0, "teensySerial() off the Teensy = 0");
  if (fails) { printf("%d failed\n", fails); return 1; }
  printf("all passed\n");
  return 0;
}
