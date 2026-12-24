// Every failed capture goes in the day's failure log, and leaves it once the same capture works.
import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, existsSync } from "node:fs";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { spawnSync } from "node:child_process";
import { noteCapture } from "../failures.mjs";

const fresh = () => { const d = mkdtempSync(join(tmpdir(), "feed-")); process.env.FEED_DATA = d; delete process.env.FEED_UNATTENDED; delete process.env.FEED_SESSION; return d; };
const log = d => { const f = join(d, "research/days/2026-12-24/failures.jsonl"); return existsSync(f) ? readFileSync(f, "utf8").trim().split("\n").map(JSON.parse) : []; };
const cap = (more = {}) => ({ cmd: "item", platform: "x", url: "https://x.com/a/status/1", day: "2026-12-24", opts: {}, ...more });

test("failed, busy and timed out are logged; a success clears it", () => {
  const d = fresh();
  noteCapture(cap(), 4, "Timeout 45000ms");
  noteCapture(cap(), 75, "x is busy");
  noteCapture(cap(), 0, "");
  const l = log(d);
  assert.deepEqual(l.map(x => [x.key, x.why || null, !!x.fixed]), [
    ["capture|item|x|https://x.com/a/status/1", "Timeout 45000ms", false], ["capture|item|x|https://x.com/a/status/1", "x is busy", false],
    ["capture|item|x|https://x.com/a/status/1", null, true]]);
});
test("a success with nothing to clear writes nothing", () => { const d = fresh(); noteCapture(cap(), 0, ""); assert.deepEqual(log(d), []); });
test("signed out is one entry per site, cleared by any page that works there", () => {
  const d = fresh();
  noteCapture(cap(), 2, "x is signed out");
  noteCapture(cap({ url: "https://x.com/home", cmd: "list" }), 0, "");
  assert.deepEqual(log(d).map(x => [x.key, !!x.fixed]), [["signed-out|x", false], ["signed-out|x", true]]);
});
test("switched off, rate limited, capped and follows are not failures", () => {
  const d = fresh();
  noteCapture(cap(), 2, "x is switched off (config off_platforms): skip it");
  noteCapture(cap(), 6, "rate limited"); noteCapture(cap(), 3, "load cap reached"); noteCapture(cap({ cmd: "follow" }), 4, "refused");
  assert.deepEqual(log(d), []);
});
test("a dig from the phone is not part of the run", () => {
  const d = fresh(); process.env.FEED_UNATTENDED = "1"; noteCapture(cap(), 4, "x"); assert.deepEqual(log(d), []);
  process.env.FEED_SESSION = "s"; noteCapture(cap(), 4, "x"); assert.equal(log(d).length, 1); fresh();
});
test("the real command logs its own failure", { timeout: 60000 }, () => {
  const d = fresh();
  const r = spawnSync("node", ["scripts/browser/capture.mjs", "page", "http://127.0.0.1:9/nothing", "--day", "2026-12-24"], { cwd: new URL("../../..", import.meta.url).pathname, env: { ...process.env, FEED_DATA: d }, encoding: "utf8" });
  assert.equal(r.status, 4, r.stderr);
  assert.match(log(d)[0].why, /net::|ERR_/);
});
