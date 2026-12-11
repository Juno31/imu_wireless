// Settings drawer on a page other than the main one (review.html). 2026-12-11, user: "make sidebar setting available
// in data review tab too". The drawer's markup and code stay in index.html / app.js only: this file loads the main
// page as /?embed=settings in a full-window frame, where app.js shows nothing but the drawer (settingsframe.css). So
// a card added to the drawer later appears here without a second copy, and settings save through the same API calls.
// The frame runs app.js like one more open tab of the GUI (one shared stream, stream.js), and only while the drawer
// is open: it is removed after the drawer has slid out, so nothing of the main page keeps running behind Review.
// Messages (same origin only): frame -> host {imuwl: "settings", ev: "ready" | "closed" | "go", href}
//                              host -> frame {imuwl: "settings", cmd: "open" | "close"}
(function () {
  "use strict";
  const SLIDE_MS = 250;                            // the drawer's slide (app.css .drawer transition .2 s) plus a little
  const btn = document.getElementById("btnSettings");
  let frame = null, state = "closed";              // closed | loading | open | closing
  const post = (cmd) => frame && frame.contentWindow && frame.contentWindow.postMessage({ imuwl: "settings", cmd }, location.origin);

  function open() {
    if (state === "open" || state === "loading") return;
    if (state === "closing") { state = "open"; post("open"); return; }
    state = "loading";
    if (btn) btn.setAttribute("aria-expanded", "true");
    frame = document.createElement("iframe");
    frame.className = "settingsframe";
    frame.title = "Settings";
    frame.src = "/?embed=settings";
    document.body.appendChild(frame);
  }
  function close() {
    if (state === "loading") { remove(); return; }
    if (state === "open") post("close");           // the frame answers "closed" once the drawer starts to slide out
  }
  function remove() {
    if (frame) frame.remove();
    frame = null; state = "closed";
    if (btn) { btn.setAttribute("aria-expanded", "false"); btn.focus({ preventScroll: true }); }
  }
  window.addEventListener("message", (e) => {
    const m = e.data;
    if (e.origin !== location.origin || !m || m.imuwl !== "settings" || !frame || e.source !== frame.contentWindow) return;
    if (m.ev === "ready") {
      frame.classList.add("on");
      frame.focus();
      if (state === "loading") { state = "open"; post("open"); }
    } else if (m.ev === "closed") {
      state = "closing";
      setTimeout(() => { if (state === "closing") remove(); }, SLIDE_MS);
    } else if (m.ev === "go" && typeof m.href === "string") {
      location.href = m.href.startsWith("#") ? "/" + m.href : m.href;   // e.g. "Connection check ›" = step 1 of the main page
    }
  });
  if (btn) btn.addEventListener("click", () => (state === "open" || state === "loading" ? close() : open()));
  // S opens the drawer (as on the main page). While it is open the keys go to the frame, which closes on S / Esc.
  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.altKey || e.metaKey || e.target.closest("input, select, textarea, [contenteditable]")) return;
    if (e.key === "s" || e.key === "S") { e.preventDefault(); state === "open" || state === "loading" ? close() : open(); }
    else if (e.key === "Escape" && state !== "closed") close();
  });
  window.SettingsFrame = { open, close, get state() { return state; } };
})();
