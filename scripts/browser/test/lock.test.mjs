import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, existsSync, utimesSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
process.env.FEED_CONFIG_DIR = mkdtempSync(join(tmpdir(), "feedcfg-"));
const { acquire, lockDir, claimStale, configDir, syncProfile } = await import("../lock.mjs");

test("acquire twice: second is null; release then acquire works", () => {
  const a = acquire("t1");
  assert.ok(a);
  assert.equal(acquire("t1"), null);
  a.release();
  const b = acquire("t1");
  assert.ok(b);
  b.release();
});

test("stale lock is taken over", () => {
  const d = lockDir("t2");
  mkdirSync(d, { recursive: true });
  writeFileSync(join(d, "pid"), "999999");
  const a = acquire("t2");
  assert.ok(a);
  a.release();
});

test("fresh lock dir with no pid yet is not stolen", () => {
  const d = lockDir("t3");
  mkdirSync(d, { recursive: true });
  assert.equal(acquire("t3"), null);
  const old = new Date(Date.now() - 60_000); utimesSync(d, old, old);
  const a = acquire("t3"); // no pid and older than 30 s: stale
  assert.ok(a); a.release();
});

test("release only removes our own lock", () => {
  const a = acquire("t4");
  writeFileSync(join(lockDir("t4"), "pid"), "1"); // someone else now holds it
  a.release();
  assert.ok(existsSync(lockDir("t4")));
  assert.equal(readFileSync(join(lockDir("t4"), "pid"), "utf8"), "1");
});

test("stale takeover race: a live lock swapped in after the stale check is restored, not deleted", () => {
  // B judged the lock stale; before B's rename, A replaced it with a live lock (pid = this process).
  const a = acquire("t5");
  assert.ok(a);
  const parent = join(configDir(), "locks");
  assert.equal(claimStale(lockDir("t5"), parent, "race"), false);
  assert.equal(readFileSync(join(lockDir("t5"), "pid"), "utf8"), String(process.pid));
  assert.equal(readdirSync(parent).filter(n => n.startsWith(".stale-race")).length, 0);
  a.release();
});

test("claimStale deletes a dead holder's lock", () => {
  const d = lockDir("t6"); mkdirSync(d, { recursive: true }); writeFileSync(join(d, "pid"), "999999");
  assert.equal(claimStale(d, join(configDir(), "locks"), "dead"), true);
  assert.equal(existsSync(d), false);
});

test("old .tmp-/.stale- dirs are swept", () => {
  const parent = join(configDir(), "locks");
  const old = join(parent, ".stale-old-1"); mkdirSync(old, { recursive: true });
  const t = new Date(Date.now() - 11 * 60_000); utimesSync(old, t, t);
  acquire("t7").release();
  assert.equal(existsSync(old), false);
});

test("with no research accounts, the web works and a platform doesn't", () => {
  assert.equal(syncProfile("web").copied, false);
  assert.throws(() => syncProfile("x"), /no base profile/);
});
