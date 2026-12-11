// Review page: open a finished recording, plot its IMU signals, replay the spine model.
// Copy of the IMU DAQ GUI's review.js (same layout); data come from /api/review (imu_wireless/host/review_data.py).
// EMG: the trial's Delsys Trigno EMG (review_data.py _emg); the card stays hidden when D.emg is null.
import { createSpine, segment, eulerXYZ, qmul, qconj, SENSOR_SEGS, UP, LO, ANGLES, useBrace } from "/static/spinemodel.js";
import { alignQ, spineAngles } from "/static/spinemath.js";

const $ = (id) => document.getElementById(id);
const RAD2DEG = 180 / Math.PI;
const LS = {
  get(k, d) { try { const v = localStorage.getItem("rv." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("rv." + k, JSON.stringify(v)); } catch { } },
};
const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

let TASKS = [];
let SESS = [], D = null, cur = 0, full = [0, 1], view = [0, 1], playing = false, speed = 1;
let imuMode = LS.get("imuMode", "ang"), emgMode = LS.get("emgMode", "raw"), emgScale = LS.get("emgScale", "each");
let P3D = null, p3dSeg = LS.get("p3dSeg", "rel");      // 3D trunk angles from the videos (Video pose, phase 2)
let emgOnly = false, anyway = false, spine = null, spineReady = null, tracks = [], der = null, loadSeq = 0;

// ---------------- toasts ----------------
function toast(text, bad) {
  const el = document.createElement("div");
  el.className = "tst" + (bad ? " bad" : "");
  el.innerHTML = `<span class="ti">${bad ? "!" : '<i class="ic ic-check" aria-hidden="true"></i>'}</span><span class="tm"></span><span></span><button class="tx">×</button>`;
  el.querySelector(".tm").textContent = text;
  el.querySelector(".tx").onclick = () => el.remove();
  $("toasts").appendChild(el);
  setTimeout(() => el.remove(), bad ? 8000 : 4000);
}

// ---------------- recordings list ----------------
async function loadList() {
  try { SESS = (await (await fetch("/api/sessions")).json()).sessions || []; } catch { SESS = []; toast("Server not reachable", true); }
  renderList();
}
function sessTitle(s) {
  if (s.task === "static_cal") return "Static calibration";
  if (s.task === "jigcal") return `Six-face jig calibration · trial ${String(s.trial_n).padStart(2, "0")}`;
  if (s.emg_only) return `${s.task_name || s.task} · rep ${String(s.trial_n).padStart(2, "0")}`;   // EMG offset, MVC, RVC (no IMU)
  const tk = TASKS.find((x) => x.key === s.task);
  if (s.task) return `${tk ? tk.name : s.task_name || s.task} · trial ${String(s.trial_n).padStart(2, "0")}`;
  return [s.subject, s.trial].filter(Boolean).join(" · ") || s.name;
}
// The session (date + participant) chosen in step 2: app.js keeps it in localStorage "wl.date" (YYYY-MM-DD) and
// "wl.subject" (same origin, so this page reads it). The list shows only that session's recordings unless "Only this
// participant" is unticked (user, 2026-12-11: "data review should show the files of selected session & participant").
function selected() {
  let date = "", subject = "";
  try { date = JSON.parse(localStorage.getItem("wl.date") || "null") || ""; subject = JSON.parse(localStorage.getItem("wl.subject") || "null") || ""; } catch { }
  date = String(date).replace(/-/g, ""); subject = String(subject).trim().replace(/[^A-Za-z0-9_-]+/g, "");   // app.js dateId / cleanId
  return date && subject ? { day: date.length === 8 ? date.slice(2) : date, subject, label: `${date.length === 8 ? date.slice(2) : date} · ${subject}` } : null;
}
const sameDay = (s, day) => { const d = String(s.date || "").replace(/-/g, ""); return (d.length === 8 ? d.slice(2) : d) === day; };
const ofSel = (s, sel) => !!sel && sameDay(s, sel.day) && (s.subject_id || s.subject) === sel.subject;
// A Task recording trial (step 4): any recording with a task that is not a calibration (server.py IMU_CAL_TASKS,
// the older "static_cal") and not EMG-only (EMG offset, MVC, RVC: emg_only, task emg_*). Defined by exclusion so a
// task later removed from tasks.json still counts (user, 2026-12-11: "need checkbox for Only Task recording").
const CAL_TASKS = new Set(["jigcal", "calstill", "calbend", "calrezero", "static_cal"]);
const isTaskRec = (s) => !!s.task && !s.emg_only && !CAL_TASKS.has(s.task) && !String(s.task).startsWith("emg_");
const SD_SHOWN = new Set();   // recordings whose card was clicked: their Fetch SD copy button shows even without missing frames
// camera self-calibration panel and 3D view state: declared up here because renderList runs at load, before the
// functions further down (a const used there before its line throws)
const SELFC = {}, selfcOpen = new Set();
const selfcKey = (date, subject) => `${date}|${subject}`;
let SK3 = null, sk3View = { yaw: -0.6, pitch: 0.35, zoom: 1 };
function renderList() {
  const box = $("rvSessions"), q = $("rvSearch").value.trim().toLowerCase(), showCal = $("rvShowCal").checked, onlyTask = $("rvOnlyTask").checked;
  const sel = selected(), only = !!sel && $("rvOnlySel").checked;
  $("rvOnlySelWrap").classList.toggle("hidden", !sel);
  $("rvOnlySelWho").textContent = sel ? sel.label : "";
  const pool = only ? SESS.filter((s) => ofSel(s, sel)) : SESS;
  const list = pool.filter((s) => (!onlyTask || isTaskRec(s)) && (showCal || (s.task !== "static_cal" && s.task !== "jigcal")) &&
    (!q || `${s.rel || s.name} ${s.subject} ${s.trial} ${s.task} ${s.notes}`.toLowerCase().includes(q)));
  $("rvCount").textContent = SESS.length ? (only ? `${list.length} of ${SESS.length}` : String(list.length)) : "";
  box.innerHTML = "";
  if (!list.length) {
    const msg = !SESS.length ? "No recordings yet." : only && !pool.length ? `No recordings of ${sel.label} yet.` : "No match.";
    box.innerHTML = `<div class="empty"></div>`; box.firstChild.textContent = msg;
    if (only) {
      const b = document.createElement("button"); b.className = "btn small ghost"; b.textContent = "Show all participants";
      b.onclick = () => { $("rvOnlySel").checked = false; renderList(); }; box.firstChild.append(" ", b);
    }
    return;
  }
  let grp = "";
  for (const s of list) {
    const g = s.date && s.subject_id ? `${s.date} · ${s.subject_id}` : "older recordings";
    if (g !== grp) {
      grp = g; const h = document.createElement("div"); h.className = "sessgroup"; h.textContent = g; box.appendChild(h);
      if (s.date && s.subject_id) sdGroupUi(box, h, s.date, s.subject_id);
    }
    const el = document.createElement("button");
    el.className = "rv-sess" + (D && D.meta.rel === s.rel ? " on" : "");
    let tag = s.missing ? (s.filled ? `<span class="pill ok tag">SD filled</span>` : `<span class="pill warn tag">${s.missing} missing</span>`)
      : `<span class="pill ok tag">complete</span>`;
    if (s.sync === true) tag = `<span class="pill ok tag">SYNC <i class="ic ic-check" aria-hidden="true"></i></span>`;
    else if (s.sync === false) tag = `<span class="pill bad tag">SYNC <i class="ic ic-x" aria-hidden="true"></i></span>`;
    if (s.emg_only) tag = `<span class="pill tag">EMG only</span>`;
    if (s.no_imu) tag = `<span class="pill tag" title="Recorded with IMU recording off: EMG / video only">no IMU</span>`;
    if (s.aborted) tag = `<span class="pill warn tag">ABORTED</span>`;
    el.innerHTML = `<span class="who"></span>${tag}<span class="meta"></span>`;
    el.querySelector(".who").textContent = sessTitle(s);
    el.querySelector(".meta").textContent = s.emg_only ? `${(s.started || "").slice(11, 16)} · ${s.duration_s ?? 0} s · ${(s.samples ?? 0).toLocaleString()} EMG samples` + (s.notes ? ` · ${s.notes}` : "")
      : s.no_imu ? `${(s.started || "").slice(11, 16)} · ${s.duration_s ?? 0} s · ${s.samples ? `${s.samples.toLocaleString()} EMG samples` : "video"}`
      : `${(s.started || "").slice(11, 16)} · ${s.duration_s ?? 0} s · ${(s.frames ?? 0).toLocaleString()} frames` + (s.missing ? ` · ${s.missing} missing` : "");
    el.title = s.rel || s.name;
    el.onclick = () => { if (!SD_SHOWN.has(s.rel)) { SD_SHOWN.add(s.rel); renderList(); } openRec(s.rel); };
    box.appendChild(el);
    // the Teensy's SD copy (same frames, nothing lost on the link): fetch it when it is not in the folder yet.
    // A recording without missing frames gains nothing from it in normal use, so its button shows only after the
    // card was clicked (user, 2026-12-11: "when there is no packet loss, show fetch SD copy only when clicked").
    // A clicked card keeps its button while the page is open, so clicking a card further down does not pull the
    // cards above up by a button's height under the pointer.
    if (s.sd_file && s.rel && !(s.files || []).some((f) => f.name.startsWith("sd_")) && (s.missing || SD_SHOWN.has(s.rel) || (D && D.meta.rel === s.rel))) {
      const b = document.createElement("button");
      b.className = "btn small ghost rv-fetch";
      b.title = `Download ${s.sd_file} from the Teensy's SD card into this recording's folder` + (s.missing ? " and fill the missing frames" : "");
      b.innerHTML = `<i class="ic ic-download" aria-hidden="true"></i>`; b.append(`Fetch SD copy · ${s.sd_file}`);
      b.onclick = () => fetchSd(s.rel, b);
      box.appendChild(b);
    }
    // GoPro video recorded but not copied into the folder: copy it from the camera's SD card
    if (s.video && s.video.cams && !s.video.mp4 && s.rel) {
      const b = document.createElement("button");
      b.className = "btn small ghost rv-fetch vid";
      b.title = "Copy this trial's GoPro video from the camera's SD card (camera on USB, connected in Settings)";
      b.innerHTML = `<i class="ic ic-download" aria-hidden="true"></i>Fetch video from GoPro`;
      b.onclick = () => fetchVideo(s.rel, b);
      box.appendChild(b);
    }
  }
}

// ---------------- every SD copy of one session (date + subject) ----------------
// The Teensy's SD card holds every frame of every board recording; the session sync (below) fetches all copies that
// are not in their folders yet, one after the other (server: fetch_sd_all), checks each against the frames that
// arrived over the link and fills the gaps. BATCH = the server's running / last run (state.sd_batch); a run the sync
// started (BATCH.sync) is shown in the sync's own summary.
let BATCH = null, batchPoll = false, batchHide = "";
const sdHas = (s) => (s.files || []).some((f) => f.name.startsWith("sd_"));
const batchKey = (b) => `${b.date}|${b.subject}|${b.t0}`;
function sdGroupUi(box, head, date, subject) {
  syncGroupUi(box, head, date, subject);             // the head's button: Sync session (SD + video + aligned)
  poseGroupUi(box, head, date, subject);             // and Pose all (Video pose of every trial)
  selfcalGroupUi(box, head, date, subject);          // and the camera self-calibration of the session
  const recs = SESS.filter((s) => s.date === date && s.subject_id === subject && s.sd_file && s.rel);
  const mine = BATCH && BATCH.date === date && BATCH.subject === subject && !BATCH.sync ? BATCH : null;
  if (!recs.length || !mine || batchHide === batchKey(mine)) return;
  sdBatchSummary(box, mine);
}
function sdBatchSummary(box, mine) {
  // progress while it runs, then the result (until closed or the server restarts)
  const it = mine.items, n = (...st) => it.filter((i) => st.includes(i.state)).length, sum = (k) => it.reduce((a, i) => a + (i[k] || 0), 0);
  const el = document.createElement("div");
  el.className = "rv-sdsum" + (mine.running ? "" : n("failed", "not_fetched") ? " bad" : " ok");
  const line = (t, cls) => { const d = document.createElement("div"); if (cls) d.className = cls; d.textContent = t; el.appendChild(d); return d; };
  if (mine.running) {
    const cur = it.find((i) => i.rel === mine.current);
    line(cur ? `${cur.state === "fill" ? "Filling" : "Fetching"} ${cur.sd_file} · ${cur.name}` : "Working…", "t").id = "rvSdNow";
    line(`${n("fetched", "filled")} done · ${n("failed")} failed · ${n("todo", "fill")} to go`);
  } else {
    const x = document.createElement("button"); x.className = "tx"; x.textContent = "×"; x.title = "Close";
    x.onclick = () => { batchHide = batchKey(mine); renderList(); };
    el.appendChild(x);
    const part = mine.cancel ? " (cancelled)" : mine.stopped ? ` (stopped: ${mine.stopped})` : "";
    line(`SD fetch${part}: ${n("fetched")} fetched · ${n("have", "filled")} already here · ${n("failed")} failed` +
      (n("not_fetched") ? ` · ${n("not_fetched")} not fetched` : ""), "t");
    line(`${sum("from_sd").toLocaleString()} missing frames filled · ${sum("still_missing").toLocaleString()} still missing`);
    const chk = it.filter((i) => i.verified === true), odd = it.filter((i) => i.q_mismatch || i.sd_gaps || i.verified === null && ["fetched", "filled", "have"].includes(i.state));
    if (chk.length) line(`${chk.length} cop${chk.length > 1 ? "ies" : "y"} checked against the link frames: ` +
      (odd.length ? `${odd.length} with a remark` : "same time stamps and quaternions"));
    for (const i of odd) line(`${i.name}: ` + [i.verified === null ? "no frame in common with the link data, not checkable" : "",
      i.q_mismatch ? `${i.q_mismatch} of ${i.overlap} common frames differ` : "", i.sd_gaps ? `${i.sd_gaps} frames missing in the SD file` : ""].filter(Boolean).join(", "), "w");
    for (const i of it.filter((i) => i.state === "failed")) line(`${i.name} (${i.sd_file}): ${i.error}`, "e");
  }
  box.appendChild(el);
}
// ---------------- progress bars (user, 2026-12-12: "during pose estimation and long term processing, show progress
// status (bar percentage)") ----------------
// el = a .rv-prog box; pct = the server's percentage, null = running without a known percentage yet (indeterminate),
// false = hide. The percentage is the job's own (frames read, bytes copied), not a time estimate.
function progBar(el, pct, label) {
  if (!el) return;
  if (pct === false) { el.classList.add("hidden"); return; }
  if (!el.firstChild) el.innerHTML = `<div class="rv-prog-track"><i></i></div><span class="mono"></span>`;
  el.classList.remove("hidden");
  const ind = pct == null || !isFinite(pct), p = ind ? 0 : Math.max(0, Math.min(100, Math.round(pct)));
  el.classList.toggle("ind", ind);
  el.querySelector("i").style.width = ind ? "" : p + "%";
  el.querySelector("span").textContent = (label ? label + " · " : "") + (ind ? "…" : p + " %");
  el.setAttribute("role", "progressbar");
  if (ind) el.removeAttribute("aria-valuenow"); else el.setAttribute("aria-valuenow", String(p));
}
function newProg() { const d = document.createElement("div"); d.className = "rv-prog"; return d; }

// ---------------- session sync after the experiment (server: session_sync.py) ----------------
// One button per session head (user, 2026-12-11: "add data syncing after experiment over: fetch all sd card, fetch
// all video, align videos, save aligned videos"): 1 the Teensy's SD copies, 2 the camera videos still on the cards,
// 3 the aligned copies. Anything already on the PC is skipped, so it is safe to press again (also after a failure).
// SYNC = the server's running / last run (state.session_sync).
let SYNC = null, syncPoll = false, syncHide = "";
const syncKey = (j) => `${j.date}|${j.subject}|${j.t0}`;
const STEPS = { sd: [1, "SD copies"], video: [2, "Camera videos"], align: [3, "Aligned videos"] };
function syncTodo(s) {
  const v = s.video && s.video.cams ? s.video : null;
  return (s.sd_file && !sdHas(s)) || (v && (v.missing || []).length > 0) || (v && v.aligned !== "done");
}
function syncGroupUi(box, head, date, subject) {
  const recs = SESS.filter((s) => s.date === date && s.subject_id === subject && s.rel && (s.sd_file || (s.video && s.video.cams)));
  const mine = SYNC && SYNC.date === date && SYNC.subject === subject ? SYNC : null;
  if (recs.length || mine) {
    const todo = recs.filter(syncTodo).length;
    const b = document.createElement("button");
    b.className = "btn small ghost rv-sdall rv-sync";
    if (mine && mine.running) {
      const st = STEPS[mine.step] || [0, ""];
      b.dataset.run = "1";
      b.title = "Stop the sync after aborting the running download / encoding; what is on the PC stays";
      b.textContent = mine.cancel ? "Cancelling…" : `Cancel · step ${st[0] || 1} / 3`;
      b.disabled = !!mine.cancel;
      b.onclick = async () => { b.disabled = true; b.textContent = "Cancelling…"; try { await fetch("/api/session_sync/cancel", { method: "POST" }); } catch { /* the poll shows it */ } };
    } else if (todo) {
      b.title = `After the experiment: bring everything of this session onto the PC (${todo} recording${todo > 1 ? "s" : ""} not complete). ` +
        "1 the Teensy's SD copies (gaps filled), 2 the GoPro videos still on the cameras' cards, 3 the aligned videos (video/aligned/). " +
        "What is already on the PC is skipped. Board and cameras must be connected; nothing can be recorded while it runs.";
      b.innerHTML = `<i class="ic ic-download" aria-hidden="true"></i>`; b.append(`Sync session · ${todo}`);
      b.disabled = !!(SYNC && SYNC.running) || !!(BATCH && BATCH.running) || !!(POSEB && POSEB.running);
      b.onclick = () => startSync(date, subject, b);
    } else {
      b.disabled = true;
      b.title = `All ${recs.length} recordings of this session are complete on the PC: SD copies, camera videos, aligned videos`;
      b.innerHTML = `<i class="ic ic-check" aria-hidden="true"></i>`; b.append(`Synced · ${recs.length}`);
    }
    head.appendChild(b);
  }
  if (!mine || syncHide === syncKey(mine)) return;
  const tr = mine.trials || [], el = document.createElement("div");
  const okN = tr.filter((t) => t.complete).length;
  el.className = "rv-sdsum" + (mine.running ? "" : okN === tr.length && !mine.cancel && !mine.stopped ? " ok" : " bad");
  const line = (t, cls) => { const d = document.createElement("div"); if (cls) d.className = cls; d.textContent = t; el.appendChild(d); return d; };
  const sdN = tr.filter((t) => t.sd_file), sdOk = sdN.filter((t) => ["have", "fetched", "filled"].includes(t.sd));
  const vN = tr.filter((t) => (t.cams || []).length), vOk = vN.filter((t) => !(t.missing || []).length), aOk = vN.filter((t) => t.aligned === "done");
  const counts = `SD ${sdOk.length} / ${sdN.length} · video ${vOk.length} / ${vN.length} · aligned ${aOk.length} / ${vN.length}`;
  if (mine.running) {
    const st = STEPS[mine.step];
    line(st ? `${st[0]} / 3 ${st[1]}${mine.detail ? " · " + mine.detail : ""}` : "Starting…", "t one").id = "rvSyncNow";
    line(counts, "one");
    const pb = newProg(); pb.id = "rvSyncBar"; el.appendChild(pb);
    progBar(pb, mine.item_pct);
    pb.title = syncPos(mine);
  } else {
    const x = document.createElement("button"); x.className = "tx"; x.textContent = "×"; x.title = "Close";
    x.onclick = () => { syncHide = syncKey(mine); renderList(); };
    el.appendChild(x);
    const part = mine.cancel ? " (cancelled)" : mine.stopped ? ` (stopped: ${mine.stopped})` : "";
    const mins = mine.seconds >= 90 ? `${Math.round(mine.seconds / 60)} min` : `${Math.round(mine.seconds || 0)} s`;
    line(`Sync${part}: ${okN} of ${tr.length} recordings complete · ${mins}`, "t one");
    // two one-line rows, as while it runs, so a complete session does not move the cards below (only what is
    // missing adds rows); the download speed is in the tooltip
    line(counts, "one").title = mine.speed ? `Camera videos copied: ${mine.speed.mb.toLocaleString()} MB at ${mine.speed.mb_per_s_per_camera} MB/s per camera` : "";
    for (const [k, v] of Object.entries(mine.notes || {})) line(`${(STEPS[k] || [0, k])[1]}: ${v}`, "w");
    for (const t of tr.filter((t) => !t.complete)) {
      const why = [];
      if (t.sd_file && !["have", "fetched", "filled"].includes(t.sd)) why.push(`SD copy ${t.sd_file} missing` + (t.sd_error ? ` (${t.sd_error})` : ""));
      for (const c of t.missing || []) {
        const v = (t.video || {})[c];
        why.push(`${c} video missing` + (v && v.startsWith("error: ") ? ` (${v.slice(7)})` : ""));
      }
      if ((t.cams || []).length && t.aligned !== "done") why.push(t.align_error ? `not aligned: ${t.align_error}` : "not aligned");
      line(`${t.name}: ${why.join(" · ") || "incomplete"}`, "e");
    }
  }
  box.appendChild(el);
}
// tooltip of the sync bar: step and which recording (the bar is that file's own percentage)
function syncPos(s) {
  const st = STEPS[s.step];
  return (st ? `step ${st[0]} / 3` : "starting") + (s.index ? ` · recording ${s.index} of ${(s.trials || []).length}` : "");
}
async function startSync(date, subject, b) {
  b.disabled = true;
  let j;
  try { j = await (await fetch("/api/session_sync", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ date, subject }) })).json(); }
  catch { j = { ok: false, error: "server not reachable" }; }
  if (!j.ok) { toast(j.error || "Sync could not start", true); b.disabled = false; return; }
  syncHide = "";
  watchSync();
}
async function watchSync() {                   // also on page load: a sync started before the page was opened
  if (syncPoll) return;
  syncPoll = true;
  let sig = "";
  try {
    for (;;) {
      let st;
      try { st = await (await fetch("/api/state", { cache: "no-store" })).json(); } catch { await new Promise((r) => setTimeout(r, 1500)); continue; }
      const was = SYNC && SYNC.running;
      SYNC = st.session_sync || null;
      BATCH = st.sd_batch || null;
      if (!SYNC) return;
      if (!SYNC.running) {
        if (was) {
          const bad = SYNC.trials.filter((t) => !t.complete).length;
          toast(SYNC.cancel ? "Sync cancelled" : bad ? `Sync ended: ${bad} recording${bad > 1 ? "s" : ""} not complete` : "Session synced: everything is on the PC", !!bad || SYNC.cancel);
          await loadList();
          if (D && SYNC.trials.some((t) => t.rel === D.meta.rel)) openRec(D.meta.rel);
        } else renderList();
        return;
      }
      const now = SYNC.step + "|" + SYNC.current + "|" + SYNC.cancel + "|" + SYNC.trials.map((t) => `${t.sd}${(t.missing || []).length}${t.aligned}`).join();
      if (now !== sig) { sig = now; await loadList(); }
      const el = $("rvSyncNow"), stp = STEPS[SYNC.step];
      if (el && stp) el.title = el.textContent = `${stp[0]} / 3 ${stp[1]}${SYNC.detail ? " · " + SYNC.detail : ""}`;
      progBar($("rvSyncBar"), SYNC.item_pct);
      if ($("rvSyncBar")) $("rvSyncBar").title = syncPos(SYNC);
      await new Promise((r) => setTimeout(r, 700));
    }
  } finally { syncPoll = false; }
}

