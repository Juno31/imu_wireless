"""GoPros over WiFi (COHN, "Camera on the Home Network"): gopro.CohnGoPro, the setup of gopro_cohn.py and the GUI's
API, with simulated cameras (sim_gopro.py, HTTPS). Pass criteria, written before the implementation (2026-12-11):

  C1  Bluetooth bytes: packets are split and joined as in GoPro's tutorial; the date / time command and the
      certificate answer equal the tutorial's byte examples; the setup sequence against a simulated camera ends with
      certificate, credentials and address, joins a new network with RequestConnectNew (password, bypass_eula_check)
      and a known one with RequestConnect, and fails with a readable text on a wrong password / an unseen network
  C1b a known network whose saved entry no longer works on the camera (RequestConnect ends in "could not associate"
      or "wrong password"; seen on the lab PC 2026-12-14 with all three cameras on the laptop hotspot, while
      RequestConnectNew with the same password joined at once) is joined again with RequestConnectNew when a
      password is known; without a password the first error is kept
  C2  HTTPS: a COHN camera is reached only with the camera's root certificate and its Basic credentials; wrong
      credentials (HTTP 401) or another certificate leave it offline with the reason; nothing is sent unencrypted
  C3  a recording over WiFi meets V1 to V3 of test_gopro.py (order, events.csv rows, byte-for-byte copy), and
      video.json names the link
  C4  the GUI's setup (POST /api/gopro/wifi): every camera found is set up, saved in settings.json and connected;
      a wrong password / a camera that fails leaves the cameras that were set up before as they were
  C5  the certificates and passwords never go to the page (/api/state, the answer of /api/gopro)
  C6  USB mode is unchanged: test_gopro.py gives the results it gave before (run separately)

    python -m unittest host.tests.test_gopro_cohn        (from the top folder; standard library only)
"""
import asyncio
import json
import os
import sys
import time
import unittest

HOST = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HOST)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gopro  # noqa: E402
import gopro_cohn as gc  # noqa: E402
import sim_gopro  # noqa: E402
import test_gopro as tg  # noqa: E402
from test_gopro import wait_for  # noqa: E402


class _WithRecordings(unittest.TestCase):
    """The set-up and helpers of test_gopro.GoProWithRecordings without its tests (they would run twice)."""
    setUp, tearDown, connect, record = (tg.GoProWithRecordings.setUp, tg.GoProWithRecordings.tearDown,
                                        tg.GoProWithRecordings.connect, tg.GoProWithRecordings.record)
    events, calls, imu_ok = tg.GoProWithRecordings.events, tg.GoProWithRecordings.calls, tg.GoProWithRecordings.imu_ok

CERT = "-----BEGIN CERTIFICATE-----\nMIIsimulated\n-----END CERTIFICATE-----\n"


