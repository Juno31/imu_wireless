"""Session sync: after the experiment, bring every file of one session (date + participant) onto the PC in one go.

Asked for 2026-12-11 ("add data syncing after experiment over: 1. fetch all sd card 2. fetch all video, align videos,
save aligned videos"). Three steps, one after the other, each reusing what the GUI already does for one recording:

  1. SD      the Teensy's SD copy of every board recording that has none in its folder yet (App.fetch_sd_all:
             fetch by number, check against the link frames, fill the gaps)
  2. video   every camera video that is not complete in its trial folder (GoProRig.fetch_trial, only the cameras
             that are missing), trials one after the other, the cameras of a trial at the same time
  3. align   the aligned copies (video_aligned.Aligner, as "Save aligned videos" in Review) of every trial whose
             videos are all in the folder and whose aligned copies are missing or older than a video / an offset

Safe to run again: what is already on the PC is skipped (a second run on a complete session downloads and encodes
nothing). A step that cannot run (no board, a camera not connected) is noted and the next step still runs; the
report says per trial what is complete and what is missing. The report is also saved next to the trials:
data/<date>/<subject>/sync_report.json.

Measured on the lab PC on 2026-12-11 (three HERO13 on the laptop's Windows mobile hotspot, COHN over HTTPS):
one camera alone 8.7 to 9.0 MB/s, three at once 6.5 to 7.6 MB/s each (15.5 MB/s together); one of seven large
downloads (293 MB) broke off at 153 MB, so a failed camera download, or a camera that was not reachable, is tried
once more (lab choice: one retry, as the SD fetch does). Nothing runs while recording, and no recording can start while a sync runs (a download or
an encoder would take WiFi and CPU from the recording).
"""
import os
import re
import threading
import time

import recorder
import review_data

DL_RETRY_WAIT_S = 3.0          # lab choice: pause before the one retry of a failed / unreachable camera download


class Cancelled(Exception):
    pass


