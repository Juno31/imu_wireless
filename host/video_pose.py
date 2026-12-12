"""Markerless pose: 2D body keypoints in every aligned GoPro video of a trial (Review: "Video pose"), then 3D trunk
and pelvis angles when a camera calibration applies (phase 2), and the camera calibration itself ("Camera
calibration" on a trial that recorded the ChArUco board).

Asked for 2026-12-11 ("markerless pose estimation with recorded, synced GoPro videos"; the user chose option A of the
plan: 3D trunk and pelvis from the three cameras, phase 1 = 2D keypoints first; 2026-12-12 the user chose the printed
A1 board over calibrating from the participant's keypoints). Writes

    <trial>/video/pose/<trial>_<cam>_keypoints.csv   one row per frame of the aligned video, frame k = IMU time
                                                     t0_imu_s + k / fps (columns: pose_worker.header())
    <trial>/video/pose/<trial>_<cam>_pose.mp4        the aligned video with the skeleton drawn on it (H.264)
    <trial>/video/pose/<trial>_pose3d.csv            3D keypoints (pose3d_worker.py), when a calibration applies
    <trial>/video/pose/<trial>_trunk_angles.csv      thorax / pelvis / thorax-pelvis angles from the 3D keypoints
    <trial>/video/pose/pose.json                     model, device, speed, detection counts, the aligned.json
                                                     (time base, offsets and their sources) the keypoints belong to,
                                                     and "pose3d": cameras used / left out, calibration used
    <board trial>/video/camcal/camera_calibration.json   lens + placement of every camera (camcal_worker.py)
    (a recording uses the last calibration that passed its checks and was recorded before it, from any date or
    participant: the cameras are calibrated once per placement, not per participant; user, 2026-12-12)

A replaced calibration is kept, renamed with its creation time (README rule 4). 3D uses only cameras whose video
start is known better than the timestamp window (plan V8) and, when both are known, whose serial matches the one
calibrated under that name.

The aligned videos (video_aligned.py) are made first when the trial has none. Recorded files are only read (README
rule 4): imu.csv, the camera files and the aligned files are not changed.

The detector runs in its own Python environment, so the GUI's own environment stays as it is: IMU_POSE_PYTHON if
set, else the conda env imu_pose (environment-pose.yml, made by setup.bat --pose or on the first press), else
.pose_env in the top folder (venv + pip of the same pins; used when conda is not installed, and kept where it already
works). The model weights, about 100 MB, are downloaded on first run.
"""
import csv
import json
import os
import glob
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
LENS_FILE = "lens_calibration.json"   # <lens trial>/video/camcal/: one camera's lens from its own board recording (2026-12-13)
SELFCAL_WORKER = os.path.join(HERE, "selfcal_worker.py")
SELF_SUBDIR = "selfcal"     # data/<date>/<subject>/selfcal/camera_calibration.json: self-calibration of a session
SELF_MIN_TRUNK_PCT = 20.0   # lab: a trial takes part in the self-calibration when >= 2 cameras saw the trunk in this
                            # share of its frames (S999 trials without a person in view stay out)
# board printed from project file charuco_7x5_115mm_A1.pdf (OpenCV DICT_5X5_100); square size as measured on the print
BOARD = {"squares": "7x5", "square_mm": 115.0, "marker_mm": 86.0, "dict": "DICT_5X5_100"}
CAL_MAX_RMS_PX = 1.0       # plan V6 (lab threshold): lens model reprojection error
CAL_MAX_SCALE_PCT = 1.0    # plan V7 (lab threshold): board squares triangulated from the cameras vs the printed size
_LOW = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)


POSE_CONDA_ENV = "imu_pose"          # conda env from environment-pose.yml (setup.bat --pose; conda thread, 2026-12-12)
ENV_YML = os.path.join(TOP, "environment-pose.yml")
_conda_py = {}


def _conda_exe():
    home = os.path.expanduser("~")
    for c in (os.path.join(home, d, "Scripts", "conda.exe") for d in ("miniconda3", "anaconda3")):
        if os.path.isfile(c):
            return c
    return shutil.which("conda")


def conda_env_python():
    """python of the conda env imu_pose, or None: the user-folder miniconda3 / anaconda3 first, then `conda run`
    (the same order as start.bat uses for the env daq). Cached: `conda run` takes seconds."""
    if "exe" in _conda_py:
        return _conda_py["exe"]
    home = os.path.expanduser("~")
    sub = ("python.exe",) if os.name == "nt" else ("bin", "python")
    exe = next((c for c in (os.path.join(home, d, "envs", POSE_CONDA_ENV, *sub) for d in ("miniconda3", "anaconda3"))
                if os.path.isfile(c)), None)
    conda = _conda_exe()
    if not exe and conda:
        try:
            r = subprocess.run([conda, "run", "-n", POSE_CONDA_ENV, "python", "-c", "import sys; print(sys.executable)"],
                               capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL, creationflags=_LOW)
            out = (r.stdout or "").strip().splitlines()
            if r.returncode == 0 and out and os.path.isfile(out[-1].strip()):
                exe = out[-1].strip()
        except (OSError, subprocess.SubprocessError):
            pass
    _conda_py["exe"] = exe
    return exe


def venv_python():
    return os.path.join(ENV_DIR, "Scripts", "python.exe") if os.name == "nt" else os.path.join(ENV_DIR, "bin", "python")


