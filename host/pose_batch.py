"""Pose all: Video pose (2D keypoints, overlay videos, 3D when a camera calibration applies) for every trial of one
session (date + participant) in one go, after the experiment.

Asked for 2026-12-12 ("I might be processing many trials at once after experiment (batch)" -> "build it"). Each trial
runs exactly as Review's *Video pose* button (video_pose.Poser), one trial after the other: the pose model already
uses the whole GPU (measured on juno 2026-12-11: one trial of 3 x 1898 frames in 131 s), so trials in parallel would
not be faster, and one backend for every trial keeps the results comparable (NVIDIA thread, 2026-12-12).

What a trial needs (todo):
  pose     no video/pose/pose.json yet, or it is older than the aligned videos it was made from
           (video/aligned/aligned.json); the aligned videos are made first when there are none
  pose3d   2D keypoints are there and a camera calibration applies (the last passing one recorded before the trial),
           but the 3D step has not been run with that calibration (e.g. the calibration was recorded later)
  done     nothing to do
Not run, with the reason in the report: trials whose camera videos are not all in the folder (Sync session first),
whose aligned videos are out of date (an offset or a video changed after they were made: Sync session or Save
aligned videos first), camera calibration recordings (task camcal: they are calibrated, not posed).

Safe to press again: done trials are skipped. A trial that fails is noted and the next one runs. Cancel kills the
running worker; that trial is left as it was before. Nothing runs while recording, and no recording can start while
it runs (the model would take the CPU / GPU from the recording). Report: data/<date>/<subject>/pose_report.json.
"""
import os
import re
import threading
import time

import recorder
import review_data
import video_aligned
import video_pose

POLL_S = 0.5


