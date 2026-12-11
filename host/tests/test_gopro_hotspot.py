"""GoPros on this PC's Windows mobile hotspot: hotspot.py, and the automatic part of the WiFi (COHN) setup in gopro.py.
Simulated hotspot (hotspot.SimHotspot) and cameras (sim_gopro.py). Pass criteria, written before the implementation
(2026-12-11, user: "save the mobile hotspot network name and WiFi key (00000000) automatically at first start,
rescan, connect if they are not connected through bluetooth"):

  H1  hotspot.parse reads the JSON of hotspot.ps1 (UTF-8, BOM, Korean name) and never raises; hotspot.public and the
      page never carry the key
  H2  first start (no network saved): the hotspot's name and key are saved as the cameras' network (settings.json),
      the key from Windows, or 00000000 when Windows does not give it; the hotspot is turned on when off and its
      power saving switched off; neither the key nor the cameras' secrets reach /api/state
  H3  a network typed by hand is kept: the hotspot does not replace it and is not turned on; "Use hotspot" brings
      it back
  H4  Connect automatically: cameras found over Bluetooth that are not reachable over WiFi are joined with the saved
      network and key, with no button pressed; a camera whose address changed is found again at its new address;
      cameras that answer over WiFi get no Bluetooth call
  H5  no Bluetooth work during a recording, nor with Connect automatically off, nor after Disconnect
  H6  the hand-started setup with an empty key uses the saved key; a key that worked is saved
  H7  (added 2026-12-11 after the real run: cameras rejoined the hotspot at new addresses while Bluetooth to them
      failed) a set-up camera that does not answer is found at its new address by its MAC in the PC's neighbour
      table, without Bluetooth; "does not see the network" is logged once per camera, not once per try, and that
      camera is retried after 5 min instead of every minute

    python -m unittest host.tests.test_gopro_hotspot        (from the top folder; standard library only)
"""
import json
import os
import sys
import time
import unittest

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import hotspot  # noqa: E402
import sim_gopro  # noqa: E402
import test_gopro as tg  # noqa: E402
from test_gopro import wait_for  # noqa: E402


class H1_Parse(unittest.TestCase):
    def test_parse(self):
        out = ('\ufeff{"ok":true,"state":"On","ssid":"연구실-핫스팟","passphrase":"00000000","band":"FiveGigahertz",'
               '"clients":3,"max_clients":8,"timeout":false,"started":false,"kept_on":false,"error":""}\r\n')
        d = hotspot.parse(out.encode("utf-8"))
        self.assertTrue(d["ok"] and d["available"])
        self.assertEqual((d["ssid"], d["passphrase"], d["state"], d["clients"]), ("연구실-핫스팟", "00000000", "On", 3))
        self.assertNotIn("passphrase", hotspot.public(d))
        for bad in (b"", b"garbage", b"{not json", None):
            d = hotspot.parse(bad, b"some error")
            self.assertFalse(d["available"])
            self.assertIn("hotspot.ps1", d["error"])
        d = hotspot.parse(b'{"ok":false,"ssid":"","error":"no network connection to share"}')
        self.assertFalse(d["available"])
        self.assertEqual(d["error"], "no network connection to share")
        if sys.platform != "win32":
            self.assertFalse(hotspot.query()["available"])


class _Rig(unittest.TestCase):
    setUp, tearDown, record = tg.GoProWithRecordings.setUp, tg.GoProWithRecordings.tearDown, tg.GoProWithRecordings.record
    imu_ok = tg.GoProWithRecordings.imu_ok

    def rig(self, n=2, hot=None, **cfg):
        sims = []
        for _ in range(n):
            c, a, s = sim_gopro.start_background(cohn=True)
            self.cams.append(c)
            self.srvs.append(s)
            sims.append((c, a))
        self.ble = sim_gopro.SimBle(sims)
        self.ble.step_s = 0.02
        g = self.app.gopro
        g.cohn_ble = self.ble
        g.hotspot = self.hot = hot if hot is not None else hotspot.SimHotspot()
        g.hot_every_s, g.auto_every_s = 1.0, 1.0
        g.set_cfg(dict({"enabled": True, "transport": "cohn"}, **cfg))
        return sims

    def saved(self):
        with open(os.path.join(self.tmp, "settings.json"), encoding="utf-8") as f:
            return json.load(f)["gopro"]


