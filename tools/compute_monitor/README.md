# Compute monitor

A web page, served by the compute PC (juno), that other computers open to see the GPU use, the running job with its
progress, the jobs waiting in the queue and the finished ones. Asked for on 2026-12-18 for the long markerless
benchmark and video-pose runs. Python standard library only; nothing is installed.

By default the page is **read-only**: anyone who reaches the port can look, nobody can start or stop a job through
it. Jobs are then added, followed and cancelled on the compute PC with the command line below. With `--allow-input`
the page also gets a terminal and queue buttons (see *Remote input*).

## Start

```
python tools/compute_monitor/compute_monitor.py serve                 port 8790, queue in %USERPROFILE%\compute_queue
python tools/compute_monitor/compute_monitor.py serve --key SECRET    the page then needs http://PC:8790/?key=SECRET
```

It prints the addresses it can be reached at. On juno use the `imu-record` Python
(`C:\Users\dghsu\miniconda3\envs\imu-record\python.exe`): Windows Firewall already lets that program take incoming
connections on private and public networks, so no firewall rule is needed. Other computers open
`http://<the PC's address>:8790/`. They must be able to reach the PC: on the same network without client isolation
(university WiFi often isolates clients), or through Tailscale (`http://<Tailscale address>:8790/`).

While `serve` runs, it also runs the queue. When it is closed, the running job keeps running (it is a separate
process) and is followed again after the next start, but no new job starts.

## Remote input

```
compute_monitor.py serve --key KEY --allow-input [--term-cwd C:\Users\dghsu]
```

Asked for on 2026-12-18 ("make remote input for server terminal"). The page then has:

- a **Terminal** panel: one lasting shell on the compute PC (PowerShell on Windows, bash on Linux). Each line typed
  goes to its input, so `cd` and variables carry over. Output appears within a second. The shell has no console,
  so Ctrl+C cannot be sent: **Restart shell** stops the shell with everything it started and opens a new one.
  Programs that wait for a key press or draw full-screen (vim, a password prompt, `pause`) do not work.
- a form to **add a job to the queue**, and **stop** / **remove** buttons on running and waiting jobs.

This runs commands on the PC as its user, so:

- `--allow-input` refuses to start without `--key` of at least 8 characters, and the key is then needed for every
  page and request. Keep it out of chats and screenshots. On juno it is in `C:\Users\dghsu\compute_monitor\key.txt`,
  read by `start_monitor.bat`; the full address with the key is printed in `monitor.log` next to it.
- Input requests must be JSON with the key in the `X-Key` header. A web page on another site cannot send those
  without the browser asking the server first (CORS preflight), which this server never allows.
- Every line and restart is written to `terminal_history.log` in the queue folder, with the time and the sender's
  address.
- Use it only over a private route (the same network or Tailscale), not through a public tunnel.

## Jobs

```
compute_monitor.py submit --name "SynthPose front3" --cwd C:\work -- python -u run.py --cams front3
compute_monitor.py watch --name "pip install" --pid 41084 --log C:\work\setup.log
compute_monitor.py list
compute_monitor.py cancel 20261218-145501-569a
```

- `submit` puts a job in the queue. The oldest job starts when no queued job is running: one at a time, so two GPU
  jobs never share the card. Output goes to `logs/<id>.log` in the queue folder (or `--log`). Give the command on
  one line; a command with a line break is refused, because `cmd.exe` would run only its first line.
- `watch` follows a process the queue did not start (by its pid, with a check of its start time so that a reused
  pid is not mistaken for it). Its exit code is not known; the page shows "ended".
- `cancel` removes a waiting job, or stops a running one with its child processes.

## Progress

A job reports progress in one of three ways; the first that applies is shown, with a straight-line estimate of the
time left from the elapsed time.

1. JSON in the file named by the environment variable `COMPUTE_PROGRESS_FILE` (set for queued jobs):
   `{"done": 3, "total": 10, "message": "front3"}` or `{"fraction": 0.3}`.
2. A log line `PROGRESS 3/10 front3` or `PROGRESS 30% front3` (the last one counts).
3. The last tqdm progress bar in the log (` 30%|###      | 3/10 [...]`).

Without any of these the page shows the elapsed time, the log tail and how long the log has been quiet (flagged after
10 minutes).

## What the GPU numbers are

- **NVIDIA cards:** `nvidia-smi --query-gpu=utilization.gpu` (NVIDIA's measure: percent of time a kernel was
  running), read every 500 ms by one `nvidia-smi -lms 500` process and shown as the mean of the last 2 s, with
  temperature, power and memory. The Windows counter is shown next to it. During a CUDA run on juno (2026-12-18, 30
  paired readings over 60 s) the Windows "3D" engine read about 50 % while nvidia-smi read 100 % most of the time
  (means 41.5 % and 57.7 %), so the Windows counter is not used as the headline for NVIDIA.
- **Other GPUs (the Intel Arc of juno):** the Windows "GPU Engine" performance counters, the source Task Manager
  uses: per engine type the use of all processes is summed, and the GPU's use is the busiest engine type. Integrated
  GPUs have no real dedicated memory, so the page shows their shared memory. Not compared with Task Manager side by
  side.
- **Processes using a GPU:** from the same counters; processes under 0.5 % and 64 MB are left out (lab threshold,
  no source). Windows reported 72 GB of GPU memory for one Chrome process on the 6 GB card (2026-12-18); per-process
  values above the card's size are dropped.
- The sampler (`gpu_sampler.ps1`, one long-running PowerShell) reads whole counter categories every 2 s. Measured on
  juno (2026-12-18): sampler, server and `nvidia-smi` together use about 0.04 of one CPU core. An earlier version with
  `Get-Counter` used 0.8 of a core.

On Linux the page shows CPU, memory and NVIDIA cards (nvidia-smi only); this was checked only in the cloud container
without a GPU.

## Tests

`python -m unittest host.tests.test_compute_monitor -v` (from the top folder): queue order, progress parsing,
nvidia-smi averaging, the HTTP endpoints, the key, pid reuse.
