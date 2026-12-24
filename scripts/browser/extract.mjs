// Read linked pages as clean text: a headless browser renders each page (so React and other
// script-built pages work), then Mozilla Readability (Firefox's Reader View) keeps the article and
// drops menus, ads, cookie bars and markup. No sign-in: a fresh, empty browser profile.
//   echo '["https://a", "https://b"]' | node extract.mjs        (or one URL per line)
// Prints one JSON line per URL: {url, final_url, title, byline, published, text} or {url, error}.
// A PDF comes back as {url, pdf: true}; the caller reads it another way.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { chromium } from "playwright-core";

const require = createRequire(import.meta.url);
const READABILITY = readFileSync(require.resolve("@mozilla/readability/Readability.js"), "utf8");
const MAX_TEXT = 80000, TABS = 4;
const sleep = ms => new Promise(r => setTimeout(r, ms));

function readInput() {
  const raw = readFileSync(0, "utf8").trim();
  if (!raw) return [];
  try { const j = JSON.parse(raw); return (Array.isArray(j) ? j : [j]).map(String); } catch {}
  return raw.split("\n").map(s => s.trim()).filter(Boolean);
}

async function readOne(ctx, url) {
  const page = await ctx.newPage();
  try {
    let pdf = false;
    page.on("response", r => { if (r.url() === page.url() && /application\/pdf/i.test(r.headers()["content-type"] || "")) pdf = true; });
    const resp = await page.goto(url, { waitUntil: "domcontentloaded", timeout: 30000 });
    if (pdf || /application\/pdf/i.test(resp?.headers()["content-type"] || "")) return { url, final_url: page.url(), pdf: true };
    if (resp && resp.status() >= 400) return { url, final_url: page.url(), error: `HTTP ${resp.status()}` };
    // let script-built pages finish, and nudge lazy content into the page
    await page.waitForLoadState("networkidle", { timeout: 8000 }).catch(() => {});
    await page.mouse.wheel(0, 2500).catch(() => {}); await sleep(800);
    await page.evaluate(() => window.scrollTo(0, 0)).catch(() => {});
    await page.addScriptTag({ content: READABILITY });
    const got = await page.evaluate(() => {
      const meta = n => document.querySelector(`meta[property="${n}"], meta[name="${n}"]`)?.content || null;
      const toText = html => { const d = document.createElement("div"); d.innerHTML = html; d.style.cssText = "position:absolute;left:-99999px;white-space:normal"; document.body.appendChild(d); const t = d.innerText; d.remove(); return t; };
      // eslint-disable-next-line no-undef
      const art = new Readability(document.cloneNode(true), { charThreshold: 300 }).parse();
      const text = art?.content ? toText(art.content) : (document.querySelector("main, article") || document.body).innerText;
      return { title: art?.title || document.title, byline: art?.byline || meta("author"), site: art?.siteName || meta("og:site_name"),
               published: art?.publishedTime || meta("article:published_time"), text, readability: !!art };
    });
    const text = (got.text || "").replace(/[ \t ]+/g, " ").replace(/ *\n */g, "\n").replace(/\n{3,}/g, "\n\n").trim().slice(0, MAX_TEXT);
    if (text.split(/\s+/).length < 80) return { url, final_url: page.url(), title: got.title, error: "too little text (a paywall, a login page or an app shell)" };
    return { url, final_url: page.url(), ...got, text };
  } catch (e) {
    return { url, error: String(e.message || e).split("\n")[0].slice(0, 160) };
  } finally { await page.close().catch(() => {}); }
}

const urls = readInput();
if (!urls.length) process.exit(0);
const browser = await chromium.launch({ channel: "chrome", headless: true });
const ctx = await browser.newContext({ viewport: { width: 1280, height: 1000 }, javaScriptEnabled: true, bypassCSP: true,
  userAgent: "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36" });
// text is all we need: skip images, video, fonts
await ctx.route("**/*", r => ["image", "media", "font"].includes(r.request().resourceType()) ? r.abort() : r.continue());
// One page per site at a time (sites rate-limit: Substack answers 429), and one retry after a pause.
const host = u => { try { return new URL(u).hostname.replace(/^www\./, "").split(".").slice(-2).join("."); } catch { return u; } };
const busy = new Set(), queue = [...urls];
async function worker() {
  for (;;) {
    const i = queue.findIndex(u => !busy.has(host(u)));
    if (i < 0) { if (!queue.length) return; await sleep(300); continue; }
    const [u] = queue.splice(i, 1); busy.add(host(u));
    let r = await readOne(ctx, u);
    if (/HTTP 429/.test(r.error || "")) { await sleep(8000 + Math.random() * 4000); r = await readOne(ctx, u); }
    await sleep(1500);
    busy.delete(host(u));
    console.log(JSON.stringify(r));
  }
}
await Promise.all(Array.from({ length: Math.min(TABS, urls.length) }, worker));
await browser.close();
