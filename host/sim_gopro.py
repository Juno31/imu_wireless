"""A fake GoPro for tests and for trying the GUI without a camera: the Open GoPro HTTP endpoints that gopro.py uses.

    python server.py --sim --sim-gopro 2          (GUI with the board simulator and two of these cameras)

Behaviour is set with attributes (tests change them on the fly):
    ack_s        delay of the shutter answers
    encode_s     time from the start answer until state shows encoding = 1
    chapter_bytes, chapters   size / number of files a recording leaves (chapters = how many 4 GB parts)
    cre_offset   camera clock - PC clock in s (file creation times are camera local time)
    clock_s      camera clock - PC local time in s (get_date_time; set_date_time sets it to the whole second sent,
                 at the moment the request arrives, as the real camera does)
    tc_fps       e.g. 120000 / 1001: each recording is a short real MP4 (made with ffmpeg) whose timecode is the camera
                 clock's time of day at the first frame, counted as the HERO13 does (gopro.py, camera clock and
                 timecode); first_frame_pc holds the PC time of that frame for the tests
    mp4          path of a real MP4 that every new recording serves instead of the random bytes
    fault        "" | "hang_start" (start never answers) | "no_encode" (answers, never records) |
                 "cut_download" (closes a download half way) | "cut_download_once" (the same, once) | "sd_full" |
                 "usb_stale" (every start answers HTTP 500 until wired USB control is switched off and on again)
The video bytes are deterministic (seeded by the file name), so a test can check a copy byte for byte.

WiFi (COHN): start_background(cohn=True) serves the same endpoints over HTTPS (certificates in sim_cohn/) and answers
only requests with the camera's Basic credentials (401 otherwise), as a camera on the home network does. SimBle
stands in for the Bluetooth setup of gopro_cohn.py: scan() lists the simulated cameras, provision() "joins" them to
the network and returns the certificate, the credentials and the address. Its faults: ble.password (the WiFi
password the "router" expects), ble.networks (the SSIDs the cameras see), ble.fail = {camera name: error text}.
"""
import base64
import hashlib
import re
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


def video_bytes(name, size):
    out = bytearray()
    seed = name.encode()
    k = 0
    while len(out) < size:
        out += hashlib.sha256(seed + k.to_bytes(4, "little")).digest()
        k += 1
    return bytes(out[:size])


def view_bmp(serial, path, w=320, h=180):
    """A small BMP standing in for a camera's screennail: background colour from the serial (one per camera), a
    bright bar whose position follows the video number (a new clip moves it)."""
    import struct
    hsh = hashlib.sha256(serial.encode()).digest()
    bg = (60 + hsh[0] % 150, 60 + hsh[1] % 150, 60 + hsh[2] % 150)
    num = int(re.sub(r"\D", "", path.split("/")[-1])[-4:] or 0)
    x0 = (num * 37) % (w - 40)
    row = bytearray()
    for x in range(w):
        row += bytes((240, 240, 240) if x0 <= x < x0 + 40 else bg[::-1])
    row += b"\0" * ((4 - len(row) % 4) % 4)
    pix = bytes(row) * h
    return b"BM" + struct.pack("<IHHI", 54 + len(pix), 0, 0, 54) + struct.pack("<IiiHHIIiiII", 40, w, h, 1, 24, 0,
                                                                              len(pix), 2835, 2835, 0, 0) + pix


