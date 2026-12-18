"""Compute monitor: a web page that other computers open to see this PC's GPU use, the running job and the job queue.

    python tools/compute_monitor/compute_monitor.py serve [--port 8790] [--dir DIR] [--key KEY] [--allow-input]
    python tools/compute_monitor/compute_monitor.py submit --name NAME [--cwd DIR] [--log FILE] -- COMMAND ...
    python tools/compute_monitor/compute_monitor.py watch --name NAME --pid PID [--log FILE] [--progress FILE]
    python tools/compute_monitor/compute_monitor.py list | cancel JOB_ID

Why (2026-12-18, user): long jobs (markerless benchmark, video pose) run on juno for hours, and the user wants to check
them from other computers. By default the page is read-only: anyone who reaches the port can look, nobody can start or
stop anything through it. With `serve --allow-input --key KEY` (asked for the same day) the page also has a terminal
on this PC and buttons to queue and cancel jobs; only requests carrying the key are taken.

Queue: one JSON file per job in DIR/pending, DIR/running and DIR/done (default ~/compute_queue). `serve` starts the
oldest pending job when none is running (one at a time, so two GPU jobs never share the card), writes its output to
DIR/logs/<id>.log, and tells it where to write progress (environment COMPUTE_PROGRESS_FILE). A job that `serve` did not
start (begun by hand or by another tool) is followed with `watch`: by its pid and, if given, its log file.

Progress, first that applies: the progress file ({"done": 3, "total": 10, "message": "..."} or {"fraction": 0.3});
the last log line `PROGRESS 3/10 message` or `PROGRESS 30% message`; the last tqdm bar in the log (` 30%|###   | 3/10`).
The ETA on the page is a straight-line estimate from the elapsed time and that fraction.

GPU numbers on Windows come from gpu_sampler.ps1 (Windows "GPU Engine" counters, every GPU); for NVIDIA cards the
utilisation, temperature and power shown are nvidia-smi's (see NvidiaSmi for why). Python standard library only.
"""
import argparse
import hmac
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DIR = os.path.join(os.path.expanduser("~"), "compute_queue")
DEFAULT_PORT = 8790
WIN = os.name == "nt"
STATES = ("pending", "running", "done")
DONE_SHOWN = 30          # finished jobs listed on the page
TAIL_BYTES = 16384       # log bytes read for the tail and the progress line


# ---------------------------------------------------------------- job files

def queue_dirs(root):
    for s in STATES + ("logs",):
        os.makedirs(os.path.join(root, s), exist_ok=True)


def _write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def new_id():
    return time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]


def job_path(root, state, jid):
    return os.path.join(root, state, jid + ".json")


def jobs(root, state):
    d = os.path.join(root, state)
    out = []
    for n in os.listdir(d) if os.path.isdir(d) else []:
        if n.endswith(".json"):
            j = _read_json(os.path.join(d, n))
            if j:
                out.append(j)
    key = "submitted" if state == "pending" else ("ended" if state == "done" else "started")
    out.sort(key=lambda j: (j.get(key) or 0, j.get("id", "")))
    return out


def move(root, job, src, dst):
    _write_json(job_path(root, dst, job["id"]), job)
    try:
        os.remove(job_path(root, src, job["id"]))
    except OSError:
        pass


def submit(root, name, command, cwd=None, log=None):
    if "\n" in command or "\r" in command:
        # cmd.exe runs only the first line of a command with line breaks (seen 2026-12-18 on juno: a 40 s
        # `python -c` job ended after 2 s with exit code 0). Refuse instead of running half of it.
        raise ValueError("the command has a line break; put the code in a script file and queue the script")
    queue_dirs(root)
    jid = new_id()
    job = {"id": jid, "name": name or command[:60], "command": command, "cwd": os.path.abspath(cwd or os.getcwd()),
           "log": os.path.abspath(log) if log else os.path.join(root, "logs", jid + ".log"),
           "progress_file": os.path.join(root, "logs", jid + ".progress.json"), "submitted": time.time(),
           "submitted_by": "submit"}
    _write_json(job_path(root, "pending", jid), job)
    return job


