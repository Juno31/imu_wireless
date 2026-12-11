"""The bridge is linked but the Teensy sends nothing (2026-12-11: 44.6 s after every Teensy start with firmware 2.6
and 368 files on the SD card; the GUI showed only 0 Hz, and a connect in that time looked like a failed connect).

  S1  packets come (the bridge's "rx" count rises): status "teensy_silent_s" is None, nothing is logged
  S2  the count stands still for TEENSY_SILENT_S: "teensy_silent_s" gives the seconds, one warning is logged (once)
  S3  the count rises again: None again, and the log says after how many seconds the Teensy sent again
  S4  a new connect starts the watch again (no silence left over from the link before)
  S5  "USB" to a port with Espressif's USB id (the dongle, a bridge) is refused with the reason; a Teensy port and
      an unknown port are not
  S6  server start with "usb" remembered for an Espressif port (juno, 2026-12-11: the server ended with that
      ValueError): it is opened as the dongle and remembered so; any other failure of the reconnect is logged and
      auto_connect() returns instead of raising

    python -m unittest host.tests.test_teensy_silent -v        (from the top folder)
"""
import os
import shutil
import sys
import tempfile
import unittest

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)

import server  # noqa: E402


class TeensySilent(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="silent_test_")
        self._settings = server.SETTINGS_FILE
        server.SETTINGS_FILE = os.path.join(self.tmp, "settings.json")
        self.app = server.App(os.path.join(self.tmp, "data"))
        self.app.link.connected = True
        self.app.link.kind, self.app.link.addr = "dongle", "COM3"
        self.opened = []
        self.app.link.connect = lambda kind, addr: self.opened.append((kind, addr))
        self._ports = server.linkmod.list_ports

    def tearDown(self):
        server.linkmod.list_ports = self._ports
        self.app.emg.shutdown()
        self.app.gopro.shutdown()
        server.SETTINGS_FILE = self._settings
        shutil.rmtree(self.tmp, ignore_errors=True)

    def bridge(self, rx):
        self.app._on_bridge(f"@bridge name=IMU-WIFI-T ver=1.2 rx={rx} bad=0 up_s=9 now=1 via=now")

    def logs(self, word):
        return [d["text"] for _, d in self.app.logbuf if word in d["text"]]

    def age(self, s):                     # as if the count had last changed s seconds ago
        self.app.teensy_rx[1] -= s

    def test_s1_s2_s3(self):
        for rx in (100, 205, 310):
            self.bridge(rx)
        self.assertIsNone(self.app.status()["teensy_silent_s"])
        self.assertEqual(self.logs("sends it nothing"), [])
        self.age(server.TEENSY_SILENT_S - 1.0)
        self.bridge(310)
        self.assertIsNone(self.app.status()["teensy_silent_s"])                  # not yet
        self.age(1.5)
        self.bridge(310)
        s = self.app.status()["teensy_silent_s"]
        self.assertIsNotNone(s)
        self.assertGreaterEqual(s, server.TEENSY_SILENT_S)
        self.age(40)
        self.bridge(310)
        self.app._on_bridge("@dongle name=IMU-DONGLE-T link=1 peer=IMU-WIFI-T ch=6 rssi=-30 rx_s=5 lost=0")
        self.assertGreaterEqual(self.app.status()["teensy_silent_s"], 40)
        self.assertEqual(len(self.logs("sends it nothing")), 1)                  # said once
        self.bridge(425)
        self.assertIsNone(self.app.status()["teensy_silent_s"])
        back = self.logs("the Teensy sends again")
        self.assertEqual(len(back), 1)
        self.assertRegex(back[0], r"after 4\d s")

    def test_s4_new_connect(self):
        self.bridge(7)
        self.age(60)
        self.bridge(7)
        self.assertIsNotNone(self.app.status()["teensy_silent_s"])
        server.linkmod.list_ports = lambda: []
        self.app.connect("dongle", "COM3", remember=False)
        self.assertIsNone(self.app.status()["teensy_silent_s"])
        self.bridge(7)                                                           # the first status of the new link
        self.assertIsNone(self.app.status()["teensy_silent_s"])

    def test_s5_usb_to_an_espressif_port(self):
        server.linkmod.list_ports = lambda: [{"port": "COM5", "desc": "", "teensy": True, "esp": False},
                                            {"port": "COM3", "desc": "", "teensy": False, "esp": True}]
        with self.assertRaises(ValueError) as e:
            self.app.connect("usb", "COM3", remember=False)
        self.assertIn("Connect dongle", str(e.exception))
        self.assertEqual(self.opened, [])
        self.app.connect("usb", "COM5", remember=False)
        self.app.connect("usb", "COM9", remember=False)                          # not listed (not plugged in yet)
        self.app.connect("dongle", "COM3", remember=False)
        self.assertEqual(self.opened, [("usb", "COM5"), ("usb", "COM9"), ("dongle", "COM3")])

    def test_s6_auto_connect_never_raises(self):
        server.linkmod.list_ports = lambda: [{"port": "COM3", "desc": "", "teensy": False, "esp": True}]
        self.app.link.connected = False
        self.app.settings.update(auto_connect=True, last_kind="usb", last_addr="COM3")
        self.app.auto_connect()
        self.assertEqual(self.opened, [("dongle", "COM3")])
        self.assertEqual((self.app.settings["last_kind"], self.app.settings["last_addr"]), ("dongle", "COM3"))
        self.assertEqual(server.load_settings()["last_kind"], "dongle")

        def broken(kind, addr):
            raise OSError("port busy")
        self.app.link.connect = broken
        self.app.auto_connect()                                                  # logged, not raised
        self.assertTrue(self.logs("could not reconnect"))
        server.linkmod.list_ports = lambda: [{"port": "COM5", "desc": "", "teensy": True, "esp": False}]
        self.app.link.connect = lambda kind, addr: self.opened.append((kind, addr))
        self.app.settings.update(last_kind="usb", last_addr="COM3")             # the port is gone: the Teensy's
        self.app.auto_connect()
        self.assertEqual(self.opened[-1], ("usb", "COM5"))


if __name__ == "__main__":
    unittest.main()
