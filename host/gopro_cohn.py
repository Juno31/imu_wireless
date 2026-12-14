"""GoPro "Camera on the Home Network" (COHN): the one-time setup over Bluetooth LE.

With COHN the cameras join a WiFi network (a router) and are driven from the PC through that router, over HTTPS with
a certificate and a user name / password that the camera makes (gopro.CohnGoPro). Getting a camera there needs
Bluetooth once: the Open GoPro HTTP API can create and read the certificate and the credentials over USB
(POST /gopro/cohn/...), but joining an access point exists only as a BLE operation (feature 0x02). This module does
all of it over BLE, so a camera needs no cable at any point:

    1. connect and pair                       (first time: camera in pairing mode, Connections > Connect Device > Quik App)
    2. set the camera clock with the time zone (the camera makes the certificate with its own clock)
    3. ask the COHN status; a camera that is already on the wanted network keeps its certificate (step 6)
    4. scan for access points, connect to the wanted one (RequestConnectNew, or RequestConnect when the camera knows it; a known
       entry that fails is replaced with RequestConnectNew)
    5. create the certificate when the camera has none
    6. read the certificate, wait for the status "network connected" with the IP address and the credentials

Sources (GoPro's own documentation, read 2026-12-11; repository gopro/OpenGoPro, main 0f96357, docs gh-pages 616bfb8):
    - BLE specification, "Camera on the Home Network" and "Access Points" (gopro.github.io/OpenGoPro/ble/features/)
    - protobuf/cohn.proto, protobuf/network_management.proto, protobuf/response_generic.proto (field numbers below)
    - tutorial "Camera on the Home Network" and its scripts demos/python/tutorial/tutorial_modules/tutorial_9_cohn
      and tutorial_6_connect_wifi/connect_as_sta.py (order of the steps, feature / action ids, packet headers)
    - FAQ, known issues: "Once the camera has been connected in station mode (STA), it will start sending protobuf
      notifications with action ID 0xFF. These should be ignored."
COHN cameras according to the HTTP specification's x-supported-cameras: HERO12 Black, HERO13 Black, MAX 2, Mission 1.

The bytes are built here by hand (a few protobuf fields), so the GUI needs no protobuf package; Bluetooth itself
needs the `bleak` package (pip install bleak). Not tested on a real camera as of 2026-12-11: the encoders are checked
against the byte examples of GoPro's tutorial (tests/test_gopro_cohn.py), the sequence only against a simulated camera.
"""
import asyncio
import sys
import threading
import time

try:
    from bleak import BleakClient, BleakScanner
    HAVE_BLEAK, BLEAK_ERR = True, ""
except Exception as e:                     # bleak missing: USB cameras and already set-up WiFi cameras still work
    HAVE_BLEAK, BLEAK_ERR = False, f"the WiFi setup needs Bluetooth: the Python package bleak is missing (run setup.bat, which installs it from environment.yml): {e}"

GOPRO_SERVICE = "0000fea6-0000-1000-8000-00805f9b34fb"


def _gp(n):
    return f"b5f9{n:04x}-aa8d-11e3-9046-0002a5d5c51b"


CMD, CMD_RSP = _gp(0x0072), _gp(0x0073)
QRY, QRY_RSP = _gp(0x0076), _gp(0x0077)
NET, NET_RSP = _gp(0x0091), _gp(0x0092)             # network management (access points)

# feature id, action id (the answer has the action id + 0x80)
F_NET, A_SCAN, A_ENTRIES, A_CONNECT, A_CONNECT_NEW = 0x02, 0x02, 0x03, 0x04, 0x05
N_SCAN, N_PROVISION = 0x0B, 0x0C                    # notifications of feature 0x02
F_CMD, A_COHN_SETTING, A_CLEAR_CERT, A_CREATE_CERT = 0xF1, 0x65, 0x66, 0x67
F_QRY, A_GET_CERT, A_GET_STATUS = 0xF5, 0x6E, 0x6F

RESULT_SUCCESS = 1                                  # EnumResultGeneric
SCANNING_SUCCESS = 5                                # EnumScanning
PROVISIONING = {0: "unknown", 1: "never started", 2: "started", 3: "aborted by the camera", 4: "cancelled",
                5: "connected (new network)", 6: "connected (known network)", 7: "could not associate with the access point",
                8: "wrong WiFi password", 9: "blocked by the EULA check", 10: "no internet", 11: "unsupported network type"}