def watch(root, name, pid, log=None, progress=None):
    queue_dirs(root)
    jid = new_id()
    job = {"id": jid, "name": name, "command": process_command(pid) or "", "pid": pid,
           "pid_created": process_created(pid), "log": os.path.abspath(log) if log else None,
           "progress_file": os.path.abspath(progress) if progress else None, "external": True,
           "submitted": time.time(), "started": process_created(pid) or time.time()}
    _write_json(job_path(root, "running", jid), job)
    return job


def cancel(root, jid):
    p = job_path(root, "pending", jid)
    j = _read_json(p)
    if j:
        j.update(state="cancelled", ended=time.time())
        move(root, j, "pending", "done")
        return "removed from the queue"
    j = _read_json(job_path(root, "running", jid))
    if not j:
        return "no pending or running job " + jid
    if j.get("pid") and process_alive(j["pid"], j.get("pid_created")):
        kill_tree(j["pid"])
    j.update(state="cancelled", ended=time.time())
    move(root, j, "running", "done")
    return "stopped"


# ---------------------------------------------------------------- processes

if WIN:
    import ctypes
    from ctypes import wintypes
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _k32.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    _k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    _k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _QUERY = 0x1000      # PROCESS_QUERY_LIMITED_INFORMATION
    _STILL_ACTIVE = 259


def process_created(pid):
    """Start time of a process (seconds since 1970), to tell a reused pid from the job's own process."""
    if not pid:
        return None
    if WIN:
        h = _k32.OpenProcess(_QUERY, False, int(pid))
        if not h:
            return None
        try:
            c, e, k, u = (wintypes.FILETIME() for _ in range(4))
            if not _k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
                return None
            ft = (c.dwHighDateTime << 32) | c.dwLowDateTime
            return round(ft / 1e7 - 11644473600.0, 3)
        finally:
            _k32.CloseHandle(h)
    try:
        with open("/proc/%d/stat" % int(pid)) as f:
            ticks = int(f.read().rsplit(")", 1)[1].split()[19])
        with open("/proc/stat") as f:
            btime = next(int(l.split()[1]) for l in f if l.startswith("btime"))
        return round(btime + ticks / os.sysconf("SC_CLK_TCK"), 2)
    except (OSError, ValueError, IndexError, StopIteration):
        return None


def process_alive(pid, created=None):
    if not pid:
        return False
    if WIN:
        h = _k32.OpenProcess(_QUERY, False, int(pid))
        if not h:
            return False
        try:
            code = wintypes.DWORD()
            if not _k32.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != _STILL_ACTIVE:
                return False
        finally:
            _k32.CloseHandle(h)
    else:
        try:
            os.kill(int(pid), 0)
        except OSError:
            return False
        try:   # a zombie (ended, parent has not reaped it) counts as ended
            with open("/proc/%d/stat" % int(pid)) as f:
                if f.read().rsplit(")", 1)[1].split()[0] == "Z":
                    return False
        except OSError:
            pass
    if created:
        now = process_created(pid)
        if now and abs(now - created) > 2.0:
            return False      # same pid, different process
    return True


def process_command(pid):
    try:
        if WIN:
            r = subprocess.run(["powershell", "-NoProfile", "-Command",
                                "(Get-CimInstance Win32_Process -Filter 'ProcessId=%d').CommandLine" % int(pid)],
                               capture_output=True, text=True, timeout=15, creationflags=0x08000000)
            return r.stdout.strip() or None
        with open("/proc/%d/cmdline" % int(pid), "rb") as f:
            return f.read().replace(b"\0", b" ").decode(errors="replace").strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def kill_tree(pid):
    if WIN:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(int(pid))], capture_output=True, creationflags=0x08000000)
    else:
        import signal
        try:
            os.killpg(os.getpgid(int(pid)), signal.SIGTERM)
        except OSError:
            try:
                os.kill(int(pid), signal.SIGTERM)
            except OSError:
                pass


