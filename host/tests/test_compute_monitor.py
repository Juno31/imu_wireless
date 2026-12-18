"""tools/compute_monitor: job queue, progress parsing and the read-only web page.

  C1 progress: progress file first, then the last `PROGRESS d/t` or `PROGRESS n%` log line, then the last tqdm bar;
     a bar redrawn with carriage returns counts in its last state; nothing -> None
  C2 queue: jobs start oldest first, one at a time; exit code 0 -> ok, other -> failed; the job's environment names
     its progress file; the log gets the job's output
  C3 a command with a line break is refused; cancel removes a pending job; a watched pid that ends moves to done with an unknown exit code
  C4 HTTP: / serves the page, /api/status has running / pending / done and the system sample, /api/log the tail;
     with --key every request without it gets 403; no POST
  C7 terminal (--allow-input): only with the key, JSON only, one line at a time; cd carries over to the next line;
     every line is logged with the sender; queue and cancel from the page; --allow-input without --key refused
  C6 nvidia-smi: utilisation is the mean of the last 2 s; a silent nvidia-smi gives no NVIDIA numbers
  C5 a pid that now belongs to another process (other start time) counts as ended

    python -m unittest host.tests.test_compute_monitor -v        (from the top folder)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "tools", "compute_monitor"))

import compute_monitor as cm  # noqa: E402

PY = sys.executable


def py(code):
    return subprocess.list2cmdline([PY, "-c", code]) if os.name == "nt" else "%s -c %s" % (
        PY, __import__("shlex").quote(code))


class Progress(unittest.TestCase):
    def test_c1_sources(self):
        self.assertIsNone(cm.parse_progress("hello\nworld"))
        p = cm.parse_progress("a\nPROGRESS 3/12 front3 pose\nb")
        self.assertAlmostEqual(p["fraction"], 0.25)
        self.assertEqual((p["done"], p["total"], p["message"]), (3, 12, "front3 pose"))
        p = cm.parse_progress("PROGRESS 1/4\nPROGRESS 40% fitting")
        self.assertAlmostEqual(p["fraction"], 0.40)
        self.assertEqual(p["message"], "fitting")
        bar = "frames:  10%|#         | 100/1000 [00:10<01:30]\rframes:  55%|#####     | 550/1000 [00:55<00:45]"
        p = cm.parse_progress("start\n" + bar)
        self.assertAlmostEqual(p["fraction"], 0.55)
        self.assertEqual(p["source"], "log progress bar")
        self.assertEqual(cm.tail_lines("x\n" + bar + "\n", 5)[-1].strip()[:12], "frames:  55%")
        p = cm.parse_progress("PROGRESS 1/2", {"done": 9, "total": 10, "message": "m"})
        self.assertAlmostEqual(p["fraction"], 0.9)
        self.assertEqual(p["source"], "progress file")
        self.assertAlmostEqual(cm.parse_progress("", {"fraction": 1.7})["fraction"], 1.0)


class Nvidia(unittest.TestCase):
    def test_c6_mean_of_window(self):
        n = cm.NvidiaSmi(window_s=2.0)
        for i, u in enumerate([100, 0, 100, 0, 100]):
            n.feed("0, NVIDIA Test, %d, 1024, 6144, 60, 20.5, 1500" % u, t=100 + 0.5 * i)
        r = n.latest(now=102)[0]
        self.assertEqual(r["util"], 60.0)
        self.assertEqual(r["util_now"], 100.0)
        self.assertEqual(r["mem_total"], 6144 * 2 ** 20)
        self.assertEqual(n.latest(now=200), [])            # nvidia-smi silent for 10 s: no NVIDIA numbers
        n.feed("0, NVIDIA Test, [N/A], 1, 2, 3, [N/A], 4", t=300)
        self.assertIsNone(n.latest(now=300)[0]["power"])


class Queue(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.r = cm.Runner(self.root, 0.05)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def run_until(self, cond, timeout=20):
        t0 = time.time()
        while time.time() - t0 < timeout:
            self.r.step()
            if cond():
                return
            time.sleep(0.05)
        self.fail("timed out")

    def test_c2_order_one_at_a_time(self):
        a = cm.submit(self.root, "a", py("import os,json,time;time.sleep(0.5);"
                                         "json.dump({'done':1,'total':2},open(os.environ['COMPUTE_PROGRESS_FILE'],'w'));"
                                         "print('hello a')"))
        time.sleep(0.01)
        b = cm.submit(self.root, "b", py("import sys;print('b');sys.exit(3)"))
        self.r.step()
        run = cm.jobs(self.root, "running")
        self.assertEqual([j["id"] for j in run], [a["id"]])
        self.assertEqual([j["id"] for j in cm.jobs(self.root, "pending")], [b["id"]])
        self.run_until(lambda: len(cm.jobs(self.root, "done")) == 2)
        done = {j["name"]: j for j in cm.jobs(self.root, "done")}
        self.assertEqual((done["a"]["state"], done["a"]["rc"]), ("ok", 0))
        self.assertEqual((done["b"]["state"], done["b"]["rc"]), ("failed", 3))
        self.assertLessEqual(done["a"]["ended"], done["b"]["started"] + 1e-6)
        self.assertIn("hello a", cm.tail_text(done["a"]["log"]))
        self.assertEqual(cm._read_json(a["progress_file"]), {"done": 1, "total": 2})

    def test_c3_cancel_and_watch(self):
        with self.assertRaises(ValueError):      # cmd.exe would run only the first line
            cm.submit(self.root, "two lines", "python -c \"import time\ntime.sleep(5)\"")
        j = cm.submit(self.root, "x", py("print(1)"))
        self.assertEqual(cm.cancel(self.root, j["id"]), "removed from the queue")
        self.assertEqual(cm.jobs(self.root, "done")[0]["state"], "cancelled")
        p = subprocess.Popen([PY, "-c", "import time;time.sleep(0.6)"])
        w = cm.watch(self.root, "outside", p.pid)
        self.r.step()
        self.assertEqual([x["id"] for x in cm.jobs(self.root, "running")], [w["id"]])
        p.wait()
        self.run_until(lambda: not cm.jobs(self.root, "running"))
        d = [x for x in cm.jobs(self.root, "done") if x["id"] == w["id"]][0]
        self.assertEqual(d["state"], "ended")
        self.assertIsNone(d["rc"])

    def test_c5_pid_reused(self):
        self.assertTrue(cm.process_alive(os.getpid()))
        created = cm.process_created(os.getpid())
        self.assertIsNotNone(created)
        self.assertTrue(cm.process_alive(os.getpid(), created))
        self.assertFalse(cm.process_alive(os.getpid(), created - 3600))


class Http(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        cm.queue_dirs(self.root)
        fake = {"t": time.time(), "cpu": 12.5, "mem_total": 32 * 2 ** 30, "mem_used": 8 * 2 ** 30,
                "gpus": [{"luid": "L1", "name": "Test GPU", "util": 40.0, "engines": {"3d": 40.0},
                          "dedicated_used": 2 ** 30, "dedicated_total": 6 * 2 ** 30}],
                "procs": [{"pid": 1, "luid": "L1", "name": "p", "util": 40.0, "dedicated": 100 * 2 ** 30}]}
        self.sampler = cm.Sampler(fake=fake)
        self.servers = []

    def tearDown(self):
        for s in self.servers:
            s.shutdown()
            s.server_close()
        shutil.rmtree(self.root, ignore_errors=True)

    def start(self, key=None, terminal=None):
        s = cm.ThreadingHTTPServer(("127.0.0.1", 0), cm.make_handler(self.root, self.sampler, key, terminal))
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.servers.append(s)
        return "http://127.0.0.1:%d" % s.server_address[1]

    def test_c4_endpoints(self):
        j = cm.submit(self.root, "queued job", "echo hi")
        with open(j["log"], "w") as f:
            f.write("line1\nPROGRESS 2/8 step\n")
        u = self.start()
        html = urllib.request.urlopen(u + "/").read().decode()
        self.assertIn("Compute monitor", html)
        s = json.loads(urllib.request.urlopen(u + "/api/status").read())
        self.assertEqual([x["name"] for x in s["pending"]], ["queued job"])
        self.assertEqual(s["system"]["gpus"][0]["util"], 40.0)
        self.assertIsNone(s["system"]["procs"][0]["dedicated"])      # above the card's size: dropped
        self.assertEqual(s["system"]["procs"][0]["gpu"], "Test GPU")
        lg = json.loads(urllib.request.urlopen(u + "/api/log?id=" + j["id"]).read())
        self.assertEqual(lg["lines"], ["line1", "PROGRESS 2/8 step"])
        with self.assertRaises(urllib.error.HTTPError) as e:      # input off: nothing can be posted
            urllib.request.urlopen(urllib.request.Request(u + "/api/term/input", data=b"{}", method="POST",
                                                          headers={"Content-Type": "application/json"}))
        self.assertEqual(e.exception.code, 403)
        u2 = self.start(key="abc")
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(u2 + "/api/status")
        self.assertEqual(e.exception.code, 403)
        self.assertEqual(urllib.request.urlopen(u2 + "/api/status?key=abc").status, 200)

    def test_c4_running_view(self):
        j = cm.submit(self.root, "r", "x")
        j.update(started=time.time() - 100, pid=os.getpid(), pid_created=cm.process_created(os.getpid()))
        cm.move(self.root, j, "pending", "running")
        cm._write_json(j["progress_file"], {"done": 1, "total": 4})
        s = cm.status(self.root, self.sampler)
        r = s["running"][0]
        self.assertAlmostEqual(r["progress"]["fraction"], 0.25)
        self.assertAlmostEqual(r["progress"]["eta_s"], 300, delta=5)


    def post(self, url, body, key=None, ctype="application/json"):
        h = {"Content-Type": ctype}
        if key is not None:
            h["X-Key"] = key
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                                              headers=h))
            return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, None

    def test_c7_terminal_and_remote_queue(self):
        term = cm.Terminal(self.root, self.root)
        term.start()
        self.addCleanup(lambda: cm.kill_tree(term.proc.pid))
        u = self.start(key="secret-key", terminal=term)
        self.assertEqual(self.post(u + "/api/term/input", {"line": "echo hi"})[0], 403)          # no key
        self.assertEqual(self.post(u + "/api/term/input", {"line": "echo hi"}, "wrong")[0], 403)
        self.assertEqual(self.post(u + "/api/term/input", {"line": "echo hi"}, "secret-key", "text/plain")[0], 415)
        self.assertEqual(self.post(u + "/api/term/input", {"line": "a\nb"}, "secret-key")[0], 400)
        sub = "sub_" + str(os.getpid())
        os.mkdir(os.path.join(self.root, sub))
        for line in ["cd " + sub, "echo marker-$((6*7))" if os.name != "nt" else "echo ('marker-' + 6*7)",
                     "pwd" if os.name != "nt" else "(Get-Location).Path"]:
            self.assertEqual(self.post(u + "/api/term/input", {"line": line}, "secret-key")[0], 200)
        t0, text = time.time(), ""
        while time.time() - t0 < 15 and sub not in text.replace("> cd " + sub, ""):
            time.sleep(0.2)
            text = "\n".join(json.loads(urllib.request.urlopen(u + "/api/term?since=0&key=secret-key").read())["lines"])
        self.assertIn("marker-42", text)
        self.assertIn(sub, text.replace("> cd " + sub, ""))            # the folder carried over to the next line
        with open(os.path.join(self.root, "terminal_history.log"), encoding="utf-8") as f:
            self.assertIn("127.0.0.1\tcd " + sub, f.read())
        code, r = self.post(u + "/api/submit", {"name": "from page", "command": "echo x"}, "secret-key")
        self.assertEqual(code, 200)
        self.assertEqual([j["name"] for j in cm.jobs(self.root, "pending")], ["from page"])
        self.assertEqual(self.post(u + "/api/cancel", {"id": r["id"]}, "secret-key")[1]["result"], "removed from the queue")
        self.assertEqual(self.post(u + "/api/submit", {"name": "x", "command": "a\nb"}, "secret-key")[0], 400)
        s = json.loads(urllib.request.urlopen(u + "/api/status?key=secret-key").read())
        self.assertTrue(s["input"])

    def test_c7_input_needs_key(self):
        with self.assertRaises(SystemExit):
            cm.main(["--dir", self.root, "serve", "--allow-input", "--port", "0"])


if __name__ == "__main__":
    unittest.main()