PROV_STARTED, PROV_OK = 2, (5, 6)
SCAN_FLAG_CONFIGURED, SCAN_FLAG_UNSUPPORTED = 0x02, 0x10
COHN_PROVISIONED = 1                                # EnumCOHNStatus
COHN_STATES = {0: "init", 1: "error", 2: "exit", 5: "idle", 27: "network connected", 28: "network disconnected",
               29: "connecting to network", 30: "invalid"}
COHN_CONNECTED = 27


# ---------------- protobuf, the little that is needed ----------------
def _varint(n):
    n &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def pb_encode(fields):
    """[(field number, value)] -> bytes; int / bool as varint, str / bytes length-delimited."""
    out = bytearray()
    for num, v in fields:
        if isinstance(v, (bool, int)):
            out += _varint(num << 3) + _varint(int(v))
        else:
            b = v.encode("utf-8") if isinstance(v, str) else bytes(v)
            out += _varint((num << 3) | 2) + _varint(len(b)) + b
    return bytes(out)


def pb_decode(data):
    """bytes -> {field number: [values]}; varints as int, length-delimited fields as bytes."""
    out, i, n = {}, 0, len(data)

    def varint():
        nonlocal i
        v, shift = 0, 0
        while True:
            if i >= n:
                raise ValueError("protobuf message cut short")
            b = data[i]
            i += 1
            v |= (b & 0x7F) << shift
            shift += 7
            if not b & 0x80:
                return v
    while i < n:
        key = varint()
        num, wt = key >> 3, key & 7
        if wt == 0:
            v = varint()
        elif wt == 2:
            ln = varint()
            if i + ln > n:
                raise ValueError("protobuf message cut short")
            v = bytes(data[i:i + ln])
            i += ln
        elif wt == 1:
            v, i = bytes(data[i:i + 8]), i + 8
        elif wt == 5:
            v, i = bytes(data[i:i + 4]), i + 4
        else:
            raise ValueError(f"protobuf wire type {wt}")
        out.setdefault(num, []).append(v)
    return out


def _first(d, num, default=None):
    v = d.get(num)
    return v[0] if v else default


def _text(d, num):
    v = _first(d, num, b"")
    return v.decode("utf-8", "replace") if isinstance(v, bytes) else ""


def parse_cohn_status(body):
    """NotifyCOHNStatus (cohn.proto) -> dict."""
    d = pb_decode(body)
    return {"provisioned": _first(d, 1, 0) == COHN_PROVISIONED, "state": _first(d, 2, 0), "username": _text(d, 3),
            "password": _text(d, 4), "ip": _text(d, 5), "enabled": _first(d, 6), "ssid": _text(d, 7),
            "mac": _text(d, 8)}


def parse_ap_entries(body):
    """ResponseGetApEntries (network_management.proto) -> (result, [{"ssid", "bars", "mhz", "flags"}])."""
    d = pb_decode(body)
    out = []
    for raw in d.get(3, []):
        e = pb_decode(raw)
        out.append({"ssid": _text(e, 1), "bars": _first(e, 2, 0), "mhz": _first(e, 4, 0), "flags": _first(e, 5, 0)})
    return _first(d, 1, 0), out


# ---------------- BLE packets ----------------
def fragment(payload):
    """One message -> the 20-byte packets to write (GoPro tutorial, connect_as_sta.yield_fragmented_packets): a short
    message goes in one packet behind its length, a longer one gets the 13-bit header 0x20 and continuation
    packets that start with 0x80."""
    payload = bytes(payload)
    n = len(payload)
    if n <= 19:
        return [bytes([n]) + payload]
    if n >= (1 << 13) - 1:
        raise ValueError("message too long for the 13-bit packet header")
    out, i, head = [], 0, (n | 0x2000).to_bytes(2, "big")
    while i < n:
        take = 20 - len(head)
        out.append(head + payload[i:i + take])
        i += take
        head = b"\x80"
    return out


class Packets:
    """Reassembles answers that arrive in several packets (as gopro_ble.Packets of the IMU DAQ GUI)."""

    def __init__(self):
        self.buf, self.need = bytearray(), 0

    def feed(self, data):
        data = bytes(data)
        if not data:
            return None
        h = data[0]
        if h & 0x80:
            self.buf += data[1:]
        else:
            kind = (h >> 5) & 0x03
            if kind == 0:
                self.need, body = h & 0x1F, data[1:]
            elif kind == 1:
                self.need, body = ((h & 0x1F) << 8) | data[1], data[2:]
            else:
                self.need, body = (data[1] << 8) | data[2], data[3:]
            self.buf = bytearray(body)
        if self.need and len(self.buf) >= self.need:
            msg, self.buf, self.need = bytes(self.buf[:self.need]), bytearray(), 0
            return msg
        return None


