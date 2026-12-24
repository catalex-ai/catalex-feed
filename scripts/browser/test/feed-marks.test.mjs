// The feed page end to end, with a mocked API: generating -> ready -> read marks, the "Research ready"
// toast opening its card, and a flip job running elsewhere picked up from /api/jobs on load.
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";
const require = createRequire(import.meta.url);
const { chromium } = require("playwright-core");
const DIR = fileURLToPath(new URL("../../../app/feed/", import.meta.url));
const ORIGIN = "http://feed.test";
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".webmanifest": "application/manifest+json" };
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=", "base64");
const DAY = "2026-11-28";
const H1 = "2026-11-28T10:00:00+00:00";
const sleep = ms => new Promise(r => setTimeout(r, ms));

function cardsFor(state) {
  const filler = i => ({ id: `f${i}`, headline: `Filler ${i}`, shot_url: `/shots/${DAY}/f.png`, platforms: ["x"], back_md: "**What happened**\nOld news.",
    research_history: [{ at: H1 }], seen: true, meta: { day: DAY }, related: [] });
  return [
    { id: "t1", headline: "Card one", shot_url: `/shots/${DAY}/a.png`, platforms: ["x"], back_md: state.t1 || null,
      research_history: state.t1 ? [{ at: state.t1At }] : [], meta: { day: DAY }, related: [] },
    ...[1, 2, 3, 4].map(filler),
    { id: "t2", headline: "Card two", shot_url: `/shots/${DAY}/b.png`, platforms: ["x"], back_md: null, research_history: [], seen: true, meta: { day: DAY }, related: [] },
  ];
}

let browser;
before(async () => {
  try { browser = await chromium.launch({ channel: "chrome", headless: true }); }
  catch { browser = await chromium.launch({ headless: true }); }
});
after(async () => { await browser?.close(); });

async function openPage(state) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 700 }, isMobile: true, hasTouch: true, serviceWorkers: "block" });
  await ctx.addInitScript(() => {
    localStorage.setItem("feed.token", "tok");
    localStorage.setItem("feed.profile", JSON.stringify({ slug: "robin", name: "Robin", color: "#3E8E86" }));
  });
  const page = await ctx.newPage();
  const errors = []; page.on("pageerror", e => errors.push(e.message));
  await page.route(`${ORIGIN}/**`, async route => {
    const u = new URL(route.request().url());
    if (u.pathname.startsWith("/shots/")) return route.fulfill({ body: PNG, contentType: "image/png" });
    if (u.pathname === "/api/cards") return route.fulfill({ json: u.searchParams.get("c") === "feed" ? cardsFor(state) : [] });
    if (u.pathname === "/api/jobs") return route.fulfill({ json: Object.values(state.jobs).filter(j => j.status === "running") });
    if (u.pathname === "/api/job" && route.request().method() === "POST") {
      const b = JSON.parse(route.request().postData()); const id = `j${Object.keys(state.jobs).length + 1}`;
      state.jobs[id] = { id, job: id, kind: b.kind, status: "running", started: Date.now() / 1000, target: b.id, topic_id: b.id, key: `${b.kind}:${DAY}:${b.id}` };
      return route.fulfill({ json: { job: id, id, status: "running", started: state.jobs[id].started } });
    }
    if (u.pathname === "/api/job") return route.fulfill({ json: state.jobs[u.searchParams.get("id")] || { status: "gone" } });
    if (u.pathname.startsWith("/api/")) return route.fulfill({ json: [] });
    const f = path.join(DIR, u.pathname === "/" ? "index.html" : u.pathname.slice(1));
    if (!f.startsWith(DIR)) return route.fulfill({ status: 404, body: "" });
    try { return route.fulfill({ body: readFileSync(f), contentType: TYPES[path.extname(f)] || "application/octet-stream" }); }
    catch { return route.fulfill({ status: 404, body: "" }); }
  });
  await page.goto(`${ORIGIN}/?t=tok`);
  await page.waitForSelector("#feedList .card[data-id=t1]");
  return { ctx, page, errors };
}
const marks = (page, id) => page.$eval(`#feedList .card[data-id=${id}]`, e => ["gen", "r-unread", "r-read", "flipped"].filter(c => e.classList.contains(c)).join(" ") || "none");
const waitMarks = (page, id, want, timeout = 6000) => page.waitForFunction(([id, want]) => {
  const e = document.querySelector(`#feedList .card[data-id=${id}]`);
  return e && ["gen", "r-unread", "r-read", "flipped"].filter(c => e.classList.contains(c)).join(" ") === want;
}, [id, want], { timeout });