class PoseBatch:
    def __init__(self, app):
        self.app = app
        self.job = None
        self.lock = threading.Lock()

    @property
    def running(self):
        return bool(self.job and self.job["running"])

    # ---------------- what the session needs ----------------
    def _base(self, date, subject):
        date, subject = str(date or ""), str(subject or "")
        if not re.fullmatch(r"[\w.-]+", date) or not re.fullmatch(r"[\w .-]+", subject) or ".." in subject:
            raise FileNotFoundError(f"no session {date} / {subject}")
        base = os.path.join(self.app.data_dir, date, subject)
        if not os.path.isdir(base):
            raise FileNotFoundError(f"no session {date} / {subject}")
        return base

    @staticmethod
    def todo(folder):
        """(what, reason): what = pose | pose3d | done | skip | none (no camera video)."""
        vs = review_data.video_status(folder)
        if not vs or not vs.get("cams"):
            return "none", ""
        if "_camcal_" in os.path.basename(os.path.normpath(folder)):
            return "skip", "camera calibration recording"
        if vs.get("missing"):
            return "skip", "videos not on the PC (" + ", ".join(vs["missing"]) + "): Sync session first"
        if vs.get("aligned") == "stale":
            return "skip", "aligned videos out of date: Sync session or Save aligned videos first"
        vd = os.path.join(folder, "video")
        pj_path = os.path.join(vd, video_pose.SUBDIR, "pose.json")
        al_path = os.path.join(vd, video_aligned.SUBDIR, "aligned.json")
        pj = recorder.read_json(pj_path) if os.path.isfile(pj_path) else None
        if not pj or not pj.get("cams") or (os.path.isfile(al_path) and os.path.getmtime(al_path) > os.path.getmtime(pj_path)):
            return "pose", ""
        c = video_pose.calibration_for(folder)
        if c:
            want = os.path.relpath(c[0], folder).replace("\\", "/")
            if ((pj.get("pose3d") or {}).get("calibration")) != want:
                return "pose3d", ""
        return "done", ""

    def trials(self, date, subject):
        """Every recording with camera video of the session, oldest first: {rel, name, todo, reason, result, error}."""
        base = self._base(date, subject)
        out = []
        for d in sorted(os.listdir(base)):
            full = os.path.join(base, d)
            if not os.path.isdir(os.path.join(full, "video")):
                continue
            what, why = self.todo(full)
            if what == "none":
                continue
            t = video_pose.recorded_at(full) or os.path.getmtime(full)
            out.append({"rel": os.path.relpath(full, self.app.data_dir).replace(os.sep, "/"), "name": d, "t": t,
                        "todo": what, "reason": why, "result": None, "error": None})
        out.sort(key=lambda r: (r["t"], r["name"]))
        for r in out:
            del r["t"]
        return out

    # ---------------- start / cancel / state ----------------
    def _busy_reason(self):
        a = self.app
        if a.state in ("recording", "starting", "stopping") or (a.rec is not None and not a.rec.closed):
            return "not while recording"
        if a.mvc.active:
            return "an MVC / RVC trial is running"
        if a.sync.running:
            return "the session sync is running: wait for it to finish"
        return None

    def start(self, date, subject):
        why = self._busy_reason()
        if why:
            raise RuntimeError(why)
        trials = self.trials(date, subject)
        with self.lock:
            if self.running:
                raise RuntimeError("Pose all is already running")
            busy = [f for f, j in list(self.app.poser.jobs.items()) if j.get("state") in ("running", "installing")]
            if busy:
                raise RuntimeError("a video pose or camera calibration is running: wait for it to finish")
            self.job = {"running": True, "cancel": False, "date": str(date), "subject": str(subject), "current": None,
                        "t0": time.time(), "seconds": None, "stopped": None, "trials": trials}
            j = self.job
        n = sum(1 for t in trials if t["todo"] in ("pose", "pose3d"))
        self.app.log("info", f"pose all {date} / {subject}: {n} of {len(trials)} recordings with video to process", "video")
        threading.Thread(target=self._run, args=(j,), daemon=True, name="pose-batch").start()
        return {"ok": True, "trials": len(trials), "todo": n}

    def cancel(self):
        j = self.job
        if not j or not j["running"]:
            return {"ok": True}
        j["cancel"] = True
        if j["current"]:
            self.app.poser.cancel(self.app._folder(j["current"]))
        return {"ok": True}

    def snapshot(self):
        j = self.job
        if not j:
            return None
        out = {k: v for k, v in j.items() if k != "trials"}
        out["trials"] = [dict(t) for t in j["trials"]]
        out["pct"] = out["step"] = out["index"] = None
        if j["running"] and j["current"]:
            st = self.app.poser.state(self.app._folder(j["current"]))
            out["pct"], out["step"] = st.get("pct"), st.get("step")
            rels = [t["rel"] for t in j["trials"]]
            out["index"] = rels.index(j["current"]) + 1 if j["current"] in rels else None
        out["n_todo"] = sum(1 for t in j["trials"] if t["todo"] in ("pose", "pose3d"))
        return out

    # ---------------- the run ----------------
    def _run(self, j):
        a = self.app
        try:
            for t in j["trials"]:
                if t["todo"] not in ("pose", "pose3d"):
                    continue
                if j["cancel"]:
                    break
                why = self._busy_reason()
                if why:
                    j["stopped"] = why
                    break
                folder = a._folder(t["rel"])
                j["current"] = t["rel"]
                try:
                    d = review_data.load(folder, a.data_dir)
                    imu_t = (d.get("imu") or {}).get("t") or []
                    a.poser.start(folder, {"cams": d["video"]["cams"],
                                           "imu_end_s": imu_t[-1] if len(imu_t) else None}, t["todo"])
                except Exception as e:  # noqa: BLE001 - one trial that cannot start does not stop the others
                    t["result"], t["error"] = "failed", str(e) or type(e).__name__
                    continue
                while True:
                    time.sleep(POLL_S)
                    st = a.poser.state(folder)
                    if st.get("state") not in ("running", "installing"):
                        break
                if j["cancel"]:
                    t["result"] = "cancelled"
                    break
                if st.get("state") == "done":
                    t["result"] = "done"
                    p3 = st.get("pose3d") or {}
                    t["pose3d"] = ("3D from " + ", ".join(p3["cams"])) if p3.get("cams") else \
                        ("no 3D: " + p3["skipped"]) if p3.get("skipped") else None
                else:
                    t["result"], t["error"] = "failed", st.get("error") or "not made"
        finally:
            j["current"] = None
            j["seconds"] = round(time.time() - j["t0"], 1)
            run = [t for t in j["trials"] if t["todo"] in ("pose", "pose3d")]
            ok = sum(1 for t in run if t["result"] == "done")
            part = " (cancelled)" if j["cancel"] else f" (stopped: {j['stopped']})" if j["stopped"] else ""
            a.log("ok" if ok == len(run) and not part else "warn",
                  f"pose all {j['date']} / {j['subject']}{part}: {ok} of {len(run)} recordings processed in "
                  f"{j['seconds']:.0f} s", "video")
            try:
                recorder.write_json(os.path.join(a.data_dir, j["date"], j["subject"], "pose_report.json"),
                                    {"when": time.strftime("%Y-%m-%d %H:%M:%S"), "cancelled": j["cancel"],
                                     "stopped": j["stopped"], "seconds": j["seconds"], "trials": j["trials"],
                                     "note": "written by Pose all (pose_batch.py); todo = what the recording needed "
                                             "when it was pressed (pose = 2D + 3D, pose3d = 3D only, done = nothing, "
                                             "skip = not possible, see reason); result = what happened"})
            except OSError as e:
                a.log("warn", f"pose_report.json not written: {e}", "video")
            j["running"] = False
