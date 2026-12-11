"""Markerless pose: 2D body keypoints in every aligned GoPro video of a trial (Review: "Video pose"), then 3D trunk
and pelvis angles when a camera calibration applies (phase 2), and the camera calibration itself ("Camera
calibration" on a trial that recorded the ChArUco board).

Asked for 2026-12-11 ("markerless pose estimation with recorded, synced GoPro videos"; the user chose option A of the
plan: 3D trunk and pelvis from the three cameras, phase 1 = 2D keypoints first; 2026-12-12 the user chose the printed
A1 board over calibrating from the participant's keypoints). Writes

    <trial>/video/pose/<trial>_<cam>_keypoints.csv   one row per frame of the aligned video, frame k = IMU time
                                                     t0_imu_s + k / fps (columns: pose_worker.header())
    <trial>/video/pose/<trial>_pose3d.csv            3D keypoints (pose3d_worker.py), when a calibration applies
    <trial>/video/pose/<trial>_trunk_angles.csv      thorax / pelvis / thorax-pelvis angles from the 3D keypoints
    <trial>/video/pose/pose.json                     model, device, speed, detection counts, the aligned.json
                                                     (time base, offsets and their sources) the keypoints belong to,
                                                     and "pose3d": cameras used / left out, calibration used
    <board trial>/video/camcal/camera_calibration.json   lens + placement of every camera (camcal_worker.py)
    data/<date>/camera_calibration.json              copy of the day's last calibration that passed its checks; it
                                                     applies to every trial of that date without its own

A replaced calibration is kept, renamed with its creation time (README rule 4). 3D uses only cameras whose video
start is known better than the timestamp window (plan V8) and, when both are known, whose serial matches the one
calibrated under that name.

The aligned videos (video_aligned.py) are made first when the trial has none. Recorded files are only read (README
rule 4): imu.csv, the camera files and the aligned files are not changed.

The detector runs in its own Python environment (.pose_env in the top folder, made with venv from this Python and
filled with pip on first use, about 300 MB; the model weights, about 100 MB, are downloaded on first run), so the
GUI's own environment stays as it is. IMU_POSE_PYTHON = another Python to run pose_worker.py with.
"""
import csv
import json
import os
import shutil
import subprocess
import sys
import threading
import time

import video_aligned

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(HERE)
ENV_DIR = os.path.join(TOP, ".pose_env")
WORKER = os.path.join(HERE, "pose_worker.py")
SUBDIR = "pose"
# versions the pipeline was measured with on juno (2026-12-11)
PACKAGES = ["rtmlib==0.0.16", "openvino==2026.5.1", "scipy==1.17.1"]   # scipy: phase 2 filter (pose3d_worker)
CAL_WORKER = os.path.join(HERE, "camcal_worker.py")
POSE3D_WORKER = os.path.join(HERE, "pose3d_worker.py")
CAL_SUBDIR = "camcal"
CAL_FILE = "camera_calibration.json"
# board printed from project file charuco_7x5_115mm_A1.pdf (OpenCV DICT_5X5_100); square size as measured on the print
BOARD = {"squares": "7x5", "square_mm": 115.0, "marker_mm": 86.0, "dict": "DICT_5X5_100"}
CAL_MAX_RMS_PX = 1.0       # plan V6 (lab threshold): lens model reprojection error
CAL_MAX_SCALE_PCT = 1.0    # plan V7 (lab threshold): board squares triangulated from the cameras vs the printed size
_LOW = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)


def env_python():
    exe = os.environ.get("IMU_POSE_PYTHON")
    if exe:
        return exe
    return os.path.join(ENV_DIR, "Scripts", "python.exe") if os.name == "nt" else os.path.join(ENV_DIR, "bin", "python")


