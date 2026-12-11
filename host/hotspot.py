"""This PC's Windows mobile hotspot, for GoPros on WiFi (COHN) without a router.

The lab laptop shares a 5 GHz network ("Mobile hotspot" in the Windows settings) and the cameras join it. Two
properties of that hotspot matter for the GUI (Microsoft Learn, NetworkOperatorTetheringManager, read 2026-12-11):

- Its name and key can be read (GetCurrentAccessPointConfiguration: Ssid, Passphrase), so the GUI fills in the
  network for the camera setup by itself.
- With "Power saving" on (the Windows default) it "turns off automatically in 5 minutes after the last peer of the
  tethering connection goes away". Seen 2026-12-11: after the cameras had powered down, a camera's network scan
  no longer listed the hotspot. The GUI therefore switches that timeout off (DisableNoConnectionsTimeoutAsync, the
  same switch as on the Settings page; it stays off after the GUI closes) and turns the hotspot on when it is off
  (StartTetheringAsync).

The WinRT calls are made by hotspot.ps1 through Windows PowerShell 5.1, so Python needs no extra package. query()
returns a dict and never raises: {"available", "ok", "state" ("On" / "Off" / "InTransition" / "Unknown"), "ssid",
"passphrase", "band", "clients", "max_clients", "timeout" (power saving on), "started", "kept_on", "error"}.
The passphrase is for the camera setup only: never log it and never put it into /api/state (public()).
"""
import json
import os
import subprocess
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "hotspot.ps1")
DEFAULT_KEY = "00000000"        # the lab hotspot's key (user, 2026-12-11), used when Windows does not give it


def _powershell():
    root = os.environ.get("SystemRoot", r"C:\Windows")
    p = os.path.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return p if os.path.isfile(p) else "powershell.exe"


def query(start=False, keep_on=False, timeout=90.0):
    """Read the hotspot; with start=True turn it on when it is off, with keep_on=True switch off its power saving."""
    if sys.platform != "win32":
        return {"available": False, "ok": False, "error": "the mobile hotspot is read on Windows only"}
    cmd = [_powershell(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", SCRIPT]
    if start:
        cmd.append("-Start")
    if keep_on:
        cmd.append("-KeepOn")
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as e:
        return {"available": False, "ok": False, "error": f"PowerShell did not run: {e}"}
    return parse(r.stdout, r.stderr)


def parse(stdout, stderr=b""):
    text = stdout.decode("utf-8", "replace") if isinstance(stdout, bytes) else str(stdout or "")
    text = text.replace("\ufeff", "")        # Windows PowerShell 5.1 writes a BOM with UTF-8 output
    line = next((x for x in reversed(text.strip().splitlines()) if x.strip().startswith("{")), "")
    try:
        d = json.loads(line.strip().lstrip("\ufeff"))
    except Exception:
        err = stderr.decode("utf-8", "replace") if isinstance(stderr, bytes) else str(stderr or "")
        return {"available": False, "ok": False,
                "error": "no answer from hotspot.ps1" + (f": {err.strip()[:300]}" if err.strip() else "")}
    d = {k: d.get(k) for k in ("ok", "state", "ssid", "passphrase", "band", "clients", "max_clients", "timeout",
                               "started", "kept_on", "error")}
    d["ok"] = bool(d["ok"])
    d["available"] = bool(d["ok"] or d.get("ssid"))
    for k in ("state", "ssid", "passphrase", "band", "error"):
        d[k] = str(d[k] or "")
    return d


def public(d):
    """The hotspot status for the GUI: everything but the key."""
    return {k: v for k, v in (d or {}).items() if k != "passphrase"}


class SimHotspot:
    """A hotspot for --sim-gopro-wifi and the tests: same interface as this module (query)."""

    def __init__(self, ssid="SIM-HOTSPOT", passphrase="simwifi", on=False, timeout=True):
        self.ssid, self.passphrase, self.on, self.timeout = ssid, passphrase, on, timeout
        self.fail_start = ""
        self.calls = []
        self.lock = threading.Lock()

    def query(self, start=False, keep_on=False, timeout=90.0):
        with self.lock:
            self.calls.append((start, keep_on))
            d = {"available": True, "ok": True, "ssid": self.ssid, "passphrase": self.passphrase, "band": "FiveGigahertz",
                 "clients": 0, "max_clients": 8, "started": False, "kept_on": False, "error": ""}
            if keep_on and self.timeout:
                self.timeout, d["kept_on"] = False, True
            if start and not self.on:
                if self.fail_start:
                    d.update(ok=False, error=self.fail_start)
                else:
                    self.on, d["started"] = True, True
            d.update(state="On" if self.on else "Off", timeout=self.timeout)
            return d