def env_python():
    """Python that runs the workers: IMU_POSE_PYTHON, then the conda env imu_pose, then .pose_env."""
    exe = os.environ.get("IMU_POSE_PYTHON")
    if exe:
        return exe
    return conda_env_python() or venv_python()


def pinned_packages():
    """The pip pins of environment-pose.yml (one place for the versions), else PACKAGES."""
    try:
        with open(ENV_YML, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return list(PACKAGES)
    pins, ind = [], None
    for ln in lines:
        t = ln.split("#", 1)[0].rstrip()
        if ind is None:
            if t.strip() == "- pip:":
                ind = len(t) - len(t.lstrip())
            continue
        if not t.strip():
            continue
        if len(t) - len(t.lstrip()) <= ind or not t.strip().startswith("- "):
            break
        pins.append(t.strip()[2:].strip().strip("'\""))
    return pins or list(PACKAGES)


def env_ready(exe):
    try:
        r = subprocess.run([exe, "-c", "import rtmlib, openvino, cv2, scipy.signal; cv2.aruco.CharucoBoard"], capture_output=True, timeout=120,
                           creationflags=_LOW)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def make_env(log=lambda text: None):
    """Make the pose environment. Returns its python. With conda installed: the conda env imu_pose from
    environment-pose.yml; without conda: .pose_env (venv + pip install of the same pins)."""
    exe = os.environ.get("IMU_POSE_PYTHON")
    if exe:
        if not env_ready(exe):
            raise RuntimeError(f"IMU_POSE_PYTHON={exe} has no rtmlib / openvino / cv2 (with aruco) / scipy")
        return exe
    if env_ready(venv_python()):       # an existing working .pose_env (e.g. juno's since 2026-12-11) is kept
        return venv_python()
    conda = _conda_exe()
    if conda and os.path.isfile(ENV_YML):
        have = conda_env_python()
        args = ["env", "update" if have else "create", "-n", POSE_CONDA_ENV, "-f", ENV_YML]
        log("conda " + " ".join(args[:2]) + f" {POSE_CONDA_ENV} from environment-pose.yml (needs internet once)")
        r = subprocess.run([conda, *args, *([] if have else ["--yes"])], capture_output=True, text=True,
                           timeout=3600, stdin=subprocess.DEVNULL, creationflags=_LOW)
        _conda_py.clear()
        exe = conda_env_python()
        if r.returncode != 0 or not exe or not env_ready(exe):
            tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or ["conda failed"]
            raise RuntimeError(f"the conda env {POSE_CONDA_ENV} could not be made: " + tail[0][:200])
        return exe
    exe = venv_python()
    if not os.path.isfile(exe):
        log("making the pose environment (.pose_env)")
        r = subprocess.run([sys.executable, "-m", "venv", ENV_DIR], capture_output=True, text=True, timeout=600,
                           creationflags=_LOW)
        if r.returncode != 0 or not os.path.isfile(exe):
            raise RuntimeError("could not make .pose_env: " + ((r.stderr or r.stdout or "").strip()[-200:]))
    pins = pinned_packages()
    log("installing " + ", ".join(pins) + " into .pose_env (needs internet once)")
    r = subprocess.run([exe, "-m", "pip", "install", "--disable-pip-version-check", *pins], capture_output=True,
                       text=True, timeout=1800, creationflags=_LOW)
    if r.returncode != 0 or not env_ready(exe):
        tail = (r.stderr or r.stdout or "").strip().splitlines()[-1:] or ["pip failed"]
        raise RuntimeError("the pose packages could not be installed: " + tail[0][:200])
    return exe


def csv_name(trial, cam):
    return f"{trial}_{cam}_keypoints.csv"


def overlay_name(trial, cam):
    """The aligned video with the skeleton drawn on it (user, 2026-12-12)."""
    return f"{trial}_{cam}_pose.mp4"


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
            # an empty cell (a keypoint the worker left out; seen in synthetic files, 2026-12-12) = score 0, not drawn
            kp.append([0.0 if v == "" else round(float(v), 1) if (i % 3) != 2 else round(float(v), 2)
                       for i, v in enumerate(row[3:])])
    return {"names": names, "frames": len(kp), "kp": kp}


def read_points3d(path, step=4):
    """pose3d.csv -> {"names", "t", "X": [[x, y, z] or None per keypoint] per kept frame, "err", "conf", "step"}:
    every step-th frame (the 3D skeleton view; 119.88 / 4 = 30 frames/s)."""
    with open(path, newline="", encoding="utf-8") as f:
        r = csv.reader(f)
        head = next(r)
        names = [h[:-2] for h in head[2::6]] if len(head) > 2 and head[7].endswith("_conf") else [h[:-2] for h in head[2::5]]
        width = 6 if head[7].endswith("_conf") else 5
        t, X, err, conf = [], [], [], []
        for i, row in enumerate(r):
            if i % max(1, step):
                continue
            t.append(float(row[1]))
            fx, fe, fc = [], [], []
            for k in range(len(names)):
                c = row[2 + width * k: 2 + width * (k + 1)]
                fx.append([round(float(v), 4) for v in c[:3]] if c[0] else None)
                fe.append(float(c[4]) if c[4] else None)
                fc.append(float(c[5]) if width == 6 and c[5] else None)
            X.append(fx)
            err.append(fe)
            conf.append(fc)
    return {"names": names, "t": t, "X": X, "err": err, "conf": conf, "step": step}


def data_root(folder):
    """data/<date>/<subject>/<trial> -> data (all calibrations of every date are searched there)."""
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.normpath(folder))))