def env_ready(exe):
    try:
        r = subprocess.run([exe, "-c", "import rtmlib, openvino, cv2, scipy.signal; cv2.aruco.CharucoBoard"], capture_output=True, timeout=120,
                           creationflags=_LOW)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def make_env(log=lambda text: None):
    """venv + pip install of PACKAGES. Returns the environment's python."""
    exe = env_python()
    if os.environ.get("IMU_POSE_PYTHON"):
        if not env_ready(exe):
            raise RuntimeError(f"IMU_POSE_PYTHON={exe} has no rtmlib / openvino / cv2 (with aruco) / scipy")
        return exe
    if not os.path.isfile(exe):
        log("making the pose environment (.pose_env)")
        r = subprocess.run([sys.executable, "-m", "venv", ENV_DIR], capture_output=True, text=True, timeout=600,
                           creationflags=_LOW)
        if r.returncode != 0 or not os.path.isfile(exe):
            raise RuntimeError("could not make .pose_env: " + ((r.stderr or r.stdout or "").strip()[-200:]))
    log("installing " + ", ".join(PACKAGES) + " into .pose_env (needs internet once)")
    r = subprocess.run([exe, "-m", "pip", "install", "--disable-pip-version-check", *PACKAGES], capture_output=True,
                       text=True, timeout=1800, creationflags=_LOW)
    if r.returncode != 0 or not env_ready(exe):
        tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or ["pip failed"]
        raise RuntimeError("the pose packages could not be installed: " + tail[0][:200])
    return exe


def csv_name(trial, cam):
    return f"{trial}_{cam}_keypoints.csv"


def read_keypoints(path):
    """CSV -> {"names", "frames", "kp": [[x, y, s] * 26 or None per frame]} for the Review overlay."""
    with open(path, newline="", encoding="utf-8") as f:
        r = csv.reader(f)
        head = next(r)
        names = [h[:-2] for h in head[3::3]]
        kp = []
        for row in r:
            if not row[3]:
                kp.append(None)
                continue
            kp.append([round(float(v), 1) if (i % 3) != 2 else round(float(v), 2) for i, v in enumerate(row[3:])])
    return {"names": names, "frames": len(kp), "kp": kp}


def date_dir(folder):
    """data/<date>/<subject>/<trial> -> data/<date> (where the day's camera calibration is kept)."""
    return os.path.dirname(os.path.dirname(os.path.normpath(folder)))


def calibration_for(folder):
    """The camera calibration that applies to a trial: its own (a board trial) or the day's. (path, dict) or None."""
    for p in (os.path.join(folder, "video", CAL_SUBDIR, CAL_FILE), os.path.join(date_dir(folder), CAL_FILE)):
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8") as f:
                    return p, json.load(f)
            except (OSError, ValueError):
                continue
    return None


def cal_summary(path, cal, folder):
    intr = cal.get("intrinsics") or {}
    sc = cal.get("scale_check") or {}
    return {"file": os.path.relpath(path, folder).replace("\\", "/"), "created": cal.get("created"),
            "from_trial": cal.get("trial"), "cams": sorted((cal.get("extrinsics") or {}).keys()),
            "rms_px": {c: v.get("rms_px") for c, v in intr.items()}, "scale_err_pct": sc.get("max_abs_err_pct"),
            "checks": cal.get("checks")}


def usable_cams(cal, aligned_cams, serials):
    """Cameras that can take part in the 3D step, and the reasons the others cannot. Plan V8: a camera whose video
    start is known only from the timestamp window (tens to hundreds of ms) is left out."""
    use, why = [], {}
    extr = cal.get("extrinsics") or {}
    for c, v in sorted(aligned_cams.items()):
        src = str(v.get("offset_src") or "")
        if c not in extr:
            why[c] = "not in the camera calibration"
        elif src.startswith("timestamps") or src.startswith("unknown"):
            why[c] = "video start known only from timestamps (" + src + ")"
        elif serials.get(c) and (cal.get("serials") or {}).get(c) and serials[c] != cal["serials"][c]:
            why[c] = f"another camera (serial {serials[c]}) than the calibrated {c} ({cal['serials'][c]})"
        else:
            use.append(c)
    return use, why