// ---------------- Pose all: Video pose for every trial of a session (server: pose_batch.py) ----------------
// User, 2026-12-12: processing many trials at once after the experiment. Each trial runs as its Video pose button
// (2D keypoints, overlay videos, 3D when a camera calibration applies), one after the other; trials already done are
// skipped, so it is safe to press again. POSEB = the server's running / last run (state.pose_batch).
let POSEB = null, poseBPoll = false, poseBHide = "";
const poseBKey = (j) => `${j.date}|${j.subject}|${j.t0}`;
function poseGroupUi(box, head, date, subject) {
  const recs = SESS.filter((s) => s.date === date && s.subject_id === subject && s.rel && s.video && s.video.cams);
  const mine = POSEB && POSEB.date === date && POSEB.subject === subject ? POSEB : null;
  if (!recs.length && !mine) return;
  const todo = recs.filter((s) => s.video.pose === "pose" || s.video.pose === "pose3d").length;
  const skip = recs.filter((s) => s.video.pose === "skip").length;
  const b = document.createElement("button");
  b.className = "btn small ghost rv-sdall rv-poseall";
  if (mine && mine.running) {
    b.textContent = mine.cancel ? "Cancelling…" : `Cancel · pose ${mine.index || 1} / ${mine.n_todo}`;
    b.title = "Stop after killing the running trial's pose model; that trial is left as it was, finished ones stay";
    b.disabled = !!mine.cancel;
    b.onclick = async () => { b.disabled = true; b.textContent = "Cancelling…"; try { await fetch("/api/pose_batch/cancel", { method: "POST" }); } catch { /* the poll shows it */ } };
  } else if (todo) {
    b.title = `Video pose for the ${todo} recording${todo > 1 ? "s" : ""} of this session that need it, one after the other: 2D keypoints and ` +
      "overlay videos (video/pose/), 3D trunk angles when a camera calibration applies (3D only where the 2D keypoints are there). " +
      "Done recordings are skipped" + (skip ? `; ${skip} cannot run yet (videos not on the PC or aligned videos out of date: Sync session first)` : "") +
      ". Nothing can be recorded while it runs.";
    b.textContent = `Pose all · ${todo}`;
    b.disabled = !!(POSEB && POSEB.running) || !!(SYNC && SYNC.running);
    b.onclick = () => startPoseAll(date, subject, b);
  } else {
    b.disabled = true;
    b.title = skip ? `No recording can be posed now: ${skip} need their videos or aligned videos first (Sync session)` :
      `Video pose is done for all ${recs.length} recordings with video of this session`;
    b.innerHTML = `<i class="ic ic-check" aria-hidden="true"></i>`; b.append(skip ? `Pose · ${skip} waiting` : `Posed · ${recs.length}`);
  }
  head.appendChild(b);
  if (!mine || poseBHide === poseBKey(mine)) return;
  const tr = (mine.trials || []).filter((t) => t.todo === "pose" || t.todo === "pose3d");
  const okN = tr.filter((t) => t.result === "done").length;
  const el = document.createElement("div");
  el.className = "rv-sdsum" + (mine.running ? "" : okN === tr.length && !mine.cancel && !mine.stopped ? " ok" : " bad");
  const line = (t, cls) => { const d = document.createElement("div"); if (cls) d.className = cls; d.textContent = t; el.appendChild(d); return d; };
  if (mine.running) {
    const cur = tr.find((t) => t.rel === mine.current);
    line(`Pose all ${mine.index ? tr.findIndex((t) => t.rel === mine.current) + 1 : 1} / ${tr.length}` + (cur ? ` · ${cur.name}` : ""), "t one").id = "rvPoseAllNow";
    line(mine.step || "starting", "one").id = "rvPoseAllStep";
    const pb = newProg(); pb.id = "rvPoseAllBar"; el.appendChild(pb);
    progBar(pb, mine.pct == null ? null : mine.pct);
  } else {
    const x = document.createElement("button"); x.className = "tx"; x.textContent = "×"; x.title = "Close";
    x.onclick = () => { poseBHide = poseBKey(mine); renderList(); };
    el.appendChild(x);
    const part = mine.cancel ? " (cancelled)" : mine.stopped ? ` (stopped: ${mine.stopped})` : "";
    const mins = mine.seconds >= 90 ? `${Math.round(mine.seconds / 60)} min` : `${Math.round(mine.seconds || 0)} s`;
    line(`Pose all${part}: ${okN} of ${tr.length} recordings · ${mins}`, "t one");
    const no3d = tr.filter((t) => t.result === "done" && t.pose3d && t.pose3d.startsWith("no 3D"));
    if (no3d.length) line(`${no3d.length} without 3D: ${no3d[0].pose3d.slice(7)}`, "w");
    for (const t of tr.filter((t) => t.result === "failed")) line(`${t.name}: ${t.error}`, "e");
    for (const t of (mine.trials || []).filter((t) => t.todo === "skip" && !/calibration recording/.test(t.reason))) line(`${t.name}: ${t.reason}`, "w");
  }
  box.appendChild(el);
}
async function startPoseAll(date, subject, b) {
  b.disabled = true;
  let j;
  try { j = await (await fetch("/api/pose_batch", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ date, subject }) })).json(); }
  catch { j = { ok: false, error: "server not reachable" }; }
  if (!j.ok) { toast(j.error || "Pose all could not start", true); b.disabled = false; return; }
  poseBHide = "";
  watchPoseAll();
}
async function watchPoseAll() {                // also on page load: a run started before the page was opened
  if (poseBPoll) return;
  poseBPoll = true;
  let sig = "";
  try {
    for (;;) {
      let st;
      try { st = await (await fetch("/api/state", { cache: "no-store" })).json(); } catch { await new Promise((r) => setTimeout(r, 1500)); continue; }
      const was = POSEB && POSEB.running;
      POSEB = st.pose_batch || null;
      if (!POSEB) return;
      if (!POSEB.running) {
        if (was) {
          const tr = POSEB.trials.filter((t) => t.todo === "pose" || t.todo === "pose3d");
          const bad = tr.filter((t) => t.result !== "done").length;
          toast(POSEB.cancel ? "Pose all cancelled" : bad ? `Pose all ended: ${bad} recording${bad > 1 ? "s" : ""} not processed` : "Pose all: every recording processed", !!bad || POSEB.cancel);
          await loadList();
          if (D && POSEB.trials.some((t) => t.rel === D.meta.rel)) openRec(D.meta.rel);
        } else renderList();
        return;
      }
      const now = POSEB.current + "|" + POSEB.cancel + "|" + POSEB.trials.map((t) => t.result).join();
      if (now !== sig) { sig = now; await loadList(); }
      const s = $("rvPoseAllStep");
      if (s) s.textContent = POSEB.step || "starting";
      progBar($("rvPoseAllBar"), POSEB.pct == null ? null : POSEB.pct);
      await new Promise((r) => setTimeout(r, 700));
    }
  } finally { poseBPoll = false; }
}

async function watchBatch() {                  // also on page load: a run started before the page was opened
  if (batchPoll) return;
  batchPoll = true;
  let sig = "";
  try {
    for (;;) {
      let st;
      try { st = await (await fetch("/api/state", { cache: "no-store" })).json(); } catch { await new Promise((r) => setTimeout(r, 1500)); continue; }
      const was = BATCH && BATCH.running;
      BATCH = st.sd_batch || null;
      if (!BATCH) return;
      const now = BATCH.items.map((i) => i.state).join() + BATCH.current + BATCH.cancel + BATCH.running;
      if (!BATCH.running) {
        if (was) {
          const bad = BATCH.items.filter((i) => i.state === "failed" || i.state === "not_fetched").length;
          toast(bad ? `SD fetch ended: ${bad} recording${bad > 1 ? "s" : ""} without a copy` : "SD copies of the session are on the PC", !!bad);
          await loadList();
          if (D && BATCH.items.some((i) => i.rel === D.meta.rel && (i.state === "fetched" || i.state === "filled"))) openRec(D.meta.rel);
        } else renderList();
        return;
      }
      if (now !== sig) { sig = now; await loadList(); }
      const d = st.dump, el = $("rvSdNow"), cur = BATCH.items.find((i) => i.rel === BATCH.current);
      if (el && cur && d && d.rel === cur.rel && d.size) el.textContent = `Fetching ${cur.sd_file} · ${Math.round(100 * (d.got || 0) / d.size)} % · ${cur.name}`;
      await new Promise((r) => setTimeout(r, 700));
    }
  } finally { batchPoll = false; }
}

async function fetchVideo(rel, b) {
  const label = b.innerHTML;
  b.disabled = true; b.textContent = "Asking the camera…";
  let j;
  try { j = await (await fetch("/api/gopro/fetch", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ rel }) })).json(); }
  catch { j = { ok: false, error: "server not reachable" }; }
  if (!j.ok) { toast(j.error || "Video fetch failed", true); b.disabled = false; b.innerHTML = label; return; }
  const want = new Set(j.cams || []);
  for (;;) {                                   // progress from the server state until every camera is done
    await new Promise((r) => setTimeout(r, 700));
    let st;
    try { st = await (await fetch("/api/state", { cache: "no-store" })).json(); } catch { continue; }
    const dls = ((st.gopro && st.gopro.cams) || []).filter((c) => want.has(c.name) && c.download).map((c) => c.download);
    const busy = dls.filter((d) => d.state === "waiting" || d.state === "downloading");
    if (busy.length) {
      const done = busy.reduce((a, d) => a + (d.done || 0), 0), tot = busy.reduce((a, d) => a + (d.total || 0), 0);
      b.textContent = tot ? `Copying video ${Math.round(100 * done / tot)} %` : `Copying video ${(done / 1e6).toFixed(0)} MB`;
      continue;
    }
    const errs = dls.filter((d) => d.state === "error").map((d) => d.error);
    if (errs.length) toast("Video fetch: " + errs.join("; "), true); else toast("Video saved in the recording folder");
    await loadList();
    if (D && D.meta.rel === rel) openRec(rel);
    return;
  }
}

async function fetchSd(rel, b) {
  b.disabled = true; b.textContent = "Asking the board…";
  let j;
  try { j = await (await fetch("/api/fetch_sd", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ rel }) })).json(); }
  catch { j = { ok: false, error: "server not reachable" }; }
  if (!j.ok) { toast(j.error || "SD fetch failed", true); b.disabled = false; b.innerHTML = `<i class="ic ic-download" aria-hidden="true"></i>Fetch SD copy (try again)`; return; }
  for (;;) {                                   // progress from the server state until the download ends
    await new Promise((r) => setTimeout(r, 700));
    let st;
    try { st = await (await fetch("/api/state", { cache: "no-store" })).json(); } catch { continue; }
    const d = st.dump;
    if (d && d.rel === rel) { b.textContent = `Fetching SD ${Math.round(100 * (d.got || 0) / (d.size || 1))} %`; continue; }
    const last = st.last_dump;
    if (last && last.rel === rel && last.ok === null) { b.textContent = "Saving and filling gaps…"; continue; }
    if (last && last.error) toast(`SD fetch: ${last.error}`, true); else toast("SD copy saved in the recording folder");
    await loadList();
    if (D && D.meta.rel === rel) openRec(rel);   // reload the open recording (gaps may be filled now)
    return;
  }
}