class H2H3_Network(_Rig):
    def test_first_start_saves_the_hotspot(self):
        self.rig(0)
        g = self.app.gopro
        self.assertEqual(g.cfg["cohn"]["ssid"], "")
        self.assertTrue(wait_for(lambda: g.cfg["cohn"]["ssid"] == "SIM-HOTSPOT", 10), "hotspot name not taken")
        self.assertEqual((g.cfg["cohn"]["password"], g.cfg["cohn"]["source"]), ("simwifi", "hotspot"))
        self.assertTrue(wait_for(lambda: self.hot.on and not self.hot.timeout, 5), "hotspot not kept on")
        s = self.saved()["cohn"]
        self.assertEqual((s["ssid"], s["password"], s["source"]), ("SIM-HOTSPOT", "simwifi", "hotspot"))
        self.assertTrue(wait_for(lambda: (g.hot or {}).get("state") == "On", 5))
        page = json.dumps(self.app.status()) + json.dumps(g.public_cfg())
        self.assertNotIn("simwifi", page)
        self.assertTrue(self.app.status()["gopro"]["cfg"]["cohn"]["has_password"])
        self.assertEqual(self.app.status()["gopro"]["hotspot"]["ssid"], "SIM-HOTSPOT")
        # Windows gives no key: the lab key 00000000
        g2 = self.app.gopro
        g2.cfg["cohn"].update(ssid="", password="", source="")
        self.hot.passphrase, self.hot.ssid = "", "OTHER-HOTSPOT"
        self.assertTrue(wait_for(lambda: g2.cfg["cohn"]["ssid"] == "OTHER-HOTSPOT", 10))
        self.assertEqual(g2.cfg["cohn"]["password"], "00000000")

    def test_hotspot_that_does_not_start(self):
        hot = hotspot.SimHotspot()
        hot.fail_start = "Windows did not start the mobile hotspot (WiFiDeviceOff)"
        self.rig(0, hot=hot)
        g = self.app.gopro
        self.assertTrue(wait_for(lambda: "WiFiDeviceOff" in (g.hot or {}).get("error", ""), 10))
        self.assertEqual(g.cfg["cohn"]["ssid"], "SIM-HOTSPOT")     # the name is still taken

    def test_manual_network_is_kept(self):
        self.rig(0)
        g = self.app.gopro
        g.cfg["cohn"].update(ssid="312호", password="routerkey", source="manual")
        time.sleep(3.0)
        self.assertEqual((g.cfg["cohn"]["ssid"], g.cfg["cohn"]["password"]), ("312호", "routerkey"))
        self.assertFalse(self.hot.on, "the hotspot was turned on for a network typed by hand")
        g.set_cfg({"cohn": {"source": "hotspot"}})                 # "Use hotspot"
        self.assertTrue(wait_for(lambda: g.cfg["cohn"]["ssid"] == "SIM-HOTSPOT", 10))
        self.assertEqual(g.cfg["cohn"]["password"], "simwifi")
        self.assertTrue(wait_for(lambda: self.hot.on, 5))


