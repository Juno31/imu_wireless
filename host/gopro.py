"""GoPro control with the Open GoPro HTTP API, over the USB cable or over WiFi ("Camera on the Home Network", COHN).
USB: HERO9 and newer, tested target HERO13 Black. COHN: HERO12 Black and newer (HTTP specification,
x-supported-cameras of the COHN operations); not tested on a real camera as of 2026-12-11.

Copied from the IMU DAQ GUI (host/gopro.py) so both GUIs drive the cameras the same way. Endpoints and status ids:
Open GoPro HTTP API (https://gopro.github.io/OpenGoPro/http) / GoPro's open_gopro SDK. A camera address may carry a
port ("127.0.0.1:8081"), which the simulated camera (sim_gopro.py) uses.

WiFi (COHN, added 2026-12-11 because the cameras kept dropping off the USB dock): every camera joins the same WiFi
network as a station and is reached at https://<its address on that network>/ with the same paths as over USB. Every
request carries HTTP Basic credentials and the connection is checked against the camera's own root certificate; both
come from the camera during the one-time setup over Bluetooth (gopro_cohn.py) and are kept in settings.json. The
camera remembers the setup over power cycles ("the camera will remember and apply the COHN configuration on future
boots", HTTP specification, COHN). Settings.json "gopro": {"transport": "cohn", "cohn": {"ssid", "cams": {...}}}.

Each camera plugged in by USB-C shows up as its own network adapter. The camera is at
172.2X.1YZ.51:8080 (X, Y, Z = last three digits of its serial number) and the PC gets an
address in the same /24, which is how cameras are found without any setup.

On each camera: Preferences > Connections > USB Connection > GoPro Connect (not MTP).

The rig is used by server.py:
    rig.start_all(unix)   - start recording on every enabled camera at once (host times logged)
    rig.stop_all(unix)    - stop them, then find the new files and download them in the background
    rig.snapshot()        - status for the GUI (battery, SD card, encoding, download progress)
"""
import base64
import http.client
import json
import os
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

PORT = 8080
USB_NET = re.compile(r"^172\.2\d\.1\d\d\.\d+$")

# Open GoPro status ids (GET /gopro/camera/state -> "status")
ST_BUSY = "8"
ST_ENCODING = "10"
ST_VIDEO_SECS = "13"
ST_SD_STATUS = "33"
ST_SD_FREE_KB = "54"
ST_BATTERY_PCT = "70"


# Video settings shown in the GUI (Open GoPro setting ids; unknown values show as "#n").
# Order matters when applying: resolution first, since it limits the frame rates.
VIDEO_SETTINGS = [
    (2, "Resolution", {1: "4K", 4: "2.7K", 6: "2.7K 4:3", 7: "1440", 9: "1080", 12: "720", 18: "4K 4:3",
                       24: "5K", 25: "5K 4:3", 26: "5.3K 8:7", 27: "5.3K 4:3", 28: "4K 8:7", 100: "5.3K",
                       107: "5.3K", 108: "4K", 109: "4K", 110: "1080", 111: "2.7K"}),
    (3, "Frame rate", {0: "240", 1: "120", 2: "100", 5: "60", 6: "50", 8: "30", 9: "25", 10: "24",
                       13: "200", 15: "400", 16: "360", 17: "300"}),
    (121, "Lens", {0: "Wide", 2: "Narrow", 3: "SuperView", 4: "Linear", 7: "Max SuperView",
                   8: "Linear + Horizon Leveling", 9: "HyperView", 10: "Linear + Horizon Lock",
                   11: "Max HyperView", 12: "Ultra SuperView", 13: "Ultra Wide", 14: "Ultra Linear",
                   104: "Ultra HyperView"}),
    (135, "HyperSmooth", {0: "Off", 1: "Low", 2: "High", 3: "Boost", 4: "Auto Boost", 100: "Standard"}),
]
VIDEO_IDS = [s[0] for s in VIDEO_SETTINGS]


def video_label(sid, val):
    for i, _name, labels in VIDEO_SETTINGS:
        if i == int(sid):
            return labels.get(val, f"#{val}") if val is not None else "?"
    return str(val)


def local_usb_ips():
    """PC-side addresses on GoPro USB networks (172.2X.1YZ.n)."""
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if USB_NET.match(ip):
                ips.add(ip)
    except OSError:
        pass
    return sorted(ips)


def neighbors():
    """This PC's neighbour (ARP) table: {"0457474644d9": "192.168.137.9", ...}. On a Windows mobile hotspot every
    client is listed (ICS keeps an entry per client), so a COHN camera that got a new address from the hotspot is
    found by its MAC without Bluetooth (2026-12-11: two cameras rejoined the hotspot at new addresses while
    Bluetooth to them failed; their MACs in the table matched the "mac" the camera gave at the setup)."""
    import subprocess
    out = {}
    try:
        cmd = ["arp", "-a"] if os.name == "nt" else ["ip", "neigh"]
        r = subprocess.run(cmd, capture_output=True, timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        text = r.stdout.decode("ascii", "replace")
    except Exception:
        return out
    for m in re.finditer(r"(\d+\.\d+\.\d+\.\d+)[^\n]*?((?:[0-9a-fA-F]{2}[-:]){5}[0-9a-fA-F]{2})", text):
        mac = re.sub(r"[-:]", "", m.group(2)).lower()
        if mac not in ("000000000000", "ffffffffffff") and not m.group(1).endswith(".255"):
            out[mac] = m.group(1)
    return out


def camera_ip_from_serial(serial):
    s = str(serial).strip()[-3:]
    if len(s) != 3 or not s.isdigit():
        raise ValueError(f"bad serial number {serial!r}")
    return f"172.2{s[0]}.1{s[1]}{s[2]}.51"


# ---------------- camera clock and timecode (video start time; added 2026-12-11) ----------------
# Why: the start request and "encoding seen" only bracket a video's first frame (0.7 to 1.2 s apart over WiFi,
# measured 2026-12-11 on three HERO13). Stock HERO13 MP4 files carry a timecode track; measured on juno 2026-12-11
# (three HERO13 Black, firmware H24.01.02.10.00, 119.88 fps): its value is the camera clock's time of day at the
# first frame, counted in frames at the nominal rate (120 per timecode second) while the video runs at the true rate,
# so real seconds = timecode frames / 119.88. With the camera clock measured against the PC clock (clock_from_reads)
# this places the first frame on the PC clock: start beeps heard in three cameras' audio agreed between the cameras
# within about 6 ms. Other frame rates follow the same rule by assumption (not measured).

def pc_tod(t):
    """PC local time of day (s) at unix time t; the GUI sets the camera clock to PC local time (set_clock)."""
    lt = time.localtime(t)
    return lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec + (t % 1.0)


def clock_from_reads(reads):
    """Camera clock - PC clock (s) from back-to-back reads of the camera clock: reads = [(pc_sent, pc_answered,
    camera second of day)]. The camera's second changes between two reads, so the change happened after the earlier
    request was sent and before the later answer came: offset in [s1 - tod(answered1), s1 - tod(sent0)]. Every
    change narrows the interval. Returns {offset_s, bound_s (half the interval), edges, rtt_ms, unix} or None."""
    lo = hi = ref = None
    n = 0
    for (a0, _b0, s0), (_a1, b1, s1) in zip(reads, reads[1:]):
        if s1 == s0:
            continue
        v = s1 - pc_tod(a0)
        ref = v if ref is None else ref
        v -= round((v - ref) / 86400.0) * 86400.0          # midnight between the reads
        lo = v - (b1 - a0) if lo is None else max(lo, v - (b1 - a0))
        hi = v if hi is None else min(hi, v)
        n += 1
    if not n or lo > hi:                                    # no change seen, or the clock jumped (set meanwhile)
        return None
    off = (lo + hi) / 2
    off -= round(off / 86400.0) * 86400.0
    return {"offset_s": round(off, 4), "bound_s": round((hi - lo) / 2, 4), "edges": n,
            "rtt_ms": round(1e3 * min(b - a for a, b, _s in reads), 1), "unix": round(reads[-1][1], 3)}


TC_RE = re.compile(r"timecode\s*:\s*(\d+):(\d\d):(\d\d)([:;.])(\d+)")
FPS_RE = re.compile(r"Video:.*?(\d+(?:\.\d+)?) fps")


def parse_timecode(banner):
    """{tc, fps, tod_s} from ffmpeg's banner of an MP4 (tod_s = camera time of day of the first frame), or
    {error}. Drop-frame timecode (';') is not handled: not seen on the HERO13."""
    m = TC_RE.search(banner or "")
    if not m:
        return {"error": "no timecode in the video"}
    h, mi, s, sep, f = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4), int(m.group(5))
    tc = f"{h:02d}:{mi:02d}:{s:02d}{sep}{f:02d}"
    if sep != ":":
        return {"tc": tc, "error": "drop-frame timecode is not handled"}
    fm = FPS_RE.search(banner)
    if not fm:
        return {"tc": tc, "error": "no frame rate in the video"}
    fps = float(fm.group(1))
    n = max(1, round(fps))
    real = n * 1000.0 / 1001.0 if abs(fps - n * 1000.0 / 1001.0) < 0.005 else fps     # 119.88 = 120000 / 1001
    return {"tc": tc, "fps": fps, "tod_s": round(((h * 3600 + mi * 60 + s) * n + f) / real, 4)}