# ---------------------------------------------------------------- progress

PROGRESS_RE = re.compile(r"PROGRESS\s+(?:(\d+)\s*/\s*(\d+)|(\d+(?:\.\d+)?)\s*%)\s*(.*)")
TQDM_RE = re.compile(r"(\d{1,3})%\|[^|]*\|\s*(\d+)/(\d+)")


def decode(b):
    for enc in ("utf-8", "cp949"):   # juno's console tools write cp949 (Korean Windows) when not UTF-8
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", errors="replace")


def tail_text(path, nbytes=TAIL_BYTES):
    if not path or not os.path.isfile(path):
        return ""
    with open(path, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - nbytes))
        b = f.read()
    if size > nbytes:      # drop the cut first line
        b = b.split(b"\n", 1)[-1]
    return decode(b)


def tail_lines(text, n):
    lines = [l.rstrip() for l in re.split(r"\r\n|\n", text)]
    lines = [l.split("\r")[-1] for l in lines]        # a progress bar redrawn with \r: keep its last state
    while lines and not lines[-1]:
        lines.pop()
    return lines[-n:]


def parse_progress(text, progress_obj=None):
    """-> {fraction, done, total, message, source} or None."""
    p = progress_obj
    if isinstance(p, dict):
        done, total = p.get("done"), p.get("total")
        frac = p.get("fraction")
        if frac is None and isinstance(done, (int, float)) and isinstance(total, (int, float)) and total > 0:
            frac = done / total
        if isinstance(frac, (int, float)):
            return {"fraction": max(0.0, min(1.0, float(frac))), "done": done, "total": total,
                    "message": str(p.get("message") or ""), "source": "progress file"}
    best = None
    for line in re.split(r"[\r\n]+", text or ""):
        m = PROGRESS_RE.search(line)
        if m:
            if m.group(1) is not None:
                d, t = int(m.group(1)), int(m.group(2))
                best = {"fraction": (d / t) if t else 0.0, "done": d, "total": t}
            else:
                best = {"fraction": float(m.group(3)) / 100.0, "done": None, "total": None}
            best.update(message=m.group(4).strip(), source="log PROGRESS line")
            continue
        for m in TQDM_RE.finditer(line):
            d, t = int(m.group(2)), int(m.group(3))
            best = {"fraction": (d / t) if t else int(m.group(1)) / 100.0, "done": d, "total": t,
                    "message": line[:m.start()].strip().rstrip(":"), "source": "log progress bar"}
    if best:
        best["fraction"] = max(0.0, min(1.0, best["fraction"]))
    return best


def job_view(job, now, lines=12):
    v = {k: job.get(k) for k in ("id", "name", "command", "cwd", "log", "pid", "external", "submitted", "started",
                                 "ended", "rc", "state")}
    text = tail_text(job.get("log"))
    if job.get("started") and not job.get("ended"):
        pobj = _read_json(job["progress_file"]) if job.get("progress_file") else None
        prog = parse_progress(text, pobj)
        v["elapsed"] = now - job["started"]
        if prog:
            f = prog["fraction"]
            if 0.0 < f < 1.0:
                prog["eta_s"] = v["elapsed"] * (1.0 - f) / f
            v["progress"] = prog
        try:
            v["log_age"] = now - os.path.getmtime(job["log"]) if job.get("log") else None
        except OSError:
            v["log_age"] = None
    elif job.get("started") and job.get("ended"):
        v["elapsed"] = job["ended"] - job["started"]
    v["tail"] = tail_lines(text, lines) if text else []
    return v


# ---------------------------------------------------------------- runner

