"""2D body keypoints of one video, for video_pose.py. Runs in the pose environment (.pose_env), not in the GUI's Python.

    python pose_worker.py --video <aligned.mp4> --out <keypoints.csv> --t0 <IMU s of frame 0> --fps <fps>
                          [--mode balanced] [--device auto|gpu|cpu] [--det-every 10]

Model: RTMPose-m with the YOLOX-m person detector, Halpe26 keypoints (rtmlib 0.0.16 "BodyWithFeet", mode "balanced";
rtmlib is Apache-2.0, the ONNX weights are downloaded from download.openmmlab.com on first use into ~/.cache/rtmlib).
Backend OpenVINO: on juno's Intel Arc GPU 29.8 frames/s in float32 against 5.7 frames/s with ONNX Runtime on the CPU
(300 frames of S999_frt_trial08 cam2, measured 2026-12-11). The GPU runs in float32 (INFERENCE_PRECISION_HINT): its
default float16 moved keypoints by tens of pixels in that test, float32 gave the CPU's coordinates to 0.1 px.

Output: one CSV row per frame of the video, frame k at IMU time t0 + k / fps (the aligned videos' time base):
    frame, t_imu_s, persons, <kp>_x, <kp>_y, <kp>_s for the 26 Halpe26 keypoints (pixels of the video, origin top
    left, x right, y down; s = the model's confidence 0..1). Cells empty when nobody was detected.
When several people are detected the one with the highest mean confidence is written (one participant per trial).
stdout: JSON lines {"progress": frame, "frames": n} and a last line {"done": {...}}.
"""
import argparse
import csv
import json
import sys
import time

# Halpe26 order as in rtmlib/visualization/skeleton/halpe26.py (read on juno 2026-12-11)
KEYPOINTS = ["nose", "left_eye", "right_eye", "left_ear", "right_ear", "left_shoulder", "right_shoulder",
             "left_elbow", "right_elbow", "left_wrist", "right_wrist", "left_hip", "right_hip", "left_knee",
             "right_knee", "left_ankle", "right_ankle", "head", "neck", "hip", "left_big_toe", "right_big_toe",
             "left_small_toe", "right_small_toe", "left_heel", "right_heel"]
TRUNK = [5, 6, 11, 12]                 # shoulders and hips: what the trunk angles of phase 2 are built from
TRUNK_MIN_SCORE = 0.5                  # lab threshold (validation V3), not from a source


def header():
    return ["frame", "t_imu_s", "persons"] + [f"{k}_{c}" for k in KEYPOINTS for c in ("x", "y", "s")]


def pick(keypoints, scores):
    """Index of the person to keep: highest mean confidence. None when nobody."""
    if keypoints is None or len(keypoints) == 0:
        return None
    best, bi = -1.0, None
    for i, s in enumerate(scores):
        m = float(sum(float(v) for v in s)) / max(1, len(s))
        if m > best:
            best, bi = m, i
    return bi


def row(k, t0, fps, keypoints, scores):
    """One CSV row for frame k."""
    out = [k, f"{t0 + k / fps:.6f}", 0 if keypoints is None else len(keypoints)]
    i = pick(keypoints, scores)
    if i is None:
        return out + [""] * (3 * len(KEYPOINTS)), False
    kp, sc = keypoints[i], scores[i]
    for j in range(len(KEYPOINTS)):
        out += [f"{float(kp[j][0]):.2f}", f"{float(kp[j][1]):.2f}", f"{float(sc[j]):.3f}"]
    return out, all(float(sc[j]) >= TRUNK_MIN_SCORE for j in TRUNK)


def process(frames, estimate, out_path, t0, fps, n_total=0, report=None):
    """frames: iterable of images; estimate(img) -> (keypoints, scores). Writes the CSV, returns counts."""
    n = persons = trunk = 0
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header())
        for img in frames:
            kp, sc = estimate(img)
            r, ok = row(n, t0, fps, kp, sc)
            w.writerow(r)
            persons += r[2] > 0
            trunk += ok
            n += 1
            if report and n % 30 == 0:
                report(n, n_total)
    return {"frames": n, "frames_with_person": persons, "frames_trunk_ok": trunk}


def _f32_on_gpu():
    """OpenVINO compiles for the GPU in float16 unless told otherwise; rtmlib passes no precision, so add it."""
    import openvino as ov
    orig = ov.Core.compile_model

    def compile_model(self, model, device_name=None, config=None, *a, **k):
        config = dict(config or {})
        if str(device_name or "").upper().startswith("GPU"):
            config.setdefault("INFERENCE_PRECISION_HINT", "f32")
        return orig(self, model, device_name, config, *a, **k)
    ov.Core.compile_model = compile_model


def make_model(mode, device, det_every):
    from rtmlib import BodyWithFeet, PoseTracker
    _f32_on_gpu()
    tried = ["GPU", "CPU"] if device == "auto" else [device.upper()]
    err = None
    for dev in tried:
        try:
            m = PoseTracker(BodyWithFeet, mode=mode, det_frequency=det_every, tracking=False,
                            backend="openvino", device=dev)
            return m, dev
        except Exception as e:          # no usable GPU driver: fall back to the CPU
            err = e
    raise RuntimeError(f"pose model could not be loaded: {err}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--t0", type=float, required=True)
    ap.add_argument("--fps", type=float, required=True)
    ap.add_argument("--mode", default="balanced")
    ap.add_argument("--device", default="auto")
    ap.add_argument("--det-every", type=int, default=10)    # detector every 10th frame: rtmlib's example value
    a = ap.parse_args(argv)
    import cv2
    import rtmlib
    model, dev = make_model(a.mode, a.device, a.det_every)
    cap = cv2.VideoCapture(a.video)
    if not cap.isOpened():
        raise SystemExit(f"cannot open {a.video}")
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    def frames():
        while True:
            ok, img = cap.read()
            if not ok:
                return
            yield img

    def report(i, n):
        print(json.dumps({"progress": i, "frames": n}), flush=True)

    t = time.time()
    res = process(frames(), model, a.out, a.t0, a.fps, total, report)
    cap.release()
    el = time.time() - t
    res.update(device=dev, backend="openvino", model="rtmlib BodyWithFeet (RTMPose-m Halpe26 + YOLOX-m)",
               mode=a.mode, det_every=a.det_every, rtmlib=getattr(rtmlib, "__version__", ""), width=w, height=h,
               seconds=round(el, 1), frames_per_s=round(res["frames"] / el, 1) if el > 0 else None)
    print(json.dumps({"done": res}), flush=True)


if __name__ == "__main__":
    sys.exit(main())
