"""Aligned copies of a trial's GoPro videos: every camera cut to the same span of the IMU recording.

Asked for 2026-12-11 ("can you only save the aligned frames?"): the cameras start and stop at different moments
(0.3 to 0.5 s apart over WiFi), so their files have different lengths and frame N is a different moment in each.
This writes, per camera,

    <trial>/video/aligned/<trial>_<cam>_aligned.mp4     frame k = IMU time t0_imu_s + k / fps, in every file
    <trial>/video/aligned/aligned.json                  t0_imu_s, fps, frames, and per camera the first frame taken
                                                        from its file, the offset used and its source

The span is the part covered by the IMU recording and by every camera. Each camera's first frame is the one nearest
to t0_imu_s, so its frames lie within half a frame (4.2 ms at 119.88 fps) of the common grid, plus the uncertainty
of the offset itself (the source is written next to it: hand-set, sync tap, timecode + camera clock, or timestamps).
The camera's own files are not changed (README rule 4). Re-encoded with libx264 at CRF 18 (visually lossless for
review; for analysis that needs the camera's exact pixels use the original file and `first_frame`), audio kept (AAC).
"""
import json
import math
import os
import re
import subprocess
import threading
import time

import video_h264

SUBDIR = "aligned"
CRF = 18                  # lab choice: high quality; libx264 documents 0-51, lower = better


# Windows refuses to replace a file that another program has open ([WinError 5] Access denied). Seen on the lab PC on
# 2026-12-12 01:23 KST: "Save aligned videos" ran again while Video pose was reading the cam3 aligned file, and the
# new copy could not take its place. The reader lets go when it is done, so wait for it (lab choice: up to 30 s,
# about the time Video pose spends on one camera of a 15 s trial); then say which file is held, keep the old file
# and leave no half file.
REPLACE_WAIT_S = 30.0


def _replace(src, dst, wait_s=None):
    end = time.time() + (REPLACE_WAIT_S if wait_s is None else wait_s)
    while True:
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if time.time() < end:
                time.sleep(0.5)
                continue
            try:
                os.remove(src)
            except OSError:
                pass
            raise RuntimeError(f"{os.path.basename(dst)} is open in another program or job (a video player, Video "
                               "pose): close it and save the aligned videos again") from None


def _fps(banner):
    m = re.search(r"Video:.*?(\d+(?:\.\d+)?) fps", banner or "")
    if not m:
        return None
    f = float(m.group(1))
    n = round(f)
    return n * 1000.0 / 1001.0 if abs(f - n * 1000.0 / 1001.0) < 0.005 else f