class Runner:
    def __init__(self, root, interval=2.0):
        self.root = root
        self.interval = interval
        self.procs = {}         # job id -> Popen of jobs this server started
        self.lock = threading.Lock()
        queue_dirs(root)

    def step(self):
        with self.lock:
            running = jobs(self.root, "running")
            for j in running:
                p = self.procs.get(j["id"])
                if p is not None:
                    rc = p.poll()
                    if rc is None:
                        continue
                    self.procs.pop(j["id"], None)
                    j.update(rc=rc, ended=time.time(), state="ok" if rc == 0 else "failed")
                    move(self.root, j, "running", "done")
                elif not process_alive(j.get("pid"), j.get("pid_created")):
                    # an external job, or one a previous server started: the exit code is not known
                    j.update(ended=time.time(), state="ended", rc=j.get("rc"))
                    move(self.root, j, "running", "done")
            owned = [j for j in jobs(self.root, "running") if not j.get("external")]
            if owned:
                return
            pending = jobs(self.root, "pending")
            if pending:
                self.start(pending[0])

    def start(self, job):
        os.makedirs(os.path.dirname(job["log"]), exist_ok=True)
        env = dict(os.environ, COMPUTE_JOB_ID=job["id"], COMPUTE_PROGRESS_FILE=job["progress_file"],
                   PYTHONUNBUFFERED="1")
        log = open(job["log"], "ab")
        kw = {"creationflags": 0x00000200 | 0x08000000} if WIN else {"start_new_session": True}
        try:
            p = subprocess.Popen(job["command"], shell=True, cwd=job.get("cwd") or None, stdout=log,
                                 stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, **kw)
        except OSError as e:
            log.write(("compute_monitor: could not start: %s\n" % e).encode())
            log.close()
            job.update(started=time.time(), ended=time.time(), rc=None, state="failed")
            move(self.root, job, "pending", "done")
            return
        log.close()
        self.procs[job["id"]] = p
        job.update(pid=p.pid, pid_created=process_created(p.pid), started=time.time(), state="running")
        move(self.root, job, "pending", "running")

    def loop(self, stop):
        while not stop.is_set():
            try:
                self.step()
            except Exception as e:  # keep the queue going; the page shows the error
                sys.stderr.write("runner: %r\n" % (e,))
            stop.wait(self.interval)


# ---------------------------------------------------------------- GPU / system sampling

NV_QUERY = "index,name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,clocks.sm"


def parse_nvidia_line(line):
    f = [x.strip() for x in line.split(",")]
    if len(f) < 8:
        return None

    def num(x):
        try:
            return float(x)
        except ValueError:
            return None
    used, total = num(f[3]), num(f[4])
    return {"index": f[0], "name": f[1], "util": num(f[2]), "mem_used": used * 2 ** 20 if used is not None else None,
            "mem_total": total * 2 ** 20 if total is not None else None, "temp": num(f[5]), "power": num(f[6]),
            "sm_clock": num(f[7])}


