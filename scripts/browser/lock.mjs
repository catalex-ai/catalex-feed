// Per-platform lock so one agent drives a signed-in profile at a time, plus profile copies.
// Everything here lives in the data folder (FEED_DATA, default ../scrollsitter-data), never in this repo.
import { mkdirSync, writeFileSync, readFileSync, rmSync, cpSync, existsSync, statSync, renameSync, readdirSync } from "node:fs";
import { dirname, join, basename, resolve } from "node:path";
import { fileURLToPath } from "node:url";

export const REPO = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
export const dataRoot = () => process.env.FEED_DATA || resolve(REPO, "../scrollsitter-data");
export const configDir = () => process.env.FEED_CONFIG_DIR || join(dataRoot(), "credentials");
export const lockDir = platform => join(configDir(), "locks", `${platform}.lock`);

const alive = pid => { if (!pid) return false; try { process.kill(pid, 0); return true; } catch (e) { return e.code === "EPERM"; } };

function readPid(dir) { try { return +readFileSync(join(dir, "pid"), "utf8"); } catch { return null; } }
const ageMs = dir => { try { return Date.now() - statSync(dir).mtimeMs; } catch { return 0; } };

// A lock is stale when its pid file names a dead process, or the dir is older than 30 s with no pid.
// A fresh dir with no pid yet is a holder in the middle of acquiring: not stale.
function isStale(dir) {
  const pid = readPid(dir);
  if (pid === null) return ageMs(dir) > 30_000;
  return !alive(pid);
}

// Move a lock we judged stale out of the way. Between our check and the rename another process may
// have replaced it with a live lock, so look again at what we actually moved: if its holder is alive
// (or it is a fresh pid-less dir) put it back and report false. Only a dead holder's dir is deleted.
export function claimStale(dir, parent, tag) {
  const grave = join(parent, `.stale-${tag}`);
  try { renameSync(dir, grave); } catch { return true; } // already gone: someone else cleaned it
  const pid = readPid(grave);
  const live = pid === null ? ageMs(grave) <= 30_000 : alive(pid);
  if (live) {
    try { if (!existsSync(dir)) renameSync(grave, dir); } catch {} // else leave the grave; never delete a live holder
    return false;
  }
  rmSync(grave, { recursive: true, force: true });
  return true;
}

function sweep(parent) {
  try {
    for (const n of readdirSync(parent)) {
      if (!/^\.(tmp|stale)-/.test(n)) continue;
      const p = join(parent, n);
      if (ageMs(p) > 600_000) rmSync(p, { recursive: true, force: true });
    }
  } catch {}
}

export function acquire(platform) {
  const dir = lockDir(platform), parent = join(configDir(), "locks");
  mkdirSync(parent, { recursive: true });
  sweep(parent);
  for (let tries = 0; tries < 3; tries++) {
    if (existsSync(dir)) {
      if (!isStale(dir)) return null;
      if (!claimStale(dir, parent, `${process.pid}-${Date.now()}-${tries}`)) return null;
      continue;
    }
    const tmp = join(parent, `.tmp-${process.pid}-${Date.now()}-${tries}`);
    mkdirSync(tmp);
    writeFileSync(join(tmp, "pid"), String(process.pid));
    try {
      renameSync(tmp, dir); // fails when another process got there first (target non-empty)
      return { release: () => { if (readPid(dir) === process.pid) rmSync(dir, { recursive: true, force: true }); } };
    } catch { rmSync(tmp, { recursive: true, force: true }); }
  }
  return null;
}

const SKIP = new Set(["GPUCache"]);
// The page cache goes with a new copy: with an empty one, a site's scripts are all fetched again, and when
// that is slow X's home page never gets past its placeholders. Later copies keep the cache they built.
const CACHES = ["Cache", "Code Cache"];
export const profileDir = platform => join(configDir(), `research-browser-${platform}`);

export const hasBaseProfile = () => existsSync(join(configDir(), "research-browser"));

export function syncProfile(platform, { fresh = false } = {}) {
  const src = join(configDir(), "research-browser");
  const dst = profileDir(platform);
  if (platform === "web" && !hasBaseProfile()) return { copied: false, dst }; // the open web needs no account
  if (!existsSync(src)) throw new Error(`no base profile at ${src}; run ./feed login first`);
  const marker = join(dst, ".synced-at");
  let last = 0; try { last = +readFileSync(marker, "utf8"); } catch {}
  if (!fresh && existsSync(dst) && last && Date.now() - last < 24 * 3600 * 1000) return { copied: false, dst };
  const keep = new Set(CACHES.filter(c => existsSync(join(dst, "Default", c))).map(c => join(src, "Default", c)));
  cpSync(src, dst, {
    recursive: true, force: true,
    filter: p => { const b = basename(p); return !(b.startsWith("Singleton") || b.endsWith(".lock") || SKIP.has(b) || keep.has(p)); },
  });
  writeFileSync(marker, String(Date.now()));
  return { copied: true, dst };
}

// After a sign-in: copy the new session to the platform's own browser. If a run is using that browser,
// leave it alone and drop its marker, so the next capture copies it.
export function refreshCopy(platform) {
  const lock = acquire(platform);
  if (!lock) { rmSync(join(profileDir(platform), ".synced-at"), { force: true }); return; }
  try { syncProfile(platform, { fresh: true }); } finally { lock.release(); }
}

// Platforms switched off in config (yours in the data folder, else the app's).
export function offPlatforms() {
  for (const base of [dataRoot(), REPO]) {
    try { return JSON.parse(readFileSync(join(base, "config/research-sources.json"), "utf8")).off_platforms || []; } catch {}
  }
  return [];
}

// ---- sites known to be signed out on this Mac -----------------------------------------------
// The first capture that finds a site signed out marks it here; later captures refuse at once,
// with no browser, until `./feed login <site>` signs it in again and clears the mark.
const signedOutFile = () => join(configDir(), "signed-out.json");
export function signedOutSites() { try { return JSON.parse(readFileSync(signedOutFile(), "utf8")); } catch { return {}; } }
export function markSignedOut(platform, on = true) {
  const all = signedOutSites();
  if (on) all[platform] = new Date().toISOString(); else delete all[platform];
  mkdirSync(configDir(), { recursive: true });
  writeFileSync(signedOutFile(), JSON.stringify(all, null, 1));
}