class FakeCamera:
    def __init__(self):
        self.ack_s = 0.02
        self.encode_s = 0.25
        self.chapter_bytes = 300_000
        self.chapters = 1
        self.fault = ""
        self.dl_bps = 0
        self.cre_offset = 0                             # camera clock - PC unix time (s), e.g. a UTC offset
        self.mp4 = None                                 # path of a real MP4: every recording serves its bytes (GUI / player tests)
        self.encoding = 0
        self.enc_at = None
        self.busy = 0
        self.group = 1001                               # photo group: gopro.py must switch to video (1000)
        self.settings = {"2": 9, "3": 5, "121": 0, "135": 0}   # 1080, 60 fps, Wide, HyperSmooth off
        self.files = {"100GOPRO/GX010001.MP4": {"s": 1000, "cre": "1700000000", "mod": "1700000000"}}
        self.next_id = 2
        self.calls = []                                 # (time, path) of every request
        FakeCamera.n = getattr(FakeCamera, "n", 0) + 1
        self.serial = f"C35013245{FakeCamera.n:05d}"
        self.cohn = None                                # {"username", "password"}: HTTPS camera that wants these
        self.clock = None
        self.clock_s = 0.0
        self.tc_fps = None
        self.first_frame_pc = None
        self.lock = threading.Lock()

    def state(self):
        if self.enc_at and time.time() >= self.enc_at:
            self.encoding, self.enc_at = 1, None
        return {"status": {"8": self.busy, "10": self.encoding, "13": 0, "33": 1 if self.fault == "sd_full" else 0,
                           "35": 0 if self.fault == "sd_full" else 3600, "54": 0 if self.fault == "sd_full" else 50_000_000,
                           "70": 87, "96": self.group, "115": 1},
                "settings": dict(self.settings)}

    def start(self):
        if self.fault == "hang_start":
            time.sleep(30)
        time.sleep(self.ack_s)
        if self.fault != "no_encode":
            self.enc_at = time.time() + self.encode_s
            self.t_start = time.time()
            self.first_frame_pc = self.enc_at

    def stop(self):
        time.sleep(self.ack_s)
        was = self.encoding or self.enc_at
        self.encoding, self.enc_at = 0, None
        if was:
            vid = self.next_id
            self.next_id += 1
            for c in range(self.chapters):
                name = f"100GOPRO/GX{c + 1:02d}{vid:04d}.MP4"
                cre = int(getattr(self, "t_start", time.time())) + self.cre_offset   # creation time = start (camera clock)
                size = os.path.getsize(self.mp4) if self.mp4 else self.chapter_bytes
                self.files[name] = {"s": size, "cre": str(cre), "mod": str(int(time.time()))}
                if self.tc_fps and c == 0:
                    path = self._tc_video(name)
                    if path:
                        self.files[name].update(s=os.path.getsize(path), path=path)

    def _tc_video(self, name):
        """A 0.5 s MP4 with the timecode a HERO13 would write (None without ffmpeg)."""
        import subprocess
        import tempfile
        try:
            import video_h264
            exe = video_h264.find_ffmpeg()
        except Exception:
            exe = None
        if not exe:
            return None
        lt = time.localtime(self.first_frame_pc)
        tod = (lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec + self.first_frame_pc % 1.0 + self.clock_s) % 86400
        n = round(self.tc_fps)
        frames = int(tod * self.tc_fps)                      # frames since midnight at the true rate
        tc = f"{frames // n // 3600:02d}:{frames // n // 60 % 60:02d}:{frames // n % 60:02d}:{frames % n:02d}"
        out = os.path.join(tempfile.mkdtemp(prefix="simgp_"), name.replace("/", "_"))
        num = 1001 if abs(self.tc_fps - n * 1000 / 1001) < 1e-6 else 1
        rate = f"{n * 1000}/1001" if num == 1001 else str(n)
        r = subprocess.run([exe, "-v", "error", "-f", "lavfi", "-i", f"testsrc=size=160x120:rate={rate}", "-t", "0.5",
                            "-c:v", "mpeg4", "-timecode", tc, "-y", out], capture_output=True)
        return out if r.returncode == 0 and os.path.isfile(out) else None