// ---------------- open a recording ----------------
async function openRec(rel) {
  const my = ++loadSeq;
  pause();
  $("rvTitle").textContent = "Loading " + rel + "…";
  let j;
  try { j = await (await fetch("/api/review?rel=" + encodeURIComponent(rel))).json(); }
  catch (e) { j = { ok: false, error: e.message }; }
  if (my !== loadSeq) return;                 // a newer click won
  if (!j.ok) { toast("Cannot open: " + (j.error || "unknown error"), true); $("rvTitle").textContent = rel; return; }
  D = j; anyway = false; P3D = null; SK3 = null; $("rvSk3Card").classList.add("hidden");
  // spine_cal.json's q0 / B are in the jig-aligned frame (3a): put the recorded quaternions in it too
  // an IMU that restarted during this trial and was re-zeroed later: its new offset from the restart on (align_after)
  if (D.imu && D.cal && D.cal.align) for (const [n, p] of Object.entries(D.imu.pods)) if (p.q) {
    const aa = (D.cal.align_after || {})[n];
    p.q = p.q.map((q, i) => (aa && D.imu.t[i] >= aa.t ? alignQ({ [n]: aa.align }, n, q) : alignQ(D.cal.align, n, q)));
  }
  if (D.imu && useBrace(Object.keys(D.imu.pods)) && spine) spine.markSensors();   // 8-IMU brace or 6-IMU set
  LS.set("last", rel);
  history.replaceState(null, "", "/review?rel=" + encodeURIComponent(rel));
  const ts = [];
  if (D.imu && D.imu.t.length) ts.push(D.imu.t[0], D.imu.t[D.imu.t.length - 1]);
  if (D.emg) ts.push(D.emg.t0, D.emg.t0 + D.emg.n_samples / D.emg.rate_hz);
  if (!ts.length && D.meta.no_imu && +D.meta.duration_s > 0) ts.push(0, +D.meta.duration_s);   // video only: start .. stop on the PC clock
  full = ts.length ? [Math.min(...ts), Math.max(...ts)] : [0, 1];
  view = full.slice(); cur = D.imu && D.imu.t.length ? D.imu.t[0] : full[0];
  $("rvEmpty").classList.add("hidden"); $("rvBody").classList.remove("hidden");
  // EMG normalization captures (rest / MVC / RVC): EMG only, no spine model, angles or IMU
  emgOnly = String(D.meta.task || "").startsWith("emg_");
  // a trial recorded with IMU recording off (meta.no_imu) has no IMU either: the same layout, with its video if any
  $("rvBody").classList.toggle("emgonly", emgOnly || !!D.meta.no_imu);
  renderInfo(); derive(); buildTracks(); renderList(); setupVideo();
  loadMag(rel, my);
  update(true);                               // plots do not wait for the 3D model
  await spineReady;
  if (my !== loadSeq || !spine) return;
  spine.setHeight(D.cal && D.cal.height_cm ? D.cal.height_cm : 0);
  updateSpine();
}

function renderInfo() {
  const m = D.meta;
  const title = m.task_name ? `${m.task_name} · ${String(m.task || "").startsWith("emg_") ? "rep" : "trial"} ${String(m.trial ?? "").padStart(2, "0")}` : (m.session || m.rel);
  $("rvName").textContent = title;
  $("rvRel").textContent = m.rel;
  $("rvTitle").textContent = `${m.subject || ""} · ${title}`;
  const st = [
    ["Subject", m.subject || "—"], ["Started", (m.started || "—").slice(0, 16)], ["Duration", m.duration_s != null ? `${m.duration_s} s` : "—"],
    ["Frames", (m.frames_received ?? 0).toLocaleString()], ["Missing", String(m.missing_frames ?? 0), m.missing_frames && m.sd_state !== "good" ? "bad" : ""],
    ["SD copy", m.sd_note || "—", m.sd_state === "bad" ? "bad" : m.sd_state === "good" ? "good" : ""],
    ["Markers", String((D.events || []).filter((e) => e.type === "marker").length)],
  ];
  if (m.no_imu) st.splice(3, 3, ["IMU", "not recorded"]);
  $("rvStats").innerHTML = "";
  for (const [k, v, c] of st) {
    const d = document.createElement("div");
    d.innerHTML = `<dt></dt><dd></dd>`; d.firstChild.textContent = k; d.lastChild.textContent = v;
    if (c) d.lastChild.className = c;
    $("rvStats").appendChild(d);
  }
  $("rvNotes").textContent = [m.notes ? "Notes: " + m.notes : "", m.aborted ? "This recording was aborted." : ""].filter(Boolean).join(" · ");
  $("rvOpenFolder").onclick = () => fetch("/api/open", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rel: m.rel }) }).then((r) => r.json()).then((j) => { if (!j.ok) toast(j.error || "Could not open the folder", true); });
}

// ---------------- derived signals ----------------
function calState() {
  const c = D.cal, names = D.imu ? Object.keys(D.imu.pods) : [];
  const map = c && c.map && names.includes(c.map[UP]) && names.includes(c.map[LO]) ? { ...c.map }
    : names.includes(UP) && names.includes(LO) ? { [UP]: UP, [LO]: LO } : { [UP]: names[0], [LO]: names[1] };
  for (const s of SENSOR_SEGS) if (!map[s] && names.includes(s)) map[s] = s;   // pods named after their segment
  const q0ok = !!(c && c.q0 && map[UP] && map[LO] && c.q0[map[UP]] && c.q0[map[LO]]);
  const B = c && c.B ? c.B : null;
  return { map, q0ok, B, live: q0ok && (!!B || anyway), names };
}

function derive() {
  der = { pods: {}, rel: null };
  if (!D.imu) return;
  const cs = calState(), n = D.imu.t.length;
  for (const [name, p] of Object.entries(D.imu.pods)) {
    if (!p.q) continue;
    const q0 = cs.q0ok && D.cal.q0[name] ? D.cal.q0[name] : p.q.find((q) => isFinite(q[0]));
    const B = cs.B && cs.q0ok ? cs.B : null;
    const a = [[], [], []];
    for (let i = 0; i < n; i++) {
      const s = segment(p.q[i], q0, B), e = s ? eulerXYZ(s) : [NaN, NaN, NaN];
      a[0].push(e[0]); a[1].push(e[1]); a[2].push(e[2]);
    }
    der.pods[name] = { ang: a, ref: cs.q0ok && D.cal.q0[name] ? (B ? "body axes, from standing" : "sensor axes, from standing") : "from the first frame" };
  }
  if (cs.live) {
    const A = D.imu.pods[cs.map[UP]].q, Bq = D.imu.pods[cs.map[LO]].q, B = cs.B || [1, 0, 0, 0];
    const r = [[], [], []];
    for (let i = 0; i < n; i++) {
      const a = segment(A[i], D.cal.q0[cs.map[UP]], B), b = segment(Bq[i], D.cal.q0[cs.map[LO]], B);
      const e = a && b ? eulerXYZ(qmul(qconj(b), a)) : [NaN, NaN, NaN];
      r[0].push(e[0]); r[1].push(e[1]); r[2].push(e[2]);
    }
    der.rel = r;
  }
}

// ---------------- tracks (one canvas per signal row) ----------------
function makeTrack(parent, label, sub, opts) {
  const el = document.createElement("div");
  el.className = "rv-track" + (opts.cls ? " " + opts.cls : "");
  el.innerHTML = `<div class="rv-tl"><b></b><small></small><span class="rv-val mono"></span></div><div class="rv-cvwrap"><canvas></canvas><div class="rv-cur"></div></div>`;
  el.querySelector("b").textContent = label;
  el.querySelector("small").textContent = sub || "";
  parent.appendChild(el);
  const t = { el, cv: el.querySelector("canvas"), curEl: el.querySelector(".rv-cur"), val: el.querySelector(".rv-val"), ...opts };
  tracks.push(t);
  return t;
}

function idxAt(arr, t) {                      // last index with arr[i] <= t
  let lo = 0, hi = arr.length - 1;
  if (!arr.length || t <= arr[0]) return 0;
  if (t >= arr[hi]) return hi;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (arr[m] <= t) lo = m; else hi = m; }
  return lo;
}

const COLORS = ["--roll", "--pitch", "--yaw"];
function seriesTrack(parent, label, sub, getY, unit, fmt, minRange) {
  return makeTrack(parent, label, sub, {
    draw(g, W, H) {
      const t = D.imu.t, i0 = Math.max(0, idxAt(t, view[0]) - 1), i1 = Math.min(t.length - 1, idxAt(t, view[1]) + 1);
      const ys = [0, 1, 2].map(getY);
      let lo = Infinity, hi = -Infinity;
      for (const y of ys) for (let i = i0; i <= i1; i++) { const v = y[i]; if (isFinite(v)) { if (v < lo) lo = v; if (v > hi) hi = v; } }
      if (!isFinite(lo)) { lo = -1; hi = 1; }
      const mid = (lo + hi) / 2, half = Math.max(minRange / 2, (hi - lo) / 2 * 1.1);
      lo = mid - half; hi = mid + half;
      zeroAndGrid(g, W, H, lo, hi, unit);
      const X = (tt) => ((tt - view[0]) / (view[1] - view[0])) * W, Y = (v) => H - 3 - ((v - lo) / (hi - lo)) * (H - 6);
      ys.forEach((y, k) => {
        g.strokeStyle = css(COLORS[k]); g.lineWidth = 1.4; g.beginPath();
        let pen = false;
        for (let i = i0; i <= i1; i++) {
          const v = y[i]; if (!isFinite(v)) { pen = false; continue; }
          const x = X(t[i]), yy = Y(v);
          if (pen) g.lineTo(x, yy); else { g.moveTo(x, yy); pen = true; }
        }
        g.stroke();
      });
    },
    value(tt) { const i = idxAt(D.imu.t, tt); return [0, 1, 2].map((k) => fmt(getY(k)[i])).join("  "); },
  });
}

function zeroAndGrid(g, W, H, lo, hi, unit) {
  g.strokeStyle = css("--border"); g.lineWidth = 1;
  timeGrid(g, W, H);
  if (lo < 0 && hi > 0) {
    const y = H - 3 - ((0 - lo) / (hi - lo)) * (H - 6);
    g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.stroke();
  }
  g.fillStyle = css("--text-3"); g.font = "10px " + css("--mono");
  g.fillText(`${fmtNum(hi)} ${unit}`, 4, 11); g.fillText(`${fmtNum(lo)}`, 4, H - 4);
}
const fmtNum = (v) => Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(2);

function tickStep(span, px) {
  const raw = span / Math.max(1, px / 90);
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  return [1, 2, 5, 10].map((m) => m * p).find((s) => s >= raw) || raw;
}
function timeGrid(g, W, H) {
  const s = tickStep(view[1] - view[0], W);
  g.save(); g.strokeStyle = css("--border"); g.globalAlpha = 0.55; g.setLineDash([2, 4]); g.beginPath();
  for (let t = Math.ceil(view[0] / s) * s; t <= view[1]; t += s) {
    const x = ((t - view[0]) / (view[1] - view[0])) * W; g.moveTo(x, 0); g.lineTo(x, H);
  }
  g.stroke(); g.restore();
  // markers
  for (const e of D.events || []) {
    if (e.type !== "marker" || e.t == null || e.t < view[0] || e.t > view[1]) continue;
    const x = ((e.t - view[0]) / (view[1] - view[0])) * W;
    g.save(); g.strokeStyle = css("--accent"); g.lineWidth = 1.2; g.beginPath(); g.moveTo(x, 0); g.lineTo(x, H); g.stroke(); g.restore();
  }
}

function axisTrack(parent) {
  return makeTrack(parent, "", "", {
    cls: "axis",
    draw(g, W, H) {
      const s = tickStep(view[1] - view[0], W), dec = s < 0.01 ? 3 : s < 0.1 ? 2 : s < 1 ? 1 : 0;
      g.fillStyle = css("--text-3"); g.font = "10.5px " + css("--mono"); g.textAlign = "center";
      const mx = (D.events || []).filter((e) => e.type === "marker" && e.t != null).map((e) => ((e.t - view[0]) / (view[1] - view[0])) * W);
      for (let t = Math.ceil(view[0] / s) * s; t <= view[1] + 1e-9; t += s) {
        const x = ((t - view[0]) / (view[1] - view[0])) * W, cx = Math.min(W - 18, Math.max(18, x));
        if (mx.some((m) => cx + 18 > m && cx - 18 < m + 40)) continue;          // a marker label sits here
        g.fillText(t.toFixed(dec) + " s", Math.min(W - 18, Math.max(18, x)), 12);
      }
      for (const e of D.events || []) {
        if (e.type !== "marker" || e.t == null || e.t < view[0] || e.t > view[1]) continue;
        const x = ((e.t - view[0]) / (view[1] - view[0])) * W;
        g.fillStyle = css("--accent"); g.textAlign = "left"; g.fillText((e.detail || "marker").slice(0, 24), x + 3, 12);
      }
    },
    value() { return ""; },
  });
}