class BleCamera:
    """The camera's side of the Bluetooth talk, enough for gopro_cohn.Session: it answers on the characteristic
    that belongs to the request and notifies the scan / connection / COHN states as the specification describes."""

    def __init__(self, networks=None, wifi_password="secret", provisioned=False, on=None, known_fails=None):
        self.networks = networks if networks is not None else [("LabCams", 5180, 0x01), ("HY-WiFi", 2437, 0x01)]
        self.wifi_password = wifi_password
        self.provisioned = provisioned
        self.on = on                               # SSID the camera is connected to
        self.q = asyncio.Queue()
        self.rx = {}
        self.got = []                              # (feature, action, fields) of every request
        self.clock = None
        self.enabled = 1
        self.known_fails = known_fails             # provisioning state RequestConnect ends in (stale saved entry)

    # io interface of Session
    async def write(self, uuid, packet):
        msg = self.rx.setdefault(uuid, gc.Packets()).feed(packet)
        if msg is not None:
            self.handle(uuid, msg)

    async def next(self, timeout):
        try:
            return await asyncio.wait_for(self.q.get(), timeout)
        except asyncio.TimeoutError:
            raise TimeoutError("no answer") from None

    def say(self, uuid, feature, action, fields):
        body = bytes([feature, action]) + gc.pb_encode(fields)
        pk = gc.Packets()                          # through the packet layer, as over the air
        for p in gc.fragment(body):
            msg = pk.feed(p)
        self.q.put_nowait((uuid, msg))

    def status(self):
        st = [(1, 1 if self.provisioned else 0), (2, 27 if self.on and self.provisioned else 5), (3, "gopro"),
              (4, "pw-1234" if self.provisioned else ""), (5, "192.168.50.21" if self.on and self.provisioned else ""),
              (6, self.enabled), (7, self.on or ""), (8, "0657471a2b3c")]
        self.say(gc.QRY_RSP, 0xF5, 0xEF, st)

    def handle(self, uuid, msg):
        if msg[0] == 0x0F:                         # TLV command: set local date time
            self.clock = msg
            self.q.put_nowait((gc.CMD_RSP, bytes([0x0F, 0x00])))
            return
        f, a, d = msg[0], msg[1], gc.pb_decode(msg[2:])
        self.got.append((f, a, d))
        self.q.put_nowait((gc.NET_RSP, bytes([0x02, 0xFF, 0x08, 0x01])))     # stray station-mode notification
        if (f, a) == (0xF5, 0x6F):
            self.status()
        elif (f, a) == (0x02, 0x02):
            self.say(gc.NET_RSP, 0x02, 0x82, [(1, 1), (2, 2)])
            self.say(gc.NET_RSP, 0x02, 0x0B, [(1, 2), (4, 0)])
            self.say(gc.NET_RSP, 0x02, 0x0B, [(1, 5), (2, 7), (3, len(self.networks)), (4, 0)])
        elif (f, a) == (0x02, 0x03):
            ents = [(3, gc.pb_encode([(1, s), (2, 3), (4, mhz), (5, fl)])) for s, mhz, fl in self.networks]
            self.say(gc.NET_RSP, 0x02, 0x83, [(1, 1), (2, d[3][0])] + ents)
        elif (f, a) in ((0x02, 0x04), (0x02, 0x05)):
            ssid = d[1][0].decode()
            self.say(gc.NET_RSP, 0x02, a | 0x80, [(1, 1), (2, 2), (3, 20)])
            self.say(gc.NET_RSP, 0x02, 0x0C, [(1, 2)])
            if a == 0x05 and d[2][0].decode() != self.wifi_password:
                self.say(gc.NET_RSP, 0x02, 0x0C, [(1, 8)])
            elif a == 0x04 and self.known_fails:
                self.say(gc.NET_RSP, 0x02, 0x0C, [(1, self.known_fails)])
            else:
                self.on = ssid
                self.say(gc.NET_RSP, 0x02, 0x0C, [(1, 5 if a == 0x05 else 6)])
        elif (f, a) == (0xF1, 0x66):
            self.provisioned = False
            self.say(gc.CMD_RSP, 0xF1, 0xE6, [(1, 1)])
        elif (f, a) == (0xF1, 0x67):
            self.provisioned = True
            self.say(gc.CMD_RSP, 0xF1, 0xE7, [(1, 1)])
        elif (f, a) == (0xF1, 0x65):
            self.enabled = 1
            self.say(gc.CMD_RSP, 0xF1, 0xE5, [(1, 1)])
        elif (f, a) == (0xF5, 0x6E):
            self.say(gc.QRY_RSP, 0xF5, 0xEE, [(1, 1), (2, CERT)] if self.provisioned else [(1, 6)])

    def actions(self):
        return [(f, a) for f, a, _d in self.got]


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