def video_timecode(path, exe=None):
    """parse_timecode() of a video file, read with ffmpeg (the copy the GUI already uses for Review)."""
    import subprocess
    import video_h264
    exe = exe or video_h264.find_ffmpeg()
    if not exe:
        return {"error": "ffmpeg not found (imageio-ffmpeg)"}
    try:
        r = subprocess.run([exe, "-hide_banner", "-i", path], capture_output=True, text=True, errors="replace",
                           timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as e:
        return {"error": f"ffmpeg: {_err(e)}"}
    return parse_timecode(r.stderr)


def timecode_start(tod_s, offset_s, t_ref):
    """Unix time (PC clock) of a first frame at camera time of day tod_s, camera clock = PC + offset_s; the day is
    the one that puts it closest to t_ref (the start request)."""
    lt = time.localtime(t_ref)
    midnight = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    base = midnight + tod_s - offset_s
    return min((base + k * 86400.0 for k in (-1, 0, 1)), key=lambda t: abs(t - t_ref))


# Lab thresholds, no source: a timecode start earlier than the start request by more than TC_EARLY_S (a first frame
# cannot come before the request; the margin covers the clock measurement's bound) or later than "encoding seen" by
# more than TC_LATE_S is not used (a clock that moved since it was measured, or a timecode rule that does not hold
# for that camera / frame rate). On 2026-12-11 the first frame came 0.56 to 1.36 s after the request and before
# "encoding seen" in every WiFi trial with a valid clock (three HERO13 on the lab PC's Windows mobile hotspot).
TC_EARLY_S = 0.1
TC_LATE_S = 0.5
CLOCK_SECS = 6.0          # length of one clock measurement (2026-12-11: 4 to 8 s gave +-26 to 41 ms over WiFi)
CLOCK_MOVE_S = 0.02      # lab threshold: before / after measurements further apart than their bounds + this = moved
CLOCK_EVERY_S = 300.0     # lab choice: measure again while idle after this long (clock drift not measured)


class GoPro:
    wired = True                    # on the USB cable: wired control has to be enabled (and can be reset)

    def __init__(self, ip):
        self.ip = ip
        self.base = f"http://{ip}" if ":" in ip else f"http://{ip}:{PORT}"
        self.info = {}          # model, serial, firmware (from /gopro/camera/info)
        self.state = {}         # last status dict
        self.online = False
        self.error = ""
        self.last_seen = 0.0
        self.usb_ok = False     # wired USB control enabled
        self.seen = False       # answered at least once (IMU Wireless: Hyper-V / WSL adapters also use 172.2X.1YZ.n)
        self.clock = None       # last clock_offset() result
        self.clock_busy = False
        self.clock_try = 0.0    # time of the last clock_offset() attempt

    def _open(self, path, timeout):
        return urllib.request.urlopen(self.base + path, timeout=timeout)

    def _conn(self, timeout):
        """One kept-open connection (clock_offset: a new connection per read would add a handshake to each)."""
        u = urllib.parse.urlsplit(self.base)
        return http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout), {}

    def clock_offset(self, secs=6.0, abort=None):
        """Camera clock - PC clock: reads GET /gopro/camera/get_date_time (whole seconds) back to back for `secs`
        and narrows the offset at each change of the camera's second (clock_from_reads). Over WiFi on 2026-12-11 the
        fastest read took 45 to 55 ms and 4 to 8 s gave about +-26 to 41 ms. abort(): stop early (a start)."""
        h, hdr = self._conn(5.0)
        reads = []
        try:
            end = time.time() + secs
            while time.time() < end and not (abort and abort()):
                a = time.time()
                h.request("GET", "/gopro/camera/get_date_time", headers=hdr)
                r = h.getresponse()
                body = r.read()
                b = time.time()
                if r.status != 200:
                    raise RuntimeError(f"get_date_time: HTTP {r.status}")
                hh, mm, ss = (int(x) for x in str(json.loads(body or b"{}").get("time", "")).split("_"))
                reads.append((a, b, hh * 3600 + mm * 60 + ss))
        finally:
            h.close()
        return clock_from_reads(reads)

    def _get(self, path, timeout=3.0, raw=False):
        with self._open(path, timeout) as r:
            data = r.read()
        if raw:
            return data
        try:
            return json.loads(data or b"{}")
        except ValueError:
            return {}

    # ---- control ----
    def enable_usb(self):
        self._get("/gopro/camera/control/wired_usb?p=1")
        self.usb_ok = True

    def reset_usb(self):
        """Wired control off and on again. A HERO13 that has been on USB for a while can answer every shutter start
        with HTTP 500 although its state says idle, ready and USB-controlled (seen 2026-12-07 on three cameras;
        enabling again without disabling first does not help, this does)."""
        self._get("/gopro/camera/control/wired_usb?p=0")
        time.sleep(0.3)
        self.enable_usb()
        time.sleep(0.3)

    def keep_alive(self):
        self._get("/gopro/camera/keep_alive", timeout=2.0)

    def shutter(self, on):
        self._get("/gopro/camera/shutter/" + ("start" if on else "stop"), timeout=3.0)

    # ---- video settings (USB: no capability query, the camera refuses what it cannot do) ----
    def get_settings(self, ids):
        st = self._get("/gopro/camera/state", timeout=3.0).get("settings", {})
        return {str(k): st.get(str(k)) for k in ids}

    def get_caps(self, ids):
        return None

    def set_setting(self, sid, value):
        self._get(f"/gopro/camera/setting?setting={sid}&option={value}")

    def video_mode(self):
        self._get("/gopro/camera/presets/set_group?id=1000")

    def set_clock(self, t=None):
        """Camera clock = PC local time, so the file times on the SD card match the trials."""
        lt = time.localtime(t or time.time())
        self._get(f"/gopro/camera/set_date_time?date={lt.tm_year}_{lt.tm_mon}_{lt.tm_mday}"
                  f"&time={lt.tm_hour}_{lt.tm_min}_{lt.tm_sec}")

    def poll(self):
        st = self._get("/gopro/camera/state", timeout=2.0).get("status", {})
        self.state = {k: st.get(k) for k in (ST_BUSY, ST_ENCODING, ST_VIDEO_SECS, ST_SD_STATUS,
                                              ST_SD_FREE_KB, ST_BATTERY_PCT)}
        self.online, self.error, self.last_seen, self.seen = True, "", time.time(), True
        return self.state

    def load_info(self):
        try:
            self.info = self._get("/gopro/camera/info", timeout=2.0) or {}
        except Exception:
            self.info = {}

    @property
    def encoding(self):
        return bool(self.state.get(ST_ENCODING))

    @property
    def busy(self):
        return bool(self.state.get(ST_BUSY))

    @property
    def serial(self):
        return str(self.info.get("serial_number") or "")

    # ---- media ----
    def media_list(self):
        """{'DIR/FILE': {"cre": creation time (camera clock, s), "s": bytes}} of every file on the SD card."""
        out = {}
        for d in self._get("/gopro/media/list", timeout=5.0).get("media", []):
            for f in d.get("fs", []):
                try:
                    out[f"{d.get('d')}/{f.get('n')}"] = {"cre": int(f.get("cre") or 0), "s": int(f.get("s") or 0)}
                except (TypeError, ValueError):
                    pass
        return out

    def media_files(self):
        """Set of 'DIR/FILE' on the SD card."""
        out = set()
        for d in self._get("/gopro/media/list", timeout=5.0).get("media", []):
            for f in d.get("fs", []):
                out.add(f"{d.get('d')}/{f.get('n')}")
        return out

    def screennail(self, rel):
        """JPEG of a file on the SD card: GET /gopro/media/screennail?path=DIR/FILE (Open GoPro HTTP API; GoPro's
        own SDK, open_gopro/api/http_commands.py get_screennail; the smaller thumbnail is /gopro/media/thumbnail)."""
        return self._get("/gopro/media/screennail?path=" + urllib.parse.quote(rel), timeout=10.0, raw=True)

    def download(self, rel, dest, progress=None):
        """Download one file; progress(bytes_done, bytes_total). Writes to dest.part, then renames."""
        tmp = dest + ".part"
        try:
            with self._open(f"/videos/DCIM/{rel}", 30) as r:
                total = int(r.headers.get("Content-Length") or 0)
                done = 0
                with open(tmp, "wb") as fh:
                    while True:
                        chunk = r.read(1 << 20)
                        if not chunk:
                            break
                        fh.write(chunk)
                        done += len(chunk)
                        if progress:
                            progress(done, total)
            if total and done != total:
                raise OSError(f"{rel}: {done} of {total} bytes")
        except Exception:
            try:                            # no half file next to the trial
                os.remove(tmp)
            except OSError:
                pass
            raise
        os.replace(tmp, dest)
        return done


