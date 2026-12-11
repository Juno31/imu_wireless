"""SD repair at the Teensy's start (sd_log.h repairFiles, firmware 2.8), compiled on the PC against a card in memory.
Why: up to firmware 2.7 every start read every file on the card (44.6 s of silence with 368 files, measured
2026-12-11); now one byte per file shows whether it needs the repair (a closed file ends with a line feed).
Skipped when no g++ is installed."""
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SDLOG = os.path.join(HERE, "..", "..", "firmware", "teensy_imu_wifi", "sd_log.h")


@unittest.skipUnless(shutil.which("g++"), "no g++")
class FwSdRepair(unittest.TestCase):
    def test_repair(self):
        with open(SDLOG, encoding="utf-8") as f:
            src = f.read()
        a = src.index("// ---- repair after a power cut")
        b = src.index("void armTrial(")
        tmp = tempfile.mkdtemp(prefix="fwsd_")
        try:
            with open(os.path.join(tmp, "sd_region.inc"), "w", encoding="utf-8") as f:
                f.write(src[a:b])
            shutil.copy(os.path.join(HERE, "fw", "sd_repair_check.cpp"), tmp)
            exe = os.path.join(tmp, "check")
            subprocess.run(["g++", "-std=c++17", "-Wall", "-o", exe, os.path.join(tmp, "sd_repair_check.cpp")],
                           check=True, capture_output=True, text=True)
            r = subprocess.run([exe], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("all passed", r.stdout)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
