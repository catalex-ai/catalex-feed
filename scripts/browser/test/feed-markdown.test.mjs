// Research backs and drafts go marked -> DOMPurify. Hostile Markdown must come out as harmless HTML:
// no scripts, images, frames or event handlers, http(s) links only (new tab, noopener), our classes only.
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
const require = createRequire(import.meta.url);
const { chromium } = require("playwright-core");
const feed = f => fileURLToPath(new URL(`../../../app/feed/${f}`, import.meta.url));
const U = require(feed("util.js"));

let browser, page;
before(async () => {
  try { browser = await chromium.launch({ channel: "chrome", headless: true }); }
  catch { browser = await chromium.launch({ headless: true }); }
  page = await browser.newPage();
  await page.setContent("<!doctype html><body></body>");
  for (const f of ["marked.min.js", "purify.min.js", "util.js"]) await page.addScriptTag({ path: feed(f) });
});
after(async () => { await browser?.close(); });

const HOSTILE = [
  "<script>window.__x=1</script>hello",
  "<img src=x onerror=\"window.__x=1\">",
  "[click](javascript:window.__x=1)",
  "[data](data:text/html,<script>alert(1)</script>)",
  "<a href=\"javascript:alert(1)\" onclick=\"window.__x=1\">a</a>",
  "<iframe src=\"https://evil.example\"></iframe>",
  "<svg><use href=\"#b-x\" onload=\"window.__x=1\"/></svg>",
  "<p class=\"evil cue\" style=\"position:fixed\">x</p>",
  "**First frame**\n[<img src=x onerror=alert(1)>]",
  "![pic](https://evil.example/a.png)",
  "<details open ontoggle=\"window.__x=1\">x</details>",
  "<form action=\"https://evil.example\"><input name=a></form>",
];

// Render in the page and describe what came out.
const inspect = (src, draft = false) => page.evaluate(([src, draft]) => {
  const html = window.FeedUtil.renderMd(src, null, { draft });
  const box = document.createElement("div"); box.innerHTML = html; document.body.append(box);
  const all = [...box.querySelectorAll("*")];
  const out = {
    html,
    tags: [...new Set(all.map(n => n.tagName.toLowerCase()))],
    attrs: [...new Set(all.flatMap(n => [...n.attributes].map(a => a.name)))],
    classes: [...new Set(all.flatMap(n => [...n.classList]))],
    links: [...box.querySelectorAll("a")].map(a => ({ href: a.getAttribute("href"), target: a.getAttribute("target"), rel: a.getAttribute("rel") })),
    fired: window.__x || 0,
  };
  box.remove(); return out;
}, [src, draft]);

const OK_TAGS = new Set(["p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "b", "em", "i", "del", "code", "pre",
  "blockquote", "ul", "ol", "li", "a", "span", "table", "thead", "tbody", "tr", "th", "td"]);
const OK_CLASSES = new Set(["cue", "label", "sec", "sec-what", "sec-why", "sec-say", "sec-more"]);

test("hostile Markdown comes out harmless", async () => {
  for (const src of [...HOSTILE, ...HOSTILE.map(h => [h, true])]) {
    const [text, draft] = Array.isArray(src) ? src : [src, false];
    const r = await inspect(text, draft);
    for (const t of r.tags) assert.ok(OK_TAGS.has(t), `${src} -> <${t}>`);
    for (const a of r.attrs) assert.ok(["href", "title", "class", "target", "rel"].includes(a), `${src} -> ${a}`);
    for (const c of r.classes) assert.ok(OK_CLASSES.has(c), `${src} -> .${c}`);
    for (const l of r.links) {
      if (l.href == null) continue;
      assert.match(l.href, /^https?:\/\//, src);
      assert.deepEqual([l.target, l.rel], ["_blank", "noopener noreferrer"], src);
    }
    // inside any tag: no handler and no javascript: (escaped text such as "&lt;img onerror" is fine)
    assert.doesNotMatch(r.html, /<[^>]*(javascript:|\son\w+=)[^>]*>/i, src);
    assert.doesNotMatch(r.html, /<(script|img|iframe|svg|form|input|details)\b/i, src);
  }
  await page.waitForTimeout(100);
  assert.equal(await page.evaluate(() => window.__x || 0), 0);
});

test("good links open in a new tab; sections and cues get their classes", async () => {
  const research = await inspect("See [a] and `x[0]`");
  assert.doesNotMatch(research.html, /class="cue"/);
  const code = await inspect("say [cue] `a[0]`\n\n```\narr[i]\n```", true);
  assert.match(code.html, /<span class="cue">\[cue\]<\/span>/);
  assert.match(code.html, /<code>a\[0\]<\/code>/);
  assert.match(code.html, /arr\[i\]/);
  assert.doesNotMatch(code.html.split("<pre>")[1] || "", /class="cue"/);
  const r = await inspect("**What happened**\nSee [the post](https://x.com/a/status/1).\n\n## Why it matters\n> quoted\n\n**Caption**\n[cut to screen] text", true);
  assert.deepEqual(r.links, [{ href: "https://x.com/a/status/1", target: "_blank", rel: "noopener noreferrer" }]);
  assert.match(r.html, /<p class="label sec-what"><strong>What happened<\/strong><\/p>/);
  assert.match(r.html, /<h2 class="sec sec-why">Why it matters<\/h2>/);
  assert.match(r.html, /<blockquote>/);
  assert.match(r.html, /<p class="label"><strong>Caption<\/strong><\/p>/);
  assert.match(r.html, /<span class="cue">\[cut to screen\]<\/span>/);
});

test("without the libraries renderMd returns null (the page falls back)", () => {
  assert.equal(U.renderMd("**x**", {}), null);
  assert.equal(U.cues("[a <b>]"), '<span class="cue">[a &lt;b&gt;]</span>');
});
