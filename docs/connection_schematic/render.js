// Renders the GUI's step 1 "Connection check · live pin-out" drawing (host/static/connections.js) in the state where
// every part is connected, and saves it as a stand-alone SVG and a PNG for the README.
//
//   node docs/connection_schematic/render.js            (from the repository's top folder; needs Python + numpy,
//                                                         Node and Playwright with Chromium)
//
// How: starts host/server.py with the board, Trigno and GoPro simulators on a spare port and a temporary data folder,
// gives the six EMG sensors the lab's muscle names and runs the simulated GoPro WiFi setup, opens the GUI in headless
// Chromium, waits until the drawing says ALL CONNECTED, then copies the <svg> with every style resolved into
// attributes (no CSS classes or variables left) and the Geist fonts embedded, so it renders the same anywhere.
// The drawing code is the GUI's own; the script only changes four simulator-only details before each redraw (see
// normalise() below), so that the picture shows what the real system shows. Written 2026-12-11.
const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs"), path = require("path"), os = require("os"), http = require("http");

const ROOT = path.resolve(__dirname, "..", "..");
const OUT = __dirname;
const PORT = 8797;
const EMG_NAMES = { 1: "LES_R", 2: "LES_L", 3: "MF_R", 4: "MF_L", 5: "OB_R", 6: "OB_L" };   // the lab's montage (GUI, 2026-12-11)
const SSID = "lab WiFi";

