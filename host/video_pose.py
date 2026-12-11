"""Markerless pose, phase 1: 2D body keypoints in every aligned GoPro video of a trial (Review: "Video pose").

Asked for 2026-12-11 ("markerless pose estimation with recorded, synced GoPro videos"; the user chose option A of the
plan: 3D trunk and pelvis from the three cameras, phase 1 = 2D keypoints first). Writes

    <trial>/video/pose/<trial>_<cam>_keypoints.csv   one row per frame of the aligned video, frame k = IMU time
                                                     t0_imu_s + k / fps (columns: pose_worker.header())
    <trial>/video/pose/pose.json                     model, device, speed, detection counts, and the aligned.json
                                                     (time base, offsets and their sources) the keypoints belong to

The aligned videos (video_aligned.py) are made first when the trial has none. Recorded files are only read (README
rule 4): imu.csv, the camera files and the aligned files are not changed.

The detector runs in its own Python environment (.pose_env in the top folder, made with venv from this Python and
filled with pip on first use, about 300 MB; the model weights, about 100 MB, are downloaded on first run), so the
GUI's own environment stays as it is. IMU_POSE_PYTHON = another Python to run pose_worker.py with.
"""
import csv
import json
import os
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
PACKAGES = ["rtmlib==0.0.16", "openvino==2026.5.1"]
_LOW = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)


def env_python():
    exe = os.environ.get("IMU_POSE_PYTHON")
    if exe:
        return exe
    return os.path.join(ENV_DIR, "Scripts", "python.exe") if os.name == "nt" else os.path.join(ENV_DIR, "bin", "python")


def env_ready(exe):
    try:
        r = subprocess.run([exe, "-c", "import rtmlib, openvino, cv2"], capture_output=True, timeout=120,
                           creationflags=_LOW)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def make_env(log=lambda text: None):
    """venv + pip install of PACKAGES. Returns the environment's python."""
    exe = env_python()
    if os.environ.get("IMU_POSE_PYTHON"):
        if not env_ready(exe):
            raise RuntimeError(f"IMU_POSE_PYTHON={exe} has no rtmlib / openvino / cv2")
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


class Poser:
    """One job per trial folder, in a background thread; state(folder) for the Review page."""

    def __init__(self, aligner, log=None):
        self.aligner = aligner
        self.log = log or (lambda level, text, src="video": None)
        self.jobs = {}
        self.lock = threading.Lock()
        self.proc = None
        self._stop = False
        self.worker = WORKER                   # tests put a stand-in here
        self.ready = env_ready

    def state(self, folder):
        with self.lock:
            j = dict(self.jobs.get(folder) or {})
        if j:
            return j
        p = os.path.join(folder, "video", SUBDIR, "pose.json")
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8") as f:
                    return dict(self.summary(json.load(f)), state="done", pct=100, error="")
            except (OSError, ValueError, KeyError):
                pass
        return {"state": "none", "pct": 0, "error": ""}

    @staticmethod
    def summary(pj):
        return {"cams": {c: {k: v.get(k) for k in ("frames", "frames_with_person", "frames_trunk_ok", "trunk_ok_pct",
                                                    "device", "frames_per_s", "seconds", "width", "height")}
                         for c, v in pj["cams"].items()},
                "t0_imu_s": pj["aligned"]["t0_imu_s"], "fps": pj["aligned"]["fps"], "created": pj.get("created"),
                "trunk_min_score": pj.get("trunk_min_score")}

    def start(self, folder, video):
        with self.lock:
            j = self.jobs.get(folder)
            if j and j["state"] in ("running", "installing"):
                return dict(j)
            if any(x["state"] in ("running", "installing") for x in self.jobs.values()):
                raise ValueError("another trial's video pose is running; wait for it to finish")
            self.jobs[folder] = {"state": "running", "pct": 0, "error": "", "step": "starting"}
        threading.Thread(target=self._run, args=(folder, video), name="video-pose", daemon=True).start()
        return self.state(folder)

    def shutdown(self):
        self._stop = True
        p = self.proc
        if p and p.poll() is None:
            p.kill()

    def _set(self, folder, **kv):
        with self.lock:
            self.jobs[folder].update(kv)

    def _run(self, folder, video):
        trial = os.path.basename(os.path.normpath(folder))
        try:
            pj = self.run(folder, video, lambda **kv: self._set(folder, **kv))
            with self.lock:
                self.jobs.pop(folder, None)              # state() reads pose.json from now on
            parts = [f"{c} {v['trunk_ok_pct']} %" for c, v in pj["cams"].items()]
            self.log("info", f"{trial}: video pose saved (video/{SUBDIR}/); shoulders + hips found in "
                             + ", ".join(parts), "video")
        except Exception as e:
            self._set(folder, state="error", error=str(e) or type(e).__name__)
            self.log("warn", f"{trial}: video pose not made: {e}", "video")

    def run(self, folder, video, set_state=lambda **kv: None):
        vdir = os.path.join(folder, "video")
        adir = os.path.join(vdir, video_aligned.SUBDIR)
        apath = os.path.join(adir, "aligned.json")
        if not os.path.isfile(apath):
            set_state(step="saving the aligned videos first", pct=0)
            self.aligner.run(folder, video["cams"], video.get("imu_end_s"),
                             lambda pct, step: set_state(step="aligned videos: " + step, pct=0))
        with open(apath, encoding="utf-8") as f:
            al = json.load(f)
        exe = env_python()
        if not self.ready(exe):
            set_state(state="installing", step="installing the pose model (once)")
            self.log("info", "installing the pose packages into .pose_env (once; rtmlib + OpenVINO)", "video")
            exe = make_env(lambda text: set_state(step=text))
            set_state(state="running")
        trial = os.path.basename(os.path.normpath(folder))
        odir = os.path.join(vdir, SUBDIR)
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
            set_state(step=f"{cam}: loading the model", pct=int(100 * k / len(cams)))
            err = open(dst + ".log", "w+", encoding="utf-8", errors="replace")   # a file: a full pipe would stall
            done = None
            try:
                self.proc = p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, stdin=subprocess.DEVNULL,
                                                 text=True, errors="replace", creationflags=_LOW, cwd=HERE)
                for line in p.stdout:
                    try:
                        m = json.loads(line)
                    except ValueError:
                        continue
                    if "progress" in m:
                        n = m.get("frames") or al["frames"]
                        set_state(step=f"{cam}: frame {m['progress']} of {n}",
                                  pct=int(100 * (k + m["progress"] / max(1, n)) / len(cams)))
                    elif "done" in m:
                        done = m["done"]
                p.wait()
                p.stdout.close()
                err.seek(0)
                tail = [x for x in err.read().strip().splitlines() if x.strip()][-1:]
            finally:
                self.proc = None
                err.close()
            if self._stop:
                raise RuntimeError("stopped")
            if p.returncode != 0 or not done:
                for x in (dst + ".part", dst + ".log"):
                    if os.path.exists(x):
                        os.remove(x)
                raise RuntimeError(f"{cam}: " + (tail[0][:300] if tail else f"pose worker exit {p.returncode}"))
            os.remove(dst + ".log")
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
        with open(os.path.join(odir, "pose.json"), "w", encoding="utf-8") as f:
            json.dump(pj, f, indent=2)
        return pj
