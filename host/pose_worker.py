"""2D body keypoints of one video, for video_pose.py. Runs in the pose environment (.pose_env), not in the GUI's Python.

    python pose_worker.py --video <aligned.mp4> --out <keypoints.csv> --t0 <IMU s of frame 0> --fps <fps>
                          [--mode balanced] [--device auto|gpu|cpu] [--det-every 10] [--overlay <pose.mp4> --ffmpeg <exe>]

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


def process(frames, estimate, out_path, t0, fps, n_total=0, report=None, on_frame=None):
    """frames: iterable of images; estimate(img) -> (keypoints, scores). Writes the CSV, returns counts.
    on_frame(img, k, row) gets every frame with its CSV row (the overlay video)."""
    n = persons = trunk = 0
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header())
        for img in frames:
            kp, sc = estimate(img)
            r, ok = row(n, t0, fps, kp, sc)
            w.writerow(r)
            if on_frame:
                on_frame(img, n, r)
            persons += r[2] > 0
            trunk += ok
            n += 1
            if report and n % 30 == 0:
                report(n, n_total)
    return {"frames": n, "frames_with_person": persons, "frames_trunk_ok": trunk}


# Overlay video (user, 2026-12-12: "overlay the points into video and save separately within pose folder"): the same
# drawing as the Review page (review.js drawPose): trunk (shoulders, hips, neck-hip) in orange, the rest white,
# points below DRAW_MIN_S not drawn (display only, as in Review).
EDGES = [(5, 7), (7, 9), (6, 8), (8, 10), (11, 13), (13, 15), (12, 14), (14, 16), (17, 18),
         (15, 20), (15, 22), (15, 24), (16, 21), (16, 23), (16, 25)]
TRUNK_EDGES = [(5, 6), (11, 12), (5, 11), (6, 12), (18, 19)]
DRAW_MIN_S = 0.3
ORANGE, WHITE = (0, 102, 255), (240, 240, 240)          # BGR


def draw(cv2, img, k, r, t_imu):
    """Skeleton of CSV row r on img (in place), with the frame number and IMU time in the top left corner."""
    h = img.shape[0]
    th = max(2, round(h / 360))
    if r[3] != "":
        v = [float(x) for x in r[3:]]
        pts = [(v[3 * j], v[3 * j + 1], v[3 * j + 2]) for j in range(len(KEYPOINTS))]
        for edges, col, wid in ((EDGES, WHITE, th), (TRUNK_EDGES, ORANGE, th + 1)):
            for a, b in edges:
                if pts[a][2] >= DRAW_MIN_S and pts[b][2] >= DRAW_MIN_S:
                    cv2.line(img, (round(pts[a][0]), round(pts[a][1])), (round(pts[b][0]), round(pts[b][1])), col, wid,
                             cv2.LINE_AA)
        for j, (x, y, s) in enumerate(pts):
            if s >= DRAW_MIN_S:
                cv2.circle(img, (round(x), round(y)), th + 2, ORANGE if j in TRUNK else WHITE, -1, cv2.LINE_AA)
    txt = f"frame {k}  IMU {t_imu:.3f} s"
    sc = h / 1080
    cv2.putText(img, txt, (round(16 * sc), round(40 * sc)), cv2.FONT_HERSHEY_SIMPLEX, 0.9 * sc, (0, 0, 0), th + 3, cv2.LINE_AA)
    cv2.putText(img, txt, (round(16 * sc), round(40 * sc)), cv2.FONT_HERSHEY_SIMPLEX, 0.9 * sc, WHITE, th, cv2.LINE_AA)


def overlay_writer(ffmpeg, path, w, h, fps):
    """ffmpeg reading raw BGR frames on stdin -> H.264 MP4 (libx264 veryfast, CRF 23 as video_h264.py: plays in
    every browser). stderr is discarded: a full stderr pipe stalls the encoder (seen on Windows, video_aligned)."""
    import subprocess
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}",
           "-r", repr(fps), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", "-f", "mp4", path]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=flags)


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
    ap.add_argument("--overlay", default="", help="also write this MP4: the video with the skeleton drawn on it")
    ap.add_argument("--ffmpeg", default="ffmpeg")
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

    enc, on_frame = None, None
    if a.overlay:
        enc = overlay_writer(a.ffmpeg, a.overlay, w, h, a.fps)

        def on_frame(img, k, r):
            draw(cv2, img, k, r, a.t0 + k / a.fps)
            enc.stdin.write(img.tobytes())
    t = time.time()
    res = process(frames(), model, a.out, a.t0, a.fps, total, report, on_frame)
    cap.release()
    if enc:
        enc.stdin.close()
        if enc.wait() != 0:
            raise SystemExit("the overlay video could not be encoded (ffmpeg exit %d)" % enc.returncode)
    el = time.time() - t
    res.update(device=dev, backend="openvino", model="rtmlib BodyWithFeet (RTMPose-m Halpe26 + YOLOX-m)",
               mode=a.mode, det_every=a.det_every, rtmlib=getattr(rtmlib, "__version__", ""), width=w, height=h,
               overlay=bool(a.overlay), seconds=round(el, 1), frames_per_s=round(res["frames"] / el, 1) if el > 0 else None)
    print(json.dumps({"done": res}), flush=True)


if __name__ == "__main__":
    sys.exit(main())
