// The About you tab.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const { aboutHtml } = createRequire(import.meta.url)("../../../app/feed/util.js");
const a = { who: "Me </textarea><img src=x>", more: "m", less: "l", subjects: "a, b", ai_sources: true, default: true };

test("four boxes, filled in and escaped", () => {
  const h = aboutHtml(a);
  for (const k of ["who", "more", "less", "subjects"]) assert.match(h, new RegExp(`<textarea[^>]*name="${k}"`));
  assert.doesNotMatch(h, /<img/);
  assert.match(h, /name="ai_sources"[^>]*checked/);
});
test("says when it's the starting text; only a saved one can be reset", () => {
  assert.match(aboutHtml(a), /starting point/); assert.doesNotMatch(aboutHtml(a), /about-reset/);
  assert.match(aboutHtml({ ...a, default: false, ai_sources: false }), /about-reset/);
  assert.doesNotMatch(aboutHtml({ ...a, ai_sources: false }), /checked/);
});