class C1_BluetoothBytes(unittest.TestCase):
    def test_tutorial_byte_examples(self):
        # tutorial "Camera on the Home Network": answer to Create COHN Certificate, 04:f1:e7:08:01
        pk = gc.Packets()
        msg = pk.feed(bytes.fromhex("04f1e70801"))
        self.assertEqual(msg[:2], bytes([0xF1, 0xE7]))
        self.assertEqual(gc.pb_decode(msg[2:]), {1: [gc.RESULT_SUCCESS]})
        # same tutorial: Set Local Date Time 0c:0f:0a:07:e8:04:04:0d:00:05:fe:5c:01 (2024-04-04 13:00:05, UTC-7, DST)
        old = os.environ.get("TZ")
        os.environ["TZ"] = "America/Los_Angeles"
        try:
            if not hasattr(time, "tzset"):
                self.skipTest("no time.tzset on this system")
            time.tzset()
            t = time.mktime((2024, 4, 4, 13, 0, 5, 0, 0, -1))
            self.assertEqual(gc.datetime_command(t).hex(":"), "0c:0f:0a:07:e8:04:04:0d:00:05:fe:5c:01")
        finally:
            if old is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old
            if hasattr(time, "tzset"):
                time.tzset()
        # requests of the tutorial scripts: clear 0xF1 0x66, create 0xF1 0x67, certificate 0xF5 0x6E (no fields)
        self.assertEqual(gc.fragment(gc.request(0xF1, 0x66)), [bytes([0x02, 0xF1, 0x66])])
        self.assertEqual(gc.fragment(gc.request(0xF5, 0x6E)), [bytes([0x02, 0xF5, 0x6E])])
        # status with register_cohn_status = 1: field 1, varint 1
        self.assertEqual(gc.fragment(gc.request(0xF5, 0x6F, [(1, True)])), [bytes([0x04, 0xF5, 0x6F, 0x08, 0x01])])

    def test_packets_round_trip(self):
        for n in (0, 1, 19, 20, 21, 38, 39, 200, 1900):
            body = bytes((i * 7) % 256 for i in range(n)) or b"\x01"
            parts = gc.fragment(body)
            self.assertTrue(all(len(p) <= 20 for p in parts))
            if len(body) > 19:                     # 13-bit header 0x20.., continuation packets start with 0x80
                self.assertEqual(parts[0][0] & 0xE0, 0x20)
                self.assertTrue(all(p[0] == 0x80 for p in parts[1:]))
            pk, out = gc.Packets(), None
            for p in parts:
                out = pk.feed(p)
            self.assertEqual(out, body)

    def test_connect_new_fields(self):
        d = gc.pb_decode(gc.connect_new_request("LabCams", "p@ss word")[2:])
        self.assertEqual((d[1], d[2], d[10]), ([b"LabCams"], [b"p@ss word"], [1]))
        self.assertEqual(gc.pb_decode(gc.pb_encode([(4, 5180), (5, -1)]))[4], [5180])   # multi-byte varint

    def test_setup_new_camera(self):
        cam = BleCamera()
        notes = []
        r = run(gc.Session(cam, notes.append).provision("LabCams", "secret"))
        self.assertEqual(r, {"cert": CERT, "username": "gopro", "password": "pw-1234", "ip": "192.168.50.21",
                             "mac": "0657471a2b3c", "ssid": "LabCams", "mhz": 5180, "mhz_all": [5180]})
        self.assertIsNotNone(cam.clock)
        acts = cam.actions()
        self.assertIn((0x02, 0x05), acts)          # new network: RequestConnectNew
        self.assertNotIn((0x02, 0x04), acts)
        self.assertLess(acts.index((0x02, 0x05)), acts.index((0xF1, 0x67)))    # join, then the certificate
        self.assertNotIn((0xF1, 0x66), acts)       # nothing to clear on a camera that had none
        self.assertTrue(any("5180 MHz" in n for n in notes))

    def test_setup_camera_already_on_the_network_keeps_its_certificate(self):
        cam = BleCamera(provisioned=True, on="LabCams")
        r = run(gc.Session(cam).provision("LabCams", ""))
        self.assertEqual((r["ip"], r["password"]), ("192.168.50.21", "pw-1234"))
        acts = cam.actions()
        for a in ((0x02, 0x02), (0x02, 0x05), (0xF1, 0x66), (0xF1, 0x67)):
            self.assertNotIn(a, acts)
        cam2 = BleCamera(provisioned=True, on="LabCams")          # renew: clear, then create
        run(gc.Session(cam2).provision("LabCams", "", renew=True))
        acts = cam2.actions()
        self.assertLess(acts.index((0xF1, 0x66)), acts.index((0xF1, 0x67)))

    def test_stale_known_network_joins_again_with_the_password(self):
        for state in (7, 8):
            cam = BleCamera(networks=[("JUNO31", 5220, 0x27)], wifi_password="hotspot-key", known_fails=state)
            said = []
            r = run(gc.Session(cam, log=said.append).provision("JUNO31", "hotspot-key"))
            acts = [x for x in cam.actions() if x[0] == 0x02 and x[1] in (0x04, 0x05)]
            self.assertEqual(acts, [(0x02, 0x04), (0x02, 0x05)])          # known first, then new with the password
            self.assertEqual(r["ssid"], "JUNO31")
            self.assertTrue(any("again with the password" in t for t in said), said)
        cam = BleCamera(networks=[("JUNO31", 5220, 0x03)], known_fails=7)
        with self.assertRaisesRegex(RuntimeError, "could not associate"):          # no password: nothing to retry with
            run(gc.Session(cam).provision("JUNO31", ""))
        self.assertNotIn((0x02, 0x05), cam.actions())
        cam = BleCamera(networks=[("JUNO31", 5220, 0x03)], wifi_password="right", known_fails=7)
        with self.assertRaisesRegex(RuntimeError, "wrong WiFi password"):          # the retry's own error is shown
            run(gc.Session(cam).provision("JUNO31", "wrong"))

    def test_one_name_on_both_bands(self):
        cam = BleCamera(networks=[("Lab", 2427, 0x01), ("Lab", 5745, 0x01)])
        r = run(gc.Session(cam).provision("Lab", "secret"))
        self.assertEqual((r["mhz"], r["mhz_all"]), (5745, [2427, 5745]))

    def test_setup_known_network_and_failures(self):
        cam = BleCamera(networks=[("LabCams", 5745, 0x03)])       # authenticated + configured
        run(gc.Session(cam).provision("LabCams", ""))
        self.assertIn((0x02, 0x04), cam.actions())
        self.assertNotIn((0x02, 0x05), cam.actions())
        with self.assertRaisesRegex(RuntimeError, "wrong WiFi password"):
            run(gc.Session(BleCamera()).provision("LabCams", "nope"))
        with self.assertRaisesRegex(RuntimeError, r"does not see the network 'Other'.*LabCams \(5180 MHz\)"):
            run(gc.Session(BleCamera()).provision("Other", "secret"))
        with self.assertRaisesRegex(RuntimeError, "unsupported"):
            run(gc.Session(BleCamera(networks=[("Ent", 5180, 0x11)])).provision("Ent", "x"))