def recorded_at(folder):
    """Unix time a recording started: the "start" row of events.csv (PC clock), else the folder's time."""
    try:
        with open(os.path.join(folder, "events.csv"), newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if row.get("kind") == "start" and row.get("pc_time_s"):
                    return float(row["pc_time_s"])
    except (OSError, ValueError):
        pass
    try:
        return os.path.getmtime(folder)
    except OSError:
        return None


def calibrations(root):
    """Every camera calibration under the data folder that passed its checks: [(recorded unix, path, dict)], oldest
    first. User, 2026-12-12: the cameras are calibrated once, not per participant; a recording uses the calibration
    recorded last before it."""
    out = []
    for p in glob.glob(os.path.join(root, "*", "*", "*", "video", CAL_SUBDIR, CAL_FILE)):
        try:
            with open(p, encoding="utf-8") as f:
                cal = json.load(f)
        except (OSError, ValueError):
            continue
        if not (cal.get("checks") or {}).get("ok"):
            continue
        t = cal.get("recorded_unix")
        if t is None:
            t = recorded_at(os.path.dirname(os.path.dirname(os.path.dirname(p))))
        if t is not None:
            out.append((float(t), p, cal))
    return sorted(out, key=lambda x: x[0])


def lens_calibrations(root):
    """Every lens calibration (step 3 Camera, A: one camera, board moved in front of it) under the data folder:
    [(recorded unix, path, dict)], oldest first; failed ones included (dict["checks"]["ok"] says which)."""
    out = []
    for p in glob.glob(os.path.join(root, "*", "*", "*", "video", CAL_SUBDIR, LENS_FILE)):
        try:
            with open(p, encoding="utf-8") as f:
                cal = json.load(f)
        except (OSError, ValueError):
            continue
        t = cal.get("recorded_unix")
        if t is None:
            t = recorded_at(os.path.dirname(os.path.dirname(os.path.dirname(p))))
        if t is not None:
            out.append((float(t), p, cal))
    return sorted(out, key=lambda x: x[0])


def lens_for(root, cam, serial, before=None):
    """The last PASSING lens calibration of this camera (by serial; by name when the serial is unknown) recorded
    before `before` (unix; None = any): (path, dict) or None. A camera keeps its lens when it is moved, so a lens
    recording stays valid until the camera's settings (resolution, lens mode) change; the image size is checked
    when the lens is used (camcal_worker --intrinsics)."""
    best = None
    for t, p, cal in lens_calibrations(root):
        if not (cal.get("checks") or {}).get("ok") or (before is not None and t > before + 1.0):
            continue
        if (serial and cal.get("serial") == serial) or (not serial and not cal.get("serial") and cal.get("cam") == cam):
            best = (p, cal)
    return best


def session_of(folder):
    """data/<date>/<subject>/<trial> -> data/<date>/<subject>."""
    return os.path.dirname(os.path.normpath(folder))


def self_calibration(session):
    """(path, dict) of the session's camera self-calibration, or None."""
    p = os.path.join(session, SELF_SUBDIR, CAL_FILE)
    try:
        with open(p, encoding="utf-8") as f:
            return p, json.load(f)
    except (OSError, ValueError):
        return None


CHOICE_FILE = "calibration_choice.json"   # <trial>/video/: the operator's choice of calibration (2026-12-13)


def _load_cal(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _cal_ok(cal):
    """A calibration that may be used: a board one that passed its checks, or a self-calibration that passed."""
    if not cal:
        return False
    if cal.get("method") == "self":
        return bool(cal.get("ok"))
    return bool((cal.get("checks") or {}).get("ok"))


def calibration_choice(folder):
    """The calibration file chosen for this recording (path relative to the data folder), or None (automatic)."""
    c = _load_cal(os.path.join(folder, "video", CHOICE_FILE))
    return (c or {}).get("file") or None


def calibration_options(folder):
    """Calibrations the operator can choose for a recording (user, 2026-12-13: "among calibrations of the recordings
    of session & participant"): every board calibration that passed its checks recorded in the same
    data/<date>/<subject> folder, and that folder's self-calibration when it passed. Oldest first:
    [{"file": path relative to the data folder, "summary": cal_summary}]."""
    root, session = data_root(folder), session_of(folder)
    out = []
    for t, p, cal in calibrations(root):
        if os.path.normpath(os.path.dirname(os.path.dirname(os.path.dirname(p)))).startswith(os.path.normpath(session) + os.sep):
            out.append((t, p, cal))
    sc = self_calibration(session)
    if sc and sc[1].get("ok"):
        out.append((float(sc[1].get("created_unix") or os.path.getmtime(sc[0])), sc[0], sc[1]))
    return [{"file": os.path.relpath(p, root).replace("\\", "/"), "summary": cal_summary(p, cal, folder)}
            for t, p, cal in sorted(out, key=lambda x: x[0])]


def set_calibration_choice(folder, rel):
    """Save the operator's choice (rel = path relative to the data folder) or clear it (rel None / "": automatic).
    Only a calibration from calibration_options is accepted. The recording's own files are not touched (rule 4):
    the choice is a separate file, and the 3D is made again by the operator."""
    p = os.path.join(folder, "video", CHOICE_FILE)
    if not rel:
        if os.path.isfile(p):
            os.remove(p)
        return None
    if rel not in {o["file"] for o in calibration_options(folder)}:
        raise ValueError("not a passing calibration of this session and participant: " + str(rel))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"file": rel, "set": time.strftime("%Y-%m-%d %H:%M:%S")}, f, indent=2)
    return rel