class CohnGoPro(GoPro):
    """A camera on the WiFi network (COHN): the same HTTP paths, over HTTPS with Basic credentials.

    TLS: the camera is its own certificate authority ("The camera acts as the Root Certificate Authority in creating
    the COHN certificate", BLE specification, COHN); the root certificate from the setup is the only one trusted
    here, so only that camera passes. The host name is not compared: the camera's certificate carries the address
    it had when it was made, and a router can hand out another one later; the root certificate already identifies
    the camera. Timeouts are longer than on the cable (a TLS handshake over WiFi per request)."""
    wired = False

    def __init__(self, ip, creds):
        super().__init__(ip)
        self.base = f"https://{ip}"
        self.creds = creds or {}
        self.usb_ok = False
        tok = base64.b64encode(f"{self.creds.get('username', '')}:{self.creds.get('password', '')}".encode()).decode()
        self.headers = {"Authorization": "Basic " + tok}
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.ctx.check_hostname = False
        self.ctx.verify_mode = ssl.CERT_REQUIRED
        self.ctx_error = ""
        try:
            self.ctx.load_verify_locations(cadata=self.creds.get("cert") or "")
        except Exception as e:                  # no / broken certificate: every request fails with this text
            self.ctx_error = f"no usable certificate from the WiFi setup ({_err(e)}): run the setup again"

    def _open(self, path, timeout):
        if self.ctx_error:
            raise RuntimeError(self.ctx_error)
        req = urllib.request.Request(self.base + path, headers=self.headers)
        return urllib.request.urlopen(req, timeout=max(timeout, 5.0), context=self.ctx)

    def _conn(self, timeout):
        if self.ctx_error:
            raise RuntimeError(self.ctx_error)
        u = urllib.parse.urlsplit(self.base)
        return (http.client.HTTPSConnection(u.hostname, u.port or 443, timeout=timeout, context=self.ctx),
                dict(self.headers))

    def enable_usb(self):                       # nothing to enable: the credentials are the permission
        self.usb_ok = True

    def reset_usb(self):
        pass