// EMG rows use the design of the live EMG graph in step 5 · MVC / RVC (app.js drawEmg, .emgrow): the same panel, trace
// colours (raw --roll, RMS --accent), "±x mV" label on a 1-2-5 full scale, µV / mV RMS readout and cue shading.
const EMG_NICE = [0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10];
const emgNice = (m) => EMG_NICE.find((x) => x >= m) || +m.toPrecision(2);
const emgRms = (v) => v < 1 ? `${(v * 1000).toFixed(0)} µV` : `${v.toFixed(2)} mV`;
function emgPhases(g, W, H) {                 // MVC / RVC reps: "get ready" and the contraction shaded like the live view
  if (!emgOnly) return;
  const ev = (D.events || []).filter((e) => e.t != null), X = (t) => ((t - view[0]) / (view[1] - view[0])) * W;
  const at = (d) => (ev.find((e) => e.detail === d) || {}).t;
  const end = D.emg.t0 + D.emg.n_samples / D.emg.rate_hz, rd = at("get ready"), go = at("start"), rx = at("stop");
  const band = (t0, t1, fill) => { const x0 = Math.max(0, X(t0)), x1 = Math.min(W, X(t1)); if (x1 > x0) { g.fillStyle = css(fill); g.fillRect(x0, 0, x1 - x0, H); } };
  if (rd != null && go != null) band(rd, go, "--warn-soft");
  if (rd == null && go != null && go - D.emg.t0 < 0.25 && (rx == null || end - rx < 0.25)) return;   // by-hand rep: all of it is the contraction
  if (go != null) { band(go, rx ?? end, "--bad-soft"); const x = X(go); if (x >= 0 && x <= W) { g.fillStyle = css("--bad"); g.fillRect(x, 0, 1.5, H); } }
}
function emgLabel(g, txt) {                   // drawn last, on a plate, so a marker line can't cut through the digits
  g.font = "10px " + css("--mono"); g.textAlign = "left";
  const w = g.measureText(txt).width;
  g.fillStyle = css("--surface-2"); g.globalAlpha = 0.85; g.fillRect(2, 2, w + 6, 13); g.globalAlpha = 1;
  g.fillStyle = css("--text-3"); g.fillText(txt, 5, 12);
}
function emgTrack(parent, ch, gmax) {
  const max = (k) => emgNice(emgScale === "same" ? gmax[k] : chanMax(ch, k));
  return makeTrack(parent, ch.name, `${ch.side ? ch.side + " " : ""}${ch.muscle || ""}`.trim(), {
    cls: "emg",
    draw(g, W, H) {
      const e = D.emg, b = e.bin_s, n = ch.min.length;
      const i0 = Math.max(0, Math.floor((view[0] - e.t0) / b)), i1 = Math.min(n - 1, Math.ceil((view[1] - e.t0) / b));
      const X = (i) => ((e.t0 + (i + 0.5) * b - view[0]) / (view[1] - view[0])) * W;
      emgPhases(g, W, H);
      if (emgMode !== "proc") timeGrid(g, W, H);
      const sp = view[1] - view[0], span = sp < 1 ? `${(sp * 1000).toFixed(0)} ms` : `${+sp.toFixed(1)} s`;
      let label;
      const pc = emgMode === "proc" ? procChan(ch) : null;
      if (emgMode === "proc") {                        // post-processed envelope (emg_process.py), phases and marks
        if (pc) {
          const X2 = (tt) => ((tt - view[0]) / (view[1] - view[0])) * W;
          const band = (a, z, fill) => { const x0 = Math.max(0, X2(a)), x1 = Math.min(W, X2(z)); if (x1 > x0) { g.fillStyle = css(fill); g.fillRect(x0, 0, x1 - x0, H); } };
          for (const r of D.emg.proc.reps || []) { band(...r.flexion, "--warn-soft"); band(...r.full, "--accent-soft"); band(...r.extension, "--ok-soft"); }
          for (const mk of pc.marks || []) band(mk.t[0], mk.t[1], "--bad-soft");
        }
      }
      if (emgMode === "proc") {
        timeGrid(g, W, H);
        if (!pc) { label = D.emg.proc && D.emg.proc.error ? "processed view failed: " + D.emg.proc.error : "not processed: EMG analysis · Process EMG"; emgLabel(g, label); return; }
        const pct = pc.unit === "% MVC", env = pc.env;
        let m = pct ? 100 : 0; for (let i = i0; i <= i1; i++) if (env[i] != null && env[i] > m) m = env[i];
        if (!pct) m = emgNice(m || 0.02);
        const Y = (v) => H - 2 - (v / m) * (H - 4);
        label = `0–${pct ? m.toFixed(0) + " %MVC" : m + " mV"} · processed · ${span}`;
        g.strokeStyle = css("--border"); g.lineWidth = 1; g.beginPath(); g.moveTo(0, H - 2); g.lineTo(W, H - 2); g.stroke();
        if (pct) { g.save(); g.strokeStyle = css("--border-strong"); g.setLineDash([3, 3]); g.beginPath(); g.moveTo(0, Y(100)); g.lineTo(W, Y(100)); g.stroke(); g.restore(); }
        g.strokeStyle = css("--accent"); g.lineWidth = 1; g.beginPath();
        let pen = false;                                // a marked span has no value: a gap in the line
        for (let i = i0; i <= i1; i++) { const v = env[i]; if (v == null) { pen = false; continue; } const x = X(i), y = Y(v); if (pen) g.lineTo(x, y); else { g.moveTo(x, y); pen = true; } }
        g.stroke();
      } else if (emgMode === "norm" && ch.ref_mv) {           // % of the saved MVC / RVC
        const pct = ch.rms.map((v) => (v / ch.ref_mv) * 100);
        let m = 100; for (let i = i0; i <= i1; i++) if (pct[i] > m) m = pct[i];
        const Y = (v) => H - 2 - (v / m) * (H - 4);
        label = `0–${m.toFixed(0)} %${ch.ref_kind || "MVC"} · ${span}`;
        g.strokeStyle = css("--border"); g.lineWidth = 1; g.beginPath(); g.moveTo(0, H - 2); g.lineTo(W, H - 2); g.stroke();
        g.save(); g.strokeStyle = css("--border-strong"); g.setLineDash([3, 3]); g.beginPath(); g.moveTo(0, Y(100)); g.lineTo(W, Y(100)); g.stroke(); g.restore();
        g.strokeStyle = css("--accent"); g.lineWidth = 1; g.beginPath();
        for (let i = i0; i <= i1; i++) { const x = X(i), y = Y(pct[i]); if (i === i0) g.moveTo(x, y); else g.lineTo(x, y); }
        g.stroke();
      } else if (emgMode === "rms" || emgMode === "norm") {
        const m = max("rms"), Y = (v) => H - 2 - Math.min(1, v / m) * (H - 4);
        label = `0–${m} mV · ${span}`;
        g.strokeStyle = css("--border"); g.lineWidth = 1; g.beginPath(); g.moveTo(0, H - 2); g.lineTo(W, H - 2); g.stroke();
        g.strokeStyle = css("--accent"); g.lineWidth = 1; g.beginPath();
        for (let i = i0; i <= i1; i++) { const x = X(i), y = Y(ch.rms[i]); if (i === i0) g.moveTo(x, y); else g.lineTo(x, y); }
        g.stroke();
      } else {
        const m = max("raw"), Y = (v) => H / 2 - Math.max(-1, Math.min(1, v / m)) * (H / 2 - 2);
        label = `±${m} mV · ${span}`;
        g.strokeStyle = css("--border"); g.lineWidth = 1; g.beginPath(); g.moveTo(0, H / 2); g.lineTo(W, H / 2); g.stroke();
        g.strokeStyle = css("--roll"); g.lineWidth = 1; g.beginPath();
        // envelope per pixel column (min..max of the bins in it), drawn as one filled band: continuous at any zoom,
        // like the live view, also when a bin is wider than a pixel
        const cols = []; let px = null, lo = 0, hi = 0;
        const flush = () => { if (px != null) cols.push([px, lo, hi]); };
        for (let i = i0; i <= i1; i++) {
          const x = Math.floor(X(i));
          if (x !== px) { flush(); px = x; lo = ch.min[i]; hi = ch.max[i]; }
          else { lo = Math.min(lo, ch.min[i]); hi = Math.max(hi, ch.max[i]); }
        }
        flush();
        if (cols.length) {
          g.fillStyle = css("--roll"); g.lineJoin = "round"; g.beginPath();
          cols.forEach(([x, , h], j) => { const y = Y(h); if (j) g.lineTo(x + 0.5, y); else g.moveTo(x + 0.5, y); });
          for (let j = cols.length - 1; j >= 0; j--) g.lineTo(cols[j][0] + 0.5, Y(cols[j][1]));
          g.closePath(); g.fill(); g.stroke();
        }
      }
      emgLabel(g, label);
    },
    value(tt) {
      const i = Math.max(0, Math.min(ch.rms.length - 1, Math.floor((tt - D.emg.t0) / D.emg.bin_s)));
      if (emgMode === "proc") {
        const pc = procChan(ch), v = pc ? pc.env[i] : null;
        return !pc ? "not processed" : v == null ? "left out (marked)" : pc.unit === "% MVC" ? `${v.toFixed(1)} %MVC` : `RMS ${emgRms(v)}`;
      }
      if (emgMode === "norm" && ch.ref_mv) return `${((ch.rms[i] / ch.ref_mv) * 100).toFixed(1)} %${ch.ref_kind || "MVC"}`;
      return `RMS ${emgRms(ch.rms[i])}` + (emgMode === "norm" ? " · no reference" : "");
    },
  });
}
const procChan = (ch) => (D.emg.proc && D.emg.proc.channels && D.emg.proc.channels[ch.name]) || null;
const _cm = new WeakMap();
function chanMax(ch, k) {                     // robust full-scale: 99.9th percentile of |signal|
  let m = _cm.get(ch); if (!m) { m = {}; _cm.set(ch, m); }
  if (m[k] == null) {
    const v = k === "rms" ? ch.rms.slice() : ch.max.map((x, i) => Math.max(Math.abs(x), Math.abs(ch.min[i])));
    v.sort((a, b) => a - b);
    m[k] = v[Math.min(v.length - 1, Math.floor(v.length * 0.999))] || 1;
  }
  return m[k];
}

function buildTracks() {
  tracks = [];
  for (const id of ["rvImuTracks", "rvEmgTracks", "rvP3dTracks"]) $(id).innerHTML = "";
  const cs = D.imu ? calState() : null;          // (no spine-angle card in IMU Wireless: removed 2026-12-04)
  // IMU
  if (emgOnly) { /* hidden */ }
  else if (D.imu) {
    const names = Object.keys(D.imu.pods);
    for (const n of names) {
      const p = D.imu.pods[n], role = cs && cs.map[UP] === n ? UP : cs && cs.map[LO] === n ? LO : "";
      if (imuMode === "ang" && der.pods[n]) {
        seriesTrack($("rvImuTracks"), n, `${role ? role + " · " : ""}${der.pods[n].ref}`, (k) => der.pods[n].ang[k], "°", (v) => isFinite(v) ? v.toFixed(1) + "°" : "—", 10);
      } else if (imuMode !== "ang" && p[imuMode]) {
        const sc = imuMode === "gyr" ? RAD2DEG : 1, unit = imuMode === "gyr" ? "°/s" : "m/s²";
        const cols = [0, 1, 2].map((k) => p[imuMode].map((r) => r[k] * sc));
        seriesTrack($("rvImuTracks"), n, `${role ? role + " · " : ""}${imuMode === "acc" ? "x y z (incl. gravity)" : "x y z"}`, (k) => cols[k], unit,
          (v) => isFinite(v) ? v.toFixed(imuMode === "gyr" ? 0 : 2) : "—", imuMode === "gyr" ? 30 : 2);
      }
    }
    axisTrack($("rvImuTracks"));
    $("rvImuHint").textContent = imuMode === "ang" ? "flexion / lat. bend / axial rot. (X-Y-Z)" : `${D.imu.t.length.toLocaleString()} frames · ${D.imu.clock === "daq" ? "DAQ clock" : D.imu.clock === "pc" ? "aligned by PC clock" : "board clock"}`;
  } else $("rvImuTracks").innerHTML = `<div class="emgempty">No IMU data in this recording.</div>`;
  // EMG (Delsys Trigno, emg.json): the card shows only for trials that recorded EMG
  $("rvEmgCard").classList.toggle("hidden", !(D.emg && D.emg.channels.length));
  if (D.emg && D.emg.channels.length) {
    const gmax = {
      raw: Math.max(...D.emg.channels.map((c) => chanMax(c, "raw"))),
      rms: Math.max(...D.emg.channels.map((c) => chanMax(c, "rms"))),
    };
    for (const ch of D.emg.channels) emgTrack($("rvEmgTracks"), ch, gmax);
    axisTrack($("rvEmgTracks"));
    const hasNorm = D.emg.channels.some((c) => c.ref_mv);
    $("rvEmgNorm").disabled = !hasNorm;
    $("rvEmgNorm").title = hasNorm ? `RMS as % of the MVC / RVC (${D.emg.norm_source}, saved ${D.emg.norm_saved})` : "No MVC / RVC reference for this participant: record one in step 5 · MVC / RVC";
    const pch = emgMode === "proc" && D.emg.proc && D.emg.proc.chain;   // the full chain in the tooltip: one line, no shift
    $("rvEmgHint").title = pch ? `processed ${D.emg.proc.written}: ${D.emg.proc.chain} · time: ${D.emg.t0_src}` : "";
    $("rvEmgHint").textContent = pch
      ? `${D.emg.file} · processed: 30 Hz high-pass · artefacts left out · RMS 100 ms · % of the recomputed MVC (details: hover)`
      : `${D.emg.file} · ${D.emg.rate_hz} Hz · mean removed, no filter · ${+(D.emg.bin_s * 1000).toFixed(1)} ms bins · RMS 100 ms · time: ${D.emg.t0_src}` + (emgMode === "norm" && hasNorm ? " · % of " + D.emg.norm_source : "");
    $("rvEmgProc").disabled = emgOnly;                       // MVC / RVC reps: their values go into the references
  } else { $("rvEmgTracks").innerHTML = `<div class="emgempty">No EMG (DAQ) data in this recording.</div>`; $("rvEmgHint").textContent = ""; }
  buildP3d();
  renderEmga();
  drawAll();
}

// ---------------- EMG analysis (emg_process.py; run by hand after the experiment, user 2026-12-12) ----------------
const fx = (v, d = 1) => v == null ? "—" : (+v).toFixed(d);
function renderEmga() {
  const show = !!(D.emg && D.emg.channels.length) && !emgOnly;
  $("rvEmgaCard").classList.toggle("hidden", !show);
  if (!show) return;
  const P = D.emg.proc, tb = $("rvEmgaTable");
  const head = "<tr><th>Channel</th><th>MVC ref</th><th>from</th><th>mean %MVC</th><th>P95 %MVC</th><th>FRR</th><th>ERR</th><th>left out</th><th>flags</th></tr>";
  if (!P || P.error || !P.channels) {
    tb.innerHTML = head + `<tr><td colspan="9">${P && P.error ? "Could not read the processed files: " + esc(P.error) : "Not processed yet. Process EMG runs every EMG trial of this participant and recomputes the MVC / RVC references with the same chain."}</td></tr>`;
    $("rvEmgaHint").textContent = ""; $("rvEmgaNote").textContent = "";
    return;
  }
  const rows = D.emg.channels.map((c) => {
    const p = P.channels[c.name] || {}, r = p.ref || {}, tr = p.trial || {}, fr = r.mvc_from || {};
    return `<tr><td>${esc(c.name)}</td><td>${r.mvc_mV == null ? "—" : fx(r.mvc_mV * 1000, 0) + " µV"}</td><td>${esc(fr.folder ? fr.test + " rep " + fr.rep : "—")}</td>`
      + `<td>${fx(tr.mean_pct_mvc)}</td><td>${fx(tr.p95_pct_mvc)}</td><td>${fx(p.frr_mean, 2)}</td><td>${fx(p.err_mean, 2)}</td>`
      + `<td>${fx(p.masked_pct, 1)} %</td><td>${esc((p.flags || []).join("; ") || "")}</td></tr>`;
  });
  tb.innerHTML = head + rows.join("");
  $("rvEmgaHint").textContent = `processed ${P.written}`;
  const reps = (P.reps || []).length;
  $("rvEmgaNote").textContent = (P.phase_signal ? `Flexion phases from the ${P.phase_signal}: ${reps} repetition${reps === 1 ? "" : "s"} (shaded in the Processed view: yellow flexion, orange full flexion, green extension). FRR / ERR = largest 1 s mean in flexion / extension ÷ mean in full flexion, averaged over the repetitions. ` : "")
    + `Whole-trial values over the unmarked samples; red spans in the Processed view are left out (artefacts ≥ 3 mV, zero runs). Table for all trials: <subject>_emg_outcomes.csv in the participant folder.`;
}
const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
$("rvEmgaRun").onclick = async () => {
  const b = $("rvEmgaRun"), rel = LS.get("last", "");
  b.disabled = true; b.textContent = "Processing…";
  let j;
  try { j = await (await fetch("/api/emg/process", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ rel }) })).json(); }
  catch (e) { j = { ok: false, error: e.message }; }
  b.disabled = false; b.textContent = "Process EMG";
  if (!j.ok) { toast("EMG processing failed: " + (j.error || "unknown error"), true); return; }
  toast(`EMG processed: ${j.trials} trials in ${j.seconds} s · ${j.csv}` + (j.ref_flags && j.ref_flags.length ? ` · ${j.ref_flags.length} reference flag(s)` : ""));
  if (emgMode !== "proc") { emgMode = "proc"; LS.set("emgMode", "proc"); for (const x of $("rvEmgMode").querySelectorAll("button")) x.classList.toggle("on", x.dataset.v === "proc"); }
  openRec(rel);
};

// ---------------- drawing ----------------
window.addEventListener("themechange", () => drawAll()); // canvases read the colour tokens when drawn
function drawAll() {
  for (const t of tracks) {
    const c = t.cv, dpr = window.devicePixelRatio || 1, W = c.clientWidth, H = c.clientHeight;
    if (!W || !H) continue;
    if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr); }
    const g = c.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
    t.draw(g, W, H);
  }
  drawOverview();
  placeCursor();
}

function drawOverview() {
  const c = $("rvOvCv"), dpr = window.devicePixelRatio || 1, W = c.clientWidth, H = c.clientHeight;
  if (!W) return;
  if (c.width !== Math.round(W * dpr)) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr); }
  const g = c.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
  const X = (t) => ((t - full[0]) / (full[1] - full[0])) * W;
  // summed EMG RMS as a quick activity trace
  if (D.emg && D.emg.channels.length) {
    const n = D.emg.channels[0].rms.length, step = Math.max(1, Math.floor(n / W)), sum = [];
    for (let i = 0; i < n; i += step) sum.push([i, D.emg.channels.reduce((a, ch) => a + ch.rms[i], 0)]);
    const m = Math.max(...sum.map((s) => s[1])) || 1;
    g.fillStyle = css("--border-strong"); g.beginPath(); g.moveTo(0, H);
    for (const [i, v] of sum) g.lineTo(X(D.emg.t0 + i * D.emg.bin_s), H - (v / m) * (H - 4));
    g.lineTo(W, H); g.fill();
  }
  for (const e of D.events || []) {
    if (e.type !== "marker" || e.t == null) continue;
    g.fillStyle = css("--accent"); g.fillRect(X(e.t) - 1, 0, 2, H);
  }
  const w = $("rvOvWin");
  w.style.left = `${(X(view[0]) / W) * 100}%`; w.style.width = `${((X(view[1]) - X(view[0])) / W) * 100}%`;
  w.classList.toggle("hidden", view[0] <= full[0] && view[1] >= full[1]);
}

function placeCursor() {
  for (const t of tracks) {
    const W = t.cv.clientWidth, x = ((cur - view[0]) / (view[1] - view[0])) * W;
    t.curEl.style.transform = `translateX(${x.toFixed(1)}px)`;
    t.curEl.style.display = cur >= view[0] && cur <= view[1] ? "" : "none";
    t.val.textContent = t.value(cur);
  }
  $("rvOvCur").style.left = `${((cur - full[0]) / (full[1] - full[0])) * 100}%`;
  $("rvTime").textContent = `${(cur - full[0]).toFixed(3)} s`;
  updateSpine();
  syncVideo(false);
  drawSk3();
}

