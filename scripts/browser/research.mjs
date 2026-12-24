// For research runs (list, item, page captures with cropped shots and per-platform locks) use capture.mjs.
// This file keeps `login`, `status` and `read`.
// Read-only research browser: signs in, checks sign-ins, reads one page.
// Opens a visible Chrome window on the research accounts (docs/research-accounts.md),
// reads pages and prints their text. It never clicks, likes, follows, types or posts.
//
// usage:
//   node research.mjs login [x|linkedin|instagram|reddit|substack|all]   sign in once; the session is kept
//   node research.mjs status                             which sites are signed in
//   node research.mjs read <url> [--scroll N]            print the page's visible text (N scrolls, default 2, max 8)
//
// The session lives in the data folder, credentials/research-browser (never in this repo, and
// gitignored in the data repo too). The person signs in themselves; this script never sees a password.
// Delete that folder to sign out everywhere.
import { chromium } from "playwright-core";
import { markSignedOut, configDir } from "./lock.mjs";
import { mkdirSync, chmodSync } from "node:fs";
import { join } from "node:path";

const SITES = {
  x: { home: "https://x.com/home", login: "https://x.com/i/flow/login",
       signedIn: p => p.locator('[data-testid="SideNav_AccountSwitcher_Button"]').first().isVisible().catch(() => false) },
  linkedin: { home: "https://www.linkedin.com/feed/", login: "https://www.linkedin.com/login",
       signedIn: async p => /linkedin\.com\/feed/.test(p.url()) && await p.locator("nav").first().isVisible().catch(() => false) },
  instagram: { home: "https://www.instagram.com/", login: "https://www.instagram.com/accounts/login/",
       signedIn: async p => !/accounts\/login/.test(p.url()) && await p.locator('svg[aria-label="Home"]').first().isVisible().catch(() => false) },
  reddit: { home: "https://www.reddit.com/", login: "https://www.reddit.com/login/",
       // The page keeps a login link and a user menu even when signed out, so check the session cookie.
       signedIn: async p => (await p.context().cookies("https://www.reddit.com")).some(c => c.name === "reddit_session") },
  substack: { home: "https://substack.com/home", login: "https://substack.com/sign-in",
       signedIn: async p => (await p.context().cookies("https://substack.com")).some(c => c.name === "substack.lli" && c.value.length > 20) },
};
const MAX_SCROLLS = 8;

const sleep = ms => new Promise(r => setTimeout(r, ms));
const human = (a, b) => sleep(a + Math.random() * (b - a));
const log = m => console.error(m);

const [cmd, arg, ...rest] = process.argv.slice(2);
if (!["login", "status", "read"].includes(cmd) || (cmd === "read" && !arg)) {
  console.error("usage: node research.mjs login [x|linkedin|instagram|reddit|substack|all] | status | read <url> [--scroll N]");
  process.exit(1);
}

const profileDir = join(configDir(), "research-browser");
mkdirSync(profileDir, { recursive: true });
chmodSync(profileDir, 0o700);

const ctx = await chromium.launchPersistentContext(profileDir, {
  channel: "chrome", headless: false, viewport: null,
  args: ["--disable-blink-features=AutomationControlled"],
});
const page = ctx.pages()[0] || await ctx.newPage();

async function isSignedIn(name) {
  await page.goto(SITES[name].home, { waitUntil: "domcontentloaded" });
  await human(3000, 5000);
  return SITES[name].signedIn(page);
}

let code = 0;
try {
  if (cmd === "status") {
    const out = {};
    for (const name of Object.keys(SITES)) out[name] = await isSignedIn(name);
    console.log(JSON.stringify(out));
  } else if (cmd === "login") {
    const names = !arg || arg === "all" ? Object.keys(SITES) : [arg];
    for (const name of names) {
      if (!SITES[name]) throw new Error(`unknown site ${name}`);
      if (await isSignedIn(name)) { markSignedOut(name, false); log(`${name}: already signed in.`); continue; }
      log(`${name}: sign in in the Chrome window. Waiting up to 5 minutes…`);
      await page.goto(SITES[name].login, { waitUntil: "domcontentloaded" });
      const until = Date.now() + 5 * 60_000;
      let ok = false;
      while (Date.now() < until) {
        await sleep(3000);
        if (!/login|sign-in|flow/.test(page.url()) && await SITES[name].signedIn(page)) { ok = true; break; }
      }
      log(ok ? `${name}: signed in, session saved.` : `${name}: not signed in after 5 minutes.`);
      if (ok) markSignedOut(name, false);
      if (!ok) code = 2;
    }
  } else {
    let scrolls = 2;
    const i = rest.indexOf("--scroll");
    if (i >= 0) scrolls = Math.min(MAX_SCROLLS, Math.max(0, parseInt(rest[i + 1], 10) || 0));
    await page.goto(arg, { waitUntil: "domcontentloaded" });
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
  code = code || 4;
} finally {
  await ctx.close().catch(() => {});
}
process.exit(code);