test("generating -> ready (toast) -> tap opens the card -> read after a second on screen", { timeout: 40000 }, async () => {
  const state = { jobs: {} };
  const { ctx, page, errors } = await openPage(state);
  assert.equal(await marks(page, "t1"), "none");
  await page.click("#feedList .card[data-id=t1] .front [data-act=flip]");
  await page.waitForTimeout(800);
  await page.click("#feedList .card[data-id=t1] .back [data-act=flip]");
  await waitMarks(page, "t1", "gen");
  assert.ok(await page.$eval('.tabbar [data-tab=feed]', e => e.classList.contains("gen")));
  // they scroll away; the research is written
  await page.evaluate(() => window.scrollTo(0, document.scrollingElement.scrollHeight));
  state.t1 = "**What happened**\nIt happened."; state.t1At = new Date().toISOString();
  Object.values(state.jobs).forEach(j => { j.status = "done"; j.text = state.t1; });
  await waitMarks(page, "t1", "r-unread");
  assert.equal(await page.$eval('.tabbar [data-tab=feed]', e => e.classList.contains("gen")), false);
  await page.waitForSelector("#toast.on.act");
  assert.match(await page.textContent("#toast"), /Research ready.*Card one/);
  assert.equal(await page.getAttribute("#toast", "role"), "button");
  // tap: scroll to it and turn it over; a second on screen makes it read
  await page.click("#toast");
  await waitMarks(page, "t1", "r-read flipped", 8000);
  const top = await page.$eval("#feedList .card[data-id=t1]", e => e.getBoundingClientRect().top);
  assert.ok(top > -10 && top < 300, `card top ${top}`);
  assert.equal(await page.getAttribute("#feedList .card[data-id=t1] .front .flip use", "href"), "#i-flip-read");
  assert.deepEqual(errors, []);
  await ctx.close();
});

test("a flip running elsewhere shows as generating after load, then ready", { timeout: 30000 }, async () => {
  const state = { jobs: { other: { id: "other", job: "other", kind: "flip", key: `flip:${DAY}:t2`, status: "running", started: Date.now() / 1000, topic_id: "t2", target: "t2" } } };
  const { ctx, page, errors } = await openPage(state);
  await waitMarks(page, "t2", "gen");
  assert.ok(await page.$eval('.tabbar [data-tab=feed]', e => e.classList.contains("gen")));
  state.jobs.other.status = "done"; state.jobs.other.text = "**What happened**\nElsewhere.";
  await waitMarks(page, "t2", "r-unread");
  assert.deepEqual(errors, []);
  await ctx.close();
});

test("a stopped ask is not ready: no toast, no unread mark", { timeout: 30000 }, async () => {
  const state = { jobs: { a: { id: "a", job: "a", kind: "ask", key: `ask:${DAY}:f1`, status: "running", started: Date.now() / 1000, topic_id: "f1", target: "f1" } } };
  const { ctx, page, errors } = await openPage(state);
  await waitMarks(page, "f1", "gen");
  await page.evaluate(() => window.scrollTo(0, document.scrollingElement.scrollHeight));
  state.jobs.a.status = "stopped";
  await waitMarks(page, "f1", "", 9000);      // no pulse and no unread dot
  await sleep(1500);
  assert.doesNotMatch((await page.textContent("#toast")) || "", /Research ready/);
  assert.deepEqual(errors, []);
  await ctx.close();
});
