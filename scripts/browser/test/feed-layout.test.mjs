// The laptop card widens and narrows with a transition: every var() it uses must be defined.
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
const require = createRequire(import.meta.url);
const { chromium } = require("playwright-core");
const css = fileURLToPath(new URL("../../../app/feed/feed.css", import.meta.url));

let browser, page;
before(async () => {
  try { browser = await chromium.launch({ channel: "chrome", headless: true }); }
  catch { browser = await chromium.launch({ headless: true }); }
  page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.setContent(`<!doctype html><body><main><section class="view on" id="feed"><div class="list">
    <article class="card"><div class="inner"><div class="face front">front</div><div class="face back"><div class="scroll read"><table><tr><td>${"averyveryverylongwordwithoutanyspaces".repeat(8)}</td></tr></table></div></div></div></article>
  </div></section></main></body>`);
  await page.addStyleTag({ path: css });
});
after(async () => { await browser?.close(); });

const ms = s => Math.max(...s.split(",").map(x => parseFloat(x) * (x.trim().endsWith("ms") ? 1 : 1000)));

test("laptop: the card's width transition has a real duration", async () => {
  const t = await page.evaluate(() => { const s = getComputedStyle(document.querySelector(".card")); return [s.transitionProperty, s.transitionDuration]; });
  assert.match(t[0], /width/);
  assert.ok(ms(t[1]) >= 300, `transition-duration ${t[1]}`);
});

test("laptop: a flipped card's long table wraps inside the back", async () => {
  await page.evaluate(() => document.querySelector(".card").classList.add("flipped"));
  await page.waitForTimeout(900);
  const r = await page.evaluate(() => { const b = document.querySelector(".back"), t = b.querySelector("table"); return [t.scrollWidth, Math.min(b.clientWidth, t.clientWidth || b.clientWidth), document.scrollingElement.scrollWidth, document.scrollingElement.clientWidth]; });
  assert.ok(r[0] <= r[1], `table ${r[0]} > back ${r[1]}`);
  assert.equal(r[2], r[3]);
});
