// The feed page's helpers must never pass agent- or person-written values through as markup.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const require = createRequire(import.meta.url);
const U = require("../../../app/feed/util.js");

const HOSTILE = [
  'x"><img src=x onerror=alert(1)>',
  "web\" onload=\"alert(1)",
  "<script>alert(1)</script>",
  "javascript:alert(1)",
  "__proto__",
  "constructor",
];
const noMarkup = (html, what) => {
  // no raw tag from the input, and no attribute broken out of its quotes
  assert.doesNotMatch(html, /<img|<script|"\s*on\w+=|\son\w+="/i, what);
  // only our own tags survive
  for (const tag of html.match(/<\/?([a-z]+)/gi) || []) assert.ok(/^<\/?(svg|use|li|button|b|span)$/i.test(tag), `${what}: ${tag}`);
};

test("brand() only names known sprite symbols", () => {
  for (const p of ["x", "linkedin", "instagram", "reddit", "substack", "web"])
    assert.match(U.brand(p), new RegExp(`href="#b-${p}"`));
  for (const p of HOSTILE) {
    const html = U.brand(p);
    assert.match(html, /href="#b-web"/, p);
    noMarkup(html, p);
  }
});

test("markOf() and icon() escape what they are given", () => {
  for (const p of HOSTILE) { noMarkup(U.markOf(p), p); noMarkup(U.icon(p, p), p); }
  assert.equal(U.name("__proto__"), "__proto__");
});

test("why() is plain text and versionsHtml() escapes every history field", () => {
  const bad = HOSTILE[0];
  const list = [
    { at: "2026-11-28T10:00:00Z", by: bad },
    { at: bad, by: "<b>me</b>", ask: bad },
    { at: "2026-11-28T11:00:00Z", by: "A", style: bad, instruction: "<script>alert(1)</script>" },
    { at: "2026-11-28T12:00:00Z", by: "A", reverted_from: bad, style: "<img src=x>" },
  ];
  assert.equal(U.why({ ask: bad }), `Asked: “${bad}”`);
  assert.equal(U.why({ reverted_from: 0 }), "Brought back version 1");
  assert.equal(U.why({ reverted_from: bad }), "First version");
  const html = U.versionsHtml(list);
  noMarkup(html, "versions");
  assert.match(html, /&lt;img src=x onerror=alert\(1\)&gt;/);
  assert.equal((html.match(/<li>/g) || []).length, 4);
});

test("safeUrl() only lets http(s) through", () => {
  assert.equal(U.safeUrl("javascript:alert(1)"), "");
  assert.equal(U.safeUrl(" https://x.com/a "), "https://x.com/a");
});
