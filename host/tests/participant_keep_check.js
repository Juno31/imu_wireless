// The participant chosen in step 2 stays chosen (static/app.js saveWho / storage listener). Run against a running
// server: node tests/participant_keep_check.js http://127.0.0.1:PORT/  (test_participant_keep.py starts one with --sim).
// User, 2026-12-14: "participant keep on changing to wrong one". Cause: every open GUI context (a second tab, the
// Settings frame in Review) wrote its own older participant to localStorage on every status update.
// Prints one line per check, exits 1 on a fail.
const { chromium } = require("playwright");
const U = process.argv[2] || "http://127.0.0.1:8766/";
let fails = 0;
const check = (id, what, ok, got = "") => { console.log(`${ok ? "PASS" : "FAIL"}  ${id}  ${what}${ok ? "" : "  -> " + got}`); if (!ok) fails++; };
const subj = (p) => p.evaluate(() => document.getElementById("subject").value);
const lsSubj = (p) => p.evaluate(() => JSON.parse(localStorage.getItem("wl.subject") || "null"));
(async () => {
  const b = await chromium.launch();
  try {
    const ctx = await b.newContext();
    const A = await ctx.newPage(); await A.goto(U + "#session"); await A.waitForTimeout(2500);
    const B = await ctx.newPage(); await B.goto(U + "#session"); await B.waitForTimeout(2500);  // an older open tab
    const R = await ctx.newPage(); await R.goto(U + "review"); await R.waitForTimeout(1500);
    await A.bringToFront();
    await A.fill("#pi_subject", "S998"); await A.press("#pi_subject", "Enter"); await A.waitForTimeout(5000);
    const ls = await lsSubj(A);
    check("P1", "wl.subject stays S998 for 5 s with a second tab and Review open", ls === "S998", ls);
    const bs = await subj(B);
    check("P3", "the other GUI tab takes over S998 without a reload", bs === "S998", bs);
    const rv = await lsSubj(R);                    // review.js selected() reads wl.subject for its "Only" filter
    check("P4", "Review reads S998 as step 2's participant", rv === "S998", rv);
    // Settings frame in Review (/?embed=settings): opened for 3 s, it must not bring back an older participant
    await R.evaluate(() => localStorage.setItem("wl.subject", JSON.stringify("S998")));
    await R.click("#btnSettings"); await R.waitForTimeout(3000);
    const ls2 = await lsSubj(R);
    check("P5", "the Settings frame in Review leaves wl.subject at S998", ls2 === "S998", ls2);
    await A.reload(); await A.waitForTimeout(2500);
    const as = await subj(A);
    check("P2", "a reload of the main tab shows S998", as === "S998", as);
    // the selected row in step 2's participants list is the chosen one
    const on = await A.evaluate(() => [...document.querySelectorAll("#ppList .pp-row.on")].map((r) => r.dataset.id).join(","));
    check("P6", "the participants list marks S998 (or no row when S998 has no row yet)", on === "S998" || on === "", on);
  } finally { await b.close(); }
  process.exit(fails ? 1 : 0);
})().catch((e) => { console.log("FAIL  run  " + e.message); process.exit(1); });
