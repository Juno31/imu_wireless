"""Firmware 2.10 / 2.11: the board profiles (firmware/teensy_imu_wifi/board_profile.h), compiled on the PC against
the Arduino stand-ins (fw/board_profile_check.cpp). The first module's wiring must stay exactly as before; since 2.11
the perfboard module uses the same I2C pins without the optional wires; the Teensy's serial number picks the profile. A forced
profile (BOARD_PROFILE=2) is compiled too. Skipped when no g++ is installed."""
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FW = os.path.join(HERE, "..", "..", "firmware", "teensy_imu_wifi")
INO = os.path.join(FW, "teensy_imu_wifi.ino")


@unittest.skipUnless(shutil.which("g++"), "no g++")
class FwBoardProfile(unittest.TestCase):
    def run_check(self, *defs):
        tmp = tempfile.mkdtemp(prefix="fwboard_")
        try:
            exe = os.path.join(tmp, "check")
            c = subprocess.run(["g++", "-std=c++17", "-Wall", *defs, "-I", os.path.join(HERE, "fw", "arduino_stub"), "-I", FW,
                                "-o", exe, os.path.join(HERE, "fw", "board_profile_check.cpp")], capture_output=True, text=True)
            self.assertEqual(c.returncode, 0, c.stderr)
            return subprocess.run([exe], capture_output=True, text=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_profiles_and_choice(self):
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("all passed", r.stdout)

    def test_forced_profile(self):
        r = self.run_check("-DBOARD_PROFILE=2")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("forced: serial 21570640 -> perfboard", r.stdout)

    def test_sketch_takes_the_wiring_from_the_profile(self):
        s = open(INO, encoding="utf-8").read()
        self.assertIn('#include "board_profile.h"', s)
        self.assertIn("applyBoard();", s.split("void setup()")[1].split("Serial.begin")[0],
                      "applyBoard() must run before any pin or port is used")
        for old in ("{2, 3, 4, 5, 6, 9}", "= {20, 21}", "= {22, 23}", "#define VMON_A"):
            self.assertNotIn(old, s, f"wiring constant {old} is still in the sketch; it belongs in board_profile.h")
        self.assertIn("board=%s board_by=%s sn=%lu", s)


if __name__ == "__main__":
    unittest.main()