class C2_Https(unittest.TestCase):
    def setUp(self):
        self.cam, self.addr, self.srv = sim_gopro.start_background(cohn=True)
        self.creds = dict(self.cam.cohn, cert=sim_gopro.sim_root_cert())

    def tearDown(self):
        self.srv.shutdown()

    def test_right_certificate_and_credentials(self):
        c = gopro.CohnGoPro(self.addr, self.creds)
        self.assertTrue(c.base.startswith("https://"))
        c.load_info()
        self.assertEqual(c.serial, self.cam.serial)
        c.keep_alive()
        self.assertIn("70", c.poll())
        self.assertNotIn("401", [p for _t, p in self.cam.calls])

    def test_wrong_credentials_and_certificates(self):
        bad = gopro.CohnGoPro(self.addr, dict(self.creds, password="wrong"))
        with self.assertRaises(Exception) as e:
            bad.poll()
        self.assertEqual(gopro._err(e.exception), "HTTP 401")
        with open(os.path.join(sim_gopro.COHN_DIR, "other_ca.crt"), encoding="ascii") as f:
            other = gopro.CohnGoPro(self.addr, dict(self.creds, cert=f.read()))
        n = len(self.cam.calls)
        with self.assertRaises(Exception) as e:
            other.poll()
        self.assertIn("CERTIFICATE_VERIFY_FAILED", str(e.exception))
        self.assertEqual(len(self.cam.calls), n, "a request reached a camera whose certificate was refused")
        none = gopro.CohnGoPro(self.addr, dict(self.creds, cert=""))
        with self.assertRaisesRegex(Exception, "certificate"):
            none.poll()
        plain = gopro.GoPro(self.addr)             # the USB class (http://) gets nothing from a COHN camera
        with self.assertRaises(Exception):
            plain.poll()
        self.assertEqual(len(self.cam.calls), n)


