// Firmware 2.9, bno085.cpp on the PC (g++) against a simulated I2C bus: how often the firmware reads an empty header
// while waiting for the next quaternion, and how late it reads each one. Run by host/tests/test_fw_bno085_poll.py.
//
// The simulated BNO085 makes a game rotation vector report at exact multiples of its own interval (which need not be
// the interval the firmware asked for: the BNO085 picks its own rate), queues it until it is read, and remembers
// when each one was made, so the delay from "made" to "read" is known. Firmware 2.8 in this simulation (2026-12-15):
// 5.5 / 7.1 / 8.8 / 0.6 empty header reads per quaternion at 9 / 10 / 11 / 6 ms.
#include <Arduino.h>
#include <Wire.h>
#include <deque>
#include <vector>
#include "bno085.h"

uint32_t fakeNowUs = 1000;
int rstPulses = 0;
void digitalWrite(int, int) {}

struct SimImu {
  bool enabled = false; uint32_t interval = 10000, next = 0;
  std::deque<std::vector<uint8_t>> q; std::deque<uint32_t> made;
  uint64_t produced = 0, readN = 0, lagSum = 0; uint32_t lagMax = 0;
  void restart() { enabled = false; q.clear(); made.clear();
    q.push_back({24, 0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19});
    q.push_back({5, 0, 1, 0, 1}); made.push_back(0); made.push_back(0); }
  void write(const std::vector<uint8_t>& p) {
    if (p.size() < 5) return;
    if (p[2] == 1 && p[4] == 1) restart();
    if (p[2] == 2 && p[4] == 0xFD && p[5] == 0x08) { enabled = true; next = fakeNowUs + interval; }
  }
  void fill() {
    while (enabled && (int32_t)(fakeNowUs - next) >= 0) {
      q.push_back({21, 0, 3, 0, 0xFB, 0, 0, 0, 0, 0x08, 0, 3, 0, 0, 0, 0, 0, 0, 0, 0, 0x40});
      made.push_back(next); produced++; next += interval;
    }
  }
  std::vector<uint8_t> read(int n) {
    fill();
    std::vector<uint8_t> out(n, 0);
    if (q.empty()) return out;
    auto& p = q.front();
    for (int i = 0; i < n && i < (int)p.size(); i++) out[i] = p[i];
    if (n >= (int)p.size()) {
      if (p[2] == 3) { uint32_t lag = fakeNowUs - made.front(); readN++; lagSum += lag; if (lag > lagMax) lagMax = lag; }
      q.pop_front(); made.pop_front();
    }
    return out;
  }
};

static uint8_t muxReg = 0;
static SimImu sim;
uint8_t TwoWire::endTransmission() {
  if (txAddr == 0x70) { if (!tx.empty()) muxReg = tx[0]; return 0; }
  if (txAddr == 0x4A && (muxReg & 1)) { sim.write(tx); return 0; }
  return 2;
}
uint8_t TwoWire::requestFrom(uint8_t addr, uint8_t n) {
  rx.clear(); rp = 0;
  fakeNowUs += 23 * (n + 1);              // 400 kHz: 9 clocks = 22.5 us per byte, address byte included
  if (addr == 0x70) { rx.assign(1, muxReg); return 1; }
  if (addr == 0x4A && (muxReg & 1)) { rx = sim.read(n); return n; }
  return 0;
}

static TwoWire wire;
static int fails = 0;
static void check(bool ok, const char* what) { printf("%s  %s\n", ok ? "ok  " : "FAIL", what); if (!ok) fails++; }
static void run(Bno085& m, uint32_t us) { for (uint32_t t = 0; t < us; t += 50) { fakeNowUs += 50; m.step(micros()); } }

int main() {
  const uint32_t intervals[] = {9000, 10000, 11000, 6000};
  for (uint32_t iv : intervals) {
    I2cBus bus{&wire, "A", {}, 400000, 100000};
    Bno085 imu("T1", &bus, 0, -1, -1);
    fakeNowUs += 5000000; muxReg = 0; sim = SimImu(); sim.interval = iv; sim.restart();
    bus.mux.w = &wire; bus.mux.begin();
    Bno085::reportUs = 9000;               // what the firmware asks for (REPORT_US); the IMU keeps its own interval
    imu.begin(micros(), 1000);
    run(imu, 1000000);                     // start-up and settling
    uint64_t p0 = sim.produced, r0 = sim.readN, l0 = sim.lagSum; uint32_t e0 = imu.emptyPolls; sim.lagMax = 0;
    run(imu, 3000000);
    uint64_t made = sim.produced - p0, got = sim.readN - r0;
    double perRep = got ? (double)(imu.emptyPolls - e0) / got : 99, lag = got ? (double)(sim.lagSum - l0) / got : 1e9;
    printf("interval %5u us: %llu made, %llu read, %.2f empty reads per quaternion, delay mean %.0f us, max %u us, estimate %u us\n",
           iv, (unsigned long long)made, (unsigned long long)got, perRep, lag, sim.lagMax, imu.gapEstUs);
    char what[120];
    snprintf(what, sizeof what, "P1 interval %u us: at least 99 %% of the quaternions read", iv);
    check(got * 100 >= made * 99 && imu.ok(), what);
    // the delay includes the read itself (~0.6 ms for header + packet at 400 kHz). Firmware 2.8 in this same simulation
    // (2026-12-15): mean 912-915 us, max 1220 us at every interval; 2.9 may add at most ~0.15 ms on the mean
    snprintf(what, sizeof what, "P2 interval %u us: mean delay under 1070 us, max under 1300 us", iv);
    check(lag < 1070 && sim.lagMax < 1300, what);
    snprintf(what, sizeof what, "P3 interval %u us: at most 3 empty header reads per quaternion", iv);
    check(perRep <= 3.0, what);
  }
  printf(fails ? "%d FAILED\n" : "all passed\n", fails);
  return fails ? 1 : 0;
}