class NvidiaSmi:
    """nvidia-smi in loop mode (one process, a line per card every 500 ms).

    Why not the Windows counters for the NVIDIA card: during the SynthPose CUDA run on juno (2026-12-18) the Windows
    "3D" engine showed about 50 % while nvidia-smi showed 100 % most of the time (60 s, 30 paired samples: means 41.5
    vs 57.7 %). nvidia-smi's utilization.gpu is NVIDIA's own measure (percent of time a kernel was running), so the
    page shows it for NVIDIA cards, averaged over the last 2 s because single readings jump between 0 and 100.
    """

    def __init__(self, window_s=2.0):
        self.window_s = window_s
        self.hist = {}          # index -> list of (t, sample)

    def feed(self, line, t=None):
        r = parse_nvidia_line(line)
        if not r:
            return
        t = time.time() if t is None else t
        h = self.hist.setdefault(r["index"], [])
        h.append((t, r))
        while h and h[0][0] < t - self.window_s:
            h.pop(0)

    def latest(self, now=None):
        now = time.time() if now is None else now
        out = []
        for idx, h in sorted(self.hist.items()):
            if not h or h[-1][0] < now - 10:
                continue          # nvidia-smi stopped answering
            r = dict(h[-1][1])
            u = [s["util"] for _, s in h if s["util"] is not None]
            r["util_now"] = r["util"]
            r["util"] = round(sum(u) / len(u), 1) if u else None
            out.append(r)
        return out

    def run(self, stop):
        exe = shutil.which("nvidia-smi")
        if not exe:
            return
        while not stop.is_set():
            try:
                p = subprocess.Popen([exe, "--query-gpu=" + NV_QUERY, "--format=csv,noheader,nounits", "-lms", "500"],
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                     creationflags=0x08000000 if WIN else 0)
                for line in p.stdout:
                    self.feed(line)
                    if stop.is_set():
                        break
                p.kill()
            except OSError:
                return
            stop.wait(5)


def linux_system():
    s = {}
    try:
        with open("/proc/meminfo") as f:
            m = {l.split(":")[0]: int(l.split()[1]) * 1024 for l in f}
        s["mem_total"], s["mem_used"] = m["MemTotal"], m["MemTotal"] - m["MemAvailable"]
    except (OSError, KeyError, ValueError):
        pass
    return s


class Sampler:
    """Latest system sample. On Windows a gpu_sampler.ps1 child prints one JSON line per interval."""

    def __init__(self, interval=2.0, fake=None):
        self.interval = interval
        self.latest = fake or {}
        self.nvsmi = NvidiaSmi()
        self.err = None
        self.fake = fake is not None
        self._cpu_prev = None

    def _linux_cpu(self):
        try:
            with open("/proc/stat") as f:
                v = [int(x) for x in f.readline().split()[1:]]
        except OSError:
            return None
        idle, tot = v[3] + v[4], sum(v)
        prev, self._cpu_prev = self._cpu_prev, (idle, tot)
        if not prev or tot == prev[1]:
            return None
        return round(100.0 * (1 - (idle - prev[0]) / (tot - prev[1])), 1)

    def run(self, stop):
        if self.fake:
            return
        threading.Thread(target=self.nvsmi.run, args=(stop,), daemon=True).start()
        if not WIN:
            while not stop.is_set():
                s = linux_system()
                s.update(t=time.time(), cpu=self._linux_cpu(), gpus=[], procs=[])
                self.latest = s
                stop.wait(self.interval)
            return
        ps = os.path.join(HERE, "gpu_sampler.ps1")
        while not stop.is_set():
            try:
                p = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps,
                                      "-Interval", str(self.interval)], stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, creationflags=0x08000000)
                for line in p.stdout:
                    if stop.is_set():
                        break
                    try:
                        self.latest = json.loads(line.decode("utf-8", errors="replace"))
                        self.err = None
                    except ValueError:
                        pass
                p.kill()
                self.err = "GPU sampler ended; restarting"
            except OSError as e:
                self.err = "GPU sampler: %s" % e
            stop.wait(5)

    def snapshot(self):
        s = dict(self.latest)
        gpus = [dict(g) for g in s.get("gpus") or []]
        nv = self.nvsmi.latest()
        for g in gpus:
            g["util_windows"] = g.get("util")
            g["util_source"] = "Windows GPU engine counters"
            for n in nv:
                if n["name"] and n["name"] in g.get("name", "") and n["util"] is not None:
                    g["nvidia"] = n
                    g["util"] = n["util"]
                    g["util_source"] = "nvidia-smi, mean of 2 s"
        names = {g.get("luid"): g.get("name") for g in gpus}
        tot = {g.get("luid"): g.get("dedicated_total") for g in gpus}
        procs = []
        for p in s.get("procs") or []:
            p = dict(p)
            t = tot.get(p.get("luid"))
            # Windows' per-process memory counter gave 72 GB for one Chrome process on a 6 GB card (juno,
            # 2026-12-18): values above the card's size are dropped instead of shown.
            if t and p.get("dedicated") and p["dedicated"] > t:
                p["dedicated"] = None
            p["gpu"] = names.get(p.get("luid"))
            procs.append(p)
        procs.sort(key=lambda p: -(p.get("util") or 0))
        if not gpus and nv:          # no Windows counters (Linux): NVIDIA cards from nvidia-smi alone
            gpus = [{"name": n["name"], "util": n["util"], "util_source": "nvidia-smi, mean of 2 s",
                     "dedicated_used": n["mem_used"],
                     "dedicated_total": n["mem_total"], "nvidia": n} for n in nv]
        s.update(gpus=gpus, procs=procs, sampler_error=self.err)
        return s