// ---------------- GoPro video, kept in step with the cursor ----------------
// Every camera of the trial in one row. offset = IMU time (s, as D.imu.t) at video time 0, per camera; long videos
// come in chapters played one after the other. The offset controls act on the selected camera (menu or click).
let VCS = [];                                    // [{cam, el, vid, msg, time, idx, dur: [s per chapter], off, fps, err}]
let VC = null;                                   // the selected one
function camFps(c) {
  const f = parseFloat((c.settings || {})["Frame rate"]);
  return f > 0 ? f : 60;
}
function eachVid(fn) { for (const v of VCS) fn(v); }
function setupVideo() {
  const v = D.video, card = $("rvVideoCard"), row = $("rvVidRow");
  eachVid((x) => { x.vid.pause(); x.vid.removeAttribute("src"); x.vid.load(); });
  VCS = []; VC = null; row.innerHTML = "";
  if (!v || !v.cams.length) { card.classList.add("hidden"); return; }
  card.classList.remove("hidden");
  row.style.setProperty("--n", v.cams.length);
  row.classList.toggle("n1", v.cams.length === 1);
  for (const c of v.cams) {
    const el = document.createElement("div");
    el.className = "rv-vidtile";
    el.innerHTML = `<div class="rv-vidstage"><video preload="metadata" muted playsinline></video><canvas class="rv-vidpose"></canvas><div class="rv-vidmsg"></div>`
      + `<span class="rv-vidlabel"></span></div><div class="rv-vidtime mono">—</div>`;
    el.querySelector(".rv-vidlabel").textContent = c.name;
    el.title = [c.name, c.model, c.settings ? Object.values(c.settings).join(" · ") : ""].filter(Boolean).join(" · ");
    row.appendChild(el);
    const x = { cam: c, el, vid: el.querySelector("video"), pcv: el.querySelector(".rv-vidpose"), pose: null, msg: el.querySelector(".rv-vidmsg"), time: el.querySelector(".rv-vidtime"),
      idx: -1, dur: c.files.map(() => null), off: c.offset_s, fps: camFps(c), err: "" };
    x.vid.playbackRate = speed;
    el.onclick = () => selectCam(c.name, true);
    VCS.push(x);
    if (c.files.length) showChapter(x, 0);
    else x.msg.textContent = c.error ? `Not copied: ${c.error}. The video should still be on the camera's SD card.`
      : "On the camera's SD card: connect the camera (Settings in the recorder) and press Fetch video.";
  }
  const models = [...new Set(v.cams.map((c) => [c.model, c.settings ? Object.values(c.settings).join(" · ") : ""].filter(Boolean).join(" · ")))];
  $("rvVidHint").textContent = models.length === 1 ? models[0] : `${v.cams.length} cameras`;
  const sel = $("rvVidCam"), want = LS.get("vidCam", v.cams[0].name);
  sel.innerHTML = v.cams.map((c) => `<option value="${c.name}">${c.name}</option>`).join("");
  sel.closest("label").classList.toggle("hidden", v.cams.length < 2);
  $("rvVidFetch").classList.toggle("hidden", v.cams.every((c) => c.files.length));
  selectCam(v.cams.some((c) => c.name === want) ? want : v.cams[0].name, false);
  $("rvVidAlign").disabled = !v.cams.some((c) => c.files.length);
  alignPoll(false);
  posePoll(null);
  syncVideo(true);
}
// "Save aligned videos": the server cuts every camera's file to the span covered by the IMU recording and all cameras
// (video_aligned.py); the line under the card shows the progress or what was saved.
function alignText(j) {
  if (j.state === "running") return `Saving aligned videos… ${j.pct || 0} %${j.step ? " (" + j.step + ")" : ""}`;
  if (j.state === "done") return `Aligned videos saved in video/aligned/: ${j.frames} frames each, frame 0 at IMU ${Number(j.t0_imu_s).toFixed(3)} s`
    + " (aligned.json lists each camera's first frame and offset). Saved with the offsets at that moment: save again after changing an offset.";
  if (j.state === "error") return `Aligned videos not saved: ${j.error}`;
  return "";
}
async function alignPoll(start) {
  const rel = D && D.meta.rel;
  if (!rel) return;
  for (;;) {
    const r = await (await fetch("/api/video/aligned", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rel, action: start ? "start" : "state" }) })).json().catch((e) => ({ ok: false, error: e.message }));
    start = false;
    if (!D || D.meta.rel !== rel) return;
    if (!r.ok) { $("rvVidAligned").textContent = `Aligned videos not saved: ${r.error || "the server refused"}`; $("rvVidAlign").disabled = false; progBar($("rvVidAlignedBar"), false); return; }
    $("rvVidAligned").textContent = alignText(r.job);
    progBar($("rvVidAlignedBar"), r.job.state === "running" ? r.job.pct || 0 : false);
    $("rvVidAlign").disabled = r.job.state === "running";
    if (r.job.state !== "running") return;
    await new Promise((ok) => setTimeout(ok, 800));
  }
}
$("rvVidAlign").onclick = () => alignPoll(true);

// "Video pose" (markerless pose, phase 1): the server finds the body keypoints in every aligned video (video_pose.py,
// RTMPose on this PC); the line under the card shows the progress or, per camera, how often shoulders and hips were
// found. The keypoints are drawn over the videos at the cursor's IMU time (row k = IMU t0 + k / fps).
function poseText(j) {
  const what = j.kind === "calibration" ? "Camera calibration" : j.kind === "pose3d" ? "3D angles" : "Video pose";
  if (j.state === "installing") return `${what}: ${j.step || "installing the pose model"}… (once; needs internet)`;
  if (j.state === "running") return `${what}… ${j.pct || 0} %${j.step ? " (" + j.step + ")" : ""}`;
  if (j.state === "error") return `${what} not made: ${j.error}`;
  if (j.state !== "done") return "";
  const per = Object.entries(j.cams).map(([c, v]) => `${c} ${v.trunk_ok_pct ?? Math.round(100 * v.frames_trunk_ok / Math.max(1, v.frames))} %`
    + (v.frames_per_s ? ` (${v.frames_per_s} frames/s, ${v.device})` : ""));
  const p3 = j.pose3d || {};
  const d3 = p3.cams ? ` 3D from ${p3.cams.join(", ")}: shoulders and hips in 3D in ${p3.trunk_frames_3d_pct} % of the frames, median reprojection error ${p3.trunk_reproj_px_median} px`
      + (Object.keys(p3.excluded || {}).length ? `; left out: ${Object.entries(p3.excluded).map(([c, w]) => c + " (" + w + ")").join(", ")}` : "") + "."
    : p3.skipped ? ` No 3D: ${p3.skipped}.` : "";
  const ov = Object.values(j.cams).filter((v) => v.overlay_file).length;
  return `Video pose saved in video/pose/ (${j.created})${ov ? `, with ${ov} video${ov > 1 ? "s" : ""} showing the skeleton (*_pose.mp4)` : ""}. Shoulders and hips found with confidence ≥ ${j.trunk_min_score} in: ${per.join(", ")}.` + d3
    + " Made from the aligned videos as saved: after changing an offset, save the aligned videos and run Video pose again.";
}
// the camera calibration that applies to this recording: the last one that passed, recorded before it (any day)
function calText(c) {
  if (c && c.method === "self") {
    const ck = c.checks || {}, bad = Object.entries(ck).filter(([, v]) => v && v.ok === false).map(([k]) => k);
    return `Camera calibration used: self-calibration of this session from the participant's keypoints (${c.created}); `
      + `${c.metric ? "metric scale" : "no metric scale (angles valid, positions in arbitrary units)"}`
      + (bad.length ? ` — check failed: ${bad.join(", ")}.` : " — checks passed.") + " Details: Self-calibrate on the session in the list.";
  }
  if (!c) return "No camera calibration recorded before this recording, so no 3D angles: record one in the Camera calibration tab of the recorder (board in front of each camera, then flat on the floor).";
  const ck = c.checks || {}, rms = Object.entries(c.rms_px || {}).map(([k, v]) => `${k} ${v} px`).join(", ");
  const bad = [ck.lens_rms_ok === false && "lens error above 1 px", ck.placement_ok === false && "not every camera saw the board still on the floor",
    ck.scale_ok === false && "scale error above 1 %"].filter(Boolean);
  return `Camera calibration used: ${c.from_trial || "?"} (recorded ${c.recorded || c.created}); lens reprojection ${rms || "—"}; scale error ${c.scale_err_pct ?? "—"} %`
    + (bad.length ? ` — check failed: ${bad.join(", ")}.` : " — checks passed.");
}
async function posePoll(action) {
  const rel = D && D.meta.rel;
  if (!rel) return;
  for (;;) {
    const r = await (await fetch("/api/video/pose", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rel, action: action || "state" }) })).json().catch((e) => ({ ok: false, error: e.message }));
    action = null;
    if (!D || D.meta.rel !== rel) return;
    if (!r.ok) { progBar($("rvVidPoseBar"), false); $("rvVidPoseMsg").textContent = `Not made: ${r.error || "the server refused"}`; for (const b of ["rvVidPose", "rvVidCal", "rvVid3d"]) $(b).disabled = false; return; }
    const j = r.job, busy = j.state === "running" || j.state === "installing";
    $("rvVidPoseMsg").textContent = poseText(j);
    progBar($("rvVidPoseBar"), j.state === "installing" ? null : j.state === "running" ? j.pct || 0 : false);
    $("rvVidCalMsg").textContent = calText(j.calibration);
    for (const b of ["rvVidPose", "rvVidCal", "rvVid3d"]) $(b).disabled = busy;
    $("rvVidSkelL").classList.toggle("hidden", j.state !== "done");
    // 3D only: 2D saved, no 3D yet, and a calibration applies now
    $("rvVid3d").classList.toggle("hidden", !(j.state === "done" && j.calibration && !(j.pose3d && j.pose3d.cams)));
    if (j.state === "done") { loadPose(rel, j); loadP3d(rel, j); loadSk3(rel, j); return; }
    if (!busy) return;
    await new Promise((ok) => setTimeout(ok, 1000));
  }
}
async function loadPose(rel, j) {
  for (const x of VCS) {
    if (!j.cams[x.cam.name] || (x.pose && x.pose.created === j.created)) continue;
    const r = await (await fetch("/api/video/pose", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ rel, action: "data", cam: x.cam.name }) })).json().catch(() => ({ ok: false }));
    if (!D || D.meta.rel !== rel) return;
    if (r.ok) { r.created = j.created; x.pose = r; drawPose(x); }
  }
}
// ---- Video trunk angles vs IMU (markerless pose phase 2) ----
// Video: thorax from the shoulders, pelvis from the hips (pose3d_worker.py), referenced to the first REF_S of the
// trial. IMU: the top sensor of the brace (T1 / C7) as thorax and the bottom one (S2 / S1) as pelvis, segment angles
// in body axes from spine_cal.json, re-referenced here to their mean over the same REF_S so both start at 0.
// The difference of two Euler angle sets is only an approximation of the angle between the two orientations; it is
// shown to compare the two methods, not as a joint angle. RMSD over the samples where both exist; RMSD_FLAG = plan
// V9, a lab threshold without a source, not a pass mark.
const REF_S = 0.5, RMSD_FLAG = 11;
async function loadP3d(rel, j) {
  const p3 = j.pose3d || {};
  if (!p3.angles) { if (P3D) { P3D = null; buildTracks(); } return; }
  if (P3D && P3D.created === (j.pose3d_created || j.created) + p3.angles) return;
  const r = await (await fetch("/api/video/pose", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rel, action: "angles" }) })).json().catch(() => ({ ok: false }));
  if (!D || D.meta.rel !== rel || !r.ok) return;
  P3D = { t: r.t, cols: r.cols, info: r.pose3d, created: (j.pose3d_created || j.created) + p3.angles };
  P3D.imu = p3dImu();
  buildTracks();
}
function p3dImu() {
  if (!D.imu) return { why: "no IMU data in this recording" };
  const map = calState().map, names = Object.keys(D.imu.pods), segs = SENSOR_SEGS.filter((s) => names.includes(map[s]));
  if (segs.length < 2) return { why: "the brace's top and bottom sensors are not both in this recording" };
  const top = map[segs[0]], bot = map[segs[segs.length - 1]], c = D.cal;
  if (!c || !c.q0 || !c.q0[top] || !c.q0[bot] || !c.B) return { why: `no spine calibration (standing posture and body axes) for ${top} and ${bot} in this recording`, top, bot };
  const n = D.imu.t.length, out = { top, bot, thorax: [[], [], []], pelvis: [[], [], []], rel: [[], [], []] };
  for (let i = 0; i < n; i++) {
    const a = segment(D.imu.pods[top].q[i], c.q0[top], c.B), b = segment(D.imu.pods[bot].q[i], c.q0[bot], c.B);
    const ea = a ? eulerXYZ(a) : [NaN, NaN, NaN], eb = b ? eulerXYZ(b) : [NaN, NaN, NaN], er = a && b ? eulerXYZ(qmul(qconj(b), a)) : [NaN, NaN, NaN];
    for (let k = 0; k < 3; k++) { out.thorax[k].push(ea[k]); out.pelvis[k].push(eb[k]); out.rel[k].push(er[k]); }
  }
  // re-reference to the video's reference window
  const t = D.imu.t, w0 = P3D.t[0], ref = [];
  for (let i = 0; i < n; i++) if (t[i] >= w0 && t[i] <= w0 + REF_S) ref.push(i);
  for (const g of ["thorax", "pelvis", "rel"]) for (const y of out[g]) {
    const v = ref.map((i) => y[i]).filter(isFinite), m = v.length ? v.reduce((p, q) => p + q, 0) / v.length : NaN;
    for (let i = 0; i < n; i++) y[i] -= m;
  }
  // video on the IMU's time base (nearest frame; the video rate is the higher one)
  const vt = P3D.t, dt = (vt[vt.length - 1] - vt[0]) / Math.max(1, vt.length - 1);
  const col = { thorax: "thorax", pelvis: "pelvis", rel: "thorax_pelvis" }, comp = ["flex", "lat", "axial"];
  out.vid = {};
  for (const g of ["thorax", "pelvis", "rel"]) out.vid[g] = comp.map((k) => {
    const src = P3D.cols[`${col[g]}_${k}_deg`], y = new Array(n).fill(NaN);
    if (!src) return y;
    for (let i = 0; i < n; i++) { const j = Math.round((t[i] - vt[0]) / dt); if (j >= 0 && j < src.length && src[j] != null) y[i] = src[j]; }
    return y;
  });
  out.rmsd = {};
  for (const g of ["thorax", "pelvis", "rel"]) out.rmsd[g] = [0, 1, 2].map((k) => {
    let s = 0, m = 0;
    for (let i = 0; i < n; i++) { const d = out[g][k][i] - out.vid[g][k][i]; if (isFinite(d)) { s += d * d; m++; } }
    return m ? { v: Math.sqrt(s / m), n: m } : null;
  });
  return out;
}
const P3D_LAB = { rel: "Thorax–pelvis", thorax: "Thorax", pelvis: "Pelvis" }, P3D_COMP = ["Flexion", "Lateral bend", "Axial rotation"];
function buildP3d() {
  const card = $("rvP3dCard");
  card.classList.toggle("hidden", !P3D || emgOnly);
  if (!P3D || emgOnly) return;
  const im = P3D.imu, inf = P3D.info || {};
  $("rvP3dHint").textContent = `video: ${(inf.cams || []).join(", ")} · calibration ${inf.calibration_created || "?"}`
    + (im.top ? ` · IMU: ${im.top} (thorax), ${im.bot} (pelvis)` : "");
  const g = p3dSeg, k3 = [0, 1, 2];
  for (const k of k3) {
    const noVid = g === "pelvis" && k === 0;
    compareTrack($("rvP3dTracks"), P3D_COMP[k], noVid ? "video: not observable from the hip keypoints" : "IMU solid / video dashed",
      COLORS[k], im.why ? null : im[g][k], im.why || noVid ? null : im.vid[g][k]);
  }
  axisTrack($("rvP3dTracks"));
  const tb = $("rvP3dTable");
  if (im.why) { tb.innerHTML = ""; }
  else {
    tb.innerHTML = `<tr><th>RMSD video vs IMU</th>${P3D_COMP.map((c) => `<th>${c}</th>`).join("")}</tr>`
      + ["rel", "thorax", "pelvis"].map((s) => `<tr><td>${P3D_LAB[s]}</td>` + k3.map((k) => {
        const r = s === "pelvis" && k === 0 ? null : im.rmsd[s][k];
        return `<td${r && r.v > RMSD_FLAG ? ' class="bad"' : ""}>${r ? r.v.toFixed(1) + "°" : "—"}</td>`;
      }).join("") + "</tr>").join("");
  }
  $("rvP3dNote").textContent = (im.why ? `IMU angles not shown: ${im.why}. ` : "")
    + `Both start at 0: the video from its first ${REF_S} s (the keypoints' mean position), the IMU re-referenced to its mean over the same ${REF_S} s. `
    + `Thorax = shoulder line, pelvis = hip line; pelvic tilt cannot be seen from the hip keypoints. `
    + `RMSD above ${RMSD_FLAG}° is marked (plan V9, a lab threshold without a source). Video: ${inf.trunk_frames_3d_pct ?? "—"} % of the frames with shoulders and hips in 3D, `
    + `median reprojection error ${inf.trunk_reproj_px_median ?? "—"} px, ${inf.cutoff_hz ?? "—"} Hz low-pass.`;
}
function compareTrack(parent, label, sub, color, imu, vid) {
  const t = D.imu ? D.imu.t : [];
  return makeTrack(parent, label, sub, {
    draw(g, W, H) {
      if (!t.length) return;
      const i0 = Math.max(0, idxAt(t, view[0]) - 1), i1 = Math.min(t.length - 1, idxAt(t, view[1]) + 1);
      const ys = [imu, vid].filter(Boolean);
      let lo = Infinity, hi = -Infinity;
      for (const y of ys) for (let i = i0; i <= i1; i++) { const v = y[i]; if (isFinite(v)) { if (v < lo) lo = v; if (v > hi) hi = v; } }
      if (!isFinite(lo)) { lo = -1; hi = 1; }
      const mid = (lo + hi) / 2, half = Math.max(5, (hi - lo) / 2 * 1.1);
      lo = mid - half; hi = mid + half;
      zeroAndGrid(g, W, H, lo, hi, "°");
      const X = (tt) => ((tt - view[0]) / (view[1] - view[0])) * W, Y = (v) => H - 3 - ((v - lo) / (hi - lo)) * (H - 6);
      [[imu, []], [vid, [5, 4]]].forEach(([y, dash]) => {
        if (!y) return;
        g.save(); g.strokeStyle = css(color); g.lineWidth = 1.4; g.setLineDash(dash); g.beginPath();
        let pen = false;
        for (let i = i0; i <= i1; i++) {
          const v = y[i]; if (!isFinite(v)) { pen = false; continue; }
          if (pen) g.lineTo(X(t[i]), Y(v)); else { g.moveTo(X(t[i]), Y(v)); pen = true; }
        }
        g.stroke(); g.restore();
      });
    },
    value(tt) {
      const i = idxAt(t, tt), f = (y) => (y && isFinite(y[i]) ? y[i].toFixed(1) + "°" : "—");
      return `${f(imu)} / ${f(vid)}`;
    },
  });
}
$("rvVidPose").onclick = () => posePoll("start");
$("rvVidCal").onclick = () => posePoll("calibrate");
$("rvVid3d").onclick = () => posePoll("pose3d");
$("rvVidSkel").onchange = () => eachVid(drawPose);
// Halpe26 edges (pose_worker.KEYPOINTS order); the trunk (shoulders, hips, neck-to-hip line) is drawn in the accent colour
const POSE_EDGES = [[5, 7], [7, 9], [6, 8], [8, 10], [11, 13], [13, 15], [12, 14], [14, 16], [17, 18],
  [15, 20], [15, 22], [15, 24], [16, 21], [16, 23], [16, 25]];