def _banner(exe, path):
    r = subprocess.run([exe, "-hide_banner", "-i", path], capture_output=True, text=True, errors="replace",
                       timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return r.stderr or ""


def plan(cams, imu_end_s, info):
    """cams = [{"name", "offset_s", "offset_src", "files"}]; info[name] = (fps, duration_s). Returns the plan:
    {t0_imu_s, t1_imu_s, fps, frames, cams: {name: {first_frame, offset_s, offset_src, residual_ms}}}; raises
    ValueError when there is nothing common."""
    if not cams:
        raise ValueError("no camera video in this trial")
    fpss = {round(info[c["name"]][0], 3) for c in cams}
    if len(fpss) != 1 or None in fpss:
        raise ValueError(f"the cameras recorded at different frame rates ({', '.join(map(str, sorted(fpss)))} fps)")
    fps = info[cams[0]["name"]][0]
    t0 = max([0.0] + [c["offset_s"] for c in cams])
    ends = [c["offset_s"] + info[c["name"]][1] - 1.0 / fps for c in cams]      # last whole frame of each file
    t1 = min(ends + ([imu_end_s] if imu_end_s is not None else []))
    if t1 <= t0:
        raise ValueError("the cameras and the IMU recording do not overlap")
    n = int(math.floor((t1 - t0) * fps)) + 1
    out = {}
    for c in cams:
        i0 = max(0, int(round((t0 - c["offset_s"]) * fps)))
        out[c["name"]] = {"first_frame": i0, "offset_s": round(c["offset_s"], 4), "offset_src": c.get("offset_src"),
                          "residual_ms": round(1e3 * (c["offset_s"] + i0 / fps - t0), 2)}
    return {"t0_imu_s": round(t0, 4), "t1_imu_s": round(t0 + (n - 1) / fps, 4), "fps": round(fps, 5), "frames": n,
            "cams": out}


def command(exe, inputs, i0, n, fps, dst, audio=True):
    """ffmpeg arguments: decoded frames i0 .. i0+n-1 of the (concatenated) inputs, frame exact, audio cut to match."""
    if len(inputs) == 1:
        src = ["-i", inputs[0]]
    else:                                         # chapters of one video: one continuous stream
        src = ["-f", "concat", "-safe", "0", "-i", inputs]        # replaced by the list file in run()
    flt = f"[0:v:0]trim=start_frame={i0}:end_frame={i0 + n},setpts=PTS-STARTPTS[v]"
    maps = ["-map", "[v]"]
    if audio:
        flt += f";[0:a:0]atrim=start={i0 / fps:.6f}:duration={n / fps:.6f},asetpts=PTS-STARTPTS[a]"
        maps += ["-map", "[a]", "-c:a", "aac", "-b:a", "160k"]
    return [exe, "-hide_banner", "-nostdin", "-v", "error", "-y", *src, "-filter_complex", flt, *maps,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", str(CRF), "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", "-progress", "pipe:1", "-nostats", dst]


class Aligner:
    """One job per trial folder, in a background thread; state(folder) for the Review page."""

    def __init__(self, log=None):
        self.log = log or (lambda level, text, src="video": None)
        self.jobs = {}
        self.procs = {}                           # folder -> the running ffmpeg (cancel)
        self.lock = threading.Lock()

    def cancel(self, folder):
        """Stop a running job (session sync: Cancel): ffmpeg is killed, its .part file removed, state "error"."""
        with self.lock:
            j = self.jobs.get(folder)
            if not j or j["state"] != "running":
                return
            j["cancel"] = True
            proc = self.procs.get(folder)
        if proc is not None:
            try:
                proc.kill()
            except OSError:
                pass

    def state(self, folder):
        with self.lock:
            j = dict(self.jobs.get(folder) or {})
        if j:
            return j
        p = os.path.join(folder, "video", SUBDIR, "aligned.json")
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8") as f:
                    a = json.load(f)
                return {"state": "done", "pct": 100, "error": "", "frames": a.get("frames"),
                        "t0_imu_s": a.get("t0_imu_s"), "files": [c["file"] for c in a["cams"].values()]}
            except (OSError, ValueError, KeyError):
                pass
        return {"state": "none", "pct": 0, "error": ""}

    def start(self, folder, video):
        """video = review_data's "video" entry of the trial (cams with offsets and files); imu_end from the page."""
        with self.lock:
            j = self.jobs.get(folder)
            if j and j["state"] == "running":
                return dict(j)
            self.jobs[folder] = {"state": "running", "pct": 0, "error": "", "step": "reading the videos"}
        threading.Thread(target=self._run, args=(folder, video), name="video-aligned", daemon=True).start()
        return self.state(folder)

    def _set(self, folder, **kv):
        with self.lock:
            self.jobs[folder].update(kv)

    def _run(self, folder, video):
        try:
            res = self.run(folder, video["cams"], video.get("imu_end_s"),
                           lambda pct, step: self._set(folder, pct=pct, step=step))
            self._set(folder, state="done", pct=100, step="", frames=res["frames"], t0_imu_s=res["t0_imu_s"],
                      files=[c["file"] for c in res["cams"].values()])
            self.log("info", f"{os.path.basename(folder)}: aligned videos saved ({len(res['cams'])} cameras, "
                             f"{res['frames']} frames from IMU {res['t0_imu_s']:.3f} s; video/{SUBDIR}/)", "video")
        except Exception as e:
            self._set(folder, state="error", error=str(e) or type(e).__name__)
            self.log("warn", f"{os.path.basename(folder)}: aligned videos not saved: {e}", "video")

    def run(self, folder, cams, imu_end_s, progress=lambda pct, step: None):
        exe = video_h264.find_ffmpeg()
        if not exe:
            raise RuntimeError("ffmpeg not found (imageio-ffmpeg)")
        vdir = os.path.join(folder, "video")
        cams = [c for c in cams if c.get("files")]
        info, banners = {}, {}
        for c in cams:
            paths = [os.path.join(vdir, f["file"]) for f in c["files"]]
            bs = [_banner(exe, p) for p in paths]
            fps = _fps(bs[0])
            durs = [video_h264._duration(p, exe) for p in paths]
            if fps is None or None in durs:
                raise RuntimeError(f"{c['name']}: could not read the frame rate / length of the video")
            info[c["name"]] = (fps, sum(durs))
            banners[c["name"]] = bs[0]
        p = plan(cams, imu_end_s, info)
        adir = os.path.join(vdir, SUBDIR)
        os.makedirs(adir, exist_ok=True)
        trial = os.path.basename(os.path.normpath(folder))
        for k, c in enumerate(cams):
            name = c["name"]
            fname = f"{trial}_{name}_aligned.mp4"
            dst = os.path.join(adir, fname)
            inputs = [os.path.join(vdir, f["file"]) for f in c["files"]]
            lst = None
            if len(inputs) > 1:
                lst = os.path.join(adir, f".{name}_concat.txt")
                with open(lst, "w", encoding="utf-8") as f:
                    for x in inputs:
                        f.write("file '" + x.replace("\\", "/").replace("'", "'\\''") + "'\n")
            pl = p["cams"][name]
            cmd = command(exe, inputs, pl["first_frame"], p["frames"], p["fps"], dst + ".part.mp4",
                          audio="Audio:" in banners[name])
            if lst:
                i = cmd.index("-i")
                cmd[i + 1] = lst
            errf = open(dst + ".log", "w+", encoding="utf-8", errors="replace")   # a file, not a pipe: a full
            with self.lock:
                if (self.jobs.get(folder) or {}).get("cancel"):
                    errf.close()
                    os.remove(dst + ".log")
                    if lst:
                        os.remove(lst)
                    raise RuntimeError("cancelled")
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errf, text=True, errors="replace",  # stderr
                                        creationflags=getattr(video_h264, "_LOW", 0))   # pipe would stall ffmpeg
                self.procs[folder] = proc
            written = 0
            for line in proc.stdout:
                if line.startswith("frame="):
                    try:
                        written = int(line.split("=", 1)[1])
                    except ValueError:
                        continue
                    progress(int(100 * (k + written / p["frames"]) / len(cams)), f"{name}: frame {written} of {p['frames']}")
            proc.wait()
            with self.lock:
                self.procs.pop(folder, None)
                cancelled = bool((self.jobs.get(folder) or {}).get("cancel"))
            errf.seek(0)
            err = errf.read()
            errf.close()
            os.remove(dst + ".log")
            if lst:
                os.remove(lst)
            if proc.returncode != 0 or cancelled:
                try:
                    os.remove(dst + ".part.mp4")
                except OSError:
                    pass
                if cancelled:
                    raise RuntimeError("cancelled")
                raise RuntimeError(f"{name}: ffmpeg failed: {err.strip().splitlines()[-1] if err.strip() else proc.returncode}")
            _replace(dst + ".part.mp4", dst)
            pl.update(file=fname, source_files=[f["file"] for f in c["files"]], frames_written=written)
            if written != p["frames"]:
                pl["warning"] = f"{written} frames written, {p['frames']} planned (the file ended early)"
        p["note"] = ("frame k of every file is at IMU time t0_imu_s + k / fps (Review's time axis: 0 = first row of "
                     "imu_filled.csv / imu.csv); first_frame = index of that frame in the camera's own file; "
                     "residual_ms = how far that frame lies from the common grid; the offset's own uncertainty is "
                     "given by offset_src")
        with open(os.path.join(adir, "aligned.json"), "w", encoding="utf-8") as f:
            json.dump(p, f, indent=2)
        return p