# ---------------------------------------------------------------- HTTP

def status(root, sampler, now=None):
    now = now or time.time()
    running = jobs(root, "running")
    run_pids = {j.get("pid") for j in running}
    snap = sampler.snapshot()
    for p in snap.get("procs", []):
        p["job"] = p.get("pid") in run_pids
    return {"host": socket.gethostname(), "now": now, "system": snap,
            "running": [job_view(j, now) for j in running],
            "pending": [job_view(j, now, lines=0) for j in jobs(root, "pending")],
            "done": [job_view(j, now, lines=6) for j in reversed(jobs(root, "done")[-DONE_SHOWN:])]}


class Terminal:
    """One lasting shell for the page's terminal panel (PowerShell on Windows, bash elsewhere).

    Why (2026-12-18, user): "make remote input for server terminal": type commands on juno from another computer.
    Lines go to the shell's stdin, so the folder (cd) and variables carry over from one command to the next. The shell
    has no console, so Ctrl+C cannot be delivered: "Restart" stops the shell with its children and starts a new one.
    Programs that wait for a key press or draw full-screen (vim, a password prompt) do not work here.
    """
    MAX_LINES = 5000

    def __init__(self, root, cwd=None):
        self.root = root
        self.cwd = cwd or os.path.expanduser("~")
        self.lines = []          # (seq, text)
        self.seq = 0
        self.lock = threading.Lock()
        self.proc = None
        self.history = os.path.join(root, "terminal_history.log")

    def _add(self, text):
        with self.lock:
            for t in text.split("\n"):
                self.seq += 1
                self.lines.append((self.seq, t.rstrip("\r")))
            del self.lines[:-self.MAX_LINES]

    def start(self):
        if WIN:
            cmd = ["powershell", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", "-"]
            kw = {"creationflags": 0x00000200 | 0x08000000}
        else:
            cmd = ["bash", "--noprofile", "--norc", "-s"]
            kw = {"start_new_session": True}
        env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
        self.proc = subprocess.Popen(cmd, cwd=self.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, env=env, **kw)
        if WIN:   # output as UTF-8 so Korean text in tool output survives the pipe
            self._write("[Console]::OutputEncoding = [Text.Encoding]::UTF8; $OutputEncoding = [Text.Encoding]::UTF8")
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()
        self._add("# shell started (%s, pid %d) in %s" % ("PowerShell" if WIN else "bash", self.proc.pid, self.cwd))

    def _read(self, proc):
        buf = b""
        while True:
            ch = proc.stdout.read1(4096) if hasattr(proc.stdout, "read1") else proc.stdout.read(1)
            if not ch:
                break
            buf += ch
            *done, buf = buf.split(b"\n")
            for d in done:
                self._add(decode(d))
        if buf:
            self._add(decode(buf))
        self._add("# shell ended (exit code %s)" % proc.wait())

    def _write(self, line):
        self.proc.stdin.write((line + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def send(self, line, who=""):
        if "\n" in line or "\r" in line:
            raise ValueError("one line at a time")
        if not self.alive():
            self.start()
        with open(self.history, "a", encoding="utf-8") as f:   # who typed what, kept next to the queue
            f.write("%s\t%s\t%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), who, line))
        self._add("> " + line)
        self._write(line)

    def restart(self, who=""):
        if self.alive():
            kill_tree(self.proc.pid)
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                pass
        with open(self.history, "a", encoding="utf-8") as f:
            f.write("%s\t%s\t# restart\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), who))
        self.start()

    def since(self, seq):
        with self.lock:
            return {"seq": self.seq, "alive": self.alive(), "lines": [t for s, t in self.lines if s > seq][-1000:]}


def make_handler(root, sampler, key=None, terminal=None):
    page = os.path.join(HERE, "index.html")

    def key_ok(given):
        return not key or hmac.compare_digest((given or "").encode(), key.encode())

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype):
            b = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(b)

        def _json(self, code, obj):
            return self._send(code, json.dumps(obj), "application/json")

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if not key_ok(q.get("key", [""])[0]):
                return self._send(403, "Add ?key=... to the address.\n", "text/plain; charset=utf-8")
            if u.path in ("/", "/index.html"):
                with open(page, "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if u.path == "/api/status":
                st = status(root, sampler)
                st["input"] = terminal is not None
                return self._json(200, st)
            if u.path == "/api/log":
                jid = q.get("id", [""])[0]
                if not re.fullmatch(r"[0-9A-Za-z-]+", jid):
                    return self._json(400, {})
                j = next((_read_json(job_path(root, s, jid)) for s in STATES
                          if os.path.isfile(job_path(root, s, jid))), None)
                if not j:
                    return self._json(404, {})
                lines = tail_lines(tail_text(j.get("log"), 262144), 400)
                return self._json(200, {"id": jid, "log": j.get("log"), "lines": lines})
            if u.path == "/api/term" and terminal is not None:
                try:
                    since = int(q.get("since", ["0"])[0])
                except ValueError:
                    since = 0
                return self._json(200, terminal.since(since))
            return self._send(404, "not found\n", "text/plain")

        def do_POST(self):
            # Input only with --allow-input, which needs --key. The key travels in the X-Key header, and the body
            # must be JSON: a page on another site can send neither without the browser asking this server first
            # (CORS preflight), which it never allows, so another site cannot type into the terminal.
            u = urlparse(self.path)
            if terminal is None:
                return self._send(403, "input is off (serve --allow-input --key KEY)\n", "text/plain")
            if not key or not key_ok(self.headers.get("X-Key")):
                return self._send(403, "wrong or missing key\n", "text/plain")
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._send(415, "JSON only\n", "text/plain")
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(n, 65536)) or b"{}")
            except ValueError:
                return self._json(400, {"error": "bad JSON"})
            who = self.client_address[0]
            try:
                if u.path == "/api/term/input":
                    terminal.send(str(body.get("line", "")), who)
                    return self._json(200, {"ok": True})
                if u.path == "/api/term/restart":
                    terminal.restart(who)
                    return self._json(200, {"ok": True})
                if u.path == "/api/submit":
                    j = submit(root, str(body.get("name") or ""), str(body.get("command") or "").strip(),
                               str(body.get("cwd") or "") or None)
                    return self._json(200, {"ok": True, "id": j["id"]})
                if u.path == "/api/cancel":
                    jid = str(body.get("id", ""))
                    if not re.fullmatch(r"[0-9A-Za-z-]+", jid):
                        return self._json(400, {"error": "bad id"})
                    return self._json(200, {"ok": True, "result": cancel(root, jid)})
            except ValueError as e:
                return self._json(400, {"error": str(e)})
            return self._send(404, "not found\n", "text/plain")

    return H


def lan_addresses():
    out = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            out.add(info[4][0])
    except OSError:
        pass
    return sorted(a for a in out if not a.startswith("127."))


def serve(args):
    root = os.path.abspath(args.dir)
    queue_dirs(root)
    stop = threading.Event()
    sampler = Sampler(args.interval)
    threading.Thread(target=sampler.run, args=(stop,), daemon=True).start()
    runner = Runner(root, args.interval)
    if not args.no_run:
        threading.Thread(target=runner.loop, args=(stop,), daemon=True).start()
    terminal = None
    if args.allow_input:
        if not args.key or len(args.key) < 8:
            sys.exit("--allow-input needs --key with at least 8 characters: the page then runs commands on this PC")
        terminal = Terminal(root, args.term_cwd)
        terminal.start()
    httpd = ThreadingHTTPServer((args.bind, args.port), make_handler(root, sampler, args.key, terminal))
    k = ("?key=" + args.key) if args.key else ""
    print("compute monitor: queue %s" % root)
    for a in ["127.0.0.1"] + lan_addresses():
        print("  http://%s:%d/%s" % (a, args.port, k))
    sys.stdout.flush()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dir", default=os.environ.get("COMPUTE_QUEUE_DIR", DEFAULT_DIR), help="queue folder")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="web page + run the queue")
    s.add_argument("--port", type=int, default=DEFAULT_PORT)
    s.add_argument("--bind", default="0.0.0.0", help="0.0.0.0 = reachable from other computers")
    s.add_argument("--key", default=None, help="if set, the page needs ?key=KEY")
    s.add_argument("--interval", type=float, default=2.0, help="seconds between samples")
    s.add_argument("--no-run", action="store_true", help="show only; do not start queued jobs")
    s.add_argument("--allow-input", action="store_true",
                   help="terminal panel, queue and cancel buttons on the page (needs --key)")
    s.add_argument("--term-cwd", default=None, help="folder the terminal starts in (default: home)")
    s = sub.add_parser("submit", help="add a job to the queue")
    s.add_argument("--name", required=True)
    s.add_argument("--cwd", default=None)
    s.add_argument("--log", default=None, help="log file (default DIR/logs/<id>.log)")
    s.add_argument("command", nargs=argparse.REMAINDER, help="-- then the command line")
    s = sub.add_parser("watch", help="follow a job this monitor did not start")
    s.add_argument("--name", required=True)
    s.add_argument("--pid", type=int, required=True)
    s.add_argument("--log", default=None)
    s.add_argument("--progress", default=None, help="progress JSON file the job writes")
    sub.add_parser("list", help="print the queue")
    s = sub.add_parser("cancel", help="remove a pending job or stop a running one")
    s.add_argument("id")
    a = ap.parse_args(argv)
    if a.cmd == "serve":
        return serve(a)
    if a.cmd == "submit":
        cmd = a.command[1:] if a.command[:1] == ["--"] else a.command
        if not cmd:
            ap.error("give the command after --")
        command = cmd[0] if len(cmd) == 1 else subprocess.list2cmdline(cmd) if WIN else " ".join(
            __import__("shlex").quote(c) for c in cmd)
        try:
            j = submit(a.dir, a.name, command, a.cwd, a.log)
        except ValueError as e:
            ap.error(str(e))
        print("queued %s  (log %s)" % (j["id"], j["log"]))
    elif a.cmd == "watch":
        j = watch(a.dir, a.name, a.pid, a.log, a.progress)
        print("watching %s pid %d" % (j["id"], a.pid))
    elif a.cmd == "list":
        queue_dirs(a.dir)
        for st in STATES:
            for j in jobs(a.dir, st)[-DONE_SHOWN:]:
                print("%-8s %-22s %-30s %s" % (st, j["id"], (j.get("name") or "")[:30], j.get("state") or ""))
    elif a.cmd == "cancel":
        print(cancel(a.dir, a.id))


if __name__ == "__main__":
    main()
