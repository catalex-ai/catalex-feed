// The accounts the feed reads through: how to tell each is signed in, waiting while a person signs in,
// and the small record behind the app's Status tab. No cookie value or password is ever read out or kept.
import { mkdirSync, readFileSync, writeFileSync, renameSync } from "node:fs";
import { dirname, join } from "node:path";
import { configDir, offPlatforms } from "./lock.mjs";

const sleep = ms => new Promise(r => setTimeout(r, ms));

// cookie: the session cookie. A site sets it once you're in and drops it, or sends you to its login page,
// when the session is dead. That decides it, never how the page looks: X's redesign removed the button
// this used to look for.
export const ACCOUNTS = {
  x: { name: "X", cookie: "auth_token", home: "https://x.com/home", login: "https://x.com/i/flow/login" },
  linkedin: { name: "LinkedIn", cookie: "li_at", home: "https://www.linkedin.com/feed/", login: "https://www.linkedin.com/login" },
  instagram: { name: "Instagram", cookie: "sessionid", home: "https://www.instagram.com/", login: "https://www.instagram.com/accounts/login/" },
  reddit: { name: "Reddit", cookie: "reddit_session", home: "https://www.reddit.com/", login: "https://www.reddit.com/login/" },
  substack: { name: "Substack", cookie: "substack.lli", home: "https://substack.com/home", login: "https://substack.com/sign-in",
    hint: "If Substack emails you a link, copy it into this Chrome window instead of clicking it." },
};

export function atLogin(url) {
  try { return /\/(login|sign-?in|sign-?up|flow|onboarding|account\/access|checkpoint|challenge|authwall)(\/|$)/.test(new URL(url).pathname); } catch { return false; }
}

async function hasSession(name, page) {
  const { home, cookie } = ACCOUNTS[name];
  return !atLogin(page.url()) && (await page.context().cookies(home)).some(c => c.name === cookie && c.value.length > 20);
}

export async function isSignedIn(name, page, { pause = 4000 } = {}) {
  const { home, cookie } = ACCOUNTS[name];
  if (!(await page.context().cookies(home)).some(c => c.name === cookie)) return false;     // no need to open it
  await page.goto(home, { waitUntil: "domcontentloaded" });
  await sleep(pause);                         // a dead session is dropped a moment after loading
  return hasSession(name, page);
}

// Signed in on any tab of the window: some sites finish in a new one.
export async function signedInAnywhere(name, ctx) {
  for (const p of ctx.pages()) if (await hasSession(name, p)) return true;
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

const statusFile = platform => join(configDir(), "research-browser-status", `${platform}.json`);
const readRecord = platform => { try { return JSON.parse(readFileSync(statusFile(platform), "utf8")); } catch { return {}; } };

// What to note once a site is found signed in. One we didn't know was signed in was signed in just now.
export function signInRecord(old, result, at = new Date().toISOString()) {
  return { signed_in: true, last_checked: at, last_login: result === "ok" || !old.signed_in || !old.last_login ? at : old.last_login };
}
export const recordSignIn = (platform, result) => recordAccount(platform, signInRecord(readRecord(platform), result));

// {signed_in, last_login, last_checked, last_used, last_fetched} per site, a file each so parallel runs
// don't overwrite one another. The folder's name keeps it under the data repo's research-browser*/ ignore rule.
export function recordAccount(platform, patch) {
  const file = statusFile(platform), old = readRecord(platform);
  mkdirSync(dirname(file), { recursive: true });
  const tmp = `${file}.${process.pid}.tmp`;
  writeFileSync(tmp, JSON.stringify({ ...old, ...patch }, null, 1));
  renameSync(tmp, file);
}
