// The accounts the feed reads through: how to tell each is signed in, waiting while a person signs in,
// and the small record behind the app's Status tab. No cookie value or password is ever read out or kept.
import { mkdirSync, readFileSync, writeFileSync, renameSync } from "node:fs";
import { join } from "node:path";
import { configDir, offPlatforms } from "./lock.mjs";

const sleep = ms => new Promise(r => setTimeout(r, ms));
const seen = (page, sel) => page.locator(sel).first().isVisible().catch(() => false);

// cookie: the session cookie; without it the site is signed out, no need to open it.
// signedIn: what the page shows once it has loaded. Reddit keeps a login link and a user menu even when
// signed out, and Substack looks much the same either way, so for those two the cookie decides.
export const ACCOUNTS = {
  x: { name: "X", cookie: "auth_token", home: "https://x.com/home", login: "https://x.com/i/flow/login",
    signedIn: p => seen(p, '[data-testid="SideNav_AccountSwitcher_Button"]') },
  linkedin: { name: "LinkedIn", cookie: "li_at", home: "https://www.linkedin.com/feed/", login: "https://www.linkedin.com/login",
    signedIn: async p => /linkedin\.com\/feed/.test(p.url()) && await seen(p, "nav") },
  instagram: { name: "Instagram", cookie: "sessionid", home: "https://www.instagram.com/", login: "https://www.instagram.com/accounts/login/",
    signedIn: p => seen(p, 'svg[aria-label="Home"]') },
  reddit: { name: "Reddit", cookie: "reddit_session", home: "https://www.reddit.com/", login: "https://www.reddit.com/login/",
    signedIn: () => true },
  substack: { name: "Substack", cookie: "substack.lli", home: "https://substack.com/home", login: "https://substack.com/sign-in",
    hint: "If Substack emails you a link, copy it into this Chrome window instead of clicking it.",
    signedIn: () => true },
};

export function atLogin(url) {
  try { return /login|sign-?in|sign-?up|\/flow|checkpoint|challenge|authwall/.test(new URL(url).pathname); } catch { return false; }
}

async function hasSession(name, page) {
  const { home, cookie } = ACCOUNTS[name];
  return (await page.context().cookies(home)).some(c => c.name === cookie && c.value.length > 20);
}

// The page may still be loading: keep looking until it shows the account, or a login page.
export async function settled(page, name, { timeout = 20_000, every = 500 } = {}) {
  const until = Date.now() + timeout;
  for (;;) {
    if (atLogin(page.url())) return false;
    if (await ACCOUNTS[name].signedIn(page)) return true;
    if (Date.now() > until) return false;
    await sleep(every);
  }
}

export async function isSignedIn(name, page, { pause = 3000, ...wait } = {}) {
  if (!await hasSession(name, page)) return false;
  await page.goto(ACCOUNTS[name].home, { waitUntil: "domcontentloaded" });
  await sleep(pause);                         // a dead session is dropped by the site a moment after loading
  return await hasSession(name, page) && settled(page, name, wait);
}

// Signed in on any tab of the window: some sites finish in a new one.
export async function signedInAnywhere(name, ctx) {
  for (const p of ctx.pages()) {
    if (!atLogin(p.url()) && await hasSession(name, p) && await ACCOUNTS[name].signedIn(p)) return true;
  }
  return false;
}

export async function waitForSignIn({ done, skipped = () => false, closed = () => false, timeout = 600_000, every = 1500 }) {
  const until = Date.now() + timeout;
  for (;;) {
    if (closed()) return "closed";
    if (skipped()) return "skipped";
    if (await Promise.resolve().then(done).catch(() => false)) return "ok";
    if (Date.now() > until) return "timeout";
    await sleep(every);
  }
}

export function sitesToLogin(args) {
  const all = Object.keys(ACCOUNTS);
  const bad = args.filter(a => a !== "all" && !all.includes(a));
  if (bad.length) throw new Error(`unknown site ${bad.join(", ")} (use ${all.join(", ")} or all)`);
  if (args.includes("all")) return all;
  if (args.length) return [...new Set(args)];
  const off = offPlatforms();
  return all.filter(p => !off.includes(p));
}

// {signed_in, last_login, last_checked, last_used, last_fetched} per site, a file each so parallel runs
// don't overwrite one another. The folder's name keeps it under the data repo's research-browser*/ ignore rule.
export function recordAccount(platform, patch) {
  const dir = join(configDir(), "research-browser-status"), file = join(dir, `${platform}.json`);
  mkdirSync(dir, { recursive: true });
  let old = {}; try { old = JSON.parse(readFileSync(file, "utf8")); } catch {}
  const tmp = `${file}.${process.pid}.tmp`;
  writeFileSync(tmp, JSON.stringify({ ...old, ...patch }, null, 1));
  renameSync(tmp, file);
}