const POSE_TRUNK = [[5, 6], [11, 12], [5, 11], [6, 12], [18, 19]];
const POSE_MIN_S = 0.3;                          // display only: points below this confidence are not drawn
function drawPose(x) {
  const c = x.pcv;
  if (!c) return;
  const W = c.clientWidth, H = c.clientHeight, dpr = window.devicePixelRatio || 1;
  if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr); }
  const g = c.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
  const p = x.pose;
  if (!p || !$("rvVidSkel").checked || x.err || x.msg.textContent) return;
  const k = Math.round((cur - p.t0_imu_s) * p.fps);
  const f = k >= 0 && k < p.frames ? p.kp[k] : null;
  if (!f) return;
  const vw = p.width || x.vid.videoWidth || 1920, vh = p.height || x.vid.videoHeight || 1080;
  const s = Math.min(W / vw, H / vh), ox = (W - vw * s) / 2, oy = (H - vh * s) / 2;
  const P = (i) => (f[3 * i + 2] >= POSE_MIN_S ? [ox + f[3 * i] * s, oy + f[3 * i + 1] * s] : null);
  const line = (edges, col, w) => {
    g.strokeStyle = col; g.lineWidth = w; g.lineCap = "round"; g.beginPath();
    for (const [a, b] of edges) { const A = P(a), B = P(b); if (A && B) { g.moveTo(A[0], A[1]); g.lineTo(B[0], B[1]); } }
    g.stroke();
  };
  line(POSE_EDGES, "rgba(255,255,255,.85)", 2);
  line(POSE_TRUNK, css("--accent"), 3);
  g.fillStyle = "#fff";
  for (let i = 0; i < 26; i++) { const A = P(i); if (A) { g.beginPath(); g.arc(A[0], A[1], 2.5, 0, 2 * Math.PI); g.fill(); } }
}
$("rvVidCam").onchange = () => selectCam($("rvVidCam").value, true);
function selectCam(name, remember) {
  VC = VCS.find((x) => x.cam.name === name) || VCS[0];
  if (remember) LS.set("vidCam", VC.cam.name);
  $("rvVidCam").value = VC.cam.name;
  eachVid((x) => x.el.classList.toggle("on", x === VC));
  const c = VC.cam, has = c.files.length > 0;
  $("rvVidOff").value = VC.off.toFixed(3);
  $("rvVidSrc").textContent = (VCS.length > 1 ? c.name + " offset: " : "Offset: ") + c.offset_src
    + (c.window_s ? `. Timestamp window: ${c.window_s[0].toFixed(3)} … ${c.window_s[1].toFixed(3)} s.` : ".")
    + " Tap an IMU in view of the cameras for a frame-exact offset, then match the tap here or with tools/gopro_sync.py.";
  for (const id of ["rvVidOff", "rvVidMinus", "rvVidPlus", "rvVidSave", "rvVidReset"]) $(id).disabled = !has;
}
function showChapter(x, i) {
  if (x.idx === i) return;
  x.idx = i; x.err = "";
  const f = x.cam.files[i];
  x.h264 = !!f.h264;                               // the H.264 copy when there is one (video/h264/)
  if (!f.h264 && f.codec === "hevc") {             // never hand the browser a HEVC file: wait for the H.264 copy
    x.err = "codec"; x.vid.removeAttribute("src"); x.vid.load();
    makeH264(x);
    return;
  }
  x.vid.src = f.h264 || f.url;
  x.vid.onloadedmetadata = () => {
    x.dur[i] = x.vid.duration;
    if (!x.vid.videoWidth) return noCodec(x);        // sound only: the browser has no decoder for the picture
    x.vid.playbackRate = speed;
    syncOne(x, true);
  };
  x.vid.onerror = () => noCodec(x, x.vid.error && x.vid.error.code !== 4 ? x.vid.error.message || "read error" : "");
}
function noCodec(x, why) {                         // e.g. HEVC (H.265) in a browser without HEVC decoding
  x.err = why || "codec";
  x.vid.pause();
  if (why) { x.msg.textContent = `The video could not be read: ${why}.`; return; }
  if (x.h264) {                                    // not even the H.264 copy plays
    x.msg.textContent = "This browser cannot play the video, not even its H.264 copy. The files are in the trial's video folder.";
    return;
  }
  makeH264(x);
}
// The camera's file is HEVC (or the browser cannot decode it): the server makes H.264 copies of the camera's chapters
// (video/h264/, ffmpeg), the tile shows the progress and plays the copies when they are ready.
async function makeH264(x) {
  if (x.conv) return;
  x.conv = true;
  const rel = D.meta.rel, names = x.cam.files.map((f) => f.file);
  const gone = () => !D || D.meta.rel !== rel || !VCS.includes(x);      // another recording was opened meanwhile
  x.msg.textContent = "The camera's video is HEVC. Making an H.264 copy for the player…";
  try {
    for (;;) {
      const r = await (await fetch("/api/video/h264", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rel, files: names }) })).json();
      if (gone()) return;
      if (!r.ok) throw new Error(r.error || "the server refused");
      const st = names.map((n) => r.files[n] || { state: "error", error: "no answer" });
      const bad = st.find((s) => s.state === "error");
      if (bad) throw new Error(bad.error);
      if (st.every((s) => s.state === "done")) {
        x.cam.files.forEach((f, i) => { f.h264 = st[i].url; });
        x.msg.textContent = "";
        x.idx = -1; x.err = "";
        showChapter(x, 0);
        return;
      }
      const pct = Math.round(st.reduce((a, s) => a + (s.state === "done" ? 100 : s.pct || 0), 0) / st.length);
      const inst = st.some((s) => s.state === "installing");
      x.msg.textContent = inst ? "The camera's video is HEVC. Installing the converter (ffmpeg), once…"
        : "The camera's video is HEVC. Making an H.264 copy for the player…";
      const pb = newProg(); x.msg.appendChild(pb); progBar(pb, inst ? null : pct);
      await new Promise((ok) => setTimeout(ok, 700));
    }
  } catch (e) {
    if (!gone()) x.msg.textContent = `The H.264 copy for the player could not be made: ${e.message}. `
      + "The camera's file is in the trial's video folder and plays in a desktop player.";
  } finally { x.conv = false; }
}
function vidTarget(x, t) {                       // IMU time -> [chapter, video time in it] or null outside the video
  let vt = t - x.off;
  if (vt < 0) return null;
  for (let i = 0; i < x.dur.length; i++) {
    const d = x.dur[i];
    if (d == null || vt < d) return [i, vt];
    vt -= d;
  }
  return null;
}
function syncVideo(force) { eachVid((x) => { syncOne(x, force); drawPose(x); }); }
function syncOne(x, force) {
  const vid = x.vid;
  if (!x.cam.files.length || x.err) return;
  const tg = vidTarget(x, cur);
  const total = x.dur.every((d) => d != null) ? x.dur.reduce((a, b) => a + b, 0) : null;
  if (!tg) {
    vid.pause();
    x.msg.textContent = cur < x.off ? "Before the video starts" : "After the video ends";
    x.time.textContent = total != null ? `video ends at IMU ${(x.off + total).toFixed(3)} s` : "—";
    return;
  }
  x.msg.textContent = "";
  if (tg[0] !== x.idx) { showChapter(x, tg[0]); return; }
  if (!(vid.readyState >= 1)) return;
  const vt = Math.min(tg[1], (vid.duration || tg[1]) - 1e-3);
  const all = x.dur.slice(0, tg[0]).reduce((a, b) => a + (b || 0), 0) + vt;
  x.time.textContent = `${x.cam.name} · ${all.toFixed(3)} s · frame ${Math.floor(all * x.fps + 1e-6)}` + (total ? ` / ${total.toFixed(1)} s` : "");
  if (playing) {
    vid.playbackRate = speed;
    if (vid.paused) vid.play().catch(() => {});
    if (Math.abs(vid.currentTime - vt) > 0.12) vid.currentTime = vt;
  } else {
    if (!vid.paused) vid.pause();
    if (force || Math.abs(vid.currentTime - vt) > 0.5 / x.fps) vid.currentTime = vt;
  }
}
function pauseVideos() { eachVid((x) => x.vid.pause()); syncVideo(true); }
function setOffset(v) { if (!VC) return; VC.off = v; $("rvVidOff").value = v.toFixed(3); syncOne(VC, true); }
$("rvVidOff").onchange = () => { const v = parseFloat($("rvVidOff").value); if (isFinite(v)) setOffset(v); };
$("rvVidMinus").onclick = () => VC && setOffset(VC.off - 1 / VC.fps);
$("rvVidPlus").onclick = () => VC && setOffset(VC.off + 1 / VC.fps);
async function postOffset(off) {
  const r = await (await fetch("/api/video/offset", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rel: D.meta.rel, cam: VC.cam.name, offset_s: off }) })).json().catch(() => ({ ok: false }));
  if (!r.ok) { toast(r.error || "Could not save the offset", true); return false; }
  return true;
}
$("rvVidSave").onclick = async () => { if (VC && await postOffset(VC.off)) { toast(`${VC.cam.name}: offset ${VC.off.toFixed(3)} s saved (video/sync.json)`); openRec(D.meta.rel); } };
$("rvVidReset").onclick = async () => { if (VC && await postOffset(null)) openRec(D.meta.rel); };
$("rvVidFetch").onclick = () => fetchVideo(D.meta.rel, $("rvVidFetch"));

// ---------------- spine replay ----------------
function updateSpine() {
  if (!D || !D.imu || emgOnly) { if (spine) spine.pose(null, null); return; }
  const cs = calState();
  const gate = !cs.live;
  $("rvStage").classList.toggle("uncal", gate);
  $("rvGate").classList.toggle("hidden", !gate);
  $("rvCalSrc").textContent = D.cal ? D.cal.source : "no calibration found";
  if (gate) {
    $("rvGateTitle").textContent = !cs.q0ok ? "No static calibration for this recording" : "No forward-bend axis in this recording";
    $("rvGateText").textContent = !cs.q0ok
      ? "Neither spine_cal.json nor calibration.json has neutral orientations for both IMUs, so the spine cannot be posed."
      : "The neutral posture is known, but the body's left–right axis was not saved: flexion, side bend and rotation would be mixed.";
    $("rvGateAnyway").classList.toggle("hidden", !cs.q0ok);
    if (spine) spine.pose(null, null);
    angleBox(null);
    return;
  }
  const i = idxAt(D.imu.t, cur), B = cs.B || [1, 0, 0, 0];
  if (spine) spine.setAxesFrame(D.cal.q0, cs.B);
  const segAt = (n, k) => (n && D.imu.pods[n] && D.cal.q0[n] ? segment(D.imu.pods[n].q[k], D.cal.q0[n], B) : null);
  const seg = (n) => segAt(n, i);
  const segQ = Object.fromEntries(SENSOR_SEGS.map((s) => [s, seg(cs.map[s])]));
  const a = segQ[UP], b = segQ[LO];
  // IMU trails: each sensor's path over the TRAIL_S seconds of the recording before the cursor (at most 120 poses)
  let hist = null;
  if (a && b && $("rvTrails").checked) {
    const i0 = idxAt(D.imu.t, cur - TRAIL_S), step = Math.max(1, Math.ceil((i - i0) / 120));
    hist = [];
    for (let k = i0; k < i; k += step) hist.push(Object.fromEntries(SENSOR_SEGS.map((s) => [s, segAt(cs.map[s], k)])));
  }
  if (spine) spine.pose(a && b ? segQ : null, 0.7, hist);
  angleBox(anglesAt(cs, i));
}
// key angles at frame i: joint matrix (each region's upper sensor relative to its lower one) + kyphosis / lordosis
function anglesAt(cs, i) {
  const qa = Object.fromEntries(Object.entries(D.imu.pods).map(([n, p]) => [n, p.q ? p.q[i] : null]));
  return spineAngles(ANGLES, qa, { q0: D.cal.q0, B: cs.B, align: D.cal.align }, cs.map);
}
const f1 = (v) => (v != null && isFinite(v) ? v.toFixed(1) + "°" : "—");
function angleBox(r) {
  const el = $("rvAngles"), J = ANGLES.joints || [];
  if (el.dataset.layout !== BRACE_KEY()) {
    el.dataset.layout = BRACE_KEY();
    el.innerHTML = `<table class="rv-jt"><thead><tr><th></th><th class="flex">Flexion</th><th class="lat">Lat. bend</th><th class="axi">Axial rot.</th></tr></thead><tbody>`
      + J.map((j) => `<tr data-k="${j.key}"><th>${j.label}<small>${j.up}–${j.lo}</small></th><td></td><td></td><td></td></tr>`).join("")
      + `</tbody></table><div class="rv-curves">`
      + [["kyph", "Kyphosis", ANGLES.kyphosis], ["lord", "Lordosis", ANGLES.lordosis]].map(([c, n, d]) =>
        `<div class="a ${c}"><b>—</b><small>${n}${d ? ` · ${d.up}–${d.lo}` : " · not defined for this layout"}</small></div>`).join("") + `</div>`;
  }
  for (const tr of el.querySelectorAll("tbody tr")) {
    const v = r && r.joints[tr.dataset.k];
    [...tr.querySelectorAll("td")].forEach((td, k) => { td.textContent = f1(v && v[k]); });
  }
  const tiles = el.querySelectorAll(".rv-curves .a");
  tiles[0].firstChild.textContent = f1(r && r.kyphosis);
  tiles[1].firstChild.textContent = f1(r && r.lordosis);
  for (const t of tiles) t.classList.toggle("delta", !!r && !r.absolute);
  $("rvAngCap").textContent = !r ? "Needs the still hold and forward bend (spine_cal.json) of this recording."
    : "Joint angles: upper sensor relative to lower, 0 in the still hold; flexion +forward, lateral bend +left, axial rotation +left. "
      + (r.absolute ? "Kyphosis / lordosis: sagittal angle between the two sensors' surfaces, standing curvature included (jig-aligned IMUs); + = kyphotic / lordotic."
        : "Kyphosis / lordosis shown as change from the still hold (Δ): this recording has no jig alignment, so the standing curvature is unknown.");
}
const BRACE_KEY = () => (ANGLES.joints || []).map((j) => j.key).join(",");
// all frames -> CSV in the browser's downloads
function anglesCsv() {
  if (!D || !D.imu) return;
  const cs = calState();
  if (!cs.live) { toast("No spine calibration for this recording: nothing to export", true); return; }
  const J = ANGLES.joints || [], ax = ["flex", "lat", "axial"];
  // curvature columns: kyphosis_deg / lordosis_deg (standing curvature included) or *_delta_deg (change from the still hold)
  const d = !(D.cal.align && cs.B) ? "_delta" : "";
  const head = ["t_s", "frame", ...J.flatMap((j) => ax.map((a) => `${j.key}_${j.up}_${j.lo}_${a}_deg`)), `kyphosis${d}_deg`, `lordosis${d}_deg`];
  const rows = [head.join(",")];
  for (let i = 0; i < D.imu.t.length; i++) {
    const r = anglesAt(cs, i);
    const v = (x) => (x != null && isFinite(x) ? x.toFixed(3) : "");
    rows.push([D.imu.t[i].toFixed(5), D.imu.frame[i], ...J.flatMap((j) => [0, 1, 2].map((k) => v(r.joints[j.key] && r.joints[j.key][k]))), v(r.kyphosis), v(r.lordosis)].join(","));
  }
  if (D.imu.step > 1) toast(`Long recording: the CSV has every ${D.imu.step}th frame (as shown on this page)`);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([rows.join("\n") + "\n"], { type: "text/csv" }));
  a.download = `${(D.meta.rel || "trial").split(/[\\/]/).pop()}_spine_angles.csv`;
  a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
