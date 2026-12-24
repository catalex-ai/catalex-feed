// What the refresh button offers: start, continue, repair.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const { runChoices } = createRequire(import.meta.url)("../../../app/feed/util.js");
const acts = last => runChoices(last).buttons.map(b => b.act);

test("nothing broken: only start", () => {
  for (const l of [null, { state: "none" }, { state: "finished", can_continue: false, can_repair: false }]) {
    assert.deepEqual(acts(l), ["run-done"]); assert.equal(runChoices(l).title, "Start research?");
  }
});
test("a run that died can be continued, or started fresh", () => {
  const c = runChoices({ state: "interrupted", can_continue: true, can_repair: false, step: "Dig deeper, round by round", why: "API error" });
  assert.deepEqual(c.buttons.map(b => b.act), ["run-continue", "run-done"]);
  assert.equal(c.buttons[1].label, "Start fresh");
  assert.match(c.text, /Dig deeper/); assert.match(c.text, /API error/);
});
test("repair shows only when parts failed, and says how many", () => {
  const c = runChoices({ state: "finished", can_continue: false, can_repair: true, failed: 3, parts: [{ name: "pages", n: 2 }, { name: "RSS feeds", n: 1 }] });
  assert.deepEqual(c.buttons.map(b => b.act), ["run-repair", "run-done"]);
  assert.match(c.buttons[0].label, /Repair 3 failed parts/); assert.match(c.text, /pages \(2\), RSS feeds \(1\)/);
  assert.deepEqual(acts({ state: "interrupted", can_continue: true, can_repair: true, failed: 1, parts: [] }), ["run-continue", "run-repair", "run-done"]);
});
test("what waits for a person is said, without a button for it", () => {
  const c = runChoices({ state: "finished", can_continue: false, can_repair: false, waiting: ["Reddit needs signing in"] });
  assert.deepEqual(c.buttons.map(b => b.act), ["run-done"]); assert.match(c.text, /Reddit needs signing in/);
});