class GoProRig:
    """All GoPros (USB cable or WiFi / COHN): discovery, keep-alive/status polling, start/stop, download."""

    def __init__(self, log, cfg=None):
        self.log = log                      # log(level, text, source)
        self.cfg = {"enabled": False, "transport": "usb", "download": True, "require": False,
                    "names": {}, "manual_ips": []}
        self.cfg.update(cfg or {})
        if self.cfg.get("transport") not in ("usb", "cohn"):
            self.cfg["transport"] = "usb"
        co = self.cfg.get("cohn") if isinstance(self.cfg.get("cohn"), dict) else {}
        # password: the WiFi key, kept so that cameras can be (re)joined without asking (user, 2026-12-11: "save the
        # mobile hotspot network name and WiFi key"); settings.json only, never sent to the page (public_cfg).
        # source: "hotspot" = the network follows this PC's Windows mobile hotspot (hotspot.py), "manual" = typed in
        # the GUI, "" = saved before 2026-12-11 (treated like "hotspot" once a hotspot is found).
        self.cfg["cohn"] = {"ssid": str(co.get("ssid") or ""), "cams": dict(co.get("cams") or {}),
                            "password": str(co.get("password") or ""),
                            "source": co.get("source") if co.get("source") in ("hotspot", "manual") else ""}
        self.cfg["auto"] = bool(self.cfg.get("auto", True))
        self.cohn_ble = None                # module with scan() / provision() (gopro_cohn; the simulator sets its own)
        self.cohn_job = None                # WiFi setup in progress or last result, for the GUI
        self.hotspot = None                 # object with query(start, keep_on) (hotspot.py; server sets it on Windows)
        self.hot = None                     # last hotspot status without the key (hotspot.public), for the GUI
        self.hot_every_s = 30.0             # hotspot check interval (lab choice: a camera waits at most this long)
        self.auto_every_s = 60.0            # Bluetooth rescan interval while a set-up camera is unreachable (lab choice)
        self._hot_t = self._auto_t = 0.0
        self._auto_errs = {}                # camera -> last automatic setup error (logged once per new reason)
        self._auto_next = {}                # camera -> earliest time of its next automatic Bluetooth try
        self.neighbors = neighbors          # MAC -> address on this PC's networks (tests set their own)
        self._nb_t = 0.0
        self.on_cfg = None                  # called with the cfg after the WiFi setup changed it (server: save)
        self.ble_names = {}                 # BLE address -> advertised name
        self.cams = {}                      # ip -> GoPro
        self.lock = threading.RLock()
        self.busy = threading.Event()       # start/stop in progress: the poller stays quiet
        self.rec = None                     # current take: {"t_start", "cams": {name: {...}}, "before": {...}}
        self.last_take = None               # last finished take summary (for the GUI)
        self.downloads = {}                 # name -> {"file", "done", "total", "state", "error"}
        self.pool = ThreadPoolExecutor(max_workers=12, thread_name_prefix="gopro")   # 6 x (copy + clock)
        self.clock_after = {}               # name -> (trial folder, future of the clock measurement after its stop)
        self._stop = False
        self._reset = False                 # transport changed: the poller drops all cameras
        self.action = ""                    # "rescan" / "pair" / "settings" / "apply" requested from the GUI
        self.apply_values = {}              # {"2": 9, ...} for "apply"
        self.cam_cfg = {}                   # name -> {"current": {...}, "caps": {...} or None, "error": ""}
        self.cfg.setdefault("video", {})    # wanted video settings, applied to every camera that connects
        self.scan_s = 4.0                   # Bluetooth scan length
        self.want = False                   # connect only after the GUI's Connect (or Pair) button
        self.on_copied = None               # called (trial folder, file name) after each file copied into video/
        threading.Thread(target=self._poller, name="gopro-poll", daemon=True).start()
        threading.Thread(target=self._auto, name="gopro-auto", daemon=True).start()

    # ---------------- discovery / polling ----------------
    def name_of(self, cam):
        names = self.cfg.get("names") or {}
        if cam.serial and cam.serial in names:
            return names[cam.serial]
        with self.lock:
            order = sorted(ip for ip, c in self.cams.items() if c.seen)
        return f"cam{order.index(cam.ip) + 1}" if cam.ip in order else cam.ip

    @property
    def ble(self):
        return self.cfg.get("transport") == "ble"

    @property
    def cohn(self):
        return self.cfg.get("transport") == "cohn"

    @property
    def link_name(self):
        return "WiFi" if self.cohn else "USB"

    def _candidate_ips(self):
        if self.ble:
            import gopro_ble
            try:
                for addr, name in gopro_ble.scan(self.scan_s):
                    self.ble_names[addr] = name
            except Exception as e:
                if not getattr(self, "_scan_warned", False):
                    self.log("warn", f"Bluetooth scan failed: {_err(e)}", "gopro")
                    self._scan_warned = True
            return set(self.ble_names)       # once seen, keep trying (connected cameras stop advertising)
        if self.cohn:                        # the cameras of the WiFi setup, at the addresses they reported
            self._readdress()
            return {str(c.get("ip")) for c in self.cfg["cohn"]["cams"].values() if c.get("ip")}
        ips = {ip.rsplit(".", 1)[0] + ".51" for ip in local_usb_ips()}
        for x in self.cfg.get("manual_ips") or []:
            ips.add(str(x).strip())
        return {ip for ip in ips if ip}

    def _readdress(self):
        """A set-up camera that does not answer at its saved address may have a new one (DHCP of the hotspot or
        router): look its MAC up in the neighbour table and take the address found there."""
        with self.lock:
            on = {c.ip for c in self.cams.values() if c.online}
        lost = {n: c for n, c in self.cfg["cohn"]["cams"].items() if c.get("ip") not in on and c.get("mac")}
        if not lost or time.time() - self._nb_t < 10.0:
            return
        self._nb_t = time.time()
        table = self.neighbors() or {}
        moved = False
        for name, c in lost.items():
            ip = table.get(str(c["mac"]).lower().replace(":", "").replace("-", ""))
            if ip and ip != c.get("ip"):
                self.log("info", f"{name}: found at {ip} by its MAC (was {c.get('ip')})", "gopro")
                with self.lock:
                    old = self.cams.pop(c.get("ip"), None)
                if old is not None and hasattr(old, "close"):
                    old.close()
                c["ip"], moved = ip, True
        if moved and self.on_cfg:
            self.on_cfg(self.cfg)

    def _new_cam(self, key):
        if self.ble:
            import gopro_ble
            return gopro_ble.BleGoPro(key, self.ble_names.get(key, ""))
        if self.cohn:
            creds = next((c for c in self.cfg["cohn"]["cams"].values() if c.get("ip") == key), {})
            cam = CohnGoPro(key, creds)
            cam.seen = True                  # a set-up camera is listed (as offline) even before it answers
            return cam
        return GoPro(key)

    def discover(self):
        found = self._candidate_ips()
        with self.lock:
            for ip in found - set(self.cams):
                self.cams[ip] = self._new_cam(ip)
            for ip in set(self.cams) - found:
                if not self.cams[ip].online:
                    del self.cams[ip]
        return found

    def _drop_all(self):
        with self.lock:
            cams, self.cams = list(self.cams.values()), {}
        for c in cams:
            if hasattr(c, "close"):
                c.close()

    def _connect_one(self, cam):
        was = cam.online
        try:
            if not cam.usb_ok:
                cam.enable_usb()
                cam.load_info()
            cam.keep_alive()
            cam.poll()
            if not was and not cam.encoding:
                try:                          # video presets, or the shutter would take photos (IMU Wireless addition)
                    cam.video_mode()
                except Exception as e:
                    self.log("warn", f"{self.name_of(cam)}: could not switch to video: {_err(e)}", "gopro")
                try:
                    cam.set_clock()
                except Exception as e:
                    self.log("warn", f"{self.name_of(cam)}: could not set the camera clock: {_err(e)}", "gopro")
                cam.clock = None              # set again: measure it again (video start from the timecode)
                self.pool.submit(self._measure, cam, True)
                if self.cohn and cam.serial:  # remember which camera this is (shown while it is off)
                    for c in self.cfg["cohn"]["cams"].values():
                        if c.get("ip") == cam.ip and c.get("serial") != cam.serial:
                            c["serial"] = cam.serial
                            if self.on_cfg:
                                self.on_cfg(self.cfg)
                if self.cfg.get("video"):     # same video settings on every camera
                    err = self._apply_one(cam, self.cfg["video"])
                    if err:
                        self.log("warn", f"camera settings not applied - {err}", "gopro")
                else:
                    self._read_one(cam)
            if not was:
                model = cam.info.get("model_name", "GoPro")
                label = cam.serial if cam.serial.startswith("GoPro") else f"serial {cam.serial}"
                self.log("info", f"{self.name_of(cam)}: {model} at {cam.ip}"
                                 + (f" ({label})" if cam.serial else ""), "gopro")
        except Exception as e:
            cam.online, cam.usb_ok = False, False
            cam.error = _err(e)
            if was:
                self.log("warn", f"{self.name_of(cam)} at {cam.ip} lost: {cam.error}", "gopro")
            elif self.ble and not getattr(cam, "warned", False) and cam.error != "waiting to retry":
                cam.warned = True             # first failure only: the camera may be off or not paired
                hint = ("" if "pairing mode" in cam.error else
                        " - is the camera on? It is retried automatically, or press Connect")
                self.log("warn", f"{cam.serial or cam.ip}: Bluetooth connect failed ({cam.error}){hint}", "gopro")

    def _poller(self):
        last_disc = 0.0
        while not self._stop:
            if self._reset:
                self._reset = False
                self._drop_all()
                self.ble_names, self.cam_cfg, last_disc = {}, {}, 0.0
                if self.action == "disconnect":
                    self.log("info", "GoPro: cameras disconnected", "gopro")
                    self.action = ""
            if self.cfg.get("enabled") and not self.busy.is_set() and self.action in ("settings", "apply"):
                act, cams = self.action, self.online()
                if act == "apply":
                    vals = dict(self.apply_values)
                    errs = [e for e in self.pool.map(lambda c: self._apply_one(c, vals), cams) if e]
                    want = ", ".join(f"{n} {video_label(i, vals[str(i)])}" for i, n, _l in VIDEO_SETTINGS
                                     if str(i) in vals)
                    self.log("warn" if errs else "info", f"camera settings {want}: "
                             + ("; ".join(errs) if errs else f"applied to {len(cams)} camera(s)"), "gopro")
                else:
                    list(self.pool.map(self._read_one, cams))
                self.action = ""
            if self.cfg.get("enabled") and self.want and not self.busy.is_set():
                act = self.action
                now = time.time()
                if act or now - last_disc > (15.0 if self.ble else 5.0):
                    before = {self.name_of(c) for c in self.online()}
                    self.scan_s = 8.0 if act == "pair" else 4.0
                    self.discover()
                    last_disc = now
                    if act:                   # retry every camera now, with fresh warnings
                        with self.lock:
                            for c in self.cams.values():
                                c.last_try, c.warned = 0.0, False
                with self.lock:
                    cams = list(self.cams.values())
                list(self.pool.map(self._connect_one, cams))
                if not self.rec:              # keep the camera clock measurement fresh while idle
                    for c in self.online():
                        if not c.clock_busy and time.time() - c.clock_try > CLOCK_EVERY_S:
                            self.pool.submit(self._measure, c)
                if act:
                    now_on = [self.name_of(c) for c in self.online()]
                    new = [n for n in now_on if n not in before]
                    off = [self.name_of(c) for c in cams if not c.online and c.seen]
                    self.log("info", f"GoPro {act}: {len(now_on)} connected"
                                     + (f" (new: {', '.join(new)})" if new else "")
                                     + (f"; not connected: {', '.join(off)}" if off else "")
                                     + ("" if any(c.seen for c in cams) else "; no camera found - is it on"
                                        + (" and in pairing mode?" if act == "pair" else "?")), "gopro")
                    self.action = ""
            time.sleep(2.0)

    # ---------------- camera clock (video start from the timecode) ----------------
    def _measure(self, cam, announce=False, wait=False):
        """Measure camera clock - PC clock (GoPro.clock_offset) into cam.clock; stops early when a start or stop
        begins. Returns the result or None."""
        end = time.time() + (CLOCK_SECS + 10.0 if wait else 0.0)
        while cam.clock_busy and time.time() < end:     # an idle measurement still running: let it finish
            time.sleep(0.1)
        if cam.clock_busy:
            return None
        cam.clock_busy, cam.clock_try = True, time.time()
        try:
            c = cam.clock_offset(CLOCK_SECS, abort=lambda: self.busy.is_set() or self._stop)
            if c is None:
                return None
            if (not wait and cam.clock and c["bound_s"] > cam.clock["bound_s"]
                    and time.time() - cam.clock["unix"] < 60):
                return cam.clock              # a recent, tighter result stays
            cam.clock = c
            if announce:
                self.log("info", f"{self.name_of(cam)}: camera clock {1e3 * c['offset_s']:+.0f} ms from the PC "
                                 f"(+-{1e3 * c['bound_s']:.0f} ms)", "gopro")
            return c
        except Exception as e:
            if not getattr(cam, "clock_warned", False):
                cam.clock_warned = True
                self.log("warn", f"{self.name_of(cam)}: camera clock not measured ({_err(e)}); the video start "
                                 "comes from the start timestamps only", "gopro")
            return None
        finally:
            cam.clock_busy = False

    def _measure_after(self, name, cam, session_dir):
        clk = self._measure(cam, wait=True)
        if clk:
            self._write(session_dir, {"clock_after": {name: clk}})
        return clk

    def _timecode(self, name, session_dir, fname):
        """Video start on the PC clock from the first file's timecode and the camera clock measurement nearest the
        trial (before the start or after the stop, whichever is tighter): video.json "timecode": {cam: {...}}."""
        try:
            with open(os.path.join(session_dir, "video", "video.json"), encoding="utf-8") as f:
                vj = json.load(f)
        except (OSError, ValueError):
            return
        r = (vj.get("start") or {}).get(name) or {}
        job = self.clock_after.get(name)
        if job and job[0] == session_dir:   # the measurement after the stop, running next to the download
            try:
                job[1].result(timeout=CLOCK_SECS + 20.0)
            except Exception:
                pass
            try:
                with open(os.path.join(session_dir, "video", "video.json"), encoding="utf-8") as f:
                    vj = json.load(f)
            except (OSError, ValueError):
                return
        before, after = r.get("clock"), (vj.get("clock_after") or {}).get(name)
        out = video_timecode(os.path.join(session_dir, "video", fname))
        clocks = [c for c in (before, after) if c]
        if not out.get("error") and not clocks:
            out["error"] = "camera clock not measured"
        if not out.get("error") and r.get("t_send_unix"):
            c = min(clocks, key=lambda x: x["bound_s"])
            t0 = timecode_start(out["tod_s"], c["offset_s"], r["t_send_unix"])
            hi = r.get("t_encoding_unix") or r.get("t_ack_unix") or r["t_send_unix"]
            ok = r["t_send_unix"] - TC_EARLY_S <= t0 <= hi + TC_LATE_S
            out.update(t0_unix=round(t0, 4), after_send_ms=round(1e3 * (t0 - r["t_send_unix"]), 1),
                       offset_ms=round(1e3 * c["offset_s"], 1), bound_ms=round(1e3 * c["bound_s"], 1),
                       clock="before start" if c is before else "after stop", ok=ok)
            moved = False
            if before and after:          # how far the camera clock moved during the trial
                ch = after["offset_s"] - before["offset_s"]
                out["clock_change_ms"] = round(1e3 * ch, 1)
                moved = abs(ch) > before["bound_s"] + after["bound_s"] + CLOCK_MOVE_S
            if moved:                     # which of the two held at the start is unknown
                out["ok"] = False
                out["error"] = f"the camera clock moved {out['clock_change_ms']:+.0f} ms during the trial: not used"
            elif not ok:
                out["error"] = (f"timecode start {out['after_send_ms']:+.0f} ms from the start request, outside the "
                                "start timestamps: not used")
        self._write(session_dir, {"timecode": {name: out}})
        if out.get("error"):
            self.log("warn", f"{name}: video start from the timecode: {out['error']}", "gopro")
        else:
            self.log("info", f"{name}: first frame {out['after_send_ms']:.0f} ms after the start request "
                             f"(timecode {out['tc']}, camera clock +-{out['bound_ms']:.0f} ms)", "gopro")

    # ---------------- video settings ----------------
    def _read_one(self, cam):
        n = self.name_of(cam)
        try:
            cur = cam.get_settings(VIDEO_IDS)
            try:
                caps = cam.get_caps(VIDEO_IDS)
            except Exception:
                caps = None
            self.cam_cfg[n] = {"current": cur, "caps": caps, "error": ""}
        except Exception as e:
            self.cam_cfg.setdefault(n, {"current": {}, "caps": None})["error"] = _err(e)

    def _apply_one(self, cam, values):
        """Video mode, then each setting in order (resolution first). Returns an error text or ''."""
        n, errs = self.name_of(cam), []
        try:
            cam.video_mode()
        except Exception as e:
            errs.append(f"video mode: {_err(e)}")
        for sid, name, _labels in VIDEO_SETTINGS:
            v = values.get(str(sid))
            if v is None:
                continue
            try:
                cam.set_setting(sid, int(v))
            except Exception as e:
                errs.append(f"{name} {video_label(sid, int(v))}: {_err(e)}")
        time.sleep(1.5)                     # the camera reports a new value ~1 s after accepting it
        self._read_one(cam)
        return f"{n}: " + ", ".join(errs) if errs else ""

    def set_video(self, values):
        """Remember the wanted settings and apply them to all connected cameras (in the poller)."""
        if not self.cfg.get("enabled"):
            raise RuntimeError("turn on Record video first")
        vals = {str(k): int(v) for k, v in (values or {}).items() if str(k) in map(str, VIDEO_IDS) and v not in ("", None)}
        if not vals:
            raise RuntimeError("no setting given")
        self.cfg["video"] = {**self.cfg.get("video", {}), **vals}
        self.apply_values = dict(self.cfg["video"])
        self.action = "apply"
        return self.cfg

    def video_view(self):
        """For the GUI: settings, per-camera current values, and the options all cameras accept now."""
        names = [c["name"] for c in self.snapshot_cams()]
        out = []
        for sid, label, labels in VIDEO_SETTINGS:
            k = str(sid)
            cur = {n: self.cam_cfg.get(n, {}).get("current", {}).get(k) for n in names}
            caps = [self.cam_cfg.get(n, {}).get("caps") for n in names if self.cam_cfg.get(n)]
            if caps and all(c is not None for c in caps):
                allowed = set(caps[0].get(k) or [])
                for c in caps[1:]:
                    allowed &= set(c.get(k) or [])
                opts = [v for v in labels if v in allowed] + sorted(v for v in allowed if v not in labels)
            else:
                opts = list(labels)
            out.append({"id": sid, "name": label, "current": cur,
                        "options": [{"v": v, "label": video_label(sid, v)} for v in opts],
                        "wanted": self.cfg.get("video", {}).get(k)})
        errs = {n: c["error"] for n, c in self.cam_cfg.items() if c.get("error")}
        return {"settings": out, "errors": errs}

    def request(self, act):
        """'connect': look for cameras and connect (nothing connects until this is pressed).
        'pair': longer Bluetooth scan, then pair any camera in pairing mode.
        'disconnect': drop every camera. 'settings': read the video settings of every camera."""
        if act == "rescan":
            act = "connect"
        if act not in ("connect", "pair", "disconnect", "settings"):
            raise ValueError(act)
        if act == "disconnect":
            self.want, self.action, self._reset = False, "disconnect", True
            return
        if not self.cfg.get("enabled"):
            raise RuntimeError("turn on Record video first")
        if act == "pair" and not self.ble:
            raise RuntimeError("pairing is for Bluetooth; USB cameras need no pairing")
        if act in ("connect", "pair"):
            self.want = True
        self.action = act

    def online(self):
        with self.lock:
            return [c for c in self.cams.values() if c.online]

    # ---------------- recording ----------------
    def start_all(self, unix, session_dir, only=None):
        """Start every online camera at once (only: these camera names, e.g. the lens recording of one camera).
        Returns the per-camera timing; raises if 'require' and any fail."""
        if not self.cfg.get("enabled"):
            return None
        self.busy.set()
        try:
            cams = self.online()
            if only is not None:
                cams = [c for c in cams if self.name_of(c) in only]
                if not cams:
                    raise RuntimeError(f"camera {', '.join(only)} is not connected")
            if not cams:
                msg = ("no GoPro connected (Settings > GoPro cameras > Connect)" if not self.want
                       else "no GoPro connected")
                if self.cohn and not self.cfg["cohn"]["cams"]:
                    msg = "no GoPro set up for WiFi (Settings > GoPro cameras > Set up cameras)"
                if self.cfg.get("require"):
                    raise RuntimeError(msg)
                self.log("warn", msg + "; recording without video", "gopro")
                return None
            for c in cams:
                if c.encoding:
                    try:
                        c.shutter(False)        # stray recording from the remote: stop it first
                        time.sleep(1.0)
                    except Exception:
                        pass
            before = dict(zip([self.name_of(c) for c in cams],
                              self.pool.map(_safe_media, cams)))

            def go(c):
                cur = self.cam_cfg.get(self.name_of(c), {}).get("current", {})
                r = {"ip": c.ip, "serial": c.serial, "model": c.info.get("model_name", ""), "link": self.link_name,
                     "settings": {name: video_label(sid, cur.get(str(sid))) for sid, name, _l in VIDEO_SETTINGS
                                  if cur.get(str(sid)) is not None}}
                if c.clock:
                    r["clock"] = dict(c.clock)      # camera clock - PC, measured before this start
                r["t_send_unix"] = unix()
                try:
                    try:
                        c.shutter(True)
                    except urllib.error.HTTPError as e:
                        if e.code != 500 or not getattr(c, "wired", False):
                            raise
                        c.reset_usb()               # the camera refused: wired control off / on, then once more
                        r["retried"] = "HTTP 500, wired USB control reset"
                        r["t_send_unix"] = unix()
                        c.shutter(True)
                    r["t_ack_unix"] = unix()
                    r["ok"] = True
                except Exception as e:
                    r["t_ack_unix"], r["ok"], r["error"] = unix(), False, _err(e)
                return r

            res = dict(zip([self.name_of(c) for c in cams], self.pool.map(go, cams)))
            # confirm each camera is really encoding (status 10), up to 3 s
            end = time.time() + 3.0
            pending = {n for n, r in res.items() if r["ok"]}
            byname = {self.name_of(c): c for c in cams}
            while pending and time.time() < end:
                for n in list(pending):
                    try:
                        if byname[n].poll() and byname[n].encoding:
                            res[n]["t_encoding_unix"] = unix()
                            pending.discard(n)
                    except Exception:
                        pass
                time.sleep(0.05)
            for n in pending:
                res[n]["ok"], res[n]["error"] = False, "camera did not start encoding"
            again = [n for n, r in res.items() if r.get("retried") and r["ok"]]
            if again:
                self.log("info", f"{', '.join(again)}: refused the start (HTTP 500); started after a reset of the wired "
                                 "USB control", "gopro")
            bad = [f"{n}: {r.get('error')}" for n, r in res.items() if not r["ok"]]
            if bad:
                msg = "GoPro start failed - " + "; ".join(bad)
                if self.cfg.get("require"):
                    self._stop_cams([byname[n] for n, r in res.items() if r["ok"]])
                    raise RuntimeError(msg)
                self.log("warn", msg, "gopro")
            okn = [n for n, r in res.items() if r["ok"]]
            if okn:
                spread = max(res[n]["t_ack_unix"] for n in okn) - min(res[n]["t_send_unix"] for n in okn)
                self.log("info", f"GoPro recording: {', '.join(okn)} (commands within {spread * 1e3:.0f} ms)", "gopro")
            self.rec = {"dir": session_dir, "cams": res, "before": before}
            self._write(session_dir, {"start": res})
            return res
        finally:
            self.busy.clear()

    def _stop_cams(self, cams):
        for c in cams:
            try:
                c.shutter(False)
            except Exception:
                pass

    def stop_all(self, unix):
        """Stop the cameras of the current take; downloads start in the background."""
        take, self.rec = self.rec, None
        if not take:
            return None
        self.busy.set()
        try:
            with self.lock:
                byname = {self.name_of(c): c for c in self.cams.values()}
            names = [n for n, r in take["cams"].items() if r.get("ok") and n in byname]

            def halt(n):
                c = byname[n]
                r = {"t_send_unix": unix()}
                try:
                    c.shutter(False)
                    r["t_ack_unix"], r["ok"] = unix(), True
                except Exception as e:
                    r["t_ack_unix"], r["ok"], r["error"] = unix(), False, _err(e)
                return r

            res = dict(zip(names, self.pool.map(halt, names)))
            for n, r in res.items():
                if not r["ok"]:
                    self.log("warn", f"{n}: stop failed: {r.get('error')}", "gopro")
            self.log("info", "GoPro stopped: " + ", ".join(n for n, r in res.items() if r["ok"]), "gopro")
            self._write(take["dir"], {"stop": res})
            self.last_take = {"dir": take["dir"], "cams": names}
        finally:
            self.busy.clear()
        if self.ble:
            self._write(take["dir"], {"files": {n: {"note": "Bluetooth: copy the video from the SD card"}
                                                for n in names}})
        else:                               # find the trial's files now; copy them now or later (Fetch video)
            for n in names:                 # the camera clock again right after the trial, next to the download
                self.clock_after[n] = (take["dir"], self.pool.submit(self._measure_after, n, byname[n], take["dir"]))
                self.pool.submit(self._fetch, n, byname[n], take, bool(self.cfg.get("download")))
        return res

    def _fetch(self, name, cam, take, download=True):
        dl = self.downloads[name] = {"file": "", "done": 0, "total": 0, "state": "waiting", "error": "",
                                     "dir": take["dir"]}
        try:
            end = time.time() + 20.0             # the camera closes the file after stop
            while time.time() < end:
                try:
                    cam.poll()
                    if not cam.encoding and not cam.busy:
                        break
                except Exception:
                    pass
                time.sleep(0.5)
            new = sorted(cam.media_files() - take["before"].get(name, set()))
            new = [f for f in new if f.upper().endswith(".MP4")]
            if not new:
                raise RuntimeError("no new video found on the SD card")
            if not download:                    # only remember where the video is (Review: Fetch video)
                trial = os.path.basename(os.path.normpath(take["dir"]))
                files = [{"file": _vname(trial, name, i, len(new)), "sd_path": rel, "state": "on card"}
                         for i, rel in enumerate(new, 1)]
                self._write(take["dir"], {"files": {name: files}})
                dl["state"] = "on card"
                return
            self._copy(name, cam, take["dir"], new, dl)
        except Exception as e:
            dl.update(state="error", error=_err(e))
            self._write(take["dir"], {"files": {name: {"error": dl["error"]}}})
            self.log("warn", f"{name}: download failed: {dl['error']} - the video stays on the SD card", "gopro")

    def _copy(self, name, cam, session_dir, paths, dl):
        """Copy the SD-card files `paths` (one video, its chapters in order) into <trial>/video/."""
        vdir = os.path.join(session_dir, "video")
        os.makedirs(vdir, exist_ok=True)
        files = []
        trial = os.path.basename(os.path.normpath(session_dir))
        t0 = time.time()

        def progress(d, t):
            if dl.get("cancel"):                # session sync cancelled: download() removes the half file
                raise RuntimeError("cancelled")
            dl.update(done=d, total=t)
        for i, rel in enumerate(paths, 1):      # long takes are split into several chapters
            # same names as video_import: <trial>_<cam>.mp4, or _chNN.mp4 per chapter
            fname = _vname(trial, name, i, len(paths))
            dl.update(file=fname, done=0, total=0, state="downloading")
            n = cam.download(rel, os.path.join(vdir, fname), progress)
            files.append({"file": fname, "sd_path": rel, "bytes": n, "state": "copied"})
            if self.on_copied:
                try:
                    self.on_copied(session_dir, fname)
                except Exception as e:
                    self.log("warn", f"{fname}: {_err(e)}", "gopro")
        dt = max(time.time() - t0, 1e-3)
        self._write(session_dir, {"files": {name: files}})
        if files:
            self._timecode(name, session_dir, files[0]["file"])
        mb = sum(f["bytes"] for f in files) / 1e6
        dl.update(state="done", bytes=int(mb * 1e6), seconds=round(dt, 1))
        self.log("info", f"{name}: downloaded {len(files)} file(s), {mb:.0f} MB in {dt:.0f} s ({mb / dt:.1f} MB/s)", "gopro")

    # ---------------- view image of one camera (step 3 Camera, lens recording; 2026-12-13) ----------------
    # User, 2026-12-13: "provide the camera's image so I know which camera I am recording with". Over WiFi (COHN)
    # the cameras give no preview stream (Open GoPro FAQ: preview over WiFi AP or USB only), so the image is the
    # camera's own still of its newest video on the SD card (screennail). take_view() records a short clip on that
    # camera first, so the image shows what it sees now.
    VIEW_CLIP_S = 1.5          # lab: long enough for the camera to write a file with a still

    def _cam(self, name):
        for c in self.online():
            if self.name_of(c) == name:
                return c
        raise RuntimeError(f"{name} is not connected")

    def view_image(self, name):
        """(JPEG bytes, {"file", "created"}) of the newest video on this camera's SD card."""
        c = self._cam(name)
        media = {k: v for k, v in c.media_list().items() if k.upper().endswith(".MP4")}
        if not media:
            raise RuntimeError(f"{name}: no video on the SD card yet (press Take view image)")
        rel = max(media, key=lambda k: (media[k]["cre"], k))
        return c.screennail(rel), {"file": rel, "created": media[rel]["cre"]}

    def take_view(self, name):
        """Record VIEW_CLIP_S on this camera alone (not a trial; the clip stays on its SD card), then its image."""
        if self.rec:
            raise RuntimeError("a recording is running")
        c = self._cam(name)
        self.busy.set()
        try:
            c.shutter(True)
            time.sleep(self.VIEW_CLIP_S)
            c.shutter(False)
            end = time.time() + 15.0               # the camera closes the file after stop
            while time.time() < end:
                try:
                    c.poll()
                    if not c.encoding and not c.busy:
                        break
                except Exception:
                    pass
                time.sleep(0.3)
        finally:
            self.busy.clear()
        return self.view_image(name)

    # ---------------- later: fetch a trial's video from the SD card (Review page) ----------------
    def fetch_trial(self, session_dir, only=None):
        """Copy a finished trial's videos from the cameras' SD cards into <trial>/video/, in the background.
        Which files: the SD paths noted at Stop (video.json "files"); for trials without them, the video whose
        creation time on the card matches the camera's start time. only: camera names to fetch (session sync:
        the cameras whose video is not in the folder yet), None = all. Returns the cameras queued."""
        p = os.path.join(session_dir, "video", "video.json")
        try:
            with open(p, encoding="utf-8") as f:
                vj = json.load(f)
        except (OSError, ValueError):
            raise RuntimeError("this trial has no GoPro record (video/video.json)") from None
        start = {n: r for n, r in (vj.get("start") or {}).items() if r.get("ok") and (only is None or n in only)}
        if not start:
            raise RuntimeError("no camera recorded this trial")
        online = self.online()
        queued, missing = [], []
        for name, r in start.items():
            cam = next((c for c in online if r.get("serial") and c.serial == r["serial"]), None)
            if cam is None:
                cam = next((c for c in online if self.name_of(c) == name and not r.get("serial")), None)
            if cam is None:
                missing.append(f"{name} ({r.get('model') or 'GoPro'} {r.get('serial') or ''})".strip())
                continue
            if (self.downloads.get(name) or {}).get("state") in ("waiting", "downloading"):
                raise RuntimeError(f"{name} is copying a video; try again when it is done")
            stop = ((vj.get("stop") or {}).get(name) or {}).get("t_send_unix")
            known = vj.get("files", {}).get(name)
            paths = [f["sd_path"] for f in known if f.get("sd_path")] if isinstance(known, list) else []
            queued.append(name)
            self.pool.submit(self._fetch_later, name, cam, session_dir, paths, r.get("t_send_unix"), stop)
        if not queued:
            raise RuntimeError("camera not connected: " + ", ".join(missing) + " (Settings → GoPro cameras → Connect)")
        if missing:
            self.log("warn", "not connected, not fetched: " + ", ".join(missing), "gopro")
        return queued

    def cancel_downloads(self, session_dir):
        """Stop the downloads into this trial (session sync: Cancel); each ends as "error: cancelled", no half file."""
        for dl in list(self.downloads.values()):
            if dl.get("dir") == session_dir and dl.get("state") in ("waiting", "downloading"):
                dl["cancel"] = True

    def _fetch_later(self, name, cam, session_dir, paths, t0, t1):
        dl = self.downloads[name] = {"file": "", "done": 0, "total": 0, "state": "waiting", "error": "", "dir": session_dir}
        try:
            media = cam.media_list()
            paths = [x for x in paths if x in media]
            if not paths:
                paths = match_video(media, t0, t1)
            if not paths:
                raise RuntimeError("the video of this trial is not on the camera's SD card (deleted, or another card)")
            self._copy(name, cam, session_dir, paths, dl)
        except Exception as e:
            dl.update(state="error", error=_err(e))
            self.log("warn", f"{name}: fetch failed: {dl['error']}", "gopro")

    def _write(self, session_dir, update):
        """Merge into <session>/video/video.json."""
        with self.lock:
            vdir = os.path.join(session_dir, "video")
            os.makedirs(vdir, exist_ok=True)
            p = os.path.join(vdir, "video.json")
            try:
                with open(p, encoding="utf-8") as f:
                    cur = json.load(f)
            except (OSError, ValueError):
                cur = {"note": "host times are PC unix seconds (same clock as imu.csv pc_time_s); events.csv has the "
                               "same times with the board time t_us; the frame-accurate offset comes from a sync tap "
                               "(tools/gopro_sync.py)"}
            for k, v in update.items():
                if isinstance(v, dict) and isinstance(cur.get(k), dict):
                    cur[k].update(v)
                else:
                    cur[k] = v
            with open(p, "w", encoding="utf-8") as f:
                json.dump(cur, f, indent=2)

    # ---------------- settings / view ----------------
    def set_cfg(self, cfg):
        for k in ("enabled", "download", "require", "auto"):
            if k in cfg:
                self.cfg[k] = bool(cfg[k])
        t = cfg.get("transport")
        if t not in (None, "usb", "cohn"):
            raise RuntimeError("the GoPros are driven over the USB cable (usb) or over WiFi (cohn)")
        if t and t != self.cfg["transport"]:    # other link: drop the cameras; nothing connects until Connect
            if self.rec:
                raise RuntimeError("stop the recording first")
            self.cfg["transport"] = t
            self.want, self.action, self._reset = False, "", True
        if isinstance(cfg.get("cohn"), dict) and "ssid" in cfg["cohn"]:
            self._set_network(cfg["cohn"]["ssid"])
        if isinstance(cfg.get("cohn"), dict) and cfg["cohn"].get("source") == "hotspot":
            self.cfg["cohn"]["source"], self._hot_t = "hotspot", 0.0     # follow the hotspot again (next check)
        if "names" in cfg and isinstance(cfg["names"], dict):
            self.cfg["names"] = {str(k): str(v).strip()[:20] for k, v in cfg["names"].items() if str(v).strip()}
        if "manual_ips" in cfg:
            self.cfg["manual_ips"] = [str(x).strip() for x in cfg["manual_ips"] if str(x).strip()]
        return self.cfg

    def public_cfg(self):
        """The settings without the cameras' certificates and passwords (those stay in settings.json; the page
        only needs to know which cameras are set up)."""
        c = dict(self.cfg)
        co = self.cfg["cohn"]
        c["cohn"] = {"ssid": co["ssid"], "source": co["source"], "has_password": bool(co["password"]),
                     "cams": [{"name": k, "ip": v.get("ip", ""), "ssid": v.get("ssid", ""), "mhz": v.get("mhz"), "mhz_all": v.get("mhz_all"),
                               "serial": v.get("serial", ""), "when": v.get("when", "")}
                              for k, v in sorted(co["cams"].items())]}
        return c

    def snapshot(self):
        return {"cfg": self.public_cfg(), "cams": self.snapshot_cams(), "recording": bool(self.rec),
                "action": self.action, "connected": self.want, "link": self.link_name,
                "setup": self.cohn_job, "video": self.video_view(), "hotspot": self.hot}

    # ---------------- WiFi (COHN) setup, from the GUI or automatic ----------------
    def _set_network(self, ssid):
        """The network the cameras join. A name other than the hotspot's is the user's own choice ("manual"); a new
        name drops the saved key (it is saved again once a camera joined with the key given)."""
        ssid = str(ssid or "").strip()[:32]
        co = self.cfg["cohn"]
        if ssid and self.hot and self.hot.get("ssid") == ssid:
            co["source"] = "hotspot"
        elif ssid and ssid != co["ssid"]:
            co["source"] = "manual"
        if ssid != co["ssid"]:
            co["password"] = ""
        co["ssid"] = ssid

    def cohn_setup(self, ssid, password, renew=False):
        """Bring every camera that advertises over Bluetooth onto the WiFi network `ssid` and keep what is needed to
        reach it there (gopro_cohn.py). Runs in the background; snapshot()["setup"] shows the progress. An empty
        password means the saved one. The key is saved (settings.json) once a camera joined with it."""
        ssid = str(ssid or "").strip()
        if not ssid:
            raise RuntimeError("give the name of the WiFi network (SSID)")
        if not password and ssid == self.cfg["cohn"]["ssid"]:
            password = self.cfg["cohn"]["password"]
        return self._start_job(ssid, str(password or ""), bool(renew), auto=False)

    def _start_job(self, ssid, password, renew, auto):
        if self.rec:
            raise RuntimeError("stop the recording first")
        if self.cohn_job and self.cohn_job.get("running"):
            raise RuntimeError("the WiFi setup is already running")
        if not auto:
            self._set_network(ssid)
        self.cohn_job = {"running": True, "ssid": ssid, "auto": auto, "cams": {}, "error": "", "t0": time.time(),
                         "phase": "looking for cameras over Bluetooth"}
        threading.Thread(target=self._cohn_setup, args=(ssid, password, renew, auto),
                         name="gopro-cohn-setup", daemon=True).start()
        return self.cohn_job

    def _online_names(self):
        """Set-up cameras (by their Bluetooth name) that answer over WiFi now."""
        ips = {c.ip for c in self.online()}
        return {n for n, c in self.cfg["cohn"]["cams"].items() if c.get("ip") in ips}

    def _cohn_setup(self, ssid, password, renew, auto=False):
        job = self.cohn_job
        try:
            ble = self.cohn_ble
            if ble is None:
                import gopro_cohn as ble
            if self.hotspot and self.hot and self.hot.get("ssid") == ssid and self.hot.get("state") != "On":
                self._hotspot_check(force=True)  # the cameras can only join a hotspot that is on
            found = ble.scan(10.0)
            if auto:                            # cameras already reachable over WiFi are left alone
                skip = self._online_names()
                found = [(a, n) for a, n in found if n not in skip]
            if not found:
                if auto:
                    job["phase"] = "no camera to connect found over Bluetooth"
                    return
                raise RuntimeError("no camera found over Bluetooth: switch the cameras on; a camera that was never "
                                   "connected to this PC must be in pairing mode (Connections > Connect Device > "
                                   "Quik App)")
            job["cams"] = {name: {"state": "waiting", "text": ""} for _a, name in found}
            job["phase"] = f"setting up {len(found)} camera(s)"
            self.log("info", ("GoPro automatic connect" if auto else "WiFi setup")
                     + f" for '{ssid}': found {', '.join(n for _a, n in found)} over Bluetooth", "gopro")
            done, changed = 0, []
            for addr, name in found:            # one after the other: one Bluetooth adapter
                row = job["cams"][name]
                if self.rec or self._stop:      # a recording started meanwhile: no Bluetooth work during it
                    row.update(state="error", text="skipped: recording")
                    continue
                if auto and name in self._online_names():
                    row.update(state="done", text="reachable over WiFi")
                    continue
                if auto and time.time() < self._auto_next.get(name, 0.0):
                    row.update(state="error", text=f"waiting before the next try: {self._auto_errs.get(name, '')}")
                    continue
                row.update(state="working", text="connecting over Bluetooth")

                def note(text, row=row):
                    row["text"] = text
                try:
                    c = ble.provision(addr, ssid, password, note, renew)
                    c.update(ble=addr, when=time.strftime("%Y-%m-%d %H:%M:%S"))
                    old = self.cfg["cohn"]["cams"].get(name) or {}
                    for k in ("serial", "mhz", "mhz_all"):  # a camera already on the network skips the scan
                        if c.get(k) is None and old.get(k) is not None:
                            c[k] = old[k]
                    if any(old.get(k) != c.get(k) for k in ("ip", "username", "password", "cert")):
                        changed.append((old.get("ip"), c["ip"]))
                    self.cfg["cohn"]["cams"][name] = c
                    if password and (self.cfg["cohn"]["ssid"] == ssid or not self.cfg["cohn"]["ssid"]):
                        self.cfg["cohn"]["password"] = password      # it worked: keep the key
                    band = (f", network seen on {' and '.join(map(str, c['mhz_all']))} MHz (the camera picks the band)"
                            if len(c.get("mhz_all") or []) > 1 else f", {c['mhz']} MHz" if c.get("mhz") else "")
                    moved = f" (was {old['ip']})" if old.get("ip") and old["ip"] != c["ip"] else ""
                    row.update(state="done", text=f"on '{c.get('ssid') or ssid}' at {c['ip']}{band}")
                    self.log("info", f"{name}: on WiFi '{c.get('ssid') or ssid}' at {c['ip']}{moved}{band}", "gopro")
                    self._auto_errs.pop(name, None)
                    self._auto_next.pop(name, None)
                    done += 1
                    if self.on_cfg:
                        self.on_cfg(self.cfg)
                except Exception as e:
                    row.update(state="error", text=_err(e))
                    reason = _err(e).split(". It sees:")[0]           # the scan list changes from try to try
                    if not auto or self._auto_errs.get(name) != reason:   # automatic retries: each new reason once
                        hint = (" - is the hotspot / router on, on a band the camera uses (Wireless Band setting), "
                                "and the camera close enough? Retried every 5 min" if "does not see the network" in reason
                                else "")
                        self.log("warn", f"{name}: {'automatic connect' if auto else 'WiFi setup'} failed: {_err(e)}"
                                 + (hint if auto else ""), "gopro")
                    if auto:
                        self._auto_errs[name] = reason
                        # a camera that does not see the network is retried less often (lab choice: 5 min)
                        self._auto_next[name] = time.time() + (300.0 if "does not see the network" in reason else 0.0)
            job["phase"] = f"{done} of {len(found)} camera(s) " + ("connected" if auto else "set up")
            if done and self.cohn:              # fresh addresses / credentials: connect with them
                with self.lock:                 # only the cameras that changed are dropped and made again
                    for old_ip, new_ip in changed:
                        for ip in {old_ip, new_ip}:
                            cam = self.cams.pop(ip, None) if ip else None
                            if cam is not None and hasattr(cam, "close"):
                                cam.close()
                self.want, self.action = True, "connect"
        except Exception as e:
            job["error"] = _err(e)
            job["phase"] = "failed"
            self.log("warn", f"WiFi setup: {job['error']}", "gopro")
        finally:
            job["running"] = False

    # ---------------- automatic: hotspot on, network saved, unreachable cameras joined over Bluetooth ----------------
    def _hotspot_check(self, force=False):
        """Read this PC's mobile hotspot; adopt its name and key as the cameras' network (first start, or when the
        network follows the hotspot); keep it on (power saving off, start it when off)."""
        co = self.cfg["cohn"]
        follow = co["source"] != "manual"
        keep = follow and self.cfg.get("enabled") and self.cohn
        prev = self.hot or {}
        d = self.hotspot.query(start=bool(keep), keep_on=bool(keep))
        import hotspot as _hs
        self.hot = dict(_hs.public(d), t=time.time())
        if not d.get("available"):
            if prev.get("available") is not False or prev.get("error") != d.get("error"):
                self.log("info", f"Windows mobile hotspot not available: {d.get('error') or 'unknown'}", "gopro")
            return d
        if d.get("kept_on"):
            self.log("info", "Windows mobile hotspot: power saving switched off, so it stays on without devices "
                             "(Windows turns it off 5 min after the last device otherwise)", "gopro")
        if d.get("started"):
            self.log("info", f"Windows mobile hotspot '{d.get('ssid')}' was off: turned on", "gopro")
        if d.get("error") and d.get("error") != prev.get("error"):
            self.log("warn", f"Windows mobile hotspot: {d['error']}", "gopro")
        ssid, key = d.get("ssid") or "", d.get("passphrase") or ""
        if follow and ssid and (ssid != co["ssid"] or co["source"] != "hotspot" or not co["password"]
                                or (key and key != co["password"])):
            co["ssid"], co["source"] = ssid, "hotspot"
            co["password"] = key or co["password"] or _hs.DEFAULT_KEY
            self.log("info", f"GoPro WiFi network: this PC's mobile hotspot '{ssid}'"
                     + ("" if key else " (key not given by Windows: the lab key is used)") + ", saved", "gopro")
            if self.on_cfg:
                self.on_cfg(self.cfg)
        return d

    def _auto(self):
        while not self._stop:
            time.sleep(2.0)
            try:
                if not (self.cfg.get("enabled") and self.cohn) or self.rec or self.busy.is_set():
                    continue
                now = time.time()
                if self.hotspot is not None and now - self._hot_t > self.hot_every_s:
                    self._hot_t = now
                    self._hotspot_check()
                co = self.cfg["cohn"]
                if (not self.cfg.get("auto") or not self.want or not co["ssid"] or not co["password"]
                        or (self.cohn_job and self.cohn_job.get("running")) or self.action
                        or now - self._auto_t < self.auto_every_s):
                    continue
                if co["cams"] and len(self._online_names()) == len(co["cams"]) and now - self._auto_t < 600:
                    continue                    # all set-up cameras answer; still look for new ones every 10 min
                self._auto_t = now
                self._start_job(co["ssid"], co["password"], False, auto=True)
            except Exception as e:
                if not getattr(self, "_auto_warned", False):
                    self._auto_warned = True
                    self.log("warn", f"GoPro automatic connect: {_err(e)}", "gopro")

    def cohn_forget(self, name):
        """Remove one camera's WiFi setup from this PC (the camera itself is not changed)."""
        if self.rec:
            raise RuntimeError("stop the recording first")
        if self.cfg["cohn"]["cams"].pop(str(name), None) is None:
            raise RuntimeError(f"no camera '{name}' in the WiFi setup")
        if self.cohn:
            self._reset = True
        return self.cfg

    def snapshot_cams(self):
        with self.lock:                     # addresses that never answered are not cameras (virtual adapters)
            cams = sorted((c for c in self.cams.values() if c.seen), key=lambda c: c.ip)
        out = []
        for c in cams:
            s = c.state
            n = self.name_of(c)
            out.append({"name": n, "ip": c.ip, "serial": c.serial, "model": c.info.get("model_name", ""),
                        "online": c.online, "error": c.error, "encoding": c.encoding,
                        "battery": s.get(ST_BATTERY_PCT), "sd_free_gb": round(s[ST_SD_FREE_KB] / 1e6, 1)
                        if isinstance(s.get(ST_SD_FREE_KB), (int, float)) else None,
                        "sd_status": s.get(ST_SD_STATUS), "video_s": s.get(ST_VIDEO_SECS),
                        "download": self.downloads.get(n)})
        return out

    def shutdown(self):
        self._stop = True
        self._drop_all()