$("rvAngCsv").onclick = anglesCsv;

// ---------------- playback ----------------
let lastTs = 0;
function play() {
  if (!D) return;
  if (cur >= full[1] - 1e-3) cur = full[0];
  playing = true; lastTs = performance.now(); $("rvPlay").innerHTML = `<i class="ic ic-pause" aria-hidden="true"></i>`; $("rvPlay").setAttribute("aria-label", "Pause"); $("rvPlay").classList.add("on");
  requestAnimationFrame(tick);
}
function pause() { playing = false; $("rvPlay").innerHTML = `<i class="ic ic-play" aria-hidden="true"></i>`; $("rvPlay").setAttribute("aria-label", "Play"); $("rvPlay").classList.remove("on"); pauseVideos(); }
function tick(ts) {
  if (!playing) return;
  cur += ((ts - lastTs) / 1000) * speed; lastTs = ts;
  if (cur >= full[1]) { cur = full[1]; pause(); }
  if (cur > view[1] || cur < view[0]) {         // keep the cursor in the window
    const w = view[1] - view[0];
    view = clampView([cur - w * 0.1, cur + w * 0.9]); drawAll();
  } else placeCursor();
  if (playing) requestAnimationFrame(tick);
}
function seek(t) { cur = Math.max(full[0], Math.min(full[1], t)); placeCursor(); drawOverview(); }
function update(redraw) { if (redraw) drawAll(); else placeCursor(); }

function clampView(v) {
  const span = Math.min(full[1] - full[0], Math.max(0.05, v[1] - v[0]));
  let a = v[0];
  a = Math.max(full[0], Math.min(full[1] - span, a));
  return [a, a + span];
}

// ---------------- interaction ----------------
function plotTime(ev, cv) {
  const r = cv.getBoundingClientRect();
  return view[0] + ((ev.clientX - r.left) / r.width) * (view[1] - view[0]);
}
$("rvPlots").addEventListener("wheel", (ev) => {
  const cv = ev.target.closest(".rv-cvwrap")?.querySelector("canvas"); if (!cv || !D) return;
  ev.preventDefault();
  const t = plotTime(ev, cv), f = Math.pow(1.0015, ev.deltaY);
  view = clampView([t - (t - view[0]) * f, t + (view[1] - t) * f]); drawAll();
}, { passive: false });
$("rvPlots").addEventListener("pointerdown", (ev) => {
  const wrap = ev.target.closest(".rv-cvwrap"); if (!wrap || !D || ev.button !== 0) return;
  const cv = wrap.querySelector("canvas"), x0 = ev.clientX, v0 = view.slice(), W = cv.getBoundingClientRect().width;
  let moved = false;
  wrap.setPointerCapture(ev.pointerId);
  const mv = (e) => {
    if (Math.abs(e.clientX - x0) > 3) moved = true;
    if (!moved) return;
    const dt = ((e.clientX - x0) / W) * (v0[1] - v0[0]);
    view = clampView([v0[0] - dt, v0[1] - dt]); drawAll();
  };
  const up = (e) => {
    wrap.removeEventListener("pointermove", mv); wrap.removeEventListener("pointerup", up);
    if (!moved) seek(plotTime(e, cv));
  };
  wrap.addEventListener("pointermove", mv); wrap.addEventListener("pointerup", up);
});
$("rvPlots").addEventListener("dblclick", (ev) => { if (ev.target.closest(".rv-cvwrap") && D) { view = full.slice(); drawAll(); } });
$("rvOverview").addEventListener("pointerdown", (ev) => {
  if (!D) return;
  const el = $("rvOverview"), r = el.getBoundingClientRect();
  const go = (e) => {
    const t = full[0] + ((e.clientX - r.left) / r.width) * (full[1] - full[0]);
    const w = view[1] - view[0];
    if (t < view[0] || t > view[1]) view = clampView([t - w / 2, t + w / 2]);
    seek(t); drawAll();
  };
  go(ev); el.setPointerCapture(ev.pointerId);
  el.onpointermove = (e) => { if (e.buttons) go(e); };
});
$("rvPlay").onclick = () => (playing ? pause() : play());
function seg(id, cur0, onSet) {
  const box = $(id);
  for (const b of box.querySelectorAll("button")) {
    b.classList.toggle("on", b.dataset.v === String(cur0));
    b.onclick = () => { for (const x of box.querySelectorAll("button")) x.classList.toggle("on", x === b); onSet(b.dataset.v); };
  }
}
seg("rvSpeed", 1, (v) => { speed = +v; eachVid((x) => { x.vid.playbackRate = speed; }); });
seg("rvImuMode", imuMode, (v) => { imuMode = v; LS.set("imuMode", v); if (D) buildTracks(); });
seg("rvEmgMode", emgMode, (v) => { emgMode = v; LS.set("emgMode", v); if (D) buildTracks(); });
seg("rvEmgScale", emgScale, (v) => { emgScale = v; LS.set("emgScale", v); if (D) buildTracks(); });
seg("rvP3dSeg", p3dSeg, (v) => { p3dSeg = v; LS.set("p3dSeg", v); if (D) buildTracks(); });
seg("rvView", "side", (v) => spine && spine.setView(v));
const TRAIL_S = 3;                               // seconds of path shown behind the cursor
$("rvTrails").checked = !!LS.get("trails", false);
$("rvTrails").onchange = () => { LS.set("trails", $("rvTrails").checked); updateSpine(); };
$("rvAxes").checked = !!LS.get("axes", true);
$("rvAxes").onchange = () => { LS.set("axes", $("rvAxes").checked); if (spine) spine.setAxes($("rvAxes").checked); };
$("rvGateAnyway").onclick = () => { anyway = true; derive(); buildTracks(); };
$("rvSearch").oninput = renderList;
$("rvShowCal").onchange = renderList;
$("rvOnlyTask").checked = !!LS.get("onlyTask", false);
$("rvOnlyTask").onchange = () => { LS.set("onlyTask", $("rvOnlyTask").checked); renderList(); };
$("rvOnlySel").onchange = renderList;
// step 2 open in another tab: a new date / participant there changes this list at once
window.addEventListener("storage", (e) => { if (e.key === "wl.date" || e.key === "wl.subject") { $("rvOnlySel").checked = true; renderList(); } });
$("rvRefresh").onclick = loadList;

document.addEventListener("keydown", (e) => {
  if (e.target.closest("input, select, textarea") || !D) return;
  const dt = D.imu && D.imu.t.length > 1 ? (D.imu.t[D.imu.t.length - 1] - D.imu.t[0]) / (D.imu.t.length - 1) : 0.01;
  if (e.code === "Space") { e.preventDefault(); playing ? pause() : play(); }
  else if (e.key === "ArrowRight") { e.preventDefault(); seek(cur + (e.shiftKey ? 1 : dt)); }
  else if (e.key === "ArrowLeft") { e.preventDefault(); seek(cur - (e.shiftKey ? 1 : dt)); }
  else if (e.key === "Home") { seek(full[0]); }
  else if (e.key === "End") { seek(full[1]); }
});
new ResizeObserver(() => D && drawAll()).observe($("rvPlots"));

// ---------------- start ----------------
spineReady = createSpine($("rvThree")).then((s) => { spine = s; s.setAxes($("rvAxes").checked); $("rvLoad3d").classList.add("hidden"); if (D) updateSpine(); })
  .catch((e) => { $("rvLoad3d").textContent = "3D view failed: " + e.message + (/webgl/i.test(e.message) ? ". The browser's graphics (GPU) process is off, usually after it crashed: restart the browser completely (Chrome: type chrome://restart in the address bar), then reload this page." : ""); });
try { TASKS = await (await fetch("/static/tasks.json", { cache: "no-store" })).json(); } catch { TASKS = []; }
await loadList();
watchBatch();
watchSync();
watchPoseAll();
// a link to one recording (?rel=) opens it even when it belongs to another participant (the list then shows all);
// the last recording opened is reopened only when it belongs to the selected session
const asked = new URLSearchParams(location.search).get("rel"), want = asked || LS.get("last", "");
const wantRec = want && SESS.find((s) => s.rel === want);
if (wantRec && asked && !ofSel(wantRec, selected())) { $("rvOnlySel").checked = false; renderList(); }
if (wantRec && $("rvOnlySel").checked && selected() && !ofSel(wantRec, selected())) { /* another participant's: leave closed */ }
else if (wantRec) openRec(want);

// ---------------- magnetometer comparison (mag_compare.json of a trial recorded with it on) ----------------
const MAG_COL = ["--c1", "--c2", "--c3", "--c4", "--c5", "--c6"];
async function loadMag(rel, my) {
  const card = $("rvMagCard");
  card.classList.add("hidden");
  let j;
  try { j = await (await fetch("/api/mag_compare?rel=" + encodeURIComponent(rel))).json(); } catch (e) { return; }
  if (my !== loadSeq || !j || !j.has) return;
  card.classList.remove("hidden");
  if (!j.result) { $("rvMagHint").textContent = j.error || "no result yet"; $("rvMagPairs").innerHTML = $("rvMagImus").innerHTML = ""; $("rvMagNote").textContent = ""; drawMag(null); return; }
  const R = j.result, f = (v, d = 1) => (v == null ? "—" : (+v).toFixed(d));
  const imus = Object.entries(R.imus);
  $("rvMagHint").textContent = `${imus.length} IMUs · ${imus.length ? f(imus[0][1].rate_hz, 0) : "?"} Hz · ${R.source.join(" + ")}`;
  $("rvMagPairs").innerHTML = `<tr><th>Pair</th><th title="Largest minus smallest disagreement during the trial">Disagreement range</th>` +
    `<th title="Root mean square about the first second">RMS</th><th title="Last second minus first second">End − start</th>` +
    `<th title="Change of the sensor-to-sensor orientation, first vs last second, game rotation vector">Return, game</th>` +
    `<th title="The same with the rotation vector (with magnetometer)">Return, magnetometer</th><th title="Both IMUs within ${R.still_deg}° of still in the first and the last second">Still at both ends</th></tr>` +
    R.pairs.map((p) => `<tr><td>${p.pair}</td><td>${f(p.range_deg)}°</td><td>${f(p.rms_deg)}°</td><td>${f(p.end_minus_start_deg)}°</td>` +
      `<td>${f(p.return.game_deg)}°</td><td>${f(p.return.rv_deg)}°</td><td>${p.return.still_start && p.return.still_end ? "yes" : "no"}</td></tr>`).join("");
  const low = (a) => (+a["0"] || 0) + (+a["1"] || 0);
  $("rvMagImus").innerHTML = `<tr><th>IMU</th><th title="Change of this IMU's own heading difference (magnetometer minus game) during the trial">Heading difference range</th>` +
    `<th>End − start</th><th title="Mean and range of the magnetic field strength at the sensor">Field µT</th>` +
    `<th title="Samples with magnetometer calibration status 0 or 1 (unreliable / low)">Low accuracy</th>` +
    `<th title="The BNO085's own heading accuracy estimate, median">Own estimate</th><th title="Largest tilt disagreement between the two quaternions (should be near 0)">Tilt mismatch</th></tr>` +
    imus.map(([n, v]) => `<tr><td>${n}</td><td>${f(v.range_deg)}°</td><td>${f(v.end_minus_start_deg)}°</td>` +
      `<td>${v.field_uT ? `${f(v.field_uT.mean, 0)} (${f(v.field_uT.min, 0)}–${f(v.field_uT.max, 0)})` : "—"}</td>` +
      `<td>${(100 * low(v.mag_accuracy) / Math.max(1, v.samples)).toFixed(0)}%</td><td>${v.rv_err_deg ? f(v.rv_err_deg.median) + "°" : "—"}</td>` +
      `<td>${f(v.tilt_mismatch_deg.max)}°</td></tr>`).join("");
  $("rvMagNote").textContent = `For scale, the BNO085 data sheet's nominal figures: rotation vector ${R.reference.rv_static_deg}° static / ` +
    `${R.reference.rv_dynamic_deg}° dynamic rotation error; game rotation vector heading drift ${R.reference.game_heading_drift_deg_per_min}°/min. ` +
    `Files in the trial folder: mag.csv, mag_compare.json.`;
  drawMag(R);
}
function drawMag(R) {
  const c = $("rvMagPlot"), dpr = Math.min(2, window.devicePixelRatio || 1), w = c.clientWidth, h = c.clientHeight;
  if (!w || !h) return;
  c.width = Math.round(w * dpr); c.height = Math.round(h * dpr);
  const g = c.getContext("2d"); g.scale(dpr, dpr); g.clearRect(0, 0, w, h);
  const css = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const S = R ? Object.entries(R.series.dd) : [];
  if (!S.length) return;
  let lo = -1, hi = 1, t1 = 1;
  for (const [, s] of S) { for (const v of s.deg) { lo = Math.min(lo, v); hi = Math.max(hi, v); } t1 = Math.max(t1, s.t[s.t.length - 1]); }
  const padL = 40, padB = 18, padT = 16, X = (t) => padL + (w - padL - 8) * t / t1, Y = (v) => padT + (h - padT - padB) * (hi - v) / (hi - lo);
  g.font = "11px ui-monospace, Consolas, monospace"; g.fillStyle = css("--text-3") || "#888"; g.strokeStyle = css("--border") || "#ccc"; g.lineWidth = 1;
  for (const v of [lo, 0, hi]) { g.beginPath(); g.moveTo(padL, Y(v)); g.lineTo(w - 8, Y(v)); g.stroke(); g.fillText(v.toFixed(1) + "°", 2, Y(v) + 4); }
  g.fillText("0 s", padL, h - 4); g.fillText(t1.toFixed(0) + " s", w - 40, h - 4);
  const fallback = ["#e4572e", "#17bebb", "#ffc914", "#76b041", "#7d5ba6", "#2e86ab"];
  S.forEach(([name, s], k) => {
    const col = css(MAG_COL[k % 6]) || fallback[k % 6];
    g.strokeStyle = col; g.lineWidth = 1.5; g.beginPath();
    s.t.forEach((t, i) => (i ? g.lineTo(X(t), Y(s.deg[i])) : g.moveTo(X(t), Y(s.deg[i])))); g.stroke();
    g.fillStyle = col; g.fillText(name, padL + 8 + k * 70, 11);
  });
}
window.addEventListener("resize", () => { if (!$("rvMagCard").classList.contains("hidden")) loadMag(LS.get("last", ""), loadSeq); });