class H4H5H6_Auto(_Rig):
    def test_automatic_connect_and_new_address(self):
        sims = self.rig(2)
        g = self.app.gopro
        g.request("connect")                                       # what the GUI's start does (server.main)
        self.assertTrue(wait_for(lambda: len(g.online()) == 2, 30), "cameras were not joined automatically")
        self.assertEqual(sorted(n for n, _s, _r in self.ble.calls), sorted(self.ble.cams))
        self.assertTrue(all(ssid == "SIM-HOTSPOT" for _n, ssid, _r in self.ble.calls))
        # one camera's address changed (hotspot DHCP): it is found again, the other one is not touched
        name = sorted(g.cfg["cohn"]["cams"])[0]
        right = g.cfg["cohn"]["cams"][name]["ip"]
        g.cfg["cohn"]["cams"][name]["ip"] = "127.0.0.1:9"
        n0 = len(self.ble.calls)
        self.assertTrue(wait_for(lambda: g.cfg["cohn"]["cams"][name]["ip"] == right, 30), "new address not found")
        self.assertTrue(wait_for(lambda: len(g.online()) == 2, 20))
        self.assertEqual([c[0] for c in self.ble.calls[n0:]], [name], "Bluetooth calls to a reachable camera")
        # H5: no Bluetooth while recording
        g.cfg["cohn"]["cams"][name]["ip"] = "127.0.0.1:9"
        time.sleep(0.2)
        n1 = len(self.ble.calls)
        g.rec = {"cams": {}}
        time.sleep(4.0)
        self.assertEqual(len(self.ble.calls), n1, "Bluetooth work during a recording")
        g.rec = None
        self.assertTrue(wait_for(lambda: g.cfg["cohn"]["cams"][name]["ip"] == right, 30))
        self.assertTrue(wait_for(lambda: len(g.online()) == 2, 20))
        d, r = self.record()
        self.assertEqual(sorted(r["video"]), ["cam1", "cam2"])
        self.imu_ok(d)

    def test_off_and_disconnect(self):
        self.rig(2, auto=False)
        g = self.app.gopro
        g.request("connect")
        time.sleep(4.0)
        self.assertEqual(self.ble.calls, [], "Bluetooth work with Connect automatically off")
        self.assertTrue(g.cfg["cohn"]["ssid"])                      # the network is still taken from the hotspot
        g.set_cfg({"auto": True})
        g.request("disconnect")
        time.sleep(4.0)
        self.assertEqual(self.ble.calls, [], "Bluetooth work after Disconnect")

    def test_hand_setup_uses_the_saved_key(self):
        self.rig(1, auto=False)
        g = self.app.gopro
        self.assertTrue(wait_for(lambda: g.cfg["cohn"]["password"] == "simwifi", 10))
        g.cohn_setup("SIM-HOTSPOT", "")
        self.assertTrue(wait_for(lambda: not g.cohn_job["running"], 15))
        self.assertEqual([r["state"] for r in g.cohn_job["cams"].values()], ["done"])
        g.cohn_setup("LabRouter", "routerkey")                     # another network by hand: its key is kept on success
        self.assertTrue(wait_for(lambda: not g.cohn_job["running"], 15))
        self.ble.password = "routerkey"
        self.assertEqual(g.cfg["cohn"]["source"], "manual")
        self.assertEqual(g.cfg["cohn"]["password"], "", "a key that failed was kept")
        g.cohn_setup("LabRouter", "routerkey")
        self.assertTrue(wait_for(lambda: not g.cohn_job["running"], 15))
        self.assertEqual(g.cfg["cohn"]["password"], "routerkey")
        self.assertEqual(self.saved()["cohn"]["password"], "routerkey")


class H7_Readdress(_Rig):
    def test_new_address_found_by_mac(self):
        self.rig(2)
        g = self.app.gopro
        g.request("connect")
        self.assertTrue(wait_for(lambda: len(g.online()) == 2, 30))
        name = sorted(g.cfg["cohn"]["cams"])[0]
        c = g.cfg["cohn"]["cams"][name]
        right, mac = c["ip"], c["mac"]
        g.set_cfg({"auto": False})                                  # no Bluetooth at all from here on
        n0 = len(self.ble.calls)
        table = {}
        g.neighbors = lambda: dict(table)
        c["ip"] = "127.0.0.1:9"                                     # the camera's old address
        time.sleep(3.0)
        table[mac.upper()[:2] + mac[2:]] = right                    # the hotspot gave it this address (any case)
        table[mac.lower()] = right
        self.assertTrue(wait_for(lambda: c["ip"] == right, 30), "new address not taken from the neighbour table")
        self.assertTrue(wait_for(lambda: len(g.online()) == 2, 20))
        self.assertEqual(len(self.ble.calls), n0)
        self.assertEqual(self.saved()["cohn"]["cams"][name]["ip"], right)

    def test_unseen_network_logged_once_and_retried_later(self):
        logs = []
        self.rig(1)
        g = self.app.gopro
        log0 = g.log
        g.log = lambda lvl, text, src="gopro": (logs.append(text), log0(lvl, text, src))
        self.ble.networks = ["OtherNet"]
        g.request("connect")
        self.assertTrue(wait_for(lambda: len(self.ble.calls) >= 1, 20))
        time.sleep(6.0)                                             # several automatic rounds of 1 s
        self.assertEqual(len(self.ble.calls), 1, "camera retried before 5 min")
        self.assertEqual(sum("does not see the network" in t for t in logs), 1)
        g._auto_next = {}                                           # 5 min later
        self.ble.networks = None
        self.assertTrue(wait_for(lambda: len(g.online()) == 1, 30))


if __name__ == "__main__":
    unittest.main()
