"""The participant chosen in step 2 stays chosen (static/app.js saveWho and its storage listener; user, 2026-12-14:
"participant keep on changing to wrong one"). P1-P6 in tests/participant_keep_check.js run in a browser against the
simulator when Node.js with Playwright is installed; S1-S2 check the source."""
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = os.path.dirname(HERE)


def read(name):
    with open(os.path.join(HOST, "static", name), encoding="utf-8") as f:
        return f.read()


def has_playwright():
    if shutil.which("node") is None:
        return False
    return subprocess.run(["node", "-e", "require('playwright')"], cwd=HERE, capture_output=True).returncode == 0


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ParticipantKeepSource(unittest.TestCase):
    def test_s1_status_update_does_not_write_the_choice(self):
        js = read("app.js")
        body = re.search(r"function updateWho\(\) \{(.*?)\n  \}", js, re.S).group(1)
        self.assertFalse('LS.set("subject"' in body or 'LS.set("date"' in body, "updateWho writes wl.subject / wl.date")

    def test_s2_other_tabs_choice_is_taken_over(self):
        js = read("app.js")
        self.assertTrue(re.search(r'addEventListener\("storage".{0,120}wl\.subject', js, re.S), "no storage listener for wl.subject")


@unittest.skipUnless(has_playwright(), "Node.js with Playwright not installed")
class ParticipantKeepBrowser(unittest.TestCase):
    def test_p_checks(self):
        port, sim = free_port(), free_port()
        data = tempfile.mkdtemp(prefix="pkeep_")
        srv = subprocess.Popen([sys.executable, os.path.join(HOST, "server.py"), "--sim", "--no-browser",
                                "--port", str(port), "--sim-port", str(sim), "--data", data],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            url = f"http://127.0.0.1:{port}/"
            for _ in range(60):
                try:
                    urllib.request.urlopen(url + "api/participants", timeout=1).read()
                    break
                except OSError:
                    time.sleep(0.25)
            r = subprocess.run(["node", os.path.join(HERE, "participant_keep_check.js"), url],
                               cwd=HERE, capture_output=True, text=True, timeout=120)
            print(r.stdout)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(r.stdout.count("PASS"), 6)
        finally:
            srv.terminate()
            srv.wait(10)
            shutil.rmtree(data, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