class SessionSync:
    def __init__(self, app):
        self.app = app
        self.job = None
        self.lock = threading.Lock()

    @property
    def running(self):
        return bool(self.job and self.job["running"])

    # ---------------- what the session holds ----------------
    def _base(self, date, subject):
        date, subject = str(date or ""), str(subject or "")
        if not re.fullmatch(r"[\w.-]+", date) or not re.fullmatch(r"[\w .-]+", subject) or ".." in subject:
            raise FileNotFoundError(f"no session {date} / {subject}")
        base = os.path.join(self.app.data_dir, date, subject)
        if not os.path.isdir(base):
            raise FileNotFoundError(f"no session {date} / {subject}")
        return base

    def trials(self, date, subject):
        """Every recording folder of the session, oldest first: {rel, name, sd_file, sd, video, aligned}."""
        base = self._base(date, subject)
        out = []
        for d in sorted(os.listdir(base)):
            full = os.path.join(base, d)
            sj = os.path.join(full, "summary.json")
            if not os.path.isdir(full) or not (os.path.isfile(sj) or os.path.isfile(os.path.join(full, "video", "video.json"))):
                continue
            summ = recorder.read_json(sj) or {}
            name = summ.get("sd_file")
            sd = "none"
            if name:
                sd = ("have" if summ.get("filled") else "fill") if os.path.isfile(os.path.join(full, f"sd_{name}")) else "todo"
            vs = review_data.video_status(full)
            t = os.path.getmtime(os.path.join(full, "session.json")) if os.path.isfile(os.path.join(full, "session.json")) \
                else os.path.getmtime(sj) if os.path.isfile(sj) else os.path.getmtime(full)
            out.append({"rel": os.path.relpath(full, self.app.data_dir).replace(os.sep, "/"), "name": d, "t": t,
                        "sd_file": name, "sd": sd, "sd_error": None,
                        "cams": vs["cams"] if vs else [], "missing": vs["missing"] if vs else [],
                        "video": {}, "aligned": vs["aligned"] if vs and vs["cams"] else "none_video", "align_error": None})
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
        if a.linktest.running:
            return "a link test is running"
        if getattr(a, "pose_batch", None) and a.pose_batch.running:
            return "Pose all is running: wait for it to finish"
        return None

    def start(self, date, subject):
        why = self._busy_reason()
        if why:
            raise RuntimeError(why)
        trials = self.trials(date, subject)
        with self.lock:
            if self.running:
                raise RuntimeError("a session sync is already running")
            if self.app.sd_batch and self.app.sd_batch["running"]:
                raise RuntimeError("an SD fetch of a whole session is running: wait for it or cancel it")
            self.job = {"running": True, "cancel": False, "date": str(date), "subject": str(subject), "step": None,
                        "current": None, "detail": "", "t0": time.time(), "seconds": None, "stopped": None,
                        "notes": {}, "trials": trials, "speed": None}
            j = self.job
        self.app.log("info", f"session sync {date} / {subject}: {len(trials)} recordings")
        threading.Thread(target=self._run, args=(j,), daemon=True, name="session-sync").start()
        return {"ok": True, "trials": len(trials)}

    def cancel(self):
        j = self.job
        if not j or not j["running"]:
            return {"ok": True}
        j["cancel"] = True
        if j["step"] == "sd":
            self.app.fetch_sd_all_cancel()
        elif j["step"] == "video" and j["current"]:
            self.app.gopro.cancel_downloads(os.path.join(self.app.data_dir, j["current"]))
        elif j["step"] == "align" and j["current"]:
            self.app.aligner.cancel(self.app._folder(j["current"]))
        return {"ok": True}

    def snapshot(self):
        j = self.job
        if not j:
            return None
        out = {k: v for k, v in j.items() if k != "trials"}
        out["trials"] = [dict(t, video=dict(t["video"])) for t in j["trials"]]
        out["detail"] = self._detail(j) if j["running"] else ""
        out["item_pct"], out["index"] = self._progress(j) if j["running"] else (None, None)
        return out

    def _progress(self, j):
        """For the page's progress bar (user, 2026-12-12: "show progress status (bar percentage)"): percentage of the
        file being copied / encoded now (None when not known yet) and the position of its recording in the session
        (1-based). Steps take very different times, so no percentage over the whole sync is given."""
        a, cur, pct = self.app, j["current"], None
        if j["step"] == "sd":
            b, d = a.sd_batch, a.dump
            cur = b.get("current") if b else None
            if cur and d and d.get("rel") == cur and d.get("size"):
                pct = round(100 * (d.get("got") or 0) / d["size"])
        elif j["step"] == "video" and cur:
            folder = os.path.join(a.data_dir, cur)
            dls = [x for x in list(a.gopro.downloads.values()) if x.get("dir") == folder and x.get("state") in ("waiting", "downloading")]
            done, tot = sum(x.get("done") or 0 for x in dls), sum(x.get("total") or 0 for x in dls)
            pct = round(100 * done / tot) if tot else None
        elif j["step"] == "align" and cur:
            pct = a.aligner.state(a._folder(cur)).get("pct", 0)
        rels = [t.get("rel") for t in j["trials"]]
        return pct, (rels.index(cur) + 1 if cur in rels else None)

    def _detail(self, j):
        """One line of progress for the page."""
        a, cur = self.app, j["current"]
        if j["step"] == "sd":
            b, d = a.sd_batch, a.dump
            if b and b.get("current"):
                it = next((i for i in b["items"] if i["rel"] == b["current"]), None)
                pct = f" {round(100 * (d.get('got') or 0) / d['size'])} %" if d and d.get("rel") == b["current"] and d.get("size") else ""
                return f"SD copy {it['sd_file']}{pct} · {it['name']}" if it else "SD copies"
            return "SD copies"
        if j["step"] == "video" and cur:
            folder = os.path.join(a.data_dir, cur)
            dls = [x for x in list(a.gopro.downloads.values()) if x.get("dir") == folder and x.get("state") in ("waiting", "downloading")]
            done, tot = sum(x.get("done") or 0 for x in dls), sum(x.get("total") or 0 for x in dls)
            pct = f" {round(100 * done / tot)} %" if tot else ""
            return f"Video{pct} · {os.path.basename(cur)}"
        if j["step"] == "align" and cur:
            s = a.aligner.state(a._folder(cur))
            return f"Aligning {s.get('pct', 0)} % · {os.path.basename(cur)}"
        return ""

    # ---------------- the run ----------------
    def _check(self, j):
        if j["cancel"]:
            raise Cancelled()
        why = self._busy_reason()
        if why:
            j["stopped"] = why
            raise Cancelled()

    def _run(self, j):
        try:
            for step, fn in (("sd", self._sd), ("video", self._video), ("align", self._align)):
                self._check(j)
                j["step"], j["current"] = step, None
                try:
                    fn(j)
                except Cancelled:
                    raise
                except Exception as e:  # noqa: BLE001 - a step that cannot run does not stop the next one
                    j["notes"][step] = str(e) or type(e).__name__
                    self.app.log("warn", f"session sync, {step}: {j['notes'][step]}")
        except Cancelled:
            pass
        finally:
            j["step"], j["current"] = None, None
            j["seconds"] = round(time.time() - j["t0"], 1)
            for t in j["trials"]:
                t["complete"] = self._complete(t)
            n_ok = sum(1 for t in j["trials"] if t["complete"])
            part = " (cancelled)" if j["cancel"] else f" (stopped: {j['stopped']})" if j["stopped"] else ""
            self.app.log("ok" if n_ok == len(j["trials"]) and not part else "warn",
                         f"session sync {j['date']} / {j['subject']}{part}: {n_ok} of {len(j['trials'])} recordings "
                         f"complete in {j['seconds']:.0f} s")
            try:
                recorder.write_json(os.path.join(self.app.data_dir, j["date"], j["subject"], "sync_report.json"),
                                    {"when": time.strftime("%Y-%m-%d %H:%M:%S"), "cancelled": j["cancel"],
                                     "stopped": j["stopped"], "seconds": j["seconds"], "notes": j["notes"],
                                     "speed": j["speed"], "trials": j["trials"],
                                     "note": "written by the session sync (session_sync.py); complete = SD copy on the "
                                             "PC (or none on the board), every camera video in the folder, aligned "
                                             "copies up to date (or no video)"})
            except OSError as e:
                self.app.log("warn", f"sync_report.json not written: {e}")
            j["running"] = False                       # last: the report is on disk when the page sees the end

    @staticmethod
    def _complete(t):
        return (t["sd"] in ("none", "have", "fetched", "filled") and not t["missing"]
                and t["aligned"] in ("none_video", "done"))

    # 1 ---------------- the Teensy's SD copies ----------------
    def _sd(self, j):
        a = j["trials"]
        if not any(t["sd"] in ("todo", "fill") for t in a):
            return
        app = self.app
        app.fetch_sd_all(j["date"], j["subject"])     # raises when it cannot start (no board): noted, next step runs
        b = app.sd_batch
        b["sync"] = True                               # Review shows the sync's summary, not the batch's own
        while b["running"]:
            if j["cancel"] and not b["cancel"]:
                app.fetch_sd_all_cancel()
            time.sleep(0.2)
        by = {i["rel"]: i for i in b["items"]}
        for t in a:
            i = by.get(t["rel"])
            if i is None:
                continue
            t["sd"] = {"have": "have", "fetched": "fetched", "filled": "filled"}.get(i["state"], i["state"])
            if i.get("error"):
                t["sd_error"] = i["error"]
            if i.get("still_missing"):
                t["sd_still_missing"] = i["still_missing"]
        if b.get("stopped"):
            j["notes"]["sd"] = b["stopped"]
        self._check(j)

    # 2 ---------------- the camera videos ----------------
    def _video(self, j):
        app, rig = self.app, self.app.gopro
        todo = [t for t in j["trials"] if t["missing"]]
        for t in j["trials"]:
            for c in t["cams"]:
                t["video"][c] = "missing" if c in t["missing"] else "have"
        if not todo:
            return
        folders = {os.path.join(app.data_dir, t["rel"]) for t in j["trials"]}
        while any(x.get("dir") in folders and x.get("state") in ("waiting", "downloading")
                  for x in list(rig.downloads.values())):     # downloads after Stop that still run: let them end
            self._check(j)
            j["detail"] = "waiting for the downloads after the last Stop"
            time.sleep(0.3)
        tot_b, tot_s = 0, 0.0
        for t in todo:
            self._check(j)
            folder = os.path.join(app.data_dir, t["rel"])
            vs = review_data.video_status(folder) or {"missing": []}
            want = [c for c in t["cams"] if c in vs["missing"]]      # one finished meanwhile (after Stop): skip it
            for c in t["cams"]:
                if c not in want:
                    t["video"][c] = "have"
            j["current"] = t["rel"]
            for attempt in (1, 2):
                if not want:
                    break
                before = {c: rig.downloads.get(c) for c in want}
                retry = []
                try:
                    queued = rig.fetch_trial(folder, only=want)
                except RuntimeError as e:                 # no camera of this trial is connected
                    queued = []
                    for c in want:
                        t["video"][c] = f"error: {e}"
                for c in want:
                    if c not in queued:                   # a camera that dropped off the WiFi for a moment: once more
                        t["video"][c] = t["video"].get(c) if str(t["video"].get(c)).startswith("error") else \
                            "error: camera not connected"
                        retry.append(c)
                t0 = time.time()
                while (any(rig.downloads.get(c) is before.get(c) for c in queued)     # its job has not begun yet
                       and time.time() - t0 < 30):
                    time.sleep(0.05)
                while any((rig.downloads.get(c) or {}).get("dir") == folder and
                          (rig.downloads.get(c) or {}).get("state") in ("waiting", "downloading") for c in queued):
                    if j["cancel"]:
                        rig.cancel_downloads(folder)
                    time.sleep(0.2)
                for c in queued:
                    dl = rig.downloads.get(c) or {}
                    if dl.get("state") == "done":
                        t["video"][c] = "fetched"
                        tot_b += dl.get("bytes") or 0
                        tot_s += dl.get("seconds") or (time.time() - t0)
                    else:
                        err = dl.get("error") or dl.get("state") or "failed"
                        t["video"][c] = f"error: {err}"
                        if not j["cancel"] and "not on the camera" not in err:
                            retry.append(c)
                want = retry
                if want and attempt == 1:
                    end = time.time() + DL_RETRY_WAIT_S
                    while time.time() < end:
                        self._check(j)
                        time.sleep(0.2)
            vs = review_data.video_status(folder) or {"missing": t["missing"]}
            t["missing"] = vs["missing"]
            self._check(j)
        if tot_s > 0:
            j["speed"] = {"mb": round(tot_b / 1e6, 1), "camera_seconds": round(tot_s, 1),
                          "mb_per_s_per_camera": round(tot_b / 1e6 / tot_s, 2)}
        n = sum(1 for t in todo if t["missing"])
        if n:
            j["notes"]["video"] = f"{n} recording{'s' if n > 1 else ''} still without every camera video"

    # 3 ---------------- the aligned copies ----------------
    def _align(self, j):
        app = self.app
        for t in j["trials"]:
            self._check(j)
            if not t["cams"]:
                continue
            folder = app._folder(t["rel"])
            vs = review_data.video_status(folder)
            t["missing"], t["aligned"] = vs["missing"], vs["aligned"]
            if t["aligned"] == "done":
                continue
            if vs["missing"]:
                t["align_error"] = "waiting for the video of " + ", ".join(vs["missing"])
                continue
            j["current"] = t["rel"]
            try:
                d = review_data.load(folder, app.data_dir)
                if not d.get("video") or not d["video"].get("cams"):
                    raise RuntimeError("no camera video in this recording")
                tt = (d.get("imu") or {}).get("t") or []
                app.aligner.start(folder, {"cams": d["video"]["cams"], "imu_end_s": tt[-1] if len(tt) else None})
                while app.aligner.state(folder).get("state") == "running":
                    if j["cancel"]:
                        app.aligner.cancel(folder)
                    time.sleep(0.2)
                s = app.aligner.state(folder)
                if s.get("state") != "done":
                    raise RuntimeError(s.get("error") or "failed")
                t["aligned"], t["align_error"] = "done", None
            except Exception as e:  # noqa: BLE001
                t["aligned"], t["align_error"] = "error", str(e) or type(e).__name__
                if j["cancel"]:
                    raise Cancelled() from None