def _vname(trial, cam, i, n):
    return f"{trial}_{cam}.mp4" if n == 1 else f"{trial}_{cam}_ch{i:02d}.mp4"


def match_video(media, t0, t1=None, tol=30.0):
    """SD paths (chapters in order) of the video that started at PC time t0 (unix s), from the media list's
    creation times. The PC sets the camera clock to its local time; whether the camera reports it as local or as
    UTC epoch is not documented, so both readings are tried and the closer one wins. A HERO video's chapters share
    its 4-digit number: GX01nnnn.MP4, GX02nnnn.MP4, ..."""
    if not t0:
        return []
    lt = time.localtime(t0)
    offs = [0, lt.tm_gmtoff or 0]
    best = None
    for p, m in media.items():
        name = p.rsplit("/", 1)[-1]
        if not name.upper().endswith(".MP4") or not m.get("cre"):
            continue
        for off in offs:
            d = abs(m["cre"] - off - t0)
            if d <= tol and (best is None or d < best[0]):
                best = (d, p)
    if best is None:
        return []
    num = best[1].rsplit("/", 1)[-1][4:8]
    return sorted((p for p in media if p.upper().endswith(".MP4") and p.rsplit("/", 1)[-1][4:8] == num),
                  key=lambda p: p.rsplit("/", 1)[-1][2:4])


def _safe_media(cam):
    try:
        return cam.media_files()
    except Exception:
        return set()


def _err(e):
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    if isinstance(e, urllib.error.URLError):
        return str(e.reason)
    return str(e) or type(e).__name__


if __name__ == "__main__":
    # quick probe: python gopro.py  -> lists cameras found over USB and their status
    rig = GoProRig(lambda lvl, t, src: print(f"{lvl:5s} {src}: {t}"))
    print("PC addresses on GoPro USB networks:", local_usb_ips() or "none")
    time.sleep(6)
    print(json.dumps(rig.snapshot(), indent=2))
