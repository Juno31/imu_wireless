"""Replay of the magnetometer heading bridge (host/magbridge.py) on recorded trials with IMU restarts inside them.

For each "imu_restart" row of a trial's events.csv that has mag.csv (magnetometer comparison on), the jump of the
restarted IMU's game heading is estimated from the magnetometer with the same function as the live server
(magbridge.estimate_jump), and compared with a proxy: the change of its sensor-x heading relative to the adjacent IMU
(which kept running) across the same gap. The proxy also holds the segments' real movement during the gap, so the
difference is an upper bound of the bridge's error, not the error itself.

    python tools/mag_bridge_report.py data/261210/S019 data/261207/S018     (trial folders or folders above them)

Needs numpy. Only reads the recordings.
"""
import csv
import glob
import math
import os
import re
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "host"))
import magbridge  # noqa: E402
import mag_compare  # noqa: E402

NB = {"T1": "T7", "T7": "T12", "T12": "L3", "L3": "L5", "L5": "S2", "S2": "L5"}


def x_heading(q):
    w, x, y, z = q
    return math.degrees(math.atan2(2 * (x * y + w * z), 1 - 2 * (y * y + z * z)))


def trial(folder):
    ev = os.path.join(folder, "events.csv")
    if not (os.path.isfile(ev) and os.path.isfile(os.path.join(folder, "mag.csv"))):
        return []
    R = [r for r in csv.DictReader(open(ev, newline="")) if r.get("kind") == "imu_restart"]
    if not R:
        return []
    I = list(csv.DictReader(open(os.path.join(folder, "imu.csv"), newline="")))
    M = list(csv.DictReader(open(os.path.join(folder, "mag.csv"), newline="")))
    names = [c[:-3] for c in I[0] if c.endswith("_ok")]
    by_frame = {r["frame"]: r for r in I}
    pc = [float(r["pc_time_s"]) for r in I]
    hist = {n: [] for n in names}               # the live server's history: new rotation vector samples, game q ok
    for m in M:
        r = by_frame.get(m["frame"])
        if r is None:
            continue
        for n in names:
            if m.get(f"{n}_rv_new") != "1" or r[f"{n}_ok"] != "1":
                continue
            qm = [float(m[f"{n}_m{c}"]) for c in "wxyz"]
            qg = [float(r[f"{n}_{c}"]) for c in "wxyz"]
            hist[n].append((float(m["pc_time_s"]), mag_compare.heading_diff(qm, qg)[0], float(m[f"{n}_mag_acc"]),
                            math.degrees(float(m[f"{n}_rv_err"]))))
    # restarts of one IMU close together (another loss before the window after the last one is complete) are one
    # burst: the heading before the first loss is bridged to the heading after the last return, as the server does
    bursts = []
    for r in sorted(R, key=lambda r: float(r["pc_time_s"])):
        n = r["text"].split()[0]
        m_ = re.search(r"(\d+) ms", r["text"])
        t_back = float(r["pc_time_s"])
        t_lost = t_back - (int(m_.group(1)) / 1000 if m_ else 0.0)
        last = next((b for b in reversed(bursts) if b["imu"] == n), None)
        if last and t_lost <= last["t_back"] + magbridge.SETTLE_S + magbridge.AFTER_S:
            last.update(t_back=t_back, n=last["n"] + 1)
        else:
            bursts.append({"imu": n, "t_lost": t_lost, "t_back": t_back, "n": 1})
    out = []
    for b in bursts:
        n, t_lost, t_back = b["imu"], b["t_lost"], b["t_back"]
        nb = NB.get(n)
        res = magbridge.estimate_jump(hist[n], t_lost, t_back)
        row = {"trial": os.path.basename(folder), "imu": n, "ref": nb, "gap_ms": round((t_back - t_lost) * 1000), "restarts": b["n"], "res": res}
        # proxy only when the neighbour did not restart in the windows (a dropout with the heading kept is fine)
        lo, hi = t_lost - magbridge.BEFORE_S, t_back + magbridge.SETTLE_S + magbridge.AFTER_S
        clean = nb in names and not any(lo <= float(e["pc_time_s"]) <= hi and e["text"].split()[0] == nb for e in R)
        if res["ok"] and clean:
            rel = [(p, x_heading([float(I[i][f"{n}_{c}"]) for c in "wxyz"]) - x_heading([float(I[i][f"{nb}_{c}"]) for c in "wxyz"]))
                   for i, p in enumerate(pc) if I[i][f"{n}_ok"] == "1" and I[i][f"{nb}_ok"] == "1"]
            bw = [v for p, v in rel if t_lost - magbridge.BEFORE_S <= p <= t_lost - magbridge.GUARD_S]
            aw = [v for p, v in rel if t_back + magbridge.SETTLE_S <= p <= t_back + magbridge.SETTLE_S + magbridge.AFTER_S]
            if bw and aw:
                row["proxy_deg"] = magbridge.wrap(magbridge.circ_mean(aw) - magbridge.circ_mean(bw))
                row["diff_deg"] = magbridge.wrap(res["jump_deg"] - row["proxy_deg"])
        out.append(row)
    return out


def main(paths):
    rows = []
    for p in paths:
        for ev in sorted(glob.glob(os.path.join(p, "**", "events.csv"), recursive=True)):
            rows += trial(os.path.dirname(ev))
    for r in rows:
        res = r["res"]
        head = f"{r['trial']:<28} {r['imu']:<3} {r['restarts']} restart(s), {r['gap_ms']:5d} ms"
        if res["ok"]:
            print(head + f"  jump {res['jump_deg']:7.1f}  proxy vs {r['ref']:<3} "
                  + (f"{r['proxy_deg']:7.1f}  diff {r['diff_deg']:5.1f}" if "diff_deg" in r else "      -  (neighbour restarted too)")
                  + f"  sd {res['before_sd_deg']}/{res['after_sd_deg']}  acc {res['before_acc']:g}/{res['after_acc']:g}  rv_err {res['rv_err_before_deg']:.0f}/{res['rv_err_after_deg']:.0f}")
        else:
            print(head + "  not bridged: " + ("the recording ended first" if res.get("wait") else res["why"]))
    d = [abs(r["diff_deg"]) for r in rows if "diff_deg" in r]
    ok = sum(1 for r in rows if r["res"]["ok"])
    ended = sum(1 for r in rows if r["res"].get("wait"))
    print(f"\nrestarts: {sum(r['restarts'] for r in rows)} in {len(rows)} bursts; bridged: {ok}; refused by the gates: "
          f"{len(rows) - ok - ended}; recording ended before the window after: {ended}")
    if d:
        print(f"|bridge - proxy| deg: median {np.median(d):.1f}  75th pct {np.percentile(d, 75):.1f}  max {max(d):.1f}  (n {len(d)})")

if __name__ == "__main__":
    main(sys.argv[1:] or ["data"])