def calibration_for(folder):
    """The camera calibration that applies to a recording: the operator's choice for this recording when one is saved
    and still passes (2026-12-13), else the session's self-calibration when it passed its checks and is switched on
    for the session (default; 2026-12-12: cameras may be moved between sessions, so a self-calibration is never used
    outside its own session), else the last board calibration that passed its checks and was recorded before (or
    with) it, from any date and participant. (path, dict) or None."""
    ch = calibration_choice(folder)
    if ch:
        p = os.path.join(data_root(folder), ch)
        cal = _load_cal(p)
        if _cal_ok(cal):
            return p, cal
    return auto_calibration_for(folder)


def auto_calibration_for(folder):
    """The calibration chosen by time alone (no operator choice): see calibration_for."""
    sc = self_calibration(session_of(folder))
    if sc and sc[1].get("ok") and sc[1].get("use_for_session", True):
        return sc
    return board_calibration_for(folder)


def board_calibration_for(folder):
    """The last passing board calibration recorded before (or with) the recording. (path, dict) or None."""
    t = recorded_at(folder)
    best = None
    for tc, p, cal in calibrations(data_root(folder)):
        if t is None or tc <= t + 1.0:
            best = (p, cal)
    return best


def latest_calibration(root):
    """The newest passing calibration (what the next recording will use), or None."""
    c = calibrations(root)
    return (c[-1][1], c[-1][2]) if c else None


def calibration_state(folder):
    """cal_summary of the calibration that applies now, with how it was chosen: "choice" (the operator's, saved in
    video/calibration_choice.json), "auto" (by time); "choice_invalid" when a saved choice no longer passes or is
    gone (the automatic one applies then); "rel" = its path relative to the recording, as pose3d["calibration"]
    names the one the 3D was made with."""
    c = calibration_for(folder)
    ch = calibration_choice(folder)
    if not c:
        return {"chosen_by": "auto", "choice_invalid": bool(ch)} if ch else None
    out = cal_summary(c[0], c[1], folder)
    root = data_root(folder)
    out["file"] = os.path.relpath(c[0], root).replace("\\", "/")
    out["rel"] = os.path.relpath(c[0], folder).replace("\\", "/")
    out["chosen_by"] = "choice" if ch and out["file"] == ch else "auto"
    out["choice_invalid"] = bool(ch) and out["chosen_by"] != "choice"
    return out