def read_angles(path):
    """trunk_angles.csv -> {"t": [...], "cols": {name: [... or None]}} for the Review comparison."""
    with open(path, newline="", encoding="utf-8") as f:
        r = csv.reader(f)
        head = next(r)
        rows = list(r)
    t = [float(x[1]) for x in rows]
    cols = {h: [None if x[i] == "" else float(x[i]) for x in rows] for i, h in enumerate(head) if i >= 2}
    return {"t": t, "cols": cols}


class Poser:
    """One job per trial folder, in a background thread; state(folder) for the Review page.
    Jobs: "pose" (2D keypoints, then 3D when a calibration applies) and "calibration" (a ChArUco board trial)."""

    def __init__(self, aligner, log=None):
        self.aligner = aligner
        self.log = log or (lambda level, text, src="video": None)
        self.jobs = {}
        self.lock = threading.Lock()
        self.proc = None
        self._stop = False
        self.worker = WORKER                   # tests put stand-ins here
        self.cal_worker = CAL_WORKER
        self.pose3d_worker = POSE3D_WORKER
        self.ready = env_ready

    def state(self, folder):
        with self.lock:
            j = dict(self.jobs.get(folder) or {})
        c = calibration_for(folder)
        cal = cal_summary(c[0], c[1], folder) if c else None
        if j:
            return dict(j, calibration=cal)
        p = os.path.join(folder, "video", SUBDIR, "pose.json")
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8") as f:
                    return dict(self.summary(json.load(f)), state="done", pct=100, error="", calibration=cal)
            except (OSError, ValueError, KeyError):
                pass
        return {"state": "none", "pct": 0, "error": "", "calibration": cal}

    @staticmethod
    def summary(pj):
        return {"cams": {c: {k: v.get(k) for k in ("frames", "frames_with_person", "frames_trunk_ok", "trunk_ok_pct",
                                                    "device", "frames_per_s", "seconds", "width", "height")}
                         for c, v in pj["cams"].items()},
                "t0_imu_s": pj["aligned"]["t0_imu_s"], "fps": pj["aligned"]["fps"], "created": pj.get("created"),
                "trunk_min_score": pj.get("trunk_min_score"), "pose3d": pj.get("pose3d")}

    def start(self, folder, video, kind="pose"):
        with self.lock:
            j = self.jobs.get(folder)
            if j and j["state"] in ("running", "installing"):
                return dict(j)
            if any(x["state"] in ("running", "installing") for x in self.jobs.values()):
                raise ValueError("another trial's video pose or calibration is running; wait for it to finish")
            self.jobs[folder] = {"state": "running", "pct": 0, "error": "", "step": "starting", "kind": kind}
        threading.Thread(target=self._run, args=(folder, video, kind), name="video-pose", daemon=True).start()
        return self.state(folder)

    def shutdown(self):
        self._stop = True
        p = self.proc
        if p and p.poll() is None:
            p.kill()

    def _set(self, folder, **kv):
        with self.lock:
            self.jobs.setdefault(folder, {}).update(kv)

    def _run(self, folder, video, kind):
        trial = os.path.basename(os.path.normpath(folder))
        try:
            if kind == "calibration":
                res = self.run_calibration(folder, video, lambda **kv: self._set(folder, **kv))
                with self.lock:
                    self.jobs.pop(folder, None)
                ck = res["checks"]
                self.log("info" if ck["ok"] else "warn", f"{trial}: camera calibration saved ({res['summary']})", "video")
                return
            if kind == "pose3d":
                pj = self.rerun_3d(folder, video, lambda **kv: self._set(folder, **kv))
            else:
                pj = self.run(folder, video, lambda **kv: self._set(folder, **kv))
            parts = [f"{c} {v.get('trunk_ok_pct')} %" for c, v in pj["cams"].items()]
            p3 = pj.get("pose3d") or {}
            extra = (f"; 3D from {', '.join(p3['cams'])}, trunk in 3D in {p3['trunk_frames_3d_pct']} % of the frames"
                     if p3.get("cams") else f"; no 3D: {p3.get('skipped')}" if p3.get("skipped") else "")
            with self.lock:
                self.jobs.pop(folder, None)              # state() reads pose.json from now on
            self.log("info", f"{trial}: video pose saved (video/{SUBDIR}/); shoulders + hips found in "
                             + ", ".join(parts) + extra, "video")
        except Exception as e:
            self._set(folder, state="error", error=str(e) or type(e).__name__)
            what = "camera calibration" if kind == "calibration" else "video pose"
            self.log("warn", f"{trial}: {what} not made: {e}", "video")

    # ---- shared steps ----
    def _aligned(self, folder, video, set_state):
        adir = os.path.join(folder, "video", video_aligned.SUBDIR)
        apath = os.path.join(adir, "aligned.json")
        if not os.path.isfile(apath):
            set_state(step="saving the aligned videos first", pct=0)
            self.aligner.run(folder, video["cams"], video.get("imu_end_s"),
                             lambda pct, step: set_state(step="aligned videos: " + step, pct=0))
        with open(apath, encoding="utf-8") as f:
            return adir, json.load(f)

    def _env(self, set_state):
        exe = env_python()
        if not self.ready(exe):
            set_state(state="installing", step="installing the pose packages (once)")
            self.log("info", "installing the pose packages into .pose_env (once; rtmlib + OpenVINO + SciPy)", "video")
            exe = make_env(lambda text: set_state(step=text))
            set_state(state="running")
        return exe

    def _worker(self, cmd, part, on_msg):
        """Run a worker (JSON lines on stdout); stderr to <part>.log (a file: a full pipe would stall). Returns its
        "done" dict; raises with the last stderr line on failure, after removing <part> and the log."""
        logp = part + ".log"
        err = open(logp, "w+", encoding="utf-8", errors="replace")
        done = None
        try:
            self.proc = p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, stdin=subprocess.DEVNULL,
                                             text=True, errors="replace", creationflags=_LOW, cwd=HERE)
            for line in p.stdout:
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if "done" in m:
                    done = m["done"]
                else:
                    on_msg(m)
            p.wait()
            p.stdout.close()
            err.seek(0)
            tail = [x for x in err.read().strip().splitlines() if x.strip()][-1:]
        finally:
            self.proc = None
            err.close()
        if self._stop:
            raise RuntimeError("stopped")
        if p.returncode != 0 or done is None:
            for x in (part, logp):
                if os.path.exists(x):
                    os.remove(x)
            raise RuntimeError(tail[0][:300] if tail else f"worker exit {p.returncode}")
        os.remove(logp)
        return done

    # ---- 2D (+ 3D) ----
    def run(self, folder, video, set_state=lambda **kv: None):
        adir, al = self._aligned(folder, video, set_state)
        exe = self._env(set_state)
        trial = os.path.basename(os.path.normpath(folder))
        odir = os.path.join(folder, "video", SUBDIR)
        os.makedirs(odir, exist_ok=True)
        cams = [(c, v) for c, v in al["cams"].items() if v.get("file")]
        if not cams:
            raise ValueError("the aligned videos list no files")
        out = {}
        for k, (cam, v) in enumerate(cams):
            src = os.path.join(adir, v["file"])
            dst = os.path.join(odir, csv_name(trial, cam))
            cmd = [exe, self.worker, "--video", src, "--out", dst + ".part", "--t0", repr(al["t0_imu_s"]),
                   "--fps", repr(al["fps"])]
            set_state(step=f"{cam}: loading the model", pct=int(90 * k / len(cams)))

            def prog(m, k=k, cam=cam):
                if "progress" in m:
                    n = m.get("frames") or al["frames"]
                    set_state(step=f"{cam}: frame {m['progress']} of {n}",
                              pct=int(90 * (k + m["progress"] / max(1, n)) / len(cams)))
            try:
                done = self._worker(cmd, dst + ".part", prog)
            except RuntimeError as e:
                raise RuntimeError(f"{cam}: {e}") from None
            os.replace(dst + ".part", dst)
            done.update(file=os.path.basename(dst), video=v["file"],
                        trunk_ok_pct=round(100.0 * done["frames_trunk_ok"] / max(1, done["frames"]), 1))
            if done["frames"] != al["frames"]:
                done["warning"] = f"{done['frames']} frames read, the aligned video should have {al['frames']}"
            out[cam] = done
        pj = {"created": time.strftime("%Y-%m-%d %H:%M:%S"),
              "aligned": {k: al.get(k) for k in ("t0_imu_s", "t1_imu_s", "fps", "frames")}
              | {"cams": {c: {k: v.get(k) for k in ("offset_s", "offset_src", "first_frame", "residual_ms")}
                          for c, v in al["cams"].items()}},
              "trunk_min_score": 0.5, "cams": out,
              "note": "keypoints in pixels of the aligned video (origin top left, y down), Halpe26 order; row k = IMU "
                      "time t0_imu_s + k / fps; frames_trunk_ok = both shoulders and both hips with confidence >= "
                      "trunk_min_score (lab threshold). Made from the aligned videos as saved: save the aligned "
                      "videos and run the pose again after changing a camera offset."}
        set_state(step="3D: triangulating", pct=92)
        pj["pose3d"] = self.run_3d(folder, exe, al, out, {c["name"]: c.get("serial") for c in video.get("cams", [])})
        with open(os.path.join(odir, "pose.json"), "w", encoding="utf-8") as f:
            json.dump(pj, f, indent=2)
        return pj

    def rerun_3d(self, folder, video, set_state=lambda **kv: None):
        """Only the 3D step, on the saved 2D keypoints (e.g. after the day's calibration was recorded later)."""
        p = os.path.join(folder, "video", SUBDIR, "pose.json")
        if not os.path.isfile(p):
            raise ValueError("no 2D video pose for this trial yet: press Video pose")
        with open(p, encoding="utf-8") as f:
            pj = json.load(f)
        exe = self._env(set_state)
        set_state(step="3D: triangulating", pct=50)
        al = {"cams": pj["aligned"]["cams"]}
        pj["pose3d"] = self.run_3d(folder, exe, al, pj["cams"],
                                   {c["name"]: c.get("serial") for c in video.get("cams", [])})
        pj["pose3d_created"] = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(pj, f, indent=2)
        return pj

    def run_3d(self, folder, exe, al, out, serials):
        """3D keypoints + trunk angles when a calibration applies and >= 2 cameras qualify; else {"skipped": why}."""
        c = calibration_for(folder)
        if not c:
            return {"skipped": "no camera calibration for this day (record the board and press Camera calibration)"}
        path, cal = c
        if not cal.get("extrinsics"):
            return {"skipped": f"the calibration {os.path.basename(path)} has no camera placement (board not seen "
                               "still on the floor by every camera)"}
        use, why = usable_cams(cal, {k: v for k, v in al["cams"].items() if k in out}, serials)
        if len(use) < 2:
            return {"skipped": "fewer than 2 cameras qualify: " + "; ".join(f"{k}: {v}" for k, v in why.items()),
                    "excluded": why}
        trial = os.path.basename(os.path.normpath(folder))
        odir = os.path.join(folder, "video", SUBDIR)
        pts, ang = os.path.join(odir, f"{trial}_pose3d.csv"), os.path.join(odir, f"{trial}_trunk_angles.csv")
        kp = json.dumps([[cam, os.path.join(odir, out[cam]["file"])] for cam in use])
        cmd = [exe, self.pose3d_worker, "--cal", path, "--kp", kp, "--out-points", pts + ".part",
               "--out-angles", ang + ".part"]
        try:
            done = self._worker(cmd, pts + ".part", lambda m: None)
        except RuntimeError as e:
            if os.path.exists(ang + ".part"):
                os.remove(ang + ".part")
            raise RuntimeError(f"3D: {e}") from None
        os.replace(pts + ".part", pts)
        os.replace(ang + ".part", ang)
        rel = os.path.relpath(path, folder).replace("\\", "/")
        return dict(done, cams=use, excluded=why, points=os.path.basename(pts), angles=os.path.basename(ang),
                    calibration=rel, calibration_created=cal.get("created"))

    # ---- camera calibration (a trial that recorded the ChArUco board) ----
    def run_calibration(self, folder, video, set_state=lambda **kv: None):
        adir, al = self._aligned(folder, video, set_state)
        exe = self._env(set_state)
        trial = os.path.basename(os.path.normpath(folder))
        cdir = os.path.join(folder, "video", CAL_SUBDIR)
        os.makedirs(cdir, exist_ok=True)
        dst = os.path.join(cdir, CAL_FILE)
        vids = [[c, os.path.join(adir, v["file"])] for c, v in sorted(al["cams"].items()) if v.get("file")]
        if not vids:
            raise ValueError("the aligned videos list no files")
        cmd = [exe, self.cal_worker, "--videos", json.dumps(vids), "--fps", repr(al["fps"]), "--out", dst + ".part",
               "--squares", BOARD["squares"], "--square-mm", repr(BOARD["square_mm"]),
               "--marker-mm", repr(BOARD["marker_mm"]), "--dict", BOARD["dict"]]
        set_state(step="looking for the board", pct=0)
        self._worker(cmd, dst + ".part", lambda m: set_state(step=str(m.get("progress", "")), pct=int(m.get("pct", 0))))
        with open(dst + ".part", encoding="utf-8") as f:
            cal = json.load(f)
        os.remove(dst + ".part")
        rms = {c: v.get("rms_px") for c, v in (cal.get("intrinsics") or {}).items()}
        sc = (cal.get("scale_check") or {}).get("max_abs_err_pct")
        checks = {"lens_rms_ok": bool(rms) and all(r is not None and r <= CAL_MAX_RMS_PX for r in rms.values()),
                  "placement_ok": bool(cal.get("extrinsics")) and len(cal["extrinsics"]) == len(vids),
                  "scale_ok": sc is not None and sc <= CAL_MAX_SCALE_PCT,
                  "limits": {"rms_px": CAL_MAX_RMS_PX, "scale_err_pct": CAL_MAX_SCALE_PCT}}
        checks["ok"] = checks["lens_rms_ok"] and checks["placement_ok"] and checks["scale_ok"]
        cal.update(trial=trial, checks=checks, aligned_t0_imu_s=al.get("t0_imu_s"),
                   serials={c["name"]: c.get("serial") for c in video.get("cams", []) if c.get("serial")})
        _keep_old(dst)
        with open(dst, "w", encoding="utf-8") as f:
            json.dump(cal, f, indent=2)
        day = os.path.join(date_dir(folder), CAL_FILE)
        if checks["ok"]:                     # the day's calibration: used by every trial of the date without its own
            _keep_old(day)
            shutil.copyfile(dst, day)
        summ = ", ".join(f"{c} {r} px" for c, r in rms.items()) + f"; scale error {sc} %" + \
            ("; placement of every camera found" if checks["placement_ok"] else "; board NOT seen still on the floor by every camera")
        summ += "; used for the day" if checks["ok"] else "; NOT used for the day (a check failed)"
        return {"checks": checks, "summary": summ, "file": dst}


def _keep_old(path):
    """README rule 4: a calibration that is replaced is kept, renamed with its creation time."""
    if not os.path.isfile(path):
        return
    try:
        with open(path, encoding="utf-8") as f:
            when = json.load(f).get("created") or ""
    except (OSError, ValueError):
        when = ""
    stamp = "".join(ch for ch in when if ch.isdigit()) or time.strftime("%Y%m%d%H%M%S", time.localtime(os.path.getmtime(path)))
    base, ext = os.path.splitext(path)
    new, k = f"{base}_{stamp}{ext}", 1
    while os.path.exists(new):
        new, k = f"{base}_{stamp}_{k}{ext}", k + 1
    os.replace(path, new)
