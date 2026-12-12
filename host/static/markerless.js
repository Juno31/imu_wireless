// 3D markerless page (/markerless, step 7 after Data review; user, 2026-12-12: "make another tab for this separately
// after data review"). One session (date + participant) at a time:
//   1 camera self-calibration from the participant's keypoints (server: selfcal_worker.py via /api/video/selfcal),
//   2 the session's trials with their Video pose / 3D state (/api/video/pose), Pose all (/api/pose_batch),
//   3 one trial: the 3D skeleton with the cameras next to the aligned video of one camera, with the 2D keypoints
//     (green) and the 3D keypoints drawn back onto the image through that camera's calibration (red), and the exports.
// Display only: nothing here changes a recording (CLAUDE.md rule 4).
// Times: everything is on the IMU clock. The aligned video's frame k is at t0_imu_s + k / fps (video_aligned.py), the
// same as the 2D keypoints' row k. When the 3D was made with time offsets (pose3d_worker --sync, mvgeom.shift_track),
// 3D frame i used camera c's frame at t_i - offset_c, so camera c is shown at (3D time - offset_c).
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const post = async (url, body) => (await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) })).json();
  const LS = {
    get(k, d) { try { const v = localStorage.getItem("mk." + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem("mk." + k, JSON.stringify(v)); } catch { /* private mode */ } },
  };
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function toast(text, bad) {
    const el = document.createElement("div");
    el.className = "tst" + (bad ? " bad" : "");
    el.innerHTML = `<span class="ti">${bad ? "!" : '<i class="ic ic-check" aria-hidden="true"></i>'}</span><span class="tm"></span><span></span><button class="tx">×</button>`;
    el.querySelector(".tm").textContent = text;
    el.querySelector(".tx").onclick = () => el.remove();
    $("toasts").appendChild(el);
    setTimeout(() => el.remove(), bad ? 8000 : 4000);
  }
  // same bar as Review (review.js progBar): pct null = running without a known percentage, false = hide
  function progBar(el, pct, label) {
    if (!el) return;
    if (pct === false) { el.classList.add("hidden"); return; }
    if (!el.firstChild) el.innerHTML = `<div class="rv-prog-track"><i></i></div><span class="mono"></span>`;
    el.classList.remove("hidden");
    const ind = pct == null || !isFinite(pct), p = ind ? 0 : Math.max(0, Math.min(100, Math.round(pct)));
    el.classList.toggle("ind", ind);
    el.querySelector("i").style.width = ind ? "" : p + "%";
    el.querySelector("span").textContent = (label ? label + " · " : "") + (ind ? "…" : p + " %");
  }
  const newProg = () => { const d = document.createElement("div"); d.className = "rv-prog"; return d; };

  // Halpe26 edges (pose_worker.KEYPOINTS order), as review.js; the trunk in the accent colour
  const POSE_EDGES = [[5, 7], [7, 9], [6, 8], [8, 10], [11, 13], [13, 15], [12, 14], [14, 16], [17, 18],
    [15, 20], [15, 22], [15, 24], [16, 21], [16, 23], [16, 25]];
  const POSE_TRUNK = [[5, 6], [11, 12], [5, 11], [6, 12], [18, 19]];
  const POSE_MIN_S = 0.3;                        // display only: 2D points below this confidence are not drawn

  let SESS = [], SEL = LS.get("sel", null), TRIALS = [], SELFC = null, POSEB = null;
  let CALOPTS = [];                              // calibrations the session's trials can use (server: calibration_options)
  let V = null;                                  // the open trial: {rel, job, sk3, kp: {cam: data}, cam}
  let cur = 0, playing = false, rafT = 0;

  // ---------------- sessions ----------------
  async function loadList() {
    try { SESS = (await (await fetch("/api/sessions")).json()).sessions || []; } catch { SESS = []; toast("Server not reachable", true); }
    const g = new Map();
    for (const s of SESS) {
      if (!s.rel || !s.video || !s.video.cams) continue;
      const k = `${s.date}|${s.subject_id}`;
      if (!g.has(k)) g.set(k, { date: s.date, subject: s.subject_id, recs: [] });
      g.get(k).recs.push(s);
    }
    const groups = [...g.values()].sort((a, b) => (b.date + b.subject).localeCompare(a.date + a.subject));
    $("mkCount").textContent = groups.length ? `${groups.length}` : "";
    const box = $("mkSessions");
    box.innerHTML = groups.length ? "" : `<p class="cap">No recording with camera video yet.</p>`;
    for (const gr of groups) {
      const b = document.createElement("button");
      const key = `${gr.date}|${gr.subject}`;
      b.className = "rv-sess" + (SEL === key ? " on" : "");
      b.dataset.key = key;
      const posed = gr.recs.filter((s) => s.video.pose === "done").length;
      b.innerHTML = `<span class="who">${esc(gr.subject)}</span><span class="tag hint mono">${esc(gr.date)}</span>`
        + `<span class="meta">${gr.recs.length} recording${gr.recs.length > 1 ? "s" : ""} with video · ${posed} posed</span>`;
      b.onclick = () => openSession(key);
      box.appendChild(b);
    }
    if (SEL && groups.some((x) => `${x.date}|${x.subject}` === SEL)) openSession(SEL, true);
  }

  async function openSession(key, keepView) {
    const changed = SEL !== key;
    SEL = key; LS.set("sel", key);
    for (const b of $("mkSessions").querySelectorAll(".rv-sess")) b.classList.toggle("on", b.dataset.key === key);
    const [date, subject] = key.split("|");
    $("mkEmpty").classList.add("hidden"); $("mkBody").classList.remove("hidden");
    $("mkTitle").textContent = `${subject} · ${date}`;
    if (changed && !keepView) closeView();
    selfcFetch();
    await loadTrials();
    const last = LS.get("open", null);
    if (!V && last && TRIALS.some((t) => t.s.rel === last)) openTrial(last);
  }
  const selParts = () => { const [date, subject] = (SEL || "|").split("|"); return { date, subject }; };

  // ---------------- 1 camera self-calibration (same panel as before in Review, now wide) ----------------
  // User, 2026-12-12: "calibration-free multi-view 3D". The cameras' placement (and the lens when no board lens values
  // exist) is found from the participant's own 2D keypoints in the session's trials; it is used for that session only.
  async function selfcFetch(body) {
    const { date, subject } = selParts(), key = SEL;
    let r;
    try { r = await post("/api/video/selfcal", { date, subject, ...(body || {}) }); } catch (e) { r = { ok: false, error: e.message }; }
    if (SEL !== key) return;
    if (!r.ok) { toast(r.error || "self-calibration: the server refused", true); return; }
    const was = SELFC && SELFC.key === key && SELFC.busy, form = SELFC && SELFC.key === key ? SELFC.form : LS.get("form." + key, null);
    const busy = r.job && (r.job.state === "running" || r.job.state === "installing");
    SELFC = { ...r, key, busy, form };
    renderSelfc();
    if (busy) setTimeout(() => { if (SEL === key) selfcFetch(); }, 1200);
    if (was && !busy) {
      toast(r.job.error ? "Self-calibration failed: " + r.job.error : "Self-calibration finished", !!r.job.error);
      loadTrials();
    }
  }
  function renderSelfc() {
    const el = $("mkCal"), st = SELFC;
    el.innerHTML = "";
    el.className = "rv-selfc";
    const line = (t, cls) => { const d = document.createElement("div"); if (cls) d.className = cls; d.textContent = t; el.appendChild(d); return d; };
    if (!st) { line("Loading…"); return; }
    const job = st.job || {}, busy = st.busy, cal = st.calibration;
    $("mkCalHint").textContent = cal ? (cal.ok ? "checks passed" : "a check failed") : "not made yet";
    line(st.trials.length ? `Trials with the participant in view of ≥ 2 cameras: ${st.trials.join(", ")}` :
      "No trial of this session shows a person to two or more cameras yet (Video pose first, or nobody in view).", st.trials.length ? "" : "w");
    const lo = Object.entries(st.left_out || {});
    if (lo.length) line(`Left out: ${lo.map(([k, v]) => `${k} (${v})`).join("; ")}`, "w");
    const f = document.createElement("div"); f.className = "rv-selfc-opts";
    f.innerHTML = `<label title="Board lens values (focal length, distortion) are measured; without them the focal length is estimated from the participant (weakly determined when the participant does not walk through the area)">Lens
        <select data-k="lens"><option value="auto">board lens values when they exist</option><option value="self">estimate from the participant</option></select></label>
      <label title="Without a measured length the 3D has no metric scale: positions and lengths are in arbitrary units, angles are unaffected, no OpenSim file">Scale
        <select data-k="scale"><option value="none">none (arbitrary units)</option><option value="cams">distance between two camera lenses</option><option value="height">participant height (approximate)</option></select></label>
      <span class="sc-cams hidden"><select data-k="ca"></select>–<select data-k="cb"></select> <input data-k="m" type="number" step="0.001" min="0.1" class="mono" placeholder="m"> m</span>
      <span class="sc-h hidden"><input data-k="h" type="number" step="0.01" min="0.5" max="2.5" class="mono" placeholder="m"> m</span>
      <label title="Estimate the first radial distortion term per camera too (the Linear lens is rectified in the camera)"><input type="checkbox" data-k="k1"> k1</label>`;
    const q = (k) => f.querySelector(`[data-k="${k}"]`);
    const camNames = st.cams || [];
    for (const k of ["ca", "cb"]) q(k).innerHTML = camNames.map((n) => `<option>${esc(n)}</option>`).join("");
    if (camNames[1]) q("cb").value = camNames[1];
    for (const [k, v] of Object.entries(st.form || {})) { const i = q(k); if (i) { if (i.type === "checkbox") i.checked = v; else i.value = v; } }
    const sync = () => { f.querySelector(".sc-cams").classList.toggle("hidden", q("scale").value !== "cams"); f.querySelector(".sc-h").classList.toggle("hidden", q("scale").value !== "height"); };
    f.oninput = f.onchange = () => {
      const m = {}; for (const i of f.querySelectorAll("[data-k]")) m[i.dataset.k] = i.type === "checkbox" ? i.checked : i.value;
      st.form = m; LS.set("form." + st.key, m); sync();
    };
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
      selfcFetch({ action: "start", opts });
    };
    el.appendChild(go);
    if (busy) { line(job.step || "starting", "one"); const pb = newProg(); el.appendChild(pb); progBar(pb, job.pct == null ? null : job.pct); }
    else if (job.state === "error") line("Not made: " + job.error, "e");
    if (!cal) return;
    line(`Saved ${cal.created} · from ${(cal.trials || []).join(", ")} · ${cal.ok ? "checks passed" : "a check FAILED"}`, cal.ok ? "t" : "e");
    const grid = document.createElement("div"); grid.className = "mk-calgrid";
    const tb = document.createElement("table"); tb.className = "rv-magt rv-selfc-t";
    const ck = cal.checks || {};
    const CKN = { reprojection_median_px: "Median reprojection (worst camera)", frames: "Frames used", max_pair_angle_deg: "Widest camera-pair angle", bone_cv_pct: "Segment-length variability (shoulders, thighs)", focal_se_pct: "Focal length standard error" };
    const CKU = { reprojection_median_px: "px", frames: "", max_pair_angle_deg: "°", bone_cv_pct: "%", focal_se_pct: "%" };
    tb.innerHTML = `<tr><th>Check</th><th>Value</th><th>Limit</th><th></th></tr>` + Object.entries(ck).map(([k, v]) =>
      `<tr><td>${CKN[k] || esc(k)}</td><td class="${v.ok ? "ok" : "bad"}">${v.value ?? "—"} ${CKU[k] ?? ""}</td>`
      + `<td class="lim">${k === "frames" || k === "max_pair_angle_deg" ? "≥" : "≤"} ${v.limit} ${CKU[k] ?? ""}</td><td class="${v.ok ? "ok" : "bad"}">${v.ok ? "✓" : "✗"}</td></tr>`).join("");
    grid.appendChild(tb);
    const rep = (cal.quality || {}).reprojection || {}, se = (cal.quality || {}).intrinsic_se || {};
    const ct = document.createElement("table"); ct.className = "rv-magt rv-selfc-t";
    ct.innerHTML = `<tr><th>Camera</th><th>Reprojection median</th><th>RMSE</th><th>Focal</th><th>Position</th></tr>` + Object.entries(cal.cams || {}).map(([n, c]) => {
      const r = rep[n] || {}, s = se[n] || {}, fpx = c.K ? c.K[0][0] : null, p = c.center || [];
      return `<tr title="${esc(c.source || "")}"><td>${esc(n)}</td><td>${r.median_px ?? "—"} px</td><td>${r.rmse_px ?? "—"} px</td>`
        + `<td>${fpx ? fpx.toFixed(0) : "—"}${s.focal_se_px != null ? " ± " + s.focal_se_px.toFixed(1) : ""} px</td><td>${p.map((v) => v.toFixed(2)).join(", ")}</td></tr>`;
    }).join("");
    grid.appendChild(ct);
    el.appendChild(grid);
    const src = [...new Set(Object.values(cal.cams || {}).map((c) => c.source).filter(Boolean))];
    if (src.length) line("Lens values: " + src.join("; "), "lim");
    const sc = cal.scale || {};
    line(sc.metric ? `Scale: metric (${sc.label || "measured"}), positions in metres` : "Scale: arbitrary units (no measured length): angles are valid, positions and lengths are not in metres, no OpenSim file", sc.metric ? "" : "w");
    line(`Vertical and floor: ${(cal.world || {}).source || "—"}`, /ASSUMED/.test((cal.world || {}).source || "") ? "w" : "");
    const sy = ((cal.sync || {}).trials) || {};
    const offs = Object.entries(sy).map(([t, v]) => `${t}: ` + Object.entries(v).map(([c, o]) => `${c} ${(o.offset_s * 1000).toFixed(1)} ms`).join(", "));
    if (offs.length) line("Time offsets found (camera showed the body at t + offset; applied before 3D): " + offs.join(" · "));
    const use = document.createElement("label"); use.className = "rv-check";
    use.innerHTML = `<input type="checkbox" ${cal.use_for_session !== false ? "checked" : ""} ${cal.ok ? "" : "disabled"}> Use for the 3D of this session's trials (else the board calibration)`;
    if (!cal.ok) use.title = "Only a self-calibration that passed its checks is used; this one failed, so the board calibration applies";
    use.querySelector("input").onchange = (e) => selfcFetch({ action: "use", on: e.target.checked });
    el.appendChild(use);
    line("After a new calibration, make the 3D of each trial again (3D button below, or Pose all for the trials not done yet).", "lim");
  }

  // ---------------- 2 the session's trials ----------------
  async function loadTrials() {
    const key = SEL, { date, subject } = selParts();
    const recs = SESS.filter((s) => s.date === date && s.subject_id === subject && s.rel && s.video && s.video.cams)
      .sort((a, b) => String(a.rel).localeCompare(String(b.rel)));
    TRIALS = recs.map((s) => ({ s, job: null }));
    CALOPTS = [];
    if (recs.length) {
      try { const r = await post("/api/video/pose", { rel: recs[0].rel, action: "calibrations" }); if (r.ok) CALOPTS = r.options || []; } catch { /* picker shows Automatic only */ }
      if (SEL !== key) return;
    }
    renderTrials();
    for (const t of TRIALS) {
      try { const r = await post("/api/video/pose", { rel: t.s.rel, action: "state" }); if (r.ok) t.job = r.job; } catch { /* row shows — */ }
      if (SEL !== key) return;
      renderTrials();
    }
  }
  // ---- which camera calibration a trial uses (user, 2026-12-13: show it for each video, and let the operator pick
  // among the calibrations of this session & participant; the choice is saved next to the trial, the recording's
  // files stay as they are, and the 3D is made again with the 3D button) ----
  const calName = (c) => !c ? "none" : c.method === "self" ? `self-calibration · ${c.created || ""}`
    : `${c.from_trial || "?"} · ${(c.recorded || c.created || "").slice(5, 16)}`;
  const norm = (p) => { const out = []; for (const x of String(p || "").split("/")) { if (x === "..") out.pop(); else if (x && x !== ".") out.push(x); } return out.join("/"); };
  function calCell(t) {
    const j = t.job, td = document.createElement("td"); td.className = "mk-cal";
    const c = j && j.calibration;
    const sel = document.createElement("select"); sel.className = "mk-calsel";
    const auto = document.createElement("option"); auto.value = "";
    auto.textContent = c && c.chosen_by === "auto" && !c.choice_invalid ? `Auto · ${calName(c)}` : "Auto · last passing before the recording";
    sel.appendChild(auto);
    for (const o of CALOPTS) { const op = document.createElement("option"); op.value = o.file; op.textContent = calName(o.summary); sel.appendChild(op); }
    sel.value = c && c.chosen_by === "choice" ? c.file : "";
    const busy = j && (j.state === "running" || j.state === "installing");
    sel.disabled = !j || busy || (POSEB && POSEB.running);
    sel.title = "Camera calibration for this recording. Auto: the last one that passed its checks and was recorded before it (any date; the session's self-calibration when it is switched on). "
      + "Or pick one of this session & participant's calibrations. After a change, press 3D again.";
    sel.onchange = () => setCal(t, sel.value);
    td.appendChild(sel);
    const note = document.createElement("div"); note.className = "mk-calnote";
    const p3 = (j && j.pose3d) || {};
    if (c && c.choice_invalid) { note.textContent = "chosen calibration no longer passes: Auto applies"; note.classList.add("w"); }
    else if (p3.calibration && c && c.rel && norm(t.s.rel + "/" + p3.calibration) !== norm(t.s.rel + "/" + c.rel)) {
      note.textContent = "3D made with another calibration: press 3D again"; note.classList.add("w");
    } else if (!c && j) note.textContent = "no calibration applies";
    td.appendChild(note);
    return td;
  }
  async function setCal(t, file) {
    let r;
    try { r = await post("/api/video/pose", { rel: t.s.rel, action: "set_calibration", file }); } catch (e) { r = { ok: false, error: e.message }; }
    if (!r.ok) toast(r.error || "the server refused", true);
    else { t.job = r.job; toast(file ? "Calibration chosen for " + (t.s.trial || t.s.name) + ": press 3D again" : "Calibration back to Auto: press 3D again"); }
    renderTrials();
  }
  function trialRow(t) {
    const j = t.job, s = t.s;
    const busy = j && (j.state === "running" || j.state === "installing");
    let d2 = "—", d3 = "—";
    if (j) {
      if (busy) d2 = `${j.step || "running"} ${j.pct != null ? Math.round(j.pct) + " %" : ""}`;
      else if (j.state === "done") {
        const v = Object.values(j.cams || {}).map((c) => c.trunk_ok_pct).filter((x) => x != null);
        d2 = `${Object.keys(j.cams || {}).length} cams` + (v.length ? ` · trunk ${Math.min(...v).toFixed(0)} %` : "");
      } else if (j.state === "error") d2 = "error: " + (j.error || "");
      else d2 = "not made";
      const p3 = j.pose3d || {};
      if (p3.points) d3 = `${(p3.cams || []).length} cams · ${p3.calibration_method === "self" ? "self-cal" : "board"} · ${p3.metric === false ? "arb. units" : "m"} · ${p3.trunk_reproj_px_median ?? "—"} px`;
      else if (j.state === "done") d3 = j.calibration ? "not made" : "no calibration applies";
    }
    const tr = document.createElement("tr");
    if (V && V.rel === s.rel) tr.className = "on";
    tr.innerHTML = `<td>${esc(s.trial || s.name)}</td><td>${esc(s.task_name || s.task || "")}</td><td>${esc(d2)}</td><td class="mk-calslot"></td><td>${esc(d3)}</td><td class="mk-acts"></td>`;
    tr.querySelector(".mk-calslot").replaceWith(calCell(t));
    const acts = tr.querySelector(".mk-acts");
    const btn = (label, title, fn, dis) => { const b = document.createElement("button"); b.className = "btn small ghost"; b.textContent = label; b.title = title; b.disabled = !!dis; b.onclick = fn; acts.appendChild(b); return b; };
    const anyBusy = TRIALS.some((x) => x.job && (x.job.state === "running" || x.job.state === "installing")) || (POSEB && POSEB.running);
    btn(j && j.state === "done" ? "Pose again" : "Video pose", "2D keypoints of every aligned video (video/pose/), then 3D when a camera calibration applies", () => runTrial(t, "start"), anyBusy || !j);
    if (j && j.state === "done" && j.calibration) btn((j.pose3d || {}).points ? "3D again" : "3D", "3D keypoints and trunk angles from the saved 2D keypoints with the calibration that applies now", () => runTrial(t, "pose3d"), anyBusy);
    if (j && (j.pose3d || {}).points) btn("Open", "3D skeleton next to the video", () => openTrial(s.rel));
    return tr;
  }
  function renderTrials() {
    const tb = $("mkTrials");
    tb.innerHTML = `<tr><th>Trial</th><th>Task</th><th>2D keypoints</th><th>Camera calibration</th><th>3D</th><th></th></tr>`;
    for (const t of TRIALS) tb.appendChild(trialRow(t));
    const n3 = TRIALS.filter((t) => t.job && (t.job.pose3d || {}).points).length;
    $("mkTrialsHint").textContent = TRIALS.length ? `${TRIALS.length} with video · ${n3} with 3D` : "";
    const todo = TRIALS.filter((t) => t.s.video.pose === "pose" || t.s.video.pose === "pose3d").length;
    const b = $("mkPoseAll");
    if (POSEB && POSEB.running) { b.textContent = POSEB.cancel ? "Cancelling…" : `Cancel · pose ${POSEB.index || 1} / ${POSEB.n_todo}`; b.disabled = !!POSEB.cancel; }
    else { b.textContent = todo ? `Pose all · ${todo}` : "Pose all"; b.disabled = !todo; }
    b.title = todo ? `Video pose (and 3D where a calibration applies) for the ${todo} trials that need it, one after the other; done trials are skipped` : "Every trial with video is posed";
  }
  async function runTrial(t, action) {
    let r;
    try { r = await post("/api/video/pose", { rel: t.s.rel, action }); } catch (e) { r = { ok: false, error: e.message }; }
    if (!r.ok) { toast(r.error || "the server refused", true); return; }
    t.job = r.job; renderTrials();
    for (;;) {
      await new Promise((ok) => setTimeout(ok, 1000));
      try { r = await post("/api/video/pose", { rel: t.s.rel, action: "state" }); } catch { continue; }
      if (!r.ok) return;
      t.job = r.job; renderTrials();
      if (!(r.job.state === "running" || r.job.state === "installing")) break;
    }
    toast(t.job.state === "done" ? `${t.s.trial || t.s.name}: done` : `${t.s.trial || t.s.name}: ${t.job.error || t.job.state}`, t.job.state !== "done");
    if (V && V.rel === t.s.rel) { const rel = V.rel; closeView(); openTrial(rel); }
  }
  $("mkPoseAll").onclick = async () => {
    if (POSEB && POSEB.running) { $("mkPoseAll").disabled = true; try { await fetch("/api/pose_batch/cancel", { method: "POST" }); } catch { /* the poll shows it */ } return; }
    const { date, subject } = selParts();
    let j;
    try { j = await post("/api/pose_batch", { date, subject }); } catch { j = { ok: false, error: "server not reachable" }; }
    if (!j.ok) { toast(j.error || "Pose all could not start", true); return; }
    watchPoseAll();
  };
  async function watchPoseAll() {
    for (;;) {
      let st;
      try { st = await (await fetch("/api/state", { cache: "no-store" })).json(); } catch { await new Promise((r) => setTimeout(r, 1500)); continue; }
      const was = POSEB && POSEB.running;
      POSEB = st.pose_batch || null;
      const box = $("mkPoseAllBox");
      box.innerHTML = "";
      if (POSEB && POSEB.running) {
        const d = document.createElement("div"); d.className = "rv-sdsum";
        d.innerHTML = `<div class="t one"></div>`; d.firstChild.textContent = POSEB.step || "starting";
        const pb = newProg(); d.appendChild(pb); progBar(pb, POSEB.pct == null ? null : POSEB.pct);
        box.appendChild(d);
      }
      renderTrials();
      if (!POSEB || !POSEB.running) {
        if (was) { toast(POSEB && POSEB.cancel ? "Pose all cancelled" : "Pose all finished"); await loadList(); }
        return;
      }
      await new Promise((r) => setTimeout(r, 900));
    }
  }

  // ---------------- 3 one trial: 3D skeleton + video ----------------
  function closeView() {
    pause();
    V = null;
    $("mkView").classList.add("hidden");
    const v = $("mkVid"); v.removeAttribute("src"); v.load();
  }
  async function openTrial(rel) {
    const t = TRIALS.find((x) => x.s.rel === rel);
    if (!t || !t.job || !(t.job.pose3d || {}).points) return;
    pause();
    LS.set("open", rel);
    const j = t.job, p3 = j.pose3d;
    V = { rel, job: j, p3, kp: {}, cam: null };
    renderTrials();
    $("mkView").classList.remove("hidden");
    $("mkViewName").textContent = t.s.trial || t.s.name;
    $("mkViewHint").textContent = `${p3.calibration_method === "self" ? "self-calibration" : "board calibration"} · ${p3.metric === false ? "arbitrary units" : "metres"} · cameras ${(p3.cams || []).join(", ")}`;
    let r;
    try { r = await post("/api/video/pose", { rel, action: "points3d", step: 1 }); } catch (e) { r = { ok: false, error: e.message }; }
    if (!V || V.rel !== rel) return;
    if (!r.ok) { $("mkNote").textContent = "3D keypoints not loaded: " + (r.error || "the server refused"); return; }
    let meta = null;
    if (p3.meta) meta = await (await fetch(`/api/pose3d/file?rel=${encodeURIComponent(rel)}&name=${encodeURIComponent(p3.meta)}`)).json().catch(() => null);
    const hips = [];
    for (const f of r.X) for (const k of [11, 12]) if (f[k]) hips.push(f[k]);
    const c = hips.length ? [0, 1, 2].map((d) => hips.reduce((a, p) => a + p[d], 0) / hips.length) : [0, 0, 0];
    const cams = Object.values(r.cams || {}).map((x) => x.center);
    V.sk3 = { ...r, meta, c, r: Math.max(1, ...cams.map((p) => Math.hypot(p[0] - c[0], p[1] - c[1], p[2] - c[2]))) };
    V.offs = ((meta || {}).sync || {}).applied_s || {};
    V.t0 = r.t[0]; V.t1 = r.t[r.t.length - 1];
    cur = V.t0;
    // exports and notes
    const fl = (u, lab) => `<a href="/api/pose3d/file?rel=${encodeURIComponent(rel)}&name=${encodeURIComponent(u)}" download title="${esc(u)}">${lab}</a>`;
    const files = [[p3.points, "3D points CSV"], [p3.meta, "JSON"], [p3.angles, "trunk angles CSV"]].filter((x) => x[0]).map((x) => fl(...x));
    if (p3.trc && /\.trc$/.test(p3.trc)) files.push(fl(p3.trc, "OpenSim TRC"));
    $("mkFiles").innerHTML = "Export: " + files.join(" · ") + (p3.trc && !/\.trc$/.test(p3.trc) ? ` · TRC ${esc(p3.trc)}` : "");
    const m = meta || {}, kp = m.keypoints_3d_pct || {};
    const rp = Object.entries(m.reprojection || {}).map(([cn, v]) => `${cn} ${v ? v.median_px + " px" : "—"}`).join(", ");
    const sync = Object.keys(V.offs).length ? "; time offsets applied " + Object.entries(V.offs).map(([cn, v]) => `${cn} ${(v * 1000).toFixed(1)} ms`).join(", ") : "";
    $("mkNote").textContent = `Reprojection median per camera over the trial: ${rp || "—"}; joints in 3D: `
      + ["left_shoulder", "right_shoulder", "left_hip", "right_hip", "left_knee", "right_knee", "left_ankle", "right_ankle"].filter((k) => k in kp).map((k) => `${k.replace("_", " ")} ${kp[k]} %`).join(", ") + sync + ".";
    // cameras with an aligned video and 2D keypoints
    const names = (p3.cams || []).filter((n) => j.cams && j.cams[n]);
    const want = LS.get("cam", names[0]);
    $("mkCam").innerHTML = names.map((n) => `<option>${esc(n)}</option>`).join("");
    $("mkCam").value = names.includes(want) ? want : names[0];
    await setCam($("mkCam").value);
    drawAll();
  }
  async function setCam(cam) {
    if (!V || !cam) return;
    V.cam = cam; LS.set("cam", cam);
    const rel = V.rel, trial = rel.split("/").pop();
    const v = $("mkVid");
    $("mkVidMsg").classList.add("hidden");
    v.onerror = () => { const m = $("mkVidMsg"); m.textContent = `No playable aligned video for ${cam} (video/aligned/${trial}_${cam}_aligned.mp4: Sync session or Save aligned videos in Data review). The 3D view works without it.`; m.classList.remove("hidden"); };
    v.onloadeddata = () => { seekVideo(); drawOverlay(); };
    v.onseeked = () => drawOverlay();
    v.src = `/api/video?rel=${encodeURIComponent(rel)}&f=${encodeURIComponent(`aligned/${trial}_${cam}_aligned.mp4`)}`;
    if (!V.kp[cam]) {
      try { const r = await post("/api/video/pose", { rel, action: "data", cam }); if (r.ok && V && V.rel === rel) V.kp[cam] = r; } catch { /* no 2D overlay */ }
    }
    drawAll();
  }
  $("mkCam").onchange = (e) => setCam(e.target.value);
  for (const id of ["mk2d", "mk3d"]) { $(id).checked = LS.get(id, true); $(id).onchange = (e) => { LS.set(id, e.target.checked); drawOverlay(); }; }

  // camera time of the 3D time: camera c's frame at (t - offset_c)
  const camTime = (t) => t - ((V && V.offs[V.cam]) || 0);
  function seekVideo() {
    const v = $("mkVid"), k = V && V.kp[V.cam];
    if (!V || !v.src || v.readyState < 1) return;
    const t0 = k ? k.t0_imu_s : (V.job.t0_imu_s || 0);
    const want = Math.max(0, camTime(cur) - t0);
    if (Math.abs(v.currentTime - want) > 0.004) v.currentTime = want;
  }
  function frameOf(t) {
    const T = V.sk3.t; let lo = 0, hi = T.length - 1;
    while (hi - lo > 1) { const m = (lo + hi) >> 1; if (T[m] <= t) lo = m; else hi = m; }
    return Math.abs(T[hi] - t) < Math.abs(T[lo] - t) ? hi : lo;
  }

  // ---- 3D view (world Z up), as Review's former card ----
  let view = LS.get("view", { yaw: -0.6, pitch: 0.35, zoom: 1 });
  function drawSk3() {
    const cv = $("mkSk3"); if (!V || !V.sk3) return;
    const S = V.sk3, W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
    const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
    const cs = getComputedStyle(document.body), col = (v, d) => cs.getPropertyValue(v).trim() || d;
    const cy = Math.cos(view.yaw), sy = Math.sin(view.yaw), cp = Math.cos(view.pitch), sp = Math.sin(view.pitch);
    const s = view.zoom * Math.min(W, H) / (2.4 * S.r), c = S.c;
    const P = (p) => {
      const x = p[0] - c[0], y = p[1] - c[1], z = p[2] - c[2];
      const xr = cy * x - sy * y, yr = sy * x + cy * y;
      return [W / 2 + s * xr, H / 2 - s * (cp * z - sp * yr)];
    };
    g.strokeStyle = col("--border", "#444"); g.lineWidth = 1;
    const span = Math.ceil(S.r * 1.2 / 0.5) * 0.5;
    for (let v = -span; v <= span + 1e-9; v += 0.5) {
      for (const [a, b] of [[[v, -span, 0], [v, span, 0]], [[-span, v, 0], [span, v, 0]]]) {
        const pa = P(a), pb = P(b); g.beginPath(); g.moveTo(pa[0], pa[1]); g.lineTo(pb[0], pb[1]); g.stroke();
      }
    }
    const o = P([0, 0, 0]);
    g.lineWidth = 2; g.font = "11px sans-serif";
    for (const [n, v, k] of [["X", [0.3, 0, 0], "#e5484d"], ["Y", [0, 0.3, 0], "#30a46c"], ["Z", [0, 0, 0.3], "#3e63dd"]]) {
      const p = P(v); g.strokeStyle = k; g.fillStyle = k; g.beginPath(); g.moveTo(o[0], o[1]); g.lineTo(p[0], p[1]); g.stroke(); g.fillText(n, p[0] + 3, p[1] - 3);
    }
    for (const [n, cm] of Object.entries(S.cams || {})) {
      const C = cm.center, R = cm.R, sz = 0.25 * S.r / 4, on = n === V.cam;
      const ray = (u, v) => [0, 1, 2].map((i) => C[i] + sz * (R[0][i] * u + R[1][i] * v + R[2][i] * 1.2));
      const pc = P(C), cor = [ray(-0.8, -0.45), ray(0.8, -0.45), ray(0.8, 0.45), ray(-0.8, 0.45)].map(P);
      g.lineWidth = on ? 2.5 : 1.5; g.strokeStyle = on ? col("--accent", "#f80") : col("--text-2", "#aaa"); g.fillStyle = g.strokeStyle;
      g.beginPath();
      for (const q of cor) { g.moveTo(pc[0], pc[1]); g.lineTo(q[0], q[1]); }
      g.moveTo(cor[0][0], cor[0][1]); for (const q of [...cor.slice(1), cor[0]]) g.lineTo(q[0], q[1]);
      g.stroke(); g.fillText(n, pc[0] + 4, pc[1] - 4);
    }
    const i = frameOf(cur), X = S.X[i], cf = S.conf[i] || [];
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
  }
  (function sk3Mouse() {
    const cv = $("mkSk3");
    let drag = null;
    cv.onpointerdown = (e) => { drag = [e.clientX, e.clientY, view.yaw, view.pitch]; cv.setPointerCapture(e.pointerId); };
    cv.onpointermove = (e) => { if (!drag) return; view.yaw = drag[2] + (e.clientX - drag[0]) * 0.01; view.pitch = Math.max(-1.5, Math.min(1.5, drag[3] + (e.clientY - drag[1]) * 0.01)); drawSk3(); };
    cv.onpointerup = () => { drag = null; LS.set("view", view); };
    cv.onwheel = (e) => { e.preventDefault(); view.zoom = Math.max(0.3, Math.min(6, view.zoom * (e.deltaY < 0 ? 1.12 : 1 / 1.12))); LS.set("view", view); drawSk3(); };
    cv.ondblclick = () => { view = { yaw: -0.6, pitch: 0.35, zoom: 1 }; LS.set("view", view); drawSk3(); };
  })();

  // ---- the 3D keypoints drawn back onto the image: OpenCV model, x_cam = R X + t, dist = k1 k2 p1 p2 k3 (mvgeom.project)
  function project(X, cm) {
    const R = cm.R, t = cm.t, K = cm.K;
    if (!R || !t || !K) return null;
    const xc = [0, 1, 2].map((r) => R[r][0] * X[0] + R[r][1] * X[1] + R[r][2] * X[2] + t[r]);
    if (!(xc[2] > 1e-9)) return null;                  // behind the camera
    const x = xc[0] / xc[2], y = xc[1] / xc[2], d = cm.dist || [];
    const k1 = d[0] || 0, k2 = d[1] || 0, p1 = d[2] || 0, p2 = d[3] || 0, k3 = d[4] || 0, r2 = x * x + y * y;
    const rad = 1 + k1 * r2 + k2 * r2 * r2 + k3 * r2 * r2 * r2;
    const xd = x * rad + 2 * p1 * x * y + p2 * (r2 + 2 * x * x), yd = y * rad + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y;
    return [K[0][0] * xd + K[0][1] * yd + K[0][2], K[1][1] * yd + K[1][2]];
  }
  function drawOverlay() {
    const cv = $("mkOv"), v = $("mkVid");
    const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
    const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
    if (!V || !V.sk3 || !V.cam) return;
    const kp = V.kp[V.cam], cm = (V.sk3.cams || {})[V.cam] || {};
    const vw = (kp && kp.width) || (cm.size && cm.size[0]) || v.videoWidth || 1920, vh = (kp && kp.height) || (cm.size && cm.size[1]) || v.videoHeight || 1080;
    const s = Math.min(W / vw, H / vh), ox = (W - vw * s) / 2, oy = (H - vh * s) / 2;
    const S2 = (p) => [ox + p[0] * s, oy + p[1] * s];
    // the camera frame shown: from the video's own clock when playing, else from the cursor
    const tc = camTime(cur);
    let f2 = null, k2 = null;
    if (kp) { k2 = Math.round((tc - kp.t0_imu_s) * kp.fps); f2 = k2 >= 0 && k2 < kp.frames ? kp.kp[k2] : null; }
    const pts2 = f2 ? [...Array(26).keys()].map((i) => (f2[3 * i + 2] >= POSE_MIN_S ? [f2[3 * i], f2[3 * i + 1]] : null)) : [];
    const i3 = frameOf(cur), X = V.sk3.X[i3];
    const pts3 = X.map((p) => (p ? project(p, cm) : null));
    const drawSet = (pts, color, w, dash) => {
      g.save(); g.strokeStyle = color; g.fillStyle = color; g.lineWidth = w; g.setLineDash(dash);
      for (const [a, b] of [...POSE_EDGES, ...POSE_TRUNK]) {
        if (!pts[a] || !pts[b]) continue;
        const pa = S2(pts[a]), pb = S2(pts[b]); g.beginPath(); g.moveTo(pa[0], pa[1]); g.lineTo(pb[0], pb[1]); g.stroke();
      }
      for (const p of pts) { if (!p) continue; const q = S2(p); g.beginPath(); g.arc(q[0], q[1], 2.6, 0, 2 * Math.PI); g.fill(); }
      g.restore();
    };
    if ($("mk2d").checked && pts2.length) drawSet(pts2, "#2fd36b", 2, []);
    if ($("mk3d").checked) drawSet(pts3, "#ff4d4f", 1.6, [5, 3]);
    // distance between the two sets in this frame (image pixels): what "reprojection error" means, shown live
    const d = [];
    for (let i = 0; i < Math.min(pts2.length, pts3.length); i++) if (pts2[i] && pts3[i]) d.push(Math.hypot(pts2[i][0] - pts3[i][0], pts2[i][1] - pts3[i][1]));
    d.sort((a, b) => a - b);
    const med = d.length ? d[d.length >> 1] : null;
    V.frameMed = med;
    $("mkFrameNote").textContent = `${V.cam}: video frame ${k2 ?? "—"} · 3D frame ${i3}` + (med != null ? ` · 2D vs 3D drawn back: median ${med.toFixed(1)} px over ${d.length} joints in this frame` : " · no 2D keypoints in this frame")
      // pose3d_worker reports its reprojection for the unfiltered triangulation at the shifted (sub-frame) camera time;
      // what is drawn here is the low-pass filtered 3D of pose3d.csv against the nearest video frame, so it can be larger
      + " (filtered 3D against the nearest video frame; the trial's reprojection figure below is for the unfiltered 3D)";
  }

  function drawAll() {
    if (!V || !V.sk3) return;
    const span = Math.max(1e-6, V.t1 - V.t0);
    $("mkSeek").value = String(Math.round(1000 * (cur - V.t0) / span));
    $("mkTime").textContent = `${(cur - V.t0).toFixed(2)} s / ${span.toFixed(2)} s`;
    drawSk3();
    drawOverlay();
  }
  $("mkSeek").oninput = (e) => {
    if (!V || !V.sk3) return;
    cur = V.t0 + (V.t1 - V.t0) * (+e.target.value) / 1000;
    if (playing) pause();
    seekVideo(); drawAll();
  };
  // Play: the video drives the clock (its frames are what the user sees); without a playable video a timer does
  function play() {
    if (!V || !V.sk3) return;
    if (cur >= V.t1 - 1e-6) cur = V.t0;
    playing = true; $("mkPlay").textContent = "❚❚"; $("mkPlay").classList.add("on");
    const v = $("mkVid"), sp = +$("mkSpeed").value;
    const hasVid = !!v.src && v.readyState >= 2 && $("mkVidMsg").classList.contains("hidden");
    if (hasVid) { seekVideo(); v.playbackRate = sp; v.play().catch(() => { /* timer below */ }); }
    let last = performance.now();
    const step = (now) => {
      if (!playing) return;
      const k = V.kp[V.cam];
      if (hasVid && !v.paused) cur = v.currentTime + (k ? k.t0_imu_s : 0) + ((V.offs[V.cam]) || 0);
      else cur += (now - last) / 1000 * sp;
      last = now;
      if (cur >= V.t1) { cur = V.t1; drawAll(); pause(); return; }
      drawAll();
      rafT = requestAnimationFrame(step);
    };
    rafT = requestAnimationFrame(step);
  }
  function pause() {
    playing = false; cancelAnimationFrame(rafT);
    $("mkPlay").textContent = "▶"; $("mkPlay").classList.remove("on");
    const v = $("mkVid"); if (!v.paused) v.pause();
  }
  $("mkPlay").onclick = () => (playing ? pause() : play());
  $("mkSpeed").onchange = () => { $("mkVid").playbackRate = +$("mkSpeed").value; };
  document.addEventListener("keydown", (e) => {
    if (e.target.closest("input, select, textarea") || !V || !V.sk3) return;
    if (e.key === " ") { e.preventDefault(); playing ? pause() : play(); }
    else if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault(); pause();
      const k = V.kp[V.cam], dt = 1 / ((k && k.fps) || 119.88);
      cur = Math.max(V.t0, Math.min(V.t1, cur + (e.key === "ArrowRight" ? dt : -dt)));
      seekVideo(); drawAll();
    }
  });
  window.addEventListener("resize", drawAll);
  $("mkRefresh").onclick = loadList;

  window.MK = { get V() { return V; }, get cur() { return cur; } };   // for the browser check (tests read it)
  loadList();
  fetch("/api/state", { cache: "no-store" }).then((r) => r.json()).then((st) => { if (st.pose_batch && st.pose_batch.running) watchPoseAll(); }).catch(() => {});
})();