def cal_summary(path, cal, folder):
    intr = cal.get("intrinsics") or {}
    sc = cal.get("scale_check") or {}
    return {"file": os.path.relpath(path, data_root(folder) if folder else os.path.dirname(path)).replace("\\", "/"),
            "created": cal.get("created"), "recorded": cal.get("recorded"),
            "from_trial": cal.get("trial"), "cams": sorted((cal.get("extrinsics") or {}).keys()),
            "rms_px": {c: v.get("rms_px") for c, v in intr.items()}, "scale_err_pct": sc.get("max_abs_err_pct"),
            "lens_src": {c: v.get("source") for c, v in intr.items() if v.get("source")},
            "checks": cal.get("checks"), "method": cal.get("method", "board"),
            "metric": bool((cal.get("scale") or {"metric": True}).get("metric", True))}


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
        self._cancel_now = False               # one job runs at a time: Cancel of the running job (Pose all)
        self.worker = WORKER                   # tests put stand-ins here
        self.cal_worker = CAL_WORKER
        self.pose3d_worker = POSE3D_WORKER
        self.selfcal_worker = SELFCAL_WORKER
        self.ready = env_ready

    def state(self, folder):
        with self.lock:
            j = dict(self.jobs.get(folder) or {})
        cal = calibration_state(folder)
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
        return {"cams": {c: {k: v.get(k) for k in ("frames", "frames_with_person", "frames_written", "person_reacquired",
                                                    "frames_trunk_ok", "trunk_ok_pct",
                                                    "device", "frames_per_s", "seconds", "width", "height", "overlay_file")}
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

    def cancel(self, folder):
        """Stop the running job of this folder (Pose all: Cancel): the worker is killed, its partial files removed,
        and the trial is left as it was before (no error state)."""
        with self.lock:
            j = self.jobs.get(folder)
            if not j or j.get("state") not in ("running", "installing"):
                return
            j["cancel"] = True
            self._cancel_now = True
        with self.aligner.lock:                  # the aligned videos being made first (Aligner.run, no job of its own)
            ap = self.aligner.procs.get(folder)
        for p in (self.proc, ap):
            if p is not None and p.poll() is None:
                try:
                    p.kill()
                except OSError:
                    pass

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
        self._cancel_now = False
        try:
            if kind == "calibration":
                res = self.run_calibration(folder, video, lambda **kv: self._set(folder, **kv))
                with self.lock:
                    self.jobs.pop(folder, None)
                ck = res["checks"]
                self.log("info" if ck["ok"] else "warn", f"{trial}: camera calibration saved ({res['summary']})", "video")
                return
            if kind == "lens":
                res = self.run_lens(folder, video, lambda **kv: self._set(folder, **kv))
                with self.lock:
                    self.jobs.pop(folder, None)
                self.log("info" if res["checks"]["ok"] else "warn", f"{trial}: lens calibration saved ({res['summary']})", "video")
                return
            if kind == "selfcal":
                res = self.run_selfcal(folder, video, lambda **kv: self._set(folder, **kv))
                with self.lock:
                    self.jobs.pop(folder, None)
                self.log("info" if res["ok"] else "warn", f"{os.path.basename(folder)}: camera self-calibration saved "
                         f"({res['summary']})", "video")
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
            if self._cancel_now:
                with self.lock:
                    self.jobs.pop(folder, None)          # as before the press: pose.json (if any) is untouched
                self.log("info", f"{trial}: video pose cancelled", "video")
                return
            self._set(folder, state="error", error=str(e) or type(e).__name__)
            what = {"calibration": "camera calibration", "selfcal": "camera self-calibration",
                    "lens": "lens calibration"}.get(kind, "video pose")
            self.log("warn", f"{trial}: {what} not made: {e}", "video")

    # ---- shared steps ----
    ALIGN_SHARE = 25          # % of the progress bar for making the aligned videos first (display only)

    def _aligned(self, folder, video, set_state):
        """The trial's aligned videos (made first when missing). Returns (dir, aligned.json, base %): the progress bar
        gives the first ALIGN_SHARE % to the alignment when it had to be made here."""
        adir = os.path.join(folder, "video", video_aligned.SUBDIR)
        apath = os.path.join(adir, "aligned.json")
        base = 0
        if not os.path.isfile(apath):
            set_state(step="saving the aligned videos first", pct=0)
            self.aligner.run(folder, video["cams"], video.get("imu_end_s"),
                             lambda pct, step: set_state(step="aligned videos: " + step,
                                                         pct=int(self.ALIGN_SHARE * (pct or 0) / 100)))
            base = self.ALIGN_SHARE
        with open(apath, encoding="utf-8") as f:
            return adir, json.load(f), base

    def _env(self, set_state):
        exe = env_python()
        if not self.ready(exe):
            set_state(state="installing", step="installing the pose packages (once)")
            self.log("info", "making the pose environment (once: conda env imu_pose, or .pose_env without conda)", "video")
            exe = make_env(lambda text: set_state(step=text))
            set_state(state="running")
        return exe

    def _worker(self, cmd, part, on_msg):
        """Run a worker (JSON lines on stdout); stderr to <part>.log (a file: a full pipe would stall). Returns its
        "done" dict; raises with the last stderr line on failure, after removing <part> and the log."""
        if self._cancel_now:
            raise RuntimeError("cancelled")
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
        if self._cancel_now or p.returncode != 0 or done is None:
            for x in (part, logp):
                if os.path.exists(x):
                    os.remove(x)
            raise RuntimeError("cancelled" if self._cancel_now else tail[0][:300] if tail else f"worker exit {p.returncode}")
        os.remove(logp)
        return done

    # ---- 2D (+ 3D) ----
    def run(self, folder, video, set_state=lambda **kv: None):
        adir, al, base = self._aligned(folder, video, set_state)
        exe = self._env(set_state)
        span = 90 - base                                   # 2D keypoints: base .. 90 %, 3D: 92 %
        import video_h264                                  # ffmpeg for the overlay videos (the aligned videos need it too)
        ffmpeg = video_h264.find_ffmpeg()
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
            ov = os.path.join(odir, overlay_name(trial, cam))
            cmd = [exe, self.worker, "--video", src, "--out", dst + ".part", "--t0", repr(al["t0_imu_s"]),
                   "--fps", repr(al["fps"])]
            if ffmpeg:
                cmd += ["--overlay", ov + ".part.mp4", "--ffmpeg", ffmpeg]
            set_state(step=f"{cam}: loading the model", pct=int(base + span * k / len(cams)))

            def prog(m, k=k, cam=cam):
                if "progress" in m:
                    n = m.get("frames") or al["frames"]
                    set_state(step=f"{cam}: frame {m['progress']} of {n}",
                              pct=int(base + span * (k + m["progress"] / max(1, n)) / len(cams)))
            try:
                done = self._worker(cmd, dst + ".part", prog)
            except RuntimeError as e:
                if os.path.exists(ov + ".part.mp4"):
                    os.remove(ov + ".part.mp4")
                raise RuntimeError(f"{cam}: {e}") from None
            os.replace(dst + ".part", dst)
            if ffmpeg and os.path.isfile(ov + ".part.mp4"):
                os.replace(ov + ".part.mp4", ov)
                done["overlay_file"] = os.path.basename(ov)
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
                      "trunk_min_score (lab threshold); with several people one is followed (pose_worker.Picker): frames_written = rows "
                      "with a person, person_reacquired = times the followed person was lost and the largest taken again. Made from the aligned videos as saved: save the aligned "
                      "videos and run the pose again after changing a camera offset."}
        set_state(step="3D: triangulating", pct=92)
        pj["pose3d"] = self.run_3d(folder, exe, al, out, {c["name"]: c.get("serial") for c in video.get("cams", [])})
        with open(os.path.join(odir, "pose.json"), "w", encoding="utf-8") as f:
            json.dump(pj, f, indent=2)
        return pj

    def rerun_3d(self, folder, video, set_state=lambda **kv: None):
        """Only the 3D step, on the saved 2D keypoints (e.g. after a calibration was recorded later)."""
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
            return {"skipped": "no camera calibration recorded before this recording (step 3, Calibration: camera calibration)"}
        path, cal = c
        if not cal.get("extrinsics"):
            return {"skipped": f"the calibration {os.path.basename(path)} has no camera placement (board not seen "
                               "still on the floor by every camera)", "calibration": os.path.relpath(path, folder).replace("\\", "/")}
        use, why = usable_cams(cal, {k: v for k, v in al["cams"].items() if k in out}, serials)
        if len(use) < 2:
            return {"skipped": "fewer than 2 cameras qualify: " + "; ".join(f"{k}: {v}" for k, v in why.items()),
                    "excluded": why, "calibration": os.path.relpath(path, folder).replace("\\", "/")}
        trial = os.path.basename(os.path.normpath(folder))
        odir = os.path.join(folder, "video", SUBDIR)
        pts, ang = os.path.join(odir, f"{trial}_pose3d.csv"), os.path.join(odir, f"{trial}_trunk_angles.csv")
        kp = json.dumps([[cam, os.path.join(odir, out[cam]["file"])] for cam in use])
        trc = os.path.join(odir, f"{trial}_pose3d.trc")
        cmd = [exe, self.pose3d_worker, "--cal", path, "--kp", kp, "--out-points", pts + ".part",
               "--out-angles", ang + ".part", "--trial", trial, "--trc", trc]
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
                    meta=f"{trial}_pose3d.json", calibration=rel, calibration_created=cal.get("created"),
                    calibration_method=cal.get("method", "board"))

    # ---- camera calibration (a trial that recorded the ChArUco board) ----
    def run_calibration(self, folder, video, set_state=lambda **kv: None):
        adir, al, base = self._aligned(folder, video, set_state)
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
        # 2026-12-13 (user: lens of each camera and placement of all cameras as separate steps): each camera's lens
        # from its own lens recording made before this one; a camera without one gets its lens from this recording
        serials = {c["name"]: c.get("serial") for c in video.get("cams", [])}
        t_rec = recorded_at(folder)
        given = {}
        for c, _v in vids:
            lf = lens_for(data_root(folder), c, serials.get(c), t_rec)
            if lf:
                li = (lf[1].get("intrinsics") or {}).get(lf[1].get("cam")) or {}
                given[c] = dict(li, source=f"lens recording {lf[1].get('trial')} ({lf[1].get('recorded')})")
        ipath = os.path.join(cdir, "lens_used.json")
        if given:
            with open(ipath, "w", encoding="utf-8") as f:
                json.dump(given, f, indent=2)
            cmd += ["--intrinsics", ipath]
        set_state(step="looking for the board", pct=0)
        self._worker(cmd, dst + ".part", lambda m: set_state(step=str(m.get("progress", "")), pct=int(base + (100 - base) * m.get("pct", 0) / 100)))
        with open(dst + ".part", encoding="utf-8") as f:
            cal = json.load(f)
        os.remove(dst + ".part")
        if given and os.path.isfile(ipath):
            os.remove(ipath)
        rms = {c: v.get("rms_px") for c, v in (cal.get("intrinsics") or {}).items()}
        sc = (cal.get("scale_check") or {}).get("max_abs_err_pct")
        checks = {"lens_rms_ok": bool(rms) and all(r is not None and r <= CAL_MAX_RMS_PX for r in rms.values()),
                  "placement_ok": bool(cal.get("extrinsics")) and len(cal["extrinsics"]) == len(vids),
                  "scale_ok": sc is not None and sc <= CAL_MAX_SCALE_PCT,
                  "limits": {"rms_px": CAL_MAX_RMS_PX, "scale_err_pct": CAL_MAX_SCALE_PCT}}
        checks["ok"] = checks["lens_rms_ok"] and checks["placement_ok"] and checks["scale_ok"]
        cal.update(trial=trial, checks=checks, aligned_t0_imu_s=al.get("t0_imu_s"), recorded_unix=t_rec,
                   recorded=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t_rec)) if t_rec else None,
                   serials={c["name"]: c.get("serial") for c in video.get("cams", []) if c.get("serial")})
        _keep_old(dst)
        with open(dst, "w", encoding="utf-8") as f:
            json.dump(cal, f, indent=2)
        src = {c: v.get("source") for c, v in (cal.get("intrinsics") or {}).items()}
        own = [c for c, v in src.items() if v == "this recording"]
        summ = ", ".join(f"{c} {r} px" for c, r in rms.items()) + f"; scale error {sc} %" + \
            (f"; lens from this recording for {', '.join(own)} (no lens recording)" if own else "") + \
            ("; placement of every camera found" if checks["placement_ok"] else "; board NOT seen still on the floor by every camera")
        summ += "; used for the recordings from now on" if checks["ok"] else "; NOT used (a check failed)"
        return {"checks": checks, "summary": summ, "file": dst}

    # ---- lens of one camera from its own board recording (step 3 Camera, A; 2026-12-13) ----
    def run_lens(self, folder, video, set_state=lambda **kv: None):
        """video: {"cams": [{"name", "serial", "files": [{"file"}]}]} of a lens recording (one camera). The camera's
        own file is used (one camera: nothing to align). Saves video/camcal/lens_calibration.json."""
        cams = [c for c in video.get("cams", []) if c.get("files")]
        if len(cams) != 1:
            raise ValueError(f"a lens recording has one camera's video; this one has {len(cams)}")
        c = cams[0]
        files = c["files"]
        if len(files) != 1:
            raise ValueError("the lens recording was split into chapters; record a shorter one (under about 8 min)")
        exe = self._env(set_state)
        trial = os.path.basename(os.path.normpath(folder))
        cdir = os.path.join(folder, "video", CAL_SUBDIR)
        os.makedirs(cdir, exist_ok=True)
        dst = os.path.join(cdir, LENS_FILE)
        src = os.path.join(folder, "video", files[0]["file"])
        cmd = [exe, self.cal_worker, "--videos", json.dumps([[c["name"], src]]), "--fps", "119.88",
               "--out", dst + ".part", "--lens-only", "--squares", BOARD["squares"],
               "--square-mm", repr(BOARD["square_mm"]), "--marker-mm", repr(BOARD["marker_mm"]), "--dict", BOARD["dict"]]
        set_state(step="looking for the board", pct=0)
        err = None
        try:
            self._worker(cmd, dst + ".part", lambda m: set_state(step=str(m.get("progress", "")), pct=int(m.get("pct", 0) * 1.25)))
            with open(dst + ".part", encoding="utf-8") as f:
                cal = json.load(f)
            os.remove(dst + ".part")
        except RuntimeError as e:                # no lens (board not seen often enough): saved as a failed result
            err = str(e)
            cal = {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": "lens", "intrinsics": {}, "error": err}
        rms = ((cal.get("intrinsics") or {}).get(c["name"]) or {}).get("rms_px")
        checks = {"lens_rms_ok": rms is not None and rms <= CAL_MAX_RMS_PX, "limits": {"rms_px": CAL_MAX_RMS_PX}}
        checks["ok"] = checks["lens_rms_ok"]
        t_rec = recorded_at(folder)
        cal.update(trial=trial, cam=c["name"], serial=c.get("serial"), checks=checks, recorded_unix=t_rec,
                   recorded=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t_rec)) if t_rec else None)
        _keep_old(dst)
        with open(dst, "w", encoding="utf-8") as f:
            json.dump(cal, f, indent=2)
        summ = (f"{c['name']}: lens {rms} px" if rms is not None else f"{c['name']}: no lens ({err})") + \
            ("; used from now on" if checks["ok"] else "; NOT used (a check failed)")
        return {"checks": checks, "summary": summ, "file": dst}

    # ---- camera self-calibration of a session from the participant's keypoints (2026-12-12) ----
    def selfcal_trials(self, session):
        """Trials of the session with 2D keypoints in which >= 2 cameras saw the trunk often enough:
        [(folder, pose.json)], and the reasons the others are left out."""
        use, why = [], {}
        for d in sorted(glob.glob(os.path.join(session, "*", "video", SUBDIR, "pose.json"))):
            folder = os.path.dirname(os.path.dirname(os.path.dirname(d)))
            name = os.path.basename(folder)
            try:
                with open(d, encoding="utf-8") as f:
                    pj = json.load(f)
            except (OSError, ValueError):
                why[name] = "pose.json unreadable"
                continue
            good = [c for c, v in pj.get("cams", {}).items() if (v.get("trunk_ok_pct") or 0) >= SELF_MIN_TRUNK_PCT]
            if len(good) < 2:
                why[name] = (f"trunk seen in >= {SELF_MIN_TRUNK_PCT:g} % of the frames by {len(good)} camera(s) "
                             "(nobody in view?)")
                continue
            use.append((folder, pj))
        return use, why

    def selfcal_state(self, session):
        with self.lock:
            j = dict(self.jobs.get(session) or {})
        sc = self_calibration(session)
        cal = None
        if sc:
            p, c = sc
            cal = {"file": os.path.relpath(p, session).replace("\\", "/"), "created": c.get("created"),
                   "ok": c.get("ok"), "use_for_session": c.get("use_for_session", True), "checks": c.get("checks"),
                   "quality": c.get("quality"), "scale": c.get("scale"), "sync": c.get("sync"), "world": c.get("world"),
                   "trials": c.get("trials"), "lens": c.get("lens"),
                   "cams": {n: {"center": e.get("center"), "R": e.get("R"), "rms_px": e.get("rms_px"),
                                "K": (c.get("intrinsics") or {}).get(n, {}).get("K"),
                                "size": (c.get("intrinsics") or {}).get(n, {}).get("size"),
                                "source": (c.get("intrinsics") or {}).get(n, {}).get("source")}
                            for n, e in (c.get("extrinsics") or {}).items()}}
        trials, why = self.selfcal_trials(session)
        names = sorted({c for _, pj in trials for c in pj.get("cams", {})})
        return {"job": j or {"state": "none"}, "calibration": cal, "cams": names,
                "trials": [os.path.basename(f) for f, _ in trials], "left_out": why}

    def set_selfcal_use(self, session, on):
        sc = self_calibration(session)
        if not sc:
            raise ValueError("no self-calibration in this session")
        p, c = sc
        c["use_for_session"] = bool(on)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(c, f, indent=2)
        return self.selfcal_state(session)

    def run_selfcal(self, session, job, set_state=lambda **kv: None):
        """job: {"videos": {folder: video dict}, "opts": {"lens": "auto" | "self", "scale": None | {...},
        "refine_k1": bool, "trials": [names] or None}}. Calibrates from the session's trials with a person in view,
        then makes the 3D of every trial of the session that has 2D keypoints."""
        opts = job.get("opts") or {}
        trials, why = self.selfcal_trials(session)
        if opts.get("trials"):
            trials = [(f, pj) for f, pj in trials if os.path.basename(f) in opts["trials"]]
        if not trials:
            raise ValueError("no trial of this session has a person in view of two or more cameras: "
                             + "; ".join(f"{k}: {v}" for k, v in why.items()))
        # cameras: in every trial, with a video start better than the timestamp window (as for the 3D step)
        cams = None
        for f, pj in trials:
            ok = [c for c, v in pj["aligned"]["cams"].items() if c in pj["cams"]
                  and not str(v.get("offset_src") or "").startswith(("timestamps", "unknown"))]
            cams = ok if cams is None else [c for c in cams if c in ok]
        cams = sorted(cams or [])
        if len(cams) < 2:
            raise ValueError("fewer than 2 cameras have keypoints and a known video start in all these trials")
        exe = self._env(set_state)
        spec = [[os.path.basename(f), [[c, os.path.join(f, "video", SUBDIR, pj["cams"][c]["file"])] for c in cams]]
                for f, pj in trials]
        sdir = os.path.join(session, SELF_SUBDIR)
        os.makedirs(sdir, exist_ok=True)
        dst = os.path.join(sdir, CAL_FILE)
        fps = float(trials[0][1]["aligned"]["fps"])
        w, h = trials[0][1]["cams"][cams[0]].get("width") or 1920, trials[0][1]["cams"][cams[0]].get("height") or 1080
        cmd = [exe, self.selfcal_worker, "--kp", json.dumps(spec), "--out", dst + ".part", "--fps", repr(fps),
               "--size", f"{w}x{h}"]
        lens = {"source": "self-calibration (estimated focal length)"}
        board = latest_calibration(data_root(trials[0][0])) if opts.get("lens", "auto") == "auto" else None
        serials = {}
        for f, _ in trials:
            for c in (job.get("videos") or {}).get(f, {}).get("cams", []):
                if c.get("serial"):
                    serials[c["name"]] = c["serial"]
        if board and all(c in (board[1].get("intrinsics") or {}) for c in cams) and all(
                not serials.get(c) or not (board[1].get("serials") or {}).get(c) or serials[c] == board[1]["serials"][c]
                for c in cams):
            cmd += ["--intrinsics", board[0]]
            lens = {"source": "board lens calibration (measured, fixed)",
                    "file": os.path.relpath(board[0], data_root(trials[0][0])).replace("\\", "/")}
        if opts.get("refine_k1"):
            cmd.append("--refine-k1")
        if opts.get("scale"):
            cmd += ["--scale", json.dumps(opts["scale"])]
        set_state(step="self-calibration: " + ", ".join(t for t, _ in spec), pct=2)
        self._worker(cmd, dst + ".part", lambda m: set_state(step=str(m.get("progress", "")), pct=int(0.8 * m.get("pct", 0))))
        with open(dst + ".part", encoding="utf-8") as f:
            cal = json.load(f)
        os.remove(dst + ".part")
        t_rec = recorded_at(trials[0][0])
        cal.update(session=os.path.basename(os.path.dirname(session)) + "/" + os.path.basename(session),
                   lens=lens, left_out=why, use_for_session=True, recorded_unix=t_rec,
                   serials={c: serials.get(c) for c in cams if serials.get(c)})
        _keep_old(dst)
        with open(dst, "w", encoding="utf-8") as f:
            json.dump(cal, f, indent=2)
        # 3D of every trial of the session that has 2D keypoints, with this calibration
        done3d, failed = [], {}
        allp = sorted(glob.glob(os.path.join(session, "*", "video", SUBDIR, "pose.json")))
        for i, d in enumerate(allp):
            folder = os.path.dirname(os.path.dirname(os.path.dirname(d)))
            set_state(step=f"3D: {os.path.basename(folder)}", pct=80 + int(20 * i / max(1, len(allp))))
            try:
                self.rerun_3d(folder, (job.get("videos") or {}).get(folder) or {"cams": []})
                done3d.append(os.path.basename(folder))
            except Exception as e:  # noqa: BLE001  (one trial must not stop the others)
                failed[os.path.basename(folder)] = str(e)
        rep = (cal.get("quality") or {}).get("reprojection") or {}
        summ = ("checks passed" if cal.get("ok") else "a check FAILED: " + ", ".join(
            k for k, v in (cal.get("checks") or {}).items() if not v.get("ok"))) + "; reprojection " + ", ".join(
            f"{c} {v.get('median_px')} px" for c, v in rep.items()) + ("; metric" if (cal.get("scale") or {}).get("metric")
                                                                      else "; scale arbitrary") + \
            f"; 3D made for {len(done3d)} trial(s)" + (f", failed for {len(failed)}" if failed else "")
        return {"ok": bool(cal.get("ok")), "summary": summ, "file": dst, "3d": done3d, "3d_failed": failed}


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