// ---------------- Camera self-calibration of a session (server: selfcal_worker.py, 2026-12-12) ----------------
// User, 2026-12-12: "calibration-free multi-view 3D". The cameras' placement (and the lens when no board lens values
// exist) is found from the participant's own 2D keypoints in the session's trials; the result is used for every trial
// of that session only. Scale: arbitrary unless a measured length is entered (angles do not need it).
function selfcalGroupUi(box, head, date, subject) {
  const recs = SESS.filter((s) => s.date === date && s.subject_id === subject && s.rel && s.video && s.video.cams);
  if (!recs.length) return;
  const key = selfcKey(date, subject), st = SELFC[key];
  const b = document.createElement("button");
  b.className = "btn small ghost rv-sdall rv-selfcal";
  const cal = st && st.calibration;
  b.textContent = cal ? (cal.ok ? "Self-calibrated" : "Self-calibration ✗") : "Self-calibrate";
  b.title = "Camera self-calibration from the participant's keypoints (no board): cameras' placement, time offsets and, "
    + "without board lens values, the focal length; then 3D for every trial of this session";
  b.onclick = () => { if (selfcOpen.has(key)) selfcOpen.delete(key); else { selfcOpen.add(key); selfcFetch(date, subject); } renderList(); };
  head.appendChild(b);
  if (!selfcOpen.has(key)) return;
  box.appendChild(selfcPanel(date, subject, st));
}
async function selfcFetch(date, subject, body) {
  const key = selfcKey(date, subject);
  let r;
  try { r = await (await fetch("/api/video/selfcal", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ date, subject, ...(body || {}) }) })).json(); }
  catch (e) { r = { ok: false, error: e.message }; }
  if (!r.ok) { toast(r.error || "self-calibration: the server refused", true); return; }
  SELFC[key] = r;
  renderList();
  const busy = r.job && (r.job.state === "running" || r.job.state === "installing");
  if (busy && !SELFC[key].poll) {
    SELFC[key].poll = true;
    setTimeout(() => { if (SELFC[key]) SELFC[key].poll = false; selfcFetch(date, subject); }, 1200);
  }
  if (SELFC[key].wasBusy && !busy) { toast(r.job.error ? "Self-calibration failed: " + r.job.error : "Self-calibration finished", !!r.job.error); if (D) openRec(D.meta.rel); }
  SELFC[key].wasBusy = busy;
}
function selfcPanel(date, subject, st) {
  const el = document.createElement("div");
  el.className = "rv-sdsum rv-selfc";
  const line = (t, cls, parent) => { const d = document.createElement("div"); if (cls) d.className = cls; d.textContent = t; (parent || el).appendChild(d); return d; };
  const x = document.createElement("button"); x.className = "tx"; x.textContent = "×"; x.title = "Close";
  x.onclick = () => { selfcOpen.delete(selfcKey(date, subject)); renderList(); };
  el.appendChild(x);
  line("Camera self-calibration (no board)", "t");
  if (!st) { line("Loading…"); return el; }
  const job = st.job || {}, busy = job.state === "running" || job.state === "installing", cal = st.calibration;
  line(st.trials.length ? `Trials with the participant in view of ≥ 2 cameras: ${st.trials.join(", ")}` : "No trial of this session shows a person to two or more cameras yet (Video pose first, or nobody in view).", st.trials.length ? "" : "w");
  const lo = Object.entries(st.left_out || {});
  if (lo.length) line(`Left out: ${lo.map(([k, v]) => `${k} (${v})`).join("; ")}`, "w");
  // options
  const f = document.createElement("div"); f.className = "rv-selfc-opts";
  f.innerHTML = `<label title="Board lens values (focal length, distortion) are measured; without them the focal length is estimated from the participant (weakly determined, see the plan)">Lens
      <select data-k="lens"><option value="auto">board lens values when they exist</option><option value="self">estimate from the participant</option></select></label>
    <label title="Without a measured length the 3D has no metric scale: positions and lengths are in arbitrary units, angles are unaffected, no OpenSim file">Scale
      <select data-k="scale"><option value="none">none (arbitrary units)</option><option value="cams">distance between two camera lenses</option><option value="height">participant height (approximate)</option></select></label>
    <span class="sc-cams hidden"><select data-k="ca"></select>–<select data-k="cb"></select> <input data-k="m" type="number" step="0.001" min="0.1" class="mono" placeholder="m"> m</span>
    <span class="sc-h hidden"><input data-k="h" type="number" step="0.01" min="0.5" max="2.5" class="mono" placeholder="m"> m</span>
    <label title="Estimate the first radial distortion term per camera too (the Linear lens is rectified in the camera)"><input type="checkbox" data-k="k1"> k1</label>`;
  const q = (k) => f.querySelector(`[data-k="${k}"]`);
  const camNames = st.cams || [];                    // cameras with keypoints in the usable trials (server)
  for (const k of ["ca", "cb"]) q(k).innerHTML = camNames.map((n) => `<option>${n}</option>`).join("");
  if (camNames[1]) q("cb").value = camNames[1];
  const memo = SELFC[selfcKey(date, subject)].form || {};
  for (const [k, v] of Object.entries(memo)) { const i = q(k); if (i) { if (i.type === "checkbox") i.checked = v; else i.value = v; } }
  const sync = () => { f.querySelector(".sc-cams").classList.toggle("hidden", q("scale").value !== "cams"); f.querySelector(".sc-h").classList.toggle("hidden", q("scale").value !== "height"); };
  f.oninput = f.onchange = () => { const m = {}; for (const i of f.querySelectorAll("[data-k]")) m[i.dataset.k] = i.type === "checkbox" ? i.checked : i.value; SELFC[selfcKey(date, subject)].form = m; sync(); };
  sync();
  el.appendChild(f);
  const go = document.createElement("button");
  go.className = "btn small"; go.textContent = cal ? "Calibrate again" : "Self-calibrate";
  go.disabled = busy || !st.trials.length;
  go.onclick = () => {
    const opts = { lens: q("lens").value, refine_k1: q("k1").checked };
    if (q("scale").value === "cams") {
      const m = parseFloat(q("m").value);
      if (!(m > 0) || q("ca").value === q("cb").value) { toast("Enter the measured distance between two different cameras", true); return; }
      opts.scale = { kind: "camera_distance", cams: [q("ca").value, q("cb").value], m };
    } else if (q("scale").value === "height") {
      const h = parseFloat(q("h").value);
      if (!(h > 0.5)) { toast("Enter the participant's height in metres", true); return; }
      opts.scale = { kind: "height", m: h };
    }
    selfcFetch(date, subject, { action: "start", opts });
  };
  el.appendChild(go);
  if (busy) { line(job.step || "starting", "one"); const pb = newProg(); el.appendChild(pb); progBar(pb, job.pct == null ? null : job.pct); }
  else if (job.state === "error") line("Not made: " + job.error, "e");
  if (!cal) return el;
  // result
  line(`Saved ${cal.created} · from ${(cal.trials || []).join(", ")} · ${cal.ok ? "checks passed" : "a check FAILED"}`, cal.ok ? "t" : "e");
  const tb = document.createElement("table"); tb.className = "rv-magt rv-selfc-t";
  const ck = cal.checks || {};
  const CKN = { reprojection_median_px: "median reprojection (worst camera)", frames: "frames used", max_pair_angle_deg: "widest camera-pair angle", bone_cv_pct: "segment-length variability (shoulders, thighs)", focal_se_pct: "focal length standard error" };
  const CKU = { reprojection_median_px: "px", frames: "", max_pair_angle_deg: "°", bone_cv_pct: "%", focal_se_pct: "%" };
  // two columns only: the panel sits in the narrow recordings list
  tb.innerHTML = Object.entries(ck).map(([k, v]) =>
    `<tr><td style="text-align:left;font-family:inherit">${CKN[k] || k}</td><td class="${v.ok ? "ok" : "bad"}">${v.value ?? "—"} ${CKU[k] ?? ""} `
    + `<span class="lim">(${k === "frames" || k === "max_pair_angle_deg" ? "≥" : "≤"} ${v.limit})</span> ${v.ok ? "✓" : "✗"}</td></tr>`).join("");
  el.appendChild(tb);
  const rep = (cal.quality || {}).reprojection || {}, se = (cal.quality || {}).intrinsic_se || {};
  const cb = document.createElement("div"); cb.className = "rv-selfc-cams";
  for (const [n, c] of Object.entries(cal.cams || {})) {
    const r = rep[n] || {}, s = se[n] || {}, fpx = c.K ? c.K[0][0] : null, p = c.center || [];
    const d = document.createElement("div");
    d.innerHTML = `<b>${n}</b> reprojection ${r.median_px ?? "—"} px median, ${r.rmse_px ?? "—"} px RMSE · focal ${fpx ? fpx.toFixed(0) : "—"}`
      + `${s.focal_se_px != null ? " ± " + s.focal_se_px.toFixed(1) : ""} px · at ${p.map((v) => v.toFixed(2)).join(", ")}`;
    d.title = c.source || "";
    cb.appendChild(d);
  }
  const src = [...new Set(Object.values(cal.cams || {}).map((c) => c.source).filter(Boolean))];
  if (src.length) { const d = document.createElement("div"); d.className = "lim"; d.textContent = "Lens values: " + src.join("; "); cb.appendChild(d); }
  el.appendChild(cb);
  const sc = cal.scale || {};
  line(sc.metric ? `Scale: metric (${sc.label || "measured"}), positions in metres` : "Scale: arbitrary units (no measured length): angles are valid, positions and lengths are not in metres, no OpenSim file", sc.metric ? "" : "w");
  line(`Vertical and floor: ${(cal.world || {}).source || "—"}`, /ASSUMED/.test((cal.world || {}).source || "") ? "w" : "");
  const sy = ((cal.sync || {}).trials) || {};
  const offs = Object.entries(sy).map(([t, v]) => `${t}: ` + Object.entries(v).map(([c, o]) => `${c} ${(o.offset_s * 1000).toFixed(1)} ms`).join(", "));
  if (offs.length) line("Time offsets found (camera showed the body at t + offset; applied before 3D): " + offs.join(" · "));
  const use = document.createElement("label"); use.className = "rv-check";
  use.innerHTML = `<input type="checkbox" ${cal.use_for_session !== false ? "checked" : ""} ${cal.ok ? "" : "disabled"}> Use for the 3D of this session's trials (else the board calibration)`;
  use.querySelector("input").onchange = (e) => selfcFetch(date, subject, { action: "use", on: e.target.checked });
  el.appendChild(use);
  return el;
}

// ---------------- 3D skeleton and cameras of the open trial (pose3d.csv) ----------------
// Drag to turn, wheel to zoom. The skeleton follows the cursor; joints coloured by the mean 2D confidence of the
// cameras that made them (display only), cameras drawn as small pyramids looking along their optical axis.
async function loadSk3(rel, j) {
  const p3 = j.pose3d || {};
  $("rvSk3Card").classList.toggle("hidden", !p3.points);
  if (!p3.points) { SK3 = null; return; }
  const key = rel + (j.pose3d_created || j.created) + p3.points;
  if (SK3 && SK3.key === key) return;
  const r = await (await fetch("/api/video/pose", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ rel, action: "points3d", step: 4 }) })).json().catch(() => ({ ok: false }));
  if (!D || D.meta.rel !== rel || !r.ok) return;
  let meta = null;
  if (p3.meta) meta = await (await fetch(`/api/pose3d/file?rel=${encodeURIComponent(rel)}&name=${encodeURIComponent(p3.meta)}`)).json().catch(() => null);
  SK3 = { key, ...r, meta };
  // centre of the view: mean of the hips over the trial
  const hips = [];
  for (const f of r.X) for (const k of [11, 12]) if (f[k]) hips.push(f[k]);
  SK3.c = hips.length ? [0, 1, 2].map((d) => hips.reduce((a, p) => a + p[d], 0) / hips.length) : [0, 0, 0];
  const cams = Object.values(r.cams || {}).map((c) => c.center);
  SK3.r = Math.max(1, ...cams.map((p) => Math.hypot(p[0] - SK3.c[0], p[1] - SK3.c[1], p[2] - SK3.c[2])));
  const fl = (u, lab) => `<a href="/api/pose3d/file?rel=${encodeURIComponent(rel)}&name=${encodeURIComponent(u)}" download title="${u}">${lab}</a>`;
  const files = [[p3.points, "3D points CSV"], [p3.meta, "JSON"], [p3.angles, "trunk angles CSV"]].filter((x) => x[0]).map((x) => fl(...x));
  if (p3.trc && /\.trc$/.test(p3.trc)) files.push(fl(p3.trc, "OpenSim TRC"));
  $("rvSk3Files").innerHTML = "Export: " + files.join(" · ") + (p3.trc && !/\.trc$/.test(p3.trc) ? ` · TRC ${p3.trc}` : "");
  const m = meta || {};
  $("rvSk3Hint").textContent = `${p3.calibration_method === "self" ? "self-calibration" : "board calibration"} · ${p3.metric === false ? "arbitrary units" : "metres"} · cameras ${(p3.cams || []).join(", ")}`;
  const rp = Object.entries(m.reprojection || {}).map(([c, v]) => `${c} ${v ? v.median_px + " px" : "—"}`).join(", ");
  const kp = m.keypoints_3d_pct || {};
  const sync = (m.sync || {}).applied_s ? "; offsets applied " + Object.entries(m.sync.applied_s).map(([c, v]) => `${c} ${(v * 1000).toFixed(1)} ms`).join(", ")
    : (m.sync || {}).estimated_s ? "; offsets estimated (not applied) " + Object.entries(m.sync.estimated_s).map(([c, v]) => `${c} ${v == null ? "—" : (v * 1000).toFixed(1) + " ms"}`).join(", ") : "";
  $("rvSk3Note").textContent = `Reprojection median per camera: ${rp || "—"}; joints in 3D: ` +
    ["left_shoulder", "right_shoulder", "left_hip", "right_hip", "left_knee", "right_knee", "left_ankle", "right_ankle"].filter((k) => k in kp).map((k) => `${k.replace("_", " ")} ${kp[k]} %`).join(", ") + sync + ".";
  drawSk3();
}
function sk3Frame() {
  if (!SK3 || !SK3.t.length) return null;
  const t = SK3.t; let lo = 0, hi = t.length - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (t[m] <= cur) lo = m; else hi = m; }
  return Math.abs(t[hi] - cur) < Math.abs(t[lo] - cur) ? hi : lo;
}
function drawSk3() {
  const cv = $("rvSk3"); if (!cv || !SK3 || $("rvSk3Card").classList.contains("hidden")) return;
  const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
  if (cv.width !== W * dpr) { cv.width = W * dpr; cv.height = H * dpr; }
  const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
  const cs = getComputedStyle(document.body), col = (v, d) => cs.getPropertyValue(v).trim() || d;
  const { yaw, pitch, zoom } = sk3View, cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
  const s = zoom * Math.min(W, H) / (2.4 * SK3.r), c = SK3.c;
  const P = (p) => {                          // world (Z up) -> screen; turn about Z by yaw, tilt by pitch
    const x = p[0] - c[0], y = p[1] - c[1], z = p[2] - c[2];
    const xr = cy * x - sy * y, yr = sy * x + cy * y;
    return [W / 2 + s * xr, H / 2 - s * (cp * z - sp * yr), cp * yr + sp * z];
  };
  // floor grid around the origin (unit = 0.5 m when metric, else 0.5 units)
  g.strokeStyle = col("--border", "#444"); g.lineWidth = 1;
  const span = Math.ceil(SK3.r * 1.2 / 0.5) * 0.5;
  for (let v = -span; v <= span + 1e-9; v += 0.5) {
    for (const [a, b] of [[[v, -span, 0], [v, span, 0]], [[-span, v, 0], [span, v, 0]]]) {
      const pa = P(a), pb = P(b); g.beginPath(); g.moveTo(pa[0], pa[1]); g.lineTo(pb[0], pb[1]); g.stroke();
    }
  }
  // world axes at the origin
  const ax = [["X", [0.3, 0, 0], "#e5484d"], ["Y", [0, 0.3, 0], "#30a46c"], ["Z", [0, 0, 0.3], "#3e63dd"]], o = P([0, 0, 0]);
  g.lineWidth = 2; g.font = "11px sans-serif";
  for (const [n, v, k] of ax) { const p = P(v); g.strokeStyle = k; g.fillStyle = k; g.beginPath(); g.moveTo(o[0], o[1]); g.lineTo(p[0], p[1]); g.stroke(); g.fillText(n, p[0] + 3, p[1] - 3); }
  // cameras
  g.lineWidth = 1.5; g.strokeStyle = col("--text-2", "#aaa"); g.fillStyle = col("--text", "#ddd");
  for (const [n, cm] of Object.entries(SK3.cams || {})) {
    const C = cm.center, R = cm.R, sz = 0.25 * SK3.r / 4;
    const ray = (u, v) => [0, 1, 2].map((i) => C[i] + sz * (R[0][i] * u + R[1][i] * v + R[2][i] * 1.2));   // R rows = camera axes in world
    const pc = P(C), cor = [ray(-0.8, -0.45), ray(0.8, -0.45), ray(0.8, 0.45), ray(-0.8, 0.45)].map(P);
    g.beginPath();
    for (const q of cor) { g.moveTo(pc[0], pc[1]); g.lineTo(q[0], q[1]); }
    g.moveTo(cor[0][0], cor[0][1]); for (const q of [...cor.slice(1), cor[0]]) g.lineTo(q[0], q[1]);
    g.stroke(); g.fillText(n, pc[0] + 4, pc[1] - 4);
  }
  // skeleton at the cursor
  const i = sk3Frame(); if (i == null) return;
  const X = SK3.X[i], cf = SK3.conf[i] || [];
  g.lineWidth = 2.5;
  for (const [a, b] of [...POSE_EDGES, ...POSE_TRUNK]) {
    if (!X[a] || !X[b]) continue;
    const pa = P(X[a]), pb = P(X[b]);
    g.strokeStyle = POSE_TRUNK.some(([p, q]) => p === a && q === b) ? col("--accent", "#f80") : col("--text-2", "#aaa");
    g.beginPath(); g.moveTo(pa[0], pa[1]); g.lineTo(pb[0], pb[1]); g.stroke();
  }
  for (let k = 0; k < X.length; k++) {
    if (!X[k]) continue;
    const p = P(X[k]), q = cf[k] == null ? 0.5 : cf[k];
    g.fillStyle = q >= 0.7 ? col("--ok", "#3c3") : q >= 0.5 ? col("--warn", "#fa0") : col("--bad", "#e44");
    g.beginPath(); g.arc(p[0], p[1], 3.2, 0, 2 * Math.PI); g.fill();
  }
  $("rvSk3Time").textContent = `${(SK3.t[i] - full[0]).toFixed(2)} s`;
}
(function sk3Mouse() {
  const cv = $("rvSk3"); if (!cv) return;
  let drag = null;
  cv.onpointerdown = (e) => { drag = [e.clientX, e.clientY, sk3View.yaw, sk3View.pitch]; cv.setPointerCapture(e.pointerId); };
  cv.onpointermove = (e) => { if (!drag) return; sk3View.yaw = drag[2] + (e.clientX - drag[0]) * 0.01; sk3View.pitch = Math.max(-1.5, Math.min(1.5, drag[3] + (e.clientY - drag[1]) * 0.01)); drawSk3(); };
  cv.onpointerup = () => { drag = null; };
  cv.onwheel = (e) => { e.preventDefault(); sk3View.zoom = Math.max(0.3, Math.min(6, sk3View.zoom * (e.deltaY < 0 ? 1.12 : 1 / 1.12))); drawSk3(); };
})();
