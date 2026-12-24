// Locked capture browser for research runs. Never clicks, types, likes or posts. The one exception is
// `follow` on X and Instagram: the research accounts follow the people the run finds, so their own
// timelines carry them (capped per day per platform, logged in research/following.json).
//   node capture.mjs list <platform> <url> [--scroll N] [--max M] [--day D]
//   node capture.mjs list linkedin https://www.linkedin.com/feed/ --news [--day D]   (the news panel only)
//   node capture.mjs list x https://x.com/home --news [--day D]   (the "Today's News" panel; trends on stderr)
//   node capture.mjs item <platform> <url> [--day D] [--profile]   (--profile: an account page; shot = its header)
//   node capture.mjs follow x|instagram|reddit|substack <profile url> [--day D] [--min-followers N] [--cap N]
//     --min-followers: read the profile first and don't follow below N (exit 5, nothing clicked)
//     --cap: a one-off seeding cap for today instead of limits.<platform>_follows
//   Every follow browses the page first (random scrolls, pauses) and waits 5-12 s before clicking (~30 s a follow).
//   x: profile · instagram: profile · reddit: a subreddit (Join) · substack: substack.com/@writer (free Subscribe)
//   list, item and page take --wait S: seconds to wait for a busy platform before exit 75 (default 600)
//   node capture.mjs page <url> [--day D]
//   node capture.mjs sync [--fresh] [platform...]
// Prints one item JSON per line. Exit: 0 done, 2 signed out, 75 platform lock busy, 4 error.
// Shots go to $FEED_DATA/research/days/<day>/shots/ (FEED_DATA defaults to ../scrollsitter-data).
import { mkdirSync, writeFileSync, readFileSync, existsSync, renameSync, rmdirSync } from "node:fs";
import { join, dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { createHash } from "node:crypto";
import { inflateSync } from "node:zlib";
import { REPO, dataRoot, acquire, syncProfile, hasBaseProfile, profileDir, signedOutSites, markSignedOut, offPlatforms } from "./lock.mjs";
import { noteCapture } from "./failures.mjs";
import { signedInAnywhere, recordAccount } from "./accounts.mjs";
import { SITES, parseCount, rateLimitSignal, replyLikes, trendTag, median, igCode, xPostTime, xNewsUrl } from "./sites.mjs";

const root = dataRoot;
const PLATFORMS = ["x", "linkedin", "instagram", "reddit", "substack", "web"];
const KIND = { x: "post", linkedin: "post", instagram: "reel", reddit: "post", substack: "post", web: "article" };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const human = (a, b) => sleep(a + Math.random() * (b - a));

// ---- shot quality -------------------------------------------------------------------------
export function shotIsUsable(buf) {
  if (!buf || buf.length < 8192) return false;
  try {
    if (buf.readUInt32BE(0) !== 0x89504e47) return false;
    let off = 8, w = 0, h = 0, depth = 8, ctype = 2; const idat = [];
    while (off < buf.length) {
      const len = buf.readUInt32BE(off), type = buf.toString("ascii", off + 4, off + 8);
      const data = buf.subarray(off + 8, off + 8 + len);
      if (type === "IHDR") { w = data.readUInt32BE(0); h = data.readUInt32BE(4); depth = data[8]; ctype = data[9]; }
      else if (type === "IDAT") idat.push(data);
      else if (type === "IEND") break;
      off += 12 + len;
    }
    if (w < 120 || h < 120) return false;
    const bpp = { 0: 1, 2: 3, 4: 2, 6: 4 }[ctype];
    if (depth !== 8 || !bpp) return true; // can't sample; size and dimensions passed
    const raw = inflateSync(Buffer.concat(idat)), stride = w * bpp;
    const rows = []; let prev = Buffer.alloc(stride), p = 0;
    for (let y = 0; y < h; y++) {
      const f = raw[p++], cur = Buffer.from(raw.subarray(p, p + stride)); p += stride;
      for (let i = 0; i < stride; i++) {
        const a = i >= bpp ? cur[i - bpp] : 0, b = prev[i], c = i >= bpp ? prev[i - bpp] : 0;
        let add = 0;
        if (f === 1) add = a; else if (f === 2) add = b; else if (f === 3) add = (a + b) >> 1;
        else if (f === 4) { const pp = a + b - c, pa = Math.abs(pp - a), pb = Math.abs(pp - b), pc = Math.abs(pp - c); add = pa <= pb && pa <= pc ? a : pb <= pc ? b : c; }
        cur[i] = (cur[i] + add) & 255;
      }
      rows.push(cur); prev = cur;
    }
    const counts = new Map(); let n = 0;
    const sy = Math.max(1, Math.floor(h / 50)), sx = Math.max(1, Math.floor(w / 50));
    for (let y = 0; y < h; y += sy) for (let x = 0; x < w; x += sx) {
      const k = rows[y].subarray(x * bpp, x * bpp + bpp).join(","); counts.set(k, (counts.get(k) || 0) + 1); n++;
    }
    return Math.max(...counts.values()) / n < 0.97;
  } catch { return false; }
}

// ---- page helpers --------------------------------------------------------------------------
export const evalFields = (el, fields) => el.evaluate((node, specs) => {
  const out = {};
  for (const [k, spec] of Object.entries(specs)) {
    try {
      if (!spec) { out[k] = null; continue; }
      if (spec.fn) out[k] = (0, eval)("(" + spec.fn + ")")(node);
      else { const n = node.querySelector(spec.sel); out[k] = n ? n.innerText.trim() : null; }
    } catch { out[k] = null; }
  }
  return out;
}, Object.fromEntries(Object.entries(fields).map(([k, v]) => [k, !v ? null : typeof v === "function" ? { fn: v.toString() } : { sel: v }])));

const evalFn = (el, fn) => (fn ? el.evaluate((n, src) => (0, eval)("(" + src + ")")(n), fn.toString()).catch(() => null) : null);
const idOf = s => createHash("sha1").update(s).digest("hex").slice(0, 12);
const num = s => parseCount((s || "").toString().split(/\s/)[0]);

async function signedOut(page, platform) {
  const u = page.url();
  if (/\/(login|i\/flow\/login|authwall|checkpoint|accounts\/login|sign-in)/.test(u)) return true;
  if (platform === "x") return !(await signedInAnywhere("x", page.context()));
  return false;
}

async function shotOf(page, el, dir, name) {
  const file = `${name}.png`, path = join(dir, file);
  try {
    await el.scrollIntoViewIfNeeded(); await sleep(400);
    await el.evaluate(async n => {      // photos and thumbnails still on their way: up to 3 s
      for (const end = Date.now() + 3000; Date.now() < end && [...n.querySelectorAll("img")].some(i => !i.complete || !i.naturalWidth);) await new Promise(r => setTimeout(r, 150));
    }).catch(() => {}); await sleep(300);
    const buf = await el.screenshot({ path });
    if (shotIsUsable(buf)) return { shot: file };
  } catch {}
  return fallbackShot(page, dir, name);
}
async function fallbackShot(page, dir, name) {
  const file = `${name}.png`;
  await page.evaluate(() => window.scrollTo(0, 0)); await sleep(500);
  const main = page.locator("main, [role=main]").first();
  const box = (await main.count()) ? await main.boundingBox().catch(() => null) : null;
  const clip = box ? { x: Math.max(0, box.x), y: 0, width: Math.min(box.width, 1280), height: 900 } : { x: 0, y: 0, width: 1280, height: 900 };
  await page.screenshot({ path: join(dir, file), clip });
  return { shot: file, crop: "fallback" };
}

async function buildItem(page, platform, el, dir, { url, forceUrl } = {}) {
  const S = SITES[platform];
  const f = await evalFields(el, S.fields);
  const text = (f.text || (await el.innerText().catch(() => "")) || "").trim();
  let permalink = (await evalFn(el, S.permalink)) || forceUrl;
  if (!permalink) permalink = `${url}#${idOf(text.slice(0, 120))}`; // no permalink in the DOM: keep items distinct
  const links = await el.locator("a[href]").evaluateAll(as => [...new Set(as.map(a => a.href))].slice(0, 25)).catch(() => []);
  const s = await shotOf(page, el, dir, `${platform}-${idOf(permalink + text.slice(0, 80))}`);
  return {
    url: permalink, platform, kind: KIND[platform], author: f.author, handle: f.handle, followers: num(f.followers),
    posted_at: f.time, seen_at: new Date().toISOString(), views: num(f.views), likes: num(f.likes), reposts: num(f.reposts),
    ...(f.bookmarks != null ? { bookmarks: num(f.bookmarks) } : {}),
    ...(f.quotes != null ? { quotes: num(f.quotes) } : {}),
    comments: num(f.comments), title: text.split("\n")[0].slice(0, 140), text: text.slice(0, 3000), transcript: null,
    shot: s.shot, topics: [], links, source: "browser", ...(s.crop ? { crop: s.crop } : {}),
  };
}

// ---- follows on X and Instagram (the one action this browser takes) --------------------------
// A profile URL on x.com with a plain handle: x.com/<handle>, nothing after it.
export function xHandleOf(url) {
  try {
    const u = new URL(url);
    if (!/^(www\.)?(x|twitter)\.com$/i.test(u.hostname)) return null;
    const m = u.pathname.match(/^\/(\w{1,15})\/?$/);
    if (!m || /^(home|explore|search|i|settings|messages|notifications|compose|login|signup|tos|privacy)$/i.test(m[1])) return null;
    return m[1].toLowerCase();
  } catch { return null; }
}
// An Instagram profile URL: instagram.com/<handle>/, nothing after it.
export function igHandleOf(url) {
  try {
    const u = new URL(url);
    if (!/^(www\.)?instagram\.com$/i.test(u.hostname)) return null;
    const m = u.pathname.match(/^\/([\w.]{1,30})\/?$/);
    if (!m || /^(explore|p|reel|reels|stories|accounts|direct|tv|about|legal|developer)$/i.test(m[1])) return null;
    return m[1].toLowerCase();
  } catch { return null; }
}
// A subreddit (reddit.com/r/<name>/) or a Substack writer's profile (substack.com/@<handle>).
export function redditSubOf(url) {
  try {
    const u = new URL(url);
    if (!/^(www\.|old\.)?reddit\.com$/i.test(u.hostname)) return null;
    const m = u.pathname.match(/^\/r\/(\w{2,21})\/?$/); return m ? m[1].toLowerCase() : null;
  } catch { return null; }
}
export function substackHandleOf(url) {
  try {
    const u = new URL(url);
    if (!/^(www\.)?substack\.com$/i.test(u.hostname)) return null;
    const m = u.pathname.match(/^\/@([\w.-]{1,40})\/?$/); return m ? m[1].toLowerCase() : null;
  } catch { return null; }
}
export const handleOf = (platform, url) => ({ x: xHandleOf, instagram: igHandleOf, reddit: redditSubOf, substack: substackHandleOf })[platform]?.(url) ?? null;
const FOLLOW_CAP = { x: 15, instagram: 15, reddit: 10, substack: 10 };   // per day; config limits.<platform>_follows overrides
const followingFile = () => join(root(), "research/following.json");
function following() { try { return JSON.parse(readFileSync(followingFile(), "utf8")); } catch { return []; } }
// Several platforms follow at once, so the log is read and written under a lock directory.
function recordFollow(platform, handle, url, day, status) {
  const lock = followingFile() + ".lock", wait = new Int32Array(new SharedArrayBuffer(4));
  for (let i = 0; i < 100; i++) { try { mkdirSync(lock); break; } catch { Atomics.wait(wait, 0, 0, 100); } }
  try {
    const all = following().filter(f => !(f.platform === platform && f.handle === handle));
    all.push({ platform, handle, url, day, status, at: new Date().toISOString() });
    const tmp = followingFile() + ".tmp"; writeFileSync(tmp, JSON.stringify(all, null, 1)); renameSync(tmp, followingFile());
  } finally { try { rmdirSync(lock); } catch {} }
}
function bumpFollows(day, platform, cap) {
  const f = join(root(), "research/days", day, "run.json");
  let j = {}; try { j = JSON.parse(readFileSync(f, "utf8")); } catch {}
  j.follows = j.follows || {}; const next = (j.follows[platform] || 0) + 1;
  if (next > (cap ?? limitFor(`${platform}_follows`) ?? FOLLOW_CAP[platform])) return false;
  j.follows[platform] = next; mkdirSync(dirname(f), { recursive: true }); writeFileSync(f, JSON.stringify(j, null, 1)); return true;
}
// Where each site shows its follow button on a profile page, and what it says once followed.
export const followButtons = {
  // the exact handle: the same page has Follow buttons for suggested accounts too
  x: (page, handle) => {
    const b = verb => `main button[aria-label="${verb} @${handle}" i]`;
    return { done: page.locator(`${b("Unfollow")}, ${b("Following")}`).first(), btn: page.locator(`${b("Follow")}, ${b("Follow back")}`).first() };
  },
  instagram: page => {
    const b = page.locator('header :is(button, [role="button"])');
    // after a follow, Instagram re-renders "Following ⌄" outside the header's buttons, so look in all of main
    const done = page.locator('main').getByText(/^\s*(Following|Requested)\s*$/).first();
    return { done, btn: b.filter({ hasText: /^\s*Follow( Back)?\s*$/ }).first() };
  },
  // the community's own join button (the sidebar has others, for other subreddits)
  reddit: (page, handle) => {
    const b = page.locator(`shreddit-join-button[name="${handle}" i]`).first().getByRole("button");
    return { done: b.filter({ hasText: /^\s*Joined\s*$/ }).first(), btn: b.filter({ hasText: /^\s*Join\s*$/ }).first() };
  },
  // a writer's profile: Subscribe (free) to their newsletter
  substack: page => {
    const b = page.locator("main").first().getByRole("button");
    // after a free subscribe the button says "Subscribed", or "Upgrade" when the newsletter has a paid plan
    return { done: b.filter({ hasText: /^\s*(Subscribed|Upgrade)\s*$/ }).first(), btn: b.filter({ hasText: /^\s*Subscribe\s*$/ }).first() };
  },
};
// Before acting on a page, look around it like a person: a few uneven scrolls with pauses, a mouse
// drift, then back to the top. Used before every follow and every item capture.
export async function browse(page, { rounds = [2, 5] } = {}) {
  const n = rounds[0] + Math.floor(Math.random() * (rounds[1] - rounds[0] + 1));
  for (let i = 0; i < n; i++) {
    await page.mouse.move(200 + Math.random() * 800, 150 + Math.random() * 600, { steps: 5 + Math.floor(Math.random() * 10) }).catch(() => {});
    await page.mouse.wheel(0, (Math.random() < 0.75 ? 1 : -1) * (250 + Math.random() * 700)).catch(() => {});
    await sleep(1200 + Math.random() * 3300);
  }
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" })).catch(() => {});
  await sleep(1000 + Math.random() * 1500);
}
// The profile's follower count and, on X, its newest post (pinned posts can be old, so the newest of the first few).
async function profileFacts(page, platform) {
  const box = { instagram: "header" }[platform] || "main";
  const text = (await page.locator(box).first().innerText({ timeout: 8000 }).catch(() => "")) || "";
  const m = text.match(/([\d.,]+\s?[KMB]?)\+?\s+(?:Followers|subscribers)/i);
  let latest = null;
  if (platform === "x") {
    const urls = await Promise.all((await page.locator(SITES.x.listItems).all()).slice(0, 4).map(el => evalFn(el, SITES.x.permalink)));
    latest = urls.map(u => xPostTime(String(u).split("/").pop())).filter(Boolean).sort().pop() || null;
  }
  return { followers: m ? num(m[1].replace(/\s/g, "")) : null, latest };
}
async function follow(page, platform, handle, url, day, opts = {}) {
  const { done, btn } = followButtons[platform](page, handle);
  const facts = await profileFacts(page, platform);
  if (opts.minFollowers && platform !== "reddit" && (facts.followers ?? 0) < opts.minFollowers)
    return { platform, handle, url, ...facts, status: "below the follower minimum", small: true };
  if (await done.isVisible().catch(() => false)) { recordFollow(platform, handle, url, day, "already"); return { platform, handle, url, status: "already" }; }
  if (!(await btn.isVisible().catch(() => false))) return { platform, handle, url, status: "no follow button" };
  if (!bumpFollows(day, platform, opts.cap)) return { platform, handle, url, ...facts, status: "follow cap reached", cap: true };
  await browse(page, { rounds: [1, 3] });   // look over the page a little, then pause like a person deciding
  await human(5000, 12000);
  if (!(await btn.isVisible().catch(() => false))) { await btn.scrollIntoViewIfNeeded().catch(() => {}); await human(800, 1800); }
  await btn.hover().catch(() => {}); await human(400, 1200);
  await btn.click();
  for (let i = 0; i < (platform === "substack" ? 25 : 8); i++) {   // Substack confirms slowly
    await sleep(1000);
    if (await done.isVisible().catch(() => false)) { recordFollow(platform, handle, url, day, "followed"); return { platform, handle, url, ...facts, status: "followed" }; }
    // Substack offers a paid plan after a free subscribe: decline it, never pay
    if (platform === "substack") {
      const skip = page.getByRole("button", { name: /^(Maybe later|No thanks|Not now|Skip( for now)?|None)$/i }).first();
      if (await skip.isVisible().catch(() => false)) { await human(800, 2000); await skip.click().catch(() => {}); }
      if (await page.getByText(/you('|’)re (now )?subscribed|thanks for subscribing/i).first().isVisible().catch(() => false)) {
        recordFollow(platform, handle, url, day, "followed"); return { platform, handle, url, ...facts, status: "followed" };
      }
    }
    // The sites say so in a toast or dialog when they stop an account from following more people
    // only the site's own toasts and dialogs count: a post on the profile can say "try again later" too
    const stop = await page.locator('[role="alert"], [role="dialog"], [aria-live="assertive"]')
      .filter({ hasText: /unable to follow more|limit.*follow|try again later|restrict certain activity/i }).first().isVisible().catch(() => false);
    if (stop) return { platform, handle, url, status: "the site refused the follow", cap: true };
  }
  // Some sites (Substack) confirm late: reload once and look again before calling it a failure.
  await page.reload({ waitUntil: "domcontentloaded" }).catch(() => {}); await human(5000, 8000);
  const after = followButtons[platform](page, handle).done;
  if (await after.isVisible().catch(() => false)) { recordFollow(platform, handle, url, day, "followed"); return { platform, handle, url, ...facts, status: "followed" }; }
  return { platform, handle, url, status: "follow didn't take" };
}
// ---- X's own pages --------------------------------------------------------------------------
// X shows grey placeholders first and fills them in later, sometimes never on the first try. Wait for
// `sel`; reload once if placeholders are all there is. False when the page has loaded and has none.
export async function xReady(page, sel, { wait = 20_000, quiet = 4000 } = {}) {
  const loading = page.locator('main [role="status"][aria-label="Loading"]:visible, aside [role="status"][aria-label="Loading"]:visible');
  for (let go = 0; go < 2; go++) {
    if (go) { console.error("x was still loading: reloading once"); await page.reload({ waitUntil: "domcontentloaded" }).catch(() => {}); }
    const until = Date.now() + wait; let idle = Date.now();
    while (Date.now() < until) {
      if (await page.locator(sel).first().isVisible().catch(() => false)) return true;
      if (await loading.count().catch(() => 1)) idle = Date.now();
      else if (Date.now() - idle > quiet) return false;
      await sleep(300);
    }
  }
  return false;
}
// The real posts on the page, in order. An ad looks like one but has no dated link to its post.
export async function xPosts(page) {
  const out = [];
  for (const el of await page.locator(SITES.x.item).all()) { const url = await evalFn(el, SITES.x.permalink); if (url) out.push({ el, url }); }
  return out;
}
// The post a status URL is about, and its place among them: a post that answers another comes after it.
export async function xPostOf(page, url) {
  const id = (String(url).match(/\/status\/(\d+)/) || [])[1], all = await xPosts(page);
  const index = Math.max(0, all.findIndex(p => p.url.endsWith(`/status/${id}`)));
  return { el: all[index] ? all[index].el : page.locator(SITES.x.item).first(), index };
}
// The post's own page puts a reply box, with the research account's photo, inside the post: hide what
// follows the action bar, so the shot is only the post.
export const trimReplyBox = el => el.evaluate(post => {
  const like = post.querySelector('[data-engagement-action="like"]');
  let n = like && like.closest('[role="group"]');
  for (; n && n !== post; n = n.parentElement) for (let x = n.nextElementSibling; x; x = x.nextElementSibling) x.style.display = "none";
}).catch(() => {});
const X_NEWS = 'aside a[href^="/i/trending/"]';
export async function xNews(page) {
  const out = [];
  for (const el of await page.locator(X_NEWS).all()) {
    const url = xNewsUrl(await el.getAttribute("href").catch(() => ""));
    if (!url || out.some(n => n.url === url)) continue;
    const lines = ((await el.innerText().catch(() => "")) || "").split("\n").map(x => x.trim()).filter(Boolean);
    const m = (lines.find(l => /posts?$/i.test(l)) || "").match(/([\d.,]+[KM]?)\s+posts?/i);
    out.push({ el, url, title: (lines[0] || "").slice(0, 140), text: lines.join("\n").slice(0, 600), posts: num(m && m[1]) });
  }
  return out;
}
export const xTrends = page => page.locator('aside [data-href*="vertical=trends"]').evaluateAll(els => els
  .map(e => new URL(e.dataset.href, "https://x.com").searchParams).filter(q => !/promoted/.test(q.get("src") || "")).map(q => q.get("q")).filter(Boolean));

// ---- run limits ----------------------------------------------------------------------------
function limitFor(platform) {
  for (const base of [root(), REPO]) {
    try { return JSON.parse(readFileSync(join(base, "config/research-sources.json"), "utf8")).limits?.[platform] ?? null; } catch {}
  }
  return null;
}
// A platform that showed a rate-limit signal today is not loaded again that day (run.json "limited").
function limitedToday(day, platform) {
  try { return (JSON.parse(readFileSync(join(root(), "research/days", day, "run.json"), "utf8")).limited || {})[platform] || null; }
  catch { return null; }
}
function markLimited(day, platform, why) {
  const f = join(root(), "research/days", day, "run.json");
  let j = {}; try { j = JSON.parse(readFileSync(f, "utf8")); } catch {}
  j.limited = j.limited || {}; j.limited[platform] = { at: new Date().toISOString(), why };
  mkdirSync(dirname(f), { recursive: true }); writeFileSync(f, JSON.stringify(j, null, 1));
}
function bumpLoads(day, platform, by = 1) {
  const f = join(root(), "research/days", day, "run.json");
  let j = {}; try { j = JSON.parse(readFileSync(f, "utf8")); } catch {}
  j.loads = j.loads || {}; const next = (j.loads[platform] || 0) + by;
  const lim = limitFor(platform);
  if (lim != null && next > lim) return false;
  j.loads[platform] = next; mkdirSync(dirname(f), { recursive: true }); writeFileSync(f, JSON.stringify(j, null, 1)); return true;
}

// ---- CLI -----------------------------------------------------------------------------------
const BOOLEAN_FLAGS = new Set(["fresh", "profile", "news", "no-baseline"]);
// An account page's header block (photo, name, bio, follower count) for follow cards.
const PROFILE_BOX = { x: "main", instagram: "main", linkedin: "main", reddit: "main", substack: "main" };
async function profileShot(page, platform, dir, url) {
  const file = `follow-${platform}-${idOf(url)}.png`;
  await page.evaluate(() => window.scrollTo(0, 0)); await sleep(500);
  const col = page.locator(PROFILE_BOX[platform] || "main").first();
  const box = (await col.count()) ? await col.boundingBox().catch(() => null) : null;
  let clip = box ? { x: Math.max(0, box.x), y: Math.max(0, box.y), width: Math.min(box.width, 1280), height: 700 } : { x: 0, y: 0, width: 1280, height: 700 };
  if (platform === "x") {
    // From the banner image down to the follower counts: leaves out X's own notices (like "you aren't
    // verified yet", which names the signed-in viewer) and the "Followed by" line under the counts.
    const boxOf = async sel => { const l = page.locator(sel).first(); return (await l.count()) ? l.boundingBox().catch(() => null) : null; };
    const top = await boxOf('a[href$="/header_photo"]') || await boxOf('main a[href$="/photo"]');
    const counts = await boxOf('a[href$="/verified_followers"], a[href$="/followers"]');
    if (top && counts && counts.y > top.y) clip = { ...clip, y: Math.max(0, top.y), height: Math.min(900, counts.y + counts.height + 8 - top.y) };
  }
  await page.screenshot({ path: join(dir, file), clip });
  const top = ((await col.innerText().catch(() => "")) || "").slice(0, 1500);
  const m = top.match(/([\d.,]+\s?[KMB]?)\s+(Followers|followers)/);
  return { url, platform, kind: "profile", seen_at: new Date().toISOString(), text: top, followers: m ? num(m[1].replace(/\s/g, "")) : null, shot: file, shot_path: join(dir, file), crop: "profile" };
}
function parseArgs(argv) {
  const pos = [], o = {};
  for (let i = 0; i < argv.length; i++) {
    if (argv[i].startsWith("--")) { const k = argv[i].slice(2); const nx = argv[i + 1]; if (!BOOLEAN_FLAGS.has(k) && nx && !nx.startsWith("--")) { o[k] = nx; i++; } else o[k] = true; }
    else pos.push(argv[i]);
  }
  return { pos, o };
}

async function waitLock(platform, seconds = 600) {
  const until = Date.now() + seconds * 1000;
  for (;;) { const l = acquire(platform); if (l) return l; if (Date.now() > until) return null; await sleep(4000); }
}

async function main() {
  const { pos, o } = parseArgs(process.argv.slice(2));
  const cmd = pos[0];
  if (cmd === "sync") {
    if (!hasBaseProfile()) { console.error("no research accounts signed in yet: only the open web works (docs/research-accounts.md)"); return 0; }
    const ps = pos.slice(1).length ? pos.slice(1) : PLATFORMS;
    const bad = ps.filter(p => !PLATFORMS.includes(p));
    if (bad.length) { console.error(`unknown platform: ${bad.join(", ")}`); return 1; }
    for (const p of ps) {
      const lock = await waitLock(p);
      if (!lock) { console.error(`${p} is busy`); return 75; }
      try { console.error(p, JSON.stringify(syncProfile(p, { fresh: !!o.fresh }))); } finally { lock.release(); }
    }
    return 0;
  }
  const platform = cmd === "page" ? "web" : pos[1];
  const url = cmd === "page" ? pos[1] : pos[2];
  if (!["list", "item", "page", "follow"].includes(cmd) || !PLATFORMS.includes(platform) || !url) {
    console.error("usage: capture.mjs list|item <platform> <url> | page <url> | follow x|instagram|reddit|substack <profile url> | sync [--fresh] [platform...]"); return 1;
  }
  if (cmd === "follow" && !handleOf(platform, url)) {
    console.error("follow takes an X or Instagram profile, a subreddit (https://www.reddit.com/r/<name>/) or a Substack writer (https://substack.com/@<handle>)"); return 1;
  }
  if (cmd === "follow" && following().some(f => (f.platform || "x") === platform && f.handle === handleOf(platform, url))) {
    console.log(JSON.stringify({ platform, handle: handleOf(platform, url), url, status: "already" })); return 0;
  }
  // LinkedIn: the account's feed is not a source. Its page is opened only for the news panel.
  if (platform === "linkedin" && cmd === "list" && /linkedin\.com\/feed\/?(\?|$)/.test(url) && !o.news) {
    console.error("LinkedIn's feed is not a source: use content search, or --news for the news panel"); return 1;
  }
  if (o.news && !(["linkedin", "x"].includes(platform) && cmd === "list")) { console.error("--news is for list linkedin|x <feed url>"); return 1; }
  // A platform switched off in config, or already found signed out, is refused here: no browser opens.
  if (platform !== "web") {
    if (offPlatforms().includes(platform)) { console.error(`${platform} is switched off (config off_platforms): skip it`); return 2; }
    if (!hasBaseProfile()) { console.error(`${platform} is signed out (no research accounts yet; sign in with: ./feed login ${platform})`); return 2; }
    const since = signedOutSites()[platform];
    if (since) { console.error(`${platform} is signed out (since ${since.slice(0, 16)}; sign in with: ./feed login ${platform})`); return 2; }
  }
  const day = o.day || new Date().toISOString().slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) { console.error("--day is YYYY-MM-DD"); return 1; }
  const limited = platform !== "web" && limitedToday(day, platform);
  if (limited) { console.error(`${platform} is rate limited today (${limited.why}, ${String(limited.at).slice(11, 16)} UTC): leave it`); return 6; }
  const dir = join(root(), "research/days", day, "shots"); mkdirSync(dir, { recursive: true });
  const lock = await waitLock(platform, o.wait != null ? Math.max(0, +o.wait || 0) : 600);
  if (!lock) { console.error(`${platform} is busy`); return 75; }
  let ctx;
  try {
    syncProfile(platform);
    const { chromium } = await import("playwright-core");
    ctx = await chromium.launchPersistentContext(profileDir(platform), {
      channel: "chrome", headless: false, viewport: { width: 1280, height: 1000 },
      args: ["--disable-blink-features=AutomationControlled"],
    });
    if (platform !== "web") recordAccount(platform, { last_used: new Date().toISOString() });
    const page = ctx.pages()[0] || await ctx.newPage();
    if (!bumpLoads(day, platform)) { console.error("load cap reached"); return 3; }
    const resp = await page.goto(url, { waitUntil: "domcontentloaded", timeout: 45000 });
    await human(3000, 5000);
    const sig = platform === "web" ? null : rateLimitSignal(platform, { status: resp ? resp.status() : null, url: page.url(),
      text: await page.locator("body").innerText({ timeout: 3000 }).catch(() => "") });
    if (sig) { markLimited(day, platform, sig); console.error(`${platform} is rate limited (${sig}): leave it for today`); return 6; }
    if (await signedOut(page, platform)) { markSignedOut(platform); console.error(`${platform} is signed out`); return 2; }
    if (platform !== "web") {
      const at = new Date().toISOString();
      recordAccount(platform, { signed_in: true, last_checked: at, ...(cmd === "follow" ? {} : { last_fetched: at }) });
    }
    const S = SITES[platform];
    if (cmd === "follow") {
      const r = await follow(page, platform, handleOf(platform, url), url, day,
        { minFollowers: o["min-followers"] ? num(o["min-followers"]) : null, cap: o.cap ? Math.max(1, Math.min(150, +o.cap || 0)) : null });
      console.log(JSON.stringify(r));
      return r.status === "followed" || r.status === "already" ? 0 : r.cap ? 3 : r.small ? 5 : 4;
    }
    if (cmd === "list" && o.news && platform === "x") {
      // "Today's News" beside the timeline: each story's page, headline and post count. The trends
      // under it go to stderr as search terms. Never the timeline's posts.
      await xReady(page, X_NEWS);
      let n = 0;
      for (const { el, ...story } of await xNews(page)) {
        const s = await shotOf(page, el, dir, `x-news-${idOf(story.url)}`);
        console.log(JSON.stringify({ ...story, platform: "x", kind: "news",
          seen_at: new Date().toISOString(), shot: s.shot, source: "browser", topics: [], links: [],
          trending: [trendTag("x-news", n + 1)].filter(Boolean) }));
        n++;
      }
      const trends = await xTrends(page).catch(() => []);
      if (trends.length) console.error("trends: " + trends.join(" · "));
      if (!n) console.error("no Today's News panel on that page");
      return 0;
    }
    if (cmd === "list" && o.news) {
      // "LinkedIn News" next to the feed: each story's link, headline and readers. Never the feed's posts.
      await page.locator(S.newsItems).first().waitFor({ timeout: 8000 }).catch(() => {});
      const seen = new Set(); let n = 0;
      for (const a of await page.locator(S.newsItems).all()) {
        const href = ((await a.getAttribute("href").catch(() => "")) || "").split("?")[0];
        const full = href.startsWith("http") ? href : "https://www.linkedin.com" + href;
        if (!href || seen.has(full)) continue;
        seen.add(full);
        const lines = ((await a.innerText().catch(() => "")) || "").split("\n").map(x => x.trim()).filter(Boolean);
        const meta = lines.find(l => /readers?/i.test(l)) || "";
        const readers = meta.match(/([\d.,]+[KM]?)\s+readers?/i);
        const s = await shotOf(page, a, dir, `linkedin-news-${idOf(full)}`);
        console.log(JSON.stringify({ url: full, platform: "linkedin", kind: "news", title: (lines[0] || "").slice(0, 140),
          text: lines.join("\n").slice(0, 600), views: readers ? num(readers[1]) : null, seen_at: new Date().toISOString(),
          shot: s.shot, source: "browser", topics: [], links: [], trending: [trendTag("linkedin-news", n + 1)].filter(Boolean) }));
        n++;
      }
      if (!n) console.error("no LinkedIn News panel on that page");
      return 0;
    }
    if (cmd === "list") {
      // --trending <name>: the page is the platform's own trending list (a subreddit's top of the day,
      // say); each item keeps its position on it, so the feed can count how high and how long it stayed.
      const list = typeof o.trending === "string" ? o.trending : null;
      if (o.trending && !trendTag(list, 1)) { console.error("--trending takes a list name: lowercase letters, digits and hyphens"); return 1; }
      if (platform === "x" && !(await xReady(page, S.listItems))) console.error("no posts on that page");
      const scrolls = Math.min(8, +(o.scroll ?? 2)), max = +(o.max ?? 10), seen = new Set(); let n = 0;
      for (let s = 0; s <= scrolls && n < max; s++) {
        for (const el of await page.locator(S.listItems).all()) {
          if (n >= max) break;
          const t = (await el.innerText().catch(() => "")).trim();
          const href = (await evalFn(el, S.permalink)) || "";
          if (platform === "x" && !href) continue;    // an ad
          const key = t.length >= 5 ? t.slice(0, 160) : href; // media tiles carry no text
          if (!key || (t.length < 5 && !(await el.locator("img, video").count())) || seen.has(key)) continue;
          seen.add(key);
          try {
            const it = await buildItem(page, platform, el, dir, { url });
            if (list) it.trending = [trendTag(list, n + 1)];
            console.log(JSON.stringify(it)); n++;
          }
          catch (e) { console.error("skipped an item: " + String(e.message || e).split("\n")[0]); }
          await human(300, 700);
        }
        if (s < scrolls) { await page.mouse.wheel(0, 1000 + Math.random() * 600); await human(2000, 4000); }
      }
      if (!n) { const s = await fallbackShot(page, dir, `${platform}-${idOf(url)}`); console.log(JSON.stringify({ url, platform, kind: KIND[platform], seen_at: new Date().toISOString(), text: "", shot: s.shot, crop: "fallback", source: "browser", topics: [], links: [] })); }
    } else if (cmd === "item" && o.profile) {
      await browse(page, { rounds: [1, 3] });
      console.log(JSON.stringify(await profileShot(page, platform, dir, url)));
    } else if (cmd === "item") {
      if (platform === "x") await xReady(page, S.item);
      await browse(page, { rounds: [1, 3] });   // look around before the shot, like a reader
      let el = page.locator(S.item).first(), place = 0;
      if (platform === "x") { ({ el, index: place } = await xPostOf(page, url)); await trimReplyBox(el); }
      if (!(await el.count())) { await human(2000, 3000); el = page.locator(S.item).first(); }
      let item;
      if (await el.count()) item = await buildItem(page, platform, el, dir, { url, forceUrl: url });
      else { const s = await fallbackShot(page, dir, `${platform}-${idOf(url)}`); item = { url, platform, kind: KIND[platform], seen_at: new Date().toISOString(), text: "", shot: s.shot, crop: "fallback", source: "browser", topics: [] }; }
      item.url = url;
      if (platform === "instagram") { // reel.py falls back to this when yt-dlp can't fetch the reel
        const src = await page.locator("video").first().evaluate(v => v.currentSrc || v.src).catch(() => null);
        item.video_src = /^https?:/.test(src || "") ? src : null;
      }
      if (S.replies) {
        const reps = [], likes = [];
        const from = S.replies === S.item ? place + 1 : 0; // X: the post itself is one of them, its replies come after
        const all = platform === "x" ? (await xPosts(page)).map(p => p.el) : await page.locator(S.replies).all();
        for (const r of all.slice(from, from + 5)) {
          const t = (await r.innerText().catch(() => "")).trim();
          if (t) reps.push(t.slice(0, 500));
          const raw = await r.evaluate(n => {
            const b = n.querySelector('[data-engagement-action="like"]');
            return { likeButton: b ? (b.innerText.trim() || "0") : null, score: n.getAttribute("score") };
          }).catch(() => ({}));
          likes.push(replyLikes(platform, { text: t, ...raw }));
        }
        item.links = [...(item.links || []), ...reps.map(t => "reply: " + t.replace(/\s+/g, " "))].slice(0, 30);
        const known = likes.filter(x => x != null);
        if (known.length) item.top_reply_likes = Math.max(...known);   // the crowd piling onto one reply
      }
      if (platform === "instagram" && !o["no-baseline"]) {
        // A reel's own page shows no view count and no follower count. The author's reels grid shows
        // both: this reel's views, the account's followers, and its usual (median) views, so the feed
        // can tell a breakout from an account's normal. One more page load.
        const h = String(item.handle || "").replace(/^@/, "");
        if (/^[\w.]+$/.test(h) && bumpLoads(day, platform)) {
          try {
            await human(1500, 3000);
            await page.goto(`https://www.instagram.com/${h}/reels/`, { waitUntil: "domcontentloaded", timeout: 45000 });
            await human(2500, 4000);
            const facts = await profileFacts(page, "instagram");
            const tiles = await page.locator('a[href*="/reel/"]').evaluateAll(as => as.slice(0, 24).map(a => ({
              href: a.href, v: (a.innerText.split("\n").map(x => x.trim()).find(l => /^[\d.,]+[KMB]?$/.test(l)) || null) }))).catch(() => []);
            const views = tiles.map(t => ({ code: igCode(t.href), v: num(t.v) }));
            const mine = views.find(t => t.code && t.code === igCode(url));
            if (facts.followers != null) item.followers = facts.followers;
            if (item.views == null && mine && mine.v != null) item.views = mine.v;
            const usual = median(views.filter(t => t.code !== igCode(url)).map(t => t.v));
            if (usual != null && views.filter(t => t.v != null).length >= 5) item.author_views = usual;
          } catch (e) { console.error("no account baseline: " + String(e.message || e).split("\n")[0]); }
        }
      }
      console.log(JSON.stringify(item));
    } else {
      await page.mouse.wheel(0, 600); await human(2000, 3000); await page.evaluate(() => window.scrollTo(0, 0));
      const text = (await page.evaluate(() => (document.querySelector("article") || document.querySelector("main") || document.body).innerText)).replace(/\n{3,}/g, "\n\n").slice(0, 60000);
      const lead = page.locator("article h1, main h1, h1").first();
      let item;
      if (await lead.count()) {
        item = await buildItem(page, "web", lead, dir, { url, forceUrl: page.url() });
        const box = await page.locator("article, main").first().boundingBox().catch(() => null);
        const s = await fallbackShot(page, dir, `web-${idOf(url)}`); // headline block: top 900px of the main column
        item.shot = s.shot; delete item.crop; if (box) item.crop = "top900";
      } else {
        const s = await fallbackShot(page, dir, `web-${idOf(url)}`);
        item = { url, platform: "web", kind: "article", seen_at: new Date().toISOString(), shot: s.shot, crop: "fallback", source: "browser", topics: [], links: [] };
      }
      item.text = text.slice(0, 3000); item.url = page.url();
      console.log(JSON.stringify({ ...item, full_text: text }));
    }
    return 0;
  } catch (e) { console.error(String(e.message || e)); return 4; }
  finally { if (ctx) await ctx.close().catch(() => {}); lock.release(); }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const { pos, o } = parseArgs(process.argv.slice(2)), page = pos[0] === "page";
  const what = { cmd: pos[0], platform: page ? "web" : pos[1], url: page ? pos[1] : pos[2], day: o.day || new Date().toISOString().slice(0, 10),
    opts: Object.fromEntries(["news", "profile", "scroll", "max", "trending"].filter(k => o[k] != null).map(k => [k, o[k]])) };
  let last = "";                                  // the last thing said is the reason, if it fails
  const say = console.error; console.error = (...a) => { last = a.join(" "); say(...a); };
  const done = code => { noteCapture(what, code, last); process.exit(code); };
  // A page that never answers must not hold the platform lock: one list, item or page capture gets
  // 4 minutes, then it exits (the lock goes stale with the process; Playwright closes its browser).
  if (["list", "item", "page"].includes(what.cmd)) {
    setTimeout(() => { console.error("capture took over 4 minutes: gave up"); done(4); }, 240_000).unref();
  }
  main().then(done, e => { console.error(String((e && e.message) || e).split("\n")[0]); done(4); });
}