class C3C4C5_WithRecordings(_WithRecordings):
    def wifi(self, n=2, **ble):
        sims = []
        for _ in range(n):
            c, a, s = sim_gopro.start_background(cohn=True)
            self.cams.append(c)
            self.srvs.append(s)
            sims.append((c, a))
        self.ble = sim_gopro.SimBle(sims, **ble)
        self.ble.step_s = 0.02
        self.app.gopro.cohn_ble = self.ble
        self.app.gopro.set_cfg({"enabled": True, "transport": "cohn"})
        return sims

    def setup_done(self):
        self.assertTrue(wait_for(lambda: not self.app.gopro.cohn_job["running"], 15), "the setup did not end")
        return self.app.gopro.cohn_job

    def test_setup_then_recording_over_wifi(self):
        self.wifi(2)
        self.app.gopro.cohn_setup("LabCams", "simwifi")
        job = self.setup_done()
        self.assertEqual(sorted(r["state"] for r in job["cams"].values()), ["done", "done"])
        self.assertTrue(wait_for(lambda: len(self.app.gopro.online()) == 2, 15), "cameras did not connect over WiFi")
        self.assertTrue(all(isinstance(c, gopro.CohnGoPro) for c in self.app.gopro.online()))
        # C4: kept in settings.json, with what the next start needs
        with open(os.path.join(self.tmp, "settings.json"), encoding="utf-8") as f:
            saved = json.load(f)["gopro"]
        self.assertEqual(saved["transport"], "cohn")
        self.assertEqual(saved["cohn"]["ssid"], "LabCams")
        self.assertEqual(len(saved["cohn"]["cams"]), 2)
        for c in saved["cohn"]["cams"].values():
            self.assertTrue(c["cert"] and c["password"] and c["ip"] and c["mhz"] == 5180)
        # the WiFi key is saved since 2026-12-11 (user: "save the ... WiFi key"); it stays out of the page (C5)
        self.assertEqual(saved["cohn"]["password"], "simwifi")
        rig2 = gopro.GoProRig(lambda *a: None, saved)             # a restarted server finds them without Bluetooth
        try:
            rig2.request("connect")
            self.assertTrue(wait_for(lambda: len(rig2.online()) == 2, 15))
        finally:
            rig2.shutdown()
        # C5: nothing secret in what the page gets
        page = json.dumps(self.app.status()) + json.dumps(self.app.gopro.public_cfg())
        for c in saved["cohn"]["cams"].values():
            self.assertNotIn(c["password"], page)
        self.assertNotIn("BEGIN CERTIFICATE", page)
        self.assertNotIn("simwifi", page)
        self.assertEqual(self.app.status()["gopro"]["link"], "WiFi")
        # C3: a recording, as V1 to V3
        wait_for(lambda: all(c.group == 1000 and c.clock is not None for c in self.cams), 5)
        d, r = self.record()
        self.assertEqual(sorted(r["video"]), ["cam1", "cam2"])
        vj = json.load(open(os.path.join(d, "video", "video.json")))
        for n in ("cam1", "cam2"):
            self.assertEqual(vj["start"][n]["link"], "WiFi")
            self.assertLess(vj["start"][n]["t_encoding_unix"], self.board.times["S"])
        for cam in self.cams:
            self.assertLess(self.board.times["E"], self.calls(cam, "/gopro/camera/shutter/stop")[0])
            self.assertEqual(self.calls(cam, "/gopro/camera/control/wired_usb"), [], "wired USB control sent over WiFi")
        kinds = [e["kind"] for e in self.events(d)]
        for k in ("gopro_start_sent", "gopro_start_ack", "gopro_start_encoding", "gopro_stop_sent", "gopro_stop_ack"):
            self.assertEqual(kinds.count(k), 2, k)
        self.assertTrue(wait_for(lambda: all((self.app.gopro.downloads.get(n) or {}).get("state") == "done"
                                             for n in ("cam1", "cam2"))))
        name = os.path.basename(d)
        byserial = {c.serial: c for c in self.cams}
        for n in ("cam1", "cam2"):
            cam = byserial[vj["start"][n]["serial"]]
            new = [p for p in cam.files if p != "100GOPRO/GX010001.MP4"]
            with open(os.path.join(d, "video", f"{name}_{n}.mp4"), "rb") as f:
                self.assertEqual(f.read(), sim_gopro.video_bytes(new[0], cam.chapter_bytes))
        self.imu_ok(d)

    def test_setup_failures_keep_what_was_there(self):
        self.wifi(2)
        with self.assertRaisesRegex(RuntimeError, "SSID"):
            self.app.gopro.cohn_setup("", "x")
        self.app.gopro.cohn_setup("LabCams", "wrong")             # wrong WiFi password: nothing set up
        job = self.setup_done()
        self.assertEqual({r["state"] for r in job["cams"].values()}, {"error"})
        self.assertTrue(all("wrong WiFi password" in r["text"] for r in job["cams"].values()))
        self.assertEqual(self.app.gopro.cfg["cohn"]["cams"], {})
        self.app.gopro.cohn_setup("LabCams", "simwifi")
        self.setup_done()
        before = json.dumps(self.app.gopro.cfg["cohn"]["cams"], sort_keys=True)
        first = sorted(self.ble.cams)[0]
        self.ble.fail = {first: "no Bluetooth connection: is the camera on?"}
        self.ble.networks = []                                   # and the other one does not see the network
        self.app.gopro.cohn_setup("LabCams", "simwifi")
        job = self.setup_done()
        self.assertEqual({r["state"] for r in job["cams"].values()}, {"error"})
        self.assertEqual(json.dumps(self.app.gopro.cfg["cohn"]["cams"], sort_keys=True), before)
        self.assertTrue(wait_for(lambda: len(self.app.gopro.online()) == 2, 15))
        self.ble.cams = {}                                        # no camera advertising
        self.app.gopro.cohn_setup("LabCams", "simwifi")
        self.assertIn("no camera found over Bluetooth", self.setup_done()["error"])
        # forget one camera on this PC
        self.app.gopro.cohn_forget(first)
        self.assertEqual(len(self.app.gopro.cfg["cohn"]["cams"]), 1)
        self.assertTrue(wait_for(lambda: len(self.app.gopro.snapshot_cams()) == 1, 10))

    def test_wrong_saved_password_shows_offline_with_reason(self):
        sims = self.wifi(1)
        cam, addr = sims[0]
        self.app.gopro.cfg["cohn"]["cams"] = {"GoPro 0001": {"ip": addr, "username": "gopro", "password": "old",
                                                           "cert": sim_gopro.sim_root_cert()}}
        self.app.gopro.request("connect")
        self.assertTrue(wait_for(lambda: any(c["error"] == "HTTP 401" for c in self.app.gopro.snapshot_cams()), 10))
        self.assertEqual(self.app.gopro.online(), [])
        d, r = self.record()                                     # the IMU recording goes on without video
        self.assertFalse(r.get("video"))
        self.imu_ok(d)

    def test_switching_the_link_drops_the_cameras(self):
        self.connect(1)                                           # USB
        self.assertEqual(self.app.status()["gopro"]["link"], "USB")
        self.app.gopro.set_cfg({"transport": "cohn"})
        self.assertTrue(wait_for(lambda: not self.app.gopro.online() and not self.app.gopro.want, 10))
        with self.assertRaises(RuntimeError):
            self.app.gopro.set_cfg({"transport": "ble"})
        self.app.gopro.set_cfg({"transport": "usb"})
        self.app.gopro.request("connect")
        self.assertTrue(wait_for(lambda: len(self.app.gopro.online()) == 1, 15))


if __name__ == "__main__":
    unittest.main()
