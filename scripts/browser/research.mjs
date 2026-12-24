// The research accounts' own browser: signs in, checks sign-ins, reads one page.
// ./feed login runs this. Research runs (list, item and page captures) use capture.mjs.
// It opens a visible Chrome window and never clicks, likes, follows, types or posts.
//
// usage:
//   node research.mjs login [x|linkedin|instagram|reddit|substack|all]...   no names: every site that isn't switched off
//   node research.mjs status                             which sites are signed in (opens each one)
//   node research.mjs read <url> [--scroll N]            print the page's visible text (N scrolls, default 2, max 8)
// Exit: 0 done, 1 bad arguments, 2 not everything is signed in, 4 error, 75 the window is already open.
//
// The session lives in the data folder, credentials/research-browser (never in this repo, and
// gitignored in the data repo too). The person signs in themselves; this script never sees a password.
// Delete that folder to sign out everywhere.
import { chromium } from "playwright-core";
import { createInterface } from "node:readline";
import { acquire, markSignedOut, refreshCopy, configDir, offPlatforms } from "./lock.mjs";
import { ACCOUNTS, isSignedIn, signedInAnywhere, waitForSignIn, sitesToLogin, recordAccount, recordSignIn } from "./accounts.mjs";
import { mkdirSync, chmodSync, existsSync } from "node:fs";
import { join } from "node:path";

const MAX_SCROLLS = 8, WAIT_MIN = 10;
const sleep = ms => new Promise(r => setTimeout(r, ms));
const human = (a, b) => sleep(a + Math.random() * (b - a));
const log = m => console.error(m);
const now = () => new Date().toISOString();

const [cmd, ...rest] = process.argv.slice(2);
if (!["login", "status", "read"].includes(cmd) || (cmd === "read" && !rest[0])) {
  log("usage: node research.mjs login [x|linkedin|instagram|reddit|substack|all]... | status | read <url> [--scroll N]");
  process.exit(1);
}
let sites = [];
if (cmd === "login") { try { sites = sitesToLogin(rest); } catch (e) { log(e.message); process.exit(1); } }

// One window at a time: Chrome can't open the same browser folder twice.
const lock = acquire("login");
if (!lock) { log("A sign-in window is already open. Finish there, or close it and try again."); process.exit(75); }

const browserDir = join(configDir(), "research-browser");
if (!existsSync(browserDir)) for (const s of Object.keys(ACCOUNTS)) recordAccount(s, { signed_in: false });   // brand new: nothing signed in
mkdirSync(browserDir, { recursive: true });
chmodSync(browserDir, 0o700);

let ctx, gone = false, code = 0;
const result = {};              // site -> ok | already | skipped | closed | timeout | error
const found = new Set();        // sites seen to be signed out

async function login() {
  let skip = false;
  if (process.stdin.isTTY) createInterface({ input: process.stdin }).on("line", () => { skip = true; }).on("SIGINT", () => { gone = true; });
  const closed = () => gone || !ctx.pages().length;
  const page = ctx.pages()[0] || await ctx.newPage();
  for (const [i, site] of sites.entries()) {
    const { name, login: url, hint } = ACCOUNTS[site], at = sites.length > 1 ? `[${i + 1}/${sites.length}] ` : "";
    if (closed()) { result[site] = "closed"; continue; }
    try {
      if (await isSignedIn(site, page)) { result[site] = "already"; recordSignIn(site, "already"); log(`${at}${name}: already signed in.`); continue; }
      if (closed()) { result[site] = "closed"; continue; }
      found.add(site);
      skip = false;
      log(`${at}${name}: sign in in the Chrome window.${process.stdin.isTTY ? " Press Enter here to skip it." : ""}${hint ? "\n      " + hint : ""}`);
      await page.goto(url, { waitUntil: "domcontentloaded" });
      result[site] = await waitForSignIn({ done: () => signedInAnywhere(site, ctx), skipped: () => skip, closed, timeout: WAIT_MIN * 60_000 });
      // Note it now, not after Chrome closes: that can take half a minute, and the app is waiting to show it.
      if (result[site] === "ok") { recordSignIn(site, "ok"); log(`      ${name}: signed in.`); await sleep(2000); }     // let the site finish saving
    } catch (e) {
      result[site] = closed() ? "closed" : "error";
      if (!closed()) log(`      ${name}: ${String(e.message || e).split("\n")[0]}`);
    }
  }
}

// After Chrome has closed and saved its cookies: give research the new session.
function save() {
  for (const [site, r] of Object.entries(result)) {
    if (r === "ok" || r === "already") {
      refreshCopy(site);
      markSignedOut(site, false);
    } else if (found.has(site)) recordAccount(site, { signed_in: false, last_checked: now() });
  }
}

const WHY = { skipped: "skipped", closed: "the window was closed before you signed in", timeout: `no sign-in after ${WAIT_MIN} minutes`, error: "the page didn't open" };
function report() {
  const off = offPlatforms(), good = r => r === "ok" || r === "already", left = sites.filter(s => !good(result[s]));
  log("");
  for (const s of sites) log(good(result[s]) ? `  ✓ ${ACCOUNTS[s].name}` : `  ✗ ${ACCOUNTS[s].name}: ${WHY[result[s]]}`);
  if (sites.includes("linkedin") && good(result.linkedin) && off.includes("linkedin")) {
    log("\nLinkedIn is still switched off for research. To turn it on, see docs/research-accounts.md.");
  }
  if (!left.length) return log("\nAll set. The next research run uses these accounts.");
  code = 2;
  log(`\nTo sign in to the rest: ./feed login ${left.join(" ")}`);
  if (sites.length === 1) log(`${ACCOUNTS[left[0]].name}: ${WHY[result[left[0]]]}.`);      // the app shows the last line
}

try {
  ctx = await chromium.launchPersistentContext(browserDir, {
    channel: "chrome", headless: false, viewport: null,
    args: ["--disable-blink-features=AutomationControlled"],
  });
  ctx.on("close", () => { gone = true; });
  if (cmd === "login") await login();
  else if (cmd === "status") {
    const page = ctx.pages()[0] || await ctx.newPage(), out = {};
    for (const site of Object.keys(ACCOUNTS)) {
      out[site] = await isSignedIn(site, page);
      recordAccount(site, { signed_in: out[site], last_checked: now() });
    }
    console.log(JSON.stringify(out));
  } else {
    const page = ctx.pages()[0] || await ctx.newPage();
    let scrolls = 2;
    const i = rest.indexOf("--scroll");
    if (i >= 0) scrolls = Math.min(MAX_SCROLLS, Math.max(0, parseInt(rest[i + 1], 10) || 0));
    await page.goto(rest[0], { waitUntil: "domcontentloaded" });
    await human(3000, 5000);
    for (let s = 0; s < scrolls; s++) {
      await page.mouse.wheel(0, 900 + Math.random() * 600);
      await human(2000, 4000);
    }
    const text = await page.evaluate(() => (document.querySelector("main") || document.body).innerText);
    console.log(`URL: ${page.url()}\n\n${text.replace(/\n{3,}/g, "\n\n").slice(0, 60000)}`);
  }
} catch (e) {
  log(String(e.message || e));
  code = 4;
} finally {
  if (ctx) await ctx.close().catch(() => {});
  try { if (cmd === "login" && code === 0) { save(); report(); } } catch (e) { log(String(e.message || e)); code = 4; }
  lock.release();
}
process.exit(code);
