import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
process.env.FEED_DATA = mkdtempSync(join(tmpdir(), "feeddata-"));
delete process.env.FEED_CONFIG_DIR;
const { configDir, profileDir, acquire, offPlatforms, refreshCopy } = await import("../lock.mjs");
const { ACCOUNTS, isSignedIn, waitForSignIn, recordAccount, sitesToLogin, atLogin, signedInAnywhere, signInRecord } = await import("../accounts.mjs");
const record = p => JSON.parse(readFileSync(join(configDir(), "research-browser-status", `${p}.json`), "utf8"));
const fast = { every: 1, pause: 0, timeout: 60 };

// A browser page as the sign-in checks see it.
function fakePage({ cookies = [], url = "https://x.com/home" } = {}) {
  const page = { went: [], url: () => url, goto: async u => { page.went.push(u); },
    context: () => ({ cookies: async () => cookies.map(name => ({ name, value: "v".repeat(30) })), pages: () => [page] }) };
  return page;
}

test("signed in is the session cookie, whatever the page looks like", async () => {
  // X's redesign dropped the button this used to look for, and every sign-in hung
  const page = fakePage({ cookies: ["auth_token"] });
  assert.equal(await isSignedIn("x", page, fast), true);
  assert.equal(await signedInAnywhere("x", page.context()), true);
});

test("a session the site drops on loading is signed out", async () => {
  const page = fakePage({ cookies: ["auth_token"] }), full = page.context;
  page.context = () => page.went.length ? { cookies: async () => [] } : full();
  assert.equal(await isSignedIn("x", page, fast), false);
});

test("still on a sign-up or verification step: not signed in yet", async () => {
  for (const url of ["https://x.com/i/jf/onboarding/web", "https://x.com/account/access", "https://www.instagram.com/challenge/1/"]) {
    assert.equal(await signedInAnywhere("x", fakePage({ cookies: ["auth_token"], url }).context()), false, url);
  }
});

test("the first check that finds an account signed in dates its login", () => {
  assert.ok(signInRecord({ signed_in: false }, "already").last_login);
  assert.ok(signInRecord({}, "ok").last_login);
  assert.equal(signInRecord({ signed_in: true, last_login: "a" }, "already").last_login, "a");
});

test("no session cookie: signed out at once, without opening the site", async () => {
  const page = fakePage();
  assert.equal(await isSignedIn("x", page, fast), false);
  assert.deepEqual(page.went, []);
});

test("sent to a login page: signed out even with a cookie", async () => {
  assert.equal(await isSignedIn("linkedin", fakePage({ cookies: ["li_at"], url: "https://www.linkedin.com/login/?x=1" }), fast), false);
});

test("a login word in the query is not a login page", () => {
  assert.equal(atLogin("https://www.linkedin.com/feed/?trk=login"), false);
  assert.equal(atLogin("https://x.com/i/flow/login"), true);
  assert.equal(atLogin("https://x.com/loginguy/status/1"), false);
});

test("waiting for a sign-in ends on success, skip, a closed window or time", async () => {
  let n = 0;
  assert.equal(await waitForSignIn({ ...fast, timeout: 1000, done: async () => ++n > 2 }), "ok");
  assert.equal(await waitForSignIn({ ...fast, done: async () => false, skipped: () => true }), "skipped");
  assert.equal(await waitForSignIn({ ...fast, done: async () => { throw new Error("gone"); }, closed: () => true }), "closed");
  assert.equal(await waitForSignIn({ ...fast, done: async () => false }), "timeout");
});

test("records add up, one file per site", () => {
  recordAccount("x", { signed_in: true, last_login: "a" });
  recordAccount("x", { last_used: "b" });
  assert.deepEqual(record("x"), { signed_in: true, last_login: "a", last_used: "b" });
});

test("with no names, sites switched off are left out; named ones and all are not", () => {
  assert.deepEqual(offPlatforms(), ["linkedin"]);       // the app's own config
  assert.deepEqual(sitesToLogin([]), ["x", "instagram", "reddit", "substack"]);
  assert.deepEqual(sitesToLogin(["all"]), Object.keys(ACCOUNTS));
  assert.deepEqual(sitesToLogin(["linkedin", "x"]), ["linkedin", "x"]);
  assert.throws(() => sitesToLogin(["myspace"]), /unknown site myspace/);
});

test("a new sign-in reaches the research copy, now or on its next capture if it is busy", () => {
  const base = join(configDir(), "research-browser");
  mkdirSync(base, { recursive: true });
  writeFileSync(join(base, "Cookies"), "one");
  refreshCopy("x");
  assert.equal(readFileSync(join(profileDir("x"), "Cookies"), "utf8"), "one");
  writeFileSync(join(base, "Cookies"), "two");
  const lock = acquire("x");
  refreshCopy("x");
  assert.equal(readFileSync(join(profileDir("x"), "Cookies"), "utf8"), "one");   // in use: left alone
  assert.equal(existsSync(join(profileDir("x"), ".synced-at")), false);           // the next capture copies it
  lock.release();
});

test("a new copy starts with the browser's cache; a later one keeps its own", () => {
  const base = join(configDir(), "research-browser", "Default"), copy = join(profileDir("reddit"), "Default");
  mkdirSync(join(base, "Cache"), { recursive: true });
  mkdirSync(join(base, "GPUCache"), { recursive: true });
  writeFileSync(join(base, "Cache", "f"), "base");
  writeFileSync(join(base, "GPUCache", "f"), "base");
  writeFileSync(join(base, "Cookies"), "1");
  refreshCopy("reddit");
  assert.equal(readFileSync(join(copy, "Cache", "f"), "utf8"), "base");   // without it X's home page may never load
  assert.equal(existsSync(join(copy, "GPUCache")), false);
  writeFileSync(join(copy, "Cache", "f"), "its own, newer");
  writeFileSync(join(base, "Cookies"), "2");
  refreshCopy("reddit");
  assert.equal(readFileSync(join(copy, "Cache", "f"), "utf8"), "its own, newer");
  assert.equal(readFileSync(join(copy, "Cookies"), "utf8"), "2");
});
