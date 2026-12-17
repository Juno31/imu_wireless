// 2026-12-17. During acquisition the device strip, IMU angles and raw EMG must fit together.
// Start host/server.py with --sim --sim-delsys --sim-emg-sensors 6, then run
// node host/tests/task_monitor_check.js http://127.0.0.1:8766/  (requires Playwright).
const assert = require("node:assert/strict");
const { chromium } = require("playwright");

(async () => {
  const url = new URL(process.argv[2] || "http://127.0.0.1:8766/");
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
    page.setDefaultTimeout(12000);
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    const state = await (await page.request.get(new URL("/api/state", url).href)).json();
    assert.equal(state.info.fw, "sim_board", "Use the board simulator");
    assert.match(state.emg?.base?.firmware || "", /SIMULATED/, "Use the simulated Trigno base");
    assert.equal(state.state, "idle", "Use an idle simulator");
    await page.goto(new URL("#record", url).href, { waitUntil: "domcontentloaded" });
    const preview = page.locator("#btnEmgLive");
    await page.locator("body.rec-compact #stImu.ok").waitFor();
    try {
      if (!state.emg.monitor) await preview.click();
      await page.locator(".emgrow:nth-child(6) .emgscale:not(:empty)").waitFor();
      await page.evaluate(() => document.fonts.ready);
      assert(await page.locator('#emgViewSeg [data-v="raw"].on').isVisible());
      for (const width of [1280, 1024, 1856, 390]) {
        await page.setViewportSize({ width, height: width === 1856 ? 1160 : 720 });
        await page.waitForFunction(w => innerWidth === w, width);
        const layout = await page.evaluate(() => {
          const rect = (s) => document.querySelector(s).getBoundingClientRect();
          const rows = [...document.querySelectorAll("#pods .pod, #emgTraces .emgrow")];
          const bottom = rect("#transport").top;
          return {
            overflow: document.documentElement.scrollWidth - innerWidth,
            visible: rows.filter(r => r.clientHeight && r.clientWidth).length,
            angles: [...document.querySelectorAll(".pod .roll b, .pod .pitch b, .pod .yaw b")]
              .filter(e => e.textContent.endsWith("°") && e.clientWidth).length,
            fits: rows.every(r => r.getBoundingClientRect().bottom <= bottom),
            aligned: Math.abs(rect(".pod").top - rect(".emgrow").top) < 1
          };
        });
        assert.equal(layout.overflow, 0);
        assert.equal(layout.visible, 12);
        assert.equal(layout.angles, 18);
        if (width >= 1000) assert(layout.fits && layout.aligned, JSON.stringify(layout));
      }
      await page.setViewportSize({ width: 1366, height: 768 });
      await page.selectOption("#taskSel", "flexion");
      await page.click('#recordLayout [data-mode="full"]');
      assert(await page.locator('#taskGrid .on[data-task="flexion"]').isVisible());
      assert(await page.locator("#filesPanel").isVisible());
      await page.click('#recordLayout [data-mode="compact"]');
      await page.keyboard.press("2");
      await page.locator("#recordLog:popover-open").waitFor();
      await page.keyboard.press("Escape");
      await page.locator("#recordLog").waitFor({ state: "hidden" });
      await page.reload({ waitUntil: "domcontentloaded" });
      await page.locator('body.rec-compact #taskSel option[value="flexion"]').waitFor({ state: "attached" });
      assert.equal(await page.inputValue("#taskSel"), "flexion");
      assert.deepEqual(errors, []);
      console.log("PASS compact recording, six IMUs and six EMG channels, layout switch and event log");
    } finally {
      if (!state.emg.monitor && await page.locator("#btnEmgLive.on").isVisible()) await preview.click();
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
