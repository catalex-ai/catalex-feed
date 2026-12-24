// "Right now" in the run's progress sheet.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const { activityHtml } = createRequire(import.meta.url)("../../../app/feed/util.js");
const line = { at: "2026-12-24T10:00:05Z", text: "Reading <b>x</b>", times: 1 };

test("lines are shown escaped, with repeats counted", () => {
  const h = activityHtml({ quiet: 5, lines: [line, { ...line, text: "Checking a screenshot", times: 4 }] });
  assert.match(h, /Right now/);
  assert.match(h, /Reading &lt;b&gt;x/);
  assert.match(h, /Checking a screenshot ×4/);
  assert.match(h, /Last activity 5 s ago/);
});
test("quiet spells are explained, long ones flagged", () => {
  assert.match(activityHtml({ quiet: 240, lines: [line] }), /4 min.*still running/);
  assert.match(activityHtml({ quiet: 1200, lines: [line] }), /20 min.*may be stuck/);
});
test("nothing to show: an older server, or a finished run", () => {
  assert.equal(activityHtml(undefined), "");
  assert.match(activityHtml({ quiet: null, lines: [] }), /Starting/);
});
