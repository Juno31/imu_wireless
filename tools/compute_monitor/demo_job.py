"""Demo job for the compute monitor: 20 steps of 2 s, reports progress both ways (file and log line)."""
import json, os, time
for i in range(1, 21):
    print("PROGRESS %d/20 demo step %d" % (i, i), flush=True)
    pf = os.environ.get("COMPUTE_PROGRESS_FILE")
    if pf:
        json.dump({"done": i, "total": 20, "message": "demo step %d" % i}, open(pf, "w"))
    time.sleep(2)