class Handler(BaseHTTPRequestHandler):
    cam = None

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):  # noqa: C901
        cam = self.cam
        if cam.cohn:
            want = "Basic " + base64.b64encode(f"{cam.cohn['username']}:{cam.cohn['password']}".encode()).decode()
            if self.headers.get("Authorization") != want:
                cam.calls.append((time.time(), "401"))
                return self._json({"error": "unauthorized"}, 401)
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        p = u.path
        cam.calls.append((time.time(), p))
        if p == "/gopro/camera/control/wired_usb":
            if cam.fault == "usb_stale":
                if q.get("p") == "0":
                    cam.usb_off = True
                elif getattr(cam, "usb_off", False):
                    cam.fault = ""
            return self._json({})
        if p == "/gopro/camera/keep_alive" or p == "/gopro/media/turbo_transfer":
            return self._json({})
        if p == "/gopro/camera/info":
            return self._json({"model_number": 65, "model_name": "HERO13 Black (simulated)", "firmware_version": "H24.01.02.02.00",
                               "serial_number": cam.serial, "ap_mac_addr": "0", "ap_ssid": "GP-sim"})
        if p == "/gopro/camera/state":
            return self._json(cam.state())
        if p == "/gopro/camera/set_date_time":
            cam.clock = q
            try:
                y, mo, d = (int(x) for x in q["date"].split("_"))
                h, mi, se = (int(x) for x in q["time"].split("_"))
                cam.clock_s = time.mktime((y, mo, d, h, mi, se, 0, 0, -1)) - time.time()
            except (KeyError, ValueError):
                pass
            return self._json({})
        if p == "/gopro/camera/get_date_time":
            lt = time.localtime(time.time() + cam.clock_s)
            return self._json({"date": f"{lt.tm_year}_{lt.tm_mon}_{lt.tm_mday}",
                               "time": f"{lt.tm_hour}_{lt.tm_min}_{lt.tm_sec}", "tzone": 0, "dst": 0})
        if p == "/gopro/camera/setting":
            cam.settings[q.get("setting", "")] = int(q.get("option", 0))
            return self._json({})
        if p == "/gopro/camera/presets/set_group":
            cam.group = int(q.get("id", 0))
            return self._json({})
        if p == "/gopro/camera/shutter/start":
            if cam.fault == "usb_stale":
                return self._json({}, 500)
            cam.start()
            return self._json({})
        if p == "/gopro/camera/shutter/stop":
            cam.stop()
            return self._json({})
        if p == "/gopro/media/list":
            dirs = {}
            for path, m in cam.files.items():
                d, n = path.split("/")
                dirs.setdefault(d, []).append({k: v for k, v in dict(m, n=n).items() if k != "path"})
            return self._json({"id": "1", "media": [{"d": d, "fs": fs} for d, fs in dirs.items()]})
        if p in ("/gopro/media/screennail", "/gopro/media/thumbnail"):     # step 3 view image (2026-12-13)
            if q.get("path") not in cam.files:
                return self._json({"error": "no such file"}, 404)
            body = view_bmp(cam.serial, q["path"])
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")         # what the real camera says; the bytes are a BMP
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if p == "/gopro/media/info":
            if q.get("path") not in cam.files:
                return self._json({"error": "no such file"}, 404)
            return self._json({"dur": "3", "fps": "60000", "fps_denom": "1001", "w": "3840", "h": "2160"})
        if p.startswith("/videos/DCIM/"):
            path = p[len("/videos/DCIM/"):]
            m = cam.files.get(path)
            if not m:
                return self._json({"error": "no such file"}, 404)
            if m.get("path"):
                with open(m["path"], "rb") as f:
                    data = f.read()
            elif cam.mp4 and m["s"] == os.path.getsize(cam.mp4):
                with open(cam.mp4, "rb") as f:
                    data = f.read()
            else:
                data = video_bytes(path, m["s"])
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if cam.fault in ("cut_download", "cut_download_once"):
                if cam.fault == "cut_download_once":
                    cam.fault = ""
                self.wfile.write(data[:len(data) // 2])
                self.wfile.flush()
                self.close_connection = True
                return
            step = 65536
            for k in range(0, len(data), step):
                self.wfile.write(data[k:k + step])
                if cam.dl_bps:
                    time.sleep(step / cam.dl_bps)
            return
        self._json({"error": "not found"}, 404)


class _Quiet(ThreadingHTTPServer):
    def handle_error(self, request, client_address):     # a client that timed out / a test that unplugged the camera
        pass


COHN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sim_cohn")


def sim_root_cert():
    with open(os.path.join(COHN_DIR, "ca.crt"), encoding="ascii") as f:
        return f.read()


class _QuietTls(_Quiet):
    """HTTPS: the TLS handshake runs in the request's own thread, so a client that fails it (a wrong certificate
    in the tests) or stalls does not block the others."""
    ctx = None

    def get_request(self):
        sock, addr = self.socket.accept()
        return self.ctx.wrap_socket(sock, server_side=True, do_handshake_on_connect=False), addr


def start_background(port=0, cohn=False):
    """Returns (camera, "127.0.0.1:port", server). cohn: HTTPS with Basic credentials (a camera on the WiFi network)."""
    cam = FakeCamera()
    h = type("H", (Handler,), {"cam": cam})
    if cohn:
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(os.path.join(COHN_DIR, "cam.crt"), os.path.join(COHN_DIR, "cam.key"))
        srv = type("S", (_QuietTls,), {"ctx": ctx})(("127.0.0.1", port), h)
        cam.cohn = {"username": "gopro", "password": "sim-" + hashlib.sha256(cam.serial.encode()).hexdigest()[:12]}
    else:
        srv = _Quiet(("127.0.0.1", port), h)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True, name="sim-gopro").start()
    return cam, f"127.0.0.1:{srv.server_address[1]}", srv


class SimBle:
    """The Bluetooth side of the WiFi setup for simulated cameras: the interface of gopro_cohn (scan, provision)."""

    def __init__(self, cams, password="simwifi", networks=None):
        self.cams = {f"GoPro {c.serial[-4:]}": (c, addr) for c, addr in cams}    # advertised name -> camera, address
        self.password = password
        self.networks = networks                 # None: the cameras see every network
        self.fail = {}
        self.step_s = 0.3                        # so the GUI shows the steps
        self.calls = []

    def scan(self, timeout=6.0):
        time.sleep(self.step_s)
        return sorted((f"SIM:{n[-4:]}", n) for n in self.cams)

    def provision(self, address, ssid, password, log=None, renew=False):
        name = "GoPro " + address[-4:]
        cam, addr = self.cams[name]
        self.calls.append((name, ssid, renew))
        log = log or (lambda t: None)
        time.sleep(self.step_s)
        if name in self.fail:
            raise RuntimeError(self.fail[name])
        if self.networks is not None and ssid not in self.networks:
            raise RuntimeError(f"the camera does not see the network '{ssid}'. It sees: "
                               + (", ".join(f"{n} (5180 MHz)" for n in self.networks) or "none"))
        log(f"joining '{ssid}' (5180 MHz)")
        time.sleep(self.step_s)
        if password != self.password:
            raise RuntimeError(f"the camera could not join '{ssid}': wrong WiFi password")
        log("creating the certificate")
        time.sleep(self.step_s)
        return {"cert": sim_root_cert(), "username": cam.cohn["username"], "password": cam.cohn["password"],
                "ip": addr, "mac": "065747" + cam.serial[-6:], "ssid": ssid, "mhz": 5180}