def datetime_command(t=None):
    """Set Local Date Time (command 0x0F): year, month, day, hour, minute, second, UTC offset in minutes, DST flag.
    Tutorial example: 0c:0f:0a:07:e8:04:04:0d:00:05:fe:5c:01 = 2024-04-04 13:00:05, -420 min, DST."""
    lt = time.localtime(time.time() if t is None else t)
    off = int((lt.tm_gmtoff or 0) // 60)
    body = bytes([0x0F, 10]) + lt.tm_year.to_bytes(2, "big") + bytes([lt.tm_mon, lt.tm_mday, lt.tm_hour, lt.tm_min,
                                                                      lt.tm_sec]) \
        + off.to_bytes(2, "big", signed=True) + bytes([1 if lt.tm_isdst > 0 else 0])
    return bytes([len(body)]) + body


def request(feature, action, fields=()):
    return bytes([feature, action]) + pb_encode(fields)


def connect_new_request(ssid, password):
    """RequestConnectNew: ssid = 1, password = 2, bypass_eula_check = 10 (a router without internet must be allowed;
    GoPro's own SDK always sets it, open_gopro/api/ble_commands.py)."""
    return request(F_NET, A_CONNECT_NEW, [(1, ssid), (2, password), (10, True)])


# ---------------- the session with one camera ----------------
class _JoinFailed(RuntimeError):
    def __init__(self, state, text):
        super().__init__(text)
        self.state = state


class Session:
    """The setup talk with one camera. `io` has write(uuid, packet) and next(timeout) -> (uuid, message), so the
    sequence can be run against a simulated camera too (tests)."""

    def __init__(self, io, log=None):
        self.io = io
        self.log = log or (lambda text: None)

    async def _send(self, uuid, msg):
        for p in fragment(msg):
            await self.io.write(uuid, p)

    async def _wait(self, feature, actions, timeout):
        """The next message of this feature with one of these action ids -> (action, body). Others are dropped
        (status notifications of earlier registrations, the 0xFF notifications of station mode)."""
        end = time.monotonic() + timeout
        while True:
            left = end - time.monotonic()
            if left <= 0:
                raise TimeoutError(f"the camera did not answer (feature 0x{feature:02x})")
            _uuid, msg = await self.io.next(left)
            if len(msg) >= 2 and msg[0] == feature and msg[1] in actions:
                return msg[1], msg[2:]

    async def _generic(self, uuid, feature, action, fields=(), what="", timeout=10.0):
        await self._send(uuid, request(feature, action, fields))
        _a, body = await self._wait(feature, (action | 0x80,), timeout)
        res = _first(pb_decode(body), 1, 0)
        if res != RESULT_SUCCESS:
            raise RuntimeError(f"the camera refused: {what} (result {res})")
        return body

    async def set_clock(self):
        await self.io.write(CMD, datetime_command())
        end = time.monotonic() + 5.0
        while time.monotonic() < end:
            _u, msg = await self.io.next(end - time.monotonic())
            if len(msg) >= 2 and msg[0] == 0x0F:
                if msg[1] != 0:
                    raise RuntimeError(f"the camera refused the date and time (result {msg[1]})")
                return
        raise TimeoutError("the camera did not answer the date and time")

    async def status(self, timeout=10.0):
        await self._send(QRY, request(F_QRY, A_GET_STATUS, [(1, True)]))
        _a, body = await self._wait(F_QRY, (A_GET_STATUS | 0x80,), timeout)
        return parse_cohn_status(body)

    async def scan(self):
        await self._send(NET, request(F_NET, A_SCAN))
        scan_id = None
        while scan_id is None:
            a, body = await self._wait(F_NET, (A_SCAN | 0x80, N_SCAN), 30.0)
            d = pb_decode(body)
            if a == (A_SCAN | 0x80):
                if _first(d, 1, 0) != RESULT_SUCCESS:
                    raise RuntimeError(f"the camera refused to scan for networks (result {_first(d, 1, 0)})")
            elif _first(d, 1, 0) == SCANNING_SUCCESS:
                scan_id, total = _first(d, 2, 0), _first(d, 3, 0)
            elif _first(d, 1, 0) in (3, 4):
                raise RuntimeError("the camera stopped its network scan")
        if not total:
            return []
        await self._send(NET, request(F_NET, A_ENTRIES, [(1, 0), (2, min(int(total), 100)), (3, scan_id)]))
        _a, body = await self._wait(F_NET, (A_ENTRIES | 0x80,), 10.0)
        res, entries = parse_ap_entries(body)
        if res != RESULT_SUCCESS:
            raise RuntimeError(f"the camera did not give its scan results (result {res})")
        return entries

    async def join(self, ssid, password):
        """-> the access point's scan entry. Raises with the networks the camera does see when ssid is not there."""
        entries = await self.scan()
        same = [e for e in entries if e["ssid"] == ssid]
        # one name on 2.4 and 5 GHz (seen on the lab router 2026-12-11): the camera gets only the name and picks the
        # band itself, so every frequency it saw under that name is reported (5 GHz first when both are there)
        same.sort(key=lambda e: (e["mhz"] < 4900, -e["bars"]))
        ap = dict(same[0], mhz_all=sorted({e["mhz"] for e in same})) if same else None
        if ap is None:
            seen = ", ".join(f"{e['ssid']} ({e['mhz']} MHz)" for e in entries if e["ssid"]) or "none"
            raise RuntimeError(f"the camera does not see the network '{ssid}'. It sees: {seen}")
        if ap["flags"] & SCAN_FLAG_UNSUPPORTED:
            raise RuntimeError(f"the camera cannot use the network '{ssid}' (unsupported type)")
        known = bool(ap["flags"] & SCAN_FLAG_CONFIGURED)
        self.log(f"joining '{ssid}' ({' / '.join(map(str, ap['mhz_all']))} MHz"
                 + (", known to the camera)" if known else ")"))
        try:
            await self._connect(ssid, password, known)
        except _JoinFailed as e:
            # 2026-12-14, lab PC: all three cameras knew 'JUNO31' (the laptop's mobile hotspot); RequestConnect with the
            # saved entry associated for about 1 s (Windows WLAN log) and ended in state 7 at every try for 15 min,
            # while RequestConnectNew with the same password joined at once. So a saved entry that fails is replaced.
            if not (known and password and e.state in (7, 8)):
                raise
            self.log(f"the camera's saved entry for '{ssid}' failed ({PROVISIONING.get(e.state, e.state)}): "
                     "joining again with the password")
            await self._connect(ssid, password, False)
        return ap

    async def _connect(self, ssid, password, known):
        """RequestConnect (known network) or RequestConnectNew; returns when connected, raises _JoinFailed."""
        await self._send(NET, request(F_NET, A_CONNECT, [(1, ssid)]) if known else connect_new_request(ssid, password))
        timeout = 40.0
        while True:
            a, body = await self._wait(F_NET, (A_CONNECT | 0x80, A_CONNECT_NEW | 0x80, N_PROVISION), timeout)
            d = pb_decode(body)
            if a != N_PROVISION:
                if _first(d, 1, 0) != RESULT_SUCCESS:
                    raise RuntimeError(f"the camera refused to join '{ssid}' (result {_first(d, 1, 0)})")
                state = _first(d, 2, 0)
                timeout = max(timeout, float(_first(d, 3, 0) or 0) + 10.0)   # the camera's own connection timeout
            else:
                state = _first(d, 1, 0)
            if state in PROV_OK:
                return
            if state not in (PROV_STARTED, 0, 1):
                raise _JoinFailed(state, f"the camera could not join '{ssid}': {PROVISIONING.get(state, state)}")

    async def certificate(self):
        await self._send(QRY, request(F_QRY, A_GET_CERT))
        _a, body = await self._wait(F_QRY, (A_GET_CERT | 0x80,), 15.0)
        d = pb_decode(body)
        cert = _text(d, 2)
        if _first(d, 1, 0) != RESULT_SUCCESS or "BEGIN CERTIFICATE" not in cert:
            raise RuntimeError(f"the camera gave no certificate (result {_first(d, 1, 0)})")
        return cert

    async def provision(self, ssid, password, renew=False):
        """The whole setup -> {"cert", "username", "password", "ip", "mac", "ssid", "mhz"}."""
        try:
            await self.set_clock()
        except Exception as e:                   # the certificate dates then come from the camera's own clock
            self.log(f"clock not set: {e}")
        st = await self.status()
        mhz, mhz_all = None, None
        on_net = st["state"] == COHN_CONNECTED and st["ssid"] == ssid and st["ip"]
        if not on_net:
            ap = await self.join(ssid, password)
            mhz, mhz_all = ap["mhz"], ap["mhz_all"]
        if renew or not st["provisioned"]:
            self.log("creating the certificate")
            if st["provisioned"]:
                await self._generic(CMD, F_CMD, A_CLEAR_CERT, what="clear the certificate")
            await self._generic(CMD, F_CMD, A_CREATE_CERT, [(1, True)], what="create the certificate", timeout=30.0)
        cert = await self.certificate()
        end = time.monotonic() + 60.0
        asked_on = False
        while True:
            st = await self.status()
            if st["state"] == COHN_CONNECTED and st["ip"] and st["username"]:
                break
            if st["enabled"] == 0 and not asked_on:      # COHN switched off on the camera: switch it on once
                asked_on = True
                self.log("switching COHN on")
                await self._generic(CMD, F_CMD, A_COHN_SETTING, [(1, True)], what="switch COHN on")
            if time.monotonic() > end:
                raise TimeoutError("the camera did not report 'network connected' within 60 s (state: "
                                   f"{COHN_STATES.get(st['state'], st['state'])})")
            try:                                         # a change is notified; ask again after 3 s all the same
                _a, body = await self._wait(F_QRY, (A_GET_STATUS | 0x80,), 3.0)
                st = parse_cohn_status(body)
                if st["state"] == COHN_CONNECTED and st["ip"] and st["username"]:
                    break
            except TimeoutError:
                pass
        return {"cert": cert, "username": st["username"], "password": st["password"], "ip": st["ip"],
                "mac": st["mac"], "ssid": st["ssid"] or ssid, "mhz": mhz,
                "mhz_all": mhz_all}


# ---------------- Bluetooth (bleak) ----------------
class _BleIo:
    def __init__(self, client):
        self.client = client
        self.q = asyncio.Queue()
        self.rx = {}

    def on_rx(self, uuid):
        pk = self.rx.setdefault(uuid, Packets())

        def cb(_char, data):
            msg = pk.feed(data)
            if msg is not None:
                self.q.put_nowait((uuid, msg))
        return cb

    async def write(self, uuid, packet):
        await self.client.write_gatt_char(uuid, packet, response=True)

    async def next(self, timeout):
        try:
            return await asyncio.wait_for(self.q.get(), timeout)
        except asyncio.TimeoutError:
            raise TimeoutError("the camera did not answer over Bluetooth") from None


class _Loop:
    """One asyncio loop thread for the Bluetooth work (bleak is async, the server is threaded)."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, name="gopro-cohn-ble", daemon=True).start()

    def run(self, coro, timeout):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)


_LOOP = None


def _loop():
    global _LOOP
    if _LOOP is None:
        _LOOP = _Loop()
    return _LOOP


def scan(timeout=10.0):
    """GoPros advertising nearby: [(address, name)]; the name is "GoPro 1234", the last four digits of the serial
    number. A camera that is off, or connected to another device, does not advertise."""
    if not HAVE_BLEAK:
        raise RuntimeError(BLEAK_ERR)

    # no service filter in the scan: on the lab PC (Windows, 2026-12-11) a filtered scan found no camera while an
    # unfiltered one of the same length found it advertising the GoPro service; so filter here
    async def go():
        found = await BleakScanner.discover(timeout=timeout, return_adv=True)
        out = {}
        for d, a in found.values():
            name = d.name or a.local_name or ""
            if GOPRO_SERVICE in [u.lower() for u in a.service_uuids] or name.startswith("GoPro "):
                out[name or d.address] = d.address     # one entry per camera (its address can change)
        return sorted((addr, name) for name, addr in out.items())
    return _loop().run(go(), timeout + 10)


def provision(address, ssid, password, log=None, renew=False):
    """Set one camera up for COHN on the network `ssid` (see the module text). Blocks up to about 3 minutes."""
    if not HAVE_BLEAK:
        raise RuntimeError(BLEAK_ERR)

    async def go():
        kw = {"winrt": {"use_cached_services": False}} if sys.platform == "win32" else {}
        client = BleakClient(address, timeout=15, **kw)
        try:
            await client.connect()
        except (asyncio.TimeoutError, TimeoutError):
            raise RuntimeError("no Bluetooth connection: is the camera on? The first time it must be in pairing mode "
                               "(Connections > Connect Device > Quik App)") from None
        try:
            try:
                await client.pair()
            except NotImplementedError:          # systems that pair by themselves
                pass
            io = _BleIo(client)
            for u in (CMD_RSP, QRY_RSP, NET_RSP):
                await client.start_notify(u, io.on_rx(u))
            return await Session(io, log).provision(ssid, password, renew)
        finally:
            try:
                await client.disconnect()
            except Exception:
                pass
    return _loop().run(go(), 200)