function req(method, p, body) {
  return new Promise((res, rej) => {
    const data = body ? JSON.stringify(body) : null;
    const r = http.request({ host: "127.0.0.1", port: PORT, path: p, method,
      headers: data ? { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(data) } : {} }, (rs) => {
      let t = ""; rs.on("data", (c) => (t += c)); rs.on("end", () => res({ status: rs.statusCode, text: t }));
    });
    r.on("error", rej); if (data) r.write(data); r.end();
  });
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const data = fs.mkdtempSync(path.join(os.tmpdir(), "connsch-"));
  const py = process.env.PYTHON || (process.platform === "win32" ? "python" : "python3");
  const srv = spawn(py, ["host/server.py", "--sim", "--sim-delsys", "--sim-emg-sensors", "6", "--sim-gopro", "3",
    "--sim-gopro-wifi", "--no-browser", "--port", String(PORT), "--data", data], { cwd: ROOT, stdio: ["ignore", "pipe", "pipe"] });
  let log = ""; srv.stdout.on("data", (c) => (log += c)); srv.stderr.on("data", (c) => (log += c));
  let browser;
  try {
    for (let i = 0; ; i++) {                       // wait for the server
      try { if ((await req("GET", "/api/info")).status === 200) break; } catch (e) { /* not up yet */ }
      if (i > 60) throw new Error("server did not start:\n" + log);
      await sleep(500);
    }
    await req("POST", "/api/emg", { names: EMG_NAMES });
    const w = await req("POST", "/api/gopro/wifi", { action: "setup", ssid: SSID, password: "simwifi" });   // the password sim_gopro.SimBle expects
    if (w.status !== 200) throw new Error("GoPro WiFi setup: " + w.text);

    browser = await chromium.launch();
    const page = await browser.newPage({ viewport: { width: 1600, height: 1100 }, deviceScaleFactor: 1 });
    await page.goto(`http://127.0.0.1:${PORT}/#connect`);
    await page.waitForFunction(() => typeof window.connRender === "function");
    await page.evaluate(() => {
      // Simulator-only details, changed before the GUI draws (the status object is a copy; nothing is sent back):
      //  1. the simulated bridge reports mode "sim" (badge SIM); a real bridge on a router reports "sta" (badge WIFI);
      //  2. the simulated IMUs report at 111.1 Hz (sim_board.py); the board's frame rate is the expected 100 Hz;
      //  3. the simulator answers the IMU scan without an address (drawn "0x4A / 0x4B"); the IMUs are at 0x4A;
      //  4. the simulated cameras' addresses are local (127.0.0.1:port); they are left out of the copied drawing
      //     (the GUI shows the camera's address on the WiFi network there).
      const orig = window.connRender;
      window.connRender = function (status, helpers) {
        const s = JSON.parse(JSON.stringify(status));
        if (s.bridge && s.bridge.mode === "sim") s.bridge.mode = "sta";
        const E = s.expected_hz || 100;
        for (const p of s.pods || []) if (p.ok && p.hz != null) p.hz = E;
        const C = s.conn || s; const diag = (C.pod_diag = C.pod_diag || {});
        for (const p of s.pods || []) diag[p.name] = Object.assign({ state: "ok", t: C.now || 0 }, diag[p.name], { addr: "4A" });
        return orig.call(this, s, helpers);
      };
    });
    await page.waitForFunction(() => (document.getElementById("connPill") || {}).textContent === "ALL CONNECTED",
      null, { timeout: 60000 }).catch(async () => {
      throw new Error("drawing never said ALL CONNECTED: " + await page.evaluate(() => document.getElementById("connPill").textContent));
    });
    await page.waitForTimeout(3000);               // a few more status ticks: badges settled
    await page.mouse.move(0, 0);

    const fonts = {
      "Geist": fs.readFileSync(path.join(ROOT, "host/static/fonts/Geist-Variable.woff2")).toString("base64"),
      "Geist Mono": fs.readFileSync(path.join(ROOT, "host/static/fonts/GeistMono-Variable.woff2")).toString("base64"),
    };
    const res = await page.evaluate((fonts) => {
      const src = document.querySelector(".cx-svg");
      const clone = src.cloneNode(true);
      const PROPS = ["fill", "fill-opacity", "stroke", "stroke-width", "stroke-dasharray", "stroke-linecap", "stroke-linejoin",
        "stroke-opacity", "opacity", "font-family", "font-size", "font-weight", "letter-spacing", "text-anchor",
        "dominant-baseline", "visibility", "display"];
      const a = [src, ...src.querySelectorAll("*")], b = [clone, ...clone.querySelectorAll("*")];
      // what is not "ok" (checked by the caller): parts and wires with a state class other than st-ok
      const notOk = [...src.querySelectorAll("[data-k]")].filter((e) => /\bst-(?!ok\b)/.test(e.getAttribute("class") || ""))
        .map((e) => e.getAttribute("data-k") + ":" + e.getAttribute("class"));
      for (let i = 0; i < a.length; i++) {
        const cs = getComputedStyle(a[i]), e = b[i];
        if (i > 0) for (const p of PROPS) {
          let v = cs.getPropertyValue(p);
          if (p === "display" && v !== "none") continue;
          if (p === "visibility" && v !== "hidden") continue;
          if (p === "font-family") v = v.replace(/"/g, "'");
          e.setAttribute(p, v);
        }
        const st = cs.getPropertyValue("filter");
        if (i > 0 && st && st !== "none") e.setAttribute("filter", "none");
        for (const at of [...e.attributes]) if (at.name === "class" || at.name === "style" || at.name.startsWith("data-")
          || at.name.startsWith("on") || at.name === "tabindex" || at.name === "role") e.removeAttribute(at.name);
        if (e.tagName === "title") e.remove();
        else if (e.tagName === "text" && /^127\.0\.0\.1:\d+ · /.test(e.textContent)) e.textContent = e.textContent.replace(/^127\.0\.0\.1:\d+ · /, "");
      }
      const vb = src.viewBox.baseVal;
      let bg = "", n = src;
      while (n && (!bg || bg === "rgba(0, 0, 0, 0)")) { bg = getComputedStyle(n).backgroundColor; n = n.parentElement; }
      const NS = "http://www.w3.org/2000/svg";
      clone.setAttribute("xmlns", NS);
      clone.setAttribute("width", vb.width); clone.setAttribute("height", vb.height);
      clone.setAttribute("font-family", getComputedStyle(src).fontFamily.replace(/"/g, "'"));
      const style = document.createElementNS(NS, "style");
      style.textContent = Object.entries(fonts).map(([f, b64]) => `@font-face{font-family:'${f}';font-weight:100 900;` +
        `src:url(data:font/woff2;base64,${b64}) format('woff2');}`).join("");
      const rect = document.createElementNS(NS, "rect");
      for (const [k, v] of Object.entries({ x: vb.x, y: vb.y, width: vb.width, height: vb.height, fill: bg })) rect.setAttribute(k, v);
      clone.insertBefore(rect, clone.firstChild); clone.insertBefore(style, clone.firstChild);
      const badges = [...src.querySelectorAll(".cx-badge")].map((e) => e.textContent);
      const texts = [...src.querySelectorAll("text")].map((e) => e.textContent);
      return { svg: new XMLSerializer().serializeToString(clone), notOk, badges, texts, w: vb.width, h: vb.height,
        pill: document.getElementById("connPill").textContent };
    }, fonts);
    await page.locator(".cx-svg").screenshot({ path: path.join(os.tmpdir(), "connsch-live.png") });

    // pass criteria (docs/connection_schematic/README part of the PR): all connected, all parts present
    const fail = [];
    if (res.pill !== "ALL CONNECTED") fail.push("pill: " + res.pill);
    if (res.notOk.length) fail.push("not ok: " + res.notOk.join(", "));
    const bad = res.badges.filter((t) => /OFFLINE|NOT |NO |SIM|—|LOST|DROPS|EXCLUDED|OFF\b/.test(t));
    if (bad.length) fail.push("badges: " + bad.join(", "));
    const has = (re, n) => { const k = res.texts.filter((t) => re.test(t)).length; if (k !== n) fail.push(`${re}: ${k}, want ${n}`); };
    has(/^IMU\d · (T1|T7|T12|L3|L5|S2)$/, 6);
    has(/^\d · (LES|MF|OB)_[RL]$/, 6);
    has(/^cam\d$/, 3);
    const svg = '<?xml version="1.0" encoding="UTF-8"?>\n' + res.svg + "\n";
    if (/var\(--|class=|url\((?!data:)|href=|https?:\/\/(?!www\.w3\.org)|127\.0\.0\.1/.test(svg)) fail.push("SVG not stand-alone");
    if (fail.length) throw new Error("check failed:\n  " + fail.join("\n  "));
    fs.writeFileSync(path.join(OUT, "connection_schematic.svg"), svg);

    // PNG: the stand-alone SVG drawn as an <img> (as GitHub shows it) at 2x
    const p2 = await browser.newPage({ viewport: { width: res.w, height: res.h }, deviceScaleFactor: 2 });
    await p2.setContent(`<html><body style="margin:0"><img id="i" src="data:image/svg+xml;base64,${Buffer.from(svg).toString("base64")}"></body></html>`);
    await p2.waitForFunction(() => document.getElementById("i").complete);
    await p2.waitForTimeout(500);
    await p2.locator("#i").screenshot({ path: path.join(OUT, "connection_schematic.png") });
    console.log(`ok: ${res.w}x${res.h}, ${res.badges.length} badges, svg ${(svg.length / 1024).toFixed(0)} KB`);
  } finally {
    if (browser) await browser.close();
    srv.kill();
    fs.rmSync(data, { recursive: true, force: true });
  }
})().catch((e) => { console.error(e.message || e); process.exit(1); });
